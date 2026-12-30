#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Shunt 分流: 零依赖的旁路由透明代理管理后端 (Alpine Linux, honk-core eBPF)

本文件由 tools/build.py 生成，内嵌了 shunt/ 目录下全部模块的源码。请修改 shunt/ 下的文件后重新生成，不要直接改这里。
"""
PANEL_VERSION = "10.3.16"
import importlib.util, linecache, marshal, os, sys, types, zlib

_SRC = {}
_SRC['shunt'] = '''"""Shunt 分流面板后端（honk 专用版，唯一核心 honk-core）。

设备上运行的是仓库根目录的 server.py：它由 tools/build.py 生成，内嵌了本目录全部模块的源码，所以部署时仍然只有一个文件。
模块之间直接 from-import，依赖无环（tools/build.py 生成前可用文末的 SCC 脚本验证）。
唯一的例外是 core.py 末尾的 _link()：core.reload_core() 需要 latency.retest_soon()，
而 latency 的定时器又需要 core.refresh_regions()，真互递归，只能延迟绑定这一个名字。
"""
import importlib
import os

# 加载顺序：模块顶层代码只用到排在前面的模块
MODULES = [
    "base",
    "errlog",
    "data",
    "links",
    "ruleutil",
    "dnsutil",
    "sysopt",
    "core_common",
    "groups",
    "validate",
    "corehttp",
    "honknative",
    "honk",
    "core",
    "nodeprobe",
    "yaml_lite",
    "subs",
    "panellogin",
    "panel_update",
    "backup",
    "health",
    "core_update",
    "notify",
    "latency",
    "stats",
    "unlock",
    "speedtest",
    "ruletest",
    "logstream",
    "adblock",
    "live",
    "lbtopo",
    "logclean",
    "schedule",
    "devices",
    "diag",
    "dnsleak",
    "ipinfo",
    "migrate",
    "https",
    "access",
    "auth",
    "update_guard",
    "static",
    "share",
    "webapi_base",
    "webapi_nodes",
    "webapi_subs",
    "webapi_rules",
    "webapi_sys",
    "webapi_native",
    "webapi",
    "cli",
]
SERVER_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "server.py")
_loaded = []


def load(server_file=None):
    """按顺序加载全部模块并绑定模块间的引用；返回模块列表（重复调用直接返回）"""
    global SERVER_FILE
    if _loaded:
        return _loaded
    if server_file:
        SERVER_FILE = server_file
    mods = [importlib.import_module(__name__ + "." + n) for n in MODULES]
    for m in mods:
        if hasattr(m, "_link"):
            m._link()
    _loaded.extend(mods)
    return _loaded


def setvar(name, value):
    """测试 / 调试用：把所有模块里同名的全局变量一起改掉（from-import 让每个模块都有自己的一份引用）"""
    for m in _loaded:
        if name in vars(m):
            setattr(m, name, value)
'''
_SRC['shunt.base'] = '''"""基础常量与通用工具"""
import shunt
import ipaddress
import os, threading, re
import secrets
import socket
import time
import urllib.error
import urllib.request
from collections import deque
from urllib.parse import urlsplit

BASE = os.path.dirname(os.path.abspath(shunt.SERVER_FILE))  # 面板文件所在目录（index.html、tproxy.sh 等）
CONF_DIR = os.environ.get("MIHOMO_DIR", "/etc/mihomo")  # 历史部署目录（广告拦截列表等存这里），honk 专用版沿用，升级不丢数据
DATA_FILE = os.environ.get("PANEL_DATA", "/etc/mihomo-panel/data.json")
UPD_STATE = {"busy": False}  # 面板在线更新忙标志：panel_update 与 core_update 共用，避免循环导入
WD_HOLD = {"until": 0.0, "why": ""}  # 面板自己在重启 / 重载核心：这段时间内看门狗不判定故障（sysopt.svc_restart 置位）


def wd_hold(sec, why="", reset=False):
    """reset=True：直接改成「从现在起 sec 秒」，用于重启命令返回后缩短暂停期"""
    import time as _t
    t = _t.time() + sec
    WD_HOLD["until"] = t if reset else max(WD_HOLD["until"], t)
    WD_HOLD["why"] = why


CORE_UPD = {"busy": False, "stage": "", "pct": 0, "ok": None, "message": "", "log": deque(maxlen=30), "t": 0}  # 内核更新状态：core_update 与 notify 共用
_UPD_LOCK = threading.Lock()


def upd_begin(kind):
    """面板更新 / 内核更新（含切换、回滚）互斥：在锁内「检查 + 置忙」一步完成，双击或多标签页同时点也只有一个能进。
    kind="panel" 置 UPD_STATE，其余置 CORE_UPD；两者任一在忙都返回 False。结束时由调用方把对应的 busy 置回 False"""
    with _UPD_LOCK:
        if UPD_STATE["busy"] or CORE_UPD["busy"]:
            return False
        (UPD_STATE if kind == "panel" else CORE_UPD)["busy"] = True
        return True


def upd_busy_msg():
    return "内核正在更新或切换，请稍后再试" if CORE_UPD["busy"] else "面板正在更新，请稍后再试"


MASS_TEST = {"n": 0, "active": {}}  # 进行中的全节点测速（/group/*/delay）：corehttp 登记，notify 看门狗据此暂停故障判定，避免高负载误判
_MASS_LOCK = threading.Lock()
MASS_MAX_AGE = 300  # 单次测速登记超过 5 分钟视为失效（异常路径漏了注销也不会让看门狗永久暂停）


def mass_begin():
    """登记一次全节点测速，返回凭据交给 mass_end。锁内增删，计数不会因并发丢失"""
    import time as _t
    tok = object()
    with _MASS_LOCK:
        MASS_TEST["active"][tok] = _t.time()
        MASS_TEST["n"] = len(MASS_TEST["active"])
    return tok


def mass_end(tok):
    with _MASS_LOCK:
        MASS_TEST["active"].pop(tok, None)
        MASS_TEST["n"] = len(MASS_TEST["active"])


def mass_testing(max_age=MASS_MAX_AGE):
    """是否有全节点测速在进行；顺带清掉超时的登记（自愈）"""
    import time as _t
    now = _t.time()
    with _MASS_LOCK:
        act = MASS_TEST["active"]
        for tok in [k for k, t0 in act.items() if now - t0 > max_age]:
            del act[tok]
        MASS_TEST["n"] = len(act)
        return bool(act)


def local_file(f):
    """部署文件 f 的本地路径（服务文件优先用系统实际安装位置：
    init.d/ -> /etc/init.d/，systemd/*.service -> /etc/systemd/system/，
    systemd/rc-service|rc-update 兼容层 -> /usr/local/sbin/）"""
    if BASE == "/opt/mihomo-panel":
        if f.startswith("init.d/"):
            sysf = "/etc/init.d/" + f[7:]
            if os.path.isfile(sysf):
                return sysf
        elif f.startswith("systemd/") and f.endswith(".service"):
            sysf = "/etc/systemd/system/" + f[8:]
            if os.path.isfile(sysf):
                return sysf
        elif f in ("systemd/rc-service", "systemd/rc-update"):
            sysf = "/usr/local/sbin/" + f[8:]
            if os.path.isfile(sysf):
                return sysf
    return os.path.join(BASE, f)


def udp_dns_query(name, port=1053, host="127.0.0.1", timeout=8, qtype=1):
    """向本机 DNS 端口发一个查询（默认 A 记录，qtype 可改）；收到同 ID 的应答（含 NXDOMAIN）即视为成功"""
    qid = secrets.randbits(16)
    pkt = qid.to_bytes(2, "big") + b"\\x01\\x00\\x00\\x01\\x00\\x00\\x00\\x00\\x00\\x00"
    for lab in name.strip(".").split("."):
        b = lab.encode("idna") if lab else b""
        pkt += bytes([len(b)]) + b
    pkt += b"\\x00" + int(qtype).to_bytes(2, "big") + b"\\x00\\x01"
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(timeout)
    try:
        s.sendto(pkt, (host, port))
        end = time.time() + timeout
        while time.time() < end:
            data = s.recv(1500)
            if len(data) >= 12 and int.from_bytes(data[:2], "big") == qid and data[2] & 0x80:
                return True
    except Exception:
        return False
    finally:
        s.close()
    return False
PANEL_DIR = os.path.dirname(DATA_FILE)
STATS_FILE = os.path.join(PANEL_DIR, "stats.json")
NOTIFY_FILE = os.path.join(PANEL_DIR, "notify.json")
CERT, KEY = os.path.join(PANEL_DIR, "cert.pem"), os.path.join(PANEL_DIR, "key.pem")
def _env_port(k, default):
    """端口环境变量：不是 1-65535 的整数时用默认值（以前 int() 直接抛异常，面板起不来）"""
    v = (os.environ.get(k) or "").strip()
    return int(v) if v.isdigit() and 0 < int(v) < 65536 else default


PORT = _env_port("PANEL_PORT", 8080)  # 面板端口：/etc/conf.d/shunt 里写 PANEL_PORT=8081，Docker 用 -e PANEL_PORT=8081
CTRL_HOST, CTRL_PORT = "127.0.0.1", 9090
MAX_BODY = 32 * 2**20  # 请求体上限 32MB（备份恢复可能较大）
CTRL = f"http://{CTRL_HOST}:{CTRL_PORT}"
WD_INTERVAL = int(os.environ.get("PANEL_WD_INTERVAL", "30"))  # 看门狗检查间隔（秒）
LOCK = threading.RLock()  # 可重入：load() 内迁移写盘时可能已在 update() 的锁内

# 服务名 shunt（面板）/ shunt-core（honk 核心）；Debian / Ubuntu 上是 systemd 服务，
# rc-service 命令由 install.sh 装的兼容层转给 systemctl
SYSTEMD = os.path.isfile("/etc/systemd/system/shunt-core.service") and not os.path.isfile("/etc/init.d/shunt-core")
CORE_SVC = "shunt-core"
PANEL_SVC = "shunt"
SVC = os.environ.get("PANEL_SVC", "rc-service " + CORE_SVC)  # 核心服务控制命令（测试环境可覆盖）
LOG_FILES = [x for x in os.environ.get("PANEL_LOGS", "/var/log/mihomo.log,/var/log/mihomo-panel.log").split(",") if x]  # 历史日志路径，沿用
CORE_LOG = LOG_FILES[0] if LOG_FILES else "/var/log/mihomo.log"  # 核心日志（历史文件名）
AB_DIR = os.path.join(CONF_DIR, "adblock")
AB_STATS_FILE = os.path.join(PANEL_DIR, "adblock_stats.json")
LEASE_FILES = ["/var/lib/misc/dnsmasq.leases", "/tmp/dhcp.leases", "/var/lib/dnsmasq/dnsmasq.leases"]

# 订阅信息节点过滤（与 HonkLoom 对齐）：只作新订阅的默认值，已保存的订阅 exclude 不覆盖
DEFAULT_EXCLUDE = "官网|剩余|流量|套餐|免费|订阅|到期|过期|重置|直连|续费|应急|公告|通知|网址|客服|Expire|Traffic"
# 默认上游与 HonkLoom 对齐：国内阿里 223.5.5.5 DoH 直连、国外 Google 8.8.8.8 DoH 经节点选择组；
# 只作新装默认值，用户已配置的 DNS 不覆盖（honk 每组只用第一个上游，列多个也不生效）。
# 旧版 data.json 的 dns 里还有 mihomo 的 default / pserver / mode(fake-ip) / fake_filter / cache / policy / respect_rules /
# policies，honk 没有对应功能，dns_cfg 不再读取，保存 DNS 设置时随之丢弃
DNS_DEFAULT = {"direct": ["https://223.5.5.5/dns-query"],
               "proxy": ["https://8.8.8.8/dns-query#🚀 节点选择"],
               "block_bypass": False, "hosts": []}
# 局域网主机名（NAS / 打印机 / 路由器等）：只有主路由（DHCP 服务器）的 DNS 认识。以前它们按 geosite:private 交给公共 DoH
# （doh.pub 等）解析，必然 NXDOMAIN；fake-ip 过滤也只有「*.lan」一层，nas.home.arpa 等拿到 198.18.x 假地址被送进核心，
# 局域网共享（SMB）/ NAS 网页 / 打印机按主机名都打不开。现在这些后缀始终不走 Fake-IP，并交给主路由 DNS 解析（含内网反向解析 PTR）
LAN_DNS_SUFFIX = ["+.lan", "+.local", "+.localdomain", "+.home", "+.home.arpa", "+.internal", "+.intranet", "+.router"]
LAN_PTR_ZONES = (["+.10.in-addr.arpa", "+.168.192.in-addr.arpa", "+.254.169.in-addr.arpa"]
                 + [f"+.{i}.172.in-addr.arpa" for i in range(16, 32)])
DNS_LISTS = ("direct", "proxy")
# 常见公共 DoH / DoT 服务器地址（DNS 防绕过名单，保留数据兼容）
DOH_IPS = ["1.1.1.1/32", "1.0.0.1/32", "8.8.8.8/32", "8.8.4.4/32", "9.9.9.9/32", "149.112.112.112/32", "208.67.222.222/32",
           "208.67.220.220/32", "94.140.14.14/32", "94.140.15.15/32", "101.101.101.101/32", "185.222.222.222/32", "45.11.45.11/32",
           "223.5.5.5/32", "223.6.6.6/32", "119.29.29.29/32", "1.12.12.12/32", "120.53.53.53/32", "180.76.76.76/32",
           "180.184.1.1/32", "180.184.2.2/32", "2606:4700:4700::1111/128", "2606:4700:4700::1001/128", "2001:4860:4860::8888/128",
           "2001:4860:4860::8844/128", "2620:fe::fe/128", "2400:3200::1/128", "2400:3200:baba::1/128", "2402:4e00::/128"]
DOH_DOMAINS = ["+.dns.google", "+.cloudflare-dns.com", "+.one.one.one.one", "+.dns.quad9.net", "+.doh.opendns.com", "+.dns.adguard-dns.com",
               "+.dns.adguard.com", "+.dns.nextdns.io", "+.doh.pub", "+.dot.pub", "+.dns.alidns.com", "+.doh.360.cn", "+.dns.twnic.tw",
               "+.mozilla.cloudflare-dns.com", "+.chrome.cloudflare-dns.com", "+.dns.sb", "+.doh.dns.sb"]
# 国内常用 App / 网站直连名单（内置 cn-apps 规则集）：geosite:cn 之外再兜一层。
# 漏网的典型是字节系 snssdk.com：不在 geosite-cn 里，没命中域名规则就会按 IP 判断，经代理 DNS 解析
# 拿到海外 IP，最后落进「漏网之鱼」走代理。名单排在 AI / 流媒体 / geolocation-!cn 之前，DNS 也走直连。
CN_APPS = {
    "社交": ["qq.com", "qq.com.cn", "weixin.qq.com", "wechat.com", "weixinbridge.com", "wechatpay.com", "qpic.cn", "gtimg.cn",
             "gtimg.com", "idqqimg.com", "qlogo.cn", "tencent.com", "tencent-cloud.net", "myqcloud.com", "qcloud.com", "tencentcs.com",
             "weibo.com", "weibo.cn", "sinaimg.cn", "sina.com.cn", "sina.cn", "xiaohongshu.com", "xhscdn.com", "xhslink.com",
             "zhihu.com", "zhimg.com", "douban.com", "doubanio.com", "immomo.com", "momocdn.com", "soulapp.cn", "soulapp.me",
             "tieba.baidu.com", "hupu.com", "hoopchina.com.cn", "dingtalk.com", "dingtalkapps.com", "feishu.cn", "feishucdn.com",
             "larksuite.cn", "work.weixin.qq.com"],
    "视频": ["bilibili.com", "bilibili.cn", "biliapi.com", "biliapi.net", "bilivideo.com", "bilivideo.cn", "hdslb.com", "biligame.com",
             "iqiyi.com", "iqiyipic.com", "qiyi.com", "qiyipic.com", "71.am", "youku.com", "ykimg.com", "tudou.com", "mgtv.com",
             "hitv.com", "v.qq.com", "video.qq.com", "douyu.com", "douyucdn.cn", "huya.com", "msstatic.com", "cctv.com", "cntv.cn",
             "yangshipin.cn", "miguvideo.com", "migu.cn", "music.163.com", "126.net", "kugou.com", "kuwo.cn", "y.qq.com", "ximalaya.com",
             "xmcdn.com"],
    "短视频": ["douyin.com", "douyincdn.com", "douyinpic.com", "douyinvod.com", "douyinstatic.com", "amemv.com", "snssdk.com",
               "bytedance.com", "byteimg.com", "bytecdn.cn", "bytedns.net", "byted-static.com", "bytegoofy.com", "ibytedtos.com",
               "ixigua.com", "pstatp.com", "toutiao.com", "toutiaoimg.com", "toutiaocdn.com", "zijieapi.com", "zijieimg.com",
               "volces.com", "volccdn.com", "kuaishou.com", "kuaishouzt.com", "gifshow.com", "ksapisrv.com", "kwaicdn.com",
               "kwimgs.com", "yximgs.com", "kspkg.com", "weishi.qq.com", "channels.weixin.qq.com"],
    "头部网站": ["baidu.com", "bdstatic.com", "bdimg.com", "baidupcs.com", "bcebos.com", "taobao.com", "tmall.com", "alicdn.com",
                 "aliyun.com", "aliyuncs.com", "alibaba.com", "tbcdn.cn", "mmstat.com", "jd.com", "jd.hk", "360buyimg.com", "jdcloud.com",
                 "pinduoduo.com", "yangkeduo.com", "pddpic.com", "pddugc.com", "meituan.com", "meituan.net", "dianping.com",
                 "ele.me", "elemecdn.com", "163.com", "netease.com", "ctrip.com", "trip.com", "12306.cn", "amap.com", "autonavi.com",
                 "didi.cn", "didiglobal.com", "didistatic.com", "xiaomi.com", "mi.com", "miui.com", "huawei.com", "hicloud.com",
                 "dbankcloud.com", "hihonorcloud.com", "honor.com", "vivo.com.cn", "oppo.com", "heytapmobi.com", "coloros.com",
                 "csdn.net", "sohu.com", "ifeng.com", "360.cn", "qhimg.com", "smzdm.com", "58.com", "zhipin.com"],
    "支付银行": ["alipay.com", "alipay.cn", "alipayobjects.com", "alipay-eco.com", "antgroup.com", "mybank.cn", "tenpay.com",
                 "wechatpay.com", "unionpay.com", "95516.com", "chinaums.com", "jdpay.com", "icbc.com.cn", "ccb.com", "abchina.com",
                 "boc.cn", "bankcomm.com", "cmbchina.com", "psbc.com", "spdb.com.cn", "citicbank.com", "cebbank.com", "cmbc.com.cn",
                 "pingan.com", "webank.com", "yunshanfu.cn"],
}
CN_APP_DOMAINS = list(dict.fromkeys("+." + x for v in CN_APPS.values() for x in v))
# 规则匹配前解析域名时带上国内网段（ECS）：未知的国内域名经代理 DNS 解析也能拿到国内 CDN 的 IP，GEOIP,CN 才能命中直连；
# 只用于分流判断，不暴露用户真实 IP（223.5.5.0/24 是阿里公共 DNS 所在网段）
CN_ECS = "223.5.5.0/24"
# 国内（会看到你查询国外域名就算泄露）的 DNS 服务器特征
CN_DNS = re.compile(r"(?i)(?:^|[/@\\[])(?:223\\.5\\.5\\.5|223\\.6\\.6\\.6|2400:3200|119\\.29\\.29\\.29|119\\.28\\.28\\.28|182\\.254\\.11[68]\\.116|"
                    r"1\\.12\\.12\\.12|120\\.53\\.53\\.53|2402:4e00|114\\.114\\.11[45]\\.11[45]|180\\.76\\.76\\.76|180\\.184\\.[12]\\.[12]|"
                    r"101\\.226\\.4\\.6|218\\.30\\.118\\.6|117\\.50\\.\\d+\\.\\d+|52\\.80\\.\\d+\\.\\d+|"
                    r"[\\w.-]*(?:alidns\\.com|doh\\.pub|dot\\.pub|dnspod\\.(?:cn|com)|360\\.cn|114dns\\.com|onedns\\.net|baidu\\.com|volces\\.com))(?:[:/#\\]]|$)")
# enabled/dns 与场景 ads 三处统一（save_adblock / preset 保存时同步，data.normalize 迁移旧数据）：
# 默认开与场景 ads 默认开一致，不再出现「广告页关、实际还拦」的假开关
AB_DEFAULT = {"enabled": True, "lists": [], "black": [], "black_cn": [], "black_proxy": [], "white": [], "interval": 86400, "dns": True}
# 内置视频白名单：大列表（HaGeZi Multi 等）会整域名拦掉视频 CDN（如 jable 的 mushroomtrack.com），视频打不开；这些后缀始终放行，优先级同用户白名单
AB_VIDEO_ALLOW = ["mushroomtrack.com", "googlevideo.com", "ytimg.com", "nflxvideo.net", "bilivideo.com", "bilivideo.cn", "hdslb.com", "ttvnw.net", "douyinvod.com", "vimeocdn.com",
                  "p3-tt.byteimg.com"]  # 字节通用图片 CDN：秋风曾误杀抖音图片（上游 v1.7.9 移除），守卫放行防其它列表再拦
# v9.2.14：国内短视频 App 的视频 / PCDN / 资源下发 / 自身 SDK 域名。广告规则排在国内 App 直连名单（cn-apps）之前，
# 常用列表（秋风、anti-AD、AdGuard DNS、HaGeZi、隐私追踪）实测会拦掉这些域名：视频号视频与缩略图、B站 PCDN、抖音资源下发等先失败再回落，
# 刷视频卡一下。只放行这些具体域名（含子域），广告 SDK 域名（pangolin-*、adkwai 等）照拦
AB_VIDEO_ALLOW += ["wxsnsdy.tc.qq.com", "wxsnsdythumb.wxs.qq.com", "wxsnsdyvip.wxs.qq.com",  # 微信朋友圈 / 视频号视频与缩略图
                   "szbdyd.com",  # B站 PCDN（mcdn.bilivideo.cn 已由 bilivideo.cn 覆盖）
                   "zjcdn.com", "kwaicdn.com", "xhscdn.com",  # 抖音 / 快手 / 小红书视频 CDN
                   "gecko.snssdk.com", "mssdk.bytedance.com", "log.snssdk.com", "ib.snssdk.com", "mon.zijieapi.com",
                   "dm.toutiao.com", "sf3-ttcdn-tos.pstatp.com",  # 抖音资源下发、安全 SDK、接口与上报
                   "ulog-sdk.gifshow.com", "zt.gifshow.com",  # 快手
                   "t2.xiaohongshu.com", "apm-fe.xiaohongshu.com", "spider-tracker.xiaohongshu.com", "lng.xiaohongshu.com",  # 小红书
                   "data.bilibili.com"]  # B站
# 内置预设：按「国内 / 国外 × 视频 / 网页 / 隐私」分组，前端按 cat 分行显示
BM = "https://raw.githubusercontent.com/blackmatrix7/ios_rule_script/master/rule/Clash/"
AB_PRESETS = [
    {"cat": "国内 · 视频 / App", "name": "秋风广告+隐私（小列表）",
     "url": "https://raw.githubusercontent.com/TG-Twilight/AWAvenue-Ads-Rule/main/Filters/AWAvenue-Ads-Rule-Adguard-No.Unwelcome.txt",
     "dsc": "国内 App 开屏、广告 SDK + 隐私追踪（不含不受欢迎类推送），有效约 900 条，默认已订阅，可关"},
    {"cat": "国内 · 视频 / App", "name": "秋风广告规则（完整版）", "url": "https://raw.githubusercontent.com/TG-Twilight/AWAvenue-Ads-Rule/main/AWAvenue-Ads-Rule.txt",
     "dsc": "完整防护：广告 + 隐私 + 不受欢迎（推送 / PCDN 等），比纯广告版更激进"},
    {"cat": "国内 · 视频 / App", "name": "小米电视广告", "url": BM + "AdvertisingMiTV/AdvertisingMiTV.list", "dsc": "小米电视 / 盒子开机与界面广告"},
    {"cat": "国内 · 网页", "name": "anti-AD", "url": "https://anti-ad.net/easylist.txt", "big": "约 10 万条", "dsc": "国内网页、App 广告综合"},
    {"cat": "国内 · 网页", "name": "EasyList China", "url": "https://easylist-downloads.adblockplus.org/easylistchina.txt",
     "dsc": "Adblock Plus 官方中文列表（只取整域名规则，约 5800 条），国内网页广告联盟，默认已订阅，可关"},
    {"cat": "国内 · 网页", "name": "AdGuard 中文", "url": "https://filters.adtidy.org/extension/ublock/filters/224.txt", "dsc": "中文网站广告"},
    {"cat": "国内 · 隐私", "name": "隐私追踪 (blackmatrix7)", "url": BM + "Privacy/Privacy.list", "dsc": "统计、埋点、行为追踪"},
    {"cat": "国外 · 视频 / 电视", "name": "Smart-TV", "url": "https://raw.githubusercontent.com/Perflyst/PiHoleBlocklist/master/SmartTV.txt",
     "dsc": "三星 / LG / 索尼等电视界面广告与回传"},
    {"cat": "国外 · 网页", "name": "AdGuard DNS filter", "url": "https://adguardteam.github.io/AdGuardSDNSFilter/Filters/filter.txt", "big": "约 19 万条",
     "dsc": "国外网站、App 广告综合"},
    {"cat": "国外 · 网页", "name": "EasyList", "url": "https://easylist.to/easylist/easylist.txt", "big": "有效约 4.8 万条",
     "dsc": "Adblock Plus 默认列表（只取整域名规则；超过内联上限，honk 版不生效）"},
    {"cat": "国外 · 网页", "name": "AdAway（小列表）", "url": "https://adguardteam.github.io/HostlistsRegistry/assets/filter_2.txt",
     "dsc": "国外广告域名小列表，有效约 6500 条，默认已订阅，可关"},
    {"cat": "国外 · 悬浮 / 弹窗", "name": "AdGuard 悬浮弹窗", "url": "https://adguardteam.github.io/HostlistsRegistry/assets/filter_59.txt",
     "dsc": "悬浮 / 弹窗广告域名，约 1000 条，默认已订阅，可关"},
    {"cat": "国外 · 网页", "name": "HaGeZi Multi", "url": "https://raw.githubusercontent.com/hagezi/dns-blocklists/main/adblock/multi.txt", "big": "约 19 万条",
     "dsc": "广告 + 追踪 + 恶意域名，覆盖更广"},
    {"cat": "国外 · 隐私", "name": "EasyPrivacy", "url": "https://easylist.to/easylist/easyprivacy.txt", "dsc": "国外统计与追踪"},
    {"cat": "国外 · 隐私", "name": "Frogeye 一方追踪", "url": "https://hostfiles.frogeye.fr/firstparty-trackers.txt",
     "dsc": "伪装成网站子域名的追踪器"}]
# 默认订阅的最优小列表组合（四源，实测有效条数均 ≤2 万内联上限）：秋风广告+隐私约 900 条（国内，No.Unwelcome 版，
# 广告 671 + 隐私 232，不含不受欢迎类推送；v10.2.7 由纯广告 Only.Ads 升级，存量设备原地换 URL）+ AdAway 约 6540 条（国外）
# + AdGuard 悬浮弹窗约 1004 条 + EasyList China 约 5800 条（国内网页，rev3 加入）；生成 honk 配置时四源合并去重、
# 父域吸收后约 1.1 万条量级，白名单（AB_VIDEO_ALLOW）优先。
# OISD Small（约 6.9 万）、EasyList（约 4.8 万）、CJX Lite（整域名仅 1 条）都不适合，不加。
# 首次升级由 data.normalize 按 rev 一次性加入（ab_rev），之后用户删掉 / 关掉不再加回；新加的源只补给还没到该 rev 的设备
AB_SEED = [
    {"name": "AdAway（小列表）", "url": "https://adguardteam.github.io/HostlistsRegistry/assets/filter_2.txt", "rev": 1, "suffix": True},
    {"name": "AdGuard 悬浮弹窗", "url": "https://adguardteam.github.io/HostlistsRegistry/assets/filter_59.txt", "rev": 1, "suffix": True},
    # rev4（v10.2.7）：秋风纯广告（rev2）升级为广告+隐私 No.Unwelcome 版；存量条目由 data.normalize 原地换 URL/名称
    # （保留 id 与开关状态），删过纯广告的设备不复活，新设备直接订新版
    {"name": "秋风广告+隐私（小列表）", "rev": 4, "suffix": True,
     "url": "https://raw.githubusercontent.com/TG-Twilight/AWAvenue-Ads-Rule/main/Filters/AWAvenue-Ads-Rule-Adguard-No.Unwelcome.txt"},
    # rev3（v9.4.41）：国内网页广告联盟（百度联盟 cpro、广点通 gdt、阿里妈妈 tanx 等）前三个小列表都没收，网页悬浮广告漏拦；
    # EasyList China 整域名规则约 5800 条，与现有组合几乎不重叠，仍在单列表 2 万条内联上限内
    {"name": "EasyList China", "url": "https://easylist-downloads.adblockplus.org/easylistchina.txt", "rev": 3, "suffix": True}]
AB_SEED_REV = max(int(x["rev"]) for x in AB_SEED)
AB_AW_OLD_URL = "https://raw.githubusercontent.com/TG-Twilight/AWAvenue-Ads-Rule/main/Filters/AWAvenue-Ads-Rule-Adguard-Only.Ads.txt"  # rev2 纯广告版，v10.2.7 迁移识别用
# urltest 切换容差（ms）：honk 按滑动平均选，当前节点只有被快过容差才换。v9.4.43 前默认 50，
# 实测 120 ms 的节点会一直挡住 80 ms 的节点（用户反馈「延迟最低的不用」）；切换只影响新连接（interrupt_connections
# 默认关，已建立的连接不断），50 防断流的理由不成立，改 20。保存值恰好是旧默认 50 的设备由 data.normalize 迁移一次（tol_rev）
TOL_DEFAULT = 20
# 只保留 honk 版真实生效的字段：extra/other（地区组范围）、url（核心 tcp_check_url + 面板测速地址）、
# interval/tolerance（保存时同步到 honk.check_interval / honk.tolerance，以 honk 里的值为准）。
# 旧字段 type/lb/rr/auto/lazy 是 mihomo 时代的死字段：gcfg 不再读、data.normalize 清掉、保存接口忽略并警告
GROUPS_DEFAULT = {"interval": 600, "tolerance": 20, "url": "http://www.gstatic.com/generate_204",
                  "extra": True, "other": True}
GROUPS_CFG_DEAD = ("type", "lb", "rr", "auto", "lazy")
SCHED_DEFAULT = {"sub_update": "08:00,20:00", "core_restart": "", "geo_update": "", "latency": 0}
DEFAULT = {"secret": "", "mode": "rule", "subs": [], "rules": [],
           "bypass": [],  # 绕过设备：honk 版不支持（生成配置不读），保留字段兼容旧数据，接口明示不生效
           "tests": None, "sub_interval": 86400, "region_groups": True,
           "nodes": [], "ipv6": False, "https": False, "allow_public": False, "allow_hosts": [], "watchdog": True, "tg_token": "", "tg_chat": "",
           "log_limit": 5, "adblock": AB_DEFAULT, "dns": DNS_DEFAULT,
           "devices": {}, "schedule": SCHED_DEFAULT, "groups_cfg": GROUPS_DEFAULT, "custom_groups": [],
           "gh_proxy": "", "gh_mode": "auto", "gh_token": "", "core": "honk", "honk": {}, "schema": 0, "sysopt": [], "sysopt_orig": {}, "sysopt_mods": []}
TESTS = [
    {"name": "Google", "url": "https://www.google.com/generate_204"},
    {"name": "YouTube", "url": "https://www.youtube.com/generate_204"},
    {"name": "Telegram", "url": "https://api.telegram.org"},
    {"name": "GitHub", "url": "https://github.com"},
    {"name": "Claude", "url": "https://api.anthropic.com"},
    {"name": "百度", "url": "https://www.baidu.com"},
    {"name": "淘宝", "url": "https://www.taobao.com"},
]
G_SEL, G_YT, G_GG, G_TG, G_FINAL = "🚀 节点选择", "📹 YouTube", "🔍 Google", "📲 Telegram", "🐟 漏网之鱼"
G_AI, G_NF, G_STREAM = "🤖 AI 服务", "🎬 Netflix", "🎬 其他流媒体"
G_MANUAL, G_AUTO, G_DIRECT = "\\U0001F590\\uFE0F 手动选择", "⚡ 全局自动选择", "🏠 直连"
LB_PREFIX, AUTO_TAIL, LB_TAIL = "\\u2696\\uFE0F ", "竞技", "负载均衡"
AUTO_TAIL_OLD = "自动优选"  # v6–v6.7.2 的地区组后缀，v6.7.3 改为「竞技」，仅用于迁移
LEGACY_AUTO = "♻️ 自动选择"  # v5 及以前的名称，读取旧数据时自动迁移
AUTO_ORDER = ["日本", "新加坡", "香港", "美国"]  # 「自动优选」组在节点选择中的顺序，其余地区按识别顺序排在后面
LB_ORDER = ["香港", "日本", "新加坡", "美国"]    # 「负载均衡」组的顺序
SCHEMA = 9
PANEL_VERSION = "10.3.16"
L, R = "(?<![A-Za-z])", "(?![A-Za-z])"  # 英文缩写两侧不能紧挨字母，避免 (?i)US 误匹配 Russia / Plus / Australia
# 地区代码大小写不敏感：hk01/sg01/us01/tw01/jp38 这类小写命名也是对应地区节点
# （以前只有 jp 修过，其余小写代码全漏判「其他」，进不了媒体/AI 范围）。
# 单字「港/台」只认不紧挨汉字的独立写法（港01/台 01）：「平台」「港口」「海港」不再误判，
# 香港/台湾/台北等完整词照认。L/R 保证代码不嵌在英文单词里（Russia/Plus 不误判）。
_CJK = r"\\u4e00-\\u9fff"
REGIONS = [  # (分组名, 正则)
    ("🇭🇰 香港", f"🇭🇰|(?i:香港|港版|Hong ?Kong)|(?<![{_CJK}])港(?![{_CJK}])|{L}(?i:HKG?){R}"),
    ("🇹🇼 台湾", f"🇹🇼|(?i:台湾|台灣|台北|臺北|台中|臺中|台南|臺南|高雄|台版|Taiwan|Taipei)|(?<![{_CJK}])台(?![{_CJK}])|{L}(?i:TWN?){R}"),
    ("🇯🇵 日本", f"🇯🇵|(?i:日本|东京|東京|大阪|埼玉|Japan|Tokyo|Osaka)|{L}(?i:JPN?){R}"),
    ("🇸🇬 新加坡", f"🇸🇬|(?i:新加坡|狮城|獅城|Singapore)|{L}(?i:SGP?){R}"),
    ("🇺🇸 美国", f"🇺🇸|(?i:美国|美國|洛杉矶|圣何塞|硅谷|纽约|西雅图|芝加哥|达拉斯|凤凰城|United ?States|America|Los ?Angeles|San ?Jose|Seattle|New ?York|Chicago|Dallas)|{L}(?i:USA?){R}"),
    # 以下为扩展地区（设置 → 策略组 可关闭），只有确实存在节点时才生成
    ("🇰🇷 韩国", f"🇰🇷|(?i:韩国|韓國|首尔|首爾|春川|Korea|Seoul)|{L}(?i:KR|KOR){R}"),
    ("🇬🇧 英国", f"🇬🇧|(?i:英国|英國|伦敦|倫敦|United ?Kingdom|Britain|London)|{L}(?i:UK|GBR|GB){R}"),
    ("🇩🇪 德国", f"🇩🇪|(?i:德国|德國|法兰克福|Germany|Frankfurt)|{L}(?i:DEU?){R}"),
    ("🇫🇷 法国", f"🇫🇷|(?i:法国|法國|巴黎|France|Paris)|{L}(?i:FRA?){R}"),
    ("🇳🇱 荷兰", f"🇳🇱|(?i:荷兰|荷蘭|阿姆斯特丹|Netherlands|Amsterdam)|{L}(?i:NLD?){R}"),
    ("🇨🇦 加拿大", f"🇨🇦|(?i:加拿大|多伦多|温哥华|Canada|Toronto|Vancouver)|{L}(?i:CAN?){R}"),
    ("🇦🇺 澳大利亚", f"🇦🇺|(?i:澳大利亚|澳洲|悉尼|墨尔本|Australia|Sydney|Melbourne)|{L}(?i:AUS?){R}"),
    ("🇷🇺 俄罗斯", f"🇷🇺|(?i:俄罗斯|俄羅斯|莫斯科|Russia|Moscow)|{L}(?i:RUS?){R}"),
    ("🇮🇳 印度", f"🇮🇳|(?i:印度|孟买|India|Mumbai)|{L}(?i:IND?){R}"),
    ("🇹🇷 土耳其", f"🇹🇷|(?i:土耳其|伊斯坦布尔|Turkey|Türkiye|Istanbul)|{L}(?i:TUR?){R}"),
    ("🇲🇾 马来西亚", f"🇲🇾|(?i:马来|馬來|吉隆坡|Malaysia)|{L}(?i:MYS?){R}"),
    ("🇹🇭 泰国", f"🇹🇭|(?i:泰国|泰國|曼谷|Thailand|Bangkok)|{L}(?i:THA?){R}"),
    ("🇻🇳 越南", f"🇻🇳|(?i:越南|胡志明|Vietnam)|{L}(?i:VNM?){R}"),
    ("🇵🇭 菲律宾", f"🇵🇭|(?i:菲律宾|菲律賓|马尼拉|Philippines)|{L}(?i:PHL?){R}"),
    ("🇦🇷 阿根廷", f"🇦🇷|(?i:阿根廷|Argentina)|{L}(?i:ARG?){R}"),
    ("🇧🇷 巴西", f"🇧🇷|(?i:巴西|圣保罗|Brazil)|{L}(?i:BRA?){R}"),
]
_REGION_RX = [re.compile(f) for _, f in REGIONS]


def region_index_of(name, limit=None):
    """节点名 → REGIONS 下标（都不命中返回 None）。多地区词同时出现时按在名字里
    出现的位置最早者归属（「台湾-香港中转」落台湾、「香港-台湾」落香港），
    不再按 REGIONS 表序（香港永远压过后面所有地区）；同位置取匹配更长者，再按表序。
    limit：只看前 limit 个地区（扩展地区关闭时）。honk 生成层应与此同口径。"""
    best = None
    for i, r in enumerate(_REGION_RX[:limit] if limit else _REGION_RX):
        m = r.search(str(name or ""))
        if m:
            key = (m.start(), -(m.end() - m.start()), i)
            if best is None or key < best[0]:
                best = (key, i)
    return best[1] if best else None


PRIMARY_REGIONS = 5
G_OTHER = "🌐 其他"
LB_SUFFIX, AUTO_SUFFIX = "均衡", "自动"  # 旧版（v5）地区组后缀，仅用于迁移
GROUP_TYPES = ("select", "url-test", "fallback", "load-balance", "score")
SIDE_GROUPS = [G_YT, G_GG, G_TG, G_AI, G_NF, G_STREAM, G_FINAL]
BUILTIN_POLICIES = {"DIRECT", "REJECT", "REJECT-DROP", "PASS", "COMPATIBLE"}
HC = "http://www.gstatic.com/generate_204"  # 节点测速地址默认值（与 HonkLoom 对齐：http 免 TLS 握手，timeout 5000）


def test_url(d=None):
    """统一测速地址：groups_cfg.url（策略组页可改，honk 生成 tcp_check_url 也读它）。
    面板逐节点测速 / 节点评分显示都跟随它，不再各用写死的 HC 口径不一致；
    没配置或格式不对时回退 HC。d 为 data dict（或 None）"""
    try:
        u = str(((d or {}).get("groups_cfg") or {}).get("url") or "").strip()
    except AttributeError:
        u = ""
    return u if re.match(r"^https?://\\S+$", u) else HC
# 直连测速用国内地址（DIRECT 是国内直连，测谷歌没有意义）；第一个不可用时试下一个
# 直连测速地址：与概览「百度」卡片同一个地址、同一种测法，两处数字才可比
DIRECT_HC = "https://www.baidu.com"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"


# Fake-IP 网段：旧核心留下的假 IP 地址不是内网目标，SSRF 校验放行（否则在线更新、订阅下载直连会被误拦）
FAKEIP_NETS = (ipaddress.ip_network("198.18.0.0/15"), ipaddress.ip_network("fc00::/18"), ipaddress.ip_network("fdfe:dcba:9876::/64"))


def url_host_forbidden(url, via_proxy=False):
    """SSRF 防护：下载类 URL 的目标主机必须解析到公网地址。

    命中以下任一情况返回 True（禁止）：无主机名 / localhost / 字面内网 IP /
    （直连时）DNS 解析失败或解析出的任一 IP 不是公网地址（内网、回环、链路本地、保留、组播等；Fake-IP 网段除外）。
    via_proxy=True（经核心分流下载）时跳过 DNS 校验：DNS 由代理自己解析，
    本地校验无意义，且在 DNS 受干扰的环境（如国内）会误伤合法下载；字面 IP 仍拦截。
    注意：检查与实际建连之间存在 DNS TOCTOU 窗口，这里只防住直接的内网目标。"""
    try:
        host = (urlsplit(url).hostname or "").strip().lower().rstrip(".")
    except Exception:
        return True
    if not host or host == "localhost":
        return True
    try:
        return not ipaddress.ip_address(host).is_global  # 字面 IP：无需 DNS，直接判定
    except ValueError:
        pass
    if via_proxy:
        return False
    try:
        addrs = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except OSError:
        return True
    for _, _, _, _, sa in addrs:
        try:
            ip = ipaddress.ip_address(sa[0])
        except ValueError:
            return True
        if not ip.is_global and not any(ip in n for n in FAKEIP_NETS):
            return True
    return False


def dl_check(url, via_proxy=False):
    """下载入口统一校验：目标非公网地址时抛 IOError（调用方已有通用异常处理）"""
    if url_host_forbidden(url, via_proxy=via_proxy):
        raise IOError(f"目标地址非公网，已拦截（SSRF 防护）：{urlsplit(url).hostname}")


def read_full(r, limit):
    """读 urllib 响应体，最多 limit 字节；连接提前断开（Content-Length 没收满）时抛 IOError。
    http.client 的 read(n) 在对方中途断开时不报错，只返回已收到的部分：以前背景图只存下半张（浏览器只画出上半截），
    订阅 / 规则集 / 广告列表只解析出前面一部分，节点或规则悄悄变少"""
    data = r.read(limit)
    left = getattr(r, "length", None)
    if left and len(data) < limit:
        raise IOError(f"下载不完整：连接中途断开（收到 {len(data)} 字节，还差 {left} 字节）")
    return data


class SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """跟随重定向前校验目标主机，防止 302 跳到内网（urllib 默认无条件跟随）"""

    def __init__(self, via_proxy=False):
        self._via_proxy = via_proxy

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if url_host_forbidden(newurl, via_proxy=self._via_proxy):
            raise urllib.error.HTTPError(newurl, 403, "重定向目标非公网地址，已拦截（SSRF 防护）", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)
'''
_SRC['shunt.errlog'] = '''"""错误记录：原本被吞掉的异常记到面板日志和「诊断」页"""
import time
from collections import deque

ERRS = deque(maxlen=30)
_ERR_SEEN = {}


def log_err(where, e, tb=False):
    """把原本被吞掉的异常记到面板日志和「诊断」里；同一处同一错误 10 分钟只记一次"""
    msg = f"{type(e).__name__}: {e}"[:300] if isinstance(e, BaseException) else str(e)[:300]
    key = (where, msg)
    now = time.time()
    if now - _ERR_SEEN.get(key, 0) < 600:
        return
    _ERR_SEEN[key] = now
    if len(_ERR_SEEN) > 500:
        _ERR_SEEN.clear()
    ERRS.appendleft({"t": int(now), "where": where, "msg": msg})
    extra = ""
    if tb and isinstance(e, BaseException):
        import traceback
        extra = "\\n" + "".join(traceback.format_exception(type(e), e, e.__traceback__))[-1500:]
    print(time.strftime("%F %T"), f"[error] {where}: {msg}{extra}", flush=True)  # 带时间，方便按时间对照核心日志
'''
_SRC['shunt.data'] = '''"""数据"""
import copy, hashlib, json, os, re, secrets, threading, time

from .base import (
    AUTO_SUFFIX, AUTO_TAIL, AUTO_TAIL_OLD, DATA_FILE, DEFAULT, G_AUTO, G_OTHER, G_SEL, LB_PREFIX, LB_SUFFIX, LB_TAIL, LEGACY_AUTO, LOCK,
    AB_AW_OLD_URL, AB_SEED, AB_SEED_REV, GROUPS_CFG_DEAD, PANEL_DIR, TOL_DEFAULT, REGIONS, SCHEMA, TESTS
)
from .ruleutil import dns_policy_of, rule_policy_index
OLD_PW_KEYS = ("password", "pw_hash", "pw_default")


def load():
    """返回 data.json 的一份独立副本（调用方可随意修改）。

    缓存的是规范化后的 JSON 文本，命中时 json.loads 一次（比 deepcopy 整份配置快约 4 倍）。
    缓存项 (键, 代数, 文本) 用一个元组一次写入，读者不会拿到「新键 + 旧数据」；
    键在读文件之前取（内容只会比键新，最多多一次未命中），save() 自增代数，同一 mtime 内的进程内写入也会失效"""
    _fix_legacy_perms()
    key = _data_key()
    gen = _DATA_GEN[0]
    v = _DATA_CACHE.get("v")
    if key is not None and v is not None and v[0] == key and v[1] == gen:
        return json.loads(v[2])
    d = _load_uncached()
    if key is not None:
        _DATA_CACHE["v"] = (key, gen, json.dumps(d, ensure_ascii=False))
    return d


def _data_key():
    """data.json 的缓存键：路径 + mtime + 大小。save() 必改 mtime，写后缓存自动失效"""
    try:
        st = os.stat(DATA_FILE)
        return (DATA_FILE, st.st_mtime_ns, st.st_size)
    except OSError:
        return None


_DATA_CACHE = {}  # {"v": (键, 代数, 规范化 JSON 文本)}
_DATA_GEN = [0]  # save() 自增：让进程内的写入一定使缓存失效（不依赖 mtime 精度）


def _fix_legacy_perms():
    """一次性收紧旧版留下的 644 敏感文件（含订阅/节点密码）：只跑一次"""
    global _PERMS_FIXED
    if _PERMS_FIXED:
        return
    _PERMS_FIXED = True
    paths = [HISTORY_FILE, os.path.join(PANEL_DIR, "sub-debug.txt")]
    try:
        paths += [os.path.join(PANEL_DIR, "sb_subs", n) for n in os.listdir(os.path.join(PANEL_DIR, "sb_subs"))
                  if n.endswith(".json")]
    except OSError:
        pass
    for p in paths:
        try:
            if os.path.isfile(p):
                os.chmod(p, 0o600)
        except OSError:
            pass


_PERMS_FIXED = False


def _load_uncached():
    bad = False
    try:
        with open(DATA_FILE) as f:
            d = json.load(f)
    except FileNotFoundError:
        d = {}
    except Exception:
        d, bad = {}, True
    if not isinstance(d, dict):  # 手改 / 损坏成数组或字符串：按空数据处理，免得所有接口 500
        d, bad = {}, True
    if bad:
        _keep_corrupt()
    if normalize(d):
        with LOCK:
            save(d)
    return d


def _keep_corrupt():
    """data.json 解析不了（断电写坏、手改出错）时，下面 normalize + save 会用默认值覆盖它，订阅 / 节点 / 规则全部丢失。
    覆盖前先原样备份到 data.json.corrupt（已有同样内容的备份时不重复），可手动找回"""
    bak = DATA_FILE + ".corrupt"
    try:
        with open(DATA_FILE, "rb") as f:
            raw = f.read()
        if not raw.strip():
            return
        try:
            with open(bak, "rb") as f:
                if f.read() == raw:
                    return
        except OSError:
            pass
        _atomic_write(bak, raw)
        print(time.strftime("%F %T"), f"[data] {DATA_FILE} 无法解析，已备份到 {bak}", flush=True)
    except OSError as e:
        print("backup corrupt data.json", e, flush=True)


def _atomic_write(path, raw, mode=0o600, sync=False):
    """先写同目录下的唯一临时文件（0600 创建，不会有一瞬间可读），再 os.replace 换上去。
    以前固定用 path + ".tmp"：两个线程同时写同一个文件（看门狗事件、通知状态、定时任务记录）会互相截断临时文件，
    或一方 os.replace 后另一方 FileNotFoundError；写失败也不会留下半截临时文件"""
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    tmp = f"{path}.tmp{os.getpid()}-{threading.get_ident()}"
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
        with os.fdopen(fd, "wb") as f:
            f.write(raw)
            if sync:  # 断电保护：data.json 是全部配置，先落盘再改名（路由器常被直接拔电）
                f.flush()
                os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def _int_like(v):
    """int 或数字字符串 → int（手改/旧导入的 "60" 也认）；bool/其他 → None"""
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, str) and re.fullmatch(r"[+-]?\\d+", v.strip()):
        return int(v.strip())
    return None


def normalize(d):
    """补默认值 + 旧版迁移（原地修改 d）。返回是否有需要写回 data.json 的变化。版本备份恢复时也用它处理备份里的 data.json"""
    for k, v in DEFAULT.items():
        d.setdefault(k, copy.deepcopy(v))
        if isinstance(v, dict) and isinstance(d[k], dict) and k != "devices":
            for kk, vv in v.items():
                d[k].setdefault(kk, copy.deepcopy(vv))
    dirty = False
    if d.get("core") != "honk":  # honk 专用版：旧核心选择一律迁移为 honk
        d["core"] = "honk"
        dirty = True
    if not d["tests"]:
        d["tests"] = [dict(t) for t in TESTS]
        d["tests_rev"] = 2
    elif int(d.get("tests_rev") or 0) < 2:  # 默认站点第六个：v7.6.6 是哔哩哔哩，v7.6.7 改为淘宝；仍是默认列表的补上 / 换掉，改过的不动
        cur = [(t.get("name"), t.get("url")) for t in d["tests"]]
        base5 = [(t["name"], t["url"]) for t in TESTS[:5]]
        if cur == base5:
            d["tests"].append(dict(TESTS[5]))
        elif cur == base5 + [("哔哩哔哩", "https://www.bilibili.com")]:
            d["tests"][5] = dict(TESTS[5])
        d["tests_rev"] = 2
        dirty = True
    if int(d.get("sched_rev") or 0) < 2:  # 订阅默认每天 08:00 / 20:00 两次更新（v10.1.3）：
        # 没设过（空且没迁移过）或仍是旧默认 04:00 的迁到双时段；用户自定义过的时间保留，
        # 之后用户关掉（清空）不再改回
        sc = d.get("schedule") if isinstance(d.get("schedule"), dict) else None
        if sc is not None:
            cur = str(sc.get("sub_update") or "")
            if cur == "04:00" or (not cur and int(d.get("sched_rev") or 0) < 1):
                sc["sub_update"] = "08:00,20:00"
        d["sched_rev"] = 2
        dirty = True
    ab_rev = int(d.get("ab_rev") or 0)
    if ab_rev < AB_SEED_REV:  # 默认小列表组合一次性加入：v9.4.20 国外 + 悬浮弹窗（rev1），v9.4.21 补秋风纯广告（rev2），
        # v9.4.41 补 EasyList China（rev3），v10.2.7 秋风升级广告+隐私（rev4，原地换 URL）；
        # 只补 rev 比设备 ab_rev 新的源，已删掉的旧源不回加，用户自定义列表不动
        ab = d.get("adblock") if isinstance(d.get("adblock"), dict) else None
        if ab is not None and isinstance(ab.get("lists"), list):
            aw_seed = next((x for x in AB_SEED if int(x.get("rev") or 0) == 4), None)
            had_aw_old = any(isinstance(l, dict) and str(l.get("url") or "") == AB_AW_OLD_URL for l in ab["lists"])
            if aw_seed and had_aw_old:
                if any(isinstance(l, dict) and str(l.get("url") or "") == aw_seed["url"] for l in ab["lists"]):
                    # 用户已手动订过广告+隐私版：去掉旧纯广告条目防重复覆盖，新版开关状态保留
                    ab["lists"] = [l for l in ab["lists"]
                                   if not (isinstance(l, dict) and str(l.get("url") or "") == AB_AW_OLD_URL)]
                else:
                    # 原地升级：保留 id（缓存文件不孤儿，下次更新覆盖）与 enabled 状态，只换 URL/名称
                    for l in ab["lists"]:
                        if isinstance(l, dict) and str(l.get("url") or "") == AB_AW_OLD_URL:
                            l["url"] = aw_seed["url"]
                            if str(l.get("name") or "") == "秋风纯广告（小列表）":
                                l["name"] = aw_seed["name"]
                            l["suffix"] = True
            have = {str(l.get("url") or "") for l in ab["lists"] if isinstance(l, dict)}
            for seed in AB_SEED:
                if int(seed.get("rev") or 1) == 4 and ab_rev >= 2 and not had_aw_old:
                    continue  # 删过秋风纯广告的存量设备：广告+隐私版不复活（新设备 ab_rev<2 正常订）
                if int(seed.get("rev") or 1) > ab_rev and seed["url"] not in have:
                    entry = {"id": hashlib.md5(seed["url"].encode()).hexdigest()[:8],
                             "name": seed["name"], "url": seed["url"], "enabled": True}
                    if seed.get("suffix"):
                        entry["suffix"] = True
                    ab["lists"].append(entry)
            # 已订阅的种子列表补 suffix 标记（AdAway hosts 精确条目按后缀拦截，与最优组合一致）；自定义列表不动
            seed_urls = {seed["url"] for seed in AB_SEED if seed.get("suffix")}
            for l in ab["lists"]:
                if isinstance(l, dict) and str(l.get("url") or "") in seed_urls and not l.get("suffix"):
                    l["suffix"] = True
        d["ab_rev"] = AB_SEED_REV
        dirty = True
    # 广告开关：enabled（流量层）与场景 ads 同步（生成层三开关全开才拦）；dns（DNS 层）是独立开关，
    # 迁移/保存都不再把它同步成 enabled/场景值——以前强制同值，dns 开关存不住（关了保存又变回开）。
    # 旧数据行为不变：存量 dns 值原样保留（旧版保存时它本就与 enabled 同值），缺键按生成层口径补 True
    _ab = d.get("adblock") if isinstance(d.get("adblock"), dict) else None
    if _ab is not None:
        _hk = d.get("honk") if isinstance(d.get("honk"), dict) else {}
        _sc = _hk.get("scenarios") if isinstance(_hk.get("scenarios"), dict) else {}
        _ads = bool(_sc.get("ads", True))
        if bool(_ab.get("enabled")) != _ads:
            _ab["enabled"] = _ads
            dirty = True
        if "dns" not in _ab:
            _ab["dns"] = True
            dirty = True
    _gc = d.get("groups_cfg") if isinstance(d.get("groups_cfg"), dict) else None
    if _gc is not None and any(k in _gc for k in GROUPS_CFG_DEAD):
        for k in GROUPS_CFG_DEAD:  # mihomo 时代死字段（type/lb/rr/auto/lazy），honk 版不读，清掉免得误以为能调
            _gc.pop(k, None)
        dirty = True
    if not d.get("tol_rev"):  # v9.4.43：容差旧默认 50 挡住更低延迟的节点，恰好是 50 的改成 20 一次；改过别的值不动
        h = d.get("honk") if isinstance(d.get("honk"), dict) else None
        if h is not None and h.get("tolerance") == 50:
            h["tolerance"] = TOL_DEFAULT
        gc1 = d.get("groups_cfg") if isinstance(d.get("groups_cfg"), dict) else None
        if gc1 is not None and gc1.get("tolerance") == 50:
            gc1["tolerance"] = TOL_DEFAULT
        d["tol_rev"] = 1
        dirty = True
    # 健康检查间隔迁移（600 秒，防 CF Workers 额度被 60 秒全量检查打爆）：
    # rev1（v10.2.6）恰好 60 改 600；rev2 补三处漏网——
    # ① 字符串 "60" 以前漏迁（== 60 不成立）；② honk 300 旧默认只在生成层临时当 600，
    #    用户保存 tolerance 后 300 复活生效，现落盘改 600；③ groups_cfg.interval 与
    #    honk.check_interval 分叉（预设页只写 honk、策略组页只写 groups 时）统一同步。
    # 手动 60 的区分：ci_rev 已是 1 说明迁过一次，之后再出现的 60 是用户自己改回的，不再动；
    # ci_rev=0 时 honk=60 而 groups 不是 60，是用户在 honk 页单独设的（旧默认保存会两处同写 60），保留；
    # 保存接口显式写间隔时置 ci_manual，同样保留。两处同为 60 = 旧默认，迁 600。
    _h = d.get("honk") if isinstance(d.get("honk"), dict) else None
    _gc = d.get("groups_cfg") if isinstance(d.get("groups_cfg"), dict) else None
    if _h is not None or _gc is not None:
        ci_rev = int(d.get("ci_rev") or 0)  # rev1 标记保留（旧测试/回滚兼容），rev2 另记 ci_rev2
        hv = _int_like(_h.get("check_interval")) if _h is not None else None
        gv = _int_like(_gc.get("interval")) if _gc is not None else None
        if _h is not None and "check_interval" in _h and hv is not None and _h["check_interval"] != hv:
            _h["check_interval"] = hv
            dirty = True
        if _gc is not None and "interval" in _gc and gv is not None and _gc["interval"] != gv:
            _gc["interval"] = gv
            dirty = True
        if not d.get("ci_rev2"):
            manual60 = bool(d.get("ci_manual")) or ci_rev >= 1
            if hv == 60 and gv != 60 and ci_rev == 0:
                manual60 = True  # honk 页单独设的 60（groups 没跟上），不是旧默认
            if not manual60:
                if hv == 60:
                    hv = _h["check_interval"] = 600
                    dirty = True
                if gv == 60:
                    gv = _gc["interval"] = 600
                    dirty = True
            elif ci_rev == 0 and gv == 60 and hv != 60:
                gv = _gc["interval"] = 600  # groups 的旧默认 60 仍迁，honk 的手动值随后同步覆盖
                dirty = True
            if hv == 300 and _h is not None and "tolerance" not in _h:
                hv = _h["check_interval"] = 600  # 旧预设页自动写入的 300，落盘防保存 tolerance 后复活
                dirty = True
            if hv is None and gv == 300:
                gv = _gc["interval"] = 600  # 只有 groups 的旧默认 300（策略组页无间隔输入框，非手动）
                dirty = True
            d["ci_rev"] = max(ci_rev, 1)
            d["ci_rev2"] = 1
            dirty = True
        # 两处同步：honk.check_interval 是生效处，有它以它为准写回 groups；
        # honk 没写而 groups 有值时补进 honk（旧数据只存 groups 的间隔别丢）
        if hv is not None and _gc is not None and gv != hv:
            _gc["interval"] = hv
            dirty = True
        elif hv is None and gv is not None and _h is not None:
            _h["check_interval"] = gv
            dirty = True
        ht = _int_like(_h.get("tolerance")) if _h is not None else None
        gt = _int_like(_gc.get("tolerance")) if _gc is not None else None
        if ht is not None and _gc is not None and gt != ht:
            _gc["tolerance"] = ht
            dirty = True
    # 隐私迁移待补下标记：秋风换广告+隐私 URL 后缓存还是纯广告内容、meta 却显示已更新，
    # 以前要等定时周期（interval=0 永不）。给该条目打 pending_update，schedule 立即补下、
    # 成功清标记；ab_priv_rev 保证只打一次（已升级到 ab_rev=4 的设备也补打这一次）
    if not d.get("ab_priv_rev"):
        _ab2 = d.get("adblock") if isinstance(d.get("adblock"), dict) else None
        _aw_url = next((x["url"] for x in AB_SEED if int(x.get("rev") or 0) == 4), "")
        if _ab2 is not None and isinstance(_ab2.get("lists"), list):
            for _l in _ab2["lists"]:
                if isinstance(_l, dict) and str(_l.get("url") or "") == _aw_url and not _l.get("pending_update"):
                    _l["pending_update"] = True
        d["ab_priv_rev"] = 1
        dirty = True
    # pause_prev 残留：暂停 = mode direct + pause_prev 记原模式；mode 已不是 direct
    # （恢复快照/手动切模式后残留）或 prev 本身是 direct，都是失效残留，清掉免得假显示暂停
    if d.get("pause_prev") and (d.get("mode") != "direct" or d.get("pause_prev") not in ("rule", "global")):
        d.pop("pause_prev", None)
        dirty = True
    if any(k in d for k in OLD_PW_KEYS):  # v6.8.2 起面板不再有密码：清掉旧版留下的密码字段
        for k in OLD_PW_KEYS:
            d.pop(k, None)
        dirty = True
    for s in d.get("subs") or []:  # v8.4.0 订阅的 removed：格式不对的条目去掉（旧版没有这个字段，不补）
        if isinstance(s, dict) and "removed" in s:
            v = s["removed"]
            good = list(dict.fromkeys(x for x in v if isinstance(x, str) and x)) if isinstance(v, list) else []
            if good != v:
                s["removed"] = good
                dirty = True
    for g in d.get("custom_groups") or []:  # v8.4.0 自定义组勾选的订阅节点 sub_nodes：同上
        if isinstance(g, dict) and "sub_nodes" in g:
            v = g["sub_nodes"]
            good = [{"sub": x["sub"], "name": x["name"]} for x in (v if isinstance(v, list) else [])
                    if isinstance(x, dict) and isinstance(x.get("sub"), str) and isinstance(x.get("name"), str) and x["sub"] and x["name"]]
            if good != v:
                g["sub_nodes"] = good
                dirty = True
    if not d["secret"]:
        d["secret"] = secrets.token_hex(16)
        dirty = True
    if int(d.get("schema") or 0) < SCHEMA:  # v5 → v6：地区组改名（如 🇺🇸 美国 → 🇺🇸 美国自动优选），同步所有引用
        gc0 = d["groups_cfg"]  # v6.7.3 竞技：仍是旧默认值（300 秒 / 50 ms）的改为 60 秒 / 0 ms，自己改过的保留
        if int(d.get("schema") or 0) < 9:
            if gc0.get("interval") in (None, 300):
                gc0["interval"] = 60
            if gc0.get("tolerance") in (None, 50):
                gc0["tolerance"] = 0
        migrate_names(d)  # 旧「⚖️ X负载均衡」与 v6.6.9 的「⚖️ X粘性」改指「⚖️ X哈希」（「⚖️ X轮询」已恢复，保留引用）
        d["schema"] = SCHEMA
        dirty = True
    if map_old_rr(d):
        dirty = True
    return dirty


OLD_RR = LB_PREFIX + "轮询"  # 预览 v8.10.35 / v11.6.37 第一版的跨地区「⚖️ 轮询」组，已改成各地区「⚖️ X轮询」


def map_old_rr(d):
    """引用了已撤掉的「⚖️ 轮询」时改指 🚀 节点选择：不改的话自定义组里这个成员被跳过，只剩 DIRECT 的组整组变直连，
    规则 / DNS 也只是生成时临时退回节点选择。用户自己建了同名自定义组的不动。返回改动数"""
    if any(isinstance(g, dict) and g.get("name") == OLD_RR for g in d.get("custom_groups") or []):
        return 0
    return map_refs(d, {OLD_RR: G_SEL})


def region_label(rname):
    """「🇺🇸 美国」→ (「🇺🇸」, 「美国」)"""
    flag, _, label = rname.partition(" ")
    return flag, label


def auto_name(rname, tail=AUTO_TAIL):
    """「🇯🇵 日本竞技」：url-test，始终选延迟最低的节点"""
    flag, label = region_label(rname)
    return f"{flag} {label}{tail}"


LB_KINDS = (("consistent-hashing", "哈希"), ("round-robin", "轮询"))  # 每个地区的负载均衡组「⚖️ 日本哈希」「⚖️ 日本轮询」（轮询 v8.10.35 / v11.6.37 预览恢复）
LB_DROPPED = (("sticky-sessions", "粘性"),)  # v6.6.9–v6.7.0 的粘性组，v6.7.1 移除，仅用于迁移（同期的「⚖️ X轮询」已恢复，不再迁移）
LB_ALL = dict(LB_KINDS + LB_DROPPED)


def lb_name(rname, strategy="consistent-hashing"):
    """「⚖️ 日本哈希」「⚖️ 日本轮询」（旧版还有「⚖️ 日本粘性」）"""
    return LB_PREFIX + region_label(rname)[1] + LB_ALL[strategy]


def lb_names(rname):
    return [lb_name(rname, st) for st, _ in LB_KINDS]


def lb_dropped_names(rname):
    return [lb_name(rname, st) for st, _ in LB_DROPPED]


def lb_old_name(rname):
    """v6.6.8 及以前的单个「⚖️ 日本负载均衡」组"""
    return LB_PREFIX + region_label(rname)[1] + LB_TAIL


def region_lb_set():
    return {n for r, _ in REGIONS + [(G_OTHER, None)] for n in lb_names(r)}


def legacy_map():
    """旧版策略组名 → 新名称（旧「⚖️ X负载均衡」/「⚖️ X粘性」→「⚖️ X哈希」；生成 honk 配置时这些名字再映射到地区组）"""
    m = {LEGACY_AUTO: G_AUTO}
    for rname in [r[0] for r in REGIONS] + [G_OTHER]:
        m[rname] = m[rname + AUTO_SUFFIX] = m[auto_name(rname, AUTO_TAIL_OLD)] = auto_name(rname)
        m[rname + LB_SUFFIX] = m[lb_old_name(rname)] = lb_name(rname)  # 旧单组 → 一致性哈希
        for n in lb_dropped_names(rname):
            m[n] = lb_name(rname)
    return m


def map_dns_server(x, mp):
    pol = dns_policy_of(x)
    if pol and pol in mp:
        head, _, tail = x.partition("#")
        return head + "#" + mp[pol] + tail[len(pol):]
    return x


def map_refs(d, mp, drop=()):
    """按 mp {旧名: 新名} 改写自定义规则、自定义组成员、各 DNS 列表里的策略组引用；drop 中的名字从自定义组成员里删除。返回改动数"""
    n = 0
    rules = []
    for r in d.get("rules") or []:
        parts = r.split(",")
        i = rule_policy_index(parts)
        if not r.startswith("#") and i > 0 and parts[i].strip() in mp:
            parts[i] = mp[parts[i].strip()]
            n += 1
        rules.append(",".join(parts))
    d["rules"] = rules
    for g in d.get("custom_groups") or []:
        old = list(g.get("proxies") or [])
        new = []
        for m in old:
            if m in drop:
                continue
            m = mp.get(m, m)
            if m not in new:
                new.append(m)
        if new != old:
            g["proxies"] = new
            n += 1
    dc = d.get("dns") or {}
    for k in ("direct", "proxy"):
        out = []
        for x in dc.get(k) or []:
            y = map_dns_server(x, mp)
            n += y != x
            out.append(y)
        if k in dc:
            dc[k] = out
    return n


def migrate_names(d):
    mp = legacy_map()
    return map_refs(d, {k: v for k, v in mp.items() if k != v})


_CONFIG_VERSION = [0]  # data.json 每次 save() 自增：/api/ping 用它判断配置是否变化


def config_version():
    return _CONFIG_VERSION[0]


def save(d):
    _atomic_write(DATA_FILE, json.dumps(d, ensure_ascii=False, indent=2).encode(), sync=True)
    with LOCK:  # RLock 可重入：调用方可能已持有
        _DATA_GEN[0] += 1
        _DATA_CACHE.pop("v", None)
        _CONFIG_VERSION[0] += 1


def update(fn):
    """在锁内读-改-写 data.json，返回修改前的副本（用于配置校验失败时回滚）；有实际变化时把旧版本记入配置快照。
    history.json 的全量读+写移到 LOCK 外（另用 _HISTORY_LOCK 保证原子），避免大快照拖慢写配置并阻塞其他 API。"""
    with LOCK:
        d = load()
        prev = load()  # load() 每次返回独立副本，比 deepcopy 快
        fn(d)
        save(d)
    try:
        with _HISTORY_LOCK:
            history_push(prev, d)
    except Exception as e:
        print("history error", e, flush=True)
    return prev


_HISTORY_LOCK = threading.Lock()  # history.json 读-改-写原子性（update 的全局 LOCK 之外）


HISTORY_FILE = os.path.join(PANEL_DIR, "history.json")
HISTORY_MAX = 10
# 安全字段：不进配置历史快照、恢复时保留当前值——恢复旧快照不能退回旧面板密码、
# 复活已登出的会话令牌（panel_session_revoked）、带回旧 TG token 或重新打开外网访问
# （allow_public/allow_hosts）。与 honk deadman 回滚 _SNAP_DATA_KEEP 同口径并补齐
# 会话撤销与外网开关（deadman 经 HISTORY_SKIP 并集自动同口径）
HISTORY_SECURITY_KEEP = {"panel_password", "password", "pw_hash", "pw_default",
                         "panel_session_revoked", "tg_token", "allow_public", "allow_hosts"}
HISTORY_SKIP = {"tests_rev", "sched_rev", "core", "secret", "devices", "https", "schema", "sysopt", "sysopt_orig", "sysopt_mods", "health", "health_cfg", "gh_token", "pause_prev"} | HISTORY_SECURITY_KEEP
KEY_LABEL = {"subs": "订阅", "nodes": "节点", "rules": "自定义规则", "dns": "DNS", "adblock": "广告拦截",
             "custom_groups": "自定义策略组", "groups_cfg": "地区分组", "region_groups": "地区分组",
             "ipv6": "IPv6", "bypass": "绕过设备", "mode": "代理模式", "schedule": "定时任务",
             "tests": "延迟站点", "sub_interval": "订阅间隔", "tg_token": "Telegram", "tg_chat": "Telegram", "watchdog": "看门狗",
             "log_limit": "日志上限", "gh_proxy": "GitHub 加速", "gh_mode": "GitHub 下载方式", "gh_token": "GitHub Token"}


def history_push(prev, cur):
    keys = sorted(k for k in set(prev) | set(cur) if k not in HISTORY_SKIP and prev.get(k) != cur.get(k))
    if not keys:
        return
    h = read_json(HISTORY_FILE, [])
    snap = {k: v for k, v in prev.items() if k not in HISTORY_SKIP}
    if h and h[0].get("data") == snap:
        return
    labels = []
    for k in keys:
        lb = KEY_LABEL.get(k, k)
        if lb not in labels:
            labels.append(lb)
    h.insert(0, {"id": secrets.token_hex(4), "t": int(time.time()), "changed": labels, "data": snap})
    write_json(HISTORY_FILE, h[:HISTORY_MAX])


def read_json(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return default


def write_json(path, obj, mode=0o600):
    """原子写 JSON。默认 600：经此函数落盘的文件多含订阅/节点等敏感信息，路由器本地非 root 用户不应可读"""
    _atomic_write(path, json.dumps(obj, ensure_ascii=False).encode(), mode)


def safe(name):
    return re.sub(r"[^\\w\\-]", "_", name) or "sub"


def rs_file(name):
    """规则集缓存文件名主体：safe(名) + 名字的短哈希。以前只用 safe(名)，名字只差符号的两个规则集
    （「国外.规则」与「国外_规则」）共用一个缓存文件，后下载的覆盖先下载的，两条规则按同一份列表分流"""
    return f"{safe(name)}_{hashlib.sha1(name.encode('utf-8')).hexdigest()[:8]}"

'''
_SRC['shunt.links'] = '''"""单节点链接解析"""
import base64, ipaddress, json, re
from urllib.parse import parse_qs, unquote, urlsplit

from .base import (
    AUTO_SUFFIX, AUTO_TAIL_OLD, BUILTIN_POLICIES, G_AUTO, G_DIRECT, G_MANUAL, G_OTHER, G_SEL, LB_SUFFIX, LEGACY_AUTO, REGIONS, SIDE_GROUPS
)
from .data import auto_name, lb_dropped_names, lb_names, lb_old_name
from .yaml_lite import text_lines
def b64d(s):
    s = s.strip().replace("-", "+").replace("_", "/")
    s += "=" * (-len(s) % 4)
    return base64.b64decode(s).decode("utf-8", "ignore")


def q1(qs, *keys, default=""):
    for k in keys:
        if qs.get(k) and qs[k][0] != "":
            return qs[k][0]
    return default


def truthy(v):
    return str(v).lower() in ("1", "true", "yes")


def host_port(netloc, default_port=None):
    """返回 (host, port_spec)，兼容 [IPv6]:port 与 hy2 的多端口 443,2000-3000。
    default_port：协议规定端口可省略时（hysteria2 默认 443）没写端口用它"""
    hp = netloc.rpartition("@")[2]
    if default_port:
        m = re.fullmatch(r"\\[([0-9A-Fa-f:.]+)\\]", hp) or re.fullmatch(r"([^:\\[\\]]+)", hp)
        if m:
            return m.group(1), str(default_port)
    m = re.fullmatch(r"\\[([0-9A-Fa-f:.]+)\\]:([\\d,\\-]+)", hp) or re.fullmatch(r"([^:\\[\\]]+):([\\d,\\-]+)", hp)
    if not m:
        raise ValueError("服务器地址或端口无效")
    return m.group(1), m.group(2)


def common_tls(p, qs, sni_key="servername"):
    sni = q1(qs, "sni", "peer", "serverName")
    if sni:
        p[sni_key] = sni
    alpn = q1(qs, "alpn")
    if alpn:
        p["alpn"] = [a for a in alpn.split(",") if a]
    fp = q1(qs, "fp")
    if fp:
        p["client-fingerprint"] = fp
    if truthy(q1(qs, "allowInsecure", "insecure", "allow_insecure", "skip-cert-verify")):
        p["skip-cert-verify"] = True


def transport(p, net, qs):
    net = (net or "tcp").lower()
    host, path = q1(qs, "host"), q1(qs, "path")
    if net in ("ws", "httpupgrade"):
        p["network"] = "ws"
        o = {"path": path or "/"}
        if host:
            o["headers"] = {"Host": host}
        if net == "httpupgrade":
            o["v2ray-http-upgrade"] = True
        p["ws-opts"] = o
    elif net == "grpc":
        p["network"] = "grpc"
        p["grpc-opts"] = {"grpc-service-name": q1(qs, "serviceName", "path")}
    elif net in ("h2", "http"):
        p["network"] = "h2"
        o = {"path": path or "/"}
        if host:
            o["host"] = host.split(",")
        p["h2-opts"] = o
    elif net == "tcp":
        if q1(qs, "headerType") == "http":
            p["network"] = "http"
            o = {"path": [path or "/"]}
            if host:
                o["headers"] = {"Host": host.split(",")}
            p["http-opts"] = o
    else:
        raise ValueError(f"不支持的传输方式 {net}")


def link_parts(line, first_port=False, default_port=None):
    """URL 形式的链接 → (查询参数, 主机, 端口, 名称, 用户名, 密码)；first_port：端口范围只取第一个"""
    u = urlsplit(line)
    host, port = host_port(u.netloc, default_port)
    if first_port:
        port = re.split(r"[,\\-]", port)[0]
    pw = unquote(u.password) if u.password is not None else None
    return parse_qs(u.query), host, port, unquote(u.fragment), unquote(u.username or ""), pw


def _secret(user, pw):
    """userinfo 整体作为密码：「pa:ss@host」里没转义的冒号属于密码本身"""
    return user + (":" + pw if pw is not None else "")


def parse_vmess(line):
    j = json.loads(b64d(line[8:].split("#")[0]))
    p = {"name": str(j.get("ps") or ""), "type": "vmess", "server": j["add"], "port": int(j["port"]),
         "uuid": j["id"], "alterId": int(j.get("aid") or 0), "cipher": j.get("scy") or "auto", "udp": True}
    if j.get("tls") in ("tls", True):
        p["tls"] = True
        sni = j.get("sni") or j.get("host")
        if sni:
            p["servername"] = sni
        if j.get("alpn"):
            p["alpn"] = str(j["alpn"]).split(",")
        if j.get("fp"):
            p["client-fingerprint"] = j["fp"]
        if truthy(j.get("allowInsecure") or j.get("skip-cert-verify") or ""):
            p["skip-cert-verify"] = True
    qs = {k: [str(j.get(f) or "")] for k, f in (("path", "path"), ("host", "host"), ("serviceName", "path"), ("headerType", "type"))}
    transport(p, j.get("net") or "tcp", qs)
    return p


def parse_ss(line):
    body, _, frag = line[5:].partition("#")
    if "@" in body:
        userinfo, _, rest = body.rpartition("@")
        userinfo = unquote(userinfo)
        if ":" not in userinfo:
            userinfo = b64d(userinfo)
    else:  # 旧格式 ss://base64(method:pass@host:port)
        b, sep, qpart = body.partition("?")
        dec = b64d(b.rstrip("/"))
        userinfo, _, hp = dec.rpartition("@")
        rest = hp + (sep + qpart if qpart else "")
    method, _, password = userinfo.partition(":")
    u = urlsplit("ss://x@" + rest)
    host, port = host_port(u.netloc)
    p = {"name": unquote(frag), "type": "ss", "server": host, "port": int(port), "cipher": method,
         "password": password, "udp": True}
    plugin = q1(parse_qs(u.query), "plugin")
    if plugin:
        parts = plugin.split(";")
        opts = dict((x.split("=", 1) + [""])[:2] for x in parts[1:])
        if parts[0] in ("obfs-local", "simple-obfs", "obfs"):
            p["plugin"] = "obfs"
            p["plugin-opts"] = {"mode": opts.get("obfs", "http"), "host": opts.get("obfs-host", "bing.com")}
        elif parts[0] == "v2ray-plugin":
            p["plugin"] = "v2ray-plugin"
            p["plugin-opts"] = {"mode": opts.get("mode", "websocket"), "host": opts.get("host", ""),
                                "path": opts.get("path", "/"), "tls": "tls" in opts}
        else:
            raise ValueError(f"不支持的 ss 插件 {parts[0]}")
    return p


def parse_vless(line):
    qs, host, port, name, user, pw = link_parts(line)
    p = {"name": name, "type": "vless", "server": host, "port": int(port), "uuid": user, "udp": True}
    sec = q1(qs, "security")
    if sec in ("tls", "reality", "xtls"):
        p["tls"] = True
        common_tls(p, qs)
    if sec == "reality":
        p["reality-opts"] = {"public-key": q1(qs, "pbk"), "short-id": q1(qs, "sid")}
        p.setdefault("client-fingerprint", "chrome")
    flow = q1(qs, "flow")
    if flow:
        p["flow"] = flow
    enc = q1(qs, "encryption")
    if enc and enc != "none":
        p["encryption"] = enc
    transport(p, q1(qs, "type"), qs)
    return p


def parse_trojan(line):
    qs, host, port, name, user, pw = link_parts(line)
    # 密码里的「:」没转义时 urlsplit 会把它拆成用户名 + 密码：以前只取冒号前半段，节点密码错误连不上
    p = {"name": name, "type": "trojan", "server": host, "port": int(port), "password": _secret(user, pw), "udp": True}
    common_tls(p, qs, "sni")
    if q1(qs, "security") == "reality":  # trojan + REALITY（v2rayN / Xray 写法与 vless 相同）：以前丢掉 pbk / sid 当普通 TLS，节点连不上
        p["reality-opts"] = {"public-key": q1(qs, "pbk"), "short-id": q1(qs, "sid")}
        p.setdefault("client-fingerprint", "chrome")
    transport(p, q1(qs, "type"), qs)
    return p


def parse_hysteria2(line):
    # hysteria2 URI 规范：端口可省略，默认 443（以前报「服务器地址或端口无效」）
    qs, host, port, name, user, pw = link_parts(line, default_port=443)
    auth = _secret(user, pw)
    first = re.split(r"[,\\-]", port)[0]
    p = {"name": name, "type": "hysteria2", "server": host, "port": int(first), "password": auth, "udp": True}
    if not port.isdigit():
        p["ports"] = port
    # 端口跳跃：hy2://…@host:443?mport=20000-30000（v2rayN / NekoBox 写法），主端口照旧用 443
    mport = re.sub(r"\\s+", "", q1(qs, "mport", "ports") or "")
    if mport and re.fullmatch(r"\\d+(?:[-:]\\d+)?(?:,\\d+(?:[-:]\\d+)?)*", mport):
        p["ports"] = mport.replace(":", "-")  # Clash 认「a-b」
    hop = q1(qs, "hop_interval", "hopInterval", "hop-interval")
    if hop and re.match(r"\\s*\\d+", hop):
        p["hop-interval"] = int(re.match(r"\\s*(\\d+)", hop).group(1))
    common_tls(p, qs, "sni")
    p.pop("client-fingerprint", None)
    obfs = q1(qs, "obfs")
    if obfs and obfs != "none":
        p["obfs"] = obfs
        p["obfs-password"] = q1(qs, "obfs-password")
    return p


def parse_tuic(line):
    qs, host, port, name, user, pw = link_parts(line)
    p = {"name": name, "type": "tuic", "server": host, "port": int(port), "uuid": user, "password": pw or "",
         "udp": True, "alpn": ["h3"]}
    common_tls(p, qs, "sni")
    p.pop("client-fingerprint", None)
    p["congestion-controller"] = q1(qs, "congestion_control", "congestion-control", default="bbr")
    p["udp-relay-mode"] = q1(qs, "udp_relay_mode", "udp-relay-mode", default="native")
    if truthy(q1(qs, "disable_sni")):
        p["disable-sni"] = True
    return p


def parse_anytls(line):
    qs, host, port, name, user, pw = link_parts(line, first_port=True)
    p = {"name": name, "type": "anytls", "server": host, "port": int(port), "password": _secret(user, pw), "udp": True}
    common_tls(p, qs, "sni")
    return p


def parse_hysteria(line):
    qs, host, port, name, user, pw = link_parts(line, first_port=True)
    p = {"name": name, "type": "hysteria", "server": host, "port": int(port), "udp": True,
         "up": q1(qs, "upmbps", "up", default="10"), "down": q1(qs, "downmbps", "down", default="50")}
    auth = q1(qs, "auth", "auth_str") or user
    if auth:
        p["auth-str"] = auth
    if q1(qs, "obfsParam", "obfs-password", "obfs"):
        p["obfs"] = q1(qs, "obfsParam", "obfs-password", "obfs")
    common_tls(p, qs, "sni")
    p.pop("client-fingerprint", None)
    return p


def parse_juicity(line):
    qs, host, port, name, user, pw = link_parts(line)
    p = {"name": name, "type": "juicity", "server": host, "port": int(port), "uuid": user, "password": pw or "",
         "udp": True}
    common_tls(p, qs, "sni")
    p.pop("client-fingerprint", None)
    if q1(qs, "congestion_control", "congestion-control"):
        p["congestion-controller"] = q1(qs, "congestion_control", "congestion-control")
    return p


def parse_socks(line):
    qs, host, port, name, user, pw = link_parts(line, first_port=True)
    if pw is None and user and ":" not in user:  # socks://base64(user:pass)@host:port
        # 只有解出来确实是「user:pass」才按 Base64 处理：以前只要能解码就用，socks5://user@host 这类只带用户名的链接
        # （user、abcd 等长度是 4 的倍数的名字都能当 Base64 解）用户名变成乱码，节点认证失败
        try:
            dec = b64d(user)
        except ValueError:
            dec = ""
        if ":" in dec and dec.isprintable():
            user, _, pw = dec.partition(":")
    p = {"name": name, "type": "socks5", "server": host, "port": int(port), "udp": True}
    if user:
        p["username"], p["password"] = user, pw or ""
    return p


def parse_wireguard(line):
    """wireguard://私钥@endpoint:端口?publickey=&address=172.16.0.2/32&mtu=&keepalive=（beta.8 单 peer）。
    入口即校验 host/端口/address/mtu：坏链接在导入时报错，不存进去生成配置时毒化整份"""
    qs, host, port, name, user, pw = link_parts(line)
    priv = user or q1(qs, "privatekey", "private-key", "privateKey")
    pub = q1(qs, "publickey", "public-key", "publicKey")
    addr = q1(qs, "address")
    if not host or not priv or not pub or not addr:
        raise ValueError("WireGuard 链接缺 endpoint / 私钥 / publickey / address（隧道地址）")
    try:
        port_n = int(port)
    except (TypeError, ValueError):
        raise ValueError("WireGuard 端口无效")
    if not 1 <= port_n <= 65535:
        raise ValueError("WireGuard 端口超出范围 1-65535")
    addrs = []
    for x in [y.strip() for y in addr.split(",") if y.strip()]:
        try:
            iface = ipaddress.ip_interface(x if "/" in x else x + ("/128" if ":" in x else "/32"))
        except ValueError:
            raise ValueError(f"WireGuard address 无效：{x}")
        addrs.append(f"{iface.ip}/{iface.network.prefixlen}")
    if not addrs:
        raise ValueError("WireGuard 链接缺 address（隧道地址）")
    p = {"name": name, "type": "wireguard", "server": host, "port": port_n, "udp": True,
         "private-key": priv, "public-key": pub, "address": ",".join(addrs)}
    if q1(qs, "presharedkey", "preshared-key", "presharedKey"):
        p["preshared-key"] = q1(qs, "presharedkey", "preshared-key", "presharedKey")
    if q1(qs, "allowedips", "allowed-ips", "allowedIps"):
        p["allowed-ips"] = q1(qs, "allowedips", "allowed-ips", "allowedIps")
    for key, label, lo, hi in (("mtu", "mtu", 576, 9000), ("keepalive", "keepalive", 0, 3600)):
        if q1(qs, key):
            try:
                v = int(q1(qs, key))
            except ValueError:
                raise ValueError(f"WireGuard {label} 无效")
            if not lo <= v <= hi:
                raise ValueError(f"WireGuard {label} 超出范围 {lo}-{hi}")
            p[key] = v
    if q1(qs, "reserved"):
        p["reserved"] = q1(qs, "reserved")
    if q1(qs, "udp").lower() == "false":
        p["udp"] = False
    return p


LINK_PARSERS = {"wireguard": parse_wireguard, "wg": parse_wireguard, "vmess": parse_vmess, "ss": parse_ss, "vless": parse_vless, "trojan": parse_trojan, "hysteria2": parse_hysteria2,
                "hy2": parse_hysteria2, "tuic": parse_tuic, "anytls": parse_anytls, "hysteria": parse_hysteria, "hy": parse_hysteria,
                "juicity": parse_juicity,
                "socks": parse_socks, "socks5": parse_socks, "socks5h": parse_socks}


def parse_link(line):
    line = line.strip()
    scheme = line.split("://", 1)[0].lower()
    if scheme not in LINK_PARSERS:
        raise ValueError(f"不支持的链接类型 {scheme}://")
    return LINK_PARSERS[scheme](line)


def add_links(text, existing, d=None):
    """解析多行链接，返回 (新增节点列表, 错误列表)；节点名自动去重"""
    taken = {n["proxy"]["name"] for n in existing} | reserved_names(d)
    out, errs = [], []
    for i, line in enumerate([x.strip() for x in text_lines(text) if x.strip()], 1):
        try:
            p = parse_link(line)
            if not p.get("server") or not p.get("port"):
                raise ValueError("缺少服务器或端口")
            base = (p.get("name") or f"{p['type']}-{p['server']}:{p['port']}").strip()
            name, k = base, 2
            while name in taken:
                name, k = f"{base} ({k})", k + 1
            p["name"] = name
            taken.add(name)
            out.append({"link": line, "proxy": p})
        except Exception as e:
            errs.append(f"第 {i} 行：{e}")
    return out, errs


def reserved_names(d=None):
    regs = [r[0] for r in REGIONS] + [G_OTHER]
    out = {G_SEL, G_AUTO, G_MANUAL, G_DIRECT, LEGACY_AUTO, "GLOBAL"} | set(SIDE_GROUPS) | BUILTIN_POLICIES
    for r in regs:
        out |= {r, r + LB_SUFFIX, r + AUTO_SUFFIX, auto_name(r), auto_name(r, AUTO_TAIL_OLD), lb_old_name(r), *lb_names(r), *lb_dropped_names(r)}
    if d:
        out |= {g["name"] for g in d.get("custom_groups") or []}
    return out


# ---------------------------------------------------------------- 节点风险提示
# 明文 ws：WebSocket 帧完全暴露在链路上，路径上的任何人都能注入控制帧 / 数据帧（mihomo PR #3528 一类的
# 「声明超大控制帧耗尽内存」攻击就要求能往连接里写帧：明文 ws 或跳过证书校验的 wss 时，中间人也能做到）；
# 跳过证书校验：TLS 形同虚设，可被中间人解密 / 篡改。只做提示，不改节点、不删节点
RISK_TEXT = {"ws_plain": "明文 WebSocket（无 TLS），链路上可被窥探和注入", "insecure": "跳过证书校验，可被中间人劫持"}
_INSECURE_KEYS = ("allowInsecure", "allowinsecure", "insecure", "allow_insecure", "skip-cert-verify", "skipCertVerify", "skip_cert_verify")


def node_risk(uri):
    """节点分享链接（面板交给 honk 的 URI）→ 风险代码列表：ws_plain 明文 ws、insecure 跳过证书校验。解析不了返回 []"""
    uri = str(uri or "").strip()
    scheme = uri.split("://", 1)[0].lower() if "://" in uri else ""
    if not scheme:
        return []
    out = []
    try:
        if scheme == "vmess":
            raw = uri[8:].split("#", 1)[0].strip()
            j = json.loads(b64d(raw)) if raw else {}
            if not isinstance(j, dict):
                return []
            net = str(j.get("net") or "").lower()
            tls = str(j.get("tls") or j.get("security") or "").lower()
            if net in ("ws", "websocket") and tls in ("", "none", "0", "false"):
                out.append("ws_plain")
            if tls not in ("", "none") and any(truthy(j.get(k)) for k in _INSECURE_KEYS):
                out.append("insecure")
            return out
        sp = urlsplit(uri)
        qs = parse_qs(sp.query)
        if scheme == "ss":
            pl = unquote(q1(qs, "plugin")).split(";")
            if pl and pl[0] in ("v2ray-plugin", "gost-plugin"):
                opts = {x.split("=", 1)[0]: (x.split("=", 1)[1] if "=" in x else "1") for x in pl[1:] if x}
                if opts.get("mode", "websocket") == "websocket" and not truthy(opts.get("tls", "")):
                    out.append("ws_plain")
                if truthy(opts.get("tls", "")) and any(truthy(opts.get(k, "")) for k in ("skip-cert-verify", "insecure", "allowInsecure")):
                    out.append("insecure")
            return out
        net = q1(qs, "type", "net", "transport").lower()
        sec = q1(qs, "security").lower()
        if not sec and scheme == "trojan":
            sec = "tls"  # trojan 默认 TLS
        if not sec and truthy(q1(qs, "tls")):
            sec = "tls"
        if net in ("ws", "websocket") and sec in ("", "none"):
            out.append("ws_plain")
        tls_like = sec not in ("", "none") or scheme in ("hysteria2", "hy2", "hysteria", "tuic", "juicity", "anytls")
        if tls_like and sec != "reality" and any(truthy(q1(qs, k)) for k in _INSECURE_KEYS):
            out.append("insecure")
    except (ValueError, TypeError, UnicodeError):
        return out
    return out
'''
_SRC['shunt.ruleutil'] = '''"""规则工具（叶子模块）：规则解析/校验纯函数与常量。

只依赖 base、os、re。
"""
import ipaddress
import re


DOMAIN_RX = re.compile(r"^(?=.{1,253}$)(?:[a-z0-9_](?:[a-z0-9_\\-]{0,61}[a-z0-9_])?\\.)+(?:[a-z]{2,63}|xn--[a-z0-9\\-]{1,59})$")

# 隐私列表（秋风广告+隐私等）会拦的字节安全 SDK 域名：与 base.AB_VIDEO_ALLOW 同级守卫放行，
# 否则抖音类 App 可能异常。base.py 不在本轮负责范围，先在这里叠加，honk/adblock 两层都引用
AB_PRIVACY_ALLOW = ("mssdk.zijieapi.com", "mssdk.volces.com")

# 面板自己生成 / 服务集用到的 geosite 类别：自定义规则写了不在此列、也不是 category-*/geolocation-*
# 的名字时只警告（可能是拼写错误，也可能是 GEO 数据里的冷门类别，面板无法离线核实，不拒绝保存）
KNOWN_GEOSITE = frozenset("""
private cn lan google telegram youtube netflix disney spotify bahamut steam steam@cn microsoft microsoft@cn
onedrive apple apple-cn amazon facebook twitter instagram tiktok bilibili github docker cloudflare reddit
blizzard nintendo epicgames line twitch whatsapp discord openai anthropic google-gemini category-ads-all
category-ai-cn category-ai-!cn category-games@cn geolocation-cn geolocation-!cn
""".split())


_DOTS = str.maketrans({"\\u3002": ".", "\\uff0e": ".", "\\uff61": "."})  # 中文句号「。」、全角「．」、半角「｡」都当成点


def idna_domain(x):
    """中文 / 国际化域名 → punycode（xn--…）：「中国.cn」→「xn--fiqs8s.cn」。
    两个内核和 DNS 收到的查询都是 punycode 形式，以前原样写进规则 / 广告拦截列表，永远命中不了。
    保留前缀「+.」「*.」「.」和通配标签（*、?）；纯 ASCII 原样返回（只转小写由调用方决定）；转换失败返回原值。
    先去掉首尾空白：以前「 中国.cn」把空格当成第一个标签的一部分编码，得到「xn-- -….cn」这种永远命中不了的值"""
    if not isinstance(x, str):
        return x
    x = x.strip()
    if x.isascii():
        return x
    s = x.translate(_DOTS)
    if s.isascii():
        return s
    out = []
    for lab in s.split("."):
        if lab.isascii():
            out.append(lab)
            continue
        try:
            out.append(lab.lower().encode("idna").decode("ascii"))
        except (UnicodeError, ValueError):
            return x
    return ".".join(out)


# 行内注释：规则后面跟「空白 + # 或 !」的部分（「DOMAIN,a.com,DIRECT # 说明」「||a.com^ ! 说明」）。
# 要求前面有空白：DOMAIN-REGEX 里的「(?!…)」、AdGuard 的「##」元素隐藏规则不受影响
INLINE_COMMENT_RX = re.compile(r"\\s+[#!].*$")
# 值本身是正则 / 路径 / 任意文本的规则类型：值里的「 #」「 !」是值的一部分（「DOMAIN-REGEX,^a #b$」
# 「PROCESS-PATH,C:\\\\My App !\\\\x.exe」），只去掉值后面（策略 / 参数部分）的注释
VERBATIM_TYPES = frozenset(("DOMAIN-REGEX", "PROCESS-PATH", "PROCESS-PATH-REGEX", "PROCESS-NAME", "PROCESS-NAME-REGEX",
                            "URL-REGEX", "USER-AGENT", "IN-NAME", "IN-USER"))


_POLICY_BAD = set("\\\\^$*+?{}[]|")  # 策略名里不会出现的正则元字符：「3}」「b)$」之类是正则被逗号拆开的一段，不是策略
_BUILTIN_POL = frozenset(("DIRECT", "REJECT", "REJECT-DROP", "PASS", "COMPATIBLE", "GLOBAL"))


def _policy_like(pol, policies=None):
    """pol 是否像一个策略名：给了现有策略名集合就只认集合里的（和内置策略），否则只要不像正则的一段"""
    if not pol:
        return False
    if pol.upper() in _BUILTIN_POL:
        return True
    if policies is not None:
        return pol in policies
    return not (_POLICY_BAD & set(pol))


def _comment_floor(s, policies=None):
    """注释最早可以从哪个位置开始。
    值原样保留的规则类型（DOMAIN-REGEX 等）：值本身可能带逗号（「^a{1,3}$」），按第二个逗号算值的结尾会把值里的
    「 #…」当成注释。现在只认跟在策略字段后面的注释：从左到右找「空白 + # / !」，它前面那段按逗号拆开后
    （去掉末尾 no-resolve / src）至少是「类型,值,策略」、且最后一项像策略名（见 _policy_like）时才算注释；
    都不是就不去注释（返回行尾）。逻辑规则返回匹配部分的「)」之后（子规则里可能有 DOMAIN-REGEX），其他返回 0"""
    t = s[1:].lstrip() if s.startswith("-") else s  # YAML 列表项「- DOMAIN-REGEX,…」
    off = len(s) - len(t)
    if LOGICAL_RX.match(t):
        e = _logical_end(t)
        return off + e + 1 if e >= 0 else 0
    i = t.find(",")
    if i < 0 or t[:i].strip().strip("'\\"").upper() not in VERBATIM_TYPES:
        return 0
    for m in re.finditer(r"\\s+[#!]", t[i + 1:]):
        pos = i + 1 + m.start()
        parts = t[:pos].split(",")
        k = rule_policy_index(parts)
        if k >= 2 and ",".join(parts[1:k]).strip() and _policy_like(parts[k].strip().strip("'\\""), policies):
            return off + pos
    return len(s)


def strip_comment(line, policies=None):
    """去掉行内注释，保留规则本身。整行注释（# / ! 开头）原样返回，由调用方跳过。
    DOMAIN-REGEX / PROCESS-PATH 等规则的值里的「 #」「 !」不当注释（以前正则 / 路径被截断，规则改了意思或配置加载失败），
    值里带逗号（「DOMAIN-REGEX,^a{1,3} #b$,DIRECT」）同样保留。policies：现有策略名集合（可选），给了时更准"""
    s = line.strip()
    if not s or s[0] in "#!":
        return s
    m = INLINE_COMMENT_RX.search(s, _comment_floor(s, policies))
    return s[:m.start()] if m else s


def rule_policy_index(parts):
    i = len(parts) - 1
    while i > 0 and parts[i].strip().lower() in ("no-resolve", "src"):
        i -= 1
    return i


LOGICAL_RX = re.compile(r"^\\s*(?:AND|OR|NOT)\\s*,\\s*\\(", re.I)
RULE_FLAGS = ("no-resolve", "src")


def _logical_end(s):
    """逻辑规则「AND,(...)」里第一个「(」对应的「)」的位置；括号不配对返回 -1"""
    depth = 0
    for j in range(s.find("("), len(s)):
        if s[j] == "(":
            depth += 1
        elif s[j] == ")":
            depth -= 1
            if depth == 0:
                return j
    return -1


def split_rule(rule):
    """规则 → (匹配部分, 策略, 末尾参数列表)。策略是去掉末尾 no-resolve / src 后的最后一项。
    逻辑规则按匹配部分的括号收尾来拆（策略名本身可能带括号，如节点「HK(IPLC)」）。逻辑规则没写策略时策略为空"""
    s = rule.strip()
    if LOGICAL_RX.match(s):
        e = _logical_end(s)
        if e < 0:
            return s, "", []
        tail = [x.strip() for x in s[e + 1:].split(",")[1:]] if s[e + 1:].lstrip().startswith(",") else []
        i = len(tail)
        while i > 0 and tail[i - 1].lower() in RULE_FLAGS:
            i -= 1
        return s[:e + 1], (tail[i - 1] if i else ""), tail[i:]
    parts = s.split(",")
    i = rule_policy_index(parts)
    return ",".join(parts[:i]), parts[i].strip() if i > 0 else "", [x.strip() for x in parts[i + 1:]]


# 「类型,值,策略」中值后面必须跟策略的规则类型（MATCH / 逻辑规则除外）
RULE_TYPES = frozenset("""DOMAIN DOMAIN-SUFFIX DOMAIN-KEYWORD DOMAIN-REGEX DOMAIN-WILDCARD GEOSITE GEOIP IP-CIDR IP-CIDR6 IP-SUFFIX
IP-ASN SRC-GEOIP SRC-IP-ASN SRC-IP-CIDR SRC-IP-SUFFIX DST-PORT SRC-PORT IN-PORT IN-TYPE IN-USER IN-NAME PROCESS-NAME
PROCESS-PATH PROCESS-NAME-REGEX PROCESS-PATH-REGEX UID NETWORK DSCP RULE-SET USER-AGENT URL-REGEX""".split())


def complete_rule(rule, default):
    """「DOMAIN-SUFFIX,a.com」「IP-CIDR,1.2.3.4/32,no-resolve」这类没写目标策略的规则补上 default。
    以前会把值（a.com）当成策略名：保存时报「策略不存在」，备份恢复 / 手改 data.json 的则被换成节点选择、值丢失"""
    s = rule.strip()
    if not s or s.startswith("#"):
        return rule
    parts = s.split(",")
    if parts[0].strip().upper() in RULE_TYPES and rule_policy_index(parts) <= 1 and len(parts) >= 2 and parts[1].strip():
        parts.insert(2, default)
        return ",".join(parts)
    return rule


# 规则（含逻辑规则的子规则）里域名类条件的值：「DOMAIN-SUFFIX,中国.cn」「(DOMAIN,例子.测试)」
_IDN_SUB_RX = re.compile(r"((?:^|\\()\\s*DOMAIN(?:-SUFFIX|-WILDCARD)?\\s*,\\s*)([^,()]+)", re.I)


def norm_rule(rule, policies=None):
    """规范化自定义规则里两种内核都会「静默不生效」的写法（v8.4.15）：
    - DOMAIN-SUFFIX 的值带前导「.」「+.」「*.」：按字面匹配永远命中不了
      → 去掉前缀（后缀规则本来就含域名自身及所有子域）
    - DOMAIN 的值以「+.」「.」开头：同样永不命中 → 改成 DOMAIN-SUFFIX
    - IP-CIDR / IP-CIDR6 / SRC-IP-CIDR 只写了单个 IP（没有 /前缀）：配置校验失败
      → 补 /32 或 /128
    - 逻辑规则（AND / OR / NOT）末尾的「,no-resolve」「,src」：最后一项会被当策略，配置加载失败
      → 去掉（逻辑规则的 no-resolve 要写在子规则里，如 (IP-CIDR,1.2.3.0/24,no-resolve)）
    - 行内注释（「DOMAIN,a.com,DIRECT # 说明」）：去掉注释保留规则。以前注释被当成策略名的一部分，规则被换成节点选择
    - DOMAIN / DOMAIN-SUFFIX / DOMAIN-WILDCARD 的中文域名转成 punycode（两个内核按 xn-- 形式匹配）
    其余逻辑规则、注释、空行原样返回。
    policies：现有策略名集合。策略名本身带「 #」「 !」（节点「香港 #1」、组「Netflix !」）时整条按原样保留，
    不当成行内注释截掉（以前截成「香港」，策略不存在：保存报错 / 已保存的规则被换成节点选择）"""
    s = rule.strip()
    if not s or s.startswith("#"):
        return rule
    c = strip_comment(s, set(policies) if policies else None)
    if c != s and not (policies and split_rule(s)[1] in policies):
        s = rule = c
    if not s.isascii():
        s = rule = _IDN_SUB_RX.sub(lambda m: m.group(1) + idna_domain(m.group(2)), s)
    if LOGICAL_RX.match(s):
        body, pol, flags = split_rule(s)
        return f"{body},{pol}" if flags and pol else rule
    parts = s.split(",")
    if len(parts) < 2:
        return rule
    typ, val = parts[0].strip().upper(), parts[1].strip()
    if typ == "DOMAIN" and val.startswith(("+.", ".")) and val.lstrip("+.").strip():
        parts[0], typ = "DOMAIN-SUFFIX", "DOMAIN-SUFFIX"
    if typ == "DOMAIN-SUFFIX":
        v = val
        while v.startswith(("+.", "*.", ".")):
            v = v[2:] if v[:2] in ("+.", "*.") else v[1:]
        if v and v != val:
            parts[1] = v
    elif typ in ("IP-CIDR", "IP-CIDR6", "SRC-IP-CIDR") and "/" not in val:
        try:
            ip = ipaddress.ip_address(val.strip("[]"))
            parts[1] = f"{ip}/{32 if ip.version == 4 else 128}"
        except ValueError:
            pass
    return ",".join(parts)


def dns_policy_of(server):
    _, sep, tail = server.partition("#")
    if not sep:
        return ""
    # "#节点" 或 "#节点&h3=true" 之类的参数
    return tail.split("&")[0] if "=" not in tail.split("&")[0] else ""


def _mh_domain(x):
    """域名通配（+.a.com / *.a.com / a.*.com / img?.a.com）→ (dae 字段, 值)；中文域名转成 punycode"""
    x = idna_domain(x.strip()).lower()
    pre = ""
    if x.startswith("+."):  # 自身及所有子域
        x, pre = x[2:], r"(?:[^.]+\\.)*"
    elif x.startswith("."):  # 只匹配子域（不含自身）
        x, pre = x[1:], r"(?:[^.]+\\.)+"
    if "*" in x or "?" in x:  # 含通配：只能用正则，否则 domain_suffix 会把「stun.*.*」当成字面量，永远匹配不到
        # ? 匹配一个字符（DOMAIN-WILDCARD 语义，如 img?.a.com）
        return "domain_regex", "^" + pre + re.escape(x).replace(r"\\*", r"[^.]+").replace(r"\\?", r"[^.]") + "$"
    if pre:
        return "domain_suffix", x if pre.endswith("*") else "." + x
    return "domain", x


def _wildcard_regex(x):
    """DOMAIN-WILDCARD 的值 → 正则：「*」匹配任意个字符（含「.」），「?」匹配一个字符：
    *.google.com 也命中 a.b.google.com"""
    x = x.strip().lower()
    return "^" + re.escape(x).replace(r"\\*", ".*").replace(r"\\?", ".") + "$"


def _rs_tag(kind, name):
    return f"{kind}-{name}".lower() if kind in ("geosite", "geoip") else name


# 广告拦截列表的生效范围：all 全部流量；cn 只拦国内直连的域名（geosite:cn）；proxy 只拦国外代理的域名（非 geosite:cn）。
# 限定范围的列表只在路由层拦截，不进 DNS 层（与旧版口径一致）
AB_SCOPES = ("all", "cn", "proxy")
AB_SCOPE_COND = {"cn": "(GEOSITE,cn)", "proxy": "(NOT,((GEOSITE,cn)))"}


_AB_HOSTS_IPS = frozenset(("0.0.0.0", "127.0.0.1", "::1", "::", "255.255.255.255"))


def parse_ab_domain(x):
    """自定义黑/白名单一条 → [(域名, 是否@@放行, 是否$important, 是否精确)]；认不出返回 []。
    支持 plain 域名、+. / *. / . 前缀、ABP 的 ||a.com^ / |a.com^ / @@||a.com^$important、
    hosts 的「0.0.0.0 a.com b.com」、Clash 的 DOMAIN-SUFFIX,a.com / DOMAIN,a.com、URL 写法。
    带无法等价表达的 $修饰符（$client= 等）、元素隐藏（##）、通配中间标签的返回 []，由调用方跳过，
    不再把「||ads.com^」「0.0.0.0 ads.com」整条静默丢掉（以前清洗只认裸域名）。"""
    s = str(x or "").strip()
    if not s or s[0] in "!#" or "##" in s or "#@#" in s:
        return []
    s = strip_comment(s)
    if not s:
        return []
    low = s.lower()
    m = re.match(r"^(domain-suffix|domain)\\s*,\\s*([^,]+)(?:,.*)?$", low)
    if m:
        d = idna_domain(m.group(2).strip().strip("'\\"")).lower()
        return [(d, False, False, m.group(1) == "domain")] if DOMAIN_RX.match(d) else []
    parts = s.split()
    if len(parts) >= 2 and parts[0] in _AB_HOSTS_IPS:  # hosts 写法：一行可多个域名
        out = []
        for h in parts[1:]:
            d = idna_domain(h.strip().strip("'\\"")).lower()
            if DOMAIN_RX.match(d):
                out.append((d, False, False, False))
        return out
    allow = low.startswith("@@")
    if allow:
        s = s[2:].strip()
        low = s.lower()
    important = False
    if "$" in s:
        s, _, mods = s.partition("$")
        mset = {m.strip().lower() for m in mods.split(",") if m.strip()}
        mset = {m for m in mset if not m.startswith("dnsrewrite=ad-block")}
        if mset - {"important"}:
            return []
        important = "important" in mset
    exact = False
    if s.startswith("||"):
        s = s[2:]
    elif s.startswith("|"):
        s, exact = s[1:], True
    s = s.rstrip("^").strip()
    s = re.sub(r"^https?://", "", s, flags=re.I).split("/")[0].split(":")[0]
    for pfx in ("+.", "*.", "."):
        if s.startswith(pfx):
            s = s[len(pfx):]
            break
    if "*" in s or "?" in s:
        return []
    d = idna_domain(s.strip().strip("'\\"")).lower()
    return [(d, allow, important, exact)] if DOMAIN_RX.match(d) else []


def adblock_scopes(d):
    """{"ad-<id>": "cn" | "proxy"}：限定了范围的已启用列表；不在其中的列表对全部流量生效"""
    out = {"ad-customcn": "cn", "ad-customproxy": "proxy"}  # 分范围的自定义黑名单
    for l in (d.get("adblock") or {}).get("lists", []):
        if isinstance(l, dict) and l.get("scope") in AB_SCOPE_COND and re.fullmatch(r"[0-9a-f]{8}", str(l.get("id", ""))):
            out["ad-" + l["id"]] = l["scope"]
    return out
'''
_SRC['shunt.dnsutil'] = '''"""DNS 设置规范化 / 校验与规则策略名（honk 专用版保留的共享部分）。

honk 实际只用 dns.direct / dns.proxy 的第一个上游（见 honk._honk_dns_upstream）与 block_bypass；
hosts 保留存储（生成配置时忽略并告警）。旧 data.json 里 mihomo 专属的 DNS 键不再读取。
"""
import ipaddress, re

from .base import (BUILTIN_POLICIES, DNS_DEFAULT, DNS_LISTS, G_AUTO, G_DIRECT, G_MANUAL, G_OTHER,
                   G_SEL, REGIONS, SIDE_GROUPS)
from .data import auto_name, lb_dropped_names, lb_names, lb_old_name
from .ruleutil import DOMAIN_RX, KNOWN_GEOSITE, dns_policy_of, split_rule


DNS_RX = re.compile(r"^(?:(?:https|tls|quic|udp|tcp|h3)://[^\\s#]+|dhcp://[\\w.\\-]+|system(?:://)?|rcode://\\w+|"
                    r"\\[?[0-9a-fA-F:.]+\\]?(?::\\d+)?)(?:#\\S.*)?$")
HOST_KEY_RX = re.compile(r"^(?:\\+\\.|\\*\\.)?(?:[a-z0-9_*](?:[a-z0-9_\\-*]{0,61}[a-z0-9_*])?\\.)*[a-z0-9_\\-]{1,63}$")


def is_ip_addr(v):
    try:
        ipaddress.ip_address(v)
        return True
    except ValueError:
        return False


_BARE_V6_RX = re.compile(r"^((?:udp|tcp|tls|https|quic|h3)://)?([0-9a-fA-F:]*:[0-9a-fA-F:]*:[0-9a-fA-F:.]*)(/[^#]*)?((?:#.*)?)$")


def norm_dns_addr(s):
    """不带方括号的 IPv6 DNS 地址（2400:3200::1、udp://2400:3200::1）补上方括号"""
    m = _BARE_V6_RX.match(s)
    if m and is_ip_addr(m.group(2)):
        return f"{m.group(1) or ''}[{m.group(2)}]{m.group(3) or ''}{m.group(4)}"
    return s


def dns_cfg(d):
    """data.json 里的 dns 设置补齐默认值并规范化（旧版数据没有的键用默认值）"""
    raw = d.get("dns") if isinstance(d.get("dns"), dict) else {}
    dc = {}
    for k in DNS_LISTS:
        v = raw.get(k) if isinstance(raw.get(k), list) else DNS_DEFAULT[k]
        dc[k] = [norm_dns_addr(str(x).strip()) for x in v if str(x).strip()]
    dc["block_bypass"] = bool(raw.get("block_bypass", DNS_DEFAULT["block_bypass"]))
    hosts = []
    for h in raw.get("hosts") if isinstance(raw.get("hosts"), list) else []:
        if isinstance(h, dict) and h.get("domain") and h.get("value"):
            v = h["value"] if isinstance(h["value"], list) else str(h["value"]).replace(",", " ").split()
            hosts.append({"domain": str(h["domain"]).strip().lower(), "value": [str(x).strip() for x in v if str(x).strip()]})
    dc["hosts"] = hosts
    return dc


def check_host_entry(h):
    dom, vals = h.get("domain", ""), h.get("value") or []
    if not HOST_KEY_RX.match(dom):
        return f"hosts 域名格式无效：{dom or '(空)'}（可用 example.com、+.example.com、*.example.com）"
    if not vals:
        return f"hosts「{dom}」没有填写 IP"
    for v in vals:
        if not is_ip_addr(v) and not (DOMAIN_RX.match(v.lower()) and not is_ip_addr(dom)):
            return f"hosts「{dom}」的值无效：{v}（应为 IP，或单个域名作为别名）"
    if len(vals) > 1 and not all(is_ip_addr(v) for v in vals):
        return f"hosts「{dom}」：别名域名只能填一个"
    return ""


def dns_port_ok(s):
    """DNS 地址里的端口是 1–65535 的数字、IPv6 方括号成对（DNS_RX 对带协议的地址只要求「非空白」）"""
    base = s.split("#", 1)[0].strip()
    if base.startswith(("system", "dhcp://", "rcode://")):
        return True
    host = re.sub(r"^[a-z0-9]+://", "", base).split("/", 1)[0]
    if host.startswith("["):
        end = host.find("]")
        if end < 0:
            return False
        tail = host[end + 1:]
        if not tail:
            return True
        if not tail.startswith(":"):
            return False
        port = tail[1:]
    elif ":" in host:
        if is_ip_addr(host):  # 裸 IPv6，不带端口
            return True
        h, _, port = host.rpartition(":")
        if ":" in h:
            return False
    else:
        return True
    return bool(re.fullmatch(r"[0-9]{1,5}", port)) and 0 < int(port) < 65536


def validate_dns(dc, d):
    pol = rule_policy_names(d)
    errs = []
    for key, label in (("direct", "直连 DNS"), ("proxy", "代理 DNS")):
        for s in dc.get(key) or []:
            if not DNS_RX.match(s) or s.startswith("rcode://"):
                errs.append(f"{label} 格式无效：{s}")
            elif not dns_port_ok(s):
                errs.append(f"{label} 端口无效（应为 1–65535）：{s}")
            elif dns_policy_of(s) and dns_policy_of(s) not in pol:
                errs.append(f"{label} 引用的策略组不存在：{s}")
    for h in dc.get("hosts") or []:
        e = check_host_entry(h)
        if e:
            errs.append(e)
    if not dc.get("direct"):
        errs.append("直连 DNS 不能为空")
    return errs


def rule_policy_names(d):
    """自定义规则 / DNS 可以引用的策略名：honk 实际生成的组 + 旧组名别名（地区竞技/哈希/轮询等，
    生成 honk 配置时映射到地区组，见 honk.honk_group_tags）+ 内置策略 + 手动节点名 + 自定义组名"""
    names = {G_SEL, G_MANUAL, G_AUTO, G_DIRECT, "GLOBAL"} | set(SIDE_GROUPS) | BUILTIN_POLICIES
    for rname, _ in REGIONS:
        names.update([rname, auto_name(rname), auto_name(rname, "自动优选"), lb_old_name(rname),
                      *lb_names(rname), *lb_dropped_names(rname)])
    names.update([G_OTHER, auto_name(G_OTHER), auto_name(G_OTHER, "自动优选"), lb_old_name(G_OTHER),
                  *lb_names(G_OTHER), *lb_dropped_names(G_OTHER)])
    names.update(g["name"] for g in d.get("custom_groups") or [] if isinstance(g, dict) and g.get("name"))
    names.update(n["proxy"]["name"] for n in d.get("nodes") or []
                 if isinstance(n, dict) and isinstance(n.get("proxy"), dict) and n["proxy"].get("name"))
    return names


def bad_rule_policies(rules, d, pol=None):
    if pol is None:
        pol = rule_policy_names(d)
    bad = []
    for r in rules:
        _, p, _ = split_rule(r)  # 逻辑规则按匹配部分的括号收尾取策略（策略名可带括号）
        if not p or p not in pol:
            bad.append(r)
    return bad




# honk 生成层真正支持的自定义规则类型（与 honk.build_honk 的解析分支一一对应）；
# 其余类型（DOMAIN-REGEX/WILDCARD、AND/OR/NOT、RULE-SET、SRC-PORT、NETWORK、PROCESS-PATH 等）
# 以前保存成功、生成时静默跳过，现在保存时明确拒绝，/api/rules/check 同步报出
HONK_RULE_TYPES = frozenset(("DOMAIN", "DOMAIN-SUFFIX", "DOMAIN-KEYWORD", "GEOSITE", "GEOIP",
                             "IP-CIDR", "IP-CIDR6", "SRC-IP-CIDR", "DST-PORT", "PROCESS-NAME", "MATCH"))


def _rule_value_err(rtype, value):
    """单个规则值是否合法（口径与 honk 生成层一致）；合法返回空串"""
    v = value.strip()
    if not v:
        return "值为空"
    if rtype in ("DOMAIN", "DOMAIN-SUFFIX"):
        # 与 honk 生成层 _honk_domain_arg 同口径：只剥一层 +. / *. / . 前缀，
        # 「++..a.com」这类以前校验放行、生成时被跳过；中文域名保存时已转 punycode，这里按 ASCII 校验
        x = v.lower()
        for pfx in ("+.", "*.", "."):
            if x.startswith(pfx):
                x = x[len(pfx):]
                break
        if "*" in v or "?" in v or not DOMAIN_RX.match(x):
            return f"域名不合法：{v}"
    elif rtype == "DOMAIN-KEYWORD":
        if not re.fullmatch(r"[A-Za-z0-9._\\-]+", v):
            return f"关键词只能含 ASCII 字母数字 . _ -（中文关键词匹配不到 punycode/SNI，请改用 DOMAIN-SUFFIX）：{v}"
    elif rtype in ("GEOSITE", "GEOIP"):
        if not re.fullmatch(r"[A-Za-z0-9_.@!\\-]+", v):
            return f"{rtype} 名称不合法：{v}"
    elif rtype in ("IP-CIDR", "IP-CIDR6", "SRC-IP-CIDR"):
        # 方括号只允许成对包住 IPv6 地址（[2001:db8::]/32），与生成层同口径
        m = re.fullmatch(r"\\[([0-9a-fA-F:]+)\\](/\\d{1,3})?", v)
        if ("[" in v or "]" in v) and not m:
            return f"网段不合法（方括号须成对包住 IPv6 地址）：{v}"
        try:
            net = ipaddress.ip_network((m.group(1) + (m.group(2) or "")) if m else v, strict=False)
        except ValueError:
            return f"网段不合法：{v}"
        if rtype == "IP-CIDR" and net.version != 4:
            return f"IP-CIDR 应为 IPv4 网段（IPv6 请用 IP-CIDR6）：{v}"
        if rtype == "IP-CIDR6" and net.version != 6:
            return f"IP-CIDR6 应为 IPv6 网段：{v}"
    elif rtype == "DST-PORT":
        m = re.fullmatch(r"(\\d+)(?:-(\\d+))?", v)
        if not m:
            return f"端口应为单个端口或范围（如 443、8000-9000），多端口请拆成多条：{v}"
        lo, hi = int(m.group(1)), int(m.group(2) or m.group(1))
        if not (1 <= lo <= hi <= 65535):
            return f"端口范围不合法（1–65535 且起 ≤ 止）：{v}"
    elif rtype == "PROCESS-NAME":
        if not re.fullmatch(r"[A-Za-z0-9_.\\-]+", v):
            return f"进程名不合法：{v}"
    return ""


def validate_rules(rules, d, pol=None):
    """校验自定义规则列表 → (errors, warnings)，均为可直接给用户看的文本列表。
    errors：不支持的类型 / 值不合法 / 策略不存在 / 多余字段（DST-PORT 80,443 多值写法等）——保存时拒绝。
    warnings：能保存但语义与直觉不同（MATCH 多条或不在末尾、PASS 无 honk 语义）——回显前端提示。
    rules 应为已 norm_rule/complete_rule 的文本列表（注释行跳过）"""
    if pol is None:
        pol = rule_policy_names(d)
    errors, warnings = [], []
    match_at = []
    body = [r for r in rules if isinstance(r, str) and r.strip() and not r.strip().startswith("#")]
    for i, r in enumerate(body):
        s = r.strip()
        parts = [x.strip() for x in s.split(",")]
        rtype = parts[0].upper() if parts else ""
        if rtype in ("AND", "OR", "NOT"):
            errors.append(f"honk 不支持逻辑规则 {rtype}，请拆成单条规则：{s}")
            continue
        if rtype not in HONK_RULE_TYPES:
            errors.append(f"honk 不支持的规则类型 {rtype or '(空)'}（会被跳过不生效）：{s}")
            continue
        match_part, policy, flags = split_rule(s)
        flags_l = [f.lower() for f in flags]
        if len(flags_l) != len(set(flags_l)):
            errors.append(f"规则参数重复（no-resolve / src 只能各写一次）：{s}")
            continue
        if rtype == "MATCH":
            match_at.append(i)
            if len(parts) != 2:
                errors.append(f"MATCH 只能写 MATCH,策略，多余字段会被忽略、请删掉：{s}")
            elif not parts[1]:
                errors.append(f"MATCH 缺少策略：{s}")
            elif parts[1] not in pol:
                errors.append(f"规则的策略不存在：{s}")
            elif parts[1].upper() == "PASS":
                warnings.append(f"MATCH,PASS 没有意义：{s}")
            continue
        if "src" in flags_l and rtype not in ("IP-CIDR", "IP-CIDR6", "GEOIP", "SRC-IP-CIDR"):
            errors.append(f"src 只对 IP-CIDR / IP-CIDR6 / GEOIP 有意义（按源 IP 匹配），{rtype} 带 src 会被误读、请删掉：{s}")
            continue
        if "no-resolve" in flags_l:
            # honk 没有 no-resolve 语义（dial_mode: domain，IP 规则按已解析/字面 IP 匹配）：
            # 以前静默丢弃，用户以为不会触发解析。明示警告但不拒绝（规则页会自动拼这个参数）
            warnings.append(f"no-resolve 在 honk 里不生效、已被忽略（IP 规则仍按已解析 IP 匹配）：{s}")
        if "src" in flags_l and rtype == "SRC-IP-CIDR":
            warnings.append(f"SRC-IP-CIDR 本身就是源 IP 匹配，src 参数多余：{s}")
        # 结构：类型,值,策略[,no-resolve|src]。多出字段多半是 DST-PORT,80,443,DIRECT 这类多值写法，
        # honk 只取 parts[1]/parts[2] 会静默改义，必须拦下让用户拆条
        expect = 3 + len(flags)
        if len(parts) != expect:
            errors.append(f"规则字段数不对（应为 类型,值,策略；多值请拆成多条）：{s}")
            continue
        err = _rule_value_err(rtype, parts[1])
        if err:
            errors.append(f"{err}：{s}")
            continue
        if not policy or policy not in pol:
            errors.append(f"规则的策略不存在：{s}")
        elif policy.upper() == "PASS":
            warnings.append(f"PASS 规则会被跳过、继续匹配后续规则：{s}")
        if rtype == "GEOSITE":
            gv = parts[1].strip().lower()
            if gv not in KNOWN_GEOSITE and not gv.startswith(("category-", "geolocation-")):
                warnings.append(f"GEOSITE 类别「{gv}」面板无法确认存在（拼写错误时核心校验会失败）：{s}")
        elif rtype == "GEOIP":
            gv = parts[1].strip().lower()
            if not (re.fullmatch(r"[a-z]{2}", gv) or gv in ("private", "lan", "telegram", "cloudflare")):
                warnings.append(f"GEOIP 类别「{gv}」面板无法确认存在（通常是两位国家代码 / private / telegram）：{s}")
    if len(match_at) > 1:
        warnings.append(f"有 {len(match_at)} 条 MATCH：honk 只认第一条作兜底（fallback），其后自定义规则会被忽略")
    if match_at and match_at[-1] != len(body) - 1:
        warnings.append("MATCH 后面的自定义规则会被忽略（内置场景仍排在兜底前）；"
                        "想让某条规则优先请把它排到前面")
    return errors, warnings


def dns_warnings(dc):
    """DNS 保存时的「实际生效口径」提示：honk 每组只用第一个可用上游，#策略后缀 / tls 等条目不生效，
    代理组清空回退默认 8.8.8.8、hosts 被忽略——以前保存成功不提示，用户以为都生效了"""
    warns = []
    for key, label in (("direct", "直连 DNS"), ("proxy", "代理 DNS")):
        lst = dc.get(key) or []
        if len(lst) > 1:
            warns.append(f"{label} 有 {len(lst)} 条：honk 只用第一个可用上游，其余不生效")
        for s in lst:
            if "#" in s:
                warns.append(f"{label} 的「#策略组」后缀在 honk 里被忽略（恒走默认组）：{s}")
            if re.match(r"^(tls|quic|system|dhcp)[:/]", s):
                warns.append(f"{label} 的 tls/quic/system/dhcp 条目 honk 不用，会跳过：{s}")
    if not (dc.get("proxy") or []):
        warns.append("代理 DNS 为空：honk 回退默认 https://8.8.8.8/dns-query")
    if dc.get("hosts"):
        warns.append("honk 不支持 DNS hosts 静态记录，填的 hosts 已忽略（局域网主机名走本地上游解析）")
    return warns
'''
_SRC['shunt.sysopt'] = '''"""Alpine 系统优化"""
import http.client, json, os, re, ssl, subprocess, threading, time, urllib.request, urllib.error
from collections import deque
from urllib.parse import urlsplit

from .base import CORE_SVC, PANEL_DIR, SVC, TESTS, UA, SafeRedirectHandler, dl_check, wd_hold
from .data import load, update
PROC_SYS = os.environ.get("PANEL_PROC_SYS", "/proc/sys")
SYS_ROOT = os.environ.get("PANEL_SYS_ROOT", "/sys")
ETC = os.environ.get("PANEL_ETC", "/etc")
OPT_SYSCTL = os.path.join(ETC, "sysctl.d", "98-shunt-optimize.conf")
OPT_LOCALD = os.path.join(ETC, "local.d", "shunt-optimize.start")
OPT_CONFD = os.path.join(ETC, "conf.d", CORE_SVC)
OPT_CONFD_OLD = os.path.join(ETC, "conf.d", "mihomo")  # 历史服务名的 conf.d，迁移时清理
OPT_LOCK = threading.Lock()


def mem_mb():
    try:
        with open("/proc/meminfo") as f:
            return int(re.search(r"MemTotal:\\s+(\\d+)", f.read()).group(1)) // 1024
    except Exception:
        return 512


def rsys(key):
    try:
        with open(os.path.join(PROC_SYS, key.replace(".", "/"))) as f:
            return " ".join(f.read().split())
    except OSError:
        return None


def wsys(key, val):
    try:
        with open(os.path.join(PROC_SYS, key.replace(".", "/")), "w") as f:
            f.write(str(val))
        return ""
    except OSError as e:
        return f"{key}: {e.strerror or e}"


def rfile(path, default=""):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return default


def wfile(path, val):
    try:
        with open(path, "w") as f:
            f.write(str(val))
        return True
    except OSError:
        return False


def net_ifaces():
    """物理网卡（有 device 链接，排除 lo / 虚拟网卡 / TUN）"""
    base = os.path.join(SYS_ROOT, "class", "net")
    try:
        return sorted(n for n in os.listdir(base) if os.path.exists(os.path.join(base, n, "device")))
    except OSError:
        return []


# 不做 RPS 的虚拟网卡：容器 / 虚拟化网桥、隧道、TUN（TUN / WireGuard 的 type 不是 1，也会被下面的 type 判断排除）
_RPS_SKIP = re.compile(r"^(lo$|docker|br-|veth|virbr|vmbr|cni|flannel|cali|kube|vxlan|genev|tun|tap|utun|wg|tailscale|zt|Meta$|mihomo|"
                       r"sing|warp|dummy|ifb|gre|erspan|sit|ip6tnl|ip6gre|ip_vti|ip6_vti|nlmon|bond)")


def route_ifaces():
    """IPv4 默认路由走的网卡（/proc/net/route 里目的 00000000 的行）"""
    out = []
    for ln in rfile(os.path.join(PROC, "net", "route")).splitlines()[1:]:
        f = ln.split()
        if len(f) > 2 and f[1] == "00000000" and f[0] not in out:
            out.append(f[0])
    return out


def rps_ifaces():
    """要做 RPS 的网卡。有物理网卡（有 device 链接）时与以前一样只取物理网卡；
    没有时（LXC / Docker 容器里网卡是 veth，没有 device 链接）取真正承载流量的以太网卡：默认路由网卡 +
    其余 UP 的以太网卡（透明代理的局域网口），排除 lo / docker / 网桥 / TUN / WireGuard 等虚拟网卡。
    v9.2.0 及以前只认物理网卡，容器里一律显示「未找到物理网卡」，其实容器自己网络命名空间里的 veth 也能做 RPS"""
    phys = net_ifaces()
    if phys:
        return phys
    base = os.path.join(SYS_ROOT, "class", "net")
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return []
    deflt = route_ifaces()
    out = []
    for n in names:
        if _RPS_SKIP.match(n) or rfile(os.path.join(base, n, "type")) != "1":
            continue
        if not glob_paths(os.path.join(base, n, "queues", "rx-*", "rps_cpus")):
            continue
        if n in deflt or rfile(os.path.join(base, n, "operstate")) in ("up", "unknown"):
            out.append(n)
    return sorted(out, key=lambda n: (n not in deflt, n))


def rps_queues(ifaces=None):
    """网卡的 rx 队列目录（含 rps_cpus 的）"""
    out = []
    for ifc in rps_ifaces() if ifaces is None else ifaces:
        out += sorted(os.path.dirname(q) for q in glob_paths(os.path.join(SYS_ROOT, "class/net", ifc, "queues/rx-*/rps_cpus")))
    return out


def cpu_list():
    """本进程可用的 CPU（容器按 cpuset 限制后的核心；裸机就是全部核心）"""
    try:
        cpus = sorted(os.sched_getaffinity(0))
    except (AttributeError, OSError):
        cpus = []
    return cpus or list(range(os.cpu_count() or 1))


def cpu_mask(cpus=None):
    """RPS 掩码：十六进制，每 32 位用逗号分组（内核要求；32 核以内与以前的写法完全相同）"""
    bits = 0
    for c in cpu_list() if cpus is None else cpus:
        bits |= 1 << c
    parts = []
    while True:
        parts.append(bits & 0xFFFFFFFF)
        bits >>= 32
        if not bits:
            break
    return ",".join([f"{parts[-1]:x}"] + [f"{p:08x}" for p in reversed(parts[:-1])])


def mask_on(path):
    try:
        return int(rfile(path, "0").replace(",", "") or "0", 16) != 0
    except ValueError:
        return False


def cpu_govs():
    return sorted(glob_paths(os.path.join(SYS_ROOT, "devices/system/cpu/cpu[0-9]*/cpufreq/scaling_governor")))


_CT = {}


def in_container():
    """LXC / Docker 等容器：内核由宿主机共用，大部分全局参数、/sys、系统时间都无权修改"""
    if "v" not in _CT:
        v = rfile("/run/systemd/container")
        if not v and (os.path.exists("/dev/.lxc-boot-id") or " lxcfs " in rfile("/proc/self/mountinfo")
                      or re.search(r"/lxc", rfile("/proc/1/cgroup"))):
            v = "lxc"
        if not v and (os.path.exists("/.dockerenv") or os.path.exists("/run/.containerenv")
                      or re.search(r"/(docker|kubepods)", rfile("/proc/1/cgroup"))):
            v = "docker"
        _CT["v"] = v
    return _CT["v"]


def ct_unprivileged():
    """非特权容器：root 映射到宿主机的普通用户（uid_map 第一行不是 0 0 ...）"""
    m = rfile(os.path.join(PROC, "self", "uid_map")).split()
    return len(m) >= 2 and m[0] == "0" and m[1] != "0"


CAP_SYS_TIME = 25


def has_cap(bit):
    """当前进程的有效能力集（/proc/self/status 的 CapEff）里有没有这一位"""
    m = re.search(r"^CapEff:\\s*([0-9a-fA-F]+)", rfile(os.path.join(PROC, "self", "status")), re.M)
    return bool(m) and bool(int(m.group(1), 16) >> bit & 1)


def path_writable(path):
    """把当前值原样写回，判断是否有权修改（容器里 /proc/sys、/sys 多数只读）"""
    try:
        with open(path) as f:
            cur = f.read().strip()
        with open(path, "w") as f:
            f.write(cur)
        return True
    except OSError:
        return False


_SYSW = {}


def sys_writable(key):
    if key not in _SYSW:
        path = os.path.join(PROC_SYS, key.replace(".", "/"))
        if not os.path.exists(path):
            return False  # 模块未加载时参数不存在，不缓存，加载后再判断
        _SYSW[key] = path_writable(path)
    return _SYSW[key]


def nofile_target():
    """核心文件句柄目标值：不能超过本机（容器）的硬上限，否则 rc_ulimit 会让核心启动失败"""
    try:
        import resource
        hard = resource.getrlimit(resource.RLIMIT_NOFILE)[1]
    except Exception:
        hard = -1
    return 1048576 if hard < 0 or hard >= 1048576 else hard


def glob_paths(pat):
    import glob
    return glob.glob(pat)


# ---------------------------------------------------------------- 容器里的时钟偏差（v9.2.1）
_OFS = {"t": 0.0, "v": None, "src": "", "busy": False, "lock": threading.Lock()}
NTP_SERVERS = ("ntp.aliyun.com", "time.cloudflare.com")
DATE_HOSTS = ("www.baidu.com", "www.qq.com")  # 明文 HTTP：时钟偏差大时 HTTPS 证书校验本身就会失败


def sntp_offset(server, timeout=1.5, port=123):
    """SNTP 查询一次，返回本机时钟偏差（毫秒，正数 = 本机慢了）；失败抛 OSError"""
    import socket, struct
    pkt = bytearray(48)
    pkt[0] = 0x23  # LI 0, VN 4, Mode 3（客户端）
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(timeout)
        t1 = time.time()
        s.sendto(bytes(pkt), (socket.gethostbyname(server), port))
        data, _ = s.recvfrom(128)
        t4 = time.time()
    if len(data) < 48 or data[1] == 0:  # stratum 0：服务器拒绝（Kiss-o'-Death）
        raise OSError("bad ntp reply")

    def ts(off):
        sec, frac = struct.unpack("!II", data[off:off + 8])
        return sec - 2208988800 + frac / 2 ** 32  # NTP 纪元 1900 → Unix 1970
    t2, t3 = ts(32), ts(40)
    return round(((t2 - t1) + (t3 - t4)) / 2 * 1000)


def http_date_offset(host, timeout=2.0):
    """HTTP Date 头估算偏差（精度约 ±1 秒，NTP 被拦时兜底）"""
    from email.utils import parsedate_to_datetime
    c = http.client.HTTPConnection(host, 80, timeout=timeout)
    try:
        t1 = time.time()
        c.request("HEAD", "/", headers={"User-Agent": UA})
        r = c.getresponse()
        t4 = time.time()
        date = r.getheader("Date")
    finally:
        c.close()
    if not date:
        raise OSError("no Date header")
    return round((parsedate_to_datetime(date).timestamp() + 0.5 - (t1 + t4) / 2) * 1000)


def _measure_offset():
    for s in NTP_SERVERS:
        try:
            return sntp_offset(s), "NTP " + s
        except (OSError, ValueError):
            continue
    for h in DATE_HOSTS:
        try:
            return http_date_offset(h), "HTTP " + h
        except (OSError, ValueError, TypeError, http.client.HTTPException):
            continue
    return None, ""


def clock_offset(wait=2.5):
    """(偏差毫秒或 None, 来源, 是否还在测)。成功结果缓存 10 分钟、失败 2 分钟；后台线程测量、最多等 wait 秒，
    打开设置页不会因为 NTP 被拦而卡住。离线（测试）模式不联网"""
    if os.environ.get("PANEL_OFFLINE"):
        return None, "", False
    o = _OFS
    th = None
    with o["lock"]:
        fresh = o["t"] and time.time() - o["t"] < (600 if o["v"] is not None else 120)
        if not fresh and not o["busy"]:
            o["busy"] = True

            def run():
                try:
                    v, src = _measure_offset()
                except Exception:
                    v, src = None, ""
                with o["lock"]:
                    o.update(v=v, src=src, t=time.time(), busy=False)
            th = threading.Thread(target=run, daemon=True)
            th.start()
    if th is not None:
        th.join(wait)
    with o["lock"]:
        return o["v"], o["src"], o["busy"]


def offset_text(ms):
    a = abs(ms)
    sign = "+" if ms >= 0 else "-"
    s = f"{sign}{a} ms" if a < 10000 else f"{sign}{a / 1000:.1f} 秒"
    if a < 1000:
        return s + "（正常）"
    if a < 30000:
        return s + "（偏差偏大，建议在宿主机上校时）"
    return s + "（偏差过大：TLS 握手会失败，必须在宿主机上校时）"


# ---------------------------------------------------------------- 宿主机命令（容器里改不了的项给出可复制的命令）
def _host_name(ct):
    return "PVE 宿主机" if ct == "lxc" else "宿主机"


def _host_sysctl(iid, kv):
    body = "\\n".join(f"{k} = {v}" for k, v in kv.items())
    f = f"/etc/sysctl.d/98-shunt-{iid}.conf"
    return f"cat > {f} <<'EOF'\\n{body}\\nEOF\\nsysctl -p {f}"


HOST_RPS = ("cat > /usr/local/sbin/shunt-rps.sh <<'EOF'\\n#!/bin/sh\\nM=$(printf %x $(( (1 << $(nproc)) - 1 )))\\n"
            "for q in /sys/class/net/*/queues/rx-*/rps_cpus; do echo $M > \\"$q\\" 2>/dev/null; done\\nEOF\\n"
            "chmod +x /usr/local/sbin/shunt-rps.sh && /usr/local/sbin/shunt-rps.sh\\n"
            "echo '@reboot root /usr/local/sbin/shunt-rps.sh' > /etc/cron.d/shunt-rps")
HOST_GOV = ("echo performance | tee /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor\\n"
            "echo '@reboot root echo performance | tee /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor >/dev/null'"
            " > /etc/cron.d/cpu-performance")
HOST_NTP = "apt install -y chrony && systemctl enable --now chrony && chronyc makestep"
HOST_BBR = "modprobe tcp_bbr && echo tcp_bbr > /etc/modules-load.d/bbr.conf"
HOST_CONNTRACK = "modprobe nf_conntrack && echo nf_conntrack > /etc/modules-load.d/conntrack.conf"


def _host_fd(ct):
    if ct == "lxc":
        return ("# 在 PVE 宿主机上：把 <容器ID> 换成这个容器的编号，然后重启容器\\n"
                "echo 'lxc.prlimit.nofile: 1048576' >> /etc/pve/lxc/<容器ID>.conf\\npct reboot <容器ID>")
    return "# 重新创建容器时加上：\\ndocker run --ulimit nofile=1048576:1048576 ..."


def _ct_ro_why(ct):
    """容器里 /sys 写不进去的原因"""
    if ct == "lxc":
        return "非特权容器的 /sys 只读" if ct_unprivileged() else "容器的 /sys 以只读方式挂载"
    if ct == "docker":
        return "Docker 容器的 /sys 只读（没加 --privileged）"
    return "/sys 只读"


def opt_items():
    """按内存 / CPU 计算推荐值。每项：id、名称、说明、sysctl 目标值、是否支持。
    容器里改不了、要在宿主机上做的项：ok=False 且 host=True，host_cmd 是可复制到宿主机执行的命令（不算错误）"""
    mem = mem_mb()
    ncpu = len(cpu_list())
    buf = 16 << 20 if mem >= 1024 else 8 << 20  # quic-go（Hysteria2 / TUIC）建议 UDP 缓冲 ≥7.5MB
    ct = max(32768, min(262144, mem * 256))
    bbr_ok = "bbr" in (rsys("net.ipv4.tcp_available_congestion_control") or "") or os.path.exists(
        f"/lib/modules/{os.uname().release}/kernel/net/ipv4/tcp_bbr.ko") or bool(
        glob_paths(f"/lib/modules/{os.uname().release}/kernel/net/ipv4/tcp_bbr.ko*"))
    ct_name = in_container()
    if ct_name:  # 容器里没有自己的内核：模块要在宿主机上加载
        bbr_ok = "bbr" in (rsys("net.ipv4.tcp_available_congestion_control") or "")
    host = _host_name(ct_name)
    # CPU 调频：容器里 /sys/devices/system/cpu 往往看得见但只读；特权容器挂了可写的 /sys 时照样能开
    govs = cpu_govs()
    gov_avail = bool(govs) and "performance" in rfile(os.path.join(os.path.dirname(govs[0]), "scaling_available_governors"))
    gov_ok = gov_avail and path_writable(govs[0])
    nof = nofile_target()
    # RPS：先挑网卡，再逐个队列试写（把当前值原样写回）
    queues = rps_queues()
    rps_w = [q for q in queues if path_writable(os.path.join(q, "rps_cpus"))]
    rps_ok = ncpu > 1 and bool(rps_w)
    if ncpu <= 1:
        rps_why = "单核 CPU 无需开启"
    elif not queues:
        rps_why = f"容器里看不到网卡的 RPS 参数，请在{host}上对网桥 / 物理网卡开启（命令见下）" if ct_name else "未找到物理网卡"
    elif ct_name:
        rps_why = (f"{_ct_ro_why(ct_name)}，网卡 RPS 参数写不进去：请在{host}上对网桥 / 物理网卡开启（效果相同，命令见下），"
                   "或给容器可写的 /sys（特权容器 lxc.mount.auto: sys:rw）")
    else:
        rps_why = "网卡参数只读"
    ntp_ok = not ct_name or has_cap(CAP_SYS_TIME)
    if ntp_ok:
        ntp_why = ""
    elif ct_name == "lxc":
        ntp_why = "容器没有 CAP_SYS_TIME（PVE 默认 lxc.cap.drop: sys_time），和宿主机共用系统时钟，由宿主机校时"
    else:
        ntp_why = "容器没有 CAP_SYS_TIME（Docker 需 --cap-add SYS_TIME），和宿主机共用系统时钟，由宿主机校时"
    if gov_ok:
        gov_why = ""
    elif ct_name:
        gov_why = (f"CPU 调频由{host}控制（{_ct_ro_why(ct_name)}）" if gov_avail else
                   f"CPU 调频由{host}控制（宿主机没有 performance 模式）" if govs else
                   f"容器里看不到 CPU 调频，由{host}控制（宿主机可能没有调频驱动或已固定频率）")
    else:
        gov_why = "调频参数只读" if gov_avail else "CPU 不支持调频或没有 performance 模式"
    ct_host = bool(ct_name)
    items = [
        {"id": "bbr", "name": "BBR 拥塞控制", "rec": True, "ok": bbr_ok,
         "why": "" if bbr_ok else f"宿主机内核未加载 tcp_bbr，请在{host}上加载" if ct_name else "内核没有 tcp_bbr 模块",
         "host": ct_host and not bbr_ok, "host_cmd": HOST_BBR if ct_host and not bbr_ok else "",
         "desc": "TCP 改用 BBR + fq 队列，丢包或长距离线路下的下载速度明显更高",
         "sysctl": {"net.core.default_qdisc": "fq", "net.ipv4.tcp_congestion_control": "bbr"}},
        {"id": "buf", "name": "网络缓冲区", "rec": True, "ok": True,
         "desc": f"加大 TCP/UDP 收发缓冲到 {buf >> 20}MB（按 {mem}MB 内存计算），提升大带宽和 Hysteria2 / TUIC 等 QUIC 协议速度",
         "sysctl": {"net.core.rmem_max": buf, "net.core.wmem_max": buf, "net.core.rmem_default": 262144,
                    "net.core.wmem_default": 262144, "net.ipv4.tcp_rmem": f"4096 131072 {buf}",
                    "net.ipv4.tcp_wmem": f"4096 65536 {buf}", "net.ipv4.udp_rmem_min": 16384, "net.ipv4.udp_wmem_min": 16384,
                    "net.core.netdev_max_backlog": 16384, "net.core.somaxconn": 8192, "net.ipv4.tcp_max_syn_backlog": 8192}},
        {"id": "tcp", "name": "TCP 连接优化", "rec": True, "ok": True,
         "desc": "开启 TCP Fast Open 和 MTU 探测（避免某些线路卡在握手），空闲后不降速，扩大可用端口，快速回收 TIME_WAIT",
         "sysctl": {"net.ipv4.tcp_fastopen": 3, "net.ipv4.tcp_mtu_probing": 1, "net.ipv4.tcp_slow_start_after_idle": 0,
                    "net.ipv4.tcp_tw_reuse": 1, "net.ipv4.tcp_fin_timeout": 15, "net.ipv4.ip_local_port_range": "10000 65535",
                    "net.ipv4.tcp_keepalive_time": 600, "net.ipv4.tcp_notsent_lowat": 131072}},
        {"id": "conntrack", "name": "连接跟踪表", "rec": True, "ok": rsys("net.netfilter.nf_conntrack_max") is not None,
         "why": f"nf_conntrack 未加载，请在{host}上加载" if ct_name else "nf_conntrack 未加载",
         "host": ct_host, "host_cmd": HOST_CONNTRACK if ct_host else "",
         "desc": f"连接数上限提高到 {ct}，已建立连接的超时从 5 天缩短到 2 小时，避免设备多时连接表被占满导致断流",
         "sysctl": {"net.netfilter.nf_conntrack_max": ct, "net.netfilter.nf_conntrack_tcp_timeout_established": 7200,
                    "net.netfilter.nf_conntrack_udp_timeout": 60, "net.netfilter.nf_conntrack_udp_timeout_stream": 180}},
        {"id": "fd", "name": "文件句柄上限", "rec": True, "ok": nof > 1024,
         "why": f"本机文件句柄硬上限只有 1024，需在{host}上调高",
         "host": ct_host, "host_cmd": _host_fd(ct_name) if ct_host else "",
         "desc": f"核心可同时打开的连接数固定为 {nof}，并提高系统总句柄数，设备多或 BT 下载时不再报 too many open files（下次重启核心生效）。"
                 "未开启时启动脚本也会按本机硬上限给核心兜底，不会停在 1024",
         "sysctl": {"fs.file-max": 1048576, "fs.nr_open": 1048576}},
        {"id": "rps", "name": "多核网络分流 (RPS)", "rec": ncpu > 1, "ok": rps_ok, "why": rps_why,
         "host": ct_host and ncpu > 1 and not rps_ok, "host_cmd": HOST_RPS if ct_host and ncpu > 1 and not rps_ok else "",
         "desc": f"把网卡收包分摊到全部 {ncpu} 个 CPU 核心，单队列网卡（树莓派、多数 ARM 盒子、虚拟机、容器的 veth）满速时不再单核 100%",
         "queues": rps_w, "sysctl": {"net.core.rps_sock_flow_entries": 32768}},
        {"id": "gov", "name": "CPU 性能模式", "rec": False, "ok": gov_ok, "why": gov_why,
         "host": ct_host and not gov_ok, "host_cmd": HOST_GOV if ct_host and not gov_ok else "",
         "desc": "CPU 一直跑在最高频率，延迟更低更稳定；功耗和发热会增加，散热差的设备慎开", "sysctl": {}},
        {"id": "ntp", "name": "时间同步", "rec": True, "ok": ntp_ok, "why": ntp_why,
         "host": not ntp_ok, "host_cmd": HOST_NTP if not ntp_ok else "",
         "desc": "安装并开机启动 chrony 自动校时。系统时间不准会导致 TLS 握手失败、VMess / Trojan 等节点全部不可用",
         "sysctl": {}},
    ]
    for it in items:  # 只保留有权修改的参数；容器里 net.core.*、fs.* 等全局参数由宿主机决定
        allk = it["sysctl"]
        if not allk or not it["ok"]:
            continue
        w = {k: v for k, v in allk.items() if sys_writable(k)}
        it["skipped"] = [k for k in allk if k not in w]
        it["sysctl"] = w
        if it["skipped"] and ct_name:  # 只读的那部分给出宿主机上的写法（全局参数在宿主机上改了，容器里同样生效）
            it["host_cmd"] = _host_sysctl(it["id"], {k: allk[k] for k in it["skipped"]})
        if not w and it["id"] not in ("fd", "rps"):  # 文件句柄（rc_ulimit）、RPS（写网卡队列）不靠 sysctl 也能生效
            it["ok"] = False
            it["host"] = ct_host
            it["why"] = f"这些内核参数在容器里只读，由{host}决定" if ct_name else "内核参数只读"
        elif it["skipped"] and it["id"] == "rps":
            it["part"] = ("RFS 全局流表（net.core.rps_sock_flow_entries）只读" + (f"，由{host}决定" if ct_name else "")
                          + "，已跳过；RPS 多核分流照常生效")
        elif it["skipped"]:
            it["part"] = f"有 {len(it['skipped'])}/{len(allk)} 个参数只读（{'由' + host + '决定' if ct_name else '内核不允许修改'}），已跳过"
    return items


def ntp_running():
    return sh("pidof chronyd || pidof ntpd")[0] == 0


def opt_status():
    d = load()
    on = set(d.get("sysopt") or [])
    out = []
    measuring = False
    for it in opt_items():
        cur, hit = {}, 0
        for k, v in it["sysctl"].items():
            c = rsys(k)
            cur[k] = c
            if c is not None and c == " ".join(str(v).split()):
                hit += 1
        live = bool(it["sysctl"]) and hit == len(it["sysctl"])
        if it["id"] == "fd":
            live = (live or not it["sysctl"]) and f'rc_ulimit="-n {nofile_target()}"' in rfile(OPT_CONFD)
        elif it["id"] == "rps":  # RFS 全局参数只读被跳过时（容器）只看网卡队列
            qs = it.get("queues") or []
            live = (live or not it["sysctl"]) and it["ok"] and bool(qs) and all(mask_on(os.path.join(q, "rps_cpus")) for q in qs)
        elif it["id"] == "gov":
            live = it["ok"] and all(rfile(g) == "performance" for g in cpu_govs())
        elif it["id"] == "ntp":
            live = it["ok"] and ntp_running()
        show = {}
        if it["id"] == "bbr":
            show = {"当前": rsys("net.ipv4.tcp_congestion_control") or "-", "队列": rsys("net.core.default_qdisc") or "-"}
        elif it["id"] == "buf":
            show = {"当前上限": f"{int(rsys('net.core.rmem_max') or 0) >> 10} KB"}
        elif it["id"] == "conntrack":
            show = {"已用 / 上限": f"{rsys('net.netfilter.nf_conntrack_count') or '-'} / {rsys('net.netfilter.nf_conntrack_max') or '-'}"}
        elif it["id"] == "rps" and it["ok"]:
            ifs = sorted({q.split("/class/net/")[1].split("/")[0] for q in it.get("queues") or []})
            show = {"网卡": " ".join(ifs)}
        elif it["id"] == "gov":
            govs = cpu_govs()
            g = rfile(govs[0]) if govs else ""
            if g:  # 由宿主机控制时也只读地显示当前模式和频率
                show = {"当前": g}
                f = rfile(os.path.join(os.path.dirname(govs[0]), "scaling_cur_freq"))
                if f.isdigit():
                    show["频率"] = f"{int(f) // 1000} MHz"
        elif it["id"] == "ntp" and not it["ok"]:  # 容器里不能自己校时：量一下和标准时间差多少
            ms, src, busy = clock_offset()
            if ms is not None:
                show = {"时钟偏差": offset_text(ms)}
            elif busy:
                show = {"时钟偏差": "正在测量…"}
                measuring = True
            else:
                show = {"时钟偏差": "测不出（NTP 和 HTTP 都连不上）"}
            it["offset"] = ms
        out.append({k: it[k] for k in ("id", "name", "desc", "rec", "ok")} | {
            "why": "" if it["ok"] else it.get("why", ""), "enabled": it["id"] in on, "active": live, "show": show,
            "part": it.get("part", "") if it["ok"] else "", "host": bool(it.get("host")) and not it["ok"],
            "host_cmd": it.get("host_cmd", ""), "offset": it.get("offset")})
    return {"items": out, "mem": mem_mb(), "cpu": len(cpu_list()), "kernel": os.uname().release, "container": in_container(),
            "unprivileged": bool(in_container()) and ct_unprivileged(), "measuring": measuring}


def opt_migrate_confd(on=None):
    """服务改名后把旧 conf.d/mihomo 里的 rc_ulimit 搬到 conf.d/shunt-core（已迁移的设备每次面板启动时补一次）。
    只在「系统优化」里文件句柄开着（data.sysopt 含 fd）时才搬；旧文件里的 rc_ulimit 行处理完就删掉（核心服务已不读它）。
    以前不删也不看开关：用户关掉文件句柄后，面板一重启又从旧文件搬回来，状态页显示「已生效」"""
    if OPT_CONFD == OPT_CONFD_OLD:
        return False
    old = rfile(OPT_CONFD_OLD)
    m = re.search(r'^rc_ulimit="[^"\\n]*"', old, re.M)
    if not m:
        return False
    if on is None:
        on = set(load().get("sysopt") or [])
    cur, moved = rfile(OPT_CONFD), False
    if "fd" in on and not re.search(r"^rc_ulimit=", cur, re.M):
        os.makedirs(os.path.dirname(OPT_CONFD), exist_ok=True)
        if not wfile(OPT_CONFD, (cur + "\\n" if cur else "") + m.group(0) + "\\n"):
            return False  # 没搬成：旧文件先留着，下次再试
        moved = True
    rest = "\\n".join(ln for ln in old.splitlines() if not ln.startswith("rc_ulimit=")).strip()
    wfile(OPT_CONFD_OLD, rest + "\\n" if rest else "")
    return moved


def opt_fix_ulimit():
    """旧版写死 rc_ulimit="-n 1048576"：在硬上限更低的 LXC 容器里会让核心启动失败，按实际上限改小"""
    txt = rfile(OPT_CONFD)
    m = re.search(r'^rc_ulimit="-n (\\d+)"', txt, re.M)
    if m and int(m.group(1)) > nofile_target():
        wfile(OPT_CONFD, txt.replace(m.group(0), f'rc_ulimit="-n {nofile_target()}"') + ("" if txt.endswith("\\n") else "\\n"))


def _opt_locald(on, rps_ifs=None):
    """开机脚本：RPS 与 CPU 调频不是 sysctl，由 /etc/local.d 在每次启动时重新写入。
    rps_ifs：没有物理网卡（容器的 veth）时要写的网卡名；None 表示和以前一样写全部物理网卡"""
    lines = ["#!/bin/sh", "# 由 Shunt 面板生成：系统优化（开机执行）"]
    if "rps" in on:
        lines += [f"MASK={cpu_mask()}"]
        if rps_ifs:  # 容器：网卡是 veth，没有 device 链接，按名字写（容器重启时 veth 重建，这里重新写入）
            lines += [f"for q in {' '.join(f'/sys/class/net/{i}/queues/rx-*' for i in rps_ifs if re.fullmatch(r'[A-Za-z0-9_.@-]+', i))}; do",
                      '  echo $MASK > "$q/rps_cpus" 2>/dev/null; echo 4096 > "$q/rps_flow_cnt" 2>/dev/null',
                      "done"]
        else:
            lines += ["for q in /sys/class/net/*/queues/rx-*; do",
                      '  i=${q#/sys/class/net/}; i=${i%%/*}; [ -e "/sys/class/net/$i/device" ] || continue',
                      '  echo $MASK > "$q/rps_cpus" 2>/dev/null; echo 4096 > "$q/rps_flow_cnt" 2>/dev/null',
                      "done"]
    if "gov" in on:
        lines += ["for g in /sys/devices/system/cpu/cpu[0-9]*/cpufreq/scaling_governor; do echo performance > \\"$g\\" 2>/dev/null; done"]
    if "bbr" in on:
        lines += ["modprobe tcp_bbr 2>/dev/null; modprobe sch_fq 2>/dev/null"]
    if "conntrack" in on:
        lines += ["modprobe nf_conntrack 2>/dev/null"]
    # 开机时 sysctl 服务可能早于模块加载（conntrack / bbr 参数会写入失败），这里再应用一次
    lines += ["[ -f " + OPT_SYSCTL + " ] && sysctl -q -p " + OPT_SYSCTL + " 2>/dev/null", "exit 0"]
    return "\\n".join(lines) + "\\n"


def opt_apply(ids):
    """应用选中的优化项（未选中的恢复原值）；返回 (ok, 消息, 每项错误)"""
    with OPT_LOCK:
        items = {it["id"]: it for it in opt_items()}
        want = [i for i in ids if i in items and items[i]["ok"]]
        d = load()
        prev = set(d.get("sysopt") or [])
        orig = dict(d.get("sysopt_orig") or {})
        mods = list(d.get("sysopt_mods") or [])
        errs = []
        if "bbr" in want and not in_container():
            sh("modprobe tcp_bbr; modprobe sch_fq")
            mf = os.path.join(ETC, "modules")
            if "tcp_bbr" not in rfile(mf).split():
                try:
                    with open(mf, "a") as f:
                        f.write("tcp_bbr\\n")
                    mods.append("tcp_bbr")
                except OSError as e:
                    errs.append(f"写入 /etc/modules 失败：{e}")
        if "conntrack" in want and not in_container():
            sh("modprobe nf_conntrack")
        # sysctl：先记住原值，再写入；取消的项恢复原值
        conf = ["# 由 Shunt 面板生成：系统优化（取消请在面板「设置 → 系统优化」中关闭）"]
        for iid, it in items.items():
            for k, v in it["sysctl"].items():
                if iid in want:
                    if k not in orig and rsys(k) is not None:
                        orig[k] = rsys(k)
                    e = wsys(k, v)
                    if e:
                        errs.append(e)
                    conf.append(f"{k} = {v}")
                elif iid in prev and k in orig:
                    wsys(k, orig[k])
        try:
            os.makedirs(os.path.dirname(OPT_SYSCTL), exist_ok=True)
            if len(conf) > 1:
                with open(OPT_SYSCTL, "w") as f:
                    f.write("\\n".join(conf) + "\\n")
            elif os.path.exists(OPT_SYSCTL):
                os.remove(OPT_SYSCTL)
        except OSError as e:
            errs.append(f"写入 {OPT_SYSCTL} 失败：{e}")
        # 核心文件句柄
        try:
            txt = rfile(OPT_CONFD)
            txt = "\\n".join(l for l in txt.splitlines() if not l.startswith("rc_ulimit=")).strip()
            if "fd" in want:
                txt = (txt + "\\n" if txt else "") + f'rc_ulimit="-n {nofile_target()}"'
            if txt or os.path.exists(OPT_CONFD):
                os.makedirs(os.path.dirname(OPT_CONFD), exist_ok=True)
                with open(OPT_CONFD, "w") as f:
                    f.write(txt + "\\n" if txt else "")
        except OSError as e:
            errs.append(f"写入 {OPT_CONFD} 失败：{e}")
        # RPS：只写试过能写的队列（opt_items 里逐个试写过）；RFS 的 rps_flow_cnt 写不进去不算失败
        mask = cpu_mask()
        if "rps" in want:
            for q in items["rps"].get("queues") or []:
                orig.setdefault("rps:" + q, rfile(os.path.join(q, "rps_cpus"), "0"))
                if not wfile(os.path.join(q, "rps_cpus"), mask):
                    errs.append(f"{q.split('/class/net/')[-1].split('/')[0]} RPS 写入失败")
                wfile(os.path.join(q, "rps_flow_cnt"), 4096)
        elif "rps" in prev:  # 按记下的原值恢复（网卡列表可能已经变了，不按当前网卡找）
            for key in [k for k in orig if k.startswith("rps:")]:
                q = key[4:]
                wfile(os.path.join(q, "rps_cpus"), orig[key])
                wfile(os.path.join(q, "rps_flow_cnt"), 0)
        # CPU 调频
        for g in cpu_govs():
            key = "gov:" + g
            if "gov" in want:
                orig.setdefault(key, rfile(g))
                if not wfile(g, "performance"):
                    errs.append("CPU 调频写入失败")
            elif "gov" in prev and key in orig:
                wfile(g, orig[key])
        # 开机脚本
        try:
            if set(want) - {"ntp"}:
                os.makedirs(os.path.dirname(OPT_LOCALD), exist_ok=True)
                with open(OPT_LOCALD, "w") as f:
                    f.write(_opt_locald(set(want), None if net_ifaces() else sorted(
                        {q.split("/class/net/")[1].split("/")[0] for q in items["rps"].get("queues") or []})))
                os.chmod(OPT_LOCALD, 0o755)
                sh("rc-update add local default")
            elif os.path.exists(OPT_LOCALD):
                os.remove(OPT_LOCALD)
        except OSError as e:
            errs.append(f"写入开机脚本失败：{e}")
        # 时间同步
        if "ntp" in want and "ntp" not in prev and not ntp_running():
            code, out = sh("apk add --no-cache chrony && rc-update add chronyd default && rc-service chronyd start", timeout=120)
            if code != 0:
                errs.append("安装 chrony 失败：" + out[-150:])
        elif "ntp" in prev and "ntp" not in want:
            sh("rc-service chronyd stop; rc-update del chronyd default")
        if not want:  # 全部关闭：清掉记录，下次重新读取原值
            mf = os.path.join(ETC, "modules")
            if mods:
                ls = [l for l in rfile(mf).splitlines() if l.strip() not in mods]
                wfile(mf, "\\n".join(ls) + ("\\n" if ls else ""))
            orig, mods = {}, []
        update(lambda x: x.update({"sysopt": want, "sysopt_orig": orig, "sysopt_mods": mods}))
        fd_changed = ("fd" in want) != ("fd" in prev)
        msg = f"已应用 {len(want)} 项优化" if want else "已全部恢复为系统默认值"
        if fd_changed:
            msg += "；文件句柄上限在下次重启核心后生效"
        return not errs, msg + ("" if not errs else "；部分失败：" + "；".join(errs[:4])), errs


def sh(cmd, timeout=60):
    """shell=True 是有意的：大量调用方依赖 shell 特性（管道、重定向、&& 等），不要改成 shell=False。
    约定：拼进 cmd 的不可信输入（远端文件名、环境变量、用户输入）调用方必须先用 shlex.quote() 包裹。"""
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout + p.stderr).strip()
    except Exception as e:
        return 1, str(e)


_ANSI = re.compile(r"\\x1b\\[[0-9;]*m")
_RC_BUSY = re.compile(r"already (?:starting|stopping)|is (?:starting|stopping)|has started, but is inactive", re.I)


SVC_OP = threading.RLock()  # 核心服务控制（启动 / 停止 / 重启）全局互斥：面板按钮、看门狗、定时任务、切换 / 更新内核共用，避免两个 rc-service 并发互相打断


PROC = os.environ.get("PANEL_PROC", "/proc")
CORE_BINS = None  # 核心可执行文件路径；None 时取 honk-core 默认路径（测试可覆盖）
_CHECK_ARGS = {"-t", "check", "version", "-v", "format", "rule-set", "generate", "merge"}  # selftest / 校验 / 查版本，不是常驻核心


def core_procs(bins=None):
    """所有正在运行的核心进程 pid（按可执行文件识别，不依赖 pid 文件）。
    OpenRC 被 zap、服务迁移或手动在 SSH 里运行过的核心不在 pid 文件里：rc-service stop 停不掉它，
    它占着 9090 控制端口，面板就一直显示「运行中」，新启动的核心也会因端口被占立即退出。
    bins：只找这些程序的进程"""
    if bins is None:
        bins = CORE_BINS
    if bins is None:
        from .honk import HONK_BIN
        bins = (HONK_BIN,)
    want = {os.path.realpath(b) for b in bins if b}
    out = []
    try:
        names = os.listdir(PROC)
    except OSError:
        return out
    me = os.getpid()
    for n in names:
        if not n.isdigit() or int(n) == me:
            continue
        try:
            exe = os.readlink(os.path.join(PROC, n, "exe"))
            with open(os.path.join(PROC, n, "cmdline"), "rb") as f:
                args = f.read().split(b"\\0")
        except OSError:
            continue
        if not args[0]:  # 命令行为空：进程正在 exec（程序已换、命令行还没就位）或已是僵尸，认不出是不是 -t 校验，先不算
            continue  # 校验进程不算常驻核心
        if exe.endswith(" (deleted)"):  # 内核更新替换了二进制，旧进程还在跑
            exe = exe[:-10]
        if os.path.realpath(exe) not in want and exe not in want:
            continue
        if any(a.decode("utf-8", "ignore") in _CHECK_ARGS for a in args[1:]):
            continue
        out.append(int(n))
    return out


def kill_core_procs(grace=15, bins=None):
    """结束全部核心进程（bins：只结束这些程序的）：先 TERM，grace 秒后还在就 KILL。返回结束的个数"""
    import signal
    pids = core_procs(bins)
    for p in pids:
        try:
            os.kill(p, signal.SIGTERM)
        except OSError:
            pass
    end = time.time() + grace
    while time.time() < end and any(_alive(p) for p in pids):
        time.sleep(0.2)
    for p in pids:
        if _alive(p):
            try:
                os.kill(p, signal.SIGKILL)
            except OSError:
                pass
    return len(pids)


def _alive(pid):
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:  # 已退出但还没被回收的僵尸进程不算
        with open(os.path.join(PROC, str(pid), "stat")) as f:
            return f.read().rsplit(")", 1)[-1].split()[0] != "Z"
    except (OSError, IndexError):
        return True


def _rc_once(cmd, timeout):
    import signal, tempfile
    with tempfile.TemporaryFile() as f:
        try:
            # 输出写临时文件而不是管道：核心 / start_post 拉起的子进程会继承管道，用 capture_output 时
            # 调用方要一直等到这些子进程退出（或 90 秒超时），按钮看起来就像「没反应」
            # 单独的进程组：超时时连同 rc-service / openrc-run 子进程一起杀掉，不留一个仍在 stopping 的孤儿
            #（核心本身由 start-stop-daemon 另起会话，不在这个进程组里，不受影响）
            pr = subprocess.Popen(cmd, shell=True, stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT,
                                  start_new_session=True)
            try:
                code = pr.wait(timeout)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(pr.pid, signal.SIGKILL)
                except OSError:
                    pr.kill()
                pr.wait()
                code = 124
        except OSError as e:
            return 1, str(e)
        f.seek(0)
        out = _ANSI.sub("", f.read(64 << 10).decode("utf-8", "ignore")).strip()
    return code, (out + ("\\n（命令超时）" if code == 124 else "")).strip()


def rc_run(act, timeout=90):
    """rc-service <核心> start|stop|restart。OpenRC 卡在 starting / stopping 时先 zap 再重试一次；
    超时（124）时先 zap，避免 OpenRC 一直停在 starting / stopping，下次操作直接报 already stopping"""
    with SVC_OP:
        if act in ("start", "restart"):
            _keep_core_log(act)
        if act in ("start", "restart"):
            _core_prep()  # 启动前按当前设置生成 honk 配置（失败不拦启动，init.d 照旧 --gen）
        return _rc_run(act, timeout)


def _keep_core_log(act):
    """start_pre 会清空核心日志：启动前先把上次运行的日志末尾另存（logclean.core_log_keep），崩溃原因不随重启丢失"""
    try:
        from .logclean import core_log_keep
        core_log_keep("启动核心" if act == "start" else "重启核心")
    except Exception as e:
        print("keep core log", e, flush=True)


def _core_prep():
    """见 cli.core_prep：失败只记日志，init.d 照旧 --gen"""
    try:
        from .cli import core_prep
        return core_prep()
    except Exception as e:
        from .errlog import log_err
        log_err("启动核心前生成配置", e)
        return False


def _rc_run(act, timeout):
    code, out = _rc_once(f"{SVC} {act}", timeout)
    if code != 0 and code != 124 and _RC_BUSY.search(out):
        # zap 只清 OpenRC 的状态，不碰进程：先把核心进程结束掉，否则旧核心变成没人管的孤儿，
        # 之后 stop 停不掉它、新核心又抢不到端口
        kill_core_procs()
        _rc_once(f"{SVC} zap", 15)
        code, out = _rc_once(f"{SVC} {act}", timeout)
        out = "（服务状态卡住，已自动 zap 后重试）\\n" + out
    elif code == 124:
        if act == "stop":
            kill_core_procs()
        _rc_once(f"{SVC} zap", 15)
    return code, out


def svc_restart(timeout=90, why="面板重启核心", cancel=None):
    """重启核心服务。重启及启动后的加载期（大规则集、Fake-IP 缓存）内看门狗暂停判定，
    否则启动慢一点就会被看门狗当成「无响应」再重启一次，形成连环重启。
    cancel：拿到服务锁后再调用一次，返回真就放弃重启（看门狗用：等锁期间用户点了「停止」，不能再把核心拉起来）"""
    with SVC_OP:
        if cancel is not None and cancel():
            return 1, "已取消：核心已被手动停止"
        wd_hold(timeout + 60, why)
        print(time.strftime("%F %T"), f"[核心] 重启：{why}", flush=True)  # 每次重启核心都留一行带时间的原因（v9.4.16）
        try:
            return rc_run("restart", timeout=timeout)
        finally:
            wd_hold(60, why, reset=True)  # 命令返回后只再给 60 秒加载时间
            try:
                from .ipinfo import reset as ip_reset
                ip_reset()  # 概览 IP 信息：重启后重新查，出口可能已变
            except Exception:
                pass


def proxy_opener(proxy=True):
    """下载用 opener。honk 没有 mixed 入站口：本机流量由 eBPF 按规则分流，
    proxy 参数只保留兼容签名，两种都直连建 socket（走不走节点由 honk 路由决定）。
    SafeRedirectHandler 替换默认重定向处理器：跟随 302 前校验目标为公网地址（SSRF 防护）"""
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), SafeRedirectHandler(via_proxy=False))


_RTT_CTX = None  # site_rtt 复用：SSL context 创建含 CA 加载，约几十 ms；context 本身线程安全


def _rtt_ctx():
    global _RTT_CTX
    if _RTT_CTX is None:
        _RTT_CTX = ssl.create_default_context()
    return _RTT_CTX


def _rtt_fallback(c, first):
    """不能在同一连接上再测一次时的延迟：退回首次总耗时"""
    return first


def _rtt_open(url, timeout=6):
    """直连建立一条连接并发出第一次请求（本机流量由 honk eBPF 分流；DNS、TCP、TLS 握手与首包都在这里，不计入延迟）。
    返回 (连接, 请求路径, 请求头, 第一次总耗时 ms, 连接是否可复用)；连接由调用方关闭"""
    u = urlsplit(url)
    https = u.scheme == "https"
    port = u.port or (443 if https else 80)
    path = (u.path or "/") + ("?" + u.query if u.query else "")
    hdr = {"User-Agent": "curl/8", "Accept": "*/*", "Connection": "keep-alive"}
    c = (http.client.HTTPSConnection(u.hostname, port, timeout=timeout, context=_rtt_ctx()) if https
         else http.client.HTTPConnection(u.hostname, port, timeout=timeout))
    try:
        st = time.time()
        c.request("HEAD", path, headers=hdr)
        r = c.getresponse()
        r.read()
        return c, path, hdr, int((time.time() - st) * 1000), not r.will_close
    except BaseException:
        c.close()
        raise


def _rtt_second(c, path, hdr, first):
    """在已建立的连接上再请求一次，只计这一次的往返；失败时退回第一次的总耗时"""
    try:
        st = time.time()
        c.request("HEAD", path, headers=hdr)
        c.getresponse().read()
        return max(1, int((time.time() - st) * 1000))
    except Exception:
        return _rtt_fallback(c, first)


def site_rtt(url, timeout=6):
    """建立一条连接（DNS、TCP、TLS 握手不计时），在同一连接上再请求一次，只计这一次的往返。
    第二次请求失败时退回第一次的总耗时"""
    c, path, hdr, first, reuse = _rtt_open(url, timeout)
    try:
        return _rtt_second(c, path, hdr, first) if reuse else _rtt_fallback(c, first)
    finally:
        c.close()


def direct_rtt(timeout=6):
    """直连延迟，与概览「百度」卡片同一口径：连上百度复用连接只计第二次请求的往返。
    规则 / 直连模式下百度按 geosite:cn 直连，测到的就是直连；全局模式下改由核心测 DIRECT 出站（测两次取小）"""
    from .base import DIRECT_HC
    from urllib.parse import quote
    from .corehttp import core, core_json
    try:
        mode = str((core_json("/configs", timeout=3) or {}).get("mode") or "rule").lower()
    except (OSError, ValueError, TypeError, AttributeError):
        mode = "rule"
    if mode != "global":
        try:
            ms = site_rtt(DIRECT_HC, timeout=timeout)
            if ms and ms > 0:
                return ms
        except (OSError, http.client.HTTPException, ValueError):
            pass
    got = []
    for _ in range(2):
        try:
            code, raw = core("GET", f"/proxies/DIRECT/delay?url={quote(DIRECT_HC)}&timeout={timeout * 1000}", timeout=timeout + 2)
            ms = int(json.loads(raw).get("delay") or 0) if code == 200 else 0
        except (OSError, ValueError, TypeError, AttributeError):
            ms = 0
        if ms <= 0:
            break
        got.append(ms)
    if got:
        return min(got)
    try:
        from .ipinfo import _phys_iface
        iface = _phys_iface()
    except (OSError, ImportError):
        iface = None
    try:
        cmd = ["curl", "-s", "-I", "-o", "/dev/null", "-o", "/dev/null", "-w", "%{time_total}\\\\n", "--max-time", str(timeout), DIRECT_HC, DIRECT_HC]
        if iface:
            cmd[1:1] = ["--interface", iface]
        out = subprocess.check_output(cmd, text=True, timeout=timeout * 2 + 2).split()
        ms = int(float(out[-1]) * 1000) if out else 0
        return max(1, ms) if ms > 0 else -1
    except (OSError, ValueError, subprocess.SubprocessError):
        return -1


SITE_HIST, SITE_LOCK, SITE_LAST = {}, threading.Lock(), {"t": 0, "r": None}
SITE_HIST_N = 30  # 每个站点保留最近 30 次（约 30 分钟）


def delay_test(force=False):
    """概览服务测速：逐站串行建连（并发建连的 TLS 握手互相争抢 CPU，计时被拖慢），
    每站在同一连接上计 3 次往返取中位（v10.2.4）：单次采样在代理路径分钟级抖动下必然乱跳，
    .68 实测 YouTube 连测 256/109/852ms、Google 97ms 只是幸运样本，单次显示只会吓人。
    结果带 samples 与 range（最小–最大），前端显示中位、悬停看范围。
    多个浏览器同时打开概览时 20 秒内复用同一次结果，历史只记一次（中位）"""
    if not force:
        with SITE_LOCK:
            if SITE_LAST["r"] is not None and time.time() - SITE_LAST["t"] < 20:
                return SITE_LAST["r"]
    tests = load()["tests"] or TESTS
    try:
        from .corehttp import core_json
        _mode = str((core_json("/configs", timeout=3) or {}).get("mode") or "").lower()
        _mode = _mode if _mode in ("rule", "global", "direct") else ""
    except Exception:
        _mode = ""  # 模式未知如实标注：直连/全局下站点延迟口径与规则模式不同，不能假装经代理
    out = []
    for t in tests:
        samples = []
        err = ""
        try:
            c, path, hdr, first, reuse = _rtt_open(t["url"])
            try:
                if reuse:
                    for _ in range(3):
                        samples.append(_rtt_second(c, path, hdr, first))
                else:
                    samples.append(_rtt_fallback(c, first))
            finally:
                c.close()
        except Exception as e:
            samples = []
            err = str(e)[:120]  # 失败原因不吞：前端悬停可见，不只显示「超时」
        ok = sorted(v for v in samples if v and v > 0)
        ms = ok[len(ok) // 2] if ok else -1  # 3 次取中位；偶数次取靠后一位（偏保守）
        out.append({"name": t["name"], "url": t["url"], "ms": ms, "mode": _mode, "error": err,
                    "samples": samples, "range": [ok[0], ok[-1]] if ok else []})
    with SITE_LOCK:
        if not force and SITE_LAST["r"] is not None and time.time() - SITE_LAST["t"] < 20:
            return SITE_LAST["r"]  # 测速期间已有更新鲜的结果，直接复用，丢弃本次结果
        names = {o["name"] for o in out}
        for k in list(SITE_HIST):
            if k not in names:
                del SITE_HIST[k]
        for o in out:
            h = SITE_HIST.setdefault(o["name"], deque(maxlen=SITE_HIST_N))
            h.append(o["ms"])
            o["hist"] = list(h)
        SITE_LAST.update(t=time.time(), r=out)
        return out

# 站点图标：经代理下载 https://<host>/favicon.ico，失败再试 Google favicon 服务；缓存 7 天，失败的 1 小时内不重试
FAV_DIR = os.path.join(PANEL_DIR, "favicons")
FAV_FAIL = {}
FAV_FAIL_MAX = 2000  # 失败记录上限：超限淘汰最旧的，防止无界增长


def img_type(b):
    """按魔数识别位图图标，返回 Content-Type；SVG、HTML 等可执行脚本的格式一律不认（防 XSS）"""
    if b[:4] == b"\\x00\\x00\\x01\\x00":
        return "image/x-icon"
    if b[:8] == b"\\x89PNG\\r\\n\\x1a\\n":
        return "image/png"
    if b[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if b[:3] == b"\\xff\\xd8\\xff":
        return "image/jpeg"
    if b[:4] == b"RIFF" and b[8:12] == b"WEBP":
        return "image/webp"
    return None


def _is_img(b):
    return img_type(b) is not None


def fav_hosts(d=None):
    """允许取图标的站点：只限「延迟站点」列表里出现过的 host，防止面板被当作任意 URL 的同源代理"""
    tests = (d or load()).get("tests") or TESTS
    out = set()
    for t in tests:
        try:
            h = (urlsplit(str(t.get("url") or "")).hostname or "").lower()
        except (AttributeError, ValueError):
            continue
        if h:
            out.add(h)
    return out


def favicon(url, allowed=None):
    try:
        host = (urlsplit(url).hostname or "").lower()
    except ValueError:
        return None, None
    if not re.fullmatch(r"[a-z0-9.-]{1,253}", host):
        return None, None
    if host not in (fav_hosts() if allowed is None else allowed):
        return None, None
    path = os.path.join(FAV_DIR, host)
    try:
        if time.time() - os.path.getmtime(path) < 7 * 86400:
            with open(path, "rb") as f:
                b = f.read()
            ct = img_type(b)
            if ct:
                return b, ct
            os.remove(path)  # 旧版本缓存的 SVG 等非位图：删掉重新获取
    except OSError:
        pass
    if time.time() - FAV_FAIL.get(host, 0) < 3600:
        return None, None
    op = proxy_opener()
    root = ".".join(host.split(".")[-2:])  # api.telegram.org 没有图标时用 telegram.org 的
    tries = [f"https://{host}/favicon.ico"] + ([f"https://{root}/favicon.ico", f"https://www.{root}/favicon.ico"] if root != host else [])
    for u in tries + [f"https://www.google.com/s2/favicons?domain={host}&sz=64"]:
        try:
            dl_check(u, via_proxy=True)  # SSRF 防护：走代理下载，跳过本地 DNS 校验（字面内网 IP 仍拦截）
            with op.open(urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0"}), timeout=8) as r:
                b = r.read(256 * 1024)
            if len(b) > 60 and _is_img(b):
                os.makedirs(FAV_DIR, exist_ok=True)
                with open(path, "wb") as f:
                    f.write(b)
                return b, img_type(b)
        except Exception:
            pass
    if len(FAV_FAIL) >= FAV_FAIL_MAX:
        del FAV_FAIL[min(FAV_FAIL, key=FAV_FAIL.get)]  # 淘汰最旧的一条
    FAV_FAIL[host] = time.time()
    return None, None
'''
_SRC['shunt.core_common'] = '''"""核心公共定义（honk 专用版：唯一核心 honk-core）。

旧 data.json 里的 core 值（其他核心名）一律迁移为 honk：
data.normalize() 写回，active_core() 也不再看旧值，直接返回 "honk"。
"""
import os

from .errlog import log_err
from .base import PANEL_DIR
from .sysopt import wfile

# 订阅节点缓存目录：面板下载解析订阅后存这里，honk 配置生成时读（目录名沿用旧版，升级不丢缓存）
SUB_CACHE_DIR = os.path.join(PANEL_DIR, "sb_subs")
CORE_FILE = os.path.join(PANEL_DIR, "core")  # init.d/shunt-core 读取它决定启动哪个内核（恒为 honk）
CORE_PID = os.environ.get("PANEL_CORE_PID", "/run/shunt-core.pid" if (os.path.isfile("/etc/init.d/shunt-core")
                                                                       or os.path.isfile("/etc/systemd/system/shunt-core.service")) else "/run/mihomo.pid")
CORES = {"honk": "honk"}
SUB_UA = ("clash.meta", "v2rayN/6.45")  # 拉订阅时轮换的 UA（部分机场按 UA 下发不同格式）


def active_core(d=None):
    """当前核心：honk 专用版恒为 honk，旧 core 值忽略（normalize 会把 data.json 改写为 honk）"""
    return "honk"


def core_conf_path(kind=None):
    from .honk import HONK_CONF
    return HONK_CONF


def core_pid():
    """核心进程 pid（pid 文件 + 存活检查），不在运行返回 0"""
    try:
        with open(CORE_PID) as f:
            pid = int(f.read().strip())
        os.kill(pid, 0)
        return pid
    except Exception:
        return 0


def write_core_file(kind="honk"):
    try:
        wfile(CORE_FILE, "honk\\n")
    except OSError as e:
        log_err("记录当前内核", e)
'''
_SRC['shunt.groups'] = '''"""策略组"""
import json, os, re, time

from .base import (GROUPS_DEFAULT, GROUP_TYPES, G_AUTO, G_DIRECT, G_MANUAL, G_OTHER, G_SEL, G_STREAM,
                   PANEL_DIR, PRIMARY_REGIONS, REGIONS, SIDE_GROUPS, region_index_of)
from .corehttp import core_json
from .data import auto_name, load, read_json, safe
from .links import reserved_names
from .core_common import SUB_CACHE_DIR
PROV_FILE = os.path.join(PANEL_DIR, "provider_nodes.json")
PROV = {"t": 0, "data": None, "rev": 0, "pending": set()}  # rev：订阅节点名单每变化一次加一（/api/state 的策略组缓存键、/api/ping 版本号用）
RX_CACHE = {}
RX_CACHE_MAX = 512  # v9.2.4：缓存上限。排除名单正则里拼着用户删掉的节点名，每删一次就是一条新正则，以前缓存只增不减


def rx(pattern):
    """编译正则（缓存）；无效时返回 None"""
    try:
        return RX_CACHE[pattern]
    except KeyError:
        pass
    try:
        r = re.compile(pattern)
    except re.error:
        r = None
    if len(RX_CACHE) >= RX_CACHE_MAX:
        RX_CACHE.clear()  # 超过上限整体清空（重新编译很便宜），常驻进程内存不再随时间增长
    RX_CACHE[pattern] = r
    return r  # 返回局部变量：别的线程这时清空缓存也不会 KeyError


def sub_cache_path(name):
    return os.path.join(SUB_CACHE_DIR, safe(name) + ".json")


def sub_cache(name):
    return read_json(sub_cache_path(name), {}) or {}


def _file_sig(path):
    try:
        st = os.stat(path)
        return st.st_mtime_ns, st.st_size, st.st_ino
    except OSError:
        return None


_SUB_META = {}   # {订阅名: (文件签名, {"updated", "info"})}
_PN_CACHE = {}   # {"v": (键, {订阅名: [节点名]})}


def sub_meta(name):
    """订阅缓存里的更新时间与流量信息（按文件修改时间缓存）：每次 /api/px 都要，不必每次解析整份节点缓存"""
    path = sub_cache_path(name)
    sig = _file_sig(path)
    c = _SUB_META.get(name)
    if c and sig is not None and c[0] == sig:
        return c[1]
    j = sub_cache(name)
    meta = {"updated": j.get("updated"), "info": j.get("info") or {}}
    if sig is not None:
        _SUB_META[name] = (sig, meta)
    return meta


def sub_provider_nodes(d):
    """{订阅名: [节点名]}，名称已按全局去重（与生成的 honk 配置一致）。
    结果按「各订阅缓存文件签名 + 订阅名 / 已删节点 + 本地节点名 + 保留名」缓存，避免每次 /api/px
    都把全部订阅缓存（常有几百 KB～数 MB）重新读取解析"""
    try:
        key = json.dumps([[s["name"], sorted(sub_removed(s)), _file_sig(sub_cache_path(s["name"]))] for s in d["subs"]]
                         + [sorted(n["proxy"]["name"] for n in d.get("nodes", [])), sorted(reserved_names(d))], ensure_ascii=False, default=str)
    except Exception:
        key = None
    c = _PN_CACHE.get("v")
    if key is not None and c and c[0] == key:
        return {k: list(v) for k, v in c[1].items()}
    out = {k: [n for n, _ in v] for k, v in sub_outbounds(d).items()}
    if key is not None:
        _PN_CACHE["v"] = (key, out)
    return {k: list(v) for k, v in out.items()}


def sub_outbounds(d):
    """{订阅名: [(去重后的名称, 节点)]}；用户从订阅里删除的节点（removed，按原名精确匹配）在这里跳过，不用重新下载就生效"""
    taken = {n["proxy"]["name"] for n in d.get("nodes", [])} | reserved_names(d)
    out = {}
    for s in d["subs"]:
        lst = []
        gone = set(sub_removed(s))
        for p in sub_cache(s["name"]).get("nodes") or []:
            if str(p.get("name") or "") in gone:
                continue
            base = str(p.get("name") or "").strip() or "node"
            name, k = base, 2
            while name in taken:
                name, k = f"{base} ({k})", k + 1
            taken.add(name)
            lst.append((name, p))
        out[s["name"]] = lst
    return out


def provider_nodes(fresh=False):
    """订阅节点名 {订阅名: [节点名]}：honk 的订阅由面板下载解析，节点名直接取面板缓存"""
    now = time.time()
    if not fresh and PROV["data"] is not None and now - PROV["t"] < 60:
        return PROV["data"]
    data = sub_provider_nodes(load())
    prov_set(now, data)
    return data


def prov_set(now, data):
    """更新订阅节点名单缓存；名单有变化时 rev 加一"""
    if PROV["data"] is not None and data != PROV["data"]:
        PROV["rev"] += 1
    PROV.update(t=now, data=data)


def provider_rev():
    """订阅节点名单的版本：节点增删 / 改名后变化"""
    return PROV["rev"]


def gcfg(d):
    gc = dict(GROUPS_DEFAULT)
    gc.update({k: v for k, v in (d.get("groups_cfg") or {}).items() if k in GROUPS_DEFAULT})
    return gc  # 死字段 type/lb/rr/auto/lazy 不在 GROUPS_DEFAULT 里，旧数据带了也读不进来


def region_plan(d, names, use):
    """返回 [(地区名, 正则或 None, exclude 正则或 None, 手动节点, 节点总数, 是否未知)]，只保留确实有节点的地区。
    每个节点只归一个地区（多地区词按出现位置最早者，见 base.region_index_of）：
    以前逐地区正则全量匹配，「香港-台湾」在两地各计一次，地区总数之和大于节点数"""
    if not (use or names) or not d.get("region_groups", True):
        return []
    gc = gcfg(d)
    pn = provider_nodes() if use else {}
    subs = [s["name"] for s in d["subs"]]
    unknown = any(s not in pn for s in subs)
    pnames = [n for s in subs for n in pn.get(s, [])]
    limit = None if gc["extra"] else PRIMARY_REGIONS
    regs = REGIONS[:limit] if limit else REGIONS
    manual_by, total_by = {}, {}
    for n in names:
        i = region_index_of(n, limit)
        if i is not None:
            manual_by.setdefault(i, []).append(n)
            total_by[i] = total_by.get(i, 0) + 1
    for n in pnames:
        i = region_index_of(n, limit)
        if i is not None:
            total_by[i] = total_by.get(i, 0) + 1
    out = []
    for i, (rname, flt) in enumerate(regs):
        total = total_by.get(i, 0)
        if total or (unknown and i < PRIMARY_REGIONS):  # 订阅还没加载过：沿用旧行为，先生成 5 个常用地区
            out.append((rname, flt, None, manual_by.get(i, []), total, unknown))
    if gc["other"]:
        matched = [n for n in names if region_index_of(n, limit) is None]
        total = len(matched) + sum(1 for n in pnames if region_index_of(n, limit) is None)
        if total:
            out.append((G_OTHER, None, "|".join(f for _, f in regs), matched, total, unknown))
    return out


def all_node_names(d):
    """手动节点 + 已知订阅节点"""
    pn = provider_nodes() if d["subs"] else {}
    return [n["proxy"]["name"] for n in d.get("nodes", [])] + [n for s in d["subs"] for n in pn.get(s["name"], [])]


NAME_BAD = re.compile(r"[,#\\n\\r\\t\\"]")
NODE_NAME_MAX = 300  # 订阅节点名长度上限（removed / sub_nodes 校验）
NODE_LIST_MAX = 5000  # 一个订阅的已删节点 / 一个策略组勾选的订阅节点最多这么多条


def sub_removed(s):
    """订阅里被用户删除的节点名（原名，精确匹配）；字段缺失或格式不对时为空（兼容旧 data.json）"""
    v = s.get("removed") if isinstance(s, dict) else None
    return [x for x in v if isinstance(x, str) and x] if isinstance(v, list) else []


def node_name_ok(n):
    return isinstance(n, str) and 0 < len(n) <= NODE_NAME_MAX and "\\n" not in n and "\\r" not in n


def clean_removed(v, label="已删除节点"):
    """校验并规范化订阅的 removed：文本列表，去重，保持顺序"""
    if v is None:
        return []
    if not isinstance(v, list):
        raise ValueError(f"{label}应为列表")
    out = []
    for x in v:
        if not node_name_ok(x):
            raise ValueError(f"{label}里有无效的节点名（应为 1–{NODE_NAME_MAX} 字的文本）")
        if x not in out:
            out.append(x)
    if len(out) > NODE_LIST_MAX:
        raise ValueError(f"{label}过多（最多 {NODE_LIST_MAX} 个）")
    return out


def clean_sub_nodes(v):
    """自定义组勾选的订阅节点 [{sub, name}]：校验、去重、保持顺序"""
    if v is None:
        return []
    if not isinstance(v, list):
        raise ValueError("勾选的订阅节点应为列表")
    out, seen = [], set()
    for x in v:
        if not isinstance(x, dict) or not isinstance(x.get("sub"), str) or not x["sub"].strip() or not node_name_ok(x.get("name")):
            raise ValueError("勾选的订阅节点格式不正确（需要订阅名和节点名）")
        k = (x["sub"].strip(), x["name"])
        if k not in seen:
            seen.add(k)
            out.append({"sub": k[0], "name": k[1]})
    if len(out) > NODE_LIST_MAX:
        raise ValueError(f"勾选的订阅节点过多（最多 {NODE_LIST_MAX} 个）")
    return out


def names_rx(names):
    """精确匹配这些节点名的正则 ^(?:a|b)$：名字里的 [ ] ( ) | . + 空格等全部转义"""
    return "^(?:" + "|".join(re.escape(n).replace("`", r"\\x60") for n in names) + ")$"


def rx_or(a, b):
    """两条正则取并集（命中任一条即可）"""
    if not a:
        return b or ""
    if not b:
        return a
    return f"(?:{a})|{b}"


def sub_orig_nodes(d):
    """{订阅名: 节点原名集合}，只含当前确实可用的节点（已删除的不算）；
    某订阅还没下载过时不在结果里。原名取面板订阅缓存"""
    out = {}
    for s in d["subs"]:
        c = sub_cache(s["name"])
        if c.get("updated") or c.get("nodes"):
            gone = set(sub_removed(s))
            out[s["name"]] = {str(p.get("name") or "") for p in c.get("nodes") or []} - gone
    return out


def pick_plan(d, cg, orig=None):
    """自定义组勾选的订阅节点里还有效的部分 → {订阅名: [节点原名]}（按订阅顺序）。
    订阅已删除、节点已从订阅删除、或订阅里已经没有这个节点（已知节点名单时）都跳过，不让整份配置加载失败"""
    sn = cg.get("sub_nodes") or []
    if not sn:
        return {}
    if orig is None:
        orig = sub_orig_nodes(d)
    subs = {s["name"]: s for s in d["subs"]}
    want = {}
    for x in sn:
        s = subs.get(x["sub"])
        if not s or x["name"] in sub_removed(s):
            continue
        if x["sub"] in orig and x["name"] not in orig[x["sub"]]:
            continue
        lst = want.setdefault(x["sub"], [])
        if x["name"] not in lst:
            lst.append(x["name"])
    return {s["name"]: want[s["name"]] for s in d["subs"] if s["name"] in want}



KW_MAX = 20       # 动态组关键词最多几个
KW_LEN_MAX = 40   # 单个关键词最长


def clean_keywords(v):
    """动态组关键词规范化：字符串（逗号 / 中文逗号 / 顿号 / 分号分隔）或列表 → 逗号分隔字符串。
    去空白、去重（大小写不敏感，保留先出现的写法）；空 = 不启用动态组"""
    if v is None:
        return ""
    if isinstance(v, list):
        parts = [str(x) for x in v]
    elif isinstance(v, str):
        parts = re.split(r"[,，、;；]", v)
    else:
        raise ValueError("动态组关键词应为文本（逗号分隔）")
    out, seen = [], set()
    for x in parts:
        x = x.strip()
        if not x:
            continue
        if len(x) > KW_LEN_MAX or "\\n" in x or "\\r" in x:
            raise ValueError(f"动态组关键词「{x[:20]}」过长（单个最多 {KW_LEN_MAX} 字）")
        k = x.casefold()
        if k not in seen:
            seen.add(k)
            out.append(x)
    if len(out) > KW_MAX:
        raise ValueError(f"动态组关键词过多（最多 {KW_MAX} 个）")
    return ",".join(out)


def kw_list(keywords):
    """已规范化的关键词字符串 → 列表（空字符串 → []）"""
    return [x for x in str(keywords or "").split(",") if x]


def kw_match(name, keywords, mode="any"):
    """节点名是否命中动态组关键词：子串匹配、大小写不敏感；any=命中任一，all=全部命中。
    关键词为空时不命中（动态组未启用）"""
    ks = kw_list(keywords)
    if not ks:
        return False
    n = str(name or "").casefold()
    hits = [k.casefold() in n for k in ks]
    return all(hits) if mode == "all" else any(hits)


def clean_custom_group(b):
    """校验并规范化一个自定义策略组（不含引用检查）"""
    name = str(b.get("name") or "").strip()
    if not name or len(name) > 40 or NAME_BAD.search(name):
        raise ValueError("名称不能为空、不超过 40 字，且不能包含逗号、# 或引号")
    t = b.get("type") or "select"
    if t not in GROUP_TYPES:
        raise ValueError("类型只能是 select / url-test / fallback / load-balance / score")
    members = []
    for m in b.get("proxies") or []:
        m = str(m).strip()
        if m and m not in members:
            members.append(m)
    flt = str(b.get("filter") or "").strip()
    if flt and rx(flt) is None:
        raise ValueError(f"筛选正则无效：{flt}")
    sub_nodes = clean_sub_nodes(b.get("sub_nodes"))
    keywords = clean_keywords(b.get("keywords"))
    kw_mode = b.get("kw_mode") or "any"
    if kw_mode not in ("any", "all"):
        raise ValueError("动态组关键词匹配方式只能是 any（命中任一）/ all（全部命中）")
    if not members and not flt and not sub_nodes and not keywords:
        raise ValueError("请至少选择一个成员（策略组 / 手动节点 / 订阅节点），或填写筛选正则 / 动态组关键词")
    icon = str(b.get("icon") or "").strip()
    if icon and not re.match(r"^https?://\\S{4,500}$", icon):
        raise ValueError("图标必须是 http(s) 图片地址")
    g = {"name": name, "type": t, "proxies": members, "filter": flt, "subs": bool(b.get("subs", True)),
         "expose": bool(b.get("expose", True)), "icon": icon, "sub_nodes": sub_nodes,
         "keywords": keywords, "kw_mode": kw_mode}
    if t != "select":
        try:
            iv = int(b.get("interval") or 0)
            # 容差留空 = 跟随全局（策略组设置里的容差）；以前留空存成 0，全局改成 50 后自定义组仍按 0 频繁切换节点
            tol = None if b.get("tolerance") in (None, "") else int(b.get("tolerance"))
        except (TypeError, ValueError):
            raise ValueError("测速间隔 / 容差必须是数字")
        if iv and not 30 <= iv <= 86400:
            raise ValueError("测速间隔应在 30–86400 秒之间")
        if tol is not None and not 0 <= tol <= 1000:
            raise ValueError("容差应在 0–1000 ms 之间")
        g.update(interval=iv, tolerance=tol)
        if t == "fallback" and b.get("priority"):
            # 主备优先：成员按顺序是优先级，honk fallback 组原生按顺序探活切换
            g["priority"] = True
    return g




REGION_CODES = ["hk", "tw", "jp", "sg", "us", "kr", "gb", "de", "fr", "nl", "ca",
                "au", "ru", "in", "tr", "my", "th", "vn", "ph", "ar", "br"]  # 与 honk._HONK_REGION_CODES 同序


def node_region_code(name):
    """节点名 → 地区 code（多地区词按出现位置最早者，见 base.region_index_of）；都不命中为 other"""
    i = region_index_of(name)
    return REGION_CODES[i] if i is not None else "other"


def builtin_member_names(d, names=None):
    """内置组 tag → 真实成员节点名列表（与 honk 生成层同口径：media=港台日新美、ai=美日新，
    该范围没节点时回退全部；proxy 按 proxy_scope 限定地区）。供成员数显示与固定节点校验，
    以前成员数一律显示全部节点数，media/ai/地区组都是假显示。
    names 缺省取 all_node_names（手动+订阅已知节点；honk 生成时还会去重/跳过不支持协议，数可能略少）"""
    if names is None:
        names = all_node_names(d)
    by_region = {}
    for n in names:
        by_region.setdefault(node_region_code(n), []).append(n)
    media = [n for c in ("hk", "tw", "jp", "sg", "us") for n in by_region.get(c, [])] or list(names)
    ai = [n for c in ("us", "jp", "sg") for n in by_region.get(c, [])] or list(names)
    out = {"auto": list(names), "manual": list(names), "youtube": media, "netflix": media,
           "streaming": media, "ai_service": ai, "google": list(names), "telegram": list(names),
           "final": list(names)}
    for code in REGION_CODES + ["other"]:  # 没节点的地区也给空名单：以前缺键时调用方 members.get(tag, names) 回退全部，固定校验/成员数全错
        out[code] = list(by_region.get(code, []))
    scope = str(((d.get("honk") or {}).get("proxy_scope") if isinstance(d.get("honk"), dict) else "") or "")
    scope_code = ""
    if scope:
        if scope in (G_OTHER, auto_name(G_OTHER), "其他", "其他竞技"):
            scope_code = "other"
        else:
            for code, (rname, _flt) in zip(REGION_CODES, REGIONS):
                if scope in (rname, auto_name(rname)):
                    scope_code = code
                    break
    # scope 无法识别（旧数据/手改）：成员按空算并标记，绝不静默扩大成全部节点
    out["proxy"] = list(by_region.get(scope_code, [])) if scope_code else ([] if scope else list(names))
    out["_scope_code"] = scope_code
    out["_scope_invalid"] = bool(scope and not scope_code)
    out["_by_region"] = by_region
    return out


def honk_groups(d):
    """honk 实际生成的策略组视图 → (组名列表, {组名: meta})，供 /api/state、/api/groups 使用。
    与 honk.build_honk 对应：节点选择 / 手动选择 / 全局自动 / 地区竞技（有节点才有）/ 分流组 / 自定义组；
    没有地区负载均衡组（旧规则引用哈希/轮询组名时生成配置会映射到地区竞技组）。"""
    names = [n["proxy"]["name"] for n in d.get("nodes", []) if isinstance(n, dict) and isinstance(n.get("proxy"), dict)]
    plan = region_plan(d, names, [s["name"] for s in d.get("subs") or []])
    region_groups = [auto_name(r[0]) for r in plan]
    customs = [g for g in d.get("custom_groups") or [] if isinstance(g, dict) and g.get("name")]
    groups = [G_SEL] + region_groups + [G_MANUAL, G_AUTO, G_DIRECT] + list(SIDE_GROUPS) + [g["name"] for g in customs]
    groups = list(dict.fromkeys(groups))
    meta = {}
    for n in groups:
        if n == G_SEL:
            meta[n] = {"kind": "select", "type": "select", "filter": "", "subs": True, "icon": ""}
        elif n in region_groups:
            meta[n] = {"kind": "region", "type": "url-test", "filter": "", "subs": True, "icon": ""}
        elif n == G_MANUAL:
            meta[n] = {"kind": "manual", "type": "select", "filter": "", "subs": True, "icon": ""}
        elif n == G_AUTO:
            meta[n] = {"kind": "auto", "type": "url-test", "filter": "", "subs": True, "icon": ""}
        elif n == G_DIRECT:
            meta[n] = {"kind": "direct", "type": "select", "filter": "", "subs": False, "icon": ""}
        elif n in SIDE_GROUPS:
            from .honk import HONK_SERVICE_GROUPS, honk_cfg
            _hc = honk_cfg(d)
            _tag = "streaming" if n == G_STREAM else next((t for t, nm, _, _ in HONK_SERVICE_GROUPS if nm == n), "")
            _pol = _hc["group_policies"].get(_tag) or (_hc["group_policies"].get("streaming") if _tag in ("youtube", "netflix") else None) or "urltest"
            meta[n] = {"kind": "service", "type": {"selector": "select", "urltest": "url-test",
                       "fallback": "fallback", "loadbalance": "load-balance", "score": "score"}.get(_pol, "url-test"),
                       "filter": "", "subs": True, "icon": "", "tag": _tag, "policy": _pol}
    try:
        _members = builtin_member_names(d)
    except Exception:
        _members = {}
    for _n, _m in meta.items():
        _tag = _m.get("tag") or {"proxy": G_SEL}.get(_n, "")
        if _n == G_SEL:
            _m["members"] = len(_members.get("proxy", []))
        elif _n == G_MANUAL:
            _m["members"] = len(_members.get("manual", []))
        elif _n == G_AUTO:
            _m["members"] = len(_members.get("auto", []))
        elif _tag:
            _m["members"] = len(_members.get(_tag, []))
    kw_names = None
    for g in customs:
        m = {"kind": "custom", "type": g.get("type") or "select", "filter": g.get("filter", ""),
             "subs": bool(g.get("subs", True)), "icon": g.get("icon", ""),
             "expose": bool(g.get("expose", True)),
             "keywords": g.get("keywords", ""), "kw_mode": g.get("kw_mode") or "any"}
        if m["keywords"]:  # 动态组当前命中数（与 build_honk 同口径：含订阅节点时数全部，否则只数手动节点）
            if kw_names is None:
                kw_names = all_node_names(d)
            pool = kw_names if m["subs"] else names
            m["kw_count"] = sum(1 for n in pool if kw_match(n, m["keywords"], m["kw_mode"]))
        # 成员数近似真实口径：勾选成员 + 动态/筛选命中（以前前端只能拿全部节点数假显示）
        if m["keywords"]:
            m["members"] = m.get("kw_count", 0) + len([x for x in g.get("proxies") or []])
        elif g.get("filter"):
            _r = rx(g["filter"])
            _pool = all_node_names(d) if m["subs"] else names
            m["members"] = sum(1 for n in _pool if _r and _r.search(n)) + len(g.get("proxies") or [])
        else:
            m["members"] = len(g.get("proxies") or []) + len(g.get("sub_nodes") or [])
        meta[g["name"]] = m
    return groups, meta


def _iso_utc(t):
    g = time.gmtime(t)
    return "%04d-%02d-%02dT%02d:%02d:%02dZ" % g[:6]


def fake_providers(d, px=None):
    """honk 没有 proxy-provider：按 Clash /providers/proxies 的格式拼出订阅节点及其延迟，前端无需区分。
    px：调用方已经取到的 /proxies 的 proxies 部分（省掉一次向核心要整份 /proxies）"""
    if px is None:
        px = (core_json("/proxies", timeout=5) or {}).get("proxies") or {}
    out = {}
    pn = sub_provider_nodes(d)
    for s in d["subs"]:
        c = sub_meta(s["name"])
        names = pn.get(s["name"], [])
        upd = c.get("updated")
        out[s["name"]] = {"name": s["name"], "type": "Proxy", "vehicleType": "HTTP",
                          "updatedAt": _iso_utc(upd) if upd else "",
                          "subscriptionInfo": c.get("info") or {},
                          "proxies": [dict({"name": n, "type": (px.get(n) or {}).get("type", ""), "history": []}, **(px.get(n) or {}))
                                      for n in names]}
    return {"providers": out}
'''
_SRC['shunt.validate'] = '''"""/api/settings、/api/restore 的数据形状校验：残缺或类型不对的条目返回 400，不写进 data.json。

data.json 里一条坏数据（节点缺 proxy、绕过列表混入数字……）会让生成配置抛异常，
之后每次 /api/state 都 500，面板等于「变砖」。这里只查形状与取值范围，策略组引用等语义检查仍在各接口里做。"""
import ipaddress, re

from .base import DNS_LISTS, GROUPS_CFG_DEAD, GROUPS_DEFAULT
from .data import safe
from .groups import clean_custom_group, clean_removed

MAC_RX = re.compile(r"([0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}")
URL_RX = re.compile(r"^https?://\\S+$")
LIST_MAX = 20000


def _list(v, label):
    if not isinstance(v, list):
        raise ValueError(f"{label}应为列表")
    if len(v) > LIST_MAX:
        raise ValueError(f"{label}条目过多")
    return v


def _str(v, label, empty=False):
    if not isinstance(v, str):
        raise ValueError(f"{label}应为文本")
    v = v.strip()
    if not v and not empty:
        raise ValueError(f"{label}不能为空")
    return v


def _url(v, label):
    v = _str(v, label)
    if not URL_RX.match(v):
        raise ValueError(f"{label}应为 http(s) 地址：{v[:80]}")
    return v


def bypass_ok(x):
    if MAC_RX.fullmatch(x):
        return True
    if "%" in x:  # 以前 fe80::1%eth0 这种带网卡的地址也算合法：写进 nftables 集合语法错误、整份透明代理规则加载失败，
        return False
    try:
        ipaddress.ip_network(x, strict=False)
        return True
    except ValueError:
        return False


def clean_bypass(v):
    out = []
    for x in _list(v, "绕过设备"):
        x = _str(x, "绕过设备的条目", empty=True)
        if not x:
            continue
        if not bypass_ok(x):
            raise ValueError(f"绕过设备只能填 IP、网段或 MAC 地址：{x[:60]}")
        out.append(x)
    return out


def clean_tests(v):
    out = []
    for i, t in enumerate(_list(v, "延迟站点")):
        if not isinstance(t, dict):
            raise ValueError(f"延迟站点第 {i + 1} 项格式不正确")
        name = _str(t.get("name"), f"延迟站点第 {i + 1} 项的名称")
        out.append({"name": name[:40], "url": _url(t.get("url"), f"延迟站点「{name}」的网址")})
    if not out:
        raise ValueError("延迟站点不能为空")
    return out


def clean_rules(v):
    out = []
    for x in _list(v, "自定义规则"):
        x = _str(x, "自定义规则", empty=True)
        if "\\n" in x or "\\r" in x:
            raise ValueError("自定义规则不能含换行")
        if x:
            out.append(x)
    return out


def sub_name_clash(name, others):
    """订阅名只差符号（「机场 A」和「机场_A」）时会共用同一个节点缓存文件，互相覆盖：返回冲突的那个名字"""
    k = safe(name)
    return next((o for o in others if o != name and safe(o) == k), None)


def rename_sub_clashes(subs):
    """恢复备份时订阅名只差符号（会共用同一个节点缓存文件）：后出现的自动加 _2、_3… 改名。返回 (新列表, [(原名, 新名)])"""
    out, renames, keys, names = [], [], set(), {s["name"] for s in subs}
    for s in subs:
        name = s["name"]
        if safe(name) in keys:
            k = 2
            while f"{name}_{k}" in names or safe(f"{name}_{k}") in keys:
                k += 1
            new = f"{name}_{k}"
            renames.append((name, new))
            names.add(new)
            s = dict(s, name=new)
        keys.add(safe(s["name"]))
        out.append(s)
    return out, renames


def rename_sub_refs(groups, renames):
    """恢复时订阅被自动改名：自定义组里勾选的订阅节点 {sub, name} 跟着改指新名字（订阅自己的 removed 名单在订阅对象里，自然随它走）"""
    m = dict(renames or [])
    if not m:
        return groups
    out = []
    for g in groups or []:
        if isinstance(g, dict) and isinstance(g.get("sub_nodes"), list):
            g = dict(g, sub_nodes=[dict(x, sub=m.get(x.get("sub"), x.get("sub"))) if isinstance(x, dict) else x for x in g["sub_nodes"]])
        out.append(g)
    return out


def clean_subs(v):
    seen = set()
    out = []
    for i, s in enumerate(_list(v, "订阅")):
        if not isinstance(s, dict):
            raise ValueError(f"订阅第 {i + 1} 项格式不正确")
        name = _str(s.get("name"), f"订阅第 {i + 1} 项的名称")
        if name in seen:
            raise ValueError(f"订阅重名：{name}")
        seen.add(name)
        _url(s.get("url"), f"订阅「{name}」的地址")
        for k in ("filter", "exclude"):
            if s.get(k) is not None and not isinstance(s[k], str):
                raise ValueError(f"订阅「{name}」的 {k} 应为文本")
        if "removed" in s:  # 从订阅里删除的节点（v8.4.0）；旧备份没有这个字段
            s = dict(s, removed=clean_removed(s["removed"], f"订阅「{name}」的已删除节点"))
        out.append(s)
    return out


def clean_nodes(v):
    for i, n in enumerate(_list(v, "节点")):
        p = n.get("proxy") if isinstance(n, dict) else None
        if not isinstance(p, dict):
            raise ValueError(f"节点第 {i + 1} 项缺少 proxy")
        name = _str(p.get("name"), f"节点第 {i + 1} 项的名称")
        _str(p.get("type"), f"节点「{name}」的类型")
        _str(p.get("server"), f"节点「{name}」的服务器")
        port = p.get("port")
        try:
            ok = not isinstance(port, bool) and 0 < int(port) < 65536
        except (TypeError, ValueError):
            ok = False
        if not ok:
            raise ValueError(f"节点「{name}」的端口无效")
    return v


def clean_custom_groups(v):
    out, seen = [], set()
    for i, g in enumerate(_list(v, "自定义策略组")):
        if not isinstance(g, dict):
            raise ValueError(f"自定义策略组第 {i + 1} 项格式不正确")
        g = clean_custom_group(g)
        if g["name"] in seen:
            raise ValueError(f"策略组重名：{g['name']}")
        seen.add(g["name"])
        out.append(g)
    return out


def clean_adblock(v):
    if not isinstance(v, dict):
        raise ValueError("广告拦截设置应为对象")
    for i, l in enumerate(_list(v.get("lists", []), "广告拦截列表")):
        if not isinstance(l, dict) or not isinstance(l.get("id"), str) or not l["id"].strip():
            raise ValueError(f"广告拦截列表第 {i + 1} 项格式不正确")
        _url(l.get("url"), f"广告拦截列表「{l['id']}」的地址")
        if l.get("scope", "all") not in ("all", "cn", "proxy"):
            raise ValueError(f"广告拦截列表「{l['id']}」的生效范围无效（all / cn / proxy）")
        if "suffix" in l and not isinstance(l["suffix"], bool):
            raise ValueError(f"广告拦截列表「{l['id']}」的 suffix 应为布尔值")
    for k, label in (("black", "黑名单"), ("black_cn", "国内直连黑名单"), ("black_proxy", "国外代理黑名单"), ("white", "白名单")):
        for x in _list(v.get(k, []), label):
            _str(x, label, empty=True)
    if "interval" in v and v["interval"] not in (0, 21600, 43200, 86400, 259200, 604800):
        raise ValueError("广告拦截更新间隔无效（0 = 不自动更新）")
    for k in ("enabled", "dns"):  # dns 是独立开关（DNS 层），恢复时不与 enabled 强制同步
        if k in v and not isinstance(v[k], bool):
            raise ValueError(f"广告拦截 {k} 应为布尔值")
    return v


def clean_groups_cfg(v):
    """策略组设置：只留真实生效字段，旧死字段（type/lb/rr/auto/lazy）静默丢弃兼容旧备份"""
    if not isinstance(v, dict):
        raise ValueError("地区分组设置应为对象")
    out = {}
    for k, val in v.items():
        if k in GROUPS_CFG_DEAD:
            continue
        if k not in GROUPS_DEFAULT:
            continue
        if k in ("extra", "other"):
            out[k] = bool(val)
        elif k == "url":
            out[k] = _url(val, "测速地址")
        elif k == "interval":
            out[k] = _int("测速间隔", 30, 3600)(val)
        elif k == "tolerance":
            out[k] = _int("容差", 0, 1000)(val)
    return out


def clean_devices(v):
    if not isinstance(v, dict) or not all(isinstance(k, str) and isinstance(x, str) for k, x in v.items()):
        raise ValueError("设备备注格式不正确")
    return v


def clean_schedule(v):
    if not isinstance(v, dict):
        raise ValueError("定时任务应为对象")
    for k in ("sub_update", "core_restart", "geo_update"):
        x = v.get(k) or ""
        # sub_update 可存逗号分隔的多个时刻（默认 08:00,20:00 两次），其余单时刻
        parts = [t.strip() for t in x.split(",")] if isinstance(x, str) and k == "sub_update" else [x]
        if not isinstance(x, str) or any(t and not re.fullmatch(r"([01]\\d|2[0-3]):[0-5]\\d", t) for t in parts):
            raise ValueError(f"定时任务时间格式应为 HH:MM：{x}")
    try:
        int(v.get("latency") or 0)
    except (TypeError, ValueError):
        raise ValueError("自动测速间隔应为数字")
    return v


def _dict(label):
    def f(v):
        if not isinstance(v, dict):
            raise ValueError(f"{label}应为对象")
        return v
    return f


def _int(label, lo=0, hi=10**9):
    def f(v):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
            raise ValueError(f"{label}应为 {lo}–{hi} 的数字")
        return int(v)
    return f


def _bool(v):
    return bool(v)


def _text(label):
    def f(v):
        if v is None:
            return ""
        if not isinstance(v, (str, int)) or isinstance(v, bool):
            raise ValueError(f"{label}应为文本")
        return str(v).strip()
    return f


def _choice(label, opts):
    def f(v):
        if v not in opts:
            raise ValueError(f"{label}只能是 " + " / ".join(opts))
        return v
    return f


def _dns(v):
    if not isinstance(v, dict):
        raise ValueError("DNS 设置应为对象")
    for k in DNS_LISTS + ("hosts",):  # 旧版的 policies / fake_filter 等键 honk 不读，不校验
        if k in v and not isinstance(v[k], list):
            raise ValueError(f"DNS 的 {k} 应为列表")
    return v


CLEANERS = {
    "bypass": clean_bypass, "tests": clean_tests, "rules": clean_rules, "subs": clean_subs,
    "nodes": clean_nodes, "custom_groups": clean_custom_groups, "adblock": clean_adblock, "devices": clean_devices,
    "schedule": clean_schedule, "dns": _dns, "groups_cfg": clean_groups_cfg,
    "sub_interval": _int("订阅更新间隔", 0, 10**8), "log_limit": _int("日志上限", 1, 100),
    "region_groups": _bool, "ipv6": _bool, "watchdog": _bool,
    "tg_token": _text("Telegram Token"), "tg_chat": _text("Telegram Chat ID"), "gh_proxy": _text("GitHub 加速地址"), "gh_token": _text("GitHub Token"),
    "gh_mode": _choice("GitHub 下载方式", ("auto", "proxy", "direct")),
    "mode": _choice("代理模式", ("rule", "global", "direct")),
}


def clean_fields(b, keys):
    """按 CLEANERS 校验并规范化 b 中出现在 keys 里的字段，返回新 dict；有问题抛 ValueError（提示可直接给用户看）"""
    if not isinstance(b, dict):
        raise ValueError("请求内容应为 JSON 对象")
    out = {}
    for k in keys:
        if k in b:
            fn = CLEANERS.get(k)
            out[k] = fn(b[k]) if fn else b[k]
    return out
'''
_SRC['shunt.corehttp'] = '''"""核心控制器 HTTP（叶子模块）：与 honk-core 控制器 API 对话。

从 core.py 拆出：只依赖 base、data，无环；core.py 及其他模块从这里导入。
honk 的组 tag 是 ASCII（proxy/manual/auto/jp/ai_service/streaming/custom_*），
面板内部与 UI 统一用中文组名（🚀 节点选择等）：本模块在请求/应答两端翻译，
其余模块不用感知 honk 的组名差异。honk 模块只在调用时懒导入，避免循环导入。
"""
import json
import os
import re
import urllib.request
import urllib.error
from urllib.parse import quote, unquote

import threading

from .base import CTRL, DATA_FILE, test_url, MASS_TEST, mass_begin, mass_end
from .data import load

DIRECT_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # 访问本机控制器绝不走系统代理


_SECRET = [None, ""]


def ctrl_secret():
    """控制器密钥按 data.json 修改时间缓存：每秒的实时请求不再反复读取解析整份配置"""
    try:
        st = os.stat(DATA_FILE)
        key = (st.st_mtime_ns, st.st_size)
    except OSError:
        key = None
    if key is None or _SECRET[0] != key:
        _SECRET[:] = [key, load()["secret"]]
    return _SECRET[1]


def _honk_maps():
    """返回 (tag→面板组名, 面板组名→tag)；读不到数据时 (None, None)"""
    try:
        d = load()
        from .honk import honk_group_aliases, honk_group_tags
        return honk_group_aliases(d), honk_group_tags(d)
    except Exception:
        return None, None


# score 绝不能译成 URLTest：align 按 type 挑滞后组全量测速，score 组被误译就会每轮重载全量测一遍吃 Workers 配额
_HONK_TYPE = {"selector": "Selector", "urltest": "URLTest", "url_test": "URLTest", "load_balance": "LoadBalance",
              "loadbalance": "LoadBalance", "fallback": "Fallback", "score": "Score"}


def _honk_req(path, body, tags):
    """请求翻译：/proxies/<组>、/group/<组>/delay 路径里的面板组名 → honk tag；
    PUT 选节点的 body.name 若是面板组名也翻译（节点原名不在 tags 里，不受影响）"""
    m = re.match(r"^/(proxies|group)/([^/?]+)(/delay)?(\\?.*)?$", path)
    if m:
        name = unquote(m.group(2))
        if name in tags:
            path = "/" + m.group(1) + "/" + quote(tags[name], safe="") + (m.group(3) or "") + (m.group(4) or "")
    if isinstance(body, dict) and isinstance(body.get("name"), str) and body["name"] in tags:
        body = dict(body, name=tags[body["name"]])
    return path, body


def _honk_resp(raw, aliases):
    """应答翻译：/proxies 的组键名/name/now/all、连接 chains 里的 honk tag → 面板组名；
    组 type 小写（selector/urltest…）规范成 UI 认的 Selector/URLTest…。
    只翻译组条目（有 all）与 direct/block 内置，节点原名不动"""
    try:
        j = json.loads(raw)
    except Exception:
        return raw
    if not isinstance(j, dict):
        return raw
    changed = False

    def tr(v):
        return aliases.get(v, v) if isinstance(v, str) else v

    px = j.get("proxies")
    if isinstance(px, dict):
        out = {}
        for k, v in px.items():
            if isinstance(v, dict) and ("all" in v or k in ("direct", "block", "GLOBAL")):
                nk = tr(k)
                v = dict(v)
                if isinstance(v.get("name"), str):
                    v["name"] = tr(v["name"])
                if isinstance(v.get("now"), str):
                    v["now"] = tr(v["now"])
                if isinstance(v.get("all"), list):
                    v["all"] = [tr(x) for x in v["all"]]
                if isinstance(v.get("type"), str) and v["type"] in _HONK_TYPE:
                    v["type"] = _HONK_TYPE[v["type"]]
                out[nk] = v
                changed = changed or nk != k
            else:
                out[k] = v
        j["proxies"] = out
    # 单个组查询 GET /proxies/<组>：顶层就是组对象
    if isinstance(j.get("all"), list) and isinstance(j.get("name"), str):
        j = dict(j)
        j["name"] = tr(j["name"])
        if isinstance(j.get("now"), str):
            j["now"] = tr(j["now"])
        j["all"] = [tr(x) for x in j["all"]]
        if isinstance(j.get("type"), str) and j["type"] in _HONK_TYPE:
            j["type"] = _HONK_TYPE[j["type"]]
        changed = True
    rules = j.get("rules")
    if isinstance(rules, list):  # /rules 的 proxy 是 honk tag（proxy/streaming/…）：不翻译拓扑页顶层组全对不上、链路为空
        for r in rules:
            if isinstance(r, dict) and isinstance(r.get("proxy"), str):
                r["proxy"] = tr(r["proxy"])
                changed = True
    conns = j.get("connections")
    if isinstance(conns, list):
        for c in conns:
            if isinstance(c, dict) and isinstance(c.get("chains"), list):
                c["chains"] = [tr(x) for x in c["chains"]]
                changed = True
    return json.dumps(j, ensure_ascii=False).encode() if changed else raw


def core(method, path, body=None, timeout=10):
    aliases, tags = _honk_maps()
    if tags:
        path, body = _honk_req(path, body, tags)
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(CTRL + path, data=data, method=method,
                                 headers={"Authorization": "Bearer " + ctrl_secret(), "Content-Type": "application/json"})
    mass = method == "GET" and "/group/" in path and "/delay" in path  # 全节点测速：核心高负载，看门狗暂停判定
    tok = mass_begin() if mass else None
    try:
        with DIRECT_OPENER.open(req, timeout=timeout) as r:
            raw = r.read()
            if mass and r.status == 200:
                _kernel_feed(path)
            return r.status, (_honk_resp(raw, aliases) if aliases else raw)
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except Exception as e:
        return 502, json.dumps({"message": "核心未运行或无法连接: %s" % e}).encode()
    finally:
        if tok is not None:
            mass_end(tok)


_FEED = {"busy": False}
_FEED_LOCK = threading.Lock()


def _kernel_feed(path):
    """手动测速测的是手动选择组（selector）时，结果不进内核自动选择用的滑动平均（beta.7 实测）。
    后台把覆盖这些节点的自动选择组再测一遍：内核按新结果重选，只影响新连接（不断流）。同一时间只跑一轮"""
    m = re.match(r"^/group/([^/?]+)/delay", path)
    if not m:
        return
    with _FEED_LOCK:
        if _FEED["busy"]:
            return
        _FEED["busy"] = True

    def run(tag):
        try:
            import time
            from .honknative import cover_groups, picks_invalidate
            for g in cover_groups(tag):
                # 等别的测速（全部测速 / 组测速）做完再补：honk 同时只受理 10 个测速，叠在一起会让用户的测速回 503
                for _ in range(240):
                    time.sleep(0.5)
                    if not MASS_TEST["active"]:
                        break
                core("GET", "/group/%s/delay?url=%s&timeout=5000" % (quote(g, safe=""), quote(test_url(load()), safe="")), timeout=120)
            picks_invalidate()
        except Exception:
            pass
        finally:
            with _FEED_LOCK:
                _FEED["busy"] = False
    threading.Thread(target=run, args=(unquote(m.group(1)),), daemon=True).start()


def core_json(path, timeout=10):
    code, raw = core("GET", path, timeout=timeout)
    if code != 200:
        return None
    try:
        return json.loads(raw)
    except Exception:
        return None
'''
_SRC['shunt.honknative'] = '''"""honk 原生 API（/api/v1，experimental.native_api）客户端。

面板生成的 config.dae 打开原生 listener（只监听 127.0.0.1:NATIVE_PORT，Bearer token 鉴权），用来读
Clash 兼容接口没有的东西：路由模拟（/routing/trace）、按出站统计（/runtime/outbounds）、流量 / 内存历史、
DNS 缓存查看与单条删除、geodata 元数据。只读诊断用，不开 config_write，不让内核改面板管理的配置文件。

token 存在面板目录 honk_native.token（0600，首次生成后不变）：native_api 的键都是重启级，token 一变就要整个重启核心。
内核没开原生 API（旧配置还没重新应用 / 旧内核）时所有调用返回 (None, None)，调用方按「不支持」处理，不报错。"""
import json, os, secrets, threading, time, urllib.error, urllib.request
from urllib.parse import quote

from .base import PANEL_DIR

NATIVE_HOST, NATIVE_PORT = "127.0.0.1", 9092
TOKEN_FILE = os.path.join(PANEL_DIR, "honk_native.token")
_TOKEN_LOCK = threading.Lock()
_NTOKEN = {"v": ""}
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # 本机回环，不走任何代理环境变量


def native_token():
    """原生 API 的 Bearer token：读 TOKEN_FILE，没有就生成 32 位十六进制并保存（可见 ASCII，满足 honk 的 16 字节下限）"""
    with _TOKEN_LOCK:
        if _NTOKEN["v"]:
            return _NTOKEN["v"]
        tok = ""
        try:
            with open(TOKEN_FILE, encoding="ascii", errors="ignore") as f:
                tok = f.read().strip()
        except OSError:
            pass
        if not (16 <= len(tok) <= 128 and tok.isalnum()):
            tok = secrets.token_hex(16)
            try:
                os.makedirs(PANEL_DIR, exist_ok=True)
                tmp = TOKEN_FILE + ".tmp"
                fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "w") as f:
                    f.write(tok)
                os.replace(tmp, TOKEN_FILE)
            except OSError:
                pass  # 写不进去（只读目录 / 测试环境）：本次进程内仍用这个 token，配置与请求一致
        _NTOKEN["v"] = tok
        return tok


def native(method, path, body=None, timeout=10):
    """调用原生 API：返回 (状态码, JSON)；核心没开原生 listener / 连不上返回 (None, None)。
    path 不含 /api/v1 前缀，如 "/runtime/outbounds" """
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Authorization": "Bearer " + native_token(), "Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(f"http://{NATIVE_HOST}:{NATIVE_PORT}/api/v1{path}", data=data,
                                 method=method, headers=headers)
    try:
        with _OPENER.open(req, timeout=timeout) as r:
            raw = r.read(4 << 20)
            code = r.status
    except urllib.error.HTTPError as e:
        code, raw = e.code, e.read(64 << 10)
    except Exception:
        return None, None
    try:
        return code, json.loads(raw or b"null")
    except ValueError:
        return code, None


def native_err(code, j):
    """原生 API 错误应答 → 可读中文原因"""
    if code is None:
        return "核心未开启原生接口（重新应用一次配置后可用）或核心未运行"
    msg = ""
    if isinstance(j, dict):
        e = j.get("error")
        msg = (e.get("message") or e.get("code") or "") if isinstance(e, dict) else str(j.get("message") or "")
    if code == 401:
        return "原生接口鉴权失败（token 不一致，重新应用一次配置）"
    if code == 404 and "capability" in str(j):
        return "当前 honk-core 版本不支持这个功能"
    if code == 429:
        return "请求太频繁，稍后再试（内核限每分钟 30 次）"
    return f"HTTP {code}" + (f"：{msg[:200]}" if msg else "")


def _nint(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


def outbound_stats(limit=60):
    """按出站（节点 / 策略组 / 内置）统计，核心启动以来累计；返回 (ok, 结果或原因)"""
    code, j = native("GET", "/runtime/outbounds", timeout=5)
    if code != 200 or not isinstance(j, dict):
        return False, native_err(code, j)
    rows = []
    for o in j.get("outbounds") or []:
        if not isinstance(o, dict):
            continue
        up, down = _nint(o.get("upload_bytes")), _nint(o.get("download_bytes"))
        rows.append({"name": str(o.get("name") or ""), "kind": str(o.get("kind") or ""),
                     "active": _nint(o.get("active_connections")), "total": _nint(o.get("total_connections")),
                     "up": up, "down": down, "errors": _nint(o.get("errors"))})
    rows.sort(key=lambda r: (r["up"] + r["down"], r["total"]), reverse=True)
    return True, {"since": j.get("counter_since"), "rows": rows[:max(1, limit)], "count": len(rows)}


def history(max_points=300):
    """内核记录的近 10 分钟流量 / 内存采样（面板或页面重启后曲线不从零开始）；返回 (ok, 结果或原因)"""
    mp = max(10, min(600, int(max_points)))
    code, tj = native("GET", f"/runtime/traffic/history?window_seconds=600&max_points={mp}", timeout=5)
    if code != 200 or not isinstance(tj, dict):
        return False, native_err(code, tj)
    traffic = [{"t": s.get("sampled_at"), "up": _nint(s.get("upload_bytes_per_second")),
                "down": _nint(s.get("download_bytes_per_second"))}
               for s in tj.get("samples") or [] if isinstance(s, dict)]
    mem = []
    code, mj = native("GET", f"/runtime/memory/history?window_seconds=600&max_points={mp}", timeout=5)
    if code == 200 and isinstance(mj, dict):
        mem = [{"t": s.get("sampled_at"), "rss": _nint(s.get("rss_bytes"))}
               for s in mj.get("samples") or [] if isinstance(s, dict)]
    return True, {"step": tj.get("sampled_every_seconds"), "traffic": traffic, "memory": mem}


def trace(host, port=443, network="tcp", ips=None):
    """内核路由模拟（不查 DNS、不建连接）：域名或 IP 实际命中哪条规则、走哪个出站。返回 (ok, 结果或原因)。
    ips 为面板事先解析出的目标 IP（取第一个填 dst_ip，否则 dip / geoip 规则只能判「无法确定」）。
    pname 填一个不存在的进程名：局域网设备的流量没有进程名，本机进程规则（pname(...)）对它们本来就不命中"""
    from .ruletest import is_ip
    inp = {"network": network, "dst_port": int(port), "src_port": 50000, "dscp": 0, "pname": "shunt-trace"}
    if is_ip(host):
        inp["dst_ip"] = host
    else:
        inp["domain"] = host
        if ips:
            inp["dst_ip"] = str(ips[0])
    code, j = native("POST", "/routing/trace", {"input": inp, "resolve": "none"}, timeout=8)
    if code != 200 or not isinstance(j, dict):
        return False, native_err(code, j)
    evs = [e for e in j.get("evaluations") or [] if isinstance(e, dict)]
    if not evs:
        return False, "内核没有给出模拟结果"
    ev = evs[0]
    matched, pending = None, []
    for r in ev.get("rules") or []:
        if not isinstance(r, dict):
            continue
        res = r.get("result")
        if res == "matched" and matched is None:
            matched = str(r.get("expression") or "")
        elif res == "indeterminate" and matched is None and len(pending) < 6:
            miss = ",".join(str(x) for x in r.get("missing_inputs") or [])
            pending.append(str(r.get("expression") or "")[:160] + (f"（缺 {miss}）" if miss else ""))
    out = str(ev.get("outbound") or "")
    try:
        from .corehttp import _honk_maps
        aliases = _honk_maps()[0] or {}
        out = aliases.get(out, out)
    except Exception:
        pass
    return True, {"decision": str(ev.get("decision") or ""), "outbound": out, "rule": matched or "",
                  "indeterminate": pending, "dst_ip": inp.get("dst_ip", ""),
                  "missing": [str(x) for x in ev.get("missing_inputs") or []]}


def dns_cache(domain="", limit=200):
    """DNS 缓存快照（只看不动 LRU）：domain 为子串过滤。返回 (ok, 结果或原因)"""
    from urllib.parse import quote
    q = f"?limit={max(1, min(1000, int(limit)))}&detail=full"
    if domain:
        q += "&domain=" + quote(domain[:253])
    code, j = native("GET", "/dns/cache" + q, timeout=8)
    if code != 200 or not isinstance(j, dict):
        return False, native_err(code, j)
    rows = []
    for e in j.get("entries") or []:
        if not isinstance(e, dict):
            continue
        ans = [str(a.get("data") or "") for a in e.get("answers") or [] if isinstance(a, dict)]
        rows.append({"id": str(e.get("entry_id") or ""), "domain": str(e.get("domain") or ""),
                     "type": str(e.get("type") or ""), "status": str(e.get("status") or ""),
                     "expires": e.get("expires_at"), "stale": e.get("stale_until"), "answers": ans[:8]})
    usage = j.get("usage") if isinstance(j.get("usage"), dict) else {}
    return True, {"rows": rows, "total": _nint(j.get("total")), "more": bool(j.get("next_cursor")),
                  "entries": _nint(usage.get("entries")), "capacity": _nint(usage.get("entry_capacity"))}


def dns_cache_delete(entry_id="", name=""):
    """删一条缓存（entry_id）或某域名的全部缓存（name）。返回 (ok, 提示)"""
    from urllib.parse import quote
    if entry_id:
        if not all(c.isalnum() or c in "-_.:" for c in entry_id) or len(entry_id) > 200:
            return False, "缓存条目 id 无效"
        code, j = native("DELETE", "/dns/cache/" + quote(entry_id, safe=""), timeout=8)
    elif name:
        code, j = native("DELETE", "/dns/cache?name=" + quote(name[:253]), timeout=8)
    else:
        return False, "缺少要删除的条目"
    if code != 200 or not isinstance(j, dict):
        return False, native_err(code, j)
    n = _nint(j.get("deleted"))
    return True, f"已删除 {n} 条缓存" if n else "缓存里已经没有这条（可能刚过期被淘汰）"


def geodata_info():
    """内核实际加载的 geoip / geosite 资产元数据。返回 (ok, 结果或原因)"""
    code, j = native("GET", "/geodata", timeout=5)
    if code != 200 or not isinstance(j, dict):
        return False, native_err(code, j)
    return True, j


# ---- 自动选择组：内核实际判断依据 ----
# 实测 beta.7（socks5 假节点 + --mock-ebpf）：
# - urltest 按「每轮 (上次平均 + 本次) / 2」的滑动平均选，当前节点只有被别人快过 tolerance 才换；
# - Clash /proxies 的 now 在组还没被选过（没流量经过）时显示第一个成员，并不是按延迟选的；
# - 对手动选择组（selector）做 /group/…/delay 测速只更新面板看到的延迟，不进内核的滑动平均、不触发重选；
#   对 urltest 组本身测速才会更新成员的滑动平均并立即按新结果重选（只影响新连接，interrupt_connections 默认关）。
AUTO_KINDS = ("urltest", "fallback", "score")
_PICKS = {"t": 0.0, "v": None}
_PICKS_LOCK = threading.Lock()


def _group_detail(gid):
    code, j = native("GET", "/groups/" + quote(str(gid), safe=""), timeout=4)
    return j if code == 200 and isinstance(j, dict) else None


def _parse_pick(j):
    names = {m.get("id"): m.get("name") for m in j.get("members") or [] if isinstance(m, dict)}
    rt = j.get("runtime") or {}
    sel = ((rt.get("selection") or {}).get("tcp") or {})
    avg, down = {}, []
    for h in rt.get("health") or []:
        if not isinstance(h, dict) or h.get("purpose") != "data" or h.get("transport") != "tcp":
            continue
        n = names.get(h.get("member_id"))
        if not n:
            continue
        v = h.get("moving_avg_ms")
        if v and n not in avg:  # 周期测速那一行带滑动平均；原生 /probes 另起的行没有（不参与选择），跳过
            avg[n] = max(1, int(round(float(v))))
        if h.get("state") not in (None, "healthy") and h.get("moving_avg_ms") is not None and n not in down:
            down.append(n)
    tol = (j.get("config") or {}).get("tolerance")
    return {"sel": names.get(sel.get("member_id")) or "", "src": sel.get("source") or "", "avg": avg,
            "down": down, "tol": tol if isinstance(tol, int) else None,
            "members": [n for n in names.values() if n]}


def group_picks(max_age=8):
    """自动选择组（urltest / fallback）的内核实际选择与成员滑动平均：{组 tag: {sel, src, avg, down, tol, members}}。
    sel 为空 = 组还没被选过（Clash now 只是第一个成员）。短缓存，节点页轮询不至于每次打十几个请求；不可用返回 {}"""
    with _PICKS_LOCK:
        if _PICKS["v"] is not None and time.time() - _PICKS["t"] < max_age:
            return _PICKS["v"]
    out = {}
    code, lst = native("GET", "/groups", timeout=4)
    if code == 200 and isinstance(lst, list):
        for g in lst:
            if not isinstance(g, dict) or (g.get("policy") or {}).get("kind") not in AUTO_KINDS or not g.get("name"):
                continue
            j = _group_detail(g.get("id"))
            if j:
                out[g["name"]] = dict(_parse_pick(j), kind=(g.get("policy") or {}).get("kind"))
    with _PICKS_LOCK:
        _PICKS.update(t=time.time(), v=out)
    return out


def picks_invalidate():
    with _PICKS_LOCK:
        _PICKS["v"] = None


def cover_groups(tested_tag):
    """手动测的组不是自动选择组时，返回要补测的自动组 tag（贪心覆盖被测成员）：
    节点的滑动平均在内核里是按节点共享的，测一遍覆盖到的自动组，其余组下一条新连接就按新平均选"""
    code, lst = native("GET", "/groups", timeout=4)
    if code != 200 or not isinstance(lst, list):
        return []
    byname = {g.get("name"): g for g in lst if isinstance(g, dict)}
    g0 = byname.get(tested_tag)
    if not g0 or (g0.get("policy") or {}).get("kind") in AUTO_KINDS:
        return []
    j0 = _group_detail(g0.get("id"))
    want = {m.get("name") for m in (j0 or {}).get("members") or [] if isinstance(m, dict) and m.get("kind") == "node"}
    cand = []
    for name, g in byname.items():
        # score 不作覆盖组：对 score 组 /group/delay 是全量测速，正是智能评分要省的检查量（CF Workers 配额）
        if (g.get("policy") or {}).get("kind") in ("urltest", "fallback"):
            j = _group_detail(g.get("id"))
            mem = {m.get("name") for m in (j or {}).get("members") or [] if isinstance(m, dict) and m.get("kind") == "node"}
            if mem & want:
                cand.append((name, mem))
    pick, left = [], set().union(*(m for _, m in cand)) & want if cand else set()
    while left and cand:
        name, mem = max(cand, key=lambda x: len(x[1] & left))
        if not mem & left:
            break
        pick.append(name)
        left -= mem
        cand = [c for c in cand if c[0] != name]
    return pick


def dns_stats():
    """DNS 统计（beta.8 /x-honk/dns/stats）：进程级计数器，27 个十进制字符串计数"""
    code, j = native("GET", "/x-honk/dns/stats", timeout=5)
    if code != 200 or not isinstance(j, dict):
        return False, native_err(code, j)
    counters = {str(k): _nint(v) for k, v in (j.get("counters") or {}).items()}
    return True, {"since": j.get("counter_since"), "counters": counters}


def usage(days=90):
    """90 天用量（beta.8 /x-honk/runtime/usage）：按天分桶（北京时间偏移 480 分钟）"""
    days = max(1, min(90, int(days)))
    code, j = native("GET", f"/x-honk/runtime/usage?granularity=day&days={days}&tz_offset_minutes=480", timeout=5)
    if code != 200 or not isinstance(j, dict):
        return False, native_err(code, j)
    buckets = [{"date": b.get("date"), "up": _nint(b.get("upload_bytes")), "down": _nint(b.get("download_bytes")),
                "connections": _nint(b.get("connections"))}
               for b in j.get("buckets") or [] if isinstance(b, dict)]
    return True, {"retention_days": j.get("retention_days"), "buckets": buckets,
                  "total_up": sum(b["up"] for b in buckets), "total_down": sum(b["down"] for b in buckets)}


def rule_bytes(limit=30):
    """每规则字节（beta.8 /rules）：本代配置内各规则上下行，按总量排序"""
    code, j = native("GET", "/rules", timeout=5)
    if code != 200 or not isinstance(j, dict):
        return False, native_err(code, j)
    rows = []
    for r in j.get("rules") or []:
        if not isinstance(r, dict):
            continue
        up, down = _nint(r.get("upload_bytes")), _nint(r.get("download_bytes"))
        if up or down:
            rows.append({"expression": str(r.get("expression") or ""), "outbound": str(r.get("outbound") or ""),
                         "kind": str(r.get("kind") or ""), "up": up, "down": down})
    rows.sort(key=lambda r: r["up"] + r["down"], reverse=True)
    return True, {"rows": rows[:max(1, limit)], "count": len(rows)}


def node_probe_history(name):
    """节点探测历史（beta.8 /nodes/{id} health[].history）：最近 10 次成功探测。按节点名找 id"""
    code, j = native("GET", "/nodes", timeout=5)
    if code != 200 or not isinstance(j, dict):
        return False, native_err(code, j)
    rows = j.get("nodes") or j.get("items") or []
    nid = ""
    for n in rows:
        if isinstance(n, dict) and str(n.get("name") or "") == name:
            nid = str(n.get("id") or "")
            break
    if not nid:
        return False, f"核心里找不到节点「{name}」"
    code, j = native("GET", f"/nodes/{quote(nid, safe='')}", timeout=5)
    if code != 200 or not isinstance(j, dict):
        return False, native_err(code, j)
    hist = []
    for h in j.get("health") or []:
        if isinstance(h, dict):
            for x in h.get("history") or []:
                if isinstance(x, dict):
                    hist.append({"at": x.get("observed_at"), "latency_ms": x.get("latency_ms"),
                                 "transport": h.get("transport")})
    return True, {"name": name, "history": hist[-10:]}
'''
_SRC['shunt.honk'] = '''"""honk-core 后端：把面板数据（手动节点 / 订阅缓存 / 自定义组 / 自定义规则 / 广告拦截）
生成 honk 的 config.dae，并负责内核下载、GEO 数据、环境检查（并入网络诊断）、重载前配置快照与断网自动回滚。

只做能直接映射到 honk 的功能：链式代理（组 exit / via 链节点，v10.3.12）已接；聚合、7890 入站、FakeIP 没有。
实测（honk-core v0.1.0-beta.7 --mock-ebpf）：
- 节点 tag 可用中文 / emoji 原名（单引号包裹），group filter: name('原名', ...) 能正确 resolve；
- filter: name('auto', ...) 只匹配节点（组名 resolve 出 0 个节点）；beta.7 其实支持 filter: group('x') 嵌套
  （groups.md，已实测），但面板沿用「proxy / manual 直接列全部节点，auto / 地区 / 自定义组是独立组，
  规则直接指向它们」的结构，没改成嵌套。
"""
import base64
import gzip
import hashlib
import io
import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from urllib.parse import parse_qsl, quote, unquote, urlsplit

from .base import AB_DIR, AB_VIDEO_ALLOW, CN_APP_DOMAINS, CTRL_PORT, DOH_DOMAINS, DOH_IPS, DATA_FILE, G_AI, G_AUTO, G_DIRECT, G_FINAL, G_GG, G_MANUAL, G_NF, G_OTHER, G_SEL, G_TG, G_YT, PANEL_DIR, PORT, REGIONS, TOL_DEFAULT, region_index_of
from .data import auto_name, lb_dropped_names, lb_names, lb_old_name, region_label
from .errlog import log_err
from .groups import clean_custom_group, gcfg, kw_match, rx, sub_outbounds
from .ruleutil import AB_PRIVACY_ALLOW, DOMAIN_RX, KNOWN_GEOSITE, parse_ab_domain, split_rule

HONK_BIN = os.environ.get("HONK_BIN", "/usr/local/bin/honk-core")
HONK_DIR = os.environ.get("HONK_DIR", "/etc/honk")
HONK_CONF = os.environ.get("HONK_CONF", os.path.join(HONK_DIR, "config.dae"))
HONK_GEO_DIR = os.environ.get("HONK_GEO_DIR", os.path.join(HONK_DIR, "geo"))
HONK_REPO = "daeuniverse/honk"
HONK_SCENARIOS = [
    {"key": "private", "label": "私有地址直连", "desc": "局域网 / 私有网段与 geosite:private 直连（DNS 53 除外）"},
    {"key": "ads", "label": "广告域名拦截", "desc": "订阅小列表拦截（DNS 与流量）；单列表超过 2 万条自动跳过，不再用 geosite:category-ads-all 大集（honk 多占约 500 MB 内存）"},
    {"key": "quic", "label": "阻断 QUIC（默认开）", "desc": "非国内 UDP 443 拦截，迫使浏览器/YouTube 回落 TCP 走代理，通常更快更稳"},
    {"key": "ai", "label": "AI 服务分流", "desc": "OpenAI / Claude / Gemini 等走 ai_service 组（美 / 日 / 新节点）"},
    {"key": "media", "label": "流媒体分流", "desc": "YouTube / Netflix 各走独立服务组，Disney / Spotify / Bahamut 走其他流媒体组"},
    {"key": "steam", "label": "Steam 国内直连", "desc": "geosite:steam@cn 与 steamcontent.com 直连"},
    {"key": "china", "label": "国内直连", "desc": "geoip:cn 与 geosite:cn / apple-cn 等直连"},
]
# 服务集（规则页场景列表里的「服务集」行）：一个 geosite 一行，可开关、选出口组、排序。
# 已有的不重复加：Google / Telegram 是内置服务组规则；Perplexity 已在 AI 场景的 category-ai-!cn 里；
# Xbox 全部域名都在 geosite:microsoft 里，并进 Microsoft 一行
HONK_SERVICE_SETS = [
    ("github", "GitHub", ["github"]), ("docker", "Docker", ["docker"]), ("cloudflare", "Cloudflare", ["cloudflare"]),
    ("tiktok", "TikTok", ["tiktok"]), ("twitter", "X (Twitter)", ["twitter"]), ("instagram", "Instagram", ["instagram"]),
    ("reddit", "Reddit", ["reddit"]), ("blizzard", "Blizzard", ["blizzard"]), ("nintendo", "Nintendo", ["nintendo"]),
    ("microsoft", "Microsoft（含 Xbox / OneDrive）", ["microsoft", "onedrive"]), ("epicgames", "Epic Games", ["epicgames"]),
    ("line", "LINE", ["line"]), ("twitch", "Twitch", ["twitch"]), ("bilibili", "Bilibili（港澳台）", ["bilibili"]),
    ("whatsapp", "WhatsApp", ["whatsapp"]), ("discord", "Discord", ["discord"]),
]
SVC_KEYS = ["svc:" + x[0] for x in HONK_SERVICE_SETS]
# 服务集里保留 !geosite:cn 的例外：bilibili 是港澳台分流（国内部分直连）、
# tiktok 的 cn 部分是抖音国内域名，留直连合理；其余国外服务无条件走代理，
# 带 !cn 时被 geosite:cn 收录的国外域名会落国内直连被墙（同 googlevideo 坑）
_SVC_CN_EXCEPT = ("bilibili", "tiktok")
_CN_APP_SET = {x[2:] for x in CN_APP_DOMAINS}

def _is_cn_domain(dom):
    """白名单域名是否可判定为国内：CN_APPS 名单（含子域）或 .cn 后缀。
    其余一律按国外处理无条件走代理——以前靠 geosite:cn 条件分流，
    国外域名被 geosite:cn 收录（如 google-cn 系）时会误直连被墙"""
    dom = dom.lower()
    if dom.endswith(".cn"):
        return True
    parts = dom.split(".")
    return any(".".join(parts[i:]) in _CN_APP_SET for i in range(len(parts) - 1))
SC_KEYS = [x["key"] for x in HONK_SCENARIOS]
# 场景里可追加域名的（quic 是端口规则，不能加域名）；可改出口组的
SC_EXTRA_KEYS = ("private", "ads", "ai", "media", "steam", "china")
SC_TARGET_KEYS = ("ai", "media")
SC_EXTRA_MAX = 300


def _sc_order(v):
    """场景优先级：去重、丢未知键；缺的场景按默认顺序补在后面，缺的服务集补在 Steam / 国内直连前面"""
    out = []
    for k in (v if isinstance(v, list) else []):
        if (k in SC_KEYS or k in SVC_KEYS) and k not in out:
            out.append(k)
    out += [k for k in SC_KEYS if k not in out]
    miss = [k for k in SVC_KEYS if k not in out]
    if miss:
        pos = min(out.index(k) for k in ("steam", "china"))
        out[pos:pos] = miss
    # ai/media/服务集强制排在 china 前：拖到 china 后会被 geosite:cn/geoip:cn 直连
    # 影子掉（googlevideo 误直连坑以拖动形式复活），不给用户拖出这个坑的机会
    if "china" in out:
        ci = out.index("china")
        late = [k for k in out[ci + 1:] if k in ("ai", "media") or k in SVC_KEYS]
        if late:
            out = [k for k in out if k not in late]
            ci = out.index("china")
            out[ci:ci] = late
    return out


def _svc_sets(v):
    """服务集开关与出口组：默认全开、走 proxy"""
    raw = v if isinstance(v, dict) else {}
    out = {}
    for name, _, _ in HONK_SERVICE_SETS:
        x = raw.get(name) if isinstance(raw.get(name), dict) else {}
        t = x.get("target")
        out[name] = {"on": bool(x.get("on", True)), "target": str(t)[:40] if isinstance(t, str) and t else "proxy"}
    return out


def _sc_extra(v):
    out = {}
    for k in SC_EXTRA_KEYS + tuple(SVC_KEYS):
        raw = (v or {}).get(k) if isinstance(v, dict) else None
        if isinstance(raw, str):
            raw = re.split(r"[\\s,，]+", raw)
        doms = []
        for x in (raw if isinstance(raw, list) else []):
            dv = _honk_domain_arg(x) if isinstance(x, str) else ""
            if dv and dv not in doms:
                doms.append(dv)
        if doms:
            out[k] = doms[:SC_EXTRA_MAX]
    return out


_HONK_REGION_CODES = ["hk", "tw", "jp", "sg", "us", "kr", "gb", "de", "fr", "nl", "ca",
                      "au", "ru", "in", "tr", "my", "th", "vn", "ph", "ar", "br"]
# 服务组独立成组（面板不用 group() 嵌套）：每个服务组有自己的 tag / policy / 固定节点，
# YouTube 不再与 Netflix 共用 streaming（streaming 只留 Disney/Spotify/Bahamut 等其他流媒体）
HONK_SERVICE_GROUPS = [
    ("youtube", G_YT, "media", "geosite:youtube 与 ytimg/googlevideo 视频 CDN"),
    ("google", G_GG, "all", "geosite:google"),
    ("telegram", G_TG, "all", "geosite:telegram"),
    ("ai_service", G_AI, "ai", "OpenAI / Claude / Gemini 等 AI 服务"),
    ("netflix", G_NF, "media", "geosite:netflix 与 nflxvideo 视频 CDN"),
    ("final", G_FINAL, "all", "没有命中其他规则的流量（fallback）"),
]
# 只能经代理访问的服务组：节点全不可用（或手选的节点挂了）时 final 写 block 直接断开，不再回落直连——
# 直连对这些服务本来就不通，AI 服务看到国内 IP 还有封号风险、DNS / 连接也会暴露（v9.4.37）。
# 🚀 节点选择、漏网之鱼、地区组、自定义组仍回落 direct（里面混着国内可直连的流量）
FINAL_BLOCK_GROUPS = ("youtube", "google", "telegram", "ai_service", "netflix", "streaming")


def _svc_final(tag):
    return "block" if tag in FINAL_BLOCK_GROUPS else "direct"


# 出口 IP 必须稳定的服务组：不能用 honk 的轮询负载均衡，选了 LB 降级 urltest 并警告。
# netflix/streaming/telegram 同样有会话/长连接绑定出口 IP（以前轮询无警告）；final 是兜底组，
# 保留用户选的轮询但警告（见 _group 的 loadbalance 警告）
IP_STICKY_GROUPS = ("google", "youtube", "ai_service", "netflix", "streaming", "telegram")
_HONK_GROUP_TAGS = {"proxy", "auto", "manual", "ai_service", "streaming", "direct", "block", "GLOBAL",
                    "youtube", "google", "telegram", "netflix", "final"}
# honk-core 组 policy：beta.7 实测 selector/urltest/fallback/loadbalance；score 为 beta.8 智能评分
# （真实流量观测+有界探测选路，官方 groups.md policy: score）。loadbalance 只有逐连接轮询
HONK_POLICIES = ("selector", "urltest", "fallback", "loadbalance", "score")


def _honk_beta8(version):
    """核心版本是否支持 beta.8 专属字段（score / tcp_udp_affinity / WireGuard 出站）。
    已知 beta.7 及更早 → False（生成时降级，不让整份配置陪葬）；beta.8+/正式版 → True；
    版本未知（核心未装/读不到）→ None，调用方按新版生成并警告（沙箱/未装核心时不误降级）。
    0.1.0 的非 beta 预发布后缀（rc/debug/alpha/dev 等）与 beta.8 的先后无法确定，
    不当正式版放行：按旧版降级并警告，宁可少 score/WG 也不让整份配置被核心拒绝；
    高于 0.1.0 的版本（含其预发布）必然晚于 0.1.0 正式版，beta.8 字段必在"""
    m = re.search(r"v?(\\d+)\\.(\\d+)\\.(\\d+)(?:-([0-9A-Za-z.\\-]+))?", str(version or ""))
    if not m:
        return None
    major, minor, patch = int(m.group(1)), int(m.group(2)), int(m.group(3))
    suffix = (m.group(4) or "").lower()
    if (major, minor, patch) > (0, 1, 0):
        return True
    if (major, minor, patch) < (0, 1, 0):
        return False
    if not suffix:
        return True
    beta = re.fullmatch(r"beta\\.?(\\d+)", suffix)
    return bool(beta) and int(beta.group(1)) >= 8


_HONK_VER_CACHE = [None, ""]


def _honk_installed_version():
    """已装核心版本（按二进制 mtime+size 缓存，build_honk 每次生成不再反复跑 -v）"""
    try:
        st = os.stat(HONK_BIN)
        key = (HONK_BIN, st.st_mtime_ns, st.st_size)
    except OSError:
        return ""
    if _HONK_VER_CACHE[0] != key:
        _HONK_VER_CACHE[:] = [key, honk_version()]
    return _HONK_VER_CACHE[1]
# 实测 beta.7 节点协议只有 socks5/socks4/socks4a/ss/trojan/anytls/vmess/vless/hysteria2/hysteria/hy2/tuic/juicity，
# http/https 代理节点会让整份配置 fatal，只能跳过
_HONK_LINK_SCHEMES = {"ss", "vmess", "vless", "trojan", "hysteria2", "hy2", "hysteria", "hy", "tuic", "anytls",
                      "juicity", "socks", "socks5", "socks5h", "wireguard", "wg"}  # ssr / snell 不在白名单，跳过


def honk_region_code(name):
    """地区名（🇯🇵 日本 / 🌐 其他）→ honk 组 tag（jp / other）；认不出返回空串"""
    if name == G_OTHER:
        return "other"
    for code, (rname, _) in zip(_HONK_REGION_CODES, REGIONS):
        if rname == name:
            return code
    return ""


def detect_lan_interface():
    """自动探测 LAN 接口：默认路由网卡（旁路由单网卡即 eth0，wan/lan 同口也要写，
    否则 honk 只处理本机流量、LAN 客户端 DNS/流量不进 eBPF，真机实测）。
    读 /proc/net/route 默认路由行；读不到退回第一个非 lo 网卡；再不行 eth0"""
    try:
        with open("/proc/net/route", encoding="utf-8", errors="ignore") as fh:
            route = fh.readlines()[1:]
        for line in route:
            f = line.split()
            if len(f) >= 2 and f[1] == "00000000" and f[0] != "lo":
                return f[0]
    except OSError:
        pass
    try:
        for name in sorted(os.listdir("/sys/class/net")):
            if name != "lo":
                return name
    except OSError:
        pass
    return "eth0"


SMALL_MEM_KB = 512 * 1024


def _honk_small_mem():
    """MemTotal ≤ 512 MB 视为小内存机（PANEL_MEMTOTAL_KB 可覆盖，测试用）；读不到按不是"""
    v = os.environ.get("PANEL_MEMTOTAL_KB")
    try:
        if v:
            return int(v) <= SMALL_MEM_KB
        with open("/proc/meminfo", encoding="utf-8") as f:
            for ln in f:
                if ln.startswith("MemTotal:"):
                    return int(ln.split()[1]) <= SMALL_MEM_KB
    except (OSError, ValueError, IndexError):
        pass
    return False


def _honk_clean_name(v, limit=200):
    """配置里引用的名字（链名/hop/exit/scope/固定节点）：去首尾空白、换行压成空格。
    换行原样进注释行就是注入（可写出非法 config.dae 甚至伪造组定义）"""
    return re.sub(r"[\\r\\n]+", " ", str(v or "")).strip()[:limit].strip()


def _honk_comment(v):
    """注释行净化：任何用户可控文本进 # 注释前压掉换行，防注释注入"""
    return re.sub(r"[\\r\\n]+", " ", str(v or ""))


def honk_cfg(d):
    """d["honk"] 合并默认值；check_interval / deadman 单位秒"""
    raw = d.get("honk") if isinstance(d, dict) else None
    raw = raw if isinstance(raw, dict) else {}
    sc = {"private": True, "ads": True, "quic": True, "ai": True, "media": True, "steam": True, "china": True}
    if isinstance(raw.get("scenarios"), dict):
        for k in sc:
            if k in raw["scenarios"]:
                sc[k] = bool(raw["scenarios"][k])

    def _int(key, default, lo, hi):
        try:
            return max(lo, min(hi, int(raw.get(key))))
        except (TypeError, ValueError):
            return default

    # 🚀 节点选择策略：selector 手动选节点 / urltest 最低延迟 / fallback 故障转移 /
    # loadbalance 负载均衡（honk 只有逐连接轮询）；scope 为地区组名时只在该地区节点里选
    pol = str(raw.get("proxy_policy") or "selector")
    gp = raw.get("group_policies") if isinstance(raw.get("group_policies"), dict) else {}
    gn = raw.get("group_nodes") if isinstance(raw.get("group_nodes"), dict) else {}
    # 迁移：旧版设置页没有测速间隔输入框，每次保存预设都自动写入旧默认 300；
    # 无 tolerance 键且间隔为 300 的视为旧默认，迁到新默认 600。用户在新设置页保存过
    # （带 tolerance 键）后，300 是明确选择，保留不覆盖。容差默认 TOL_DEFAULT（v9.4.43 起 20ms，见 base.TOL_DEFAULT）。
    # check_interval 默认 600s（v10.2.6 起，原 60s）：全部节点进组后每 60s 全量检查，
    # 162 节点一天 23 万次请求打爆 Cloudflare Workers 免费额度（10 万/天）；600s 降到
    # 十分之一约 2.3 万/天。代价是故障转移/urltest 空窗变长（节点挂了最长 10 分钟才切），
    # 用户可自行改小。存量恰好 60 的设备由 data.normalize 一次性迁移（ci_rev）。
    ci = _int("check_interval", 600, 30, 3600)
    if ci == 300 and "tolerance" not in raw:
        ci = 600
    out = {"preset": bool(raw.get("preset", True)), "scenarios": sc,
           "check_interval": ci,
           "tolerance": _int("tolerance", TOL_DEFAULT, 0, 1000),
           "dns_cache": bool(raw.get("dns_cache", True)),
           "dns_cache_ttl": _int("dns_cache_ttl", 600, 0, 86400),
           "dns_remote_mode": raw.get("dns_remote_mode") if raw.get("dns_remote_mode") in ("doh", "udp") else "doh",
           "deadman": _int("deadman", 60, 0, 3600),
           # 空闲暂停健康检查（beta.7+ idle_timeout，核心默认即 1800s）：面板显式写出才可调/可关。
           # 关 = 写 86400（一天无选择才暂停，实际等于常测）；核心没有「永不暂停」值，0 是更激进的暂停别误用
           "idle_pause": bool(raw.get("idle_pause", True)),
           "idle_timeout": _int("idle_timeout", 1800, 60, 86400),
           # TCP/UDP 亲和（beta.8 tcp_udp_affinity，核心默认 true）：新 UDP 流优先沿用 TCP 选中节点
           "tcp_udp_affinity": bool(raw.get("tcp_udp_affinity", True)),
           # 组 exit 落地（beta.7+ exit）：{组tag: 节点名或组名}，选中节点后再叠一跳出口（如 CF 入口→SK5 落地）
           # 代理链节点（beta.7+）：[{name, hops:[节点名...]}] 2-4 跳，生成 node{} 里 A -> B 链节点
           "chains": [{"name": _honk_clean_name(c.get("name"), 60),
                       "hops": [_honk_clean_name(h) for h in (c.get("hops") or []) if isinstance(h, str) and h.strip()][:4]}
                      for c in (raw.get("chains") or []) if isinstance(c, dict) and str(c.get("name") or "").strip()][:20]
           if isinstance(raw.get("chains"), list) else [],
           "group_exits": {_honk_clean_name(k, 40): _honk_clean_name(v) for k, v in (raw.get("group_exits") or {}).items()
                           if isinstance(v, str) and v.strip()} if isinstance(raw.get("group_exits"), dict) else {},
           "proxy_policy": pol if pol in HONK_POLICIES else "selector",
           "proxy_scope": _honk_clean_name(raw.get("proxy_scope"), 60),
           "proxy_node": _honk_clean_name(raw.get("proxy_node")),
           "group_policies": {str(k)[:40]: v for k, v in gp.items() if v in HONK_POLICIES and str(k) != "manual"},  # manual 恒 selector：存量 urltest 不认（v10.2.4）
           "group_nodes": {_honk_clean_name(k, 40): _honk_clean_name(v) for k, v in gn.items() if isinstance(v, str) and v.strip()},
           # 场景规则：优先级（routing 里按此顺序生成，先命中先生效）、AI / 流媒体出口组、各场景追加的域名
           "scenario_order": _sc_order(raw.get("scenario_order")),
           "scenario_targets": {k: str(v)[:40] for k, v in (raw.get("scenario_targets") or {}).items()
                                if k in SC_TARGET_KEYS and isinstance(v, str) and v}
           if isinstance(raw.get("scenario_targets"), dict) else {},
           "scenario_extra": _sc_extra(raw.get("scenario_extra")),
           "service_sets": _svc_sets(raw.get("service_sets"))}
    for k in ("lan_interface", "wan_interface"):  # 可选：手填接口名（逗号分隔），不填 honk 自动识别
        v = str(raw.get(k) or "").strip()
        if v and re.fullmatch(r"[A-Za-z0-9_.\\-,]+", v):
            out[k] = v
    return out


def _honk_q(s):
    """单引号包裹的配置值：去掉引号 / 换行 / 尾部反斜杠（会转义掉收尾引号）"""
    return "'" + str(s).replace("'", "%27").replace("\\n", "").replace("\\r", "").rstrip("\\\\") + "'"


def _honk_node_tag(name, idx, used, warn):
    """节点 tag 直接用原名（中文 / emoji 可用）；含单引号 / 换行或与组 tag 冲突时才改名"""
    tag = str(name or "").strip()
    clean = tag.replace("'", "’").replace("\\n", " ").replace("\\r", " ").rstrip("\\\\").strip()
    if not clean:
        clean = f"n_{idx}"
    if clean != tag:
        warn.append(f"节点名含单引号 / 换行，honk 里改名为「{clean}」（原名「{tag}」）")
    tag = clean
    if tag in _HONK_GROUP_TAGS or tag in _HONK_REGION_CODES:
        warn.append(f"节点名「{tag}」与 honk 策略组同名，改名为「{tag} (node)」")
        tag = tag + " (node)"
    base, k = tag, 2
    while tag in used:
        tag, k = f"{base} ({k})", k + 1
    if tag != base:
        warn.append(f"节点重名「{base}」，honk 里改名为「{tag}」")
    used.add(tag)
    return tag


def _honk_group_tag(name, idx, used):
    """组 tag 必须 ASCII（中文组名在 routing / dns 引用时 honk 报错）：提取 ASCII 部分，没有就 custom_<序号>"""
    tag = re.sub(r"[^A-Za-z0-9_]+", "_", str(name or "")).strip("_")
    if not tag:
        tag = f"custom_{idx}"
    elif tag[0].isdigit():
        tag = "g_" + tag
    base, k = tag, 2
    while tag.lower() in {u.lower() for u in used}:
        tag, k = f"{base}_{k}", k + 1
    used.add(tag)
    return tag


def _honk_hostport(server, port):
    server = str(server or "").strip()
    if ":" in server and not server.startswith("["):
        server = f"[{server}]"
    return f"{server}:{int(port)}"


def _honk_valid_host(server, label="服务器"):
    """节点主机校验 → 规范化主机（IPv6 去方括号）；坏主机抛 ValueError，调用方跳过该节点。
    IP 形主机（纯数字+点）必须真是合法 IPv4（999.999.999.999 这类不放行）；
    含冒号必须真是合法 IPv6（server 带端口如 1.2.3.4:51820 在此被拒，WG endpoint 另有拆分）；
    域名放行单标签/下划线/国际化域名/尾点，不误杀正常订阅"""
    s = str(server or "").strip()
    if s.startswith("[") and s.endswith("]") and len(s) > 2:
        s = s[1:-1].strip()
    if not s:
        raise ValueError(f"缺少{label}主机")
    if re.search(r"[\\s/@#?%<>'\\"\\\\^`{|}]", s):
        raise ValueError(f"{label}主机无效：{s}")
    if ":" in s:
        try:
            ipaddress.IPv6Address(s)
        except ValueError:
            raise ValueError(f"{label}主机无效：{s}")
        return s
    if re.fullmatch(r"[0-9.]+", s):
        parts = s.split(".")
        if len(parts) != 4 or any(not p.isdigit() or int(p) > 255
                                   or (len(p) > 1 and p[0] == "0") for p in parts):
            raise ValueError(f"{label}主机无效（IP 形主机不是合法 IPv4）：{s}")
        return s
    host = s[:-1] if s.endswith(".") else s
    if not host or len(host) > 253:
        raise ValueError(f"{label}主机无效：{s}")
    for lab in host.split("."):
        if not lab or len(lab) > 63 or lab.startswith("-") or lab.endswith("-") \\
                or not re.fullmatch(r"[A-Za-z0-9_\\-\\u0080-\\uffff]+", lab):
            raise ValueError(f"{label}主机无效：{s}")
    return s


def _honk_valid_port(port, label="端口"):
    """节点端口校验：1-65535 整数（字符串数字/整数浮点放行，bool/越界/非数字抛 ValueError）"""
    if isinstance(port, bool):
        raise ValueError(f"{label}无效：{port!r}")
    if isinstance(port, float):
        if not port.is_integer():
            raise ValueError(f"{label}无效：{port!r}")
        port = int(port)
    try:
        n = int(str(port).strip())
    except (TypeError, ValueError):
        raise ValueError(f"{label}无效：{port!r}")
    if not 1 <= n <= 65535:
        raise ValueError(f"{label}超出范围 1-65535：{n}")
    return n


def _honk_tls_params(p, sni_key="servername"):
    """proxy 字典的 TLS 字段 → URI 查询参数 dict"""
    q = {}
    sni = p.get(sni_key) or p.get("sni") or p.get("servername")
    if sni:
        q["sni"] = str(sni)
    if p.get("skip-cert-verify"):
        q["allowInsecure"] = "1"
    alpn = p.get("alpn")
    if alpn:
        q["alpn"] = ",".join(str(a) for a in alpn) if isinstance(alpn, list) else str(alpn)
    fp = p.get("client-fingerprint")
    if fp and fp != "none":
        q["fp"] = "chrome" if fp == "random" else str(fp)
    return q


def _honk_transport_params(p):
    """proxy 字典的传输层 → (type, 查询参数)"""
    net = str(p.get("network") or "tcp").lower()
    q = {}
    if net == "ws":
        o = p.get("ws-opts") or {}
        q["path"] = str(o.get("path") or "/")
        host = (o.get("headers") or {}).get("Host")
        if host:
            q["host"] = str(host[0] if isinstance(host, list) else host)
        if o.get("v2ray-http-upgrade"):
            raise ValueError("httpupgrade 传输 honk 不支持（beta.7 只支持 tcp/ws/grpc/xhttp，节点会被核心丢弃）")
        return "ws", q
    if net == "grpc":
        q["serviceName"] = str((p.get("grpc-opts") or {}).get("grpc-service-name") or "")
        return "grpc", q
    if net in ("h2", "http", "httpupgrade"):
        raise ValueError(f"{net} 传输 honk 不支持（beta.7 只支持 tcp/ws/grpc/xhttp，节点会被核心丢弃）")
    if net not in ("tcp", ""):
        raise ValueError(f"{net} 传输 honk 不支持")
    return "tcp", q


def _honk_qs(q):
    items = [(k, v) for k, v in q.items() if v not in (None, "")]
    return ("?" + "&".join(f"{k}={quote(str(v), safe='')}" for k, v in items)) if items else ""


def _wg_get(p, *names):
    """WG 字段多写法取值：private-key / private_key / privateKey / privatekey 都认（订阅源写法不一，
    以前 camelCase 键被静默忽略、密钥读成空）。精确键优先，其次去 -/_ 后小写比对"""
    if not isinstance(p, dict):
        return None
    for n in names:
        if p.get(n) not in (None, ""):
            return p[n]
    norm = {re.sub(r"[-_]", "", str(k)).lower(): v for k, v in p.items()}
    for n in names:
        v = norm.get(re.sub(r"[-_]", "", n).lower())
        if v not in (None, ""):
            return v
    return None


def _wg_int(v, label, lo, hi):
    if isinstance(v, bool):
        raise ValueError(f"WireGuard {label} 无效：{v!r}")
    try:
        n = int(str(v).strip()) if isinstance(v, str) else int(v)
    except (TypeError, ValueError):
        raise ValueError(f"WireGuard {label} 无效：{v!r}")
    if not lo <= n <= hi:
        raise ValueError(f"WireGuard {label} 超出范围 {lo}-{hi}：{n}")
    return n


def _wg_addrs(v, label):
    """隧道地址 / allowed-ips：字符串（逗号分隔）或列表 → 规范化 CIDR 列表；坏地址抛错跳过节点，
    不再 str(列表) 拼成垃圾参数毒化整份配置。无前缀按主机地址补 /32 或 /128"""
    items = []
    if isinstance(v, (list, tuple)):
        for x in v:
            items += [y.strip() for y in str(x).split(",") if y.strip()]
    elif v not in (None, ""):
        items = [y.strip() for y in str(v).split(",") if y.strip()]
    out = []
    for x in items:
        try:
            iface = ipaddress.ip_interface(x if "/" in x else x + ("/128" if ":" in x else "/32"))
        except ValueError:
            raise ValueError(f"WireGuard {label} 无效：{x}")
        out.append(f"{iface.ip}/{iface.network.prefixlen}")
    return out


def _wg_key(v, label):
    """WG 密钥校验 → 规范化标准 base64。密钥必须是 32 字节（base64 44 字符带一个 =，
    无填充 43 字符/urlsafe 写法放行并规范化）；短密钥 abc=/==== 这类以前放行进配置，
    核心校验整份失败——现在抛 ValueError 只跳过该节点"""
    s = str(v or "").strip()
    if not s:
        raise ValueError(f"WireGuard 节点缺 {label}")
    t = s.translate(str.maketrans("-_", "+/"))
    if not re.fullmatch(r"[A-Za-z0-9+/]+={0,2}", t):
        raise ValueError(f"WireGuard {label} 格式无效")
    try:
        raw = base64.b64decode(t + "=" * (-len(t) % 4), validate=True)
    except Exception:
        raise ValueError(f"WireGuard {label} 格式无效")
    if len(raw) != 32:
        raise ValueError(f"WireGuard {label} 长度无效（应为 32 字节 base64 密钥，实际解码 {len(raw)} 字节）")
    return base64.b64encode(raw).decode()


def _honk_wg_proxy(p):
    """WG 节点（Clash 经典 / Clash peers / sing-box local_address+peer_public_key / sing-box peers）
    → 规范化 Clash 字段字典。honk beta.8 只支持单 peer：多 peer、缺 host/端口/密钥/隧道地址、
    坏 address、port/mtu 越界一律抛 ValueError，调用方跳过该节点并警告，不毒化整份配置"""
    if not isinstance(p, dict):
        raise ValueError("WireGuard 节点格式无效")
    peers = p.get("peers")
    peer = {}
    if peers is not None:
        if not isinstance(peers, list) or not peers or not all(isinstance(x, dict) for x in peers):
            raise ValueError("WireGuard peers 格式无效")
        if len(peers) > 1:
            raise ValueError(f"WireGuard 多 peer（{len(peers)} 个）honk 只支持单 peer")
        peer = peers[0]
    server = _wg_get(peer, "server", "address", "endpoint") or _wg_get(p, "server", "endpoint")
    # sing-box peers[].address 是 endpoint 主机；顶层 address 是隧道地址，两者别混（peer 优先取上面）
    port = _wg_get(peer, "port", "server_port") or _wg_get(p, "port", "server_port")
    # endpoint 带端口（1.2.3.4:51820 / host:51820 / [::1]:51820）正确拆分，不再拼成
    # [1.2.3.4:51820]:51820 毒化整份；与显式 port 冲突则拒绝该节点
    server = str(server or "").strip()
    embedded_port = None
    if server.startswith("["):
        m = re.fullmatch(r"\\[([^\\]]+)\\](?::(\\d+))?", server)
        if not m:
            raise ValueError("WireGuard 节点 endpoint 主机无效")
        server, embedded_port = m.group(1), m.group(2)
    elif server.count(":") == 1:
        host_part, _, port_part = server.partition(":")
        if host_part and port_part.isdigit():
            server, embedded_port = host_part, port_part
    if embedded_port:
        embedded_port = _honk_valid_port(embedded_port, "WireGuard endpoint 端口")
        if port in (None, ""):
            port = embedded_port
        elif _honk_valid_port(port, "WireGuard 端口") != embedded_port:
            raise ValueError("WireGuard endpoint 端口与 port 字段不一致")
    server = _honk_valid_host(server, "WireGuard endpoint")
    if port in (None, ""):
        raise ValueError("WireGuard 节点缺 endpoint 端口")
    port = _wg_int(port, "端口", 1, 65535)
    priv = _wg_key(_wg_get(p, "private-key", "private_key"), "private-key")
    pub = _wg_key(_wg_get(peer, "public-key", "public_key") or
                  _wg_get(p, "public-key", "public_key", "peer_public_key", "peer-public-key"),
                  "public-key")
    addr = _wg_addrs(_wg_get(p, "address", "local_address", "local-address"), "address（隧道地址）")
    if not addr:
        ips = [x for x in (_wg_get(p, "ip"), _wg_get(p, "ipv6")) if x not in (None, "")]
        addr = _wg_addrs(ips, "address（隧道地址）")
    if not addr:
        raise ValueError("WireGuard 节点缺 address（隧道地址）")
    out = {"type": "wireguard", "server": server, "port": port, "private-key": priv,
           "public-key": pub, "address": ",".join(addr)}
    psk = _wg_get(peer, "preshared-key", "preshared_key", "pre_shared_key") or \\
        _wg_get(p, "preshared-key", "preshared_key", "pre_shared_key")
    if psk:
        out["preshared-key"] = _wg_key(psk, "preshared-key")
    allowed = _wg_addrs(_wg_get(peer, "allowed-ips", "allowed_ips") or
                         _wg_get(p, "allowed-ips", "allowed_ips"), "allowed-ips")
    if allowed:
        out["allowed-ips"] = allowed
    mtu = _wg_get(p, "mtu")
    if mtu not in (None, ""):
        out["mtu"] = _wg_int(mtu, "mtu", 576, 9000)
    keep = _wg_get(peer, "persistent-keepalive", "persistent_keepalive", "persistent_keepalive_interval", "keepalive") or \\
        _wg_get(p, "persistent-keepalive", "persistent_keepalive", "keepalive")
    if keep not in (None, ""):
        out["keepalive"] = _wg_int(keep, "keepalive", 0, 3600)
    reserved = _wg_get(peer, "reserved")
    if reserved in (None, ""):
        reserved = _wg_get(p, "reserved")
    if reserved not in (None, ""):
        parts = reserved if isinstance(reserved, (list, tuple)) else str(reserved).split(",")
        vals = [_wg_int(x, "reserved", 0, 255) for x in parts if str(x).strip() != ""]
        if len(vals) != 3:
            raise ValueError("WireGuard reserved 必须是 3 个 0-255 整数")
        out["reserved"] = vals
    if p.get("udp") is False:
        out["udp"] = False
    return out


def _honk_uri_from_proxy(p, name):
    """订阅节点 proxy 字典（Clash 字段，见 links.py）→ 分享 URI；不支持抛 ValueError"""
    if p.get("dialer-proxy") and p["dialer-proxy"] != "DIRECT":
        raise ValueError("链式代理（dialer-proxy）honk 不支持")
    t = str(p.get("type") or "").lower()
    frag = "#" + quote(str(name), safe="")
    if t in ("wireguard", "wg"):
        # beta.8 单 peer WG 出站：先统一规范化+校验（Clash peers/address 列表/camelCase 都在这里收口）
        w = _honk_wg_proxy(p)
        q = {"publickey": w["public-key"], "address": w["address"], "tcp_congestion_control": "bbr"}
        if w.get("preshared-key"):
            q["presharedkey"] = w["preshared-key"]
        if w.get("allowed-ips"):
            q["allowedips"] = ",".join(w["allowed-ips"])
        if w.get("mtu"):
            q["mtu"] = str(w["mtu"])
        if w.get("keepalive"):
            q["keepalive"] = str(w["keepalive"])
        if w.get("reserved"):
            q["reserved"] = ",".join(str(x) for x in w["reserved"])
        if w.get("udp") is False:
            q["udp"] = "false"
        _qs = "?" + "&".join(f"{k}={quote(str(v), safe=',/')}" for k, v in q.items())
        return f"wireguard://{quote(w['private-key'], safe='')}@{_honk_hostport(w['server'], w['port'])}{_qs}{frag}"
    # 坏节点统一校验跳过（与 WG 同口径）：主机/端口/凭据任一无效抛 ValueError，
    # 调用方跳过该节点并警告，不再原样进配置毒化整份
    if p.get("server") in (None, "") or p.get("port") in (None, ""):
        raise ValueError("缺少服务器或端口")
    server = _honk_valid_host(p.get("server"))
    port = _honk_valid_port(p.get("port"))
    hp = _honk_hostport(server, port)

    def _req(v, label, no_space=False):
        s = str(v if v is not None else "")
        if not s.strip() or (no_space and re.search(r"\\s", s.strip())):
            raise ValueError(f"{t} 节点缺{label}或{label}无效")
        return s

    if t == "ss":
        cipher = _req(p.get("cipher"), "cipher", no_space=True).strip()
        password = _req(p.get("password"), "密码")
        userinfo = base64.urlsafe_b64encode(
            f"{cipher}:{password}".encode()).decode().rstrip("=")
        q = {}
        if p.get("plugin"):
            # beta.7 不运行 SS 插件，plugin 只当元数据（nodes.md），连 obfs / v2ray-plugin 服务端必失败
            raise ValueError(f"SS 插件 {p.get('plugin')} honk 不支持")
        return f"ss://{userinfo}@{hp}{_honk_qs(q)}{frag}"
    if t == "vmess":
        net, tq = _honk_transport_params(p)
        try:
            aid = int(p.get("alterId") or 0)
        except (TypeError, ValueError):
            raise ValueError("vmess 节点 alterId 无效")
        if aid < 0:
            raise ValueError("vmess 节点 alterId 无效")
        j = {"v": "2", "ps": str(name), "add": str(server), "port": str(port),
             "id": _req(p.get("uuid"), "uuid", no_space=True).strip(), "aid": str(aid),
             "scy": str(p.get("cipher") or "auto"), "net": "h2" if net == "http" else net,
             "type": "http" if net == "http" and not p.get("tls") else "none",
             "host": tq.get("host", ""), "path": tq.get("path") or tq.get("serviceName", ""),
             "tls": "tls" if p.get("tls") else "", "sni": str(p.get("servername") or p.get("sni") or "")}
        if p.get("alpn"):
            j["alpn"] = ",".join(str(a) for a in p["alpn"]) if isinstance(p["alpn"], list) else str(p["alpn"])
        if p.get("client-fingerprint"):
            j["fp"] = str(p["client-fingerprint"])
        return "vmess://" + base64.b64encode(json.dumps(j, ensure_ascii=False).encode()).decode()
    if t in ("vless", "trojan"):
        q = _honk_tls_params(p, "sni" if t == "trojan" else "servername")
        ro = p.get("reality-opts") or {}
        if ro:
            if not str(ro.get("public-key") or "").strip():
                raise ValueError(f"{t} 节点 reality 缺 public-key")
            q.update(security="reality", pbk=str(ro.get("public-key") or ""), sid=str(ro.get("short-id") or ""))
            q.setdefault("fp", "chrome")
        elif p.get("tls") or t == "trojan":
            q["security"] = "tls"
        net, tq = _honk_transport_params(p)
        q.update(tq)
        q["type"] = net
        if t == "vless":
            q["encryption"] = str(p.get("encryption") or "none")
            if p.get("flow"):
                q["flow"] = str(p["flow"])
            user = quote(_req(p.get("uuid"), "uuid", no_space=True).strip(), safe="")
        else:
            user = quote(_req(p.get("password"), "密码"), safe="")
        return f"{t}://{user}@{hp}{_honk_qs(q)}{frag}"
    if t == "hysteria2":
        q = _honk_tls_params(p, "sni")
        if "allowInsecure" in q:
            q["insecure"] = q.pop("allowInsecure")
        q.pop("fp", None)
        if p.get("obfs") and p["obfs"] != "none":
            q["obfs"] = str(p["obfs"])
            q["obfs-password"] = str(p.get("obfs-password") or "")
        if p.get("ports"):
            mport = str(p["ports"]).replace(":", "-").replace(" ", "")
            if not re.fullmatch(r"\\d+(?:-\\d+)?(?:,\\d+(?:-\\d+)?)*", mport) or \\
                    any(not 1 <= int(x) <= 65535 for x in re.split(r"[,-]", mport)):
                raise ValueError("hysteria2 节点端口跳跃范围无效")
            q["mport"] = mport
        hop = p.get("hop-interval") or p.get("hop_interval")
        if hop:
            q["hop_interval"] = str(hop)
        return f"hysteria2://{quote(_req(p.get('password'), '密码'), safe='')}@{hp}{_honk_qs(q)}{frag}"
    if t == "tuic":
        q = _honk_tls_params(p, "sni")
        q.pop("fp", None)
        q.setdefault("alpn", "h3")
        q["congestion_control"] = str(p.get("congestion-controller") or "bbr")
        q["udp_relay_mode"] = str(p.get("udp-relay-mode") or "native")
        if p.get("disable-sni"):
            q["disable_sni"] = "1"
        user = quote(_req(p.get("uuid"), "uuid", no_space=True).strip(), safe="")
        pw = quote(str(p.get("password") or ""), safe="")
        return f"tuic://{user}:{pw}@{hp}{_honk_qs(q)}{frag}"
    if t == "anytls":
        q = _honk_tls_params(p, "sni")
        return f"anytls://{quote(_req(p.get('password'), '密码'), safe='')}@{hp}{_honk_qs(q)}{frag}"
    if t == "juicity":
        q = {}
        sni = p.get("sni") or p.get("servername")
        if sni:
            q["sni"] = str(sni)
        if p.get("skip-cert-verify"):
            q["allow_insecure"] = "1"
        if p.get("congestion-controller") or p.get("congestion_control"):
            q["congestion_control"] = str(p.get("congestion-controller") or p.get("congestion_control"))
        user = quote(_req(p.get("uuid"), "uuid", no_space=True).strip(), safe="")
        pw = quote(str(p.get("password") or ""), safe="")
        return f"juicity://{user}:{pw}@{hp}{_honk_qs(q)}{frag}"
    if t in ("hysteria", "hy"):
        # beta.7 的 hysteria:// 只是 Hysteria2 的别名，没有 v1 协议（share_link.rs），用 v2 握手连 v1 服务端必失败
        raise ValueError("Hysteria v1 honk 不支持")
    if t == "http":
        raise ValueError("http 代理协议 honk 不支持")
    if t == "socks5":
        user = ""
        if p.get("username"):
            user = quote(str(p["username"]), safe="") + ":" + quote(str(p.get("password") or ""), safe="") + "@"
        return f"socks5://{user}{hp}{frag}"
    if t in ("ssr", "snell"):
        raise ValueError(f"{t} 协议 honk 不支持")
    raise ValueError(f"{t or '未知'} 协议 honk 不支持")


_HY1_KEYS = {"upmbps", "downmbps", "up", "down", "auth", "auth_str", "auth-str", "obfsparam", "protocol"}


def _honk_fix_link(uri):
    """手动导入的分享链接 → beta.7 认的写法；honk 不支持/链接本身坏的抛 ValueError
    （跳过并告警，而不是整份配置启动失败）。实测 beta.7 只认
    socks5/socks4/socks4a/ss/trojan/anytls/vmess/vless/hysteria2/hysteria(=hy2)/hy2/tuic/juicity：
    socks:// socks5h:// hy:// 原样写进 config.dae 会 unknown node protocol、整份配置起不来、保存被回滚。
    基本形校验与订阅节点同口径：host 合法、port 1-65535（hy2 端口跳跃/缺省 443 放行）、
    userinfo 按协议必填（vless/tuic/juicity uuid，trojan/hy2/anytls 密码，ss cipher+密码），
    空格/多 @/非法字符一律拒绝该节点，不毒化整份"""
    uri = str(uri or "").strip()
    if "://" not in uri:
        raise ValueError("链接格式无效（缺 scheme://）")
    if re.search(r"\\s", uri):
        raise ValueError("链接含空格/空白字符")
    scheme, rest = uri.split("://", 1)
    sl = scheme.lower()
    if sl in ("socks", "socks5h"):
        sl, uri = "socks5", "socks5://" + rest
    if sl in ("wireguard", "wg"):
        _p = urlsplit(uri)
        if _p.netloc.count("@") > 1:
            raise ValueError("WireGuard 链接含多个 @，格式无效")
        _q = {k.lower(): v for k, v in parse_qsl(_p.query, keep_blank_values=True)}
        try:
            _port = _p.port
        except ValueError:
            raise ValueError("WireGuard 链接端口无效")
        _proxy = {"type": "wireguard", "server": _p.hostname or "", "port": _port,
                  "private-key": unquote(_p.username or "") or _q.get("privatekey") or _q.get("private-key") or "",
                  "public-key": _q.get("publickey") or _q.get("public-key") or "",
                  "address": _q.get("address") or "", "preshared-key": _q.get("presharedkey") or "",
                  "allowed-ips": _q.get("allowedips") or _q.get("allowed-ips") or "",
                  "mtu": _q.get("mtu") or "", "keepalive": _q.get("keepalive") or "",
                  "reserved": _q.get("reserved") or ""}
        if (_q.get("udp") or "").lower() == "false":
            _proxy["udp"] = False
        # 校验不过抛错跳过该节点（无 host/端口、短密钥、坏 address、mtu 越界不再进配置毒化整份）；重建为规范写法含 BBR
        return _honk_uri_from_proxy(_proxy, unquote(_p.fragment))
    parts = urlsplit(uri)
    q = {k.lower(): v for k, v in parse_qsl(parts.query, keep_blank_values=True)}
    if sl in ("hy", "hysteria"):
        # hysteria:// 在 beta.7 是 Hysteria2 别名；v1 链接（带 upmbps/auth/obfsParam/protocol，或没有密码）连不上
        if (set(q) & _HY1_KEYS) or not parts.username:
            raise ValueError("Hysteria v1 honk 不支持")
        sl, uri = "hysteria2", "hysteria2://" + rest
        parts = urlsplit(uri)
    if sl not in ("ss", "vmess", "vless", "trojan", "hysteria2", "hy2", "tuic",
                  "anytls", "juicity", "socks5", "socks4", "socks4a"):
        raise ValueError(f"{sl} 协议 honk 不支持")
    if sl == "ss" and q.get("plugin"):
        raise ValueError(f"SS 插件 {q['plugin'].split(';', 1)[0]} honk 不支持")
    if sl in ("vless", "trojan"):
        net = (q.get("type") or "tcp").lower()
        if net not in ("tcp", "ws", "grpc", "xhttp", "raw"):
            raise ValueError(f"{net} 传输 honk 不支持（只支持 tcp/ws/grpc/xhttp）")
    if sl == "vmess":
        try:
            raw = rest.split("#", 1)[0].split("?", 1)[0]
            raw += "=" * (-len(raw) % 4)
            j = json.loads(base64.b64decode(raw).decode("utf-8"))
        except Exception:
            raise ValueError("vmess 链接内容不是合法的 base64 JSON")
        if not isinstance(j, dict):
            raise ValueError("vmess 链接内容不是合法的 base64 JSON")
        net = str(j.get("net") or "tcp").lower()
        if net not in ("tcp", "ws", "grpc", "xhttp", "raw", ""):
            raise ValueError(f"{net} 传输 honk 不支持（只支持 tcp/ws/grpc/xhttp）")
        _honk_valid_host(j.get("add"))
        _honk_valid_port(j.get("port"))
        if not str(j.get("id") or "").strip():
            raise ValueError("vmess 节点缺 uuid")
        return uri
    if parts.netloc.count("@") > 1:
        raise ValueError("链接含多个 @（密码里的 @ 需写成 %40）")
    if re.search(r"[<>\\"^`{|}]", parts.netloc):
        raise ValueError("链接主机/凭据含非法字符")
    if sl == "ss" and "@" not in parts.netloc:
        # 旧格式 ss://base64(method:pass@host:port)：解开校验后重建 SIP002 写法
        try:
            raw = rest.split("#", 1)[0].split("?", 1)[0]
            decoded = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)).decode("utf-8")
            cred, _, hostport = decoded.rpartition("@")
            method, _, password = cred.partition(":")
            host, _, port = hostport.rpartition(":")
        except Exception:
            raise ValueError("ss 链接格式无效")
        if not method.strip() or not password:
            raise ValueError("ss 节点缺 cipher 或密码")
        host = _honk_valid_host(host)
        port = _honk_valid_port(port)
        userinfo = base64.urlsafe_b64encode(f"{method}:{password}".encode()).decode().rstrip("=")
        frag = ("#" + parts.fragment) if parts.fragment else ""
        return f"ss://{userinfo}@{_honk_hostport(host, port)}{frag}"
    if not parts.hostname:
        raise ValueError("链接缺服务器主机")
    _honk_valid_host(parts.hostname)
    # 端口：从 netloc 尾部取原文（urlsplit.port 对 hy2 端口跳跃 443,20000-30000 会抛错）
    hostport = parts.netloc.rsplit("@", 1)[-1]
    if hostport.startswith("["):
        port_spec = hostport.rsplit("]:", 1)[-1] if "]:" in hostport else ""
    else:
        port_spec = hostport.rsplit(":", 1)[-1] if ":" in hostport else ""
    if not port_spec:
        if sl in ("hysteria2", "hy2"):
            # hy2 协议规定端口可省略（默认 443，与 links.parse_link 同口径）：补上再进配置
            cut = len(uri) - len(parts.query) - (1 if parts.query else 0) \\
                - len(parts.fragment) - (1 if parts.fragment else 0)
            return uri[:cut].rstrip("/") + ":443" + uri[cut:] if not uri[:cut].endswith("/") \\
                else uri[:cut - 1] + ":443/" + uri[cut:]
        raise ValueError("链接缺服务器端口")
    if sl in ("hysteria2", "hy2") and not port_spec.isdigit():
        if not re.fullmatch(r"\\d+(?:-\\d+)?(?:,\\d+(?:-\\d+)?)*", port_spec) or \\
                any(not 1 <= int(x) <= 65535 for x in re.split(r"[,-]", port_spec)):
            raise ValueError("hysteria2 链接端口跳跃范围无效")
    else:
        _honk_valid_port(port_spec)
    mport = q.get("mport") or q.get("ports")
    if sl in ("hysteria2", "hy2") and mport:
        if not re.fullmatch(r"\\d+(?:[-:]\\d+)?(?:,\\d+(?:[-:]\\d+)?)*", mport) or \\
                any(not 1 <= int(x) <= 65535 for x in re.split(r"[-:,]", mport)):
            raise ValueError("hysteria2 链接 mport 端口跳跃范围无效")
    username = unquote(parts.username or "")
    password = unquote(parts.password or "")
    if sl in ("vless", "tuic", "juicity") and not username.strip():
        raise ValueError(f"{sl} 节点缺 uuid")
    if sl in ("trojan", "hysteria2", "hy2", "anytls"):
        cred = username + (":" + password if password else "")
        if not cred.strip():
            raise ValueError(f"{sl} 节点缺密码")
    if sl == "ss":
        raw_user = parts.netloc.rsplit("@", 1)[0] if "@" in parts.netloc else ""
        if ":" in raw_user:
            method, _, password = unquote(raw_user).partition(":")
        else:
            try:
                decoded = base64.urlsafe_b64decode(
                    raw_user + "=" * (-len(raw_user) % 4)).decode("utf-8")
            except Exception:
                raise ValueError("ss 链接凭据不是合法的 base64")
            method, _, password = decoded.partition(":")
        if not method.strip() or not password:
            raise ValueError("ss 节点缺 cipher 或密码")
    return uri

def _honk_outbound_to_proxy(o):
    """sing-box JSON 订阅的原始 outbound（_sb）→ Clash 字段字典，再走 _honk_uri_from_proxy"""
    if o.get("detour"):
        raise ValueError("链式代理（detour）honk 不支持")
    t = str(o.get("type") or "").lower()
    t = {"shadowsocks": "ss", "socks": "socks5"}.get(t, t)
    p = {"type": t, "server": o.get("server"), "port": o.get("server_port")}
    for k in ("uuid", "password", "username", "flow", "alter_id", "security", "method",
              "congestion_control", "udp_relay_mode", "obfs"):
        if o.get(k) is not None:
            p[k] = o[k]
    if t in ("wireguard", "wg"):
        # sing-box WG：private_key + peer_public_key/local_address（旧）或 peers[]+address[]（新），统一规范化
        return _honk_wg_proxy(dict(o, type="wireguard", server=o.get("server"),
                                   port=o.get("server_port") or o.get("port")))
    if t == "ss":
        p["cipher"] = o.get("method")
        if o.get("plugin"):
            opts = dict((x.split("=", 1) + [""])[:2] for x in str(o.get("plugin_opts") or "").split(";") if x)
            if o["plugin"] in ("obfs-local", "simple-obfs", "obfs"):
                p["plugin"] = "obfs"
                p["plugin-opts"] = {"mode": opts.get("obfs", "http"), "host": opts.get("obfs-host", "bing.com")}
            elif o["plugin"] == "v2ray-plugin":
                p["plugin"] = "v2ray-plugin"
                p["plugin-opts"] = {"mode": opts.get("mode", "websocket"), "host": opts.get("host", ""),
                                    "path": opts.get("path", "/"), "tls": "tls" in opts}
            else:
                raise ValueError(f"ss 插件 {o['plugin']} 不支持")
    if t == "vmess":
        p["cipher"], p["alterId"] = o.get("security") or "auto", o.get("alter_id") or 0
    if t == "tuic":
        p["congestion-controller"] = o.get("congestion_control") or "bbr"
        p["udp-relay-mode"] = o.get("udp_relay_mode") or "native"
    if t == "hysteria2":
        if isinstance(o.get("obfs"), dict):
            p["obfs"] = o["obfs"].get("type")
            p["obfs-password"] = o["obfs"].get("password")
        ports = o.get("server_ports")
        if ports:
            p["ports"] = ",".join(str(x).replace(":", "-") for x in (ports if isinstance(ports, list) else [ports]))
    tls = o.get("tls") or {}
    if tls.get("enabled"):
        p["tls"] = True
        if tls.get("server_name"):
            p["servername"] = p["sni"] = tls["server_name"]
        if tls.get("insecure"):
            p["skip-cert-verify"] = True
        if tls.get("alpn"):
            p["alpn"] = tls["alpn"]
        if tls.get("disable_sni"):
            p["disable-sni"] = True
        utls = tls.get("utls") or {}
        if utls.get("fingerprint"):
            p["client-fingerprint"] = utls["fingerprint"]
        reality = tls.get("reality") or {}
        if reality.get("enabled"):
            p["reality-opts"] = {"public-key": reality.get("public_key") or "", "short-id": reality.get("short_id") or ""}
    tr = o.get("transport") or {}
    tt = str(tr.get("type") or "").lower()
    if tt in ("ws", "httpupgrade"):
        p["network"] = "ws"
        p["ws-opts"] = {"path": tr.get("path") or "/",
                        "headers": {"Host": tr["host"]} if tr.get("host") else {},
                        "v2ray-http-upgrade": tt == "httpupgrade"}
    elif tt == "grpc":
        p["network"] = "grpc"
        p["grpc-opts"] = {"grpc-service-name": tr.get("service_name") or ""}
    elif tt == "http":
        p["network"] = "h2"
        p["h2-opts"] = {"path": tr.get("path") or "/", "host": tr.get("host") or []}
    elif tt:
        raise ValueError(f"传输方式 {tt} 不支持")
    return p


def _honk_uri_key(uri):
    """honk 的 node ID 按 URI 内容计算（不看 tag / fragment 名字）：同端点同凭据的重复节点
    （订阅里常见：同一节点列多次或不同名字）会报 node ID duplicates。按去掉名字后的
    URI 内容去重：fragment 去掉、query 排序、vmess 解码后去掉 ps 再比"""
    u = str(uri or "").strip()
    if u.lower().startswith("vmess://"):
        try:
            raw = u[8:].split("#", 1)[0]
            raw += "=" * (-len(raw) % 4)
            j = json.loads(base64.b64decode(raw).decode("utf-8", "ignore"))
            j.pop("ps", None)
            if isinstance(j.get("add"), str):
                j["add"] = j["add"].lower()
            return "vmess://" + json.dumps(j, sort_keys=True, ensure_ascii=False)
        except Exception:
            pass
    base = u.split("#", 1)[0]
    m = re.match(r"^([A-Za-z][\\w+.\\-]*)://([^@/?#]*@)?(\\[[^\\]]*\\]|[^:/?#]*)(.*)$", base, re.S)
    if m:  # 指纹去备注、scheme / host 小写（凭据大小写敏感，不动 userinfo）
        base = m.group(1).lower() + "://" + (m.group(2) or "") + m.group(3).lower() + m.group(4)
    if "?" in base:
        head, qs = base.split("?", 1)
        base = head + "?" + "&".join(sorted(qs.split("&")))
    return base


def _honk_collect_nodes(d, warn, beta8=None):
    """手动节点（原 link）+ 订阅节点（sub_outbounds 字典转 URI）。
    返回 [{name 显示名, tag, uri, sub 订阅名或 None, orig 订阅原名}]"""
    nodes, used, skipped = [], set(), []
    seen_uri, dup_names = {}, []

    def _add_node(name, uri, sub, orig):
        """按 URI 内容去重（honk node ID 重复会整份配置校验失败）：重复的保留第一个，
        被去掉的名字记为别名，自定义组按原名引用时映射到保留的节点"""
        if beta8 is False and str(uri).lower().startswith("wireguard://"):
            skipped.append(f"{name or 'WireGuard 节点'}（WireGuard 出站需 honk-core beta.8+，当前核心较旧，已跳过该节点、其余配置照常生成；升级核心后自动恢复）")
            return
        key = _honk_uri_key(uri)
        if key in seen_uri:
            kept = seen_uri[key]
            kept.setdefault("aliases", []).append(name)
            kept.setdefault("alias_keys", []).append((sub, orig))
            dup_names.append(name)
            return
        tag = _honk_node_tag(name, len(nodes) + 1, used, warn)
        node = {"name": name or tag, "tag": tag, "uri": uri, "sub": sub, "orig": orig}
        seen_uri[key] = node
        nodes.append(node)
    for n in d.get("nodes") or []:
        if not isinstance(n, dict):
            continue
        proxy = n.get("proxy") or {}
        name = str(proxy.get("name") or "").strip()
        link = str(n.get("link") or "").strip()
        scheme = link.split("://", 1)[0].lower() if "://" in link else ""
        if scheme in ("ssr", "snell"):
            skipped.append(f"{name or scheme}（{scheme} 协议 honk 不支持）")
            continue
        if link and scheme in _HONK_LINK_SCHEMES:
            try:
                uri = _honk_fix_link(link.replace("\\n", "").replace("\\r", ""))
            except ValueError as e:
                skipped.append(f"{name or scheme}（{e}）")
                continue
        elif proxy:
            try:
                uri = _honk_uri_from_proxy(proxy, name)
            except ValueError as e:
                skipped.append(f"{name or '手动节点'}（{e}）")
                continue
        else:
            skipped.append(f"{name or '手动节点'}（没有可用链接）")
            continue
        if not name:
            name = unquote(urlsplit(link).fragment) if link else ""
        _add_node(name, uri, None, name)
    try:
        sub_out = sub_outbounds(d)
    except Exception as e:
        sub_out = {}
        warn.append(f"读取订阅节点缓存失败，honk 配置里没有订阅节点：{e}")
    for sub_name, lst in sub_out.items():
        for disp_name, p in lst:
            try:
                proxy = _honk_outbound_to_proxy(p["_sb"]) if isinstance(p, dict) and p.get("_sb") else p
                uri = _honk_uri_from_proxy(proxy, disp_name)
            except ValueError as e:
                skipped.append(f"{disp_name}（{e}）")
                continue
            _add_node(disp_name, uri, sub_name, str(p.get("name") or disp_name))
    if beta8 is None and any(str(n.get("uri") or "").startswith("wireguard://") for n in nodes):
        warn.append("WireGuard 出站需 honk-core beta.8+；当前读不到核心版本，若是 beta.7 生成时会跳过 WG 节点（先在内核更新里升级核心）")
    if dup_names:
        warn.append(f"honk 去掉 {len(dup_names)} 个重复节点（同端点同凭据，honk node ID 会重复）："
                    + "、".join(dup_names[:8]) + ("…" if len(dup_names) > 8 else ""))
    if skipped:
        warn.append(f"honk 跳过 {len(skipped)} 个节点：" + "、".join(skipped[:8]) + ("…" if len(skipped) > 8 else ""))
    return nodes


def _honk_dns_upstream(d, key, default):
    """dns.direct / dns.proxy 第一个可用上游（去掉 #策略组后缀；honk 每组只用一个上游）。
    direct 优先 https DoH，没有时用第一个 udp/tcp/IP 上游，不再把用户填的直连 DNS 静默换成默认值。
    system/dhcp/rcode 等 honk 不认的写法跳过"""
    lst = ((d.get("dns") or {}).get(key) or []) if isinstance(d.get("dns"), dict) else []
    cands = [str(x).split("#", 1)[0].strip() for x in lst if str(x).strip()]
    cands = [x for x in cands if not x.startswith(("system", "dhcp://", "rcode://"))]
    if key == "direct":
        cands.sort(key=lambda x: 0 if x.startswith("https://") else 1)
    for x in cands:
        if x.startswith(("https://", "udp://", "tcp://")):
            return x
        if "://" in x:  # tls/quic/h3 等 honk 上游不支持，跳过
            continue
        u = _honk_bare_dns(x)
        if u:
            return u
    return default


def _honk_bare_dns(x):
    """裸地址上游 → udp://：1.2.3.4 / 1.2.3.4:5353 / 2400:3200::1 / [2400:3200::1]:53。
    以前裸 IPv6 直接拼成 udp://2400:3200::1（没方括号、没端口），honk 校验整份配置失败；不是合法地址返回空串"""
    x = x.strip()
    m = re.fullmatch(r"\\[([0-9a-fA-F:.]+)\\](?::(\\d{1,5}))?", x)
    host, port = (m.group(1), m.group(2)) if m else (x, None)
    if not m and x.count(":") == 1:
        host, port = x.split(":")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return ""
    port = int(port or 53)
    if not 0 < port < 65536:
        return ""
    return f"udp://[{ip}]:{port}" if ip.version == 6 else f"udp://{ip}:{port}"


RESOLV_CONF = os.environ.get("PANEL_RESOLV", "/etc/resolv.conf")


def _honk_local_dns():
    """局域网私有域名（geosite:private，如 router.lan、nas.local）的上游。
    本机 53 端口有 DNS 在监听（dnsmasq 等）就用 127.0.0.1；没有时（旁路由常见）用 /etc/resolv.conf 里
    第一个非回环 nameserver（一般是主路由，认得局域网主机名）；都没有才退回 127.0.0.1。
    以前固定 127.0.0.1:53，本机没跑 DNS 时局域网主机名全部解析失败"""
    try:
        for f in ("/proc/net/udp", "/proc/net/udp6"):
            with open(f) as fh:
                for ln in fh.readlines()[1:]:
                    parts = ln.split()
                    if len(parts) > 1 and parts[1].rsplit(":", 1)[-1] == "0035":
                        return "udp://127.0.0.1:53"
    except OSError:
        pass
    try:
        with open(RESOLV_CONF) as fh:
            for ln in fh:
                p = ln.split()
                if len(p) >= 2 and p[0] == "nameserver":
                    try:
                        ip = ipaddress.ip_address(p[1].split("%", 1)[0])
                    except ValueError:
                        continue
                    if not ip.is_loopback and not ip.is_unspecified:
                        return _honk_bare_dns(str(ip))
    except OSError:
        pass
    return "udp://127.0.0.1:53"


def _honk_domain_arg(x):
    """自定义黑白名单域名清洗：去 +. / *. 前缀与 scheme / 路径，只留合法域名"""
    s = str(x or "").strip().lower()
    s = re.sub(r"^https?://", "", s).split("/")[0].split(":")[0]
    for pfx in ("+.", "*.", "."):
        if s.startswith(pfx):
            s = s[len(pfx):]
    if s and not s.isascii():  # 中文等国际化域名转 punycode：DNS 查询 / SNI 里都是 xn-- 形式，原样写进规则永远匹配不上
        try:
            s = ".".join(p.encode("idna").decode("ascii") if p and not p.isascii() else p for p in s.split("."))
        except UnicodeError:
            return ""
    if not s or not DOMAIN_RX.match(s):  # 与校验层 dnsutil._rule_value_err 同口径（TLD 须为字母/xn--）
        return ""
    return s


def _honk_custom_tags(d, warn=None):
    """自定义组 tag 分配（build_honk 与 honk_group_aliases 共用，保证映射与实际生成一致）：
    按 d["custom_groups"] 顺序、同一 _honk_group_tag 逻辑；无效组跳过且不占 tag"""
    customs, used = [], set(_HONK_GROUP_TAGS) | set(_HONK_REGION_CODES) | {"other"}
    for i, cg in enumerate(d.get("custom_groups") or [], 1):
        if not isinstance(cg, dict):
            continue
        try:
            cg = clean_custom_group(cg)
        except ValueError as e:
            if warn is not None:
                warn.append(f"自定义组「{cg.get('name') or i}」无效，honk 里跳过：{e}")
            continue
        customs.append({"cg": cg, "tag": _honk_group_tag(cg["name"], i, used)})
    return customs


def honk_group_aliases(d):
    """honk Clash API 组 tag → 面板组名：{proxy: 🚀 节点选择, jp: 🇯🇵 日本竞技, custom_1: 自定义组原名, ...}
    主线在 /api/px 与 /api/core 代理层用它把 honk 返回的 ASCII tag 翻译回面板中文组名。
    含全部可能生成的组（无节点 / 预设关时部分组实际不生成，翻译层只对 API 里出现的 tag 用即可）"""
    out = {"proxy": G_SEL, "manual": G_MANUAL, "auto": G_AUTO,
           "streaming": "🎬 其他流媒体", "direct": "DIRECT", "block": "REJECT", "GLOBAL": "GLOBAL"}
    out.update({tag: name for tag, name, _, _ in HONK_SERVICE_GROUPS})
    for code, (rname, _) in zip(_HONK_REGION_CODES, REGIONS):
        out[code] = auto_name(rname)
    out["other"] = auto_name(G_OTHER)
    for entry in _honk_custom_tags(d):
        out[entry["tag"]] = entry["cg"]["name"]
    return out


def honk_group_tags(d):
    """面板组名 → honk 组 tag（honk_group_aliases 的反向，另含同义组名：
    📹 YouTube → youtube、🎬 Netflix → netflix、🔍 Google → google、📲 Telegram → telegram、
    🤖 AI 服务 → ai_service、🐟 漏网之鱼 → final（各服务组独立，可分别选策略/固定节点），
    地区竞技 / 哈希 / 轮询 / 负载均衡等变体 → 地区 tag，DIRECT → direct，REJECT → block）"""
    out = {v: k for k, v in honk_group_aliases(d).items()}
    out.update({G_DIRECT: "direct", "🎬 其他流媒体": "streaming",
                "DIRECT": "direct", "REJECT": "block", "REJECT-DROP": "block"})
    for code, (rname, _) in zip(_HONK_REGION_CODES, REGIONS):
        label = region_label(rname)[1]
        for nm in (rname, auto_name(rname, "自动优选"), rname + "自动", lb_old_name(rname), label,
                   *lb_names(rname), *lb_dropped_names(rname)):
            out.setdefault(nm, code)
    for nm in (G_OTHER, auto_name(G_OTHER, "自动优选"), lb_old_name(G_OTHER), "其他", *lb_names(G_OTHER)):
        out.setdefault(nm, "other")
    return out



from collections import OrderedDict as _OrderedDict
_AB_READ_CACHE = _OrderedDict()  # fn → ((mtime_ns, size), (frozenset, frozenset))：列表没变不重读重解析（v10.2.9）
_AB_READ_CACHE_MAX = 32  # 上限（v10.2.11）：四源 16 个文件够用，防列表越加越多常驻无上限涨


def _honk_ab_read(fn):
    """读广告拦截合成文件（+.a.com 后缀 / a.com 精确）→ (suffix set, exact set)；不存在为空。
    按文件 mtime+size 缓存解析结果：每次保存/订阅更新生成配置都要读 16 个列表文件，
    文件没变时直接复用；列表更新/删除改了 mtime 或文件消失，缓存自动失效。
    返回副本，调用方合并/修改不污染缓存"""
    path = os.path.join(AB_DIR, fn)
    try:
        st = os.stat(path)
        key = (st.st_mtime_ns, st.st_size)
    except OSError:
        _AB_READ_CACHE.pop(fn, None)
        return set(), set()
    hit = _AB_READ_CACHE.get(fn)
    if hit is not None and hit[0] == key:
        _AB_READ_CACHE.move_to_end(fn)
        return set(hit[1][0]), set(hit[1][1])
    suf, ex = set(), set()
    try:
        with open(path, encoding="utf-8", errors="ignore") as f:
            for line in f:
                line = line.strip().lower()
                if line.startswith("+."):
                    d = _honk_domain_arg(line[2:])
                    if d:
                        suf.add(d)
                elif line:
                    d = _honk_domain_arg(line)
                    if d:
                        ex.add(d)
    except OSError:
        _AB_READ_CACHE.pop(fn, None)
        return set(), set()
    _AB_READ_CACHE[fn] = (key, (frozenset(suf), frozenset(ex)))
    _AB_READ_CACHE.move_to_end(fn)
    while len(_AB_READ_CACHE) > _AB_READ_CACHE_MAX:  # LRU 淘汰最久没用的，不整表清空
        _AB_READ_CACHE.popitem(last=False)
    return suf, ex


AB_INLINE_MAX = 20000  # 单个订阅列表内联上限（条）：秋风/Frogeye 这类小列表够用，anti-AD/HaGeZi 大集跳过


def _honk_ab_sets(d):
    """广告拦截域名集（honk 内联 domain/qname 规则用）：
    allow_imp（白名单+@@important，能压过 $important）/ important（$important 拦截）/
    allow（白名单+视频白名单+列表 @@）/ custom/custom_cn/custom_proxy（自定义黑名单）/
    lists_all/lists_cn/lists_proxy（订阅列表按生效范围）。列表文件由 adblock 下载合成，
    还没下载过的列表为空集（调用方提示）。
    allow/important 按每个列表自己的 .allow/.imp/.impallow 文件汇总，不再读全局合成文件：
    超过内联上限被跳过的列表，其 @@ 例外与 $important 一并跳过（以前大列表的拦截不生效、
    例外却还压着小列表的拦截，口径不一致）。自定义黑/白名单支持 ABP（||a.com^、@@、$important）
    与 hosts（0.0.0.0 a.com）写法，@@ 进放行集、$important 进 important 集。
    限定范围（cn/proxy）的自定义黑名单与订阅列表，其 @@ 例外 / $important 只进对应范围的
    allow_cn/allow_proxy/important_cn/important_proxy，不再全局化压过不限范围的拦截，
    也不进 DNS 层（DNS 只用不限范围的 important/custom/lists_all）。"""
    ab = d.get("adblock") if isinstance(d.get("adblock"), dict) else {}
    allow, allow_imp, important = (set(), set()), (set(), set()), (set(), set())
    scoped = {s: {"allow": (set(), set()), "allow_imp": (set(), set()), "important": (set(), set())}
              for s in ("cn", "proxy")}

    def _merge(dst, src):
        dst[0].update(src[0])
        dst[1].update(src[1])

    def _add(dst, dom, exact):
        dst[1 if exact else 0].add(dom)

    # 用户白名单 + 内置视频/隐私白名单：同级放行，$important 也压不过（与 ab_compose 口径一致）
    for v in list(ab.get("white") or []) + AB_VIDEO_ALLOW + list(AB_PRIVACY_ALLOW):
        for dom, _allow, _imp, exact in parse_ab_domain(v):
            _add(allow, dom, exact)
            _add(allow_imp, dom, exact)

    def custom(key, scope="all"):
        suf, ex = set(), set()
        dst = scoped[scope] if scope in scoped else None
        for x in ab.get(key) or []:
            for dom, is_allow, is_imp, exact in parse_ab_domain(x):
                if is_allow:
                    _add((dst["allow_imp"] if is_imp else dst["allow"]) if dst
                         else (allow_imp if is_imp else allow), dom, exact)
                elif is_imp:
                    _add(dst["important"] if dst else important, dom, exact)
                    (ex if exact else suf).add(dom)  # 同时留在本范围普通集：important 规则被 @@important 放行时仍按普通拦截
                else:
                    (ex if exact else suf).add(dom)
        return suf, ex
    out = {"allow_imp": allow_imp, "important": important, "allow": allow,
           "custom": custom("black"), "custom_cn": custom("black_cn", "cn"),
           "custom_proxy": custom("black_proxy", "proxy"),
           "allow_cn": scoped["cn"]["allow"], "allow_imp_cn": scoped["cn"]["allow_imp"],
           "important_cn": scoped["cn"]["important"],
           "allow_proxy": scoped["proxy"]["allow"], "allow_imp_proxy": scoped["proxy"]["allow_imp"],
           "important_proxy": scoped["proxy"]["important"],
           "lists_all": (set(), set()), "lists_cn": (set(), set()), "lists_proxy": (set(), set()),
           "lists_missing": [], "lists_skipped": [], "_ab": ab}
    for l in ab.get("lists") or []:
        if not isinstance(l, dict) or not l.get("enabled", True) or not re.fullmatch(r"[0-9a-f]{8}", str(l.get("id") or "")):
            continue
        suf, ex = _honk_ab_read(l["id"] + ".txt")
        if len(suf) + len(ex) > AB_INLINE_MAX:  # 大列表内联进 config.dae 后 honk 常驻/热重载峰值翻倍，只用小列表（v9.4.19）
            out["lists_skipped"].append((str(l.get("name") or l["id"]), len(suf) + len(ex)))
            continue  # 该列表的 .allow/.imp/.impallow 一并跳过，见 docstring
        scope = l.get("scope") if l.get("scope") in scoped else "all"
        la = _honk_ab_read(l["id"] + ".allow.txt")
        lia = _honk_ab_read(l["id"] + ".impallow.txt")
        limp = _honk_ab_read(l["id"] + ".imp.txt")
        if not suf and not ex and not any(la) and not any(lia) and not any(limp):
            # 文件删了/空文件：以前只看 meta 报 ok，这里如实记 missing（调用方警告未生效）
            out["lists_missing"].append(str(l.get("name") or l["id"]))
            continue
        key = "lists_cn" if scope == "cn" else "lists_proxy" if scope == "proxy" else "lists_all"
        out[key][0].update(suf)
        out[key][1].update(ex)
        if scope == "all":
            _merge(allow, la)
            _merge(allow_imp, lia)
            _merge(important, limp)
        else:  # scoped 例外/$important 只在本范围内生效，不全局化、不进 DNS
            _merge(scoped[scope]["allow"], la)
            _merge(scoped[scope]["allow_imp"], lia)
            _merge(scoped[scope]["important"], limp)
    return out

_ROUTE_DOMAIN_RX = re.compile(r"domain\\(([^()]*)\\)")
ROUTE_LITERAL_MAX = 16  # 一个 domain() 里 suffix/full 超过这么多条时改写成正则分块
ROUTE_REGEX_CHARS = 30000  # 每条正则的字符上限（Rust regex 默认编译上限 10 MB，2 万条一条正则会编译失败，实测 2000 条一块可用）


def _honk_rx_chunks(vals, head, tail):
    """域名列表 → 若干 regex: '<head>(?:a\\\\.com|b\\\\.com)<tail>' 参数（按字符数分块）"""
    out, cur, n = [], [], 0
    for v in sorted(set(vals)):
        e = v.replace(".", "\\\\.")
        if cur and n + len(e) + 1 > ROUTE_REGEX_CHARS:
            out.append(cur)
            cur, n = [], 0
        cur.append(e)
        n += len(e) + 1
    if cur:
        out.append(cur)
    return ["regex: '" + head + "(?:" + "|".join(c) + ")" + tail + "'" for c in out]


def _honk_route_domain_call(m):
    args = [a.strip() for a in m.group(1).split(",") if a.strip()]
    suf, full, other = [], [], []
    for a in args:
        if a.startswith("suffix: ") and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", a[8:].strip()):
            suf.append(a[8:].strip())
        elif a.startswith("full: ") and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", a[6:].strip()):
            full.append(a[6:].strip())
        else:
            other.append(a)
    if not suf and not full:
        return m.group(0)
    sset = set(suf)
    full = [x for x in dict.fromkeys(full) if x not in sset]
    suf = list(dict.fromkeys(suf))
    if len(suf) + len(full) <= ROUTE_LITERAL_MAX:
        out, seen = [], set()  # 少量的原位改写，保持参数顺序
        for a in args:
            v = a.split(": ", 1)[-1].strip()
            if a.startswith("suffix: ") and v in sset and v not in seen:
                out.append(f"full: {v}, suffix: .{v}")
                seen.add(v)
            elif a.startswith("full: ") and v in full and v not in seen:
                out.append(f"full: {v}")
                seen.add(v)
            elif not (a.startswith(("suffix: ", "full: ")) and v in seen):
                out.append(a)
        return "domain(" + ", ".join(out) + ")"
    else:
        lit = _honk_rx_chunks(suf, "(^|\\\\.)", "$") + _honk_rx_chunks(full, "^", "$")
    return "domain(" + ", ".join(other + lit) + ")"


def _honk_suffix_boundary(text):
    r"""routing 的 domain() 匹配按 beta.7 源码语义改写（DNS 的 qname() 不动）：
    - suffix: 在 routing 里按原始文本比后缀，suffix: ad.com 也命中 bad.com（routing.md 写明），
      要「本身 + 子域名」得写成 full: X, suffix: .X（v9.4.11）；
    - 但 routing 的 full: 是 glob 匹配器，实测（--mock-ebpf，2 万条）每条约 13 KB 常驻、
      2 万条 full: 让 honk 从 21 MB 涨到 290 MB、热重载峰值 560 MB、重载 1.5 s；
      同样的域名写成分块正则 (^|\\.)(?:a\\.com|…)$ 只要约 38 MB、重载 0.15 s。
      所以一个 domain() 里超过 ROUTE_LITERAL_MAX 条时改写成正则分块，少量的保留可读的 full/suffix 写法。
    DNS 的 qname(suffix: X) 本来就按标签边界匹配（DNS 文档 + 实测），不改。注释行不动；幂等"""
    out = []
    for line in text.split("\\n"):
        if "domain(" in line and not line.lstrip().startswith("#"):
            if len(line) > 512:  # 广告大集的长行每次生成都一样，缓存改写结果（v10.2.9）
                # 键用摘要不用整行原文（v10.2.11）：一行十几万字符，原文作键等于多存一份
                ck = hashlib.blake2b(line.encode(), digest_size=16).digest()
                hit = _SUFFIX_LINE_CACHE.get(ck)
                if hit is None:
                    hit = _SUFFIX_LINE_CACHE[ck] = _ROUTE_DOMAIN_RX.sub(_honk_route_domain_call, line)
                    while len(_SUFFIX_LINE_CACHE) > _SUFFIX_LINE_CACHE_MAX:
                        _SUFFIX_LINE_CACHE.popitem(last=False)
                else:
                    _SUFFIX_LINE_CACHE.move_to_end(ck)
                line = hit
            else:
                line = _ROUTE_DOMAIN_RX.sub(_honk_route_domain_call, line)
        out.append(line)
    return "\\n".join(out)


_SUFFIX_LINE_CACHE = _OrderedDict()
_SUFFIX_LINE_CACHE_MAX = 16  # 每条值十几万字符，16 条封顶（v10.2.11，原 256 条无实际约束）


def _honk_ab_args(domains):
    """(suffix, exact) → dae 参数列表，排序保证配置文本稳定。
    性能归一（语义不变）：suffix 父域已覆盖的子域 suffix、被 suffix 覆盖的 exact 都是冗余，
    同一集合内删掉不改变匹配结果（白名单/例外/$important 各集合独立归一，优先级不变）。
    四万多条订阅列表里大量是同父域子域，归一后规则数明显减少、核心匹配更快。"""
    suf, ex = domains
    # 同一域名集 routing/DNS/例外多处重复归一，缓存（v10.2.9）；键用摘要（v10.2.11）：
    # 原来 frozenset 作键等于把整套域名集在缓存里再存一份，是面板多占内存的大头
    h = hashlib.blake2b(digest_size=16)
    for x in sorted(suf):
        h.update(b"s" + x.encode() + b"\\0")
    for x in sorted(ex):
        h.update(b"e" + x.encode() + b"\\0")
    cache_key = h.digest()
    hit = _AB_ARGS_CACHE.get(cache_key)
    if hit is not None:
        _AB_ARGS_CACHE.move_to_end(cache_key)
        return list(hit)
    suf = {x for x in suf if x}
    keep = set()
    for x in suf:
        parts = x.split(".")
        if any(".".join(parts[i:]) in suf for i in range(1, len(parts) - 1)):
            continue  # 父域 suffix 已覆盖
        keep.add(x)
    ex_keep = set()
    for x in ex:
        if not x:
            continue
        parts = x.split(".")
        if any(".".join(parts[i:]) in keep for i in range(0, len(parts) - 1)):
            continue  # suffix 已覆盖（含同名）
        ex_keep.add(x)
    out = ["suffix: " + x for x in sorted(keep)] + ["full: " + x for x in sorted(ex_keep)]
    _AB_ARGS_CACHE[cache_key] = tuple(out)
    while len(_AB_ARGS_CACHE) > _AB_ARGS_CACHE_MAX:  # LRU 淘汰，不整表清空
        _AB_ARGS_CACHE.popitem(last=False)
    return out


_AB_ARGS_CACHE = _OrderedDict()
_AB_ARGS_CACHE_MAX = 12  # 一次生成用到的变体约 10 个，12 条封顶（v10.2.11，原 64 条）


def _honk_ab_union(*sets):
    suf, ex = set(), set()
    for s_, e_ in sets:
        suf |= set(s_)
        ex |= set(e_)
    return suf, ex


def _honk_ab_exempt(ab_sets):
    """拦截规则的白名单例外：(压过 $important 的, 压过普通拦截的)。
    用户白名单与内置视频白名单直接从数据取（allow.txt 只在下载列表时合成，可能是旧的）"""
    ab = ab_sets.get("_ab") or {}
    user_suf, user_ex = set(), set()
    for v in list(ab.get("white") or []) + AB_VIDEO_ALLOW + list(AB_PRIVACY_ALLOW):
        for dom, _allow, _imp, exact in parse_ab_domain(v):
            (user_ex if exact else user_suf).add(dom)
    exi = _honk_ab_union(ab_sets["allow_imp"], (user_suf, user_ex))
    return exi, _honk_ab_union(ab_sets["allow"], exi)


def honk_node_meta(d):
    """节点名 → {label 协议标注, hint 轻量提示}，供节点列表显示；不删节点、不改选择。
    WS+TLS 等多层封装握手往返多、开销大，给提示让用户自己判断。"""
    meta = {}
    try:
        nodes = _honk_collect_nodes(d, [])
    except Exception:
        return meta
    for n in nodes:
        uri = n.get("uri") or ""
        scheme = uri.split("://", 1)[0].lower() if "://" in uri else ""
        q = dict(parse_qsl(urlsplit(uri).query)) if "://" in uri else {}
        net = (q.get("type") or q.get("net") or q.get("transport") or "").lower()
        sec = (q.get("security") or ("tls" if q.get("tls") in ("1", "true") else "")).lower()
        label = scheme.upper() or "节点"
        if net:
            label += "+" + net.upper()
        if sec and sec != "none":
            label += "+" + sec.upper()
        hint = ""
        if net in ("ws", "websocket") and sec == "tls":
            hint = "WS+TLS 封装层多、握手慢"
        elif net in ("grpc", "h2", "httpupgrade", "xhttp"):
            hint = "传输封装开销较大"
        meta[n["name"]] = {"label": label, "hint": hint}
        meta.setdefault(n["tag"], meta[n["name"]])
        for alias in n.get("aliases") or []:  # 被去重的重复节点原名也要有标注，否则列表里那行没类型显示
            meta.setdefault(alias, meta[n["name"]])
    return meta


# 全部节点直接进组（v10.2.5）：取消 fast_top Top10 评分裁剪——服务组/地区组/节点选择等
# 自动组范围内全部节点进核心 urltest/fallback/loadbalance，核心每 check_interval 自己检查
# 全部成员（162 量级已确认扛得住）。面板综合分只在节点卡显示，不决定入组、不排序；
# 名单只在订阅更新/用户保存时变，评分/延迟漂移不再触发换血热重载（选中滞后根因）。
# 旧数据里的 honk.fast_top 直接忽略（honk_cfg 不再读它，保存预设时随之清掉）。
SCORE_MIN_SAMPLES = 3  # 历史测速少于这么多次不评分（只影响显示）


def _node_score_raw(ds):
    """延迟样本（0=失败）→ 0-100 分，不查样本数（fallback 排序用，样本少也比没数据强）。
    旧公式加权平均会误导：稳定 1000ms 靠抖动/成功率满分得 60 分、2/3 失败还能得 70+。
    新公式：延迟分指数衰减（80ms≈89、150ms≈67、300ms≈37、1000ms≈2），抖动分同理，
    基础分 = 0.8*延迟 + 0.2*抖动，再乘成功率平方——失败率是乘性惩罚不是加分项：
    稳定 1000ms≈22 分，一半失败≈基础分/4，2/3 失败≈基础分/9。"""
    import math
    ok = [d for d in ds if d > 0]
    if not ok or not ds:
        return 0
    avg = sum(ok) / len(ok)
    jitter = (sum((d - avg) ** 2 for d in ok) / len(ok)) ** 0.5
    delay_s = 100.0 * math.exp(-max(avg - 50.0, 0.0) / 250.0)
    jitter_s = 100.0 * math.exp(-jitter / 50.0)
    base = 0.8 * delay_s + 0.2 * jitter_s
    return round(base * (len(ok) / len(ds)) ** 2)


def node_score(hist):
    """节点综合分 0-100（公式见 _node_score_raw），只在节点卡显示、不决定入组。
    hist：最近若干次测速，元素为延迟 ms（0=失败）或 [延迟, 时间戳]。样本 < SCORE_MIN_SAMPLES 返回 None。"""
    ds = []
    for e in hist or []:
        try:
            ds.append(max(0, int(e[0] if isinstance(e, (list, tuple)) else e)))
        except (TypeError, ValueError, IndexError):
            continue
    if len(ds) < SCORE_MIN_SAMPLES:
        return None
    return _node_score_raw(ds)


def _honk_delay_ranks(nodes):
    """节点 tag → 排序键（越小越靠前），读面板 delays.json 的测速历史（latency.delay_merge 落盘）。
    已知可用按综合分降序、平均延迟升序；无记录排中间（保持原顺序）；已知全失败排最后。
    读不到文件返回 {}（调用方按原顺序并警告主用可能不是最快）。"""
    try:
        with open(os.path.join(PANEL_DIR, "delays.json"), encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    out = {}
    for n in nodes:
        entry = None
        for key in [n.get("name"), n.get("tag")] + list(n.get("aliases") or []):
            if key in raw:
                entry = raw[key]
                break
        if not isinstance(entry, dict):
            continue
        ds = []
        for e in entry.get("h") or []:
            try:
                ds.append(max(0, int(e[0] if isinstance(e, (list, tuple)) else e)))
            except (TypeError, ValueError, IndexError):
                continue
        if not ds and entry.get("d") is not None:
            try:
                ds = [max(0, int(entry["d"]))]
            except (TypeError, ValueError):
                ds = []
        if not ds:
            continue
        ok = [x for x in ds if x > 0]
        if not ok:
            out[n["tag"]] = (2, 0, 0)
        else:
            out[n["tag"]] = (0, -_node_score_raw(ds), sum(ok) / len(ok))
    return out


def build_honk(d, core_version=None):
    """面板数据 → (config.dae 文本, warnings)。组成员 = 范围内全部节点，不按评分/延迟裁剪（v10.2.5）。
    core_version 缺省读已装核心版本做 beta.8 门控（测试可注入，如 "v0.1.0-beta.7"）；
    已知旧核心时 score 降级 urltest、亲和字段省略、WG 节点跳过，整份配置不陪葬"""
    warn = []
    hc = honk_cfg(d)
    gc = gcfg(d)
    sc = hc["scenarios"]
    preset = hc["preset"]
    beta8 = _honk_beta8(_honk_installed_version() if core_version is None else core_version)
    if beta8 is False:
        warn.append("当前 honk-core 低于 beta.8：智能评分（score）已降级为最低延迟（urltest）、"
                    "TCP/UDP 亲和字段已省略、WireGuard 节点已跳过，其余配置照常生成；升级核心后自动恢复")
    # 链截断明示：honk_cfg 只留前 20 条/每条前 4 跳/链名 60 字，以前静默截断、出口 IP 变了都不知道
    _raw_honk = d.get("honk") if isinstance(d, dict) and isinstance(d.get("honk"), dict) else {}
    _raw_chains = _raw_honk.get("chains") if isinstance(_raw_honk.get("chains"), list) else []
    _named_chains = [c for c in _raw_chains if isinstance(c, dict) and str(c.get("name") or "").strip()]
    if len(_named_chains) > 20:
        warn.append(f"代理链有 {len(_named_chains)} 条，超过上限 20 条，只生成前 20 条，其余 {len(_named_chains) - 20} 条已丢弃")
    for _c in _named_chains[:20]:
        _nm = _honk_clean_name(_c.get("name"), 60)
        _raw_hops = [h for h in (_c.get("hops") or []) if isinstance(h, str) and h.strip()]
        if len(_raw_hops) > 4:
            warn.append(f"代理链「{_nm}」有 {len(_raw_hops)} 跳，超过上限 4 跳，只保留前 4 跳，出口节点已变，请确认")
        if len(str(_c.get("name") or "").strip()) > 60:
            warn.append(f"代理链名「{_nm}…」超过 60 字已截断，引用该链名的地方请同步改名")
    if hc["idle_pause"] and hc["idle_timeout"] < hc["check_interval"]:
        warn.append(f"空闲暂停秒数（{hc['idle_timeout']}）小于健康检查间隔（{hc['check_interval']} 秒）："
                    "组可能还没测完一轮就暂停，选中节点更新会变慢；建议空闲秒数不小于检查间隔")
    nodes = _honk_collect_nodes(d, warn, beta8=beta8)
    if beta8 is None and nodes:
        # 版本读不到时 score/亲和/WG 按 beta.8+ 生成：明示风险，不静默当正式版放行
        _score_used = hc["proxy_policy"] == "score" or "score" in hc["group_policies"].values() or \\
            any(isinstance(c, dict) and c.get("type") == "score"
                for c in (d.get("custom_groups") or []))
        warn.append("读不到 honk-core 版本："
                    + ("智能评分（score）、" if _score_used else "")
                    + "TCP/UDP 亲和字段按 beta.8+ 生成；若核心低于 beta.8，整份配置可能被核心拒绝，"
                      "请在内核更新里确认/升级核心版本")
    all_tags = [n["tag"] for n in nodes]
    name_to_tag = {}
    for n in nodes:
        name_to_tag.setdefault(n["name"], n["tag"])
        name_to_tag.setdefault(n["tag"], n["tag"])
        for alias in n.get("aliases") or []:  # 被去重的重复节点原名 → 保留的节点
            name_to_tag.setdefault(alias, n["tag"])
    # 代理链节点：hops 按节点名解析成 tag，链本身作为一个节点进组（整链健康口径）。
    # 跳数 2-4、每跳须存在；自环（A->A）/环路（A->B->A）/嵌套链（hop 是另一条链）/链名重名
    # 一律整条跳过并警告，不生成环路配置（以前注释承诺检查、实际全放行）
    # 嵌套判定只认「不是真节点名」的链名：链名与真节点重名的无效链不能连带误杀
    # 引用该真节点的其他合法链（hop 按真节点解析）；重名链本身单独跳过
    _node_names = set(name_to_tag)
    _chain_only_names = {c["name"] for c in hc["chains"]} - _node_names
    _seen_chain_names = set()
    for _ch in hc["chains"]:
        _hops = [name_to_tag.get(h, "") for h in _ch["hops"]]
        _why = ""
        if _ch["name"] in _seen_chain_names:
            _why = "链名与另一条代理链重名"
        elif not 2 <= len(_ch["hops"]) <= 4:
            _why = "需 2-4 跳"
        elif _ch["name"] in _node_names:
            _why = "链名与节点重名"
        elif _ch["name"] in _ch["hops"]:
            _why = "链引用了自己（自环）"
        elif any(h in _chain_only_names for h in _ch["hops"]):
            _why = "hop 里有另一条代理链（嵌套链不支持，请展开成普通节点）"
        elif len(set(_ch["hops"])) != len(_ch["hops"]) or (all(_hops) and len(set(_hops)) != len(_hops)):
            _why = "hop 重复成环（如 A -> B -> A / A -> A）"
        elif not all(_hops):
            _miss = "、".join(h for h, t in zip(_ch["hops"], _hops) if not t)
            _why = f"hop 节点不存在：{_miss}"
        _seen_chain_names.add(_ch["name"])
        if _why:
            warn.append(f"代理链「{_ch['name']}」无效（{_why}），已跳过")
            continue
        _tag = _honk_node_tag(_ch["name"], len(nodes) + 1, {n["tag"] for n in nodes}, warn)
        nodes.append({"name": _ch["name"], "tag": _tag, "uri": "", "sub": None, "orig": _ch["name"], "chain": _hops})
        name_to_tag[_ch["name"]] = _tag
        name_to_tag.setdefault(_tag, _tag)
    all_tags = [n["tag"] for n in nodes]
    # 地区归属与 base.region_index_of 同口径：多地区词按在名字里出现位置最早者归属
    # （以前生成层按 REGIONS 表序第一个命中，与面板地区识别分叉：「台湾-香港中转」面板算台湾、生成算香港）
    region_tags = {code: [] for code in _HONK_REGION_CODES}
    other_tags = []
    for n in nodes:
        idx = region_index_of(n["name"])
        if idx is not None and idx < len(_HONK_REGION_CODES):
            region_tags[_HONK_REGION_CODES[idx]].append(n["tag"])
        else:
            other_tags.append(n["tag"])
    auto_tol = int(hc.get("tolerance", TOL_DEFAULT))  # urltest 容差（ms）：新节点的滑动平均快过当前节点这么多才切换
    ai_tags = [t for c in ("us", "jp", "sg") for t in region_tags[c]] or list(all_tags)
    media_tags = [t for c in ("hk", "tw", "jp", "sg", "us") for t in region_tags[c]] or list(all_tags)
    emit_regions = []
    if nodes and d.get("region_groups", True):
        codes = _HONK_REGION_CODES if gc.get("extra", True) else _HONK_REGION_CODES[:5]
        emit_regions = [c for c in codes if region_tags[c]]
        if gc.get("other", True) and other_tags:
            emit_regions.append("other")

    # 内置组名 → 节点 tag 列表（自定义组成员展开用；面板不用 group() 嵌套，展开到节点）
    builtin_tags = {
        G_SEL: all_tags, G_MANUAL: all_tags, G_AUTO: all_tags, G_GG: all_tags, G_TG: all_tags, G_FINAL: all_tags,
        G_YT: media_tags, G_NF: media_tags, G_AI: ai_tags, "GLOBAL": all_tags,
        "🎬 其他流媒体": media_tags, "🎬其他流媒体": media_tags, "其他流媒体": media_tags,
    }
    region_name_tags = {}
    for code, (rname, _) in zip(_HONK_REGION_CODES, REGIONS):
        label = region_label(rname)[1]
        for nm in (rname, auto_name(rname), auto_name(rname, "自动优选"), rname + "自动",
                   lb_old_name(rname), label, *lb_names(rname), *lb_dropped_names(rname)):
            region_name_tags.setdefault(nm, region_tags[code])
    for nm in (G_OTHER, auto_name(G_OTHER), lb_old_name(G_OTHER), "其他", *lb_names(G_OTHER)):
        region_name_tags.setdefault(nm, other_tags)

    # 自定义组：先分配 tag，再递归展开成员（节点 / 内置组 / 地区组 / 其他自定义组都展开成节点）
    customs = _honk_custom_tags(d, warn)
    sub_nodes_by_key = {}
    for n in nodes:
        if n["sub"] is not None:
            sub_nodes_by_key.setdefault((n["sub"], n["orig"]), []).append(n["tag"])
        for key in n.get("alias_keys") or []:
            if key[0] is not None and n["tag"] not in sub_nodes_by_key.setdefault(key, []):
                sub_nodes_by_key[key].append(n["tag"])
    unknown_members = set()
    custom_refs = {}  # 自定义组名 → 引用的组名集合（展开语义提示用）
    resolved = {}

    def _resolve_custom(name, stack):
        if name in resolved:
            return resolved[name]
        entry = next((c for c in customs if c["cg"]["name"] == name), None)
        if entry is None or name in stack:
            return [], None
        cg = entry["cg"]
        tags, marker = [], None

        def _add(ts):
            for t in ts:
                if t not in tags:
                    tags.append(t)

        for m in cg["proxies"]:
            if m in ("DIRECT", "COMPATIBLE"):
                marker = marker or "direct"
            elif m in ("REJECT", "REJECT-DROP"):
                marker = marker or "block"
            elif m == G_DIRECT:
                marker = marker or "direct"
            elif m in name_to_tag:
                _add([name_to_tag[m]])
            elif m in builtin_tags:
                custom_refs.setdefault(name, set()).add(m)
                _add(builtin_tags[m])
            elif m in region_name_tags:
                custom_refs.setdefault(name, set()).add(m)
                _add(region_name_tags[m])
            elif any(c["cg"]["name"] == m for c in customs):
                custom_refs.setdefault(name, set()).add(m)
                sub_tags, sub_marker = _resolve_custom(m, stack + (name,))
                _add(sub_tags)
                marker = marker or sub_marker
            else:
                unknown_members.add(m)
        if cg.get("keywords"):
            # 动态组：关键词命中的节点动态加入（订阅更新后新节点自动进组、消失自动出组），
            # 与手动勾选成员取并集（手动加的不会被动态踢掉）；同时填了筛选正则时取交集。
            # 「包含订阅节点」关时只匹配手动节点；开时手动 + 订阅都匹配
            pool = [n for n in nodes if cg["subs"] or n["sub"] is None]
            if cg["filter"]:
                r = rx(cg["filter"])
                pool = [n for n in pool if r and r.search(n["orig"])]
            _add([n["tag"] for n in pool
                  if any(kw_match(x, cg["keywords"], cg.get("kw_mode") or "any")
                         for x in [n["name"], n["orig"]] + list(n.get("aliases") or []))])
        elif cg["subs"]:
            pool = [n for n in nodes if n["sub"] is not None]
            if cg["filter"]:
                r = rx(cg["filter"])
                pool = [n for n in pool if r and r.search(n["orig"])]
            _add([n["tag"] for n in pool])
        for pick in cg["sub_nodes"]:
            _add(sub_nodes_by_key.get((pick["sub"], pick["name"]), []))
        resolved[name] = (tags, marker)
        return tags, marker

    emitted_customs = []
    for entry in customs:
        tags, marker = _resolve_custom(entry["cg"]["name"], ())
        entry["tags"], entry["marker"] = tags, marker
        if tags or marker or nodes:
            # 显式范围（成员 / 筛选正则 / 勾选节点）空匹配也照常生成组：filter 写 __honk_empty__、
            # final direct，规则指向它就直连，不膨胀成全部节点、也不回退 proxy（与 HonkLoom 对齐）。
            # 没有任何节点时不生成（整份配置只有 proxy 空组，规则回退 proxy 直连）
            emitted_customs.append(entry)
            if not tags and not marker:
                warn.append(f"自定义组「{entry['cg']['name']}」当前没有匹配的节点，已生成空组（流量直连），"
                            "不会扩大成全部节点；订阅恢复后自动有成员")
            if marker and tags:
                warn.append(f"自定义组「{entry['cg']['name']}」含 {'DIRECT' if marker == 'direct' else 'REJECT'} 成员："
                            f"honk 组里不能放 direct/block，已改为 final: {marker}（节点全不可用时才走它）")
        else:
            warn.append(f"自定义组「{entry['cg']['name']}」在 honk 里没有可用成员，已跳过，引用它的规则回退 proxy")
    if unknown_members:
        warn.append("自定义组里有 honk 认不出的成员，已忽略：" + "、".join(sorted(unknown_members)[:8]))
    custom_tag_by_name = {c["cg"]["name"]: c["tag"] for c in emitted_customs}
    for entry in emitted_customs:
        refs = custom_refs.get(entry["cg"]["name"])
        if refs:
            warn.append(f"自定义组「{entry['cg']['name']}」引用了组（{'、'.join(sorted(refs)[:4])}）：honk 里按生成时"
                        f"展开为当前 {len(entry['tags'])} 个节点，不保留被引用组的策略/选择；订阅变化后重新生成才更新成员")
    # 单节点名作规则策略：给每个被引用的节点生成一个只含它的 selector 组（pinned_node_N），
    # 规则指向该组即固定走这个节点；节点不可用时 final block，不静默换别的节点/直连
    _reserved_pol = ({G_SEL, G_MANUAL, G_AUTO, G_DIRECT, "GLOBAL", "DIRECT", "REJECT", "REJECT-DROP", "PASS",
                      "COMPATIBLE", "🎬 其他流媒体", "🎬其他流媒体", "其他流媒体"}
                     | {name for _, name, _, _ in HONK_SERVICE_GROUPS} | set(custom_tag_by_name)
                     | set(region_name_tags))
    node_policy_tags = {}  # 节点原名 → pinned 组 tag
    _used_tags = set(custom_tag_by_name.values()) | set(_HONK_GROUP_TAGS) | set(_HONK_REGION_CODES) | {"other"}
    _pol_cands = [split_rule(str(r or "").strip())[1] for r in d.get("rules") or []
                  if str(r or "").strip() and not str(r).strip().startswith("#")]
    _pol_cands += list(hc["scenario_targets"].values())
    _pol_cands += [v.get("target") for v in hc["service_sets"].values()]
    for _pol in _pol_cands:
        if _pol and _pol in name_to_tag and _pol not in _reserved_pol and _pol not in node_policy_tags:
            k = len(node_policy_tags) + 1
            while f"pinned_node_{k}" in _used_tags:
                k += 1
            node_policy_tags[_pol] = f"pinned_node_{k}"
            _used_tags.add(node_policy_tags[_pol])
    if nodes:
        warn.append("面板不用组嵌套：proxy 直接列节点，策略（手动 / 最低延迟 / 故障转移 / 负载均衡）"
                    "在节点选择页或策略组页切换，保存后重新生成配置并重载核心")
    else:
        warn.append("没有可用节点：honk 只生成直连配置，全部流量直连")

    _region_warn = set()

    def _policy_target(policy):
        """规则策略名 → honk 出站（组 tag / direct / block / pass）；认不出返回 None。
        PASS 返回 "pass"：调用方跳过该规则、继续匹配后续规则，不反转成 proxy。"""
        p = str(policy or "").strip()
        if p.upper() == "PASS":
            return "pass"
        if p in ("DIRECT", "COMPATIBLE") or p == G_DIRECT:
            return "direct"
        if p in ("REJECT", "REJECT-DROP"):
            return "block"
        if p in (G_SEL, "GLOBAL"):
            return "proxy"
        if p in ("🎬 其他流媒体", "🎬其他流媒体", "其他流媒体"):
            return "streaming" if nodes else "proxy"
        for tag, name, _, _ in HONK_SERVICE_GROUPS:
            if p == name:
                return tag if nodes else "proxy"
        if p == G_MANUAL:
            return "manual" if nodes else "proxy"
        if p == G_AUTO:
            return "auto" if nodes else "proxy"
        if p in custom_tag_by_name:
            return custom_tag_by_name[p]
        if p in node_policy_tags:
            return node_policy_tags[p]
        for code, (rname, _) in zip(_HONK_REGION_CODES, REGIONS):
            label = region_label(rname)[1]
            if p in (rname, auto_name(rname), auto_name(rname, "自动优选"), rname + "自动",
                     lb_old_name(rname), label, *lb_names(rname), *lb_dropped_names(rname)):
                if code in emit_regions:
                    return code
                if p not in _region_warn:
                    _region_warn.add(p)
                    warn.append(f"规则策略「{p}」的地区组当前未生成（无该地区节点或地区组已关），已回退 proxy")
                return "proxy"
        if p in (G_OTHER, auto_name(G_OTHER), lb_old_name(G_OTHER), "其他", *lb_names(G_OTHER)):
            if "other" in emit_regions:
                return "other"
            if p not in _region_warn:
                _region_warn.add(p)
                warn.append(f"规则策略「{p}」的其他地区组当前未生成，已回退 proxy")
            return "proxy"
        return None

    # 广告拦截三开关真联动：预设 + 场景 ads + 广告页总开关 adblock.enabled 全开才生成路由拦截；
    # adblock.dns=False 时只关 DNS reject、保留路由拦截（dns 键缺失按开，兼容旧数据/旧前端）
    _ab_cfg = d.get("adblock") if isinstance(d.get("adblock"), dict) else {}
    ads_on = bool(preset and sc["ads"] and _ab_cfg.get("enabled", True))
    ads_dns_on = bool(ads_on and _ab_cfg.get("dns", True))
    _raw_order = (d.get("honk") or {}).get("scenario_order") if isinstance(d.get("honk"), dict) else None
    if isinstance(_raw_order, list) and "china" in _raw_order:
        _late = [k for k in _raw_order[_raw_order.index("china") + 1:]
                 if k in ("ai", "media") or (isinstance(k, str) and k.startswith("svc:"))]
        if _late:
            warn.append("AI / 流媒体 / 服务集已强制排在「国内直连」前面生成（拖到国内直连后会被 geosite:cn "
                        "直连影子掉，如 googlevideo 误直连），其余场景按拖动顺序生成")
        if "ads" in _raw_order[_raw_order.index("china") + 1:]:
            # ads 主体跟随拖动（不强制前移，尊重用户顺序），但排在 china 后路由层会被影子：明示
            warn.append("广告拦截场景排在「国内直连」之后：国内域名先命中 geosite:cn/geoip:cn 直连，"
                        "路由层广告拦截对它们不生效（DNS 层仍可拦，但已缓存 IP/直连 IP 可能漏）；"
                        "建议把广告拦截拖到国内直连前面")
    # 场景追加域名丢弃明示：无效域名 / 超上限 / 不支持追加的场景以前静默丢弃
    _raw_extra = (d.get("honk") or {}).get("scenario_extra") if isinstance(d.get("honk"), dict) else None
    if isinstance(_raw_extra, dict):
        for _k, _v in _raw_extra.items():
            _items = re.split(r"[\\s,，]+", _v) if isinstance(_v, str) else _v if isinstance(_v, list) else []
            _items = [x for x in _items if isinstance(x, str) and x.strip()]
            if not _items:
                continue
            if _k not in SC_EXTRA_KEYS and _k not in SVC_KEYS:
                warn.append(f"场景「{_k}」不支持追加域名，已忽略 {len(_items)} 条")
                continue
            _bad = [x for x in _items if not _honk_domain_arg(x)]
            if _bad:
                warn.append(f"场景「{_k}」追加域名有 {len(_bad)} 条不合法已丢弃：{'、'.join(_bad[:5])}")
            if len(_items) - len(_bad) > SC_EXTRA_MAX:
                warn.append(f"场景「{_k}」追加域名超过 {SC_EXTRA_MAX} 条上限，只保留前 {SC_EXTRA_MAX} 条")
    secret = str(d.get("secret") or "")
    if secret and ("'" in secret or "\\n" in secret):
        warn.append("面板 secret 含单引号 / 换行，honk Clash API 未设置 secret")
        secret = ""

    out = ["# Generated by Shunt panel for honk-core. Do not edit by hand.",
           "# Groups are not nested by the panel: proxy/manual list nodes directly; auto/region/custom groups are standalone.", ""]
    out.append("global {")
    out.append(f"    wan_interface: {hc.get('wan_interface') or 'auto'}")
    # lan_interface 必须写：不写 honk 只处理本机流量，旁路由模式 LAN 客户端 DNS 直接 refused（真机实测）
    lan_if = hc.get("lan_interface") or detect_lan_interface()
    out.append(f"    lan_interface: {_honk_q(lan_if)}")
    out += ["    log_level: info",
            "    dial_mode: domain",
            "    auto_config_kernel_parameter: true",
            f"    data_dir: {_honk_q(HONK_DIR)}",
            f"    tcp_check_url: {_honk_q(gc.get('url') or 'http://www.gstatic.com/generate_204')}",
            "    tcp_check_http_method: HEAD",
            f"    check_interval: {hc['check_interval']}s",
            "    bootstrap_resolver: '1.1.1.1:53', '223.5.5.5:53'",  # 双 bootstrap：国外优先、国内备用，单点被拦时节点/DoH 主机名还能解析
            "    nfqueue_enable: true"]
    small = _honk_small_mem()
    if small:
        # 小内存机（MemTotal ≤ 512 MB）：同时建连 / 握手上限 64 → 32（global.md，可热重载），突发建连时少占内存
        out.append("    max_concurrent_dials: 32")
    out += ["}", ""]
    out.append("experimental {")
    out.append("    clash_api {")
    out.append(f"        external_controller: '127.0.0.1:{CTRL_PORT}'")
    if secret:
        out.append(f"        secret: {_honk_q(secret)}")
    # default_mode 固定 Rule：它是重启级字段（control-plane.md Restart-required：clash_api.default_mode），
    # 以前随面板模式写 Global/Direct，切换模式 → 配置变了 → SIGHUP 被拒 → 面板整个重启核心、断开全部连接。
    # 模式由面板 PATCH /configs 在运行时切换，cache_file 开着时核心会记住并在重启后恢复（experimental.md）
    out.append("        default_mode: Rule")
    out.append("    }")
    # 原生 API（只读诊断：路由模拟、按出站统计、流量 / 内存历史、DNS 缓存、geodata 元数据），只监听回环、token 鉴权。
    # 不开 config_write：配置文件只由面板生成。流 / 日志 / DNS 历史记录关掉省内存（面板不用），流量 / 内存历史各 600 点留着画曲线。
    # native_api 的键都是重启级：token 固定存在面板目录，不会每次生成都变
    from .honknative import NATIVE_HOST, NATIVE_PORT, native_token
    out += ["    native_api {",
            "        enabled: true",
            f"        listen: '{NATIVE_HOST}:{NATIVE_PORT}'",
            f"        secret: '{native_token()}'",
            "        record_flows: false",
            "        record_logs: false",
            "        record_dns_log: false",
            "    }"]
    out.append("    cache_file {")
    out.append("        enabled: true")
    out.append("    }")
    out.append("}")
    out.append("")
    # 主备优先的故障转移组：beta.7 fallback 按 node {} 声明顺序挑第一个存活成员（与 filter 参数顺序无关，实测），
    # 以前「主备优先」只存了开关、配置里没体现。把这些组的成员按用户排的顺序提到 node {} 最前面；
    # 多个组顺序冲突时以先出现的组为准并提示（节点声明顺序全局只有一份）
    pri_order = []
    for entry in emitted_customs:
        cg = entry["cg"]
        if cg["type"] != "fallback" or not cg.get("priority") or len(entry["tags"]) < 2:
            continue
        seq = [t for t in pri_order if t in entry["tags"]]
        want = [t for t in entry["tags"] if t in pri_order]
        if seq != want:
            warn.append(f"「{cg['name']}」的主备顺序与其他主备优先组冲突，honk 节点顺序只有一份，按先出现的组排")
        pri_order += [t for t in entry["tags"] if t not in pri_order]
    if pri_order:
        _rank = {t: i for i, t in enumerate(pri_order)}
        nodes = sorted(nodes, key=lambda n: _rank.get(n["tag"], len(_rank)))  # 稳定排序：其余节点保持原顺序
    # node {} 延后到组生成完再写：fallback 组的成员顺序要靠 node 声明顺序生效
    # （beta.7 成员顺序 = node 声明顺序、filter 参数顺序不算数），组先生成、收集 fallback 顺序愿望，
    # 再统一排 node 顺序（多个 fallback 组冲突时先生成的组优先并提示，同主备优先口径）
    group_out, fallback_wishes = [], []
    delay_ranks = _honk_delay_ranks(nodes)  # fallback 按延迟/评分排序（主用最快），主备优先组除外
    _fb_interval_warned = []
    _score_warned = []

    tag_name = {n["tag"]: n["name"] for n in nodes}
    chain_hops = {n["tag"]: list(n["chain"]) for n in nodes if n.get("chain")}
    node_pos = {n["tag"]: i for i, n in enumerate(nodes)}

    group_tags = []

    def _group(tag, policy, tags, tolerance=None, final="direct", comment="", default="", ordered=False, exit_target=""):
        # 全部成员进组（v10.2.5）：urltest/fallback/loadbalance/selector 都不裁剪，
        # 评分低/测速失败的节点也在组内，由核心健康检查判活与选最低延迟
        tags = list(dict.fromkeys(tags))
        if policy == "score" and beta8 is False:
            policy = "urltest"  # beta.7 不认 score，整份配置会被拒；降级最低延迟（警告在 build 开头统一发）
        if exit_target and not tags:
            warn.append(f"组 {tag} 当前没有成员，exit 落地「{tag_name.get(exit_target, exit_target)}」已忽略（空组流量按 final 走）")
            exit_target = ""
        if exit_target and exit_target in chain_hops:
            # exit 本身是链节点：选中入口后再叠整条链（双倍链），出口/延迟都变；不拦截但明示
            warn.append(f"组 {tag} 的 exit 落地「{tag_name.get(exit_target, exit_target)}」是代理链节点："
                        "选中节点后还会再叠这条链（双倍链），请确认这是想要的多跳出口")
        if exit_target and tags and tags == [exit_target]:
            # exit 自指：唯一成员就是落地节点本身，选中后再叠自己成环；忽略 exit 并警告
            warn.append(f"组 {tag} 的 exit 落地节点「{tag_name.get(exit_target, exit_target)}」就是该组"
                        "唯一成员（自指成环），已忽略 exit")
            exit_target = ""
        elif exit_target and policy == "selector" and default and exit_target == default:
            # manual/手动组点选（固定）了 exit 节点本身：保留直选该节点，忽略 exit 不生成自指
            warn.append(f"组 {tag} 手动选中的就是 exit 落地节点「{tag_name.get(exit_target, exit_target)}」"
                        "（自指成环），已忽略 exit、直接走该节点")
            exit_target = ""
        elif exit_target and exit_target in tags:
            # 自动组/手动组里 exit 在成员内：选中它本身再叠 exit 自己会绕入口直拨落地。
            # 把 exit 从成员剔除（它只做落地、不做入口），其余成员照常叠 exit
            tags = [t for t in tags if t != exit_target]
            warn.append(f"组 {tag} 的 exit 落地节点「{tag_name.get(exit_target, exit_target)}」在成员内，"
                        "已从成员剔除（只做落地、不做入口），防选中它本身再叠自己绕入口直拨")
            if not tags:
                warn.append(f"组 {tag} 剔除 exit 后没有成员，exit 已忽略（空组流量按 final 走）")
                exit_target = ""
        if exit_target:
            _dbl = [t for t in tags if exit_target in chain_hops.get(t, ())]
            if _dbl:
                warn.append(f"组 {tag} 成员含代理链「{tag_name.get(_dbl[0], _dbl[0])}」且其链路已含 exit 落地"
                            f"「{tag_name.get(exit_target, exit_target)}」：选中该链时会重复叠落地（双倍链），请确认")
        if exit_target and final == "direct":
            # final:direct + exit 会塌缩成直拨落地（绕过入口，如直连 rockcloud 暴露家里 IP）；改 block 保链
            final = "block"
            warn.append(f"组 {tag} 设了 exit 落地：无可用入口时改为断开（block），不直连落地节点")
        if default and policy != "selector":
            # 固定节点与自动策略冲突：以前固定在成员内时静默丢弃（score 组尤其误导，以为钉住了）
            warn.append(f"组 {tag} 固定了节点「{tag_name.get(default, default)}」，但策略是 {policy}："
                        "固定节点只在手动选择（selector）时生效，当前按该策略自动选、固定值不生效")
        elif default and default not in tags:
            if policy == "selector":
                # 固定节点在成员范围外（地区组选了区外节点、proxy 范围外、服务组范围外）：
                # 补进成员保证选了真生效，并明示范围已被固定节点突破
                tags.append(default)
                warn.append(f"组 {tag} 的固定节点「{tag_name.get(default, default)}」不在成员范围内，已补进成员使其生效")
        if policy == "fallback":
            # 故障转移顺序 = node 声明顺序。主备优先（ordered）按用户成员顺序；其余按延迟/评分排序，
            # 主用是最快可用节点（以前按地区拼序，900ms HK 主用活着永不切 60ms JP）。
            # 无测速记录的排在已知可用之后、已知全失败之前；整组无记录时明示主用可能不是最快。
            # 登记为 node 声明顺序愿望，组生成完统一排 node {} 使核心实际顺序一致；
            # 多组顺序冲突时先生成的组优先并警告（见 fallback_wishes 处理）
            if not ordered and len(tags) >= 2:
                if any(t in delay_ranks for t in tags):
                    tags = sorted(tags, key=lambda t: delay_ranks.get(t, (1, 0, 0)))
                else:
                    warn.append(f"fallback 组 {tag} 没有测速记录，主用按成员顺序排、可能不是最快；"
                                "测速一轮后重新保存即可按延迟排序")
            if len(tags) >= 2 and hc["check_interval"] >= 300 and not _fb_interval_warned:
                _fb_interval_warned.append(tag)
                warn.append(f"fallback 主用挂了最长要等健康检查间隔 {hc['check_interval']} 秒才切换"
                            "（重载后选中对齐会主动测一轮 fallback 组加速发现）；"
                            "想切得更快可调小检查间隔，但会增加节点检查请求量")
            if len(tags) >= 2 and tags != sorted(tags, key=lambda t: node_pos.get(t, len(node_pos))):
                fallback_wishes.append((tag, list(tags)))
        elif policy == "score" and len(tags) >= 2 and not _score_warned:
            _score_warned.append(tag)
            warn.append("智能评分（score）按真实流量观测+有界探测选路，不等健康检查间隔才切换、"
                        "也比 urltest 全量定时测速省检查量；容差设置对 score 不生效，检查间隔仍是全局值")
        if policy == "loadbalance" and len(tags) >= 2:
            warn.append(f"组 {tag} 是负载均衡（逐连接轮询）：全部成员含慢/死节点等概率被选、出口 IP 逐连接变化，"
                        "死节点要等健康检查判死才剔除")
        elif policy != "selector":
            # beta.7 组成员顺序 = node {} 声明顺序，与 filter 参数顺序无关（groups.md「Direct members keep the order
            # of the node list」）。urltest/loadbalance 顺序不影响选节点，按声明顺序写文本稳定
            tags = sorted(tags, key=lambda t: node_pos.get(t, len(node_pos)))
        group_tags.append(tag)
        if comment:
            _cmt = _honk_comment(comment)
            if beta8 is False:
                _cmt = _cmt.replace("policy: score", "policy: urltest（score 已降级）")
            group_out.append(f"    # {_cmt}")
        group_out.append(f"    {tag} {{")
        if tags:
            group_out.append("        filter: name(" + ", ".join(_honk_q(t) for t in tags) + ")")
        else:
            group_out.append("        filter: name('__honk_empty__')")
        if policy == "selector" and tags:
            group_out.append(f"        default: {_honk_q(default if default in tags else tags[0])}")
        group_out.append(f"        policy: {policy}")
        if policy == "urltest" and tolerance is not None:
            group_out.append(f"        tolerance: {int(tolerance)}")
        # 空闲暂停只对有健康检查的自动组有意义：selector（手动选）/空组不写 idle_timeout
        # （以前全组都写，空组/手动组带无意义字段）；关暂停写 86400 近似常测（核心无永不暂停值）
        if tags and policy in ("urltest", "fallback", "score", "loadbalance"):
            group_out.append(f"        idle_timeout: {hc['idle_timeout'] if hc['idle_pause'] else 86400}")
        # 亲和开关覆盖全部非空组（含 selector/loadbalance，以前这两类关不掉、全局开关静默不生效）；
        # beta.7 不认该字段，整段省略不陪葬
        if tags and beta8 is not False:
            group_out.append(f"        tcp_udp_affinity: {'true' if hc['tcp_udp_affinity'] else 'false'}")
        if exit_target:
            group_out.append(f"        exit: {_honk_q(exit_target)}")
        if final:
            group_out.append(f"        final: {final}")
        group_out.append("    }")

    # 🚀 节点选择策略（面板可选）：手动选节点 / 最低延迟 / 故障转移 / 负载均衡；
    # 选地区竞技时 scope=地区组名，proxy 只含该地区节点并按 urltest 选最低延迟
    gp = hc["group_policies"]
    scope_tags = region_name_tags.get(hc["proxy_scope"]) if hc["proxy_scope"] else None
    # 明确选了地区范围就只用该地区节点：该地区暂时没节点时生成空组（final direct），
    # 不膨胀成全部节点（与 HonkLoom 显式范围空匹配一致）；没选范围才用全部。
    # 范围无法识别（旧数据/手改 data.json）同样按空范围 + 警告，以前静默扩大成全部节点
    if hc["proxy_scope"] and scope_tags is None:
        scope_tags = []
        warn.append(f"{G_SEL} 的范围「{hc['proxy_scope']}」无法识别，已按空范围生成（流量直连），不会扩大成全部节点；请在节点页重新选择范围或清空")
    proxy_tags = scope_tags if scope_tags is not None else all_tags
    proxy_pol = hc["proxy_policy"] if nodes else "selector"
    if scope_tags is not None and not scope_tags and nodes and hc["proxy_scope"] in region_name_tags:
        warn.append(f"{G_SEL} 的范围「{hc['proxy_scope']}」当前没有节点，proxy 生成空组（流量直连），不会扩大成全部节点")
    for _gn_name in [hc["proxy_node"]] + list(hc["group_nodes"].values()):
        if _gn_name and _gn_name not in name_to_tag:
            warn.append(f"固定节点「{_gn_name}」已不存在（节点被删或改名），该组的固定选择已忽略")
    # group {} 先攒在 group_out，node {} 顺序排好后一起拼（见 fallback_wishes 说明）
    _exit_consumed = set()
    _group_names = (set(builtin_tags) | set(region_name_tags) | set(custom_tag_by_name)
                    | {t for t, _, _, _ in HONK_SERVICE_GROUPS} | set(_HONK_GROUP_TAGS)
                    | set(_HONK_REGION_CODES) | {"other", "streaming", "auto", "manual", "proxy"})

    def _exit_for(tag, *alt_keys):
        """组 exit 落地：group_exits 存节点名，生成时解析成节点 tag。
        节点没了/误填组名则警告并忽略；alt_keys 供自定义组按组名存 exit 时也能命中"""
        name = ""
        for k in (tag,) + alt_keys:
            _exit_consumed.add(k)
            if not name:
                name = hc["group_exits"].get(k, "")
        name = _honk_clean_name(name)
        if not name:
            return ""
        t = name_to_tag.get(name, "")
        if t:
            return t
        if name in _group_names:
            warn.append(f"组 {tag} 的 exit 填的是组名「{name}」：exit 只能填节点名，已忽略 exit（直连选中节点出去）")
        else:
            warn.append(f"组 {tag} 的 exit 落地节点「{name}」已不存在，已忽略 exit（直连选中节点出去）")
        return ""
    _group("proxy", proxy_pol, proxy_tags, tolerance=auto_tol, exit_target=_exit_for("proxy"),
           default=name_to_tag.get(hc["proxy_node"], ""),
           comment=G_SEL + f"（policy: {proxy_pol}" + (f"，范围 {hc['proxy_scope']}" if scope_tags is not None else "") + "）")
    if nodes:
        _group("auto", gp.get("auto", "urltest"), all_tags, tolerance=auto_tol, comment=G_AUTO, exit_target=_exit_for("auto"),
               default=name_to_tag.get(hc["group_nodes"].get("auto", ""), ""))
        _group("manual", "selector", all_tags, tolerance=auto_tol, comment=G_MANUAL,  # 手动选择恒 selector，不认存量 group_policies.manual
               default=name_to_tag.get(hc["group_nodes"].get("manual", ""), ""), exit_target=_exit_for("manual"))
        for code in emit_regions:
            rname = dict(zip(_HONK_REGION_CODES, [r[0] for r in REGIONS])).get(code, G_OTHER)
            rtags = list(region_tags[code] if code != "other" else other_tags)
            _group(code, gp.get(code, "urltest"), rtags, tolerance=auto_tol, comment=rname, exit_target=_exit_for(code),
                   default=name_to_tag.get(hc["group_nodes"].get(code, ""), ""))
        # 服务组独立成组：策略/固定节点各组单独保存（group_policies/group_nodes）；
        # 旧版 streaming 策略作为 YouTube/Netflix 的默认，迁移不丢用户选择。
        # 手动固定节点不在成员范围（如地区外节点）时把该节点补进 filter，保证选了真生效
        gn = hc["group_nodes"]
        for tag, name, kind, desc in HONK_SERVICE_GROUPS:
            tags = list(media_tags if kind == "media" else ai_tags if kind == "ai" else all_tags)
            inherited = not gp.get(tag) and tag in ("youtube", "netflix") and bool(gp.get("streaming"))
            pol = gp.get(tag) or (gp.get("streaming") if tag in ("youtube", "netflix") else None) or "urltest"
            if pol == "loadbalance" and tag in IP_STICKY_GROUPS:
                # honk 的 loadbalance 只有轮询（round_robin），没有 mihomo 的一致性哈希 / 粘性会话：
                # 同一次下载的各条连接从不同节点出去，出口 IP 不停变，谷歌商店下载到 99% 卡住
                # （下载与校验地址绑定出口 IP），YouTube/Netflix 视频流、Telegram 长连接、AI 风控同理。
                # 这几组按最低延迟生成（v9.3.4，netflix/telegram v10.2.8 补齐）；final 保留轮询只警告
                warn.append(f"{name} 选了负载均衡" + ("（继承自 streaming 策略）" if inherited else "")
                            + "：honk 只有轮询、没有粘性会话，换出口 IP 会让下载卡住、视频流/长连接出错，"
                            "已按最低延迟（urltest）生成")
                pol = "urltest"
            node_tag = name_to_tag.get(gn.get(tag, ""), "")
            _group(tag, pol, tags, tolerance=auto_tol, default=node_tag, final=_svc_final(tag), exit_target=_exit_for(tag),
                   comment=f"{name}（{desc}；policy: {pol}）")
        # streaming 组只要有节点就生成（media 关时也保留）：规则/手动选择引用「🎬 其他流媒体」时有组可指，
        # 不因 media 开关消失而回退 proxy；media 场景规则本身仍只在 media 开时生成
        _spol = gp.get("streaming", "urltest")
        if _spol == "loadbalance":  # streaming 同属出口 IP 敏感组（Disney/Spotify 会话绑定），降级 urltest
            warn.append("🎬 其他流媒体选了负载均衡：honk 只有轮询、没有粘性会话，换出口 IP 会让视频流出错，"
                        "已按最低延迟（urltest）生成")
            _spol = "urltest"
        _group("streaming", _spol, media_tags, tolerance=auto_tol, final="block", exit_target=_exit_for("streaming"),
               default=name_to_tag.get(gn.get("streaming", ""), ""),
               comment="🎬 其他流媒体（Disney / Spotify / Bahamut）")
        for _pname, _ptag in node_policy_tags.items():
            _ntag = name_to_tag[_pname]
            _group(_ptag, "selector", [_ntag], default=_ntag, final="block",
                   comment=f"单节点策略：{_pname}")
        for entry in emitted_customs:
            cg = entry["cg"]
            policy = {"select": "selector", "url-test": "urltest", "fallback": "fallback",
                      "load-balance": "loadbalance", "score": "score"}[cg["type"]]
            ctol = cg.get("tolerance")
            ctol = auto_tol if ctol is None else int(ctol)
            prio = policy == "fallback" and bool(cg.get("priority"))
            # 自定义组 interval/tolerance 存了不用要明示：honk 检查间隔只有全局值，容差只对 urltest 生效
            if cg.get("interval"):
                warn.append(f"自定义组「{cg['name']}」的测速间隔 {cg['interval']} 秒在 honk 里不生效"
                            f"（检查间隔只有全局值 {hc['check_interval']} 秒），已忽略该组间隔")
            if policy != "urltest" and cg.get("tolerance") is not None:
                warn.append(f"自定义组「{cg['name']}」的容差在 {policy} 策略下不生效（容差只对最低延迟 urltest 生效），已忽略")
            _group(entry["tag"], policy, entry["tags"], tolerance=ctol,
                   final=entry["marker"] or "direct", ordered=prio,
                   exit_target=_exit_for(entry["tag"], cg["name"]),
                   comment=cg["name"] + ("（主备优先：按成员顺序）" if prio else ""))
    # exit 静默丢弃兜底：给未生成组（地区无节点/地区组关/无可用节点/未知组）存的 exit 必须明示
    for _k, _v in hc["group_exits"].items():
        if _k not in _exit_consumed:
            warn.append(f"组 {_k} 当前未生成（无该组节点、地区组已关或组名无法识别），"
                        f"其 exit 落地「{_v}」已忽略；该组恢复生成后自动生效")
    if fallback_wishes:
        _ranked = list(pri_order)
        for _ftag, _ftags in fallback_wishes:
            _seq = [t for t in _ranked if t in _ftags]
            _want = [t for t in _ftags if t in _ranked]
            if _seq != _want:
                warn.append(f"fallback 组 {_ftag} 的成员顺序与其他 fallback/主备优先组冲突，honk 节点顺序只有一份，"
                            "按先生成的组排，该组主用可能不是最快节点")
            _ranked += [t for t in _ftags if t not in _ranked]
        _frank = {t: i for i, t in enumerate(_ranked)}
        nodes = sorted(nodes, key=lambda n: _frank.get(n["tag"], len(_frank)))
    if nodes:
        out.append("node {")
        for n in nodes:
            if n["tag"] != n["name"]:
                out.append(f"    # {_honk_comment(n['name'])}")
            if n.get("chain"):
                out.append(f"    {_honk_q(n['tag'])}: " + " -> ".join(_honk_q(h) for h in n["chain"]))
            else:
                out.append(f"    {_honk_q(n['tag'])}: {_honk_q(n['uri'])}")
        out.append("}")
        out.append("")
    out.append("group {")
    out += group_out
    out.append("}")
    out.append("")

    # 国外 DNS 上游走的组：honk 的 loadbalance 是逐连接轮询（groups.md），DoH 每条连接换节点、失败节点要等
    # 健康检查判死才剔除，节点一卡全局解析跟着卡（同 mihomo/sing-box 版「DNS 走负载均衡组全局卡顿」）。
    # 🚀 节点选择是负载均衡时改走 auto（最低延迟，tolerance 防抖）；auto 也是负载均衡就找一个非负载均衡的地区组
    dns_group = "direct"
    if nodes and not proxy_tags:
        # proxy 是空组（范围无节点/范围无法识别）：国外 DNS 上游走空组会塌缩直连泄漏解析。
        # 改走 auto/地区组（有真实成员），流量规则指向 proxy 仍按空组 final 直连不变
        _cands = ["auto"] + list(emit_regions)
        _pols = {"auto": gp.get("auto", "urltest"), **{c: gp.get(c, "urltest") for c in emit_regions}}
        dns_group = next((c for c in _cands if _pols.get(c) != "loadbalance"), "auto")
        warn.append(f"{G_SEL}（proxy）当前是空组：国外 DNS 上游改走 {dns_group} 组，"
                    "避免解析经空组塌缩直连泄漏；proxy 流量仍按空组直连")
    elif nodes:
        dns_group = "proxy"
        if proxy_pol == "loadbalance":
            cands = ["auto"] + list(emit_regions)
            pols = {"auto": gp.get("auto", "urltest"), **{c: gp.get(c, "urltest") for c in emit_regions}}
            dns_group = next((c for c in cands if pols.get(c) != "loadbalance"), "proxy")
            if dns_group != "proxy":
                warn.append(f"{G_SEL} 是负载均衡（逐连接轮询）：国外 DNS 上游改走 {dns_group} 组，避免解析随节点轮换卡顿")
            else:
                warn.append(f"{G_SEL} 与其他组都是负载均衡：国外 DNS 上游只能走负载均衡组，解析可能随节点轮换变慢")
    # dns {}
    if isinstance(d.get("dns"), dict) and d["dns"].get("hosts"):
        warn.append("honk 不支持 DNS hosts 静态记录，面板里填的 hosts 已忽略（局域网主机名走本地上游解析）")
    cn_dns = _honk_dns_upstream(d, "direct", "https://223.5.5.5/dns-query")
    os_dns = _honk_dns_upstream(d, "proxy", "https://8.8.8.8/dns-query")
    if hc.get("dns_remote_mode") == "udp" and os_dns.startswith("https://"):
        # 国外上游 UDP 模式：DoH 经代理要多一轮 TLS 握手，UDP 一次往返更快；
        # 前提是节点支持 UDP 转发，不支持时国外解析会失败，设置页已说明，默认仍 DoH 求稳
        _u = urlsplit(os_dns)
        host = _u.hostname or "8.8.8.8"
        if ":" in host:  # IPv6 主机名要方括号
            host = f"[{host}]"
        os_dns = f"udp://{host}:{_u.port or 53}"  # 保留原 DoH 端口，不再一律改 53
    # 不写 client_subnet: auto：ECS 会把家里真实网段发给国外上游（隐私），
    # 还可能让国外 DNS 按国内位置返回 CDN 答案，抵消国外 DNS 分流；国内上游
    # 直连查询本身就是国内源 IP，不需要 ECS 也能拿到国内 CDN 节点
    out += ["dns {"]
    if hc.get("dns_cache", True):
        # honk DNS 乐观缓存（真二进制核对字段）：过期先回旧答案、后台刷新，
        # 重复打开站点不再等国外上游经代理查询（实测 0.28s）；TTL 为乐观缓存时长（秒，整数）
        out += ["    optimistic_cache: true",
                f"    optimistic_cache_ttl: {int(hc.get('dns_cache_ttl', 600))}",
                "    optimistic_stale_reply_ttl: 30",
                f"    max_cache_size: {4096 if small else 16384}"]
    out += [
            "    upstream {",
            f"        default: {_honk_q(cn_dns)} -> direct",
            f"        remote: {_honk_q(os_dns)} -> {dns_group}",
            f"        local: {_honk_q(_honk_local_dns())} -> direct",
            "    }",
            "    routing {",
            "        request {"]
    # 局域网私有域名最先走本地上游（含 AAAA）：排后面会被国内/国外/广告规则先命中，
    # router.lan / nas.local 这类名字送去公网 DNS 必然解析失败
    out.append("            qname(geosite: private) -> local")
    if not d.get("ipv6"):
        # 面板 IPv6 关闭时拒非局域网 AAAA：否则客户端拿 AAAA 走主路由 IPv6 绕开旁路由 / 卡 IPv6
        out.append("            qtype(aaaa) -> reject")
    # 场景出口/追加域名（DNS 与 routing 共用同一套解析，_target 只 warn 一次）
    targets = hc["scenario_targets"]
    extra = hc["scenario_extra"]
    svc_meta = {"svc:" + n: (lab, geos) for n, lab, geos in HONK_SERVICE_SETS}
    _group_name_tags = honk_group_tags(d)
    _target_warn = set()

    def _target(key, default, t=None, label=None):
        t = targets.get(key) if t is None else t
        if not t:
            return default
        if t in group_tags or t in ("direct", "proxy", "block"):
            return t
        if t in node_policy_tags:
            return node_policy_tags[t]
        mapped = _group_name_tags.get(t)  # 前端/备份里写中文组名时映射到 tag，不误判不存在
        if mapped and (mapped in group_tags or mapped in ("direct", "proxy", "block")):
            return mapped
        if (key, t) not in _target_warn:
            _target_warn.add((key, t))
            label = label or dict((x["key"], x["label"]) for x in HONK_SCENARIOS).get(key, key)
            warn.append(f"「{label}」的出口组 {t} 已不存在，已改回默认")
        return default

    def _dns_up(tgt):
        return "default" if tgt == "direct" else "reject" if tgt == "block" else "remote"

    # 用户自定义规则在 DNS 层同样优先：否则自定义 DIRECT 的域名仍被广告 DNS reject / 国外 DNS 抢先。
    # DOMAIN/SUFFIX/KEYWORD/GEOSITE 都进 DNS（KEYWORD/GEOSITE 直连以前会被广告 DNS 先拒）；
    # PASS 跳过、MATCH 后面的自定义规则不再进 DNS（与 routing 终止语义一致）
    for raw in d.get("rules") or []:
        line = str(raw or "").strip()
        if not line or line.startswith("#"):
            continue
        match, policy, _flags = split_rule(line)
        rtype = match.split(",", 1)[0].strip().upper()
        if rtype == "MATCH":
            break
        if rtype not in ("DOMAIN", "DOMAIN-SUFFIX", "DOMAIN-KEYWORD", "GEOSITE") or "," not in match:
            continue
        value = match.split(",", 1)[1].strip()
        tgt = _policy_target(policy)
        if not tgt or tgt == "pass":
            continue
        up = _dns_up(tgt)
        if rtype in ("DOMAIN", "DOMAIN-SUFFIX"):
            dv = _honk_domain_arg(value)
            if dv:
                kind = "full" if rtype == "DOMAIN" else "suffix"
                out.append(f"            qname({kind}: {dv}) -> {up}")
        elif rtype == "DOMAIN-KEYWORD":
            kv = value.lower()
            if kv and re.fullmatch(r"[a-z0-9._\\-]+", kv):  # 与校验层同口径：中文 keyword 匹配不到 punycode
                out.append(f"            qname(keyword: {kv}) -> {up}")
        else:  # GEOSITE
            gv = value.lower()
            if re.fullmatch(r"[a-z0-9_.@!\\-]+", gv):
                out.append(f"            qname(geosite: {gv}) -> {up}")
    ab_sets = _honk_ab_sets(d) if ads_on else None  # 小列表内联（单列表上限 AB_INLINE_MAX，超限跳过并提示）
    _AB_EXI = _AB_EX = (set(), set())
    if ab_sets:
        # 白名单是「例外」不是出口：拦截规则带「不在白名单」否定条件，白名单域名继续按正常分流走。
        # 优先级不变：用户白名单 / @@important > $important > @@ > 黑名单与列表
        _AB_EXI, _AB_EX = _honk_ab_exempt(ab_sets)
        if ab_sets["lists_missing"]:
            warn.append("广告拦截列表还没下载到本地，未生效：" + "、".join(ab_sets["lists_missing"][:5])
                        + "（后台自动更新下载后生效）")
        if ab_sets["lists_skipped"]:
            warn.append("广告大列表已跳过（超过 %d 条不内联，控制 honk 内存与重载时间）：" % AB_INLINE_MAX
                        + "、".join("%s（%d 条）" % x for x in ab_sets["lists_skipped"][:5]))

    def _ads_dns_reject():
        if not (ab_sets and ads_dns_on):
            return
        for blk, ex in [(ab_sets["important"], _AB_EXI),
                        (_honk_ab_union(ab_sets["custom"], ab_sets["lists_all"]), _AB_EX)]:
            args = _honk_ab_args(blk)
            if not args:
                continue
            exa = _honk_ab_args(ex)
            cond = (" && !qname(" + ", ".join(exa) + ")") if exa else ""
            out.append("            qname(" + ", ".join(args) + ")" + cond + " -> reject")

    def _extra_dns(key, up):
        if extra.get(key):
            out.append("            qname(" + ", ".join(f"suffix: {x}" for x in extra[key]) + f") -> {up}")

    # 场景追加域名进 DNS，按场景拖动顺序生成（与 routing 主体顺序一致）：
    # china/steam→default、private→local、ads→reject、ai/media/服务集→随出口（direct→default、block→reject、其余 remote）
    _ads_dns_done = False
    if preset:
        for key in hc["scenario_order"]:
            if key in svc_meta:
                ss = hc["service_sets"][key[4:]]
                if ss["on"]:
                    _extra_dns(key, _dns_up(_target(key, "proxy", ss["target"], svc_meta[key][0])))
            elif key == "private" and sc["private"]:
                _extra_dns(key, "local")
            elif key == "ads":
                if ads_dns_on:
                    _extra_dns(key, "reject")
                _ads_dns_reject()
                _ads_dns_done = True
            elif key == "ai" and sc["ai"]:
                _extra_dns(key, _dns_up(_target("ai", "ai_service" if nodes else "proxy")))
            elif key == "media" and sc["media"]:
                _extra_dns(key, _dns_up(_target("media", "streaming" if nodes else "proxy")))
            elif key == "steam" and sc["steam"]:
                _extra_dns(key, "default")
            elif key == "china" and sc["china"]:
                _extra_dns(key, "default")
    if not _ads_dns_done:
        _ads_dns_reject()
    if preset and nodes:
        # 国外服务用国外 DNS 并排在 geosite:cn 前（geosite:cn 含 google-cn 等国内收录域名，
        # 走国内 DNS 解析出国内 IP 再直连被墙）。随场景/服务集开关与出口联动：
        # 关 ai/media/服务集后其 geosite 不再强制 remote；出口改 direct 时改走 default、block 时 reject。
        # bilibili/tiktok 是 cn 例外（国内部分直连），geosite 不进这条（追加域名仍按出口走）
        _up_args = {"reject": [], "default": [], "remote": []}
        _up_args["remote"] += ["geosite: google", "geosite: telegram"]
        if sc["ai"]:
            _up_args[_dns_up(_target("ai", "ai_service"))] += [
                "geosite: category-ai-!cn", "geosite: openai", "geosite: anthropic",
                "geosite: google-gemini", "suffix: chatgpt.com", "suffix: claude.ai",
                "suffix: claude.com", "suffix: gemini.google.com", "suffix: cursor.sh",
                "suffix: cursor.com"]
        if sc["media"]:
            _up_args[_dns_up(_target("media", "streaming"))] += [
                "geosite: youtube", "geosite: netflix", "geosite: disney",
                "geosite: spotify", "geosite: bahamut"]
        for _name, _lab, _geos in HONK_SERVICE_SETS:
            if _name in _SVC_CN_EXCEPT:
                continue
            _ss = hc["service_sets"][_name]
            if _ss["on"]:
                _up_args[_dns_up(_target("svc:" + _name, "proxy", _ss["target"], _lab))] += \\
                    [f"geosite: {g}" for g in _geos]
        _ms = hc["service_sets"]["microsoft"]
        if _ms["on"] and _target("svc:microsoft", "proxy", _ms["target"], "Microsoft") != "direct":
            # 微软国内 CDN 国内解析、直连，不白耗节点流量（排在 microsoft remote 前）
            out.append("            qname(geosite: microsoft@cn) -> default")
        for _up in ("reject", "default", "remote"):
            if _up_args[_up]:
                out.append("            qname(" + ", ".join(_up_args[_up]) + f") -> {_up}")
        # 视频 CDN 显式 DNS（不依赖广告开关、media 关时也 remote 防被 geosite:cn 抢去国内 DNS；
        # media 出口改 direct/block 时跟随改 default/reject）
        _cdn_up = _dns_up(_target("media", "streaming")) if sc["media"] else "remote"
        out.append("            qname(suffix: googlevideo.com, suffix: ytimg.com, "
                   f"suffix: nflxvideo.net, suffix: ttvnw.net) -> {_cdn_up}")
    _cn_args = [f"suffix: {x[2:]}" for x in CN_APP_DOMAINS]
    _china_dns = bool(preset and sc["china"])
    _steam_dns = bool(preset and sc["steam"])
    if _china_dns:
        # 国内 App 名单与 Steam 国内 CDN 用国内 DNS；关 china 后不再 cn→default，落 fallback remote
        for i in range(0, len(_cn_args), 2000):
            out.append("            qname(" + ", ".join(_cn_args[i:i + 2000]) + ") -> default")
        _steam_args = (["suffix: steamcontent.com"] if _steam_dns else []) + ["suffix: szbdyd.com"]
        out.append("            qname(" + ", ".join(_steam_args) + ") -> default")
        _cn_geo = ["geosite: apple-cn", "geosite: category-games@cn", "geosite: category-ai-cn"]
        if _steam_dns:
            _cn_geo.append("geosite: steam@cn")
        out.append("            qname(" + ", ".join(_cn_geo) + ") -> default")
        out.append("            qname(geosite: cn) -> default")
    elif _steam_dns:
        out.append("            qname(suffix: steamcontent.com, geosite: steam@cn) -> default")
    out += ["            fallback: remote",
            "        }",
            "        response {",
            "            upstream(remote) -> accept",
            "            qname(geosite: private) -> accept"]
    if _china_dns:
        # 国内名单用国内 DNS 解析出国外 IP 也直接接受，不落 fallback 国外重查
        _resp = (["suffix: steamcontent.com"] if _steam_dns else []) + \\
            ["suffix: szbdyd.com", "geosite: apple-cn", "geosite: category-games@cn",
             "geosite: category-ai-cn"] + (["geosite: steam@cn"] if _steam_dns else [])
        out.append("            qname(" + ", ".join(_resp) + ") -> accept")
        out.append("            ip(geoip: cn) -> accept")
        for i in range(0, len(_cn_args), 2000):
            out.append("            qname(" + ", ".join(_cn_args[i:i + 2000]) + ") -> accept")
    elif _steam_dns:
        out.append("            qname(suffix: steamcontent.com, geosite: steam@cn) -> accept")
    out += ["            fallback: remote",
            "        }",
            "    }",
            "}", ""]

    # routing {}
    out.append("routing {")
    out.append("    dip(224.0.0.0/3, 'ff00::/8') -> direct")
    out.append("    pname(honk-core) -> direct(must)")
    # 守卫（与 HonkLoom 对齐）：本机其他代理 / DNS / 内网穿透进程、BT 下载、DSCP 标记流量一律直连，
    # 避免代理套代理、BT 流量进节点、已标记分流的流量被二次分流
    out.append("    pname(honkloom, AdGuardHome, mosdns, mihomo, sing-box, clash, frpc, xray, v2ray) -> direct(must)")
    out.append("    pname(qbittorrent, transmission-da, aria2c) -> direct(must)")
    out.append("    dscp(4) -> direct(must)")
    out.append("    pname(dnsmasq) && l4proto(udp) && dport(53) -> direct(must)")
    out.append(f"    sport({PORT}, 22) -> direct(must)")
    out.append("    l4proto(udp) && dport(123) -> direct")
    out.append("    domain(connectivitycheck.gstatic.com, msftconnecttest.com) -> direct")

    def _domain_rules(domains, target, cond=""):
        args = _honk_ab_args(domains)
        if args:  # 一条规则一个 domain 谓词（每代上限 256）；大集合由 _honk_suffix_boundary 改写成正则分块
            out.append("    domain(" + ", ".join(args) + ")" + cond + f" -> {target}")
        return len(args)

    # 用户自定义规则（排在内置场景前，用户规则优先；守卫规则在它之前）
    # MATCH 终止语义：第一条 MATCH 作 fallback，其后的自定义规则一律忽略并提示（多条 MATCH 同理）；
    # PASS 跳过该规则继续匹配后续，不回退 proxy。内置场景仍排在 fallback 前（MATCH 不影子场景分流）
    match_target = None
    unknown_policies, unsupported_types, ruleset_names, bad_values = set(), set(), [], []
    pass_count = 0
    _flag_warn = {"no-resolve": 0, "src_bad": [], "geo_unknown": []}
    _rules = [str(r or "").strip() for r in d.get("rules") or []]
    for _ri, line in enumerate(_rules):
        if not line or line.startswith("#"):
            continue
        match, policy, _flags = split_rule(line)
        _flags = [f.lower() for f in _flags]
        rtype = match.split(",", 1)[0].strip().upper()
        if rtype == "MATCH":
            if len(line.split(",")) != 2:
                warn.append(f"MATCH 只能写 MATCH,策略，多余字段已忽略：{line}")
            tgt = _policy_target(policy)
            if tgt == "pass":
                pass_count += 1
                continue
            if tgt is None:
                unknown_policies.add(policy)
                tgt = "proxy"
            match_target = tgt
            _rest = [x for x in _rules[_ri + 1:] if x and not x.startswith("#")]
            if _rest:
                _multi = any(split_rule(x)[0].split(",", 1)[0].strip().upper() == "MATCH" for x in _rest)
                warn.append(f"MATCH 是终止规则：其后 {len(_rest)} 条自定义规则已忽略"
                            + ("（含多条 MATCH，只认第一条）" if _multi else "")
                            + "；内置场景仍优先于 MATCH 作 fallback")
            break
        if rtype in ("AND", "OR", "NOT") or "," not in match:
            unsupported_types.add(rtype or line[:20])
            continue
        if "no-resolve" in _flags:
            _flag_warn["no-resolve"] += 1  # honk 无此语义：生成后统一警告，不静默丢弃
        if "src" in _flags and rtype not in ("IP-CIDR", "IP-CIDR6", "GEOIP", "SRC-IP-CIDR"):
            _flag_warn["src_bad"].append(line)
        value = match.split(",", 1)[1].strip()
        target = _policy_target(policy)
        if target == "pass":
            pass_count += 1
            continue
        if target is None:
            unknown_policies.add(policy)
            target = "proxy"
        v = value.replace("'", "").replace("(", "").replace(")", "").replace("{", "").replace("}", "").strip()
        if not v:
            bad_values.append(line)
            continue
        if rtype in ("DOMAIN", "DOMAIN-SUFFIX"):
            dv = _honk_domain_arg(v)
            if not dv:  # 以前原样写进配置：带空格等的值规则永远不生效，个别字符还会让整份配置校验失败
                bad_values.append(line)
                continue
            out.append(f"    domain({'full' if rtype == 'DOMAIN' else 'suffix'}: {dv}) -> {target}")
        elif rtype == "DOMAIN-KEYWORD":
            kv = v.lower()
            if not re.fullmatch(r"[a-z0-9._\\-]+", kv):  # 与校验层同口径：中文 keyword 匹配不到 punycode/SNI
                bad_values.append(line)
                continue
            out.append(f"    domain(keyword: {kv}) -> {target}")
        elif rtype in ("GEOSITE", "GEOIP"):
            gv = v.lower()
            if rtype == "GEOIP" and gv == "lan":
                gv = "private"  # mihomo 的 GEOIP,LAN 在 honk / v2ray geoip 里叫 private
            if not re.fullmatch(r"[a-z0-9_.@!\\-]+", gv):
                bad_values.append(line)
                continue
            if rtype == "GEOSITE" and gv not in KNOWN_GEOSITE and not gv.startswith(("category-", "geolocation-")):
                _flag_warn["geo_unknown"].append(line)
            if rtype == "GEOIP" and "src" in _flags:
                out.append(f"    sip(geoip: {gv}) -> {target}")  # src = 按源 IP 的 geoip 匹配
            else:
                out.append(f"    {'domain(geosite' if rtype == 'GEOSITE' else 'dip(geoip'}: {gv}) -> {target}")
        elif rtype in ("IP-CIDR", "IP-CIDR6", "SRC-IP-CIDR"):
            _bm = re.fullmatch(r"\\[([0-9a-fA-F:]+)\\](/\\d{1,3})?", v)  # 方括号 IPv6 与校验层同口径
            try:
                net = str(ipaddress.ip_network((_bm.group(1) + (_bm.group(2) or "")) if _bm else v, strict=False))
            except ValueError:
                bad_values.append(line)
                continue
            # src 标志 = 源 IP 匹配 sip()（以前静默丢弃、生成 dip() 目的 IP，语义反转）
            fn = "sip" if rtype == "SRC-IP-CIDR" or "src" in _flags else "dip"
            out.append(f"    {fn}({_honk_q(net) if ':' in net else net}) -> {target}")
        elif rtype == "DST-PORT":
            segs = [x.strip() for x in v.split(",") if x.strip()]
            ok = bool(segs) and all(re.fullmatch(r"\\d+(?:-\\d+)?", x) and
                                    all(1 <= int(y) <= 65535 for y in x.split("-")) and
                                    (len(x.split("-")) == 1 or int(x.split("-")[0]) <= int(x.split("-")[1]))
                                    for x in segs)
            if not ok:  # DST-PORT,80,443 无策略时 policy=443 会落到这里报错，不再静默改义成 dport(80)->proxy
                bad_values.append(line)
                continue
            out.append(f"    dport({', '.join(segs)}) -> {target}")
        elif rtype == "PROCESS-NAME":
            if not re.fullmatch(r"[A-Za-z0-9_.\\-]+", v):
                bad_values.append(line)
                continue
            out.append(f"    pname({v}) -> {target}")
        elif rtype == "RULE-SET":
            ruleset_names.append(v)
        else:
            unsupported_types.add(rtype)
    if _flag_warn["no-resolve"]:
        warn.append(f"{_flag_warn['no-resolve']} 条规则带 no-resolve：honk 不支持该参数、已忽略"
                    "（IP 规则仍按已解析 IP 匹配，不保证不触发解析）")
    if _flag_warn["src_bad"]:
        warn.append("src 参数只对 IP-CIDR/IP-CIDR6/GEOIP 有意义，以下规则的 src 已忽略："
                    + "、".join(_flag_warn["src_bad"][:5]))
    if _flag_warn["geo_unknown"]:
        warn.append("以下 GEOSITE 类别面板无法确认存在（拼写错误时核心校验会失败）："
                    + "、".join(_flag_warn["geo_unknown"][:5]))
    if pass_count:
        warn.append(f"{pass_count} 条 PASS 规则已跳过（继续匹配后续规则，不改变出口）")
    if ruleset_names:
        warn.append("honk 不支持规则集（RULE-SET），已跳过：" + "、".join(ruleset_names[:6])
                    + ("…" if len(ruleset_names) > 6 else ""))
    if unsupported_types:
        warn.append("honk 不支持的自定义规则类型已跳过：" + "、".join(sorted(unsupported_types)[:8]))
    if bad_values:
        warn.append("自定义规则的值不合法，honk 里已跳过：" + "、".join(bad_values[:5]) + ("…" if len(bad_values) > 5 else ""))
    if unknown_policies:
        warn.append("自定义规则里有 honk 认不出的策略，已回退 proxy：" + "、".join(sorted(unknown_policies)[:8]))

    def _v6_block():
        if not d.get("ipv6"):
            # IPv6 关时字面 IPv6 地址直接拦；private 开时排在 private 主体后，局域网 v6 先直连
            out.append("    dip('::/0') -> block")

    if not (preset and sc["private"]):
        _v6_block()
    if isinstance(d.get("dns"), dict) and d["dns"].get("block_bypass"):
        # 阻止客户端绕过 DNS：DoT/DoQ(853) 与常见公共 DoH 域名/IP 直接拦，
        # 浏览器/手机「安全 DNS、私人 DNS」不能绕开广告拦截与 DNS 分流。
        # honk-core 自身 pname 直连在最前，上游 DoH 不受影响
        out.append("    dport(853) -> block")
        _doh = [x[2:] for x in DOH_DOMAINS]
        out.append("    domain(" + ", ".join(f"suffix: {x}" for x in _doh) + ") -> block")
        _ips = ", ".join(f"'{x}'" if ":" in x else x for x in DOH_IPS)
        out.append(f"    dip({_ips}) && dport(53, 443, 853) -> block")

    def _ads_routing():
        # 广告主体（在场景 ads 的拖动位置生成）：国内视频 CDN 直连 + 拦截规则。
        # 国外视频 CDN 出口归 media 场景管（见 media 分支），这里只靠白名单例外不被拦。
        # 限定国内范围不能写 && domain(geosite: cn)：多个正向 domain() 合并成「或」，
        # 用否定条件「不在海外域名列表」表示国内（v9.4.11）
        video_allow = {x for x in (_honk_domain_arg(v) for v in AB_VIDEO_ALLOW) if x}
        foreign = {"googlevideo.com", "ytimg.com", "nflxvideo.net", "mushroomtrack.com",
                   "ttvnw.net", "vimeocdn.com"}
        _domain_rules((video_allow - foreign, set()), "direct")
        exi_a, ex_a = _honk_ab_args(_AB_EXI), _honk_ab_args(_AB_EX)
        # scoped 豁免 = 全局豁免 + 本范围 @@；scoped $important 豁免 = 全局 @@important + 本范围 @@important。
        # scoped @@ 不再进全局豁免（以前限定范围列表的例外能放行不限范围的拦截）
        _ex_cn = _honk_ab_args(_honk_ab_union(_AB_EX, ab_sets["allow_cn"], ab_sets["allow_imp_cn"]))
        _exi_cn = _honk_ab_args(_honk_ab_union(_AB_EXI, ab_sets["allow_imp_cn"]))
        _ex_px = _honk_ab_args(_honk_ab_union(_AB_EX, ab_sets["allow_proxy"], ab_sets["allow_imp_proxy"]))
        _exi_px = _honk_ab_args(_honk_ab_union(_AB_EXI, ab_sets["allow_imp_proxy"]))
        for blk, exa, extra_cond in (
                (ab_sets["important"], exi_a, ""),
                (_honk_ab_union(ab_sets["custom"], ab_sets["lists_all"]), ex_a, ""),
                (ab_sets["important_cn"], _exi_cn, " && !domain(geosite: geolocation-!cn)"),
                (_honk_ab_union(ab_sets["custom_cn"], ab_sets["lists_cn"]), _ex_cn, " && !domain(geosite: geolocation-!cn)"),
                (ab_sets["important_proxy"], _exi_px, " && !domain(geosite: cn)"),
                (_honk_ab_union(ab_sets["custom_proxy"], ab_sets["lists_proxy"]), _ex_px, " && !domain(geosite: cn)")):
            args = _honk_ab_args(blk)
            if args:
                cond = (" && !domain(" + ", ".join(exa) + ")" if exa else "") + extra_cond
                out.append("    domain(" + ", ".join(args) + ")" + cond + " -> block")

    # 场景规则按拖动顺序生成（private/ads 主体也跟随顺序，关掉即不生成主体）；
    # 阻断 QUIC 不依赖预设开关；Google/Telegram 固定排在国内直连前（谷歌国内 IP 在 geoip:cn 里）
    def _extra(key, target):
        if extra.get(key):
            out.append("    domain(" + ", ".join(f"suffix: {x}" for x in extra[key]) + f") -> {target}")

    svc_done = False
    if not preset:
        # 预设关也保留局域网直连（安全项）：LAN 流量不能进代理组
        out.append("    domain(geosite: private) -> direct")
        out.append("    dip(geoip: private) && !dport(53) -> direct(must)")

    def _svc():
        out.append(f"    domain(geosite: google) -> {'google' if nodes else 'proxy'}")
        out.append(f"    domain(geosite: telegram) -> {'telegram' if nodes else 'proxy'}")
        out.append(f"    dip(geoip: telegram) -> {'telegram' if nodes else 'proxy'}")  # Telegram 客户端直接连 IP，不带域名

    for key in hc["scenario_order"]:
        if key in svc_meta:
            ss = hc["service_sets"][key[4:]]
            if not (preset and ss["on"]):
                continue
            lab, geos = svc_meta[key]
            t = _target(key, "proxy", ss["target"], lab)
            # 国外服务无条件走代理：带 !geosite:cn 时被 cn 收录的国外域名落国内直连被墙。
            # 例外 bilibili/tiktok 保留 !cn，国内部分直连
            cond = " && !domain(geosite: cn)" if t != "direct" and key[4:] in _SVC_CN_EXCEPT else ""
            if key == "svc:microsoft" and t != "direct":
                out.append("    domain(geosite: microsoft@cn) -> direct")
            out.append("    domain(" + ", ".join(f"geosite: {g}" for g in geos) + f"){cond} -> {t}")
            _extra(key, t)
            continue
        if key == "quic":
            if sc["quic"]:
                out.append("    l4proto(udp) && dport(443) && !dip(geoip: cn) -> block")
            continue
        if key == "media" and preset and not sc["media"]:
            # media 关：视频 CDN 不跟 youtube/netflix/streaming 组，但也不能被 geosite:cn 抢去直连，
            # 在 media 的位置显式走 proxy（无节点时 direct）；youtube 等 geosite 本身落 fallback
            _cdn_t = "proxy" if nodes else "direct"
            out.append("    domain(suffix: googlevideo.com, suffix: ytimg.com, suffix: nflxvideo.net, "
                       f"suffix: ttvnw.net, suffix: mushroomtrack.com, suffix: vimeocdn.com) -> {_cdn_t}")
            continue
        if not (preset and sc[key]):
            continue
        if key == "private":
            out.append("    domain(geosite: private) -> direct")
            out.append("    dip(geoip: private) && !dport(53) -> direct(must)")
            _extra(key, "direct")
            _v6_block()
        elif key == "ads":
            if ads_on:  # 广告页总开关关时主体与追加域名都不生成
                _extra(key, "block")
                _ads_routing()
        elif key == "ai":
            t = _target("ai", "ai_service" if nodes else "proxy")
            out.append("    domain(geosite: openai, suffix: chatgpt.com, geosite: anthropic, suffix: claude.ai, "
                       "suffix: claude.com, geosite: google-gemini, suffix: gemini.google.com, suffix: cursor.sh, "
                       f"suffix: cursor.com, geosite: category-ai-!cn) -> {t}")
            _extra(key, t)
        elif key == "media":
            t = _target("media", "")
            # 视频 CDN 跟随 media 开关与 scenario_targets.media：改出口时 googlevideo/ytimg/
            # nflxvideo/ttvnw 与对应服务同出口；显式带 suffix 且无 !geosite:cn，不被国内直连影子
            out.append(f"    domain(geosite: youtube, suffix: googlevideo.com, suffix: ytimg.com) "
                       f"-> {t or ('youtube' if nodes else 'proxy')}")
            out.append(f"    domain(geosite: netflix, suffix: nflxvideo.net) "
                       f"-> {t or ('netflix' if nodes else 'proxy')}")
            out.append("    domain(geosite: disney, geosite: spotify, geosite: bahamut, "
                       "suffix: ttvnw.net, suffix: mushroomtrack.com, suffix: vimeocdn.com) -> "
                       f"{t or ('streaming' if nodes else 'proxy')}")
            _extra(key, t or ("streaming" if nodes else "proxy"))
        elif key == "steam":
            out.append("    domain(geosite: steam@cn, suffix: steamcontent.com) -> direct")
            _extra(key, "direct")
        elif key == "china":
            if not svc_done:
                _svc()
                svc_done = True
            _extra(key, "direct")  # 追加的国内域名排在 geoip:cn 前，按域名直连
            _domain_rules(({x[2:] for x in CN_APP_DOMAINS}, set()), "direct")
            out.append("    dip(geoip: cn) && !dport(53) -> direct(must)")
            out.append("    domain(geosite: cn, geosite: apple-cn, geosite: category-games@cn, "
                       "geosite: category-ai-cn) -> direct")
    if preset and not svc_done:
        _svc()
    out.append(f"    fallback: {match_target or ('final' if nodes else 'direct')}")
    out.append("}")
    return _honk_suffix_boundary("\\n".join(out) + "\\n"), warn


def honk_group_options(text):
    """生成配置里实际存在的组（场景出口下拉用）：[[tag, 说明], ...]，加上 direct"""
    out, comment, inside = [], "", False
    for line in text.splitlines():
        if line == "group {":
            inside = True
            continue
        if inside and line == "}":
            break
        if not inside:
            continue
        m = re.fullmatch(r"    # (.*)", line)
        if m:
            comment = m.group(1)
            continue
        m = re.fullmatch(r"    ([A-Za-z0-9_\\-]+) \\{", line)
        if m:
            out.append([m.group(1), re.sub(r"（.*", "", comment).strip() or m.group(1)])
            comment = ""
    return out + [["direct", "直连"]]


def write_honk_config(d, path=None):
    """生成并写入 config.dae（0600，目录不存在先建），返回路径。
    deadman 已回滚过的同一份坏配置不在此重复写入：重启核心前按 data.json 重新
    生成（core_prep/--gen）时若生成结果正是被回滚的坏配置，保留回滚后的
    config.dae，避免刚回滚就被重启流程应用回来抖动；手动保存走 core 的
    替换路径不受此限，应用确认连通后抑制自动解除"""
    path = path or HONK_CONF
    text, _ = build_honk(d)
    if honk_config_suppressed(text) and os.path.isfile(path) \\
            and _hash_file(path) != _hash_bytes(text.encode()):
        print(time.strftime("%F %T"),
              "[honk] 生成结果是已自动回滚的坏配置，保留回滚后的 config.dae 不重复应用", flush=True)
        return path
    _atomic_write_bytes(path, text.encode())
    return path


def honk_version(binp=None):
    """跑 honk-core -v 解析版本号（如 v0.1.0-beta.7），失败返回空串"""
    binp = binp or HONK_BIN
    if not os.path.isfile(binp):
        return ""
    try:
        r = subprocess.run([binp, "-v"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return ""
    m = re.search(r"v\\d+\\.\\d+\\.\\d+(?:-[0-9A-Za-z.\\-]+)?", (r.stdout or "") + (r.stderr or ""))
    return m.group(0) if m and r.returncode == 0 else ""


def _honk_free_port():
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]
    finally:
        s.close()


def check_honk_config(path, binp=None):
    """用 honk-core --mock-ebpf 启动校验配置（beta.7 没有 validate 子命令）。
    临时副本里把 Clash API 端口、tproxy_port 换成随机高端口、data_dir 换临时目录，
    避免和运行中的核心抢端口 / 抢状态库。返回 (ok, err)"""
    binp = binp or HONK_BIN
    if not os.path.isfile(binp):
        return False, f"honk-core 未安装（{binp} 不存在），请先在「内核更新」里下载"
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except OSError as e:
        return False, f"读不到 honk 配置 {path}：{e}"
    import tempfile
    tmpdir = tempfile.mkdtemp(prefix="honk-check-")
    try:
        text = re.sub(r"(external_controller:\\s*')[^']*(')",
                      lambda m: f"{m.group(1)}127.0.0.1:{_honk_free_port()}{m.group(2)}", text)
        text = re.sub(r"(native_api\\s*\\{[^}]*?listen:\\s*')[^']*(')",  # 原生 API 端口同样换掉，不和运行中的核心抢
                      lambda m: f"{m.group(1)}127.0.0.1:{_honk_free_port()}{m.group(2)}", text, flags=re.S)
        if re.search(r"^\\s*tproxy_port:", text, re.M):
            text = re.sub(r"^(\\s*tproxy_port:)\\s*\\d+", lambda m: f"{m.group(1)} {_honk_free_port()}", text, flags=re.M)
        elif re.search(r"^global\\s*\\{", text, re.M):
            text = re.sub(r"^global\\s*\\{", "global {\\n    tproxy_port: %d" % _honk_free_port(), text, count=1, flags=re.M)
        else:
            text = "global {\\n    tproxy_port: %d\\n}\\n" % _honk_free_port() + text
        if re.search(r"^\\s*data_dir:", text, re.M):
            text = re.sub(r"^(\\s*data_dir:)\\s*'[^']*'", lambda m: f"{m.group(1)} '{tmpdir}'", text, flags=re.M)
        cfg = os.path.join(tmpdir, "config.dae")
        with open(cfg, "w", encoding="utf-8") as f:
            f.write(text)
        env = dict(os.environ)
        if os.path.isdir(HONK_GEO_DIR):
            env["DAE_LOCATION_ASSET"] = HONK_GEO_DIR
        log_path = os.path.join(tmpdir, "check.log")
        with open(log_path, "wb") as logf:
            proc = subprocess.Popen([binp, "--mock-ebpf", "-c", cfg], stdout=logf, stderr=subprocess.STDOUT, env=env)
            deadline, running_since = time.time() + 20, None
            try:
                while time.time() < deadline:
                    if proc.poll() is not None:
                        break
                    try:
                        with open(log_path, encoding="utf-8", errors="ignore") as f:
                            seen = f.read()
                    except OSError:
                        seen = ""
                    if "fatal error" in seen or "Error:" in seen or "Error code=" in seen:
                        break
                    if "honk-core is running" in seen:
                        # 地址占用类 fatal 紧跟在 running 之后出现（实测约 2ms），多等 1 秒确认还活着
                        running_since = running_since or time.time()
                        if time.time() - running_since >= 1:
                            return True, ""
                    time.sleep(0.2)
                else:
                    if proc.poll() is None:
                        return True, ""  # 20 秒还没退出也没有 fatal：大 GEO 数据加载慢，按通过处理
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=5)
                    except subprocess.SubprocessError:
                        proc.kill()
        with open(log_path, encoding="utf-8", errors="ignore") as f:
            out = f.read()
        if "honk-core is running" in out and "fatal error" not in out and "Error:" not in out and "Error code=" not in out and proc.returncode in (0, -15, None):
            return True, ""
        errs = [ln.strip() for ln in out.splitlines() if "fatal error" in ln or "Error:" in ln or "Error code=" in ln]
        if not errs:
            errs = [ln.strip() for ln in out.splitlines() if ln.strip()][-5:]
        return False, ("；".join(errs) or f"honk-core 校验启动失败（退出码 {proc.returncode}）")[:500]
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def _honk_open_url(url, gh, timeout=60, only_prefix=None):
    """复用 core_update.open_url（自定义加速 → 加速镜像轮换 → 代理 → 直连）；honk 排在 core_update 之前，只能延迟 import"""
    try:
        from .core_update import open_url
        return open_url(url, gh, timeout=timeout, only_prefix=only_prefix)
    except ImportError:
        u = (gh.rstrip("/") + "/" + url) if gh else url
        return urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "Shunt"}), timeout=timeout)


def honk_remote_version(gh=""):
    """daeuniverse/honk 最新 v* 版（跳过 debug* / 草稿），如 v0.1.0-beta.7；失败抛 IOError"""
    errs = []
    try:
        from .core_update import gh_get
        rel = gh_get(f"https://api.github.com/repos/{HONK_REPO}/releases?per_page=20",
                     opener=lambda u, g, timeout=15, headers=None: _honk_open_url(u, gh, timeout=timeout))
        for x in rel if isinstance(rel, list) else []:
            tag = str((x or {}).get("tag_name") or "")
            if tag.startswith("v") and not x.get("draft"):
                return tag
        errs.append("GitHub API 里没有 v* 版本")
    except Exception as e:
        errs.append(str(e)[:160])
    try:
        from .core_update import gh_atom_tags
        tags = gh_atom_tags(f"https://github.com/{HONK_REPO}/releases",
                            opener=lambda u, g, timeout=15, headers=None: _honk_open_url(u, gh, timeout=timeout))
        for tag in tags:
            if tag.startswith("v"):
                return tag
        errs.append("发布页里没有 v* 版本")
    except Exception as e:
        errs.append(str(e)[:160])
    raise IOError("获取 honk-core 最新版本失败：" + "；".join(errs))


def _honk_download(url, gh, limit, progress=None, lo=0, hi=100, digest="", direct_first=False):
    """下载并（可选）校验 SHA256：某个加速镜像下错包/不完整时自动换下一个源重试。
    direct_first 时先直连（SHA256SUMS 校验清单优先来自 GitHub 本身，直连不通才走镜像）"""
    from .core_update import gh_order
    order = gh_order(gh, direct_first=direct_first)
    errs = []
    for pre in order:
        try:
            data = _honk_download_once(url, gh, limit, progress, lo, hi, only_prefix=pre)
        except Exception as e:
            errs.append(f"{pre or '直连'}: {str(e)[:120]}")
            continue
        if digest and hashlib.sha256(data).hexdigest() != digest:
            errs.append(f"{pre or '直连'}: SHA256 不一致")
            continue
        return data
    raise IOError("下载失败（按当前下载方式试过所有线路）：" + "；".join(errs))


def _honk_download_once(url, gh, limit, progress=None, lo=0, hi=100, only_prefix=None):
    with _honk_open_url(url, gh, timeout=120, only_prefix=only_prefix) as r:
        total = int(r.headers.get("Content-Length") or 0)
        buf, n = io.BytesIO(), 0
        while True:
            chunk = r.read(1 << 16)
            if not chunk:
                break
            n += len(chunk)
            if n > limit:
                raise ValueError("下载文件异常过大，已中止")
            buf.write(chunk)
            if progress and total:
                try:
                    progress(int(lo + (hi - lo) * n / total))
                except Exception:
                    pass
    if total and n < total:
        raise ValueError(f"下载不完整 {n}/{total}")
    return buf.getvalue()


def honk_install(gh="", force=False, progress=None):
    """下载 musl full 版 tar.gz，校验 SHA256SUMS 后只装 honk-core 二进制到 HONK_BIN（旧版备份 .bak）。
    返回 (version, changed)；已是最新且不 force 时 changed=False。失败抛异常且不破坏现有二进制"""
    arch = {"x86_64": "x86_64", "amd64": "x86_64", "aarch64": "aarch64", "arm64": "aarch64"}.get(os.uname().machine)
    if not arch:
        raise ValueError(f"honk-core 只支持 x86_64 / aarch64 架构，当前是 {os.uname().machine}")
    ver = honk_remote_version(gh)
    cur = honk_version()
    if cur == ver and not force:
        return ver, False
    asset = f"honk-core-{ver}-{arch}-unknown-linux-musl-full.tar.gz"
    base = f"https://github.com/{HONK_REPO}/releases/download/{ver}"
    # SHA256SUMS 优先直连（校验值尽量来自 GitHub 本身），直连不通才走加速镜像；tarball 加速轮换+校验换源
    sums = _honk_download(base + "/SHA256SUMS", gh, 1 << 20, direct_first=True).decode("utf-8", "ignore")
    digest = ""
    for ln in sums.splitlines():
        parts = ln.split()
        if len(parts) >= 2 and parts[-1].lstrip("*") == asset and re.fullmatch(r"[0-9a-fA-F]{64}", parts[0]):
            digest = parts[0].lower()
            break
    if not digest:
        raise ValueError(f"SHA256SUMS 里没有 {asset} 的校验值，已中止安装")
    data = _honk_download(f"{base}/{asset}", gh, 200 << 20, progress=progress, lo=10, hi=80, digest=digest)
    binary = None
    import tarfile  # 按需导入：只有下载 honk-core 用到，面板常驻不加载（省内存）
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
        for m in tf.getmembers():
            if m.isfile() and os.path.basename(m.name) == "honk-core":
                binary = tf.extractfile(m).read()
                break
    if not binary:
        raise ValueError(f"{asset} 里没有 honk-core 二进制")
    folder = os.path.dirname(os.path.abspath(HONK_BIN))
    os.makedirs(folder, exist_ok=True)
    tmp = HONK_BIN + f".new{os.getpid()}"
    try:
        with open(tmp, "wb") as f:
            f.write(binary)
        os.chmod(tmp, 0o755)
        if honk_version(tmp) != ver:
            raise ValueError(f"下载的 honk-core 不能运行或版本不对（期望 {ver}，实测 {honk_version(tmp) or '无输出'}）")
        if os.path.isfile(HONK_BIN):
            shutil.copy2(HONK_BIN, HONK_BIN + ".bak")
        os.replace(tmp, HONK_BIN)
        tmp = None
        if honk_version() != ver:  # 装完再验一次，失败回滚 .bak
            if os.path.isfile(HONK_BIN + ".bak"):
                shutil.copy2(HONK_BIN + ".bak", HONK_BIN)
            raise ValueError("honk-core 安装后验证失败，已恢复旧版本")
    finally:
        if tmp and os.path.exists(tmp):
            os.remove(tmp)
    if progress:
        try:
            progress(100)
        except Exception:
            pass
    return ver, True


GEO_CHECK_INTERVAL = 6 * 3600  # GEO 上游每天更新一次；reload_core 每次都调 sync，6 小时内不重复联网检查


def _geo_file_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def honk_geo_sync(gh="", force=False):
    """真更新 geosite.dat / geoip.dat（Loyalsoldier/v2ray-rules-dat）到 HONK_GEO_DIR。
    已有文件也更新：先取 .sha256sum 小文件比对，相同只刷新检查时间、不同才下载 dat 并校验
    SHA256 后原子替换；校验/下载失败保留旧文件并报错（以前已有文件直接跳过、永不更新，
    且下载无校验直接覆盖）。force=True 跳过 6 小时检查间隔（手动/定时更新应传 force，
    reload 的例行调用不传）。返回错误列表（空 = 全部就绪且为最新检查结果）"""
    errs = []
    try:
        os.makedirs(HONK_GEO_DIR, exist_ok=True)
    except OSError as e:
        return [f"建不了 GEO 目录 {HONK_GEO_DIR}：{e}"]
    for name in ("geosite.dat", "geoip.dat"):
        path = os.path.join(HONK_GEO_DIR, name)
        have = os.path.isfile(path) and os.path.getsize(path) > 0
        if have and not force and time.time() - os.path.getmtime(path) < GEO_CHECK_INTERVAL:
            continue
        base = "https://github.com/Loyalsoldier/v2ray-rules-dat/releases/latest/download/"
        try:
            sums = _honk_download(base + name + ".sha256sum", gh, 1 << 20, direct_first=True).decode("utf-8", "ignore")
            digest = ""
            for ln in sums.splitlines():
                parts = ln.split()
                if len(parts) >= 2 and os.path.basename(parts[-1].lstrip("*")) == name \\
                        and re.fullmatch(r"[0-9a-fA-F]{64}", parts[0]):
                    digest = parts[0].lower()
                    break
            if not digest:
                raise ValueError(f"{name}.sha256sum 里没有校验值，已保留旧文件" if have else f"{name}.sha256sum 里没有校验值")
            if have and _geo_file_sha256(path) == digest:
                os.utime(path, None)  # 已是最新：刷新检查时间，6 小时内不再联网
                continue
            data = _honk_download(base + name, gh, 100 << 20, digest=digest)
            if not data:
                raise ValueError("下载到空文件")
            if hashlib.sha256(data).hexdigest() != digest:  # _honk_download 已校验，这里双保险
                raise ValueError("SHA256 校验不一致，已保留旧文件")
            tmp = path + f".tmp{os.getpid()}"
            try:
                with open(tmp, "wb") as f:
                    f.write(data)
                os.replace(tmp, path)
            finally:
                if os.path.exists(tmp):
                    os.remove(tmp)
        except Exception as e:
            errs.append(f"{name} 更新失败{'（已保留旧文件）' if have else ''}：{str(e)[:200]}")
    return errs


_HONK_LXC_FIX = ("PVE LXC 容器配置（宿主机 /etc/pve/lxc/<CTID>.conf 追加后重启容器）：\\n"
                 "lxc.apparmor.profile: unconfined\\n"
                 "lxc.cap.drop:\\n"
                 "lxc.mount.entry: bpffs sys/fs/bpf bpf defaults 0 0")


def _honk_read(path):
    try:
        with open(path, encoding="utf-8", errors="ignore") as f:
            return f.read()
    except OSError:
        return ""


def honk_health():
    """系统体检：[{name, ok, detail, fix}]，fix 是可粘贴执行的命令 / 配置"""
    items = []
    kernel = _honk_read("/proc/sys/kernel/osrelease").strip() or os.uname().release
    m = re.match(r"(\\d+)\\.(\\d+)", kernel)
    kver = (int(m.group(1)), int(m.group(2))) if m else (0, 0)
    items.append({"name": "内核版本", "ok": kver >= (6, 12),
                  "detail": f"Linux {kernel}" + ("" if kver >= (6, 12) else "（honk-core 官方版要求 6.12+）"),
                  "fix": "" if kver >= (6, 12) else "升级宿主机内核到 6.12+（PVE 升级 pve-kernel 后重启宿主机；"
                         "OpenWrt 升到 25.12）。LXC 容器用的是宿主机内核，容器里改不了"})
    btf = os.path.exists("/sys/kernel/btf/vmlinux")
    items.append({"name": "BTF", "ok": btf,
                  "detail": "/sys/kernel/btf/vmlinux 存在" if btf else "缺失（内核未开 CONFIG_DEBUG_INFO_BTF）",
                  "fix": "" if btf else "换开 BTF 的宿主机内核（Debian / PVE 官方内核默认开）；"
                         "先在宿主机确认：ls -lh /sys/kernel/btf/vmlinux"})
    bpffs = " /sys/fs/bpf " in _honk_read("/proc/mounts")
    items.append({"name": "bpffs", "ok": bpffs,
                  "detail": "/sys/fs/bpf 已挂载" if bpffs else "/sys/fs/bpf 未挂载",
                  "fix": "" if bpffs else "mount -t bpf bpffs /sys/fs/bpf\\n" + _HONK_LXC_FIX})
    lan_if = detect_lan_interface()
    conf_lan = ""
    m2 = re.search(r"lan_interface:\\s*'([^']*)'", _honk_read(HONK_CONF))
    if m2:
        conf_lan = m2.group(1)
    items.append({"name": "lan_interface", "ok": bool(conf_lan),
                  "detail": f"config.dae lan_interface: {conf_lan}（自动探测 {lan_if}）" if conf_lan else
                            f"config.dae 缺 lan_interface：旁路由模式 LAN 客户端流量/DNS 不会进 honk（自动探测应为 {lan_if}）",
                  "fix": "" if conf_lan else "在面板任意保存一次设置触发重新生成配置，或在「设置 → 核心 → honk 核心」手填 LAN 接口后保存"})
    mods = {x: os.path.isdir(f"/sys/module/{x}") for x in
            ("nft_queue", "nfnetlink_queue", "xt_NFQUEUE", "sch_ingress", "cls_bpf")}
    config = ""
    try:
        with gzip.open("/proc/config.gz", "rt", errors="ignore") as f:
            config = f.read()
    except OSError:
        pass
    cfg_on = {k: bool(re.search(rf"^CONFIG_{k}=[ym]", config, re.M)) for k in
              ("NFT_QUEUE", "NETFILTER_NETLINK_QUEUE", "NETFILTER_XT_TARGET_NFQUEUE", "NET_SCH_INGRESS", "NET_CLS_BPF")}
    nfq_ok = mods["nft_queue"] or mods["nfnetlink_queue"] or cfg_on["NFT_QUEUE"] or cfg_on["NETFILTER_NETLINK_QUEUE"]
    if not nfq_ok:
        try:
            lsmod = subprocess.run(["lsmod"], capture_output=True, text=True, timeout=5).stdout
            nfq_ok = "nft_queue" in lsmod or "nfnetlink_queue" in lsmod
        except (OSError, subprocess.SubprocessError):
            pass
    loaded = [k for k, v in mods.items() if v]
    items.append({"name": "NFQUEUE", "ok": bool(nfq_ok),
                  "detail": ("已加载模块：" + "、".join(loaded)) if loaded else
                            ("内核已编译 NFQUEUE 支持" if nfq_ok else "未检测到 nft_queue / nfnetlink_queue"),
                  "fix": "" if nfq_ok else "在宿主机执行：for m in nft_queue nfnetlink_queue xt_NFQUEUE sch_ingress cls_bpf; "
                         "do modprobe $m 2>/dev/null; done\\n" + _HONK_LXC_FIX})
    fwd = _honk_read("/proc/sys/net/ipv4/ip_forward").strip() == "1"
    items.append({"name": "IPv4 转发", "ok": fwd,
                  "detail": "net.ipv4.ip_forward=1" if fwd else "未启用（旁路由透明代理需要）",
                  "fix": "" if fwd else "sysctl -w net.ipv4.ip_forward=1 && echo 'net.ipv4.ip_forward=1' >> /etc/sysctl.conf"})
    ver = honk_version()
    items.append({"name": "honk-core", "ok": bool(ver),
                  "detail": f"{HONK_BIN} {ver}" if ver else f"{HONK_BIN} 不存在或不能运行",
                  "fix": "" if ver else "在面板「内核更新」里下载安装 honk-core（musl 静态版）"})
    conflicts = []
    try:
        for pid in os.listdir("/proc"):
            if not pid.isdigit() or int(pid) == os.getpid():
                continue
            comm = _honk_read(f"/proc/{pid}/comm").strip()
            if comm in ("sing-box", "mihomo", "clash", "clash-meta"):
                conflicts.append(f"{comm}（pid {pid}）")
    except OSError:
        pass
    items.append({"name": "冲突代理进程", "ok": not conflicts,
                  "detail": "无" if not conflicts else "正在运行：" + "、".join(conflicts)
                            + "（与 honk 同时做透明代理会冲突；切换核心后旧核心应已停）",
                  "fix": "" if not conflicts else "确认已切换到 honk 后停掉旧核心进程（面板切换核心会自动停；"
                         "手动装的用 kill 或其服务命令停）"})
    geo_detail, geo_ok = [], True
    for name in ("geosite.dat", "geoip.dat"):
        path = os.path.join(HONK_GEO_DIR, name)
        size = os.path.getsize(path) if os.path.isfile(path) else 0
        geo_ok = geo_ok and size > 0
        geo_detail.append(f"{name} {size // 1024} KB" if size else f"{name} 缺失")
    items.append({"name": "GEO 数据", "ok": geo_ok, "detail": "、".join(geo_detail) + f"（{HONK_GEO_DIR}）",
                  "fix": "" if geo_ok else "在面板触发 GEO 更新，或检查网络 / GitHub 加速地址后重试切换"})
    return items


def _honk_snap_dir():
    return os.path.join(PANEL_DIR, "honk_snapshots")


# ---------------------------------------------------------------- 快照与断网自动回滚（deadman）
# v10.3.14 审计修复（高 5-10 + 中 deadman/快照项）：
# - 快照在临时目录里写齐（config+data+meta）再原子 rename 发布，全程持锁；
#   meta 带 verified / data_matches_config / config 哈希，畸形 meta 不打崩列表与回滚。
# - deadman 在应用时就绑定回滚目标 sid（优先 verified 快照），保护期内手动快照
#   （可能是坏配置）不会被选为回滚目标；快照失败由 core 中止应用，不退化旧快照。
# - 回滚同时恢复快照的 data.json（与旧 config 对应的修改前数据，三方合并保留
#   保护期内用户另改的项、凭据类字段保留当前值），否则周期核对 / 重启前按
#   data.json 重新生成会把坏配置应用回来形成抖动循环；无修改前数据时靠
#   「坏配置哈希抑制」阻止周期核对与重启生成重复应用同一份坏配置。
# - 判定看后半程探测的成功比例与最近结果，探测铺满整个窗口并留宽限期，
#   后半程恢复不误回滚、1/6 通过不算通；wait 过小按最短窗口执行。
# - 回滚持重载锁并复查代次，重启后验证核心与连通性才报 rolled_back，
#   空/损坏/校验不过的快照拒绝恢复，绝不把正式配置截成 0 字节。
DEADMAN_MIN_WAIT = 30        # 保护窗口下限（秒）：wait 填太小核心还没重启完就判定，保护形同虚设
DEADMAN_GRACE = 15           # 窗口到期后宽限（秒）：后半程刚恢复时多探几轮再决定，不误回滚
DEADMAN_GRACE_INTERVAL = 2   # 宽限期探测间隔（秒）
DEADMAN_VERIFY_TIMEOUT = 30  # 回滚重启后等核心 API 活过来的上限（秒）
_HONK_SNAP_LOCK = threading.RLock()
_HONK_DEADMAN_LOCK = threading.Lock()
_HONK_DEADMAN = {"gen": 0, "until": 0, "state": "idle", "detail": "", "at": 0,
                 "wait": 0, "sid": "", "verified_hash": "", "suppressed_hash": "",
                 "suppressed_at": 0, "active": False, "applied_hash": ""}
_DEADMAN_LOADED = [False]
# 探测端点分属不同服务组（Google / YouTube / Cloudflare）：单组死节点或单端点
# 故障不误回滚好配置；一轮里任一端点通即算出口通（deadman 防的是断网，不是单服务故障）
_HONK_PROBE_URLS = ("https://www.gstatic.com/generate_204",
                    "https://www.youtube.com/generate_204",
                    "https://cp.cloudflare.com/generate_204")
_PROXY_ENV_KEYS = {"http_proxy", "https_proxy", "all_proxy", "no_proxy", "ftp_proxy"}


def _hash_bytes(raw):
    return hashlib.sha256(raw or b"").hexdigest()


def _hash_file(path):
    try:
        with open(path, "rb") as f:
            return _hash_bytes(f.read())
    except OSError:
        return ""


def _atomic_write_bytes(path, raw):
    """同目录唯一临时文件（O_EXCL、0600、fsync）+ os.replace：并发恢复/写入不共用 tmp 路径"""
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    tmp = None
    for _ in range(20):
        cand = f"{path}.tmp{os.getpid()}-{threading.get_ident()}-{time.time_ns()}"
        try:
            fd = os.open(cand, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            tmp = cand
            break
        except FileExistsError:
            continue
    if tmp is None:
        raise OSError(f"无法创建临时文件：{path}")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def _deadman_file():
    return os.path.join(PANEL_DIR, "honk_deadman.json")


def _persist_deadman_locked():
    """deadman 状态落盘（须持 _HONK_DEADMAN_LOCK）：面板重启后能提示保护中断/恢复，
    verified / suppressed 哈希也不因重启丢失。写失败不拦主流程"""
    try:
        raw = json.dumps({k: _HONK_DEADMAN[k] for k in
                          ("until", "state", "detail", "at", "wait", "sid",
                           "verified_hash", "suppressed_hash", "suppressed_at",
                           "applied_hash")},
                         ensure_ascii=False).encode()
        _atomic_write_bytes(_deadman_file(), raw)
    except Exception:
        pass


def _set_deadman(**kw):
    with _HONK_DEADMAN_LOCK:
        _HONK_DEADMAN.update(kw)
        _HONK_DEADMAN["at"] = int(time.time())
        _persist_deadman_locked()


def _ensure_deadman_loaded():
    """进程内首次用到 deadman 时读回落盘状态（verified/suppressed 哈希、上一轮状态）"""
    if _DEADMAN_LOADED[0]:
        return
    _DEADMAN_LOADED[0] = True
    try:
        with open(_deadman_file(), encoding="utf-8") as f:
            saved = json.load(f)
    except (OSError, ValueError):
        return
    if not isinstance(saved, dict):
        return
    with _HONK_DEADMAN_LOCK:
        if _HONK_DEADMAN["gen"] == 0 and _HONK_DEADMAN["state"] == "idle":
            for k in ("until", "state", "detail", "at", "wait", "sid"):
                if k in saved:
                    _HONK_DEADMAN[k] = saved[k]
            if _HONK_DEADMAN["state"] not in ("idle", "protecting", "ok", "rolled_back", "failed"):
                _HONK_DEADMAN.update(state="idle", detail="", until=0)
        for k in ("verified_hash", "suppressed_hash", "applied_hash"):
            if isinstance(saved.get(k), str) and saved[k] and not _HONK_DEADMAN[k]:
                _HONK_DEADMAN[k] = saved[k]
        try:
            _HONK_DEADMAN["suppressed_at"] = int(saved.get("suppressed_at") or 0)
        except (TypeError, ValueError):
            pass


def honk_suppressed_hash():
    """已自动回滚过的坏配置哈希：周期核对/重启生成同一份配置时抑制重复应用（防抖动）"""
    _ensure_deadman_loaded()
    with _HONK_DEADMAN_LOCK:
        return _HONK_DEADMAN["suppressed_hash"] or ""


def honk_config_suppressed(text):
    h = honk_suppressed_hash()
    return bool(h) and _hash_bytes((text or "").encode()) == h


def _safe_meta_time(v, fallback):
    """meta.time 可能是字符串/浮点/列表/None（手改或旧版损坏）：安全转 int，不打崩列表与回滚"""
    if isinstance(v, bool):
        return fallback
    try:
        t = int(float(v))
    except (TypeError, ValueError, OverflowError):
        return fallback
    return t if 0 < t < 4102444800 else fallback


def _snap_meta(folder):
    try:
        with open(os.path.join(folder, "meta.json"), encoding="utf-8") as f:
            meta = json.load(f)
    except (OSError, ValueError):
        return {}
    return meta if isinstance(meta, dict) else {}


def honk_snapshots():
    """[{id, time, label, verified, has_config, data_matches_config}]，新到旧。畸形 meta 不崩"""
    base = _honk_snap_dir()
    out = []
    with _HONK_SNAP_LOCK:
        try:
            names = os.listdir(base)
        except OSError:
            return out
        for name in names:
            if name.startswith(".tmp"):
                continue  # 正在写/写一半崩掉的临时快照目录，未发布不算快照
            folder = os.path.join(base, name)
            if not os.path.isdir(folder):
                continue
            meta = _snap_meta(folder)
            try:
                mtime = int(os.path.getmtime(folder))
            except OSError:
                mtime = 0
            label = meta.get("label")
            label = label if isinstance(label, str) else ""
            try:
                has_config = os.path.getsize(os.path.join(folder, "config.dae")) > 0
            except OSError:
                has_config = False
            dmc = meta.get("data_matches_config")
            if not isinstance(dmc, bool):
                dmc = label != "重载前"  # 旧版「重载前」快照存的是新 data，与旧 config 不对应
            out.append({"id": name, "time": _safe_meta_time(meta.get("time"), mtime),
                        "label": label, "verified": meta.get("verified") is True,
                        "has_config": has_config, "data_matches_config": dmc})
    out.sort(key=lambda x: (x["time"], x["id"]), reverse=True)
    return out


def honk_snapshot(label="", data=None, data_matches_config=None, verified=None, bind=False):
    """把当前 HONK_CONF + 面板数据存一份快照（保留最近 15 份），返回快照 id；失败抛异常。

    data 给出时存这份数据（core 传修改前的 prev，与旧 config 对应），不给则复制
    当前 data.json。data_matches_config 标明快照里的 data 是否与 config 对应
    （周期核对等没有 prev 的重载传 False，回滚时不拿它覆盖 data.json）。
    verified 不给时自动判定：config 哈希等于已确认连通的哈希，或从未有过
    deadman 判定且当前不在保护期（长期稳定运行的旧配置）。"""
    _ensure_deadman_loaded()
    with _HONK_SNAP_LOCK:
        base = _honk_snap_dir()
        os.makedirs(base, exist_ok=True)
        try:
            with open(HONK_CONF, "rb") as f:
                conf_raw = f.read()
        except OSError:
            conf_raw = b""
        if data is not None:
            if not isinstance(data, dict):
                raise ValueError("快照数据不是 dict")
            data_raw = json.dumps(data, ensure_ascii=False, indent=2).encode()
            if data_matches_config is None:
                data_matches_config = True
        else:
            try:
                with open(DATA_FILE, "rb") as f:
                    data_raw = f.read()
            except OSError:
                data_raw = b""
            if data_matches_config is None:
                data_matches_config = True
        conf_hash = _hash_bytes(conf_raw) if conf_raw.strip() else ""
        if verified is None:
            with _HONK_DEADMAN_LOCK:
                vh, st = _HONK_DEADMAN["verified_hash"], _HONK_DEADMAN["state"]
            verified = bool(conf_hash) and (conf_hash == vh
                                            or (not vh and st in ("idle", "ok")))
        now = int(time.time())
        sid = time.strftime("%Y%m%d-%H%M%S", time.localtime(now)) + f"-{now % 1000:03d}"
        k = 2
        while os.path.exists(os.path.join(base, sid)):
            sid = f"{sid.rsplit('-', 1)[0]}-{now % 1000:03d}-{k}" if k == 2 else \\
                sid.rsplit("-", 1)[0] + f"-{k}"
            k += 1
        tmp_dir = os.path.join(base, f".tmp-{sid}-{os.getpid()}-{threading.get_ident()}-{time.time_ns()}")
        os.makedirs(tmp_dir)
        try:
            os.chmod(tmp_dir, 0o700)
            _atomic_write_bytes(os.path.join(tmp_dir, "config.dae"), conf_raw)
            _atomic_write_bytes(os.path.join(tmp_dir, "data.json"), data_raw)
            meta = {"id": sid, "time": now, "label": str(label or ""),
                    "verified": bool(verified), "has_config": bool(conf_raw.strip()),
                    "has_data": bool(data_raw.strip()),
                    "data_matches_config": bool(data_matches_config),
                    "config_sha256": conf_hash}
            _atomic_write_bytes(os.path.join(tmp_dir, "meta.json"),
                                json.dumps(meta, ensure_ascii=False).encode())
            os.rename(tmp_dir, os.path.join(base, sid))  # 写齐才发布：列表/回滚看不到半份快照
        except BaseException:
            shutil.rmtree(tmp_dir, ignore_errors=True)
            raise
        if bind:  # 应用前快照创建即绑定：deadman 正式启动前的修剪也不许删掉回滚目标
            with _HONK_DEADMAN_LOCK:
                _HONK_DEADMAN["sid"] = sid
        # 修剪：保留最近 15 份，但 deadman 已绑定的回滚目标与最新 verified 快照不删
        snaps = honk_snapshots()
        with _HONK_DEADMAN_LOCK:
            bound = _HONK_DEADMAN["sid"]
        protected = {bound} if bound else set()
        for s in snaps:
            if s["verified"]:
                protected.add(s["id"])
                break
        for old in snaps[15:]:
            if old["id"] not in protected:
                shutil.rmtree(os.path.join(base, old["id"]), ignore_errors=True)
        for name in os.listdir(base):  # 清理崩溃遗留的临时快照目录（1 小时前的）
            if name.startswith(".tmp"):
                p = os.path.join(base, name)
                try:
                    if time.time() - os.path.getmtime(p) > 3600:
                        shutil.rmtree(p, ignore_errors=True)
                except OSError:
                    pass
        return sid


# 回滚恢复 data 时保留当前值的字段：凭据/设备/系统类不随快照回退（旧密码、旧 token
# 带回来会把人锁在门外），与配置快照 HISTORY_SKIP 同口径再加凭据项
_SNAP_DATA_KEEP = {"panel_password", "password", "pw_hash", "pw_default", "tg_token"}


_MERGE_MISSING = object()


def _deep_merge3(snap, applied, cur):
    """三方深合并：当前仍等于 applied 的（子）项退回快照值；保护期内用户改过的保留当前。
    dict 逐层递归——以前只按顶层键合并，保护期改过 honk 内任一字段，坏的
    group_policies 就整块保留、之后任意改动哈希变化又重新应用。列表按整体叶子处理"""
    if cur is not _MERGE_MISSING and applied is not _MERGE_MISSING and cur == applied:
        return snap
    if cur is _MERGE_MISSING and applied is _MERGE_MISSING:
        return snap
    if isinstance(snap, dict) and isinstance(applied, dict) and isinstance(cur, dict):
        out = {}
        for key in set(snap) | set(applied) | set(cur):
            val = _deep_merge3(snap.get(key, _MERGE_MISSING),
                               applied.get(key, _MERGE_MISSING),
                               cur.get(key, _MERGE_MISSING))
            if val is not _MERGE_MISSING:
                out[key] = val
        return out
    return cur


def _restore_snapshot_data(snap_data, applied):
    """把快照 data 合并回 data.json。applied 是坏配置应用时的数据：三方深合并只退回
    这次改过、且当前仍等于 applied 的项（dict 逐层，如 honk.group_policies），
    保护期内用户另改的保留。返回说明文本"""
    try:
        with open(DATA_FILE, encoding="utf-8") as f:
            cur = json.load(f)
        if not isinstance(cur, dict):
            cur = {}
    except (OSError, ValueError):
        cur = {}
    try:
        from .data import HISTORY_SKIP
        keep = set(HISTORY_SKIP) | _SNAP_DATA_KEEP
    except Exception:
        keep = set(_SNAP_DATA_KEEP)
    out = dict(cur)
    if isinstance(applied, dict):
        for key in set(snap_data) | set(applied) | set(cur):
            if key in keep:
                continue
            val = _deep_merge3(snap_data.get(key, _MERGE_MISSING),
                               applied.get(key, _MERGE_MISSING),
                               cur.get(key, _MERGE_MISSING))
            if val is _MERGE_MISSING:
                out.pop(key, None)
            else:
                out[key] = val
    else:
        for key, val in snap_data.items():
            if key not in keep:
                out[key] = val
    _atomic_write_bytes(DATA_FILE, json.dumps(out, ensure_ascii=False, indent=2).encode())
    try:  # 让 data.load() 缓存失效，周期核对立刻按恢复后的数据生成
        from . import data as _dm
        with _dm.LOCK:
            _dm._DATA_GEN[0] += 1
            _dm._DATA_CACHE.pop("v", None)
            _dm._CONFIG_VERSION[0] += 1
    except Exception:
        pass
    return "已恢复快照里的面板数据（data.json）"


def honk_snapshot_restore(sid, restore_data=False, applied=None):
    """把快照 config.dae 写回 HONK_CONF；restore_data 时同时恢复快照 data.json
    （deadman 回滚用，防周期核对按坏 data 重新应用）。返回 (ok, msg)。
    空/损坏/哈希对不上/核心校验不过的快照拒绝恢复，正式配置原样不动"""
    sid = str(sid or "")
    if not re.fullmatch(r"[A-Za-z0-9_.\\-]+", sid) or sid in (".", "..") or sid.startswith(".tmp"):
        return False, "快照 id 无效"
    folder = os.path.join(_honk_snap_dir(), sid)
    with _HONK_SNAP_LOCK:
        meta = _snap_meta(folder)
        src = os.path.join(folder, "config.dae")
        try:
            with open(src, "rb") as f:
                conf_raw = f.read()
        except OSError:
            return False, f"快照 {sid} 不存在"
        if not conf_raw.strip():
            return False, f"快照 {sid} 的 config.dae 为空，拒绝恢复（正式配置未动）"
        want_hash = meta.get("config_sha256")
        if isinstance(want_hash, str) and want_hash and _hash_bytes(conf_raw) != want_hash:
            return False, f"快照 {sid} 的 config.dae 哈希对不上（已损坏），拒绝恢复"
        snap_data, data_note = None, ""
        if restore_data:
            dmc = meta.get("data_matches_config")
            if dmc is False or (not isinstance(dmc, bool) and meta.get("label") == "重载前"):
                data_note = "快照无修改前面板数据，未恢复 data.json（靠抑制重复应用防抖动）"
            else:
                try:
                    with open(os.path.join(folder, "data.json"), "rb") as f:
                        data_raw = f.read()
                except OSError:
                    data_raw = b""
                if not data_raw.strip():
                    data_note = "快照里面板数据为空，未恢复 data.json"
                else:
                    try:
                        snap_data = json.loads(data_raw.decode("utf-8"))
                    except (ValueError, UnicodeDecodeError):
                        return False, f"快照 {sid} 的 data.json 已损坏，拒绝恢复（正式配置未动）"
                    if not isinstance(snap_data, dict) or not snap_data:
                        return False, f"快照 {sid} 的 data.json 不是有效的面板数据，拒绝恢复"
        if os.path.isfile(HONK_BIN):  # 恢复前用核心校验一遍：坏快照不许替换正在跑的配置
            ok, err = check_honk_config(src)
            if not ok:
                return False, f"快照 {sid} 未通过 honk-core 校验，拒绝恢复：{err[:200]}"
        try:
            if snap_data is not None:
                data_note = _restore_snapshot_data(snap_data, applied)
            _atomic_write_bytes(HONK_CONF, conf_raw)
        except OSError as e:
            return False, f"恢复快照失败：{e}" + (f"（{data_note}）" if data_note else "")
    if restore_data:
        return True, f"已恢复 honk 配置快照 {sid} 到 {HONK_CONF}；{data_note}"
    return True, (f"已恢复 honk 配置快照 {sid} 到 {HONK_CONF}；"
                  f"快照里的面板数据在 {os.path.join(folder, 'data.json')}（未自动恢复，需要时手动导入）")


def honk_deadman_state():
    """断网自动回滚状态（UI 提示用）：protecting 保护中 / ok 已确认连通 /
    rolled_back 已回滚并验证 / failed 回滚失败或保护中断 / idle。
    面板重启后保护线程已消失：窗口还没过就恢复保护，已过则明确报中断，不假装还在保护"""
    _ensure_deadman_loaded()
    with _HONK_DEADMAN_LOCK:
        st = {k: _HONK_DEADMAN[k] for k in ("until", "state", "detail", "at", "wait", "sid")}
        active = _HONK_DEADMAN["active"]
    now = time.time()
    if st["state"] == "protecting" and active and now > (st["until"] or 0) + DEADMAN_GRACE + 180:
        _set_deadman(state="failed", active=False, until=0,
                     detail="断网回滚保护超时未完成（探测/回滚线程异常），未确认连通，请检查核心与网络")
        st.update(state="failed", until=0,
                  detail="断网回滚保护超时未完成（探测/回滚线程异常），未确认连通，请检查核心与网络")
        return st
    if st["state"] == "protecting" and not active:
        remain = int((st["until"] or 0) - now)
        if remain > 5 and st["sid"]:
            # 面板重启后窗口还没过：按剩余时间恢复保护（applied 数据已丢，恢复 data 走整份合并）
            try:
                from .data import load
                d = load()
            except Exception:
                d = {}
            with _HONK_DEADMAN_LOCK:
                _HONK_DEADMAN["gen"] += 1
                gen = _HONK_DEADMAN["gen"]
                applied_hash = _HONK_DEADMAN.get("applied_hash") or _hash_file(HONK_CONF)
                _HONK_DEADMAN.update(active=True, applied_hash=applied_hash,
                                     detail=f"面板重启后已恢复断网回滚保护（剩余 {remain} 秒，回滚目标快照 {st['sid']}）")
                _persist_deadman_locked()
            mode = str(d.get("mode") or "rule").lower()
            threading.Thread(target=_deadman_run,
                             args=(gen, remain, remain, str(d.get("secret") or ""),
                                   mode if mode in ("rule", "global", "direct") else "rule",
                                   None, st["sid"], applied_hash),
                             daemon=True, name="honk-deadman").start()
            st["detail"] = f"面板重启后已恢复断网回滚保护（剩余 {remain} 秒，回滚目标快照 {st['sid']}）"
            return st
        _set_deadman(state="failed", active=False, until=0,
                     detail="面板重启，断网回滚保护已中断且未自动回滚，请检查连通性（不通时可在下方手动回滚快照）")
        st.update(state="failed", until=0,
                  detail="面板重启，断网回滚保护已中断且未自动回滚，请检查连通性（不通时可在下方手动回滚快照）")
    return st


def honk_deadman_resume():
    """面板启动时恢复断网回滚保护：落盘状态是 protecting 且窗口未过就立刻续上
    探测/回滚线程，不再等用户打开设置页快照区才恢复（打开太晚窗口已过只能报中断）。
    启动入口在 cli.main（本文件外），这里提供函数并在模块导入时自动调用（见文末）；
    cli 若显式调用本函数也安全（已在保护中时不重复启动）"""
    return honk_deadman_state()


def _honk_probe_subprocess(timeout=6, round_no=0, urls=None):
    """独立子进程连通性探测（hl-probe 思路）：面板进程本身可能被 honk 的进程直连规则绕过，
    在面板里测 generate_204 会误报；子进程流量按普通客户端走分流，测的才是真出口。
    一轮依次试多个不同服务组的端点（轮次间轮换顺序），任一通即算通；
    子进程清掉代理环境变量并禁用 urllib 代理，免得继承的 http_proxy 把探测带偏"""
    urls = list(urls or _HONK_PROBE_URLS)
    if urls:
        k = round_no % len(urls)
        urls = urls[k:] + urls[:k]
    per = max(2, int(timeout) // max(1, len(urls)))
    code = ("import urllib.request,sys;"
            "op=urllib.request.build_opener(urllib.request.ProxyHandler({}));"
            "t=float(sys.argv[1]);"
            "\\nfor u in sys.argv[2:]:"
            "\\n try:"
            "\\n  r=op.open(urllib.request.Request(u,method='HEAD'),timeout=t)"
            "\\n  sys.exit(0 if r.status in (200,204) else 1)"
            "\\n except Exception: pass"
            "\\nsys.exit(1)")
    env = {k: v for k, v in os.environ.items() if k.lower() not in _PROXY_ENV_KEYS}
    try:
        import sys as _sys
        r = subprocess.run([_sys.executable, "-c", code, str(per)] + urls,
                           timeout=timeout + 3, env=env,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return r.returncode == 0
    except Exception:
        return False


def _honk_core_alive(secret=""):
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{CTRL_PORT}/version")
        if secret:
            req.add_header("Authorization", "Bearer " + secret)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=3) as r:
            return r.status == 200
    except Exception:
        return False


def _honk_manual_stop():
    try:
        from .notify import WD
        return bool(WD.get("manual_stop"))
    except Exception:
        return False


def _honk_deadman_decide(results, core_ok, wait, mode="rule"):
    """判定是否连通 → (ok, 说明)。results=[(距开始秒数, 是否通)]。
    看后半程样本：最近两轮都通（后半程恢复）或成功比例≥2/3 且最近一轮通才算通；
    累计 1/6 通过、样本太少都不算通。核心 API 不通直接判不通"""
    if not core_ok:
        return False, "核心 Clash API 不通"
    second = [ok for t, ok in results if t >= wait / 2]
    pool = second if len(second) >= 2 else [ok for _t, ok in results][-3:]
    oks = sum(1 for ok in pool if ok)
    note = f"后半程探测 {oks}/{len(pool)} 通过"
    if mode == "direct":
        note += "（直连模式：仅确认直连与核心，代理出口未验证，恢复代理模式时会重新保护）"
    if not pool:
        return False, "无连通性探测样本"
    if len(pool) >= 2 and pool[-1] and pool[-2]:
        return True, note
    if pool[-1] and oks * 3 >= len(pool) * 2 and oks >= 2:
        return True, note
    return False, note


def _deadman_finish(gen, state, detail, **kw):
    with _HONK_DEADMAN_LOCK:
        if _HONK_DEADMAN["gen"] != gen:
            return False  # 已有更新的一次应用，旧线程不许覆盖新状态
        _HONK_DEADMAN.update(state=state, detail=detail, active=False, until=0, **kw)
        _HONK_DEADMAN["at"] = int(time.time())
        _persist_deadman_locked()
        return True


def _deadman_verified_hash(applied_hash):
    """verified 只绑定本次应用的配置：保护期内并发保存了新配置时，现读文件哈希
    会把没验证过的新（可能坏）配置记为 verified、之后回滚绑定可能选它。
    当前文件仍等于本次应用哈希才返回它，否则返回空（不标记、不清抑制）"""
    if applied_hash and _hash_file(HONK_CONF) == applied_hash:
        return applied_hash
    return ""


def _deadman_rollback(gen, sid, applied, secret, mode, wait, why, applied_hash=""):
    """执行回滚：持重载锁与用户保存串行，锁内复查代次；恢复 config+data 后重启
    并验证核心 API 与连通性，全部确认才报 rolled_back，任一步失败如实报 failed"""
    if not sid:
        log_err("honk 断网回滚", f"新配置应用 {wait} 秒后仍不通（{why}），且没有绑定快照可恢复")
        _deadman_finish(gen, "failed", f"新配置不通（{why}）且无绑定快照可恢复，请手动检查")
        return
    try:
        from .core import RELOAD_LOCK
    except Exception:
        RELOAD_LOCK = None
    locked = RELOAD_LOCK.acquire(timeout=120) if RELOAD_LOCK is not None else True
    if not locked:
        _deadman_finish(gen, "failed", "回滚等待重载锁超时，未执行回滚，请手动回滚快照")
        return
    try:
        with _HONK_DEADMAN_LOCK:
            if _HONK_DEADMAN["gen"] != gen:
                return  # 用户已应用更新的配置，旧回滚作废，不覆盖手动修复
        if _honk_manual_stop():
            _deadman_finish(gen, "ok", "用户已手动停止核心，断网回滚保护已取消（未重启核心）")
            return
        # 抑制绑定本次应用的坏配置哈希：并发保存的新配置不连带被抑制
        bad_hash = applied_hash or _hash_file(HONK_CONF)
        if bad_hash:  # 先抑制同一坏配置被周期核对/重启生成重复应用，再恢复
            _set_deadman(suppressed_hash=bad_hash, suppressed_at=int(time.time()))
        ok, msg = honk_snapshot_restore(sid, restore_data=True, applied=applied)
        restored_hash = _hash_file(HONK_CONF) if ok else ""
        if not ok:
            log_err("honk 断网回滚", f"新配置应用 {wait} 秒后仍不通（{why}），恢复快照 {sid} 失败：{msg}")
            _deadman_finish(gen, "failed", f"新配置不通（{why}），自动回滚失败：{msg}")
            return
        code, out = -1, ""
        try:
            from .sysopt import svc_restart
            code, out = svc_restart(timeout=90, why="honk 断网自动回滚",
                                    cancel=_honk_manual_stop)
        except Exception as e:
            out = str(e)
            log_err("honk 断网回滚重启", e)
        core_ok, probe_ok, probes = False, False, 0
        if code == 0:
            deadline = time.time() + DEADMAN_VERIFY_TIMEOUT
            while time.time() < deadline:
                if _honk_core_alive(secret):
                    core_ok = True
                    break
                time.sleep(min(1, max(0.05, deadline - time.time())))
            if core_ok:
                for rn in range(2):
                    probes += 1
                    if _honk_probe_subprocess(round_no=rn):
                        probe_ok = True
                        break
        if code != 0 and _honk_manual_stop():
            _deadman_finish(gen, "ok",
                            f"已恢复快照 {sid} 的配置与面板数据，用户已手动停止核心，未重启核心")
            return
        if code != 0 or not core_ok or not probe_ok:
            detail = (f"已恢复快照 {sid} 的配置与面板数据，但核心重启/验证未确认"
                      f"（重启码 {code}，核心{'活' if core_ok else '不通'}，连通性探测 "
                      f"{'通' if probe_ok else '不通'}），未假报回滚成功，请手动检查核心"
                      + (f"：{str(out)[-160:]}" if out else ""))
            log_err("honk 断网回滚", f"新配置应用 {wait} 秒后仍不通（{why}），{detail}；{msg}")
            _deadman_finish(gen, "failed", detail)
            return
        log_err("honk 断网回滚",
                f"新配置应用 {wait} 秒后仍不通（{why}），已自动回滚到快照 {sid} 并验证通过；{msg}")
        _deadman_finish(gen, "rolled_back",
                        f"已自动回滚到快照 {sid} 并验证核心与连通性通过；{msg}；"
                        "同一坏配置的自动应用已抑制，手动保存可重试",
                        verified_hash=_deadman_verified_hash(restored_hash))
    finally:
        if RELOAD_LOCK is not None and locked:
            RELOAD_LOCK.release()


def _deadman_run(gen, wait, wait_raw, secret, mode, applied, sid, applied_hash=""):
    # applied_hash 是应用时绑定的配置哈希（honk_deadman/恢复时传入并落盘）；
    # 没传时以保护开始时的文件哈希为准，之后并发保存的新配置不被记为 verified
    if not applied_hash:
        applied_hash = _hash_file(HONK_CONF)

    def _finish_ok(detail):
        vh = _deadman_verified_hash(applied_hash)
        if vh:
            _deadman_finish(gen, "ok", detail, verified_hash=vh, suppressed_hash="")
        else:
            _deadman_finish(gen, "ok",
                            detail + "（保护期内配置已变更，本次未把新配置标记为已验证）")

    try:
        start = time.time()
        deadline = start + wait
        interval = min(60.0, max(0.25, wait / 8.0))  # 探测铺满整个窗口，不在前半程耗尽
        results, round_no = [], 0
        while time.time() < deadline:
            with _HONK_DEADMAN_LOCK:
                if _HONK_DEADMAN["gen"] != gen:
                    return
            if _honk_manual_stop():
                _deadman_finish(gen, "ok", "用户已手动停止核心，断网回滚保护已取消（未回滚、未重启核心）")
                return
            ok = _honk_probe_subprocess(round_no=round_no)
            results.append((time.time() - start, ok))
            round_no += 1
            elapsed = time.time() - start
            if elapsed >= wait / 2 and len(results) >= 2 and results[-1][1] and results[-2][1] \\
                    and _honk_core_alive(secret):
                _finish_ok(f"核心正常，{_honk_deadman_decide(results, True, wait, mode)[1]}")
                return
            nxt = start + round_no * interval
            time.sleep(max(0.05, min(nxt - time.time(), deadline - time.time())))
        core_ok = _honk_core_alive(secret)
        ok, why = _honk_deadman_decide(results, core_ok, wait, mode)
        grace_end = time.time() + DEADMAN_GRACE
        while not ok and time.time() < grace_end:
            with _HONK_DEADMAN_LOCK:
                if _HONK_DEADMAN["gen"] != gen:
                    return
            if _honk_manual_stop():
                _deadman_finish(gen, "ok", "用户已手动停止核心，断网回滚保护已取消（未回滚、未重启核心）")
                return
            if not core_ok:
                time.sleep(min(1, max(0.05, grace_end - time.time())))
                core_ok = _honk_core_alive(secret)
                ok, why = _honk_deadman_decide(results, core_ok, wait, mode)
                continue
            results.append((time.time() - start, _honk_probe_subprocess(round_no=round_no)))
            round_no += 1
            ok, why = _honk_deadman_decide(results, core_ok, wait, mode)
            if not ok:
                time.sleep(min(DEADMAN_GRACE_INTERVAL, max(0.05, grace_end - time.time())))
        if ok:
            _finish_ok(f"核心正常，{why}")
            return
        _deadman_rollback(gen, sid, applied, secret, mode, wait, why, applied_hash)
    except Exception as e:
        log_err("honk 断网回滚保护", e)
        _deadman_finish(gen, "failed", f"断网回滚保护线程异常，未确认连通：{e}")


def honk_deadman(d=None, snapshot_id=None):
    """应用新配置成功后调用：后台在保护窗口内周期探测（独立子进程多端点），
    到期仍不通就回滚到应用时绑定的快照（config+data）并重启验证。
    snapshot_id 是应用前快照（core 传）；未验证的快照自动退到最新 verified 快照。
    返回实际保护秒数（0=已关闭；填太小按 DEADMAN_MIN_WAIT 执行）。重复调用只保留最新一次"""
    _ensure_deadman_loaded()
    if d is None:
        try:
            from .data import load
            d = load()
        except Exception:
            d = {}
    if not isinstance(d, dict):
        d = {}
    wait_raw = honk_cfg(d)["deadman"]
    secret = str(d.get("secret") or "")
    mode = str(d.get("mode") or "rule").lower()
    if mode not in ("rule", "global", "direct"):
        mode = "rule"
    with _HONK_DEADMAN_LOCK:
        _HONK_DEADMAN["gen"] += 1
        gen = _HONK_DEADMAN["gen"]
    if wait_raw <= 0:
        # 关闭保护也要取消上一轮并清状态：以前 state 永久停在 protecting
        # 用户明确应用且关保护：同一坏配置的抑制一并解除，由用户负责
        with _HONK_DEADMAN_LOCK:
            if _HONK_DEADMAN["gen"] == gen:  # 已被更新的一次应用 supersede 时不覆盖其状态
                _HONK_DEADMAN.update(state="idle", detail="断网回滚保护已关闭（0 秒）",
                                     until=0, wait=0, sid="", active=False,
                                     suppressed_hash="", at=int(time.time()))
                _persist_deadman_locked()
        return 0
    wait = max(wait_raw, DEADMAN_MIN_WAIT)
    snaps = honk_snapshots()
    bound = None
    if snapshot_id:
        cur = next((s for s in snaps if s["id"] == snapshot_id), None)
        if cur is not None and cur["verified"] and cur["has_config"]:
            bound = cur
        else:
            bound = next((s for s in snaps if s["verified"] and s["has_config"]
                          and (cur is None or s["time"] <= cur["time"])), None) or cur
    else:
        bound = next((s for s in snaps if s["verified"] and s["has_config"]), None) \\
            or (snaps[0] if snaps else None)
    sid = bound["id"] if bound else ""
    detail = f"{wait} 秒保护中，回滚目标快照 {sid or '无（不通时无法自动回滚）'}"
    if bound is not None and not bound["verified"]:
        detail += "（该快照未验证，无 verified 快照可退）"
    if wait_raw < wait:
        detail += f"；设置的 {wait_raw} 秒太短，已按最短 {wait} 秒保护"
    if mode == "direct":
        detail += "；直连模式仅确认直连与核心，代理出口未验证"
    applied_hash = _hash_file(HONK_CONF)  # 本次应用配置哈希：verified/抑制只绑定它
    with _HONK_DEADMAN_LOCK:
        if _HONK_DEADMAN["gen"] != gen:
            return wait  # 已有更新的一次应用接管保护，这次不启动旧线程
        _HONK_DEADMAN.update(state="protecting", detail=detail,
                             until=int(time.time() + wait), wait=wait, sid=sid,
                             active=True, at=int(time.time()),
                             applied_hash=applied_hash)
        _persist_deadman_locked()
    threading.Thread(target=_deadman_run,
                     args=(gen, wait, wait_raw, secret, mode, d, sid, applied_hash),
                     daemon=True, name="honk-deadman").start()
    return wait


def _honk_deadman_autoresume():
    """模块导入时恢复保护（面板启动路径：server.py 无参启动会加载本模块）。
    一次性命令（--gen/--password 等带 -- 参数）不恢复，避免短命进程误启动探测/回滚；
    没有落盘状态文件直接跳过（测试/首次安装零影响）。真正的启动入口 cli.main
    若显式调用 honk_deadman_resume() 亦可，重复调用不重复启动"""
    try:
        if any(a.startswith("--") for a in sys.argv[1:]):
            return
        if not os.path.isfile(_deadman_file()):
            return
        honk_deadman_resume()
    except Exception:
        pass


_honk_deadman_autoresume()
'''
_SRC['shunt.core'] = '''"""核心交互（honk 专用版）：写 config.dae → honk-core 校验 → 热重载核心（失败回退重启），失败回滚 data.json。"""
import itertools, json, os, re, signal, threading, time

from .base import CORE_LOG, G_SEL, LOCK, PANEL_DIR, wd_hold
from .errlog import log_err
from .corehttp import core, core_json
from .data import config_version, load, read_json, save
from .groups import provider_nodes
from .honk import HONK_CONF, build_honk, check_honk_config, honk_config_suppressed, honk_deadman, honk_geo_sync, honk_snapshot, write_honk_config
from .sysopt import core_procs, svc_restart
from .notify import WD, core_alive, core_proc_alive




_CONN_SNAP = {}
_CONN_LOCK = threading.Lock()


CONN_SNAP_KEEP = 10  # 秒：快照多久没人用就丢掉（连接多时一份 /connections 有几 MB，以前常驻到下次请求）


_CONN_GC = {"t": None}


def _conn_snap_gc():
    with _CONN_LOCK:
        _CONN_GC["t"] = None
        v = _CONN_SNAP.get("v")
        if v is None:
            return
        left = CONN_SNAP_KEEP - (time.time() - v[0])
        if left <= 0:
            _CONN_SNAP.pop("v", None)
        else:
            _conn_gc_arm(left)


def _conn_gc_arm(delay):
    """一个清理定时器就够（须在 _CONN_LOCK 内调用）"""
    if _CONN_GC["t"] is None:
        t = threading.Timer(delay + 0.5, _conn_snap_gc)
        t.daemon = True
        _CONN_GC["t"] = t
        t.start()


def conns_snapshot(timeout=5, ttl=2):
    """1~2 秒 TTL 的 /connections 进程内共享快照（stats / 连接页 / live 共用）。失败返回 None，不缓存失败。
    过期的旧快照先丢掉再取新的（新旧两份不同时驻留）；CONN_SNAP_KEEP 秒没人再用就整份释放"""
    now = time.time()
    v = _CONN_SNAP.get("v")
    if v is not None and now - v[0] < ttl:
        return v[1]
    if v is not None:
        with _CONN_LOCK:
            if _CONN_SNAP.get("v") is v:
                _CONN_SNAP.pop("v", None)
        v = None
    c = core_json("/connections", timeout=timeout)
    if c is None:
        return None
    with _CONN_LOCK:
        _CONN_SNAP["v"] = (time.time(), c)
        _conn_gc_arm(CONN_SNAP_KEEP)
    return c


# v9.4.52 流量归属地 / 设备排行 / 延迟走势；v9.5.0 归属地历史累计+热门域名
# 累计口径：后台线程每 60 秒采样活动连接，按连接 id 记录已计字节，只把增量记入
# geo-history.json 的小时桶（留 48h）与天桶（留 90 天）；新连接首见只建基线不计数，
# 面板/核心重启后连接 id 变化同样只建基线，避免把连接全程流量重复计入。
# v9.5.1 口径改按节点出口：直连/代理按 chains[0]=='DIRECT' 判定；代理按 chains[0] 节点名解析地区记账
# （国旗/中文名/城市/英文名/代码 token，解析不到归未知地区不乱猜），直连记中国。不再查目标 IP 归属地。
# geo-history.json 带 mode=2 标记，旧口径（按目标）数据直接清空重记，新旧不混算。
# 已知缺陷：honk eBPF 直连流量基本不进 /connections 计数，直连累计只有极少部分，卡片上如实标注。
_GEO_CACHE={}
_GEO_HIST_FILE=os.path.join(PANEL_DIR,"geo-history.json")
_GEO_LOCK=threading.Lock()
_GEO_SEEN={}   # conn id -> 已计字节
_GEO_THREAD=[False]
# 国家代码 -> 中文名（ip-api 返回英文名，面板统一显示中文；查不到回退英文原名）
_GEO_CN={"CN":"中国","HK":"香港","MO":"澳门","TW":"台湾","US":"美国","JP":"日本","SG":"新加坡","DE":"德国","GB":"英国","NL":"荷兰","KR":"韩国","AU":"澳大利亚","CA":"加拿大","FR":"法国","IN":"印度","BR":"巴西","RU":"俄罗斯","IT":"意大利","ES":"西班牙","CH":"瑞士","SE":"瑞典","NO":"挪威","DK":"丹麦","FI":"芬兰","PL":"波兰","AT":"奥地利","BE":"比利时","IE":"爱尔兰","PT":"葡萄牙","CZ":"捷克","HU":"匈牙利","RO":"罗马尼亚","BG":"保加利亚","GR":"希腊","TR":"土耳其","UA":"乌克兰","ID":"印度尼西亚","MY":"马来西亚","TH":"泰国","VN":"越南","PH":"菲律宾","MM":"缅甸","KH":"柬埔寨","LA":"老挝","BN":"文莱","NZ":"新西兰","AE":"阿联酋","SA":"沙特阿拉伯","IL":"以色列","QA":"卡塔尔","KW":"科威特","OM":"阿曼","BH":"巴林","JO":"约旦","LB":"黎巴嫩","IR":"伊朗","IQ":"伊拉克","PK":"巴基斯坦","BD":"孟加拉国","LK":"斯里兰卡","NP":"尼泊尔","KZ":"哈萨克斯坦","UZ":"乌兹别克斯坦","MN":"蒙古","KP":"朝鲜","ZA":"南非","EG":"埃及","NG":"尼日利亚","KE":"肯尼亚","MA":"摩洛哥","DZ":"阿尔及利亚","TN":"突尼斯","GH":"加纳","ET":"埃塞俄比亚","MX":"墨西哥","AR":"阿根廷","CL":"智利","CO":"哥伦比亚","PE":"秘鲁","VE":"委内瑞拉","UY":"乌拉圭","PY":"巴拉圭","BO":"玻利维亚","EC":"厄瓜多尔","CR":"哥斯达黎加","PA":"巴拿马","GT":"危地马拉","CU":"古巴","DO":"多米尼加","JM":"牙买加","PR":"波多黎各","IS":"冰岛","LU":"卢森堡","MT":"马耳他","CY":"塞浦路斯","EE":"爱沙尼亚","LV":"拉脱维亚","LT":"立陶宛","SK":"斯洛伐克","SI":"斯洛文尼亚","HR":"克罗地亚","RS":"塞尔维亚","BA":"波黑","ME":"黑山","MK":"北马其顿","AL":"阿尔巴尼亚","MD":"摩尔多瓦","BY":"白俄罗斯","GE":"格鲁吉亚","AM":"亚美尼亚","AZ":"阿塞拜疆","KG":"吉尔吉斯斯坦","TJ":"塔吉克斯坦","TM":"土库曼斯坦","AF":"阿富汗","BT":"不丹","MV":"马尔代夫","FJ":"斐济","PG":"巴布亚新几内亚","GU":"关岛","PF":"法属波利尼西亚","NC":"新喀里多尼亚","AQ":"南极洲","AD":"安道尔","AO":"安哥拉","AG":"安提瓜和巴布达","AW":"阿鲁巴","BS":"巴哈马","BB":"巴巴多斯","BZ":"伯利兹","BJ":"贝宁","BM":"百慕大","BW":"博茨瓦纳","BF":"布基纳法索","BI":"布隆迪","CV":"佛得角","KY":"开曼群岛","CF":"中非","TD":"乍得","KM":"科摩罗","CG":"刚果（布）","CD":"刚果（金）","DJ":"吉布提","DM":"多米尼克","GQ":"赤道几内亚","ER":"厄立特里亚","SZ":"斯威士兰","GA":"加蓬","GM":"冈比亚","GD":"格林纳达","GL":"格陵兰","GY":"圭亚那","HT":"海地","HN":"洪都拉斯","KI":"基里巴斯","LS":"莱索托","LR":"利比里亚","LY":"利比亚","LI":"列支敦士登","MG":"马达加斯加","MW":"马拉维","ML":"马里","MH":"马绍尔群岛","MR":"毛里塔尼亚","MU":"毛里求斯","FM":"密克罗尼西亚","MC":"摩纳哥","MZ":"莫桑比克","NA":"纳米比亚","NR":"瑙鲁","NI":"尼加拉瓜","NE":"尼日尔","PW":"帕劳","PS":"巴勒斯坦","RW":"卢旺达","WS":"萨摩亚","SM":"圣马力诺","ST":"圣多美和普林西比","SN":"塞内加尔","SC":"塞舌尔","SL":"塞拉利昂","SB":"所罗门群岛","SO":"索马里","SS":"南苏丹","SD":"苏丹","SR":"苏里南","SY":"叙利亚","TZ":"坦桑尼亚","TL":"东帝汶","TG":"多哥","TO":"汤加","TT":"特立尼达和多巴哥","TV":"图瓦卢","UG":"乌干达","VU":"瓦努阿图","VA":"梵蒂冈","YE":"也门","ZM":"赞比亚","ZW":"津巴布韦","FO":"法罗群岛","GI":"直布罗陀","IM":"马恩岛","JE":"泽西岛","GG":"根西岛","RE":"留尼汪","YT":"马约特","GP":"瓜德罗普","MQ":"马提尼克","GF":"法属圭亚那","AW":"阿鲁巴","CW":"库拉索","SX":"荷属圣马丁","VI":"美属维尔京群岛","AS":"美属萨摩亚","MP":"北马里亚纳群岛","IO":"英属印度洋领地","SH":"圣赫勒拿","FK":"福克兰群岛","AX":"奥兰群岛","SJ":"斯瓦尔巴和扬马延","UM":"美国本土外小岛屿","BV":"布韦岛","HM":"赫德岛和麦克唐纳群岛","GS":"南乔治亚和南桑威奇群岛","TF":"法属南部领地","CC":"科科斯群岛","CX":"圣诞岛","NF":"诺福克岛","NU":"纽埃","TK":"托克劳","WF":"瓦利斯和富图纳","BL":"圣巴泰勒米","MF":"法属圣马丁","PM":"圣皮埃尔和密克隆","TC":"特克斯和凯科斯群岛","VG":"英属维尔京群岛","AI":"安圭拉","MS":"蒙特塞拉特","KN":"圣基茨和尼维斯","LC":"圣卢西亚","VC":"圣文森特和格林纳丁斯","BQ":"荷兰加勒比区","EH":"西撒哈拉","XK":"科索沃"}
# 旧历史桶里存的英文名 -> 中文名（无代码时兜底合并/显示）
_GEO_EN_CN={"China":"中国","Hong Kong":"香港","Macao":"澳门","Macau":"澳门","Taiwan":"台湾","United States":"美国","Japan":"日本","Singapore":"新加坡","Germany":"德国","United Kingdom":"英国","The Netherlands":"荷兰","Netherlands":"荷兰","South Korea":"韩国","Korea":"韩国","Australia":"澳大利亚","Canada":"加拿大","France":"法国","India":"印度","Brazil":"巴西","Russia":"俄罗斯","Italy":"意大利","Spain":"西班牙","Switzerland":"瑞士","Sweden":"瑞典","Norway":"挪威","Denmark":"丹麦","Finland":"芬兰","Poland":"波兰","Austria":"奥地利","Belgium":"比利时","Ireland":"爱尔兰","Portugal":"葡萄牙","Czechia":"捷克","Czech Republic":"捷克","Hungary":"匈牙利","Romania":"罗马尼亚","Bulgaria":"保加利亚","Greece":"希腊","Turkey":"土耳其","Türkiye":"土耳其","Ukraine":"乌克兰","Indonesia":"印度尼西亚","Malaysia":"马来西亚","Thailand":"泰国","Vietnam":"越南","Philippines":"菲律宾","Myanmar":"缅甸","Cambodia":"柬埔寨","Laos":"老挝","Brunei":"文莱","New Zealand":"新西兰","United Arab Emirates":"阿联酋","Saudi Arabia":"沙特阿拉伯","Israel":"以色列","Qatar":"卡塔尔","Kuwait":"科威特","Oman":"阿曼","Bahrain":"巴林","Jordan":"约旦","Lebanon":"黎巴嫩","Iran":"伊朗","Iraq":"伊拉克","Pakistan":"巴基斯坦","Bangladesh":"孟加拉国","Sri Lanka":"斯里兰卡","Nepal":"尼泊尔","Kazakhstan":"哈萨克斯坦","Uzbekistan":"乌兹别克斯坦","Mongolia":"蒙古","North Korea":"朝鲜","South Africa":"南非","Egypt":"埃及","Nigeria":"尼日利亚","Kenya":"肯尼亚","Morocco":"摩洛哥","Algeria":"阿尔及利亚","Tunisia":"突尼斯","Ghana":"加纳","Ethiopia":"埃塞俄比亚","Mexico":"墨西哥","Argentina":"阿根廷","Chile":"智利","Colombia":"哥伦比亚","Peru":"秘鲁","Venezuela":"委内瑞拉","Uruguay":"乌拉圭","Iceland":"冰岛","Luxembourg":"卢森堡","Malta":"马耳他","Cyprus":"塞浦路斯","Estonia":"爱沙尼亚","Latvia":"拉脱维亚","Lithuania":"立陶宛","Slovakia":"斯洛伐克","Slovenia":"斯洛文尼亚","Croatia":"克罗地亚","Serbia":"塞尔维亚","Belarus":"白俄罗斯","Georgia":"格鲁吉亚","Armenia":"亚美尼亚","Azerbaijan":"阿塞拜疆","Afghanistan":"阿富汗","Fiji":"斐济","Guam":"关岛"}
def _geo_cn_name(code,name):
    return _GEO_CN.get((code or "").upper()) or _GEO_EN_CN.get(name) or name or "未知"
def _geo_info(ip):
    if not ip or ip.startswith(("10.","192.168.","127.","::1")) or re.match(r"172\\.(1[6-9]|2\\d|3[01])\\.",ip):
        return {"name":"本地/内网","code":"","lat":35.0,"lon":105.0}
    if ip in _GEO_CACHE: return _GEO_CACHE[ip]
    info={"name":"未知","code":"","lat":None,"lon":None}
    try:
        import urllib.request as _u
        req=_u.Request("http://ip-api.com/json/%s?fields=country,countryCode,lat,lon" % ip, headers={"User-Agent":"shunt-panel"})
        with _u.urlopen(req, timeout=3) as r:
            d=json.loads(r.read().decode())
            if d.get("country"):
                code=d.get("countryCode") or ""
                info={"name":_geo_cn_name(code,d["country"]),"code":code,"lat":d.get("lat"),"lon":d.get("lon")}
    except Exception:
        pass
    if len(_GEO_CACHE)>2000: _GEO_CACHE.clear()
    _GEO_CACHE[ip]=info
    return info
def _geo_country(ip):
    return _geo_info(ip)["name"]

_GEO_MODE=2
HOME_GEO_DEFAULT={"lat":29.5,"lon":106.5}  # 家标记默认重庆（老板在重庆）：没配 home_geo 也不丢家标记
def home_geo(d=None):
    """家标记坐标：data.json home_geo={"lat":..,"lon":..} 可配置覆盖；home_geo=false 显式关闭；
    没配/配错回退默认重庆，不让地图家标记消失"""
    try:
        hg=(d if isinstance(d,dict) else load()).get("home_geo")
    except Exception:
        hg=None
    if hg is False:
        return None
    if isinstance(hg,dict) and isinstance(hg.get("lat"),(int,float)) and not isinstance(hg.get("lat"),bool) \\
            and isinstance(hg.get("lon"),(int,float)) and not isinstance(hg.get("lon"),bool) \\
            and -90<=hg["lat"]<=90 and -180<=hg["lon"]<=180:
        return {"lat":hg["lat"],"lon":hg["lon"]}
    return dict(HOME_GEO_DEFAULT)
_GEO_COORD={"CN":(35,105),"HK":(22.3,114.2),"MO":(22.2,113.5),"TW":(23.7,121),"JP":(37,138),"KR":(37,128),"SG":(1.35,103.8),"US":(39,-98),"CA":(57,-102),"MX":(23,-102),"BR":(-10,-52),"AR":(-35,-65),"CL":(-33,-71),"CO":(4,-73),"PE":(-9,-75),"GB":(54,-2),"IE":(53,-8),"FR":(47,2),"DE":(51,10),"NL":(52.2,5.3),"BE":(50.5,4.5),"LU":(49.8,6.1),"CH":(47,8),"AT":(47.5,14),"IT":(42.8,12.8),"ES":(40,-4),"PT":(39.5,-8),"SE":(62,15),"NO":(62,10),"DK":(56,10),"FI":(64,26),"IS":(65,-19),"PL":(52,19),"CZ":(49.8,15.5),"HU":(47,19.5),"RO":(46,25),"BG":(43,25.5),"GR":(39,22),"TR":(39,35),"UA":(49,32),"RU":(60,90),"IN":(21,78),"ID":(-2,118),"MY":(4,102),"TH":(15.5,101),"VN":(16,108),"PH":(13,122),"AU":(-25,134),"NZ":(-42,173),"AE":(24,54),"SA":(24,45),"IL":(31,35),"ZA":(-29,25),"EG":(27,30),"NG":(9,8),"KE":(1,38)}
_GEO_CITY={"东京":"JP","大阪":"JP","名古屋":"JP","福冈":"JP","首尔":"KR","釜山":"KR","洛杉矶":"US","纽约":"US","硅谷":"US","圣何塞":"US","西雅图":"US","芝加哥":"US","达拉斯":"US","凤凰城":"US","丹佛":"US","亚特兰大":"US","迈阿密":"US","波特兰":"US","拉斯维加斯":"US","夏威夷":"US","伦敦":"GB","法兰克福":"DE","慕尼黑":"DE","柏林":"DE","阿姆斯特丹":"NL","巴黎":"FR","马赛":"FR","苏黎世":"CH","斯德哥尔摩":"SE","多伦多":"CA","温哥华":"CA","蒙特利尔":"CA","悉尼":"AU","墨尔本":"AU","布里斯班":"AU","珀斯":"AU","奥克兰":"NZ","孟买":"IN","新德里":"IN","班加罗尔":"IN","圣保罗":"BR","莫斯科":"RU","圣彼得堡":"RU","曼谷":"TH","胡志明":"VN","河内":"VN","吉隆坡":"MY","雅加达":"ID","马尼拉":"PH","伊斯坦布尔":"TR","华沙":"PL","维也纳":"AT","布鲁塞尔":"BE","都柏林":"IE","里斯本":"PT","布拉格":"CZ","布达佩斯":"HU","布加勒斯特":"RO","基辅":"UA","迪拜":"AE","约翰内斯堡":"ZA","墨西哥城":"MX","利马":"PE","雷克雅未克":"IS","哥本哈根":"DK","赫尔辛基":"FI","奥斯陆":"NO","雅典":"GR","马德里":"ES","米兰":"IT","罗马":"IT","北京":"CN","上海":"CN","广州":"CN","深圳":"CN","成都":"CN","重庆":"CN","澳洲":"AU","印尼":"ID","英国伦敦":"GB"}
_GEO_CODE_ALIAS={"UK":"GB"}
def _geo_node_info(name):
    """按节点名解析出口地区；解析不到归未知地区（不乱猜）。返回 {name,code,lat,lon}。"""
    n=str(name or "")
    code=""
    m=re.search(r"([\\U0001F1E6-\\U0001F1FF])([\\U0001F1E6-\\U0001F1FF])",n)
    if m: code=chr(ord(m.group(1))-0x1F1A5)+chr(ord(m.group(2))-0x1F1A5)
    if not code:
        for cn,c in sorted(_GEO_CITY.items(),key=lambda x:-len(x[0])):
            if cn in n: code=c;break
    if not code:
        for cn,c in sorted(((v,k) for k,v in _GEO_CN.items()),key=lambda x:-len(x[0])):
            if cn in n: code=c;break
    if not code:
        low=n.lower()
        for en,cn in sorted(_GEO_EN_CN.items(),key=lambda x:-len(x[0])):
            # 英文名按词界匹配：子串匹配会把 Indiana / Indianapolis 误判印度（india）
            if re.search(r"(?<![a-z])"+re.escape(en.lower())+r"(?![a-z])",low): code=[k for k,v in _GEO_CN.items() if v==cn][0];break
    if not code:
        for tok in re.split(r"[^A-Za-z0-9]+",n):
            mm=re.fullmatch(r"([A-Za-z]{2})\\d*",tok or "")
            if mm:
                c=_GEO_CODE_ALIAS.get(mm.group(1).upper(),mm.group(1).upper())
                if c in _GEO_COORD or c in ("CN","HK","MO","TW"): code=c;break
    if not code or code not in _GEO_CN:
        return {"name":"未知地区","code":"","lat":None,"lon":None}
    lat,lon=_GEO_COORD.get(code,(None,None))
    return {"name":_GEO_CN[code],"code":code,"lat":lat,"lon":lon}
_GEO_BLOCKED={"REJECT","REJECT-DROP","BLOCK","PASS","COMPATIBLE","DNS"}
def _geo_exit_info(chain0):
    u=str(chain0 or "").upper()
    if not chain0 or u=="DIRECT":
        return {"name":"中国","code":"CN","lat":35,"lon":105,"kind":"direct"}
    if u in _GEO_BLOCKED:
        # 拦截/未出站不是代理出口：旧写法落进节点名解析归「未知地区」并记 proxy，污染代理占比
        return {"name":"拦截（未出站）","code":"","lat":None,"lon":None,"kind":"blocked"}
    info=_geo_node_info(chain0); info["kind"]="proxy"; return info
_GEO_DOMAIN_MAX=500  # 每桶域名上限：无上限时 geo-history.json 一直涨且每分钟整文件重写
_GEO_DOMAIN_OTHER="其他域名"
def _geo_domains_prune(hist):
    for kind in ("hours","days"):
        for b in (hist.get(kind) or {}).values():
            if not isinstance(b,dict): continue
            dom=b.get("domains")
            if not isinstance(dom,dict) or len(dom)<=_GEO_DOMAIN_MAX: continue
            items=sorted(dom.items(),key=lambda kv:-((kv[1].get("bytes") or 0) if isinstance(kv[1],dict) else 0))
            keep=dict(items[:_GEO_DOMAIN_MAX-1]); other={"name":_GEO_DOMAIN_OTHER,"direct":0,"proxy":0,"blocked":0,"bytes":0}
            for hn,dm in items:
                if hn in keep and hn!=_GEO_DOMAIN_OTHER: continue
                if isinstance(dm,dict):
                    for k in ("direct","proxy","blocked","bytes"): other[k]+=dm.get(k) or 0
            keep[_GEO_DOMAIN_OTHER]=other; b["domains"]=keep
def _geo_bucket(hist,kind,key):
    return hist.setdefault(kind,{}).setdefault(key,{"countries":{},"domains":{},"direct":0,"proxy":0,"blocked":0})
def _geo_sample():
    snap=conns_snapshot()
    if snap is None:
        # 快照失败：保留 _GEO_SEEN 基线直接返回。旧写法当成零连接，基线被清，
        # 恢复后存量连接按首见全量重记一遍
        hist=read_json(_GEO_HIST_FILE,{}) or {}
        return hist if hist.get("mode")==_GEO_MODE else {"mode":_GEO_MODE}
    conns=snap.get("connections") or []
    now=time.localtime()
    hk=time.strftime("%Y-%m-%dT%H",now); dk=time.strftime("%Y-%m-%d",now)
    with _GEO_LOCK:
        hist=read_json(_GEO_HIST_FILE,{}) or {}
        if hist.get("mode")!=_GEO_MODE: hist={"mode":_GEO_MODE}  # 旧口径清空重记
        seen=set(); changed=False
        for c in conns:
            if not isinstance(c,dict): continue
            cid=str(c.get("id") or "")
            try: total=max(0,int(c.get("upload") or 0))+max(0,int(c.get("download") or 0))
            except (TypeError,ValueError): continue
            if not cid: continue
            seen.add(cid)
            prev=_GEO_SEEN.get(cid)
            _GEO_SEEN[cid]=total
            # 首见按全量记（与 stats 同口径）：旧写法首见只建基线，60 秒采样下短连接和
            # 每条连接头一分钟的流量整段漏记、统计偏向长连接。代价是面板重启后存量连接
            # 会被全量记一次（采样已加密到 15 秒，短连接漏记窗口同步缩小）
            delta=total if prev is None else total-prev
            if delta<=0: continue
            changed=True
            meta=c.get("metadata") if isinstance(c.get("metadata"),dict) else {}
            chains=c.get("chains") if isinstance(c.get("chains"),list) else []
            info=_geo_exit_info(chains[0] if chains else "DIRECT")
            kind=info.get("kind") or "proxy"
            host=(meta.get("host") or "").strip().lower() if isinstance(meta.get("host"),str) else ""
            for bkind,key in (("hours",hk),("days",dk)):
                b=_geo_bucket(hist,bkind,key)
                b[kind]=(b.get(kind) or 0)+delta
                co=b["countries"].setdefault(info["name"],{"name":info["name"],"code":info["code"],"lat":info["lat"],"lon":info["lon"],"direct":0,"proxy":0,"blocked":0,"conns":0})
                co[kind]=(co.get(kind) or 0)+delta
                if info["lat"] is not None: co["lat"],co["lon"],co["code"]=info["lat"],info["lon"],info["code"]
                if host:
                    if host not in b["domains"] and len(b["domains"])>=_GEO_DOMAIN_MAX:
                        host=_GEO_DOMAIN_OTHER  # 超上限的新域名并入「其他域名」，总量不变
                    dm=b["domains"].setdefault(host,{"name":host,"direct":0,"proxy":0,"blocked":0,"bytes":0})
                    dm[kind]=(dm.get(kind) or 0)+delta; dm["bytes"]=(dm.get("bytes") or 0)+delta
        for cid in list(_GEO_SEEN):
            if cid not in seen: del _GEO_SEEN[cid]
        _geo_domains_prune(hist)
        # 连接数快照（当前活动，按国家）单独存，不进历史累计
        cur={}
        for c in conns:
            if not isinstance(c,dict): continue
            chains=c.get("chains") if isinstance(c.get("chains"),list) else []
            nm=_geo_exit_info(chains[0] if chains else "DIRECT")["name"]
            cur[nm]=cur.get(nm,0)+1
        if hist.get("cur_conns")!=cur: changed=True
        hist["cur_conns"]=cur
        # 清理过期桶
        for kind,keep in (("hours",48),("days",92)):
            ks=sorted(hist.get(kind) or {})
            for k in ks[:-keep] if len(ks)>keep else []:
                del hist[kind][k]
        if changed or int(time.time())-(hist.get("updated") or 0)>60:
            hist["updated"]=int(time.time())
            try:
                from .data import write_json
                write_json(_GEO_HIST_FILE,hist)
            except Exception:
                pass
    return hist
def _geo_sampler():
    while True:
        try: _geo_sample()
        except Exception: pass
        time.sleep(15)  # 15 秒采样：60 秒时短连接整段漏记且偏向长连接
def _geo_ensure_thread():
    with _GEO_LOCK:
        if _GEO_THREAD[0]: return
        _GEO_THREAD[0]=True
    t=threading.Thread(target=_geo_sampler,daemon=True,name="geo-history")
    t.start()
def geo_traffic(range_="24h"):
    _geo_ensure_thread()
    hist=read_json(_GEO_HIST_FILE,{}) or {}
    if hist.get("mode")!=_GEO_MODE: hist={}  # 旧口径不混算，等采样清空重记
    now=time.time()
    if range_=="24h":
        keys=[time.strftime("%Y-%m-%dT%H",time.localtime(now-i*3600)) for i in range(24)]
        buckets=[(hist.get("hours") or {}).get(k) for k in keys]
    else:
        nd={"7d":7,"30d":30,"90d":90}.get(range_,7)
        keys=[time.strftime("%Y-%m-%d",time.localtime(now-i*86400)) for i in range(nd)]
        buckets=[(hist.get("days") or {}).get(k) for k in keys]
    agg={}; dom={}; td=tp=tb=0
    for b in buckets:
        if not b: continue
        td+=b.get("direct") or 0; tp+=b.get("proxy") or 0; tb+=b.get("blocked") or 0
        for nm,co in (b.get("countries") or {}).items():
            nm=_geo_cn_name(co.get("code"),nm)  # 旧桶英文名与新桶中文名合并显示
            a=agg.setdefault(nm,{"name":nm,"code":co.get("code") or "","lat":co.get("lat"),"lon":co.get("lon"),"direct":0,"proxy":0,"blocked":0})
            a["direct"]+=co.get("direct") or 0; a["proxy"]+=co.get("proxy") or 0; a["blocked"]+=co.get("blocked") or 0
            if co.get("lat") is not None: a["lat"],a["lon"],a["code"]=co["lat"],co["lon"],co.get("code") or a["code"]
        for hn,dm in (b.get("domains") or {}).items():
            a=dom.setdefault(hn,{"name":hn,"direct":0,"proxy":0,"blocked":0,"bytes":0})
            a["direct"]+=dm.get("direct") or 0; a["proxy"]+=dm.get("proxy") or 0; a["blocked"]+=dm.get("blocked") or 0; a["bytes"]+=dm.get("bytes") or 0
    cur={}
    for k,v in (hist.get("cur_conns") or {}).items():
        k=_geo_cn_name("",k); cur[k]=cur.get(k,0)+(v or 0)
    countries=sorted(agg.values(),key=lambda x:-(x["direct"]+x["proxy"]+x["blocked"]))
    for c in countries:
        c["bytes"]=c["direct"]+c["proxy"]+c["blocked"]; c["conns"]=cur.get(c["name"],0)
    domains=sorted(dom.values(),key=lambda x:-x["bytes"])[:20]
    home=home_geo()  # 默认重庆、可配置覆盖（home_geo=false 关闭），地图不丢家标记
    return {"range":range_,"mode":"exit","countries":countries[:30],"domains":domains,"home":home,
            "totals":{"direct":td,"proxy":tp,"blocked":tb},"updated":hist.get("updated") or 0,
            "direct_note":"直连流量 honk 不进连接计数，直连累计只有极少部分"}
def _traffic_agg(keyfn):
    snap=conns_snapshot() or {}
    agg={}
    for c in snap.get("connections") or []:
        meta=c.get("metadata") or {}
        k=keyfn(meta)
        if not k: continue
        a=agg.setdefault(k,{"name":k,"bytes":0,"conns":0})
        a["bytes"]+=int(c.get("upload") or 0)+int(c.get("download") or 0)
        a["conns"]+=1
    return sorted(agg.values(), key=lambda x:-x["bytes"])[:20]
def device_traffic():
    return {"devices":_traffic_agg(lambda m:m.get("sourceIP") or m.get("source_ip") or "")}
def delay_history():
    raw=read_json(os.path.join(PANEL_DIR,"delays.json"),{}) or {}
    out=[]
    for name,v in raw.items():
        h=[]
        if isinstance(v,dict):
            h=[int(x[0]) for x in (v.get("h") or []) if isinstance(x,(list,tuple)) and x]
            if not h and v.get("d"): h=[int(v["d"])]
        if len(h)>=2:
            _at=int(v["h"][-1][1]) if isinstance(v,dict) and v.get("h") and len(v["h"][-1])>1 else 0
            _age=max(0,int(time.time())-_at) if _at else None
            out.append({"name":name,"history":h[-12:],"at":_at or None,"age":_age,"stale":bool(_age and _age>900),"fails":sum(1 for x in h[-12:] if not x)})
    out.sort(key=lambda n:n["history"][-1])
    return {"nodes":out[:12]}
UI_LAYOUT_FILE=os.path.join(PANEL_DIR,"ui-layout.json")

_LAST_WARNINGS = {"v": [], "t": 0}


def last_warnings():
    """最近一次生成 honk 配置的 warnings（超限广告列表、LB 降级、认不出的策略等）。
    以前 build_honk 的 warn 在 write_honk_config 里被丢弃，保存接口只能回「已生效」假成功；
    现在重载时捕获，保存类接口把 warnings 字段回显前端 toast"""
    return list(_LAST_WARNINGS["v"])


def _set_warnings(warn):
    _LAST_WARNINGS.update(v=[str(w) for w in (warn or [])], t=int(time.time()))


def reload_core(prev=None, force=False):
    """生成 honk 配置 → 校验 → 替换正式配置 → 重启核心。
    prev（修改前的 data.json）给出时，任何一步失败都回滚到它，坏数据不留在 data.json 里。"""
    try:  # 新引用的 GEO 数据先下载（锁外；已有文件时零开销）
        d = load()
        bad = honk_geo_sync(d.get("gh_proxy") or "")
        if bad:
            log_err("下载 honk GEO 数据", "；".join(bad)[:300])
    except Exception as e:
        log_err("下载 honk GEO 数据", e)
    with RELOAD_LOCK:  # 重载整体串行：替换配置、重启、回滚不能与另一次重载交错
        st = {}
        _RELOAD_ST.__dict__.setdefault("stack", []).append(st)
        try:
            return _reload_core(prev, force)
        except Exception as e:
            log_err("重载核心配置", e, tb=True)
            if prev is None:
                return False, "生成配置失败：" + str(e)[:300]
            _rollback(prev, applied=st.get("applied"))
            return False, "生成配置失败，已撤销本次修改：" + str(e)[:300]
        finally:
            _RELOAD_ST.stack.pop()


RELOAD_LOCK = threading.RLock()
_RELOAD_ST = threading.local()


def _revert_data(prev, applied=None):
    """撤销一次修改：data.json 恢复为 prev。applied 是这次重载生成配置时用的数据。
    之后又有别的保存（data.json 已不等于 applied）时按 prev / applied / 当前三方比较，只退回这次改过、且当前仍等于 applied 的部分
    （_merge3）：字典逐键、规则集 / 订阅等按名字、规则等文本列表按条目，别的保存改的地方保留。
    v8.10.24 只按顶层项退回，并发保存改了同一项（如两个页面都改了规则）时那一项整体退回 prev，对方的改动被一起抹掉。
    这次只调整了顺序的列表：之后没人再调整顺序时顺序也退回（别人新加的项按当前位置插回）；之后别人又调整过顺序的保留别人的顺序。
    同一个值两边都改了的，保留后来的（它会由那次保存自己的重载校验）。须在 LOCK 内调用"""
    if applied is None:
        save(prev)
        return
    cur = load()
    if cur == applied:
        save(prev)
        return
    save(_merge3(prev, applied, cur))


_MISSING = object()


def _merge3(p, a, c):
    """三方合并：撤销 p → a 这次修改，保留 a → c 之间别人的修改。返回撤销后的值（_MISSING 表示应删掉这一项）"""
    if c == a:
        return p
    if p == a:
        return c
    if isinstance(p, dict) and isinstance(a, dict) and isinstance(c, dict):
        out = dict(c)
        for k in set(p) | set(a) | set(c):
            v = _merge3(p.get(k, _MISSING), a.get(k, _MISSING), c.get(k, _MISSING))
            if v is _MISSING:
                out.pop(k, None)
            else:
                out[k] = v
        return out
    if isinstance(p, list) and isinstance(a, list) and isinstance(c, list):
        kp, ka, kc = _item_keys(p), _item_keys(a), _item_keys(c)
        if kp is not None and ka is not None and kc is not None:
            return _merge_list(p, a, c, kp, ka, kc)
    return c  # 同一个值两边都改了（或结构对不上）：保留后来的，不抹掉别人的保存


def _item_keys(lst):
    """列表各项的身份：带 name 的字典按名字、文本 / 数字按值。
    文本 / 数字重复出现时按「值 + 第几次出现」区分（同值的各项内容一样，认错了也不会把一项的内容换成另一项的）；
    带 name 的字典名字重复、或有分不清身份的项时返回 None（不逐项合并）"""
    keys, seen = [], {}
    for x in lst:
        if isinstance(x, dict) and isinstance(x.get("name"), str):
            k = ("n", x["name"])
            if k in seen:
                return None
            seen[k] = 1
        elif isinstance(x, (str, int, float)) and not isinstance(x, bool):
            v = ("v", type(x).__name__, x)
            n = seen.get(v, 0)
            seen[v] = n + 1
            k = v + (n,)
        else:
            return None
        keys.append(k)
    return keys


def _rel_order(keys, other):
    s = set(other)
    return [k for k in keys if k in s]


def _merge_list(p, a, c, kp, ka, kc):
    mp, ma = dict(zip(kp, p)), dict(zip(ka, a))
    seq, val = [], {}
    for k, x in zip(kc, c):
        if k in ma and k in mp:
            v = _merge3(mp[k], ma[k], x)
            if v is _MISSING:
                continue
        elif k in ma and x == ma[k]:
            continue  # 这次新加的、别人没再改：撤掉
        else:
            v = x  # 别人新加的，或这次加了之后又被别人改过
        seq.append(k)
        val[k] = v
    for i, k in enumerate(kp):  # 这次删掉的、当前也没有：按原来的位置放回（跟在原来前面那一项后面）
        if k in ma or k in val:
            continue
        pos = 0
        for j in range(i - 1, -1, -1):
            if kp[j] in val:
                pos = seq.index(kp[j]) + 1
                break
        seq.insert(pos, k)
        val[k] = mp[k]
    # 这次调整了顺序、之后没人再调整（当前共有项的相对顺序仍等于 applied 的）：顺序也退回 prev 的。
    # 改之前就有的项按 prev 的顺序排；别人新加的（prev 里没有）跟在当前列表里它前面那一项后面（加在末尾的仍在末尾），连续新加的保持在一起
    if _rel_order(kp, ka) != _rel_order(ka, kp) and _rel_order(kc, ka) == _rel_order(ka, kc):
        pos_p = {k: i for i, k in enumerate(kp)}
        out = [k for k in kp if k in val]
        last_old = max((i for i, k in enumerate(seq) if k in pos_p), default=-1)
        prev_k = None
        for i, k in enumerate(seq):
            if k not in pos_p:
                if i > last_old:
                    out.append(k)  # 加在末尾的（后面没有原有项）：仍放在末尾
                else:
                    out.insert(out.index(prev_k) + 1 if prev_k is not None else 0, k)
            prev_k = k
        seq = out
    return [val[k] for k in seq]



def _rollback(prev, applied=None):
    """data.json 恢复为 prev（见 _revert_data），并按它重写 honk 配置"""
    with LOCK:
        _revert_data(prev, applied)
        try:
            write_honk_config(load(), HONK_CONF)
        except Exception as e:  # 旧数据本身也生成不了：保留磁盘上原来的配置文件
            log_err("回滚后重写配置", e)


_TMP_SEQ = itertools.count(1)
RELOAD_TRIES = 3  # 校验期间配置又被改了：重新生成再校验，最后一次在锁内校验
STALE_TMP_AGE = 120


def clean_stale_tmp(now=None):
    """删掉上次没删成的临时配置（config.dae.newN）：重载中途面板被杀时 finally 来不及执行。
    只删 2 分钟前的，防别的进程（--gen 自检）正在写"""
    now = now or time.time()
    n = 0
    dr, base = os.path.split(HONK_CONF)
    try:
        names = os.listdir(dr)
    except OSError:
        return 0
    for f in names:
        if f.startswith(base + ".new") and f[len(base) + 4:].isdigit():
            fp = os.path.join(dr, f)
            try:
                if now - os.path.getmtime(fp) > STALE_TMP_AGE:
                    os.remove(fp)
                    n += 1
            except OSError:
                pass
    return n


def _same_file(a, b):
    try:
        with open(a, "rb") as fa, open(b, "rb") as fb:
            return fa.read() == fb.read()
    except OSError:
        return False


HUP_MEM_MARGIN = 96 << 10  # kB：热重载期间新旧两份运行时同时驻留，除了再装一份核心还要留的余量


def _kb(path, key):
    try:
        with open(path, encoding="utf-8", errors="ignore") as f:
            for ln in f:
                if ln.startswith(key + ":"):
                    return int(ln.split()[1])
    except (OSError, ValueError, IndexError):
        pass
    return None


def hup_mem_ok(pid=None):
    """热重载前的内存检查 → (够不够, 可用 kB, 核心常驻 kB)。
    honk-core 热重载先把新配置完整建好再切换，期间新旧两份同时在内存里，实测峰值约为常驻的 2 倍
    （1 GB 容器里常驻 430 MB、峰值 985 MB，撑爆内存）。可用内存装不下再一份核心时不该热重载：
    保存设置改走重启（先停旧进程，峰值只有一份）。读不到数据时不拦（v9.4.12）"""
    if pid is None:
        pids = core_procs()
        pid = pids[0] if len(pids) == 1 else None
    rss = _kb(f"/proc/{pid}/status", "VmRSS") if pid else None
    avail = _kb("/proc/meminfo", "MemAvailable")
    if rss is None or avail is None:
        return True, avail, rss
    return avail >= rss + HUP_MEM_MARGIN, avail, rss


# honk-core v0.1.0-beta.7 实测日志（mock 真二进制验证）：成功是
# 「SIGHUP reload request 1 applied outcome=Committed { generation: 1 }」（配置没变是 outcome=Noop），
# 拒绝是「reload rejected: changed fields require process restart」+「SIGHUP reload request 1 rejected」。
# v9.4.31 前只匹配「SIGHUP reload applied / committed」，与真日志对不上，热重载明明成功也判 timeout 去重启核心
HUP_OK_RE = re.compile(r"SIGHUP reload request \\d+ applied|SIGHUP reload (?:applied|committed)")
HUP_NO_RE = re.compile(r"SIGHUP reload request \\d+ rejected|reload rejected|SIGHUP refused|reload aborted|"
                       r"SIGHUP reload worker reconciliation failed|SIGHUP reload coordinator is unavailable")


def _core_generation():
    """核心当前运行时 generation（GET /configs 的 honk-diagnostics.generation，beta.7 实测：
    启动为 0，每次热重载提交新配置 +1，配置没变 Noop / 被拒绝不增，进程重启归 0）。
    拿不到（核心没应答 / 旧核心没这个字段）返回 None。走 core_json：127.0.0.1:9090 + Bearer 授权头"""
    j = core_json("/configs", timeout=3)
    try:
        return int(j["honk-diagnostics"]["generation"])
    except (TypeError, KeyError, ValueError):
        return None


def _hup_snippet(new):
    """timeout / rejected 时留证：只摘核心日志新增片段里的 reload 相关行（不带节点名等无关内容），截断防刷屏"""
    lines = [ln.strip()[-160:] for ln in new.splitlines()
             if re.search(r"SIGHUP|reload|Configuration|generation", ln, re.I)]
    return " | ".join(lines)[-220:] if lines else f"（新增 {len(new)} 字节，无 reload 相关行）"


def _hup(timeout=5, slow=30):
    """给运行中的 honk-core 发 SIGHUP 热重载新 config.dae，连接不中断 → 结果：
    applied（已切到新配置）/ rejected（核心拒绝，旧配置继续跑）/ lowmem（内存不够，没发信号）/
    nosig（核心不在或多进程，没发信号）/ timeout（发了信号但没等到结果）。
    以核心日志新增的结果行为准；看到「SIGHUP reload request」说明核心在处理，最长等 slow 秒
    （内存紧、规则多时重载要十几秒，以前只等 5 秒就当失败去重启，正在重载的和新起的叠加更吃内存）。
    日志没等到结果（timeout）时再用核心 Clash API 核对 generation：比发信号前大 = 新配置已提交，
    按 applied 处理不重启；没变 / 拿不到才算真 timeout（保守回退重启）。明确 rejected 直接回 rejected，
    不拿 generation 覆盖。timeout / rejected 都把日志新增片段记入面板日志留证（v9.4.32）"""
    pids = core_procs()
    if len(pids) != 1 or not core_alive():
        return "nosig"
    ok, avail, rss = hup_mem_ok(pids[0])
    if not ok:
        log_err("honk 热重载", f"可用内存 {avail >> 10} MB 不够再装一份核心（常驻 {rss >> 10} MB），不热重载")
        return "lowmem"
    try:
        pos = os.path.getsize(CORE_LOG)
    except OSError:
        pos = 0
    gen0 = _core_generation()  # 发信号前的 generation：timeout 时与之后比对，变大才证明新配置已提交
    try:
        os.kill(pids[0], signal.SIGHUP)
    except OSError:
        return "nosig"
    start = time.time()
    while True:
        try:
            with open(CORE_LOG, encoding="utf-8", errors="ignore") as f:
                f.seek(pos)
                new = f.read()
        except OSError:
            new = ""
        if HUP_NO_RE.search(new):
            log_err("honk 热重载", "核心拒绝热重载（rejected），日志片段：" + _hup_snippet(new))
            return "rejected"
        if HUP_OK_RE.search(new):
            return "applied" if core_alive() else "timeout"
        limit = slow if "SIGHUP reload request" in new else timeout
        if time.time() - start >= limit or not core_proc_alive():
            gen1 = _core_generation() if core_proc_alive() else None
            if gen0 is not None and gen1 is not None and gen1 > gen0 and core_alive():
                print(time.strftime("%F %T"),
                      f"[honk 热重载] 日志未确认但 generation {gen0}→{gen1}，新配置已生效，不重启核心", flush=True)
                return "applied"
            log_err("honk 热重载", f"热重载未确认（timeout，generation {gen0}→{gen1}），日志片段：" + _hup_snippet(new))
            return "timeout"
        time.sleep(0.1)


def _hot_reload(timeout=5):
    """_hup 的布尔版：只有确认 applied 才算成功，其余由调用方回退全量重启"""
    return _hup(timeout) == "applied"


def _reload_core(prev, force=False):
    """校验在锁外做（honk-core check 最长数十秒）；校验完再拿锁，版本没变才替换正式配置。
    新配置与磁盘上完全相同时跳过重启，连接不断。"""
    clean_stale_tmp()
    tmp = None
    unchanged = False
    suppressed = False
    snapshot_sid = None
    applied = None
    try:
        for i in range(RELOAD_TRIES):
            last = i == RELOAD_TRIES - 1
            with LOCK:
                d = load()
                applied = load()  # 生成配置可能改动 d：另留一份原样的，回滚时判断之后有没有别的保存
                if getattr(_RELOAD_ST, "stack", None):
                    _RELOAD_ST.stack[-1]["applied"] = applied
                ver = config_version()
                tmp = f"{HONK_CONF}.new{next(_TMP_SEQ)}"
                _text, _warn = build_honk(d)
                _set_warnings(_warn)
                os.makedirs(os.path.dirname(os.path.abspath(tmp)), exist_ok=True)
                _fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(_fd, "w", encoding="utf-8") as _f:
                    _f.write(_text)
                if last:
                    ok, err = check_honk_config(tmp)
            if not last:
                ok, err = check_honk_config(tmp)  # 锁外校验
            with LOCK:
                if not ok:
                    if prev is not None:
                        _revert_data(prev, applied)
                    return False, "配置校验失败，已撤销本次修改：" + err
                if config_version() != ver and not last:
                    os.remove(tmp)  # 校验期间 data.json 被改过：这份配置已过时，丢掉重来
                    tmp = None
                    continue
                if not force and _same_file(tmp, HONK_CONF):
                    os.remove(tmp)
                    tmp = None
                    unchanged = True
                    break
                if prev is None and not force and honk_config_suppressed(_text):
                    # 周期核对/自动更新生成的结果正是 deadman 已回滚的坏配置：
                    # 不重复应用形成抖动循环；手动保存（带 prev）/强制重载可重试
                    os.remove(tmp)
                    tmp = None
                    suppressed = True
                    break
                if os.path.isfile(HONK_CONF):
                    try:
                        # 替换前快照旧 config.dae + 修改前 data（prev），deadman 绑定这份
                        # 快照回滚；无 prev（周期核对等）时 data 与旧 config 不对应，如实标记
                        snapshot_sid = honk_snapshot("重载前", data=prev,
                                                     data_matches_config=prev is not None,
                                                     bind=True)
                    except Exception as e:
                        # 快照失败不吞掉退化到旧快照：中止应用，旧配置继续运行
                        log_err("honk 配置快照", e)
                        if prev is not None:
                            _revert_data(prev, applied)
                        return False, f"应用前快照失败，未应用新配置（旧配置继续运行）：{e}"
                os.replace(tmp, HONK_CONF)
                tmp = None
                break
    finally:
        if tmp:
            try:
                os.remove(tmp)
            except OSError:
                pass
    if unchanged:
        sync_mode()  # 配置没变也要对账模式：恢复备份/改模式后核心模式可能还停在旧值（以前这条路不 sync，分叉不自愈）
        return True, "配置无变化，未重载核心（连接不中断）"
    if suppressed:
        return True, "生成结果是上次应用不通、已自动回滚的配置，周期核对不再重复应用（手动保存或强制重载可重试）"
    if WD["manual_stop"]:  # 用户手动停止了核心：只写配置，不替用户把核心拉起来
        return True, "配置已保存；核心已手动停止，下次启动时生效"
    retest_soon()
    wd_hold(45, "honk 重载配置")
    hup = "force" if force else _hup()
    if hup == "applied":
        sync_mode()  # 热重载成功路径以前不 sync：模式分叉只能等下次完整重启才自愈
        wait_s = honk_deadman(snapshot_id=snapshot_sid)
        return True, "honk 配置已热重载（连接不中断，" + \\
            (f"{wait_s} 秒断网自动回滚保护中）" if wait_s else "断网回滚保护已关闭）")
    svc_restart(timeout=90, why="应用新配置：" + {"force": "要求完整重启", "lowmem": "内存不够热重载",
                                                  "rejected": "核心拒绝热重载", "nosig": "核心未运行",
                                                  "timeout": "热重载未确认"}.get(hup, hup))
    for _ in range(30):
        time.sleep(1)
        if core_alive():
            break
    else:
        if prev is not None:
            _rollback(prev, applied=applied)
            svc_restart(timeout=90, why="新配置启动失败，撤销修改")
            return False, "honk 启动失败，已撤销本次修改（完整日志见核心日志）"
        return False, "honk 30 秒内未响应（完整日志见核心日志）"
    sync_mode()
    wait_s = honk_deadman(snapshot_id=snapshot_sid)
    why = {"rejected": "本次改动含核心的重启级设置（如升级后首次应用、接口 / 原生接口设置变化），核心拒绝热重载，已完整重启一次，现有连接会重连",
           "lowmem": "可用内存不够热重载，已完整重启一次，现有连接会重连",
           "timeout": "热重载未确认，已完整重启一次，现有连接会重连"}.get(hup)
    return True, "honk 配置已重载" + (f"：{why}" if why else "") + \\
        (f"（{wait_s} 秒断网自动回滚保护中）" if wait_s else "（断网回滚保护已关闭）")


_CORE_MODE_CACHE = {"t": 0.0, "v": None}


def core_mode(max_age=5):
    """核心实际模式 rule/global/direct；核心不可达返回 None（未知，不假装与面板一致）。
    带短缓存：/api/state 每 15 秒轮询，不必每次都打核心"""
    now = time.time()
    if now - _CORE_MODE_CACHE["t"] < max_age:
        return _CORE_MODE_CACHE["v"]
    v = None
    try:
        cur = str((core_json("/configs", timeout=3) or {}).get("mode") or "").lower()
        v = cur if cur in ("rule", "global", "direct") else None
    except Exception:
        v = None
    _CORE_MODE_CACHE.update(t=now, v=v)
    return v


def _set_global_exit():
    """全局模式出口设为 🚀 节点选择当前选中（GLOBAL → proxy 组，跟着节点选择走）。
    以前切 global 只 PATCH mode，GLOBAL.now 是什么全凭核心缓存，可能与节点选择不一致。
    返回警告文本（空 = 成功）：Clash API 标准是 PUT /proxies/GLOBAL，不支持时再试 PATCH"""
    for method in ("PUT", "PATCH"):
        code, _raw = core(method, "/proxies/GLOBAL", {"name": G_SEL}, timeout=5)
        if code < 300:
            return ""
    return f"全局模式出口未能设为「{G_SEL}」当前节点（核心不支持或拒绝，HTTP {code}），全局流量可能走 GLOBAL 组原有选择，请在节点页确认"


def apply_mode(mode):
    """把模式真正切到核心并查返回值 → (ok, warnings)。
    PATCH /configs 失败（核心没运行/拒绝）ok=False，调用方必须回滚落盘、不许假成功；
    切 global 时另设 GLOBAL 出口，失败只警告（模式本身已切）"""
    mode = str(mode or "").lower()
    if mode not in ("rule", "global", "direct"):
        return False, ["模式无效"]
    code, _raw = core("PATCH", "/configs", {"mode": mode.capitalize()}, timeout=5)
    _CORE_MODE_CACHE["t"] = 0.0  # 模式刚变，缓存作废
    if code >= 300:
        return False, [f"切换核心模式失败（HTTP {code}，核心可能未运行）"]
    warns = []
    if mode == "global":
        w = _set_global_exit()
        if w:
            warns.append(w)
    return True, warns


def sync_mode():
    """把面板记录的代理模式对账到核心 → (ok, warnings)。
    config.dae 的 default_mode 固定 Rule，核心靠 cache_file 恢复旧模式，面板记录与核心实际会分叉；
    所有核心启动/热重载/恢复/看门狗路径都应调这里（reload_core 各路径、手动启停、定时重启、
    monitor_loop 周期对账）。核心不可达时 ok=False 但不抛异常，普通保存不因此失败；
    模式/暂停接口走 apply_mode 查返回值并回滚"""
    try:
        want = str(load().get("mode") or "rule").lower()
        if want not in ("rule", "global", "direct"):
            return False, ["面板记录的模式无效"]
        cur = core_mode(max_age=0)
        if cur is None:
            return False, ["核心不可达，模式未同步（核心启动后自动对账）"]
        if cur == want and want != "global":
            return True, []
        ok, warns = apply_mode(want)  # global 即使模式已对也要设 GLOBAL 出口
        if not ok:
            log_err("同步代理模式", warns[0] if warns else "PATCH 失败")
        return ok, warns
    except Exception as e:
        log_err("同步代理模式", e)
        return False, [str(e)[:200]]


def refresh_regions(periodic=False):
    """订阅节点变化后，地区分组可能变化：与当前配置不同就重新生成并重载。
    periodic=True 是监控的周期核对（v10.2.5 起与非周期同口径）：生成配置不再依赖
    评分/延迟，周期核对只有订阅节点/用户设置真变了才与当前配置不同、才重载；
    评分漂移不再换血热重载。订阅更新/用户保存照常立即生效"""
    if not core_alive():  # 核心没在运行（可能是手动停止）时不重载，免得把它拉起来
        return False, "核心未运行"
    provider_nodes(fresh=True)
    try:
        with open(HONK_CONF, encoding="utf-8") as f:
            cur = f.read()
    except OSError:
        cur = None
    new = build_honk(load())[0]
    if cur == new:
        return True, "节点与地区分组无变化"
    ok, msg = reload_core()
    return ok, "已按最新订阅节点更新配置" if ok else msg


def refresh_later(delay=8):
    """过一会儿按核心里最新的订阅节点名单再核对一次策略组（有变化才重载；核心没在运行时什么都不做）"""
    def run():
        try:
            refresh_regions()
        except Exception as e:
            print("refresh regions error", e, flush=True)
    t = threading.Timer(delay, run)
    t.daemon = True
    t.start()


def refresh_after_sub(name, wait=90):
    """新订阅加入后等面板下载完节点，再更新地区分组"""
    def run():
        end = time.time() + wait
        while time.time() < end:
            time.sleep(10)
            if name in provider_nodes(fresh=True):
                break
        try:
            refresh_regions()
        except Exception as e:
            print("refresh regions error", e, flush=True)
    threading.Thread(target=run, daemon=True).start()


def _link():
    # 唯一的延迟绑定：core.reload_core() 在重载后调用 latency.retest_soon() 触发补测，
    # 而 latency 的定时调度器又需要 core.refresh_regions() —— 真互递归，无法通过移动代码破环。
    global retest_soon
    from .latency import retest_soon
'''
_SRC['shunt.nodeprobe'] = '''"""逐个节点测速（/proxies/{节点}/delay），给整组测速结果不可靠的场合补测。

honk 的 /group/{组}/delay 应答里只列测通的节点：
缺席就是失败（全部失败回 504），不需要补测。

notify.check_nodes（全部超时告警前复核）、health.run_check（节点健康检查）、schedule 的定时测速、retest_soon（重载后补测）、
前端经 /api/core/group/…/delay 发起的整组测速（「全部测速」、组测速、概览测速）、订阅 healthcheck 共用这里的逻辑。

并发控制：所有调用方共用一个信号量（同时最多 PROBE_WORKERS 个单节点测速），同一节点同时只测一次（后到的等先到的结果）。
以前每个调用方各开 32 个线程：前端「全部测速」同时测 GLOBAL 与手动选择两个组、再赶上重载后补测，路由器上会叠到上百个并发测速。

honk 对 Clash API 的测速请求（/proxies/*/delay 与 /group/*/delay，每个请求算一个）同时最多受理 10 个
（honk-outbound alive/runner.rs run_external_probe：tasks.len() >= 10 → HealthCheckError::Busy），
超出的直接回 503「health probe capacity exhausted」——与真正的测速失败是同一个状态码。以前面板把它当成节点超时：
概览「测速」一次并发十几个组时，健康检查记失败天数、告警复核误报「全部超时」。现在：
- 整组测速经 group_delay() 走 _GROUP_SEM（GROUP_WORKERS 个），单节点测速走 _SEM（PROBE_WORKERS 个），合计不超过 honk 的 10 个；
- 503 的正文是核心忙 / 健康检查停止（重载中）时记「没有结论」（None），忙时稍等重试一次，不记失败
"""
import base64
import json
import socket
import threading
import time
from urllib.parse import quote, urlsplit

from contextlib import contextmanager

from .base import BUILTIN_POLICIES, G_MANUAL, mass_begin, mass_end, test_url
from .corehttp import core, core_json

PROBE_WORKERS = 8    # 逐个节点测速的全局并发上限（所有调用方合计，与 HonkLoom 对齐：Clash API delay 并发 8）
TCP_WORKERS = 12     # 核心不可用时 TCP 直连拨测的并发（与 HonkLoom 对齐）
TCP_TIMEOUT = 2.5    # TCP 直连拨测超时（秒，与 HonkLoom 对齐）
UDP_ONLY_SCHEMES = {"hysteria2", "hy2", "tuic", "juicity"}  # 纯 UDP 协议：TCP 拨不通不代表节点挂了
PROBE_BUDGET = 90    # 默认最多用多少秒（期间按「全节点测速中」登记，看门狗暂停判定）；必须小于 base.MASS_MAX_AGE
UI_BUDGET = 60       # 前端发起的整组测速 / 订阅 healthcheck 的补测上限（加上整组测速本身最多约 2 分钟）
GROUP_WORKERS = 2    # 整组测速（/group/*/delay）的全局并发上限；PROBE_WORKERS + GROUP_WORKERS ≤ honk 的 10 个外部测速名额
GROUP_WAIT = 90      # 整组测速排队最多等多久（秒）
HONK_PROBE_CAP = 10  # honk-core v0.1.0-beta.7 同时受理的 Clash API 测速请求数
_SEM = threading.BoundedSemaphore(PROBE_WORKERS)
_GROUP_SEM = threading.BoundedSemaphore(GROUP_WORKERS)
# honk 拒绝受理（不是节点的测速结果）：容量满、健康检查已停止（重载 / 关闭中）、测速被取消、工作线程失败
_CORE_BUSY = (b"capacity exhausted", b"health checks are stopped", b"drain timed out", b"worker failed", b"was cancelled")
_INFLIGHT = {}       # {节点: [Event, 结果]}：正在测的节点，后到的调用方等同一个结果
_INFLIGHT_LOCK = threading.Lock()
NON_NODE_TYPES = {"Direct", "Reject", "RejectDrop", "Pass", "Compatible", "Dns", "Block"}


def core_refused(code, raw):
    """503 应答是不是 honk 拒绝受理（核心忙 / 正在重载），而不是节点测速失败"""
    return code == 503 and any(k in (raw or b"") for k in _CORE_BUSY)


# honk 的 timeout 参数按阶段计（拨号、TLS / 协议握手、HTTP 各自最多 timeout），死节点一次测速实测可拖十几秒，
# 占着 10 个外部测速名额之一，整组补测、「全部测速」都被拖慢。面板侧给单节点测速设总截止：超过即判超时。
DELAY_CAP = 8


def delay_capped(code, raw):
    """core() 因面板侧截止（socket 超时）返回的 502：节点测速超时，而不是核心没应答"""
    return code == 502 and b"timed out" in (raw or b"")


def node_delay(name):
    """单节点测速：延迟毫秒（>0 可用）/ 0 超时或失败（504 超时、503 测速出错）/
    None 没有结论（核心没应答 502、节点已不在 404、核心忙或正在重载的 503、应答解析不了等）"""
    from .data import load
    path = f"/proxies/{quote(name, safe='')}/delay?url={quote(test_url(load()))}&timeout=5000"  # 跟随 groups_cfg 测速地址，与核心 tcp_check_url 同口径
    code, raw = core("GET", path, timeout=DELAY_CAP)
    if core_refused(code, raw) and b"capacity" in raw:  # 名额被别的客户端占满：稍等重试一次
        time.sleep(1.5)
        code, raw = core("GET", path, timeout=DELAY_CAP)
    if delay_capped(code, raw):  # 面板侧截止：死节点不再拖住整组补测和测速名额
        return 0
    if core_refused(code, raw):
        return None
    if code in (503, 504):
        return 0
    if code != 200:
        return None
    try:
        v = json.loads(raw).get("delay")
    except Exception:
        return None
    return v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else 0


def node_alive(name):
    """True 可用 / False 超时或失败 / None 没有结论"""
    v = node_delay(name)
    return None if v is None else v > 0


def _probe_shared(name, deadline):
    """受全局信号量限制的单节点测速；同一节点正在被别的调用方测时直接等它的结果。到 deadline 还没轮到 / 没测完返回 None"""
    with _INFLIGHT_LOCK:
        slot = _INFLIGHT.get(name)
        owner = slot is None
        if owner:
            slot = _INFLIGHT[name] = [threading.Event(), None]
    if not owner:
        slot[0].wait(max(0.0, deadline - time.monotonic()))
        return slot[1]
    try:
        left = deadline - time.monotonic()
        if left <= 0 or not _SEM.acquire(timeout=left):
            return None
        try:
            slot[1] = node_delay(name)
        finally:
            _SEM.release()
        return slot[1]
    finally:
        with _INFLIGHT_LOCK:
            _INFLIGHT.pop(name, None)
        slot[0].set()


@contextmanager
def probe_slot(wait=60):
    """占一个单节点测速名额（前端直接经 /api/core/proxies/<节点>/delay 测速时用）；等不到时 yield False"""
    got = _SEM.acquire(timeout=wait)
    try:
        yield got
    finally:
        if got:
            _SEM.release()


BUSY_BODY = json.dumps({"message": "测速任务排队超时（另有多组测速正在进行），请稍后再试"}, ensure_ascii=False).encode()


@contextmanager
def group_slot(wait=GROUP_WAIT):
    """占一个整组测速（/group/{组}/delay）名额：概览一次点十几个组、定时测速 / 健康检查 / 告警复核叠在一起时排队。
    等不到时 yield False（调用方按「核心忙、没有结论」处理，可回 503 + BUSY_BODY）"""
    got = _GROUP_SEM.acquire(timeout=wait)
    try:
        yield got
    finally:
        if got:
            _GROUP_SEM.release()


def probe_nodes(names, budget=PROBE_BUDGET, stop=None, progress=None):
    """并发逐个测速，返回 {节点: 延迟 | 0 | None}；预算内没测完的节点记 None（没有结论）。
    stop(节点, 结果) 返回真时提前结束（其余节点记 None）；progress(已完成数) 每测完一个调用一次"""
    names = list(dict.fromkeys(n for n in names if isinstance(n, str) and n))
    out = dict.fromkeys(names)
    if not names:
        return out
    tok = mass_begin()  # 测速期间核心负载高，看门狗暂停判定
    from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeout, as_completed  # 按需导入
    ex = ThreadPoolExecutor(min(PROBE_WORKERS, len(names)))
    deadline = time.monotonic() + budget
    try:
        futs = {ex.submit(_probe_shared, n, deadline): n for n in names}
        done = 0
        try:
            for f in as_completed(futs, timeout=budget):
                n = futs[f]
                try:
                    out[n] = f.result()
                except Exception:
                    out[n] = None
                done += 1
                if progress:
                    progress(done)
                if stop and stop(n, out[n]):
                    break
        except FuturesTimeout:
            pass  # 节点太多，预算内没测完：剩下的保持 None
        return out
    finally:
        ex.shutdown(wait=False, cancel_futures=True)
        mass_end(tok)


def confirm_all_down(members, budget=PROBE_BUDGET):
    """「全部超时」告警前逐个节点复核：True 全部失败 / False 有节点可用 / None 没有结论（核心重载中、预算内没测完）"""
    names = [m for m in members if isinstance(m, str) and m]
    if not names:
        return True
    res = probe_nodes(names, budget, stop=lambda n, v: bool(v))
    vals = list(res.values())
    if any(vals):
        return False
    return True if all(v == 0 for v in vals) else None


def fill_absent(results, budget=PROBE_BUDGET, progress=None):
    """整组测速的结果 {节点: 延迟(0=缺席/失败)} → 缺席的逐个补测。
    返回新的 {节点: 延迟}：测通的写延迟、确认失败的写 0，没有结论的节点不出现（本轮不记失败也不记成功）"""
    miss = [n for n, v in results.items() if not v]
    out = dict(results)
    if not miss:
        return out
    for n, v in probe_nodes(miss, budget, progress=progress).items():
        if v is None:
            out.pop(n, None)
        else:
            out[n] = v
    return out


def group_nodes(group):
    """组的直接成员里的节点（不含策略组、DIRECT / REJECT 等内置出站）；核心没应答或组不存在返回 None"""
    px = (core_json("/proxies", timeout=8) or {}).get("proxies")
    if not isinstance(px, dict) or not isinstance(px.get(group), dict):
        return None
    out = []
    for m in px[group].get("all") or []:
        p = px.get(m)
        if not isinstance(m, str) or m in BUILTIN_POLICIES or not isinstance(p, dict):
            continue
        if p.get("all") is not None or p.get("type") in NON_NODE_TYPES:
            continue
        out.append(m)
    return out


def manual_nodes(pg):
    """🖐️ 手动选择里的节点。v9.2.6 起这个组也含策略组（排在节点前），健康检查 / 全部节点测速
    只要节点：按 /proxies 的类型去掉策略组。核心没应答时退回组的 all（去掉 DIRECT 等内置出站）。
    /proxies 不列订阅里的节点，按「在 /proxies 里且不是组」取会丢掉订阅节点
    （只剩手动节点：健康检查报「手动选择组里没有节点」，手动节点不通就误报全部节点超时）。
    现在从组的 all 里只去掉 /proxies 认得的策略组和内置出站，不在 /proxies 里的成员按节点算"""
    allm = [m for m in ((pg.get("all") if isinstance(pg, dict) else None) or []) if isinstance(m, str) and m not in BUILTIN_POLICIES]
    px = (core_json("/proxies", timeout=8) or {}).get("proxies")
    if not isinstance(px, dict):
        return allm
    if not allm and isinstance(px.get(G_MANUAL), dict):  # 调用方没给组信息：用 /proxies 里的
        allm = [m for m in px[G_MANUAL].get("all") or [] if isinstance(m, str) and m not in BUILTIN_POLICIES]
    out = []
    for m in allm:
        p = px.get(m)
        if isinstance(p, dict) and (p.get("all") is not None or p.get("type") in NON_NODE_TYPES):
            continue
        out.append(m)
    return out


def fill_group(group, code, raw, budget=UI_BUDGET):
    """整组测速（/group/{组}/delay）的应答 → 缺席的节点逐个补测后，按同样格式（只列测通的）返回 (状态码, 应答)。
    整组测速本身失败（非 200）、组成员取不到时原样返回；补测后仍全部不通时与原来一样回 200 {}"""
    if code != 200:
        return code, raw
    try:
        data = json.loads(raw or b"{}")
    except Exception:
        return code, raw
    if not isinstance(data, dict):
        return code, raw
    nodes = group_nodes(group)
    if not nodes:
        return code, raw
    res = fill_absent({n: (data.get(n) if isinstance(data.get(n), int) and not isinstance(data.get(n), bool) else 0) for n in nodes}, budget)
    out = {k: v for k, v in data.items() if k not in res}  # 组成员里的策略组等：保留核心原来的结果
    out.update({k: v for k, v in res.items() if v and v > 0})
    return 200, json.dumps(out, ensure_ascii=False).encode()


def _node_endpoints(names):
    """节点名 → (scheme, host, port)：从面板数据收集的节点 URI 里取（vmess 在 base64 JSON 里）。
    取不到的节点不在结果里。只供 TCP 兜底拨测，不含凭据"""
    want = set(names)
    out = {}
    try:
        from .data import load
        from .honk import _honk_collect_nodes
        nodes = _honk_collect_nodes(load(), [])
    except Exception:
        return out
    for n in nodes:
        if n["name"] not in want and n["tag"] not in want:
            continue
        uri = n.get("uri") or ""
        scheme = uri.split("://", 1)[0].lower() if "://" in uri else ""
        host = port = None
        if scheme == "vmess":
            try:
                raw = uri[8:].split("#", 1)[0]
                raw += "=" * (-len(raw) % 4)
                j = json.loads(base64.b64decode(raw).decode("utf-8", "ignore"))
                host, port = j.get("add"), int(j.get("port") or 0)
            except Exception:
                host = port = None
        elif scheme:
            try:
                u = urlsplit(uri)
                host, port = u.hostname, u.port
            except ValueError:
                host = port = None
        if host and port:
            out[n["name"]] = (scheme, str(host), int(port))
            out.setdefault(n["tag"], out[n["name"]])
    return {k: v for k, v in out.items() if k in want}


def tcp_probe_nodes(names, endpoints=None):
    """核心不可用时的兜底测速（与 HonkLoom 对齐）：TCP 直连拨测节点服务器，并发 12、超时 2.5 秒。
    返回 {节点: {"delay": 毫秒|0|None, "udp_only": bool, "mode": "tcp"}}；
    hy2/tuic/juicity 是纯 UDP 协议，TCP 拨不通只标 udp_only，不判死。
    这是直连 RTT、不是经代理延迟：不写延迟缓存、不参与选节点，只作核心挂了时的参考"""
    names = list(dict.fromkeys(n for n in names if isinstance(n, str) and n))
    eps = endpoints if endpoints is not None else _node_endpoints(names)
    out = {n: {"delay": None, "udp_only": False, "mode": "tcp"} for n in names}
    todo = [n for n in names if n in eps]
    if not todo:
        return out
    from concurrent.futures import ThreadPoolExecutor

    def one(n):
        scheme, host, port = eps[n]
        t0 = time.monotonic()
        try:
            with socket.create_connection((host, port), timeout=TCP_TIMEOUT):
                pass
            return n, max(1, int((time.monotonic() - t0) * 1000)), False
        except OSError:
            return n, 0, scheme in UDP_ONLY_SCHEMES

    with ThreadPoolExecutor(min(TCP_WORKERS, len(todo))) as ex:
        for n, delay, udp_only in ex.map(one, todo):
            out[n] = {"delay": delay, "udp_only": udp_only, "mode": "tcp"}
    return out
'''
_SRC['shunt.yaml_lite'] = '''"""极简 YAML 读取（只为解析 Clash 订阅里的 proxies 列表；面板保持零依赖）"""
import copy, json, re

_LINE_RX = re.compile(r"\\r\\n|\\r|\\n")
_TRIM = "".join(map(chr, range(33))) + "\\x7f\\x85\\xa0\\u200b\\u2028\\u2029\\u3000\\ufeff"


def text_lines(text):
    """规则集 / 过滤列表 / 订阅文本按行拆开：\\r\\n、\\n、单独的 \\r（老 Mac 格式）都算换行，去掉开头的 BOM。
    不用 str.splitlines：它还会在 \\x0b \\x0c \\x1c-\\x1e \\x85 \\u2028 等字符处断行，把一条规则拆成两半；
    而 re.M 的「^」又只认 \\n，单独 \\r 换行的文件以前整份当成一行（「payload:」认不出、规则全部丢失）"""
    return _LINE_RX.split(text.lstrip("\\ufeff"))


def trim_line(s):
    """去掉行首尾的空白和控制字符（\\x00、BOM、零宽空格等）；行中间的原样保留"""
    return s.strip(_TRIM)
def _y_strip_comment(s):
    q = None
    for i, ch in enumerate(s):
        if q:
            if ch == q and (q == "'" or s[i - 1] != "\\\\"):
                q = None
        elif ch in "'\\"":
            q = ch
        elif ch == "#" and (i == 0 or s[i - 1] in " \\t"):
            return s[:i].rstrip()
    return s.rstrip()


# 凭据类字段：不加引号的值按原文保留（password: 12.50 / 0123 / true / 1:20 都是文本，不能变成数字、布尔）
RAW_KEYS = frozenset(("password", "uuid", "auth", "auth-str", "auth_str", "psk", "private-key", "private_key",
                      "public-key", "public_key", "short-id", "short_id", "obfs-password", "obfs_password",
                      "token", "username"))


def raw_key(k):
    return isinstance(k, str) and k.strip().lower() in RAW_KEYS


def _y_raw(s):
    """凭据字段的值：引号照常解析，不加引号的按原文保留；空、~、null 仍是空"""
    s = s.strip()
    if not s or s[0] in "'\\"" or s in ("~", "null", "Null", "NULL"):
        return _y_scalar(s)
    return s


def _y_scalar(s):
    s = s.strip()
    if not s:
        return None
    if s[0] == '"' and s.endswith('"') and len(s) > 1:
        try:
            return json.loads(s)
        except Exception:
            return s[1:-1]
    if s[0] == "'" and s.endswith("'") and len(s) > 1:
        return s[1:-1].replace("''", "'")
    low = s.lower()
    if low in ("true", "yes", "on"):
        return True
    if low in ("false", "no", "off"):
        return False
    if low in ("null", "~"):
        return None
    if re.fullmatch(r"[-+]?\\d+", s) and not (len(s.lstrip("+-")) > 1 and s.lstrip("+-")[0] == "0"):
        return int(s)
    if re.fullmatch(r"[-+]?\\d+\\.\\d+", s):
        return float(s)
    return s


def _y_flow(s, i=0):
    """解析 {..} / [..] 流式集合，返回 (值, 结束位置)"""
    def ws(i):
        while i < len(s) and s[i] in " \\t\\r\\n":
            i += 1
        return i

    def scalar(i, stops, raw=False):
        i = ws(i)
        if i < len(s) and s[i] in "'\\"":
            q = s[i]
            j = i + 1
            while j < len(s):
                if s[j] == q:
                    if q == "'" and j + 1 < len(s) and s[j + 1] == "'":
                        j += 2
                        continue
                    if q == '"' and s[j - 1] == "\\\\":
                        j += 1
                        continue
                    break
                j += 1
            return _y_scalar(s[i:j + 1]), j + 1
        j = i
        while j < len(s) and s[j] not in stops:
            if s[j] == ":" and "}" in stops and (j + 1 >= len(s) or s[j + 1] in " ,}"):
                break
            j += 1
        return (_y_raw if raw else _y_scalar)(s[i:j]), j

    def value(i, stops, raw=False):
        i = ws(i)
        if i < len(s) and s[i] in "{[":
            return _y_flow(s, i)
        return scalar(i, stops, raw)

    i = ws(i)
    if s[i] == "{":
        out, i = {}, i + 1
        while True:
            i = ws(i)
            if i >= len(s):
                raise ValueError("YAML 花括号未闭合")
            if s[i] == "}":
                return out, i + 1
            k, i = scalar(i, ",}")
            i = ws(i)
            v = None
            if i < len(s) and s[i] == ":":
                v, i = value(i + 1, ",}", raw_key(k))
            out[str(k)] = v
            i = ws(i)
            if i < len(s) and s[i] == ",":
                i += 1
    if s[i] == "[":
        out, i = [], i + 1
        while True:
            i = ws(i)
            if i >= len(s):
                raise ValueError("YAML 方括号未闭合")
            if s[i] == "]":
                return out, i + 1
            v, i = value(i, ",]")
            out.append(v)
            i = ws(i)
            if i < len(s) and s[i] == ",":
                i += 1
    return scalar(i, "")


FLOW_MAX = 200  # 一个流式集合最多跨这么多行，超过就当它没闭合，不再往后吞


def _y_depth(s):
    """括号深度变化：引号里的不算（引号只在值的开头才算引号，Bob's 这种普通文字里的撇号不算）"""
    q, n, prev = None, 0, ","
    for i, ch in enumerate(s):
        if q:
            if ch == q and (q == "'" or s[i - 1] != "\\\\"):
                q, prev = None, ch
            continue
        if ch in "'\\"" and prev in "{[,:":
            q = ch
        elif ch in "{[":
            n += 1
        elif ch in "}]":
            n -= 1
        if ch not in " \\t":
            prev = ch
    return n


_FLOW_KEY = re.compile(r"""^\\s*(?:-\\s+)*(?:(?:"(?:[^"\\\\]|\\\\.)*"|'[^']*'|[^\\s'"{}\\[\\],:#&*-][^:#]*?|-[^\\s:#][^:#]*?)\\s*:\\s+)?(?:&[^\\s{}\\[\\],]+\\s+)?""")
_ANCHOR = re.compile(r"^&([^\\s{}\\[\\],]+)(?:\\s+|$)")


def _y_flow_start(c):
    """行内流式集合（{..} / [..]）开始的位置：「- {a: 1}」「key: [a, b]」「[a]」；没有返回 -1"""
    m = _FLOW_KEY.match(c)
    i = m.end() if m else 0
    return i if c[i:i + 1] in ("{", "[") else -1


def yaml_lite(text):
    """块状 / 流式映射与列表、引号字符串、注释、锚点 &a / 别名 *a / 合并键 <<: *a（机场常用来复用节点参数）。
    以前不认锚点：「- &a {name: …}」整条被当成一个字符串、「- &a」后面的块状节点整段丢掉，没有 PyYAML 的设备上这些节点静默消失"""
    raw = []
    for line in text_lines(text.replace("\\t", "  ")):
        line = line.rstrip(_TRIM)
        if line.strip() in ("---", "...") or not line.strip() or line.lstrip().startswith("#"):
            continue
        raw.append(line)
    lines, buf, depth, nbuf = [], "", 0, 0
    for line in raw:  # 跨行的流式集合合并成一行
        c = _y_strip_comment(line)
        if buf:
            buf += " " + c.strip()
            depth += _y_depth(c)
            nbuf += 1
        else:
            st = _y_flow_start(c)
            if st < 0:  # 这一行没有流式集合（块状写法里的 HK[01 之类不算括号）
                lines.append((len(c) - len(c.lstrip(" ")), c.strip()))
                continue
            buf, depth, nbuf = c, _y_depth(c[st:]), 1
        # 以前每行都对整段已合并的内容重新去注释、数括号，且引号里的 [ 也计数：
        # 一个节点名带「[」就让后面所有行并成一行，2000 个节点要十几秒（平方级）。现在逐行累计，最多合并 FLOW_MAX 行
        if depth <= 0 or nbuf >= FLOW_MAX:
            lines.append((len(buf) - len(buf.lstrip(" ")), buf.strip()))
            buf = ""
    if buf:
        lines.append((len(buf) - len(buf.lstrip(" ")), buf.strip()))

    def split_kv(t):
        if t[:1] in "'\\"":
            q = t[0]
            j = t.find(q, 1)
            while q == '"' and j > 0 and t[j - 1] == "\\\\":
                j = t.find(q, j + 1)
            if j > 0 and t[j + 1:j + 2] == ":":
                return _y_scalar(t[:j + 1]), t[j + 2:].strip()
            return None
        m = re.match(r"^([^:{}\\[\\],]+?)\\s*:(?:\\s+(.*)|$)", t)
        return (m.group(1).strip(), (m.group(2) or "").strip()) if m else None

    anchors = {}

    def anchor(v):
        """去掉值开头的锚点 &a，返回 (锚点名或 None, 剩下的值)"""
        m = _ANCHOR.match(v)
        return (m.group(1), v[m.end():].strip()) if m else (None, v)

    def alias(v):
        if isinstance(v, str) and re.fullmatch(r"\\*[^\\s{}\\[\\],]+", v):
            return copy.deepcopy(anchors[v[1:]]) if v[1:] in anchors else v
        if isinstance(v, dict):
            return merge({k: alias(x) for k, x in v.items()})
        if isinstance(v, list):
            return [alias(x) for x in v]
        return v

    def merge(m):
        """<<: *a / <<: [*a, *b]：合并进来，自己写的键优先"""
        if "<<" not in m:
            return m
        src = m.pop("<<")
        out = {}
        for x in (src if isinstance(src, list) else [src]):
            if isinstance(x, dict):
                out.update({k: v for k, v in x.items() if k not in out})
        out.update(m)
        return out

    def inline(v, raw=False):
        name, v = anchor(v)
        if v.startswith(("{", "[")):
            r = alias(_y_flow(v)[0])
        elif v in ("|", ">", "|-", ">-"):
            r = ""
        elif raw and v and not v.startswith("*"):
            r = _y_raw(v)
        else:
            r = alias(_y_scalar(v)) if v else None
        if name:
            anchors[name] = r
        return r

    def block(i, ind):
        if i >= len(lines):
            return None, i
        if lines[i][1].startswith("- ") or lines[i][1] == "-":
            out = []
            while i < len(lines) and lines[i][0] == ind and (lines[i][1].startswith("- ") or lines[i][1] == "-"):
                rest = lines[i][1][1:].strip()
                name, rest = anchor(rest)
                if name and not rest:  # 「- &a」后面跟块状映射
                    if i + 1 < len(lines) and lines[i + 1][0] > ind:
                        v, i = block(i + 1, lines[i + 1][0])
                    else:
                        v, i = None, i + 1
                    anchors[name] = v
                    out.append(v)
                    continue
                if name:
                    rest = "&" + name + " " + rest  # 行内值：交给 inline 记录锚点
                    if not rest[len(name) + 2:].startswith(("{", "[")) and split_kv(rest[len(name) + 2:]) is not None:
                        rest = rest[len(name) + 2:]  # 「- &a key: v」锚点给整个映射：少见，按普通映射解析（锚点不记录）
                if not rest:
                    if i + 1 < len(lines) and lines[i + 1][0] > ind:
                        v, i = block(i + 1, lines[i + 1][0])
                    else:
                        v, i = None, i + 1
                    out.append(v)
                    continue
                kv = None if rest.startswith(("{", "[", "&")) else split_kv(rest)
                if kv is None:
                    out.append(inline(rest))
                    i += 1
                    continue
                sub = ind + len(lines[i][1]) - len(rest)
                lines[i] = (sub, rest)  # 「- key: v」等价于下一级映射的第一行
                v, i = block(i, sub)
                out.append(v)
            return out, i
        out = {}
        while i < len(lines) and lines[i][0] == ind and not lines[i][1].startswith("- "):
            kv = split_kv(lines[i][1])
            if kv is None:
                i += 1
                continue
            k, v = kv
            i += 1
            name, rest = anchor(v) if v else (None, v)
            if name and not rest:  # 「key: &a」后面跟块状值
                if i < len(lines) and (lines[i][0] > ind or (lines[i][0] == ind and lines[i][1].startswith("- "))):
                    out[str(k)], i = block(i, lines[i][0])
                else:
                    out[str(k)] = None
                anchors[name] = out[str(k)]
            elif v and v not in ("|", ">", "|-", ">-"):
                out[str(k)] = inline(v, raw_key(k))
            elif i < len(lines) and (lines[i][0] > ind or (lines[i][0] == ind and lines[i][1].startswith("- "))):
                if v in ("|", ">", "|-", ">-"):
                    parts = []
                    while i < len(lines) and lines[i][0] > ind:
                        parts.append(lines[i][1])
                        i += 1
                    out[str(k)] = ("\\n" if v.startswith("|") else " ").join(parts)
                else:
                    out[str(k)], i = block(i, lines[i][0])
            else:
                out[str(k)] = None
        return merge(out), i

    if not lines:
        return None
    return block(0, lines[0][0])[0]
'''
_SRC['shunt.subs'] = '''"""订阅：honk 不能自己拉取订阅，由面板下载、解析成节点后写进配置"""
import json, os, re, threading, time, urllib.request, urllib.error

from .errlog import log_err
from .base import CONF_DIR, DEFAULT_EXCLUDE, PANEL_DIR, dl_check, read_full
from .data import load, read_json, safe, write_json
from .links import b64d, parse_link
from .groups import PROV, rx, sub_cache_path
from .core_common import SUB_UA
from .yaml_lite import RAW_KEYS, text_lines, yaml_lite
from .sysopt import proxy_opener
from .notify import core_alive

_DEBUG_LOCK = threading.Lock()  # sub-debug.txt 并发写保护
SUBS_WAIT = 180  # 并发更新订阅整体最多等这么多秒
SUB_TIMEOUT = 20  # 单次订阅下载超时（秒，与 HonkLoom 对齐）
SUB_MAX = 5 << 20  # 订阅内容上限 5MB（与 HonkLoom 对齐）：超限明确报错保留旧节点，不静默截断解析出一半节点
# 订阅更新/保存/删除共用一把锁（schedule.SUB_LOCK 即此锁）：update_subs 持锁下载，
# drop_sub_cache（保存换链接/删除时清缓存）等更新结束再清，旧 URL 的结果不会在清缓存后又写回来。
# RLock：sub_job/手动更新已持锁时 update_subs 同线程重入不死锁；下载 worker 线程靠 _IN_UPDATE 标记识别
SUB_LOCK = threading.RLock()
_IN_UPDATE = threading.local()


_LOADER = None


def _yaml_loader():
    """PyYAML 的 SafeLoader，但凭据字段（password / uuid / short-id …）不加引号的值按原文当文本：
    safe_load 会把 password: 12.50 变成 12.5、0123 变成 83、true 变成 True、1:20 变成 80（YAML 1.1 六十进制）"""
    global _LOADER
    if _LOADER is None:
        import yaml

        class Loader(yaml.SafeLoader):
            def construct_mapping(self, node, deep=False):
                if isinstance(node, yaml.MappingNode):
                    for kn, vn in node.value:
                        if (isinstance(kn, yaml.ScalarNode) and isinstance(vn, yaml.ScalarNode) and vn.style is None
                                and str(kn.value).strip().lower() in RAW_KEYS
                                and vn.value not in ("", "~", "null", "Null", "NULL")):
                            vn.tag = "tag:yaml.org,2002:str"
                return super().construct_mapping(node, deep=deep)

        _LOADER = Loader
    return _LOADER


def _yaml_full(text):
    try:
        import yaml  # 设备装了 py3-yaml 就用完整解析器
        y = yaml.load(text, Loader=_yaml_loader())  # noqa: S506 - SafeLoader 子类
        return y if isinstance(y, dict) else None
    except ImportError:
        return None
    except Exception:
        return None


def _yaml_section(text, key):
    """取出顶层 key: 段落原文（到下一个顶层键为止）"""
    lines = text_lines(text.replace("\\t", "  "))
    out, on = [], False
    for ln in lines:
        top = ln[:1] not in ("", " ", "-", "#")
        if top:
            m = re.match(r"^[\\"']?([^:\\"']+)[\\"']?\\s*:", ln)
            on = bool(m and m.group(1).strip() == key)
            if on:
                out.append(f"{key}:" + ln.split(":", 1)[1])
            continue
        if on:
            out.append(ln)
    return "\\n".join(out) if out else ""


def _yaml_items(sec):
    """整段解析失败时，按列表项逐条解析，坏的跳过"""
    lines = text_lines(sec)[1:]
    ind = next((len(x) - len(x.lstrip(" ")) for x in lines if x.strip().startswith("-")), None)
    if ind is None:
        return []
    items, cur = [], []
    for ln in lines:
        if ln.strip().startswith("-") and len(ln) - len(ln.lstrip(" ")) == ind:
            if cur:
                items.append(cur)
            cur = [ln]
        elif cur:
            cur.append(ln)
    if cur:
        items.append(cur)
    out = []
    for it in items:
        try:
            v = yaml_lite("x:\\n" + "\\n".join(it))
            v = (v or {}).get("x")
            if isinstance(v, list) and v and isinstance(v[0], dict):
                out.append(v[0])
        except Exception as e:
            log_err("订阅节点解析（跳过一条）", e)
    return out


_ALIAS_RX = re.compile(r"(?:^|[\\s\\[{,:])\\*[^\\s{}\\[\\],]+")  # YAML 别名 *a


def sub_yaml(text):
    """Clash 订阅 → {"proxies": [...], "proxy-providers": {...}}，尽量容错"""
    y = _yaml_full(text)
    if y is not None:
        return {"proxies": y.get("proxies") or [], "proxy-providers": y.get("proxy-providers") or {}}
    res = {"proxies": [], "proxy-providers": {}}
    for key in ("proxies", "proxy-providers"):
        sec = _yaml_section(text, key)
        if not sec:
            continue
        v = None
        try:
            v = (yaml_lite(sec) or {}).get(key)
        except Exception:
            v = None
        if key == "proxies" and _ALIAS_RX.search(sec):
            # 节点引用了别名 *a：锚点常定义在 proxies 之外的顶层键里（x-common: &c …），只解析 proxies 段落时
            # 别名解析不出来，节点缺 type / server 被整条丢掉。这时按整份文本再解析一次，节点不少于段落解析的就用它
            try:
                vf = (yaml_lite(text) or {}).get(key)
            except Exception:
                vf = None
            if isinstance(vf, list) and len(vf) >= (len(v) if isinstance(v, list) else 0):
                v = vf
        if key == "proxies":
            n_items = sum(1 for x in text_lines(sec) if re.match(r"^\\s*-\\s", x))
            if not isinstance(v, list) or len(v) < n_items:
                alt = _yaml_items(sec)
                if len(alt) > len(v if isinstance(v, list) else []):
                    v = alt
            res[key] = v if isinstance(v, list) else []
        else:
            res[key] = v if isinstance(v, dict) else {}
    return res


def parse_sub_text(text, fetch=None, depth=0):
    """订阅内容 → Clash 风格节点列表。支持 Clash YAML、sing-box JSON、Base64 / 明文分享链接"""
    t = text.strip().lstrip("\\ufeff")
    if t.startswith("{"):
        try:
            j = json.loads(t)
            if isinstance(j, dict) and isinstance(j.get("outbounds"), list):
                # outbounds 里混了非对象元素时以前 o.get 抛 AttributeError（只捕获了 ValueError），整个订阅更新失败；tag 统一成文本
                return [{"_sb": o, "name": str(o["tag"]), "type": o.get("type")} for o in j["outbounds"]
                        if isinstance(o, dict) and o.get("type") not in ("selector", "urltest", "direct", "block", "dns")
                        and o.get("tag") and o.get("server")], []
        except ValueError:
            pass
    if re.search(r"(?m)^[\\"']?(proxies|proxy-providers)[\\"']?\\s*:", t):
        y = sub_yaml(t)
        ps = y.get("proxies") if isinstance(y.get("proxies"), list) else []
        # 名称统一成文本：YAML 里 name: 2024 会解析成数字，后面的筛选正则 / 去重遇到数字会抛 TypeError，整个订阅更新失败
        out = [dict(p, name=str(p["name"]).strip()) for p in ps
               if isinstance(p, dict) and p.get("name") not in (None, "") and p.get("type") and str(p["name"]).strip()]
        # 读不出来的条目计入「无法识别已跳过」：以前静默丢弃，节点少了也没有任何提示
        errs = [f"第 {i} 个节点无法识别" for i, p in enumerate(ps, 1)
                if not (isinstance(p, dict) and p.get("name") not in (None, "") and p.get("type") and str(p["name"]).strip())]
        pv = y.get("proxy-providers") if isinstance(y.get("proxy-providers"), dict) else {}
        # 聚合配置：由面板逐个下载 proxy-providers 展开
        for pname, prov in pv.items():
            if not isinstance(prov, dict) or not prov.get("url") or depth > 1 or fetch is None:
                continue
            try:
                sub, e2 = parse_sub_text(fetch(str(prov["url"])), fetch, depth + 1)
                names = {x["name"] for x in out}
                for x in sub:
                    if x["name"] in names:
                        x["name"] = f"{x['name']} [{pname}]"
                    out.append(x)
                errs += e2
            except Exception as e:
                errs.append(f"{pname}：{str(e)[:80]}")
        if out or ps or pv:
            return out, errs
        return [], errs or ["订阅是 Clash 配置，但没读到 proxies 节点"]
    body = t
    if "://" not in t:
        try:
            body = b64d(re.sub(r"\\s+", "", t))
        except Exception:
            body = ""
    out, errs = [], []
    for i, line in enumerate([x.strip() for x in text_lines(body) if re.match(r"^\\s*[A-Za-z][\\w+.\\-]*://", x)], 1):
        try:
            p = parse_link(line)
            p["name"] = (p.get("name") or f"{p['type']}-{p['server']}:{p['port']}").strip()
            out.append(p)
        except Exception as e:
            errs.append(f"第 {i} 条：{e}")
    return out, errs


def _sub_get(url, ua):
    """下载订阅里嵌套的 proxy-providers 地址：先代理后直连"""
    last = None
    for use_proxy in ((True, False) if core_alive() else (False,)):
        try:
            dl_check(url, via_proxy=use_proxy)  # SSRF 防护：直连时校验 DNS，走代理时由代理解析（字面内网 IP 永远拦截）
        except IOError as e:
            last = e
            continue
        req = urllib.request.Request(url, headers={"User-Agent": ua})
        try:
            with proxy_opener(use_proxy).open(req, timeout=SUB_TIMEOUT) as r:
                raw = read_full(r, SUB_MAX + 1)
                if len(raw) > SUB_MAX:
                    raise IOError("订阅内容超过 5MB 上限，已保留上次的节点")
                return raw.decode("utf-8", "ignore")
        except Exception as e:
            last = e
    raise IOError(str(last)[:120])


def _sub_still_current(s):
    """下载期间订阅是否已被保存改掉/删除：data 里同名订阅的 url/filter/exclude 与本次下载用的不一致，
    本次结果就是旧链接/旧筛选的，不能写缓存冒充新结果。data 里一个订阅都没有时（离线/单测直调）不拦"""
    try:
        subs = [x for x in load().get("subs") or [] if isinstance(x, dict)]
    except Exception:
        return True
    if not subs:
        return True
    cur = next((x for x in subs if x.get("name") == s.get("name")), None)
    if cur is None:
        return False
    return (str(cur.get("url") or "") == str(s.get("url") or "")
            and (cur.get("filter") or "") == (s.get("filter") or "")
            and (cur.get("exclude", DEFAULT_EXCLUDE) or "") == (s.get("exclude", DEFAULT_EXCLUDE) or ""))


def _sub_nodes_save(s, nodes, errs, info, ua, note="", updated=None):
    """按订阅的筛选 / 排除过滤后写入面板缓存；返回 (节点数, 消息)。
    过滤后 0 个节点按失败抛 IOError、保留旧缓存（以前写空缓存报成功，组变空且不重试）；
    updated 缺省为现在，旧缓存兜底时传旧文件时间，不冒充刚更新过"""
    flt, exc = s.get("filter") or "", s.get("exclude", DEFAULT_EXCLUDE) or ""
    rf, re_ = rx(flt) if flt else None, rx(exc) if exc else None
    kept = [p for p in nodes if (not rf or rf.search(p["name"])) and not (re_ and re_.search(p["name"]))]
    if not kept:
        raise IOError(f"订阅解析出 {len(nodes)} 个节点，但按筛选/排除规则过滤后剩 0 个"
                      "（检查筛选/排除正则，或机场改名命中了排除词），已保留上次的节点")
    if not _sub_still_current(s):
        raise IOError("订阅在下载期间已被修改或删除，本次旧结果已丢弃")
    nodes = kept
    ui = {}
    for part in info.split(";"):
        k, _, v = part.strip().partition("=")
        if k in ("upload", "download", "total", "expire") and v.strip().isdigit():
            ui[k.capitalize()] = int(v)
    write_json(sub_cache_path(s["name"]), {"name": s["name"], "updated": int(updated or time.time()), "nodes": nodes,
                                           "info": ui, "skipped": len(errs), "ua": ua})
    return len(nodes), note + f"{len(nodes)} 个节点" + (f"（{len(errs)} 条无法识别已跳过）" if errs else "")


def _legacy_cache_fallback(s, ua):
    """所有 UA 都没解析出节点时，用旧版下载的 ./providers/<名>.yaml 兜底（从旧核心迁移时用得上）。
    只在面板还没有这个订阅的缓存、或旧缓存比面板缓存新时才用：
    「更新」一直显示成功、节点却一直是旧的。返回 (节点, 错误, 旧文件 mtime) 或 None"""
    cache = os.path.join(CONF_DIR, "providers", safe(s["name"]) + ".yaml")
    try:
        mt = os.path.getmtime(cache)
    except OSError:
        return None
    try:
        if os.path.getmtime(sub_cache_path(s["name"])) >= mt:
            return None
    except OSError:
        pass
    try:
        with open(cache, encoding="utf-8", errors="ignore") as f:
            nodes, errs = parse_sub_text(f.read(), lambda u, _ua=ua: _sub_get(u, _ua))
    except (OSError, ValueError):
        return None
    return (nodes, errs, int(mt)) if nodes else None


def fetch_sub(s, gh=""):
    """下载并解析一个订阅，写入缓存；返回 (节点数, 消息)。
    依次试 SUB_UA 里的每个 UA（每个 UA 先代理后直连），第一个解析出节点的结果写入缓存；
    全部失败时抛 IOError，面板缓存里上次的节点保持不变（不会把旧节点当成这次更新的结果报成功）"""
    panel = s.get("panel") or {}
    if panel.get("token"):  # 面板账号绑定的订阅：先刷新订阅地址（token 可能轮换）；登录过期时直接失败，保留旧节点
        from .panellogin import PanelExpiredError, refresh_subscribe_url
        try:
            refresh_subscribe_url(s)
        except PanelExpiredError as e:
            raise IOError(str(e) + "（已保留上次的节点）")
    last = ""
    for ua in SUB_UA:
        try:
            data = None
            for use_proxy in ((True, False) if core_alive() else (False,)):
                try:
                    dl_check(s["url"], via_proxy=use_proxy)  # SSRF 防护：直连时校验 DNS，走代理时由代理解析（字面内网 IP 永远拦截）
                except IOError as e:
                    last = str(e)[:150]
                    continue
                # 每次新建 Request：走代理失败后 urllib 已把代理地址写进 Request，复用会让「直连重试」仍然连到代理
                req = urllib.request.Request(s["url"], headers={"User-Agent": ua})
                try:
                    with proxy_opener(use_proxy).open(req, timeout=SUB_TIMEOUT) as r:
                        data = read_full(r, SUB_MAX + 1)
                        if len(data) > SUB_MAX:
                            raise IOError("订阅内容超过 5MB 上限")
                        info = r.headers.get("subscription-userinfo") or ""
                    break
                except Exception as e:
                    last = str(e)[:150]
            if data is None:
                continue
            nodes, errs = parse_sub_text(data.decode("utf-8", "ignore"), lambda u, _ua=ua: _sub_get(u, _ua))
            if not nodes:
                last = "没有解析出节点" + ("：" + errs[0] if errs else "")
                try:  # 留一份原文方便排查（只保留最近一次）；原文含节点密码，600 权限
                    with _DEBUG_LOCK:
                        dbg = os.path.join(PANEL_DIR, "sub-debug.txt")
                        with open(dbg, "wb") as f:
                            f.write(data[:2 << 20])
                        os.chmod(dbg, 0o600)
                except OSError:
                    pass
                continue  # 换下一个 UA 再试（机场常按 UA 返回不同格式）
            return _sub_nodes_save(s, nodes, errs, info, ua)
        except Exception as e:
            last = str(e)[:150]
    fb = _legacy_cache_fallback(s, SUB_UA[0])
    if fb is not None:
        # 兜底写缓存但 updated 用旧文件时间：不刷新成「刚更新过」，间隔/去重不会把真更新推迟；
        # 过滤后 0 节点时 _sub_nodes_save 抛错按失败处理，旧面板缓存保留
        return _sub_nodes_save(s, fb[0], fb[1], "", "",
                               f"订阅这次没有解析出节点（{(last or '下载失败')[:80]}），暂用旧版下载的缓存：",
                               updated=fb[2])
    raise IOError((last or "下载失败") + ("（已保留上次的节点）" if os.path.isfile(sub_cache_path(s["name"])) else ""))


def _cached_names(name):
    """面板缓存里某订阅的节点名列表（没有缓存时 None）：更新前后对比，节点没变时在结果里注明"""
    try:
        with open(sub_cache_path(name)) as f:
            return [str(p.get("name") or "") for p in json.load(f).get("nodes") or [] if isinstance(p, dict)]
    except (OSError, ValueError, AttributeError):
        return None


_SUBDL = {}  # 订阅名 → 正在下载它的线程（上一次 update_subs 超时返回后线程可能还在跑）
_SUBDL_LOCK = threading.Lock()
SUBDL_WORKERS = 4  # 同时下载 / 解析的订阅数上限：每个订阅下载时最多 5MB 原文 + 解码文本 + 解析出的节点，十几个订阅同时进行时峰值内存成倍上涨
_SUBDL_SEM = threading.BoundedSemaphore(SUBDL_WORKERS)


def drop_sub_cache(name):
    """订阅地址变化/删除时清掉面板订阅缓存，避免旧节点继续被用。
    持 SUB_LOCK 等正在进行的更新结束再清（保存/删除与定时更新竞态：不清在更新写回之前，
    旧 URL 节点会被当成新订阅结果）；更新 worker 线程内调用（面板绑定订阅换地址）直接清，不等自己"""
    if getattr(_IN_UPDATE, "v", False) or SUB_LOCK._is_owned():
        _drop_sub_cache(name)
        return
    if SUB_LOCK.acquire(timeout=SUBS_WAIT + 120):
        try:
            _drop_sub_cache(name)
        finally:
            SUB_LOCK.release()
    else:  # 更新卡死超限：仍清掉，迟到写回由 _sub_still_current 拦（订阅已改/删时丢弃）
        log_err("清订阅缓存", IOError(f"等订阅更新结束超时，强制清缓存：{name}"))
        _drop_sub_cache(name)


def _drop_sub_cache(name):
    try:
        os.remove(sub_cache_path(name))
    except OSError:
        pass
    try:
        from .groups import PROV
        PROV.update(t=0, data=None)
    except Exception:
        pass


def update_subs(names=None, d=None):
    """并发更新订阅：每个订阅一个线程（单个订阅仍串行走 UA/代理/直连回退），整体耗时取决于最慢的一个。
    同一个订阅正在被另一次更新下载（定时 / 自动 / 手动 / 编辑订阅同时触发，或上次超时的线程还没结束）时
    不再起第二个下载线程：等那一次的结果（以前两个线程同时拉同一个订阅、先后覆盖同一个缓存文件）。
    全程持 SUB_LOCK：保存/删除的 drop_sub_cache 会等本次更新写完再清，不竞态"""
    with SUB_LOCK:
        return _update_subs_locked(names, d)


def _update_subs_locked(names=None, d=None):
    d = d or load()
    gh = d.get("gh_proxy") or ""
    subs = [s for s in d["subs"] if not names or s["name"] in names]
    ok, bad = [], []
    res_lock = threading.Lock()
    t0 = int(time.time())

    def one(s):
        _IN_UPDATE.v = True
        try:
            with _SUBDL_SEM:
                before = _cached_names(s["name"])
                n, msg = fetch_sub(s, gh)
            if before and before == _cached_names(s["name"]):
                msg += "（节点与上次相同）"
            with res_lock:
                ok.append(f"{s['name']}：{msg}")
        except Exception as e:
            with res_lock:
                bad.append(f"{s['name']}：{e}")
        finally:
            _IN_UPDATE.v = False
            with _SUBDL_LOCK:
                if _SUBDL.get(s["name"]) is threading.current_thread():
                    _SUBDL.pop(s["name"], None)

    ths = []
    with _SUBDL_LOCK:
        for s in subs:
            t = _SUBDL.get(s["name"])
            if t is not None and t.is_alive():
                ths.append((s, t, True))
                continue
            t = threading.Thread(target=one, args=(s,), daemon=True)  # 超时返回后仍在下载的线程不挡面板退出
            _SUBDL[s["name"]] = t
            ths.append((s, t, False))
    for s, t, shared in ths:
        if not shared:
            t.start()
    end = time.time() + SUBS_WAIT  # 整体最多等 SUBS_WAIT 秒（以前逐个 join(180)，几个订阅都卡住时要等 N×180 秒）
    for _, t, _ in ths:
        t.join(max(0.1, end - time.time()))
    with res_lock:  # 超时还没结束的线程之后再写结果也不影响这里返回的快照
        ok_out = list(ok)
        bad_out = list(bad) + [f"{s['name']}：下载超时" for s, t, shared in ths if t.is_alive() and not shared]
    for s, t, shared in ths:  # 等的是另一次更新的下载：按缓存是否刷新判断成败
        if not shared:
            continue
        c = read_json(sub_cache_path(s["name"]), {}) or {}
        if t.is_alive():
            bad_out.append(f"{s['name']}：另一次更新正在下载这个订阅，还没结束")
        elif int(c.get("updated") or 0) >= t0 - 1 and c.get("nodes"):
            ok_out.append(f"{s['name']}：{len(c['nodes'])} 个节点（与同时进行的另一次更新合并）")
        else:
            # 另一次更新失败/结果因订阅被编辑而丢弃：按当前配置自己再拉一次，
            # 不把旧链接的失败报给刚保存的新订阅
            cur = next((x for x in load().get("subs") or []
                        if isinstance(x, dict) and x.get("name") == s["name"]), None)
            if cur is None:
                bad_out.append(f"{s['name']}：订阅已被删除")
                continue
            t2 = threading.Thread(target=one, args=(cur,), daemon=True)
            with _SUBDL_LOCK:
                _SUBDL[s["name"]] = t2
            t2.start()
            t2.join(max(0.1, end - time.time()))
            with res_lock:
                ok_out[:] = list(ok)
                bad_out[:] = [x for x in bad_out if not x.startswith(s["name"] + "：下载超时")] + \\
                    [x for x in bad if x not in bad_out]
            if t2.is_alive():
                bad_out.append(f"{s['name']}：下载超时")
    # 只让缓存过期、保留旧名单：下次 provider_nodes 拿新名单与它比较，有变化才能推进 provider_rev()。
    # 订阅更新出新地区后，/api/state 的策略组名单
    # （策略下拉框、按设备分流目标）一直按旧缓存返回，直到下次改设置
    PROV["t"] = 0
    return ok_out, bad_out


'''
_SRC['shunt.panellogin'] = '''"""Xboard / V2Board 面板账号登录：用面板账号拉取订阅地址。

- 两套面板同一套接口，不用区分（type 字段只做展示）：
  POST {host}/api/v1/passport/auth/login，JSON {email, password} → data.auth_data（Xboard 回 status=success、auth_data 为「Bearer xxx」；
  V2Board 没有 status、auth_data 是 JWT）
  GET  {host}/api/v1/user/getSubscribe，头 Authorization: {auth_data}（原样）→ data.subscribe_url（绝对地址，直接用）
  GET  {host}/api/v1/user/info → 流量 / 到期信息（尽力而为，拿不到不影响登录）
- 密码绝不存储、不记日志；只存 token。
- 面板绑定的订阅更新时：先用存的 token 重新调 getSubscribe 刷新订阅地址（token 可能轮换），再拉取；
  401 / 带 token 的 403（过期）时保留旧节点并报「面板登录已过期，请重新登录」，不清空节点。
- 面板 host 过 dl_check 做 SSRF 防护（与订阅下载同一口径）。
"""
import json, urllib.request, urllib.error

from .base import dl_check
from .data import update
from .errlog import log_err
from .subs import drop_sub_cache

PANEL_TYPE = "Xboard / V2Board"


class PanelExpiredError(Exception):
    """面板登录已过期（token 失效，需重新登录）"""


def _api(host, path, token=None, data=None, timeout=15):
    """调面板 API，返回解析后的 JSON。401 直接抛 PanelExpiredError；其他失败按直连/代理换路重试一次后抛 IOError"""
    from .notify import core_alive
    from .sysopt import proxy_opener
    url = host.rstrip("/") + path
    dl_check(url)  # SSRF 防护：面板地址也必须是公网地址
    last = None
    for use_proxy in ((True, False) if core_alive() else (False, True)):
        # 每次新建 Request：走代理失败后 urllib 已把代理地址写进 Request，复用会让「直连重试」仍然连到代理
        body = json.dumps(data).encode() if data is not None else None
        headers = {"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"}
        if token:
            headers["Authorization"] = auth_header(token)
        req = urllib.request.Request(url, data=body, headers=headers, method="POST" if data is not None else "GET")
        try:
            with proxy_opener(use_proxy).open(req, timeout=timeout) as r:
                j = json.loads(r.read().decode("utf-8", "ignore") or "{}")
            if not isinstance(j, dict):  # 面板回了数组/字符串等非对象 JSON：以前调用方 .get 抛 AttributeError 变 500
                raise IOError("面板返回格式不正确（不是 JSON 对象），请确认面板地址是否正确")
            return j
        except urllib.error.HTTPError as e:
            msg = _err_message(e)
            # 401 / 带 token 的 403：Xboard / V2Board 的用户接口登录失效时回 403「未登录或登陆已过期」（以前只认 401，过期当成网络错误）
            if e.code == 401 or (token and e.code == 403):
                raise PanelExpiredError("面板登录已过期，请重新登录")
            if msg and e.code < 502:  # 面板明确回了错误原因（密码错误、账号被封、密码错误次数过多……）：直接报，不再换路重试
                raise IOError(msg[:150])
            last = e
        except Exception as e:
            last = e
    raise IOError(f"请求面板失败：{last}"[:150])


def auth_header(token):
    """Authorization 头：Xboard 的 auth_data 已是「Bearer xxx」原样发送；V2Board 的 auth_data 是 JWT，中间件直接解密头的值，
    不能再加 Bearer 前缀（以前一律加「Bearer 」，V2Board 每个用户接口都 403）"""
    return str(token or "").strip()


def _err_message(e):
    """面板错误响应里的 message（Xboard {"status":"fail","message":…}、V2Board abort(500, …) 的 {"message":…}）"""
    try:
        j = json.loads(e.read().decode("utf-8", "ignore") or "{}")
    except Exception:
        return ""
    m = j.get("message") if isinstance(j, dict) else ""
    return str(m).strip() if isinstance(m, str) else ""


def get_subscribe_url(host, token):
    """调 getSubscribe 拿订阅地址（绝对地址，直接用，不要自己拼）"""
    j = _api(host, "/api/v1/user/getSubscribe", token=token)
    data = j.get("data") if isinstance(j.get("data"), dict) else {}
    url = str(data.get("subscribe_url") or "").strip()
    if not url.startswith("http"):
        raise ValueError("面板没有返回有效的订阅地址")
    return url


def get_user_info(host, token):
    """流量 / 到期信息（尽力而为）：返回 {} 也不影响登录"""
    try:
        d = _api(host, "/api/v1/user/info", token=token).get("data")
        d = d if isinstance(d, dict) else {}
    except Exception:
        return {}
    return {k: d[k] for k in ("transfer_enable", "u", "d", "expired_at", "plan_id", "money") if k in d}


def panel_login(host, email, password):
    """登录面板账号。返回 (订阅地址, 面板信息 dict)。密码只用来登录，不存储、不记日志"""
    host = (host or "").strip().rstrip("/")
    if not host.startswith(("http://", "https://")):
        raise ValueError("面板地址应以 http:// 或 https:// 开头")
    if not email or not password:
        raise ValueError("请填写邮箱和密码")
    j = _api(host, "/api/v1/passport/auth/login", data={"email": email, "password": password})
    # Xboard 回 {"status":"success","data":{…}}；V2Board 只回 {"data":{…}}，没有 status（以前要求 status=success，V2Board 一律「登录失败」）
    data = j.get("data") if isinstance(j, dict) else None
    if str(j.get("status") or "success") != "success" or not isinstance(data, dict):
        raise ValueError(str(j.get("message") or "登录失败")[:120])
    token = str(data.get("auth_data") or "").strip()
    if not token:
        raise ValueError("登录成功但没有返回 token")
    url = get_subscribe_url(host, token)
    return url, {"host": host, "token": token, "type": PANEL_TYPE, "info": get_user_info(host, token)}


def refresh_subscribe_url(s):
    """刷新面板绑定订阅的地址：token 可能轮换，先用存的 token 重新调 getSubscribe。
    返回 True（地址变了）/ False（没变）。登录过期抛 PanelExpiredError；其他网络错误只记日志、沿用旧地址"""
    panel = s.get("panel") or {}
    token, host = panel.get("token"), panel.get("host")
    if not token or not host:
        return False
    try:
        url = get_subscribe_url(host, token)
    except PanelExpiredError:
        raise
    except Exception as e:
        log_err("面板订阅刷新", e)
        return False
    if url and url != s.get("url"):
        name = s["name"]

        def fn(d):
            for x in d["subs"]:
                if x["name"] == name:
                    x["url"] = url
        update(fn)
        drop_sub_cache(name)  # 缓存按旧链接存着，换地址后不能再用
        s["url"] = url
        return True
    return False
'''
_SRC['shunt.panel_update'] = '''"""面板在线更新"""
import hashlib, os, re, shlex, shutil, time, urllib.request, urllib.error

from .errlog import log_err
from .base import BASE, PANEL_VERSION, SYSTEMD, UA, UPD_STATE, dl_check, local_file, read_full, upd_begin, upd_busy_msg
from .core_update import core_alive, gh_api, gh_mode, gh_order, GhRateLimit, open_url
from .sysopt import proxy_opener, sh
from .https import restart_self
from .update_guard import start_update_guard
PANEL_RAW = os.environ.get("PANEL_RAW", "https://raw.githubusercontent.com/Skycnhe/Shunt-release/shunt")
CHANNELS = ("stable", "preview", "honk")  # 更新通道：正式版 / 预览版（<分支>-preview）/ honk 实验版（<分支>-honk）
CHANNEL = {"v": "stable"}  # panel_raw() 不带参数时的默认通道（兼容旧调用）；self_update 按参数传通道，不再改这个全局值（以前出错后会一直停在预览）
SUMS_FILE = "SHA256SUMS"  # v9.2.2：tools/publish.sh 在发布分支里生成的 SHA-256 清单，GitHub API 限流 / 不通时用它校验
RAW_HOST = "https://raw.githubusercontent.com/"
PU_MAX = 4 << 20  # 单个面板文件的上限（server.py 约 1 MB）


def pu_read(r, limit):
    """读完整个响应：连接中途断开（没收满 Content-Length）或超过上限时抛 IOError。
    v9.2.4：以前 r.read(limit) 遇到这两种情况都静默返回前半截，「未校验」更新时半截的脚本 / 图标照样被装上"""
    data = read_full(r, limit + 1)
    if len(data) > limit:
        raise IOError(f"文件超过 {limit >> 20} MB 上限")
    return data


def panel_raw(channel=None):
    """某个通道的面板文件地址（分支目录）：预览版是正式版分支名加 -preview（已经以 -preview 结尾时不再重复加）"""
    ch = CHANNEL["v"] if channel is None else channel
    base = PANEL_RAW.strip().rstrip("/")
    if ch == "preview" and not base.endswith("-preview"):
        base += "-preview"
    elif ch == "honk" and not base.endswith("-honk"):
        base += "-honk"
    return base


def raw_parts(raw):
    """拆出 (加速前缀, 仓库, 分支)：PANEL_RAW 可以是 https://ghfast.top/https://raw.githubusercontent.com/o/r/br 这种带加速前缀的写法；
    不是 raw.githubusercontent.com 地址（自建镜像等）时返回 ("", "", "")"""
    m = re.match(r"^(.*?)https://raw\\.githubusercontent\\.com/([\\w.\\-]+/[\\w.\\-]+)/(.+?)/*$", raw or "")
    if not m:
        return "", "", ""
    return m.group(1), m.group(2), m.group(3)


UPD_FILES = ["server.py", "index.html", "selftest.sh", "init.d/shunt", "init.d/shunt-core", "systemd/shunt-core.sh"]
UPD_LIST = "update-files.txt"  # 仓库里的部署文件清单：以后增减文件只改清单，不用再改更新程序


def _detect_platform():
    """本机服务平台：systemd（Debian/Ubuntu）/ openrc（Alpine）/ ""（判定不了，如开发机）。
    以实际安装的服务文件为准：装了 systemd 单元就是 systemd，装了 init.d 脚本或 Alpine 就是 OpenRC"""
    if SYSTEMD or os.path.isfile("/etc/systemd/system/shunt-core.service"):
        return "systemd"
    if os.path.isfile("/etc/init.d/shunt-core") or os.path.isfile("/etc/alpine-release"):
        return "openrc"
    if os.path.isdir("/run/systemd/system"):
        return "systemd"
    return ""


def applicable_files(flist, platform=None):
    """只保留本平台实际安装的文件：Alpine 不装 systemd/*、Debian 不装 init.d/*，
    本地不存在的非本平台文件不能算「有变更」（同版本误报有更新的根因）。
    平台判定不了时原样返回（开发机 / 未知环境不漏文件）"""
    plat = _detect_platform() if platform is None else platform
    if plat == "openrc":
        return [f for f in flist if not f.startswith("systemd/")]
    if plat == "systemd":
        return [f for f in flist if not f.startswith("init.d/")]
    return list(flist)


def remote_file_list(gh, commit, shas, algo="git", raw=None):
    """读取仓库里的部署文件清单（必须通过校验：GitHub 的 blob SHA1 或 SHA256SUMS）；没有或拿不到校验值时用内置列表"""
    if not shas or UPD_LIST not in shas:
        return list(UPD_FILES)
    raw = fetch_raw(UPD_LIST, gh, commit, shas[UPD_LIST], algo=algo, raw=raw).decode("utf-8", "replace")
    out = []
    for ln in raw.splitlines():
        f = ln.split("#", 1)[0].strip()
        if not f:
            continue
        if not re.fullmatch(r"[\\w.\\-]+(/[\\w.\\-]+)*", f) or ".." in f.split("/") or f.startswith("."):
            raise ValueError(f"部署清单里有不安全的路径：{f}")
        if f not in shas:
            raise ValueError(f"部署清单里的 {f} 在仓库中不存在" + ("（SHA256SUMS 里没有它）" if algo == "sha256" else ""))
        out.append(f)
    for need in ("server.py", "index.html"):
        if need not in out:
            raise ValueError(f"部署清单缺少 {need}")
    return out


def unverified_list(gh, raw):
    """拿不到任何校验值时的文件清单：照样读分支里的 update-files.txt（只从 GitHub 直接下载），路径安全检查不变；读不到再用内置列表"""
    try:
        txt = fetch_raw(UPD_LIST, gh, None, None, raw=raw).decode("utf-8", "replace")
    except Exception:
        return list(UPD_FILES)
    out = []
    for ln in txt.splitlines():
        f = ln.split("#", 1)[0].strip()
        if f and re.fullmatch(r"[\\w.\\-]+(/[\\w.\\-]+)*", f) and ".." not in f.split("/") and not f.startswith(".") and f not in out:
            out.append(f)
    return out if "server.py" in out and "index.html" in out else list(UPD_FILES)


def pu_is_404(e):
    """每条线路都是 404（不是网络不通）才算「不存在」"""
    parts = [x for x in re.split(r"[；;]", str(e)) if x.strip()]
    return bool(parts) and all("404" in x for x in parts)


def pu_net_reason(what, e):
    """把 open_url 的「线路: 错误；线路: 错误」整理成一句话，代理 / 直连分别说明"""
    if isinstance(e, GhRateLimit):
        return str(e)
    t = str(e).strip()
    return f"{what}失败（{t[:300]}）" if t else f"{what}失败"


def panel_manifest(channel=None, errs=None):
    """经 GitHub API 取分支最新提交和文件校验值：返回 (commit, {路径: git blob sha1})；失败返回 (None, {})，原因追加到 errs"""
    raw = panel_raw(channel)
    _, repo, br = raw_parts(raw)
    if not repo:
        if errs is not None:
            errs.append(f"更新地址 PANEL_RAW（{raw}）不是 raw.githubusercontent.com 地址，无法向 GitHub 取校验值")
        return None, {}
    try:
        c = gh_api(f"/repos/{repo}/commits/{br}")
        t = gh_api(f"/repos/{repo}/git/trees/{c['commit']['tree']['sha']}?recursive=1", cache=True)  # 树按哈希寻址、内容不变，可以缓存
        return c["sha"], {x["path"]: x["sha"] for x in t.get("tree", []) if x.get("type") == "blob"}
    except Exception as e:
        if errs is not None:
            if pu_is_404(e):
                errs.append(f"GitHub 上没有分支 {repo}@{br}（API 返回 404）")
            else:
                errs.append(pu_net_reason("GitHub API 访问", e))
        if not isinstance(e, (GhRateLimit, IOError)):  # 限流、网络不通不是面板故障，不记入内部错误
            log_err("获取面板校验值", e)
        return None, {}


def pu_get(url, timeout=20):
    """直接从 GitHub 取（经 honk 分流，再直连；绝不走第三方加速镜像：提交号和校验清单必须来自 GitHub 本身）"""
    with open_url(url + ("&" if "?" in url else "?") + "t=" + str(int(time.time())), "", timeout=timeout, mirror=False) as r:
        return pu_read(r, 1 << 20)


def atom_head(repo, br):
    """不用 API 取分支最新提交：github.com/<仓库>/commits/<分支>.atom（不占 API 额度）"""
    feed = pu_get(f"https://github.com/{repo}/commits/{br}.atom", timeout=15).decode("utf-8", "replace")
    m = re.search(r"Grit::Commit/([0-9a-f]{40})\\b", feed) or re.search(r"/commit/([0-9a-f]{40})\\b", feed)
    if not m:
        raise ValueError("提交记录里没有提交号")
    return m.group(1)


def parse_sums(text):
    """解析 sha256sum 格式（「哈希  路径」，路径前可带 * 或 ./）"""
    out = {}
    for ln in text.splitlines():
        m = re.match(r"^([0-9a-fA-F]{64})\\s+\\*?(?:\\./)?(\\S+)\\s*$", ln)
        if m:
            out[m.group(2)] = m.group(1).lower()
    return out


def sums_manifest(channel=None, errs=None):
    """GitHub API 限流 / 不通时的校验来源：从 commits.atom 取最新提交，再取同一提交里的 SHA256SUMS；
    atom 也取不到时退一步取分支当前的 SHA256SUMS（文件按分支下载，发布中途被换掉会校验失败而不是装上混合版本）。
    返回 (commit 或 "", {路径: sha256})；拿不到返回 (None, {})"""
    raw = panel_raw(channel)
    _, repo, br = raw_parts(raw)
    if not repo:
        return None, {}
    commit = ""
    try:
        commit = atom_head(repo, br)
    except Exception as e:
        if errs is not None:
            errs.append(f"GitHub 上没有分支 {repo}@{br}（提交记录 404）" if pu_is_404(e) else pu_net_reason("读取提交记录（commits.atom）", e))
    try:
        sums = parse_sums(pu_get(f"{RAW_HOST}{repo}/{commit or br}/{SUMS_FILE}").decode("utf-8", "replace"))
    except Exception as e:
        if errs is not None:
            errs.append(f"分支里还没有 {SUMS_FILE}（9.2.2 之前的发布没有）" if pu_is_404(e) else pu_net_reason(f"下载 {SUMS_FILE}", e))
        return None, {}
    # v9.4.32：清单里缺 update-files.txt 不再整线作废（发布时漏列曾让每条镜像线都报「内容不完整」，
    # 只能退 GitHub API 限流）。server.py 是校验锚点，缺它才算不完整；部署清单缺条目时
    # remote_file_list 用内置 UPD_FILES 兜底，其余文件仍逐个按 SHA256SUMS 校验
    if not sums or "server.py" not in sums:
        if errs is not None:
            errs.append(f"{SUMS_FILE} 内容不完整（缺 server.py）")
        return None, {}
    if UPD_LIST not in sums and errs is not None:
        errs.append(f"{SUMS_FILE} 里没有 {UPD_LIST}，部署清单用面板内置列表")
    return commit, sums


def panel_source(channel, errs):
    """决定这次更新从哪里取、怎么校验：GitHub API（blob SHA1）→ commits.atom + SHA256SUMS → 不校验（只从 GitHub 直接下载、不走加速镜像）"""
    commit, shas = panel_manifest(channel, errs)
    if commit:
        return commit, shas, "git"
    commit, sums = sums_manifest(channel, errs)
    if sums:
        return commit, sums, "sha256"
    return "", {}, ""


def git_blob_sha(data):
    return hashlib.sha1(b"blob %d\\0" % len(data) + data).hexdigest()


def fetch_raw(f, gh, commit=None, sha=None, algo="git", raw=None):
    """下载面板文件。有校验值（GitHub 的 blob SHA1 或 SHA256SUMS 里的 SHA-256）时可以走加速镜像，下载后逐个比对；没有校验值时不走镜像"""
    raw = raw or panel_raw()
    pre, repo, br = raw_parts(raw)
    if repo:
        base = RAW_HOST + repo + "/" + (commit or br)
        if pre and sha and not gh and gh_mode() != "direct":
            gh = pre  # PANEL_RAW 自带加速前缀：有校验值时照样用它加速（直连档忽略）
        if pre and not sha and gh_mode() != "direct":
            base = raw if not commit else base  # 不校验时按用户给的地址原样下载（以前的行为）
    else:
        base = raw
    url = base + "/" + f
    # 下载方式三档：auto 加速→直连，proxy 只加速，direct 只直连；
    # 没校验值时 auto/direct 只直连（防镜像篡改），proxy 档按用户选择走镜像
    mode = gh_mode()
    if sha or mode == "proxy":
        tries = [(pre + url, False) if pre else (url, True) for pre in gh_order(gh, mode=mode)]
        if mode != "proxy":
            tries.append((url, False))
    else:
        tries = [(url, True), (url, False)]
    errs = []
    for u, use_proxy in tries:
        try:
            dl_check(u, via_proxy=use_proxy)  # SSRF 防护：直连时校验 DNS，走代理时由代理解析（字面内网 IP 永远拦截）
            req = urllib.request.Request(u + ("&" if "?" in u else "?") + "t=" + str(int(time.time())), headers={"User-Agent": UA})
            with proxy_opener(use_proxy).open(req, timeout=20) as r:
                data = pu_read(r, PU_MAX)
            if sha:
                got = hashlib.sha256(data).hexdigest() if algo == "sha256" else git_blob_sha(data)
                if got != sha.lower():
                    src = "SHA256SUMS" if algo == "sha256" else "GitHub 上的"
                    raise ValueError(f"文件校验失败（与 {src} 不一致，可能被加速镜像篡改或发布中途更换）")
            return data
        except Exception as e:
            route = "(本机代理)" if use_proxy and core_alive() else "(直连)"
            errs.append(f"{u.split('/')[2]}{route}: {str(e)[:120]}")
    raise IOError(f"下载 {f} 失败：" + "；".join(errs))  # 每条线路的失败原因都列出，便于判断是代理还是直连的问题


def self_rollback():
    """把 .backup 里的文件（上次更新前的版本）全部放回去"""
    bak = os.path.join(BASE, ".backup")
    if not os.path.isfile(os.path.join(bak, "server.py")):
        return False, "没有可回滚的备份"
    if not upd_begin("panel"):
        return False, upd_busy_msg()
    try:
        # 先验备份里的 server.py 能编译，再逐个原子替换并回读比对；任一步失败不重启、不报成功
        with open(os.path.join(bak, "server.py"), "rb") as fh:
            compile(fh.read(), "server.py", "exec")
        for root, _, names in os.walk(bak):
            for n in names:
                src = os.path.join(root, n)
                dst = local_file(os.path.relpath(src, bak))
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(src, dst + ".new")
                os.replace(dst + ".new", dst)
                with open(src, "rb") as a, open(dst, "rb") as b:
                    if a.read() != b.read():
                        raise IOError(f"{n} 回滚后回读不一致")
        restart_self()
    except Exception as e:
        return False, f"回滚失败：{e}（面板未重启，.backup 备份仍保留）"
    finally:
        UPD_STATE["busy"] = False
    return True, "已回滚到更新前的版本并验活，面板正在重启"


def _undo_replace(done, bak):
    """面板更新替换到一半失败：已替换的文件从 .backup 放回，更新前没有的（新增的）删掉"""
    for f in done:
        dst, src = local_file(f), os.path.join(bak, f)
        try:
            if os.path.isfile(src):
                shutil.copy2(src, dst + ".new")
                os.replace(dst + ".new", dst)
            else:  # 新增的文件：删掉
                os.remove(dst)
        except OSError as e:
            log_err("面板更新失败后恢复 " + f, e)


def remote_version(src):
    m = re.search(rb'^PANEL_VERSION = "([^"]+)"', src, re.M)
    return m.group(1).decode() if m else "?"


def _ver_key(v):
    """版本号比较键：9.2.54 -> (9, 2, 54)；解析不了返回空元组"""
    nums = re.findall(r"\\d+", str(v or ""))
    return tuple(int(x) for x in nums[:4])


def _is_stale(remote):
    """远端版本低于本机（加速镜像缓存还是旧版）：绝不能报有更新、更不能执行降级"""
    k = _ver_key(remote)
    return bool(k) and k < _ver_key(PANEL_VERSION)


def _local_digest(f, algo):
    try:
        with open(local_file(f), "rb") as fh:
            data = fh.read()
    except OSError:
        return ""
    return hashlib.sha256(data).hexdigest() if algo == "sha256" else git_blob_sha(data)


def _check_fetch(url, timeout=12):
    """检查更新专用下载：本机流量经 honk eBPF 透明代理分流（核心在跑时标注本机代理，
    并跳过本地 DNS 的 SSRF 校验，避免国内 DNS 污染误拦 GitHub 域名）"""
    via = core_alive()
    dl_check(url, via_proxy=via)
    req = urllib.request.Request(url + ("&" if "?" in url else "?") + "t=" + str(int(time.time())),
                                 headers={"User-Agent": UA, "Cache-Control": "no-cache"})
    with proxy_opener(via).open(req, timeout=timeout) as r:
        return pu_read(r, PU_MAX)


def _route_name(pre):
    return f"加速镜像 {pre.split('/')[2]}" if pre else ("本机代理（honk 透明分流）" if core_alive() else "直连")


def panel_check(gh="", channel="honk"):
    """轻量检查更新（不全量下载面板文件）：先取 SHA256SUMS 与本地文件哈希比对，
    有变更才下载 server.py 读远端版本号；清单拿不到再退 GitHub API 树比对。
    按下载方式三档逐源重试（auto 加速→本机代理/直连，proxy 只加速，direct 只本机代理/直连），
    一条路失败自动换下一条。返回 (成功与否, info)，info.status 区分 update / latest / error，
    检查失败绝不报成「已是最新」。"""
    ch = channel if channel in CHANNELS else "stable"
    name = {"preview": "预览版", "honk": "honk 实验版"}.get(ch, "正式版")
    raw = panel_raw(ch)
    _, repo, br = raw_parts(raw)
    base_info = {"current": PANEL_VERSION, "remote": "", "changed": [], "source": raw,
                 "channel": ch, "commit": "", "verified": False, "verify": "none"}
    if not repo:
        return False, {**base_info, "status": "error",
                       "message": f"检查更新失败：更新地址 PANEL_RAW（{raw}）不是 raw.githubusercontent.com 地址"}
    errs = []
    stale = []  # (线路, 远端旧版本号)：镜像缓存旧版，换下一线路核对，全部都旧则报已是最新
    unknown = None  # 有变更但版本号没读到的候选（无旧版证据时才按有更新报）
    # 第一路：SHA256SUMS。校验清单必须来自 GitHub 本身才算「已校验」：直连线路排第一，
    # 镜像供的清单与镜像供的文件同源、校验自循环——镜像清单只作「可能有更新」的未校验提示，
    # 真正执行更新时 panel_source 仍要求直连校验，拿不到就不自动装
    routes = gh_order(gh)
    routes = sorted(routes, key=lambda pre: bool(pre))  # 直连（空前缀）优先
    for pre in routes:
        try:
            sums = parse_sums(_check_fetch(f"{pre}{RAW_HOST}{repo}/{br}/{SUMS_FILE}").decode("utf-8", "replace"))
        except Exception as e:
            errs.append(f"{_route_name(pre)}: {str(e)[:140]}")
            continue
        # v9.4.32：只要求 server.py 条目（校验锚点 + 读远端版本号）；缺 update-files.txt 条目时
        # 用内置 UPD_FILES 兜底比对，不整线作废。server.py 缺失 / 哈希不符仍按下面逻辑报错换线
        if not sums or "server.py" not in sums:
            errs.append(f"{_route_name(pre)}: {SUMS_FILE} 内容不完整（缺 server.py）")
            continue
        flist = []
        try:  # 部署清单从同一条线路取并按 SHA256SUMS 校验，清单决定比对哪些文件（清单本身没被列入校验时不取，防镜像塞假清单）
            data = _check_fetch(f"{pre}{RAW_HOST}{repo}/{br}/{UPD_LIST}") if UPD_LIST in sums else b""
            if data and hashlib.sha256(data).hexdigest() == sums[UPD_LIST]:
                for ln in data.decode("utf-8", "replace").splitlines():
                    f = ln.split("#", 1)[0].strip()
                    if f and f in sums and re.fullmatch(r"[\\w.\\-]+(/[\\w.\\-]+)*", f) and ".." not in f.split("/"):
                        flist.append(f)
        except Exception:
            flist = []
        if "server.py" not in flist or "index.html" not in flist:
            flist = [f for f in UPD_FILES if f in sums]
        flist = applicable_files(flist)  # 只比本平台实际安装的文件，非本平台文件本地不存在不算变更
        changed = [f for f in flist if _local_digest(f, "sha256") != sums.get(f, "")]
        info = {**base_info, "changed": changed, "verified": not pre,
                "verify": "sha256sums" if not pre else "sha256sums-mirror",
                "via": _route_name(pre)}
        if not changed:
            return True, {**info, "remote": PANEL_VERSION, "status": "latest",
                          "message": f"已是最新 v{PANEL_VERSION}（经{_route_name(pre)}核对）"
                                     + ("" if not pre else "；清单来自加速镜像、未经 GitHub 本身校验")}
        # 有变更：从同一条线路下载 server.py 读远端版本号并校验 sha256（与清单同源才一致）
        try:
            data = _check_fetch(f"{pre}{RAW_HOST}{repo}/{br}/server.py", timeout=25)
            if hashlib.sha256(data).hexdigest() != sums["server.py"]:
                errs.append(f"{_route_name(pre)}: server.py 校验不一致（镜像缓存旧版），换下一线路核对")
                continue
            info["remote"] = remote_version(data)
        except Exception as e:
            errs.append(f"{_route_name(pre)}: 下载 server.py {str(e)[:120]}")
            if unknown is None:
                unknown = info
            continue
        if _is_stale(info["remote"]):  # 镜像缓存旧版：不报更新，换下一线路（另一镜像 / 本机代理直连）核对
            stale.append((pre, info["remote"]))
            errs.append(f"{_route_name(pre)}: 远端 v{info['remote']} 低于本机 v{PANEL_VERSION}（镜像缓存旧版），换下一线路核对")
            continue
        newer = _ver_key(info["remote"]) > _ver_key(PANEL_VERSION)
        return True, {**info, "status": "update",
                      "message": (f"有新版 v{info['remote']}" if newer else f"有 {len(changed)} 个文件可更新（远端 v{info['remote']}）")
                                 + f"（经{_route_name(pre)}核对）"
                                 + ("" if not pre else "；清单来自加速镜像，执行更新时会再向 GitHub 本身取校验，拿不到不会自动安装")}
    # 第二路：GitHub API（直连经 honk 本机代理，Token 只发给 api.github.com）
    commit, shas = panel_manifest(ch, errs)
    if commit and shas:
        try:
            flist = remote_file_list(gh, commit, shas, "git", raw)
        except Exception:
            flist = [f for f in UPD_FILES if f in shas]
        flist = applicable_files(flist)
        changed = [f for f in flist if _local_digest(f, "git") != shas.get(f, "")]
        info = {**base_info, "changed": changed, "verified": True, "verify": "github",
                "commit": commit[:10], "via": _route_name("")}
        if not changed:
            return True, {**info, "remote": PANEL_VERSION, "status": "latest",
                          "message": f"已是最新 v{PANEL_VERSION}（经 GitHub API 核对）"}
        try:
            info["remote"] = remote_version(fetch_raw("server.py", gh, commit, shas.get("server.py"), "git", raw))
        except Exception as e:
            info["remote"] = "?"
            info["note"] = f"远端版本号没读到（{str(e)[:160]}），但文件哈希已确认有变更"
        if _is_stale(info["remote"]):  # 远端比本机旧：不提示降级更新
            return True, {**info, "changed": [], "remote": PANEL_VERSION, "status": "latest",
                          "message": f"已是最新 v{PANEL_VERSION}（经 GitHub API 核对）",
                          "note": f"远端 v{info['remote']} 低于本机 v{PANEL_VERSION}，已忽略，不会降级"}
        newer = _ver_key(info["remote"]) > _ver_key(PANEL_VERSION)
        return True, {**info, "status": "update",
                      "message": (f"有新版 v{info['remote']}" if newer else f"有 {len(changed)} 个文件可更新（远端 v{info['remote']}）")
                                 + "（经 GitHub API 核对）"}
    if stale:  # 各线路拿到的都是低于本机的旧版（镜像缓存延迟）：已是最新，绝不提示降级
        pre, ver = stale[-1]
        return True, {**base_info, "remote": PANEL_VERSION, "changed": [], "verified": not pre,
                      "verify": "sha256sums" if not pre else "sha256sums-mirror", "via": _route_name(pre), "status": "latest",
                      "message": f"已是最新 v{PANEL_VERSION}（经{_route_name(pre)}核对）",
                      "note": f"加速镜像缓存还是旧版 v{ver}，低于本机 v{PANEL_VERSION}，已忽略，不会降级；镜像刷新后再查"}
    if unknown is not None:  # 文件哈希确认有变更、只是版本号没读到且无旧版证据：照旧报有更新
        return True, {**unknown, "remote": "?", "status": "update",
                      "message": f"有 {len(unknown['changed'])} 个文件可更新（经{unknown['via']}核对）",
                      "note": "远端版本号没读到（" + "；".join(errs[-3:]) + "），但文件哈希已确认有变更"}
    return False, {**base_info, "status": "error",
                   "message": f"检查更新失败（不是已是最新）：{name}通道各线路都没通——" + "；".join(errs)
                              + "。可换下载方式（自动 / GH 加速 / 直连）重试，或用一键安装命令更新"}


def self_update(apply=False, gh="", channel="stable"):
    """检查 / 应用 GitHub 上的新版面板：下载全部文件 → 校验 → 备份 → 替换 → 重启面板"""
    if not apply:  # 只检查：轻量核对（SHA256SUMS / API 哈希比对），不再全量下载 12 个文件，慢线路也不会超时误报
        return panel_check(gh, channel)
    # 真正更新时与内核更新 / 切换 / 回滚互斥（内核替换到一半时重启面板会留下半截二进制）
    if apply and not upd_begin("panel"):
        return False, {"message": upd_busy_msg()}
    ch = channel if channel in CHANNELS else "stable"
    name = {"preview": "预览版", "honk": "honk 实验版"}.get(ch, "正式版")
    raw = panel_raw(ch)
    errs = []  # 校验来源拿不到的原因（限流 / 线路不通 / 分支不存在 / 地址不是 GitHub），出错或不校验时如实告诉用户
    try:
        files, changed = {}, []
        commit, shas, algo = panel_source(ch, errs)
        if apply and not shas and os.environ.get("PANEL_ALLOW_UNVERIFIED") != "1":
            # 拿不到来自 GitHub 本身的校验值就不自动安装未校验文件（以前照装，只在消息里写「未校验」）。
            # 确实要装时在路由器上设 PANEL_ALLOW_UNVERIFIED=1，或用一键安装命令（同样要求校验）
            raise ValueError("拿不到来自 GitHub 本身的校验值（" + ("；".join(errs) or "校验来源不可用")
                             + "），已取消自动更新，不会安装未校验文件；稍后重试、换下载方式（自动 / 直连），"
                               "或确认风险后设环境变量 PANEL_ALLOW_UNVERIFIED=1 再更新")
        try:
            flist = applicable_files(remote_file_list(gh, commit, shas, algo or "git", raw) if shas else unverified_list(gh, raw))
            for f in flist:
                data = fetch_raw(f, gh, commit, shas.get(f), algo or "git", raw)
                files[f] = data
                try:
                    with open(local_file(f), "rb") as fh:
                        same = fh.read() == data
                except OSError:
                    same = False
                if not same:
                    changed.append(f)
        except Exception as e:
            why = "；".join(errs)
            if pu_is_404(e) and (not shas or any("没有分支" in x for x in errs)):
                msg = f"{name}通道没有可用版本：{raw} 不存在（GitHub 返回 404）"
            else:
                msg = f"{name}更新失败：{str(e)[:400]}"
            if why:
                msg += "。校验来源：" + why
            if ch == "preview":
                msg += "。可稍后重试、切回正式版，或用一键安装命令（PANEL_BRANCH=<分支>-preview）直接装预览版"
            elif ch == "honk":
                msg += "。可稍后重试，或用 README-HONK.md 的一键安装命令重装 honk 实验版"
            raise ValueError(msg) from e
        verify = {"git": "github", "sha256": "sha256sums"}.get(algo, "none")
        info = {"current": PANEL_VERSION, "remote": remote_version(files["server.py"]), "changed": changed,
                "source": raw, "channel": ch, "verified": bool(shas), "verify": verify, "commit": (commit or "")[:10]}
        if not shas:
            info["warning"] = "未校验：" + ("；".join(errs) or "拿不到校验值") + ("（GH 加速档经镜像下载，未校验）" if gh_mode() == "proxy" else "（文件只从 GitHub 直接下载，未走加速镜像）")
        elif algo == "sha256":
            info["note"] = "GitHub API 不可用（" + "；".join(errs) + "），已改用发布分支里的 SHA256SUMS 校验"
        if not apply:
            info["message"] = ("已是最新" if not changed else f"有 {len(changed)} 个文件可更新") + ("（未校验）" if not shas else "")
            return True, info
        if _is_stale(info["remote"]):  # 镜像缓存旧版：执行更新同样拦截降级（回滚走 self_rollback，不受影响）
            raise ValueError(f"远端版本 v{info['remote']} 低于本机 v{PANEL_VERSION}（多半是加速镜像缓存旧版），"
                             "已取消更新，不会降级；稍后镜像刷新再试，或换下载方式（自动 / 直连）重试，"
                             "如需回滚请用「回滚」功能")
        if not changed:
            info["message"] = "已是最新，无需更新"
            return True, info
        try:  # 校验：Python 语法、HTML 完整、shell 语法
            compile(files["server.py"], "server.py", "exec")
        except SyntaxError as e:
            raise ValueError(f"新版 server.py 语法错误：{e}")
        if b"</html>" not in files["index.html"] or b"<script>" not in files["index.html"]:
            raise ValueError("新版 index.html 不完整")
        tmpd = os.path.join(BASE, ".update")
        shutil.rmtree(tmpd, ignore_errors=True)
        for f, data in files.items():
            os.makedirs(os.path.dirname(os.path.join(tmpd, f)), exist_ok=True)
            with open(os.path.join(tmpd, f), "wb") as fh:
                fh.write(data)
            if f.endswith(".sh") or f.startswith("init.d/"):
                code, out = sh("sh -n " + shlex.quote(os.path.join(tmpd, f)))  # f 来自远端清单：引用防注入
                if code != 0:
                    raise ValueError(f"新版 {f} 语法错误：{out[-200:]}")
        bak = os.path.join(BASE, ".backup")
        shutil.rmtree(bak, ignore_errors=True)
        os.makedirs(bak)
        for f in flist:
            if os.path.isfile(local_file(f)):
                os.makedirs(os.path.dirname(os.path.join(bak, f)), exist_ok=True)
                shutil.copy2(local_file(f), os.path.join(bak, f))
        # 版本备份：更新前自动打一个带版本号的 tar.gz（失败不阻断更新）
        try:
            from . import backup as backup_mod
            ok, name = backup_mod.create()
            if not ok:
                log_err("面板在线更新", "更新前自动备份失败：%s" % name)
        except Exception as e:
            log_err("面板在线更新：更新前自动备份异常", e)
        done = []
        try:
            for f in changed:
                dst = local_file(f)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copyfile(os.path.join(tmpd, f), dst + ".new")
                os.chmod(dst + ".new", 0o755 if (f.endswith(".sh") or f.startswith("init.d/")
                                                 or f in ("systemd/rc-service", "systemd/rc-update")) else 0o644)
                os.replace(dst + ".new", dst)
                done.append(f)
        except Exception as e:
            # 替换到一半失败（磁盘满、只读等）：已替换的文件放回旧版，不留下「新 server.py + 旧 index.html」这样的混合版本
            try:
                os.remove(local_file(f) + ".new")
            except OSError:
                pass
            _undo_replace(done, bak)
            raise ValueError(f"替换文件失败，已恢复原文件：{e}")
        shutil.rmtree(tmpd, ignore_errors=True)
        if any(f.endswith(".service") for f in done):  # systemd 单元换了：重载让新单元生效（失败不阻断重启）
            sh("systemctl daemon-reload")
        start_update_guard(flist, info["remote"])
        restart_self()
        info["message"] = (f"已更新 {len(changed)} 个文件（{'、'.join(changed)}）"
                           + ({"git": "，已通过 GitHub 校验", "sha256": "，已通过 SHA256SUMS 校验"}.get(algo, "，「未校验」：" + "；".join(errs)))
                           + "，面板正在重启；新版启动失败会在 90 秒内自动回滚")
        return True, info
    except Exception as e:
        return False, {"message": str(e)}
    finally:
        if apply:
            UPD_STATE["busy"] = False

'''
_SRC['shunt.backup'] = '''# SPDX-License-Identifier: GPL-3.0-or-later
"""版本备份/恢复：把面板文件打包成带版本号的 tar.gz，支持一键回滚。"""
import hashlib
import json
import os
import re
import shutil
import time

from .base import BASE, DATA_FILE, PANEL_DIR, PANEL_VERSION

# 备份目录：跟 data.json 同级
BACKUP_DIR = os.path.join(os.path.dirname(os.path.abspath(DATA_FILE)), "backups")
# 保留最近多少个备份
KEEP_N = 10

# 打包进备份的文件（相对于 BASE / DATA_FILE 所在目录）
_FILES = [
    ("data", "ui-layout.json"),
    ("data", "geo-history.json"),
    ("base", "server.py"),
    ("base", "index.html"),
    ("base", "CHANGELOG.md"),
]
# 恢复时必需的成员：缺任何一个都不是完整备份（空 tar / 残缺备份以前报「已恢复」假成功）
_REQUIRED = ("server.py", "index.html", "data.json")
_ALLOWED = {rel for _, rel in _FILES} | {"data.json"}
_MAX_MEMBER = 16 << 20   # 单成员上限（server.py/index.html/data.json 都远小于此）
_MAX_TOTAL = 64 << 20    # 解压总上限，防压缩炸弹塞满路由器磁盘
_DEST = {"server.py": ("base", 0o644), "index.html": ("base", 0o644), "CHANGELOG.md": ("base", 0o644),
         "ui-layout.json": ("data", 0o600), "geo-history.json": ("data", 0o600)}


def _ensure_dir():
    os.makedirs(BACKUP_DIR, mode=0o700, exist_ok=True)


def _fix_perms():
    """备份里有 data.json（订阅 URL、节点密码、TG token）：旧版按默认 umask 建成 644 的收紧为 600"""
    try:
        os.chmod(BACKUP_DIR, 0o700)
        for fn in os.listdir(BACKUP_DIR):
            fp = os.path.join(BACKUP_DIR, fn)
            if fn.endswith(".tar.gz") and os.path.isfile(fp) and os.stat(fp).st_mode & 0o077:
                os.chmod(fp, 0o600)
    except OSError:
        pass


def _backup_name(version, ts=None):
    ts = ts or time.strftime("%Y%m%d-%H%M%S")
    # 版本号里的非法字符替换掉，保证文件名安全
    safe_ver = re.sub(r"[^0-9A-Za-z.\\-]", "_", version or "unknown")
    return "shunt-backup-v%s-%s.tar.gz" % (safe_ver, ts)


def _parse_name(name):
    """从文件名解析出 version。返回 version 或 None。"""
    m = re.match(r"^shunt-backup-v(.+?)-(\\d{8}-\\d{6})(-\\d+)?\\.tar\\.gz$", name)
    return m.group(1) if m else None


def create(version=None, auto=False, keep=None):
    """创建备份。返回 (ok, name_or_message)。

    version: 打上的版本号，默认当前 PANEL_VERSION。
    auto: 是否自动备份（更新前调用），失败不抛异常。
    keep: 清理旧备份时必须保留的文件名（恢复时保住正要恢复的那个）。
    """
    version = version or PANEL_VERSION
    try:
        # 必需文件缺失时不产出残缺备份（恢复端也会拒绝，两边口径一致）
        missing = [rel for rel in ("server.py", "index.html") if not os.path.isfile(os.path.join(BASE, rel))]
        if not os.path.isfile(DATA_FILE):
            missing.append("data.json")
        if missing:
            return False, "缺少必需文件，未创建备份：" + "、".join(missing)
        _ensure_dir()
        name = _backup_name(version)
        path = os.path.join(BACKUP_DIR, name)
        # 同名极小概率冲突（同一秒两次），加后缀
        i = 1
        while os.path.exists(path):
            name = _backup_name(version)[:-7] + "-%d.tar.gz" % i
            path = os.path.join(BACKUP_DIR, name)
            i += 1
        # 一开始就以 600 创建（不经过默认 umask 的 644 窗口）；O_EXCL 防止同名覆盖
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            import tarfile  # 按需导入：只有备份 / 恢复用到
            with os.fdopen(fd, "wb") as fo, tarfile.open(fileobj=fo, mode="w:gz") as tf:
                for kind, rel in _FILES:
                    src = os.path.join(BASE if kind == "base" else PANEL_DIR, rel)
                    if os.path.isfile(src):
                        tf.add(src, arcname=rel)
                if os.path.isfile(DATA_FILE):
                    tf.add(DATA_FILE, arcname="data.json")
        except BaseException:
            try:
                os.unlink(path)
            except OSError:
                pass
            raise
        cleanup(protect=keep)
        return True, name
    except Exception as e:
        # 自动备份失败不阻断调用方
        return False, str(e)


def list():
    """返回备份列表 [{name, version, size, mtime}]，按时间倒序。"""
    _ensure_dir()
    _fix_perms()
    out = []
    try:
        for fn in os.listdir(BACKUP_DIR):
            if not fn.endswith(".tar.gz"):
                continue
            ver = _parse_name(fn)
            if not ver:
                continue
            fp = os.path.join(BACKUP_DIR, fn)
            try:
                st = os.stat(fp)
            except OSError:
                continue
            out.append({"name": fn, "version": ver, "size": st.st_size,
                        "mtime": int(st.st_mtime)})
    except OSError:
        pass
    out.sort(key=lambda x: x["mtime"], reverse=True)
    return out


def delete(name):
    """删除指定备份。返回 (ok, message)。"""
    if not name or "/" in name or "\\\\" in name or ".." in name:
        return False, "非法文件名"
    if not _parse_name(name):
        return False, "不是有效的备份文件"
    fp = os.path.join(BACKUP_DIR, name)
    if not os.path.isfile(fp):
        return False, "备份不存在"
    try:
        os.unlink(fp)
        return True, "已删除"
    except OSError as e:
        return False, str(e)


def cleanup(keep=KEEP_N, protect=None):
    """只保留最近 keep 个，删除最旧的（protect 指定的文件不删）。"""
    allb = list()
    items = [it for it in allb if it["name"] != protect]
    for it in items[keep - (len(allb) - len(items)):]:
        try:
            os.unlink(os.path.join(BACKUP_DIR, it["name"]))
        except OSError:
            pass


def _dest(rel):
    kind, mode = _DEST[rel]
    return os.path.join(BASE if kind == "base" else PANEL_DIR, rel), mode


def _restore_write(dst, data, mode):
    """同目录临时文件 + os.replace：读者永远看到完整旧文件或完整新文件"""
    tmp = dst + ".new"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, dst)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _read_members(fp):
    """读出并校验备份成员，返回 ({名: bytes}, 错误提示)。校验不过时什么都不改：
    必需成员齐全、只含已知文件、无重复 / 链接 / 穿越、大小有界、server.py 能编译、
    index.html 完整、data.json / ui-layout.json / geo-history.json 是合法 JSON 对象"""
    import tarfile
    out, total = {}, 0
    with tarfile.open(fp, "r:gz") as tf:
        for m in tf.getmembers():
            name = m.name[2:] if m.name.startswith("./") else m.name
            if m.issym() or m.islnk():
                return None, "备份文件含非法链接"
            if name.startswith("/") or ".." in name.split("/"):
                return None, "备份文件内容非法"
            if m.isdir():
                continue
            if not m.isfile() or name not in _ALLOWED:
                return None, f"备份文件含未知成员：{name}"
            if name in out:
                return None, f"备份文件成员重复：{name}"
            if m.size <= 0 or m.size > _MAX_MEMBER:
                return None, f"备份成员大小异常：{name}（{m.size} 字节）"
            total += m.size
            if total > _MAX_TOTAL:
                return None, "备份解压后过大，已拒绝"
            f = tf.extractfile(m)
            data = f.read(_MAX_MEMBER + 1) if f else b""
            if len(data) != m.size:
                return None, f"备份成员读取不完整：{name}"
            out[name] = data
    missing = [r for r in _REQUIRED if r not in out]
    if missing:
        return None, "备份不完整，缺少必需文件：" + "、".join(missing) + "（未恢复，当前文件未改动）"
    try:
        compile(out["server.py"], "server.py", "exec")
    except SyntaxError as e:
        return None, f"备份里的 server.py 语法错误，未恢复：{e}"
    if b"</html>" not in out["index.html"]:
        return None, "备份里的 index.html 不完整，未恢复"
    for rel in ("data.json", "ui-layout.json", "geo-history.json"):
        if rel in out:
            try:
                v = json.loads(out[rel].decode("utf-8"))
            except (ValueError, UnicodeDecodeError) as e:
                return None, f"备份里的 {rel} 不是合法 JSON，未恢复：{e}"
            if not isinstance(v, dict):
                return None, f"备份里的 {rel} 不是 JSON 对象，未恢复"
    return out, ""


def restore(name, check_data=None, apply_data=None):
    """恢复指定备份。返回 (ok, message)。

    流程：校验必需成员与内容（不过什么都不改）→ check_data 校验 data.json → 自动备份当前版本
    → 原子替换全部文件并逐个回读验哈希；任一步失败把已替换文件从快照放回并验活，
    不留「磁盘新版、运行旧版」或半套文件。恢复 server.py 后需重启面板进程才生效。
    check_data(dict) 返回要写入的 dict，数据无效时抛 ValueError（提示直接给用户看）。
    """
    if not name or "/" in name or "\\\\" in name or ".." in name:
        return False, "非法文件名"
    if not _parse_name(name):
        return False, "不是有效的备份文件"
    fp = os.path.join(BACKUP_DIR, name)
    if not os.path.isfile(fp):
        return False, "备份不存在"
    try:
        members, err = _read_members(fp)
    except Exception as e:
        return False, "恢复失败：备份文件读不了（%s），当前文件未改动" % e
    if err:
        return False, err
    new_data = None
    if check_data is not None:
        try:
            new_data = check_data(json.loads(members["data.json"].decode("utf-8")))
        except ValueError as e:
            return False, "备份里的设置无效，未恢复（当前设置未改动）：%s" % e
    # 防呆：先备份当前。已有 10 个备份时新备份会挤掉最旧的一个——恰好是要恢复的这个时以前会把它删掉
    ok, cur = create(keep=name)
    if not ok:
        return False, "备份当前版本失败，中止恢复：%s" % cur
    # 快照当前文件（回滚用）：不存在记 None
    targets = [(rel, *_dest(rel)) for rel in _DEST if rel in members]
    snapshot = {}
    for rel, dst, _mode in targets:
        try:
            with open(dst, "rb") as f:
                snapshot[dst] = f.read()
        except OSError:
            snapshot[dst] = None
    try:
        with open(DATA_FILE, "rb") as f:
            snapshot[DATA_FILE] = f.read()
    except OSError:
        snapshot[DATA_FILE] = None

    def rollback():
        """把已动过的文件放回快照并逐个验活；返回回滚是否完整"""
        good = True
        for dst, data in snapshot.items():
            try:
                if data is None:
                    if os.path.isfile(dst):
                        os.unlink(dst)
                else:
                    _restore_write(dst, data, 0o600 if dst == DATA_FILE or os.path.dirname(dst) == PANEL_DIR else 0o644)
                    with open(dst, "rb") as f:
                        good = good and f.read() == data
            except OSError:
                good = False
        return good

    try:
        for rel, dst, mode in targets:
            _restore_write(dst, members[rel], mode)
        if new_data is not None and apply_data is not None:
            apply_data(new_data)
        else:
            _restore_write(DATA_FILE, members["data.json"], 0o600)
        # 验活：回读每个文件与备份内容逐字节比对（data.json 经 apply_data 规范化时只验能解析）
        for rel, dst, _mode in targets:
            with open(dst, "rb") as f:
                if hashlib.sha256(f.read()).digest() != hashlib.sha256(members[rel]).digest():
                    raise IOError(f"{rel} 写入后回读不一致")
        with open(DATA_FILE, encoding="utf-8") as f:
            if not isinstance(json.load(f), dict):
                raise IOError("data.json 写入后不是 JSON 对象")
    except Exception as e:
        rb = rollback()
        return False, ("恢复失败：%s；已回滚到恢复前的文件%s（自动备份 %s 仍保留）"
                       % (e, "并验活通过" if rb else "但回滚不完整，请用自动备份手动恢复", cur))
    return True, "已恢复到 %s（已自动备份当前版本 %s）。" % (name, cur)
'''
_SRC['shunt.health'] = '''"""节点健康检查：定时测速，连续失败的节点标红/自动隐藏。"""
import json
import threading
import time
from urllib.parse import quote

from .base import BUILTIN_POLICIES, G_MANUAL, test_url
from .corehttp import core, core_json
from .data import load, update
from .nodeprobe import core_refused, fill_absent, group_slot, manual_nodes

HEALTH_STATE = {"running": False, "last_run": 0, "total": 0, "checked": 0}

DEFAULT_CFG = {"enabled": False, "time": "03:00", "warn_days": 3, "hide_days": 7}


def health_cfg(d=None):
    """读取健康检查配置（data.json 的 health_cfg 字段）"""
    d = d or load()
    cfg = dict(DEFAULT_CFG)
    cfg.update(d.get("health_cfg") or {})
    return cfg


def save_health_cfg(cfg):
    """与其他写入共用 data.update()（全局锁内读-改-写、原子落盘），不会和同时保存的设置互相覆盖"""
    update(lambda d: d.update(health_cfg=dict(cfg)))


def _today():
    return time.strftime("%Y-%m-%d")


def record_one(rec, ok, latency=0):
    """更新单个节点的健康记录。成功：清零并取消隐藏；失败：按天去重计数。"""
    today = _today()
    if ok:
        rec["fail_days"] = 0
        rec["fail_dates"] = []
        rec["hidden"] = False
        rec["last_ok"] = int(time.time())
        if latency:
            rec["latency"] = latency
    else:
        dates = rec.get("fail_dates") or []
        if today not in dates:
            dates.append(today)
            # 只保留最近 30 天的记录
            dates = sorted(dates)[-30:]
        rec["fail_dates"] = dates
        rec["fail_days"] = len(dates)
        rec["last_fail"] = int(time.time())
    return rec


def node_level(rec, cfg=None):
    """节点健康等级：ok / warn / bad / hidden"""
    cfg = cfg or DEFAULT_CFG
    if rec.get("hidden"):
        return "hidden"
    fail_days = rec.get("fail_days", 0)
    if fail_days >= cfg.get("hide_days", 7):
        return "hidden"
    if fail_days >= cfg.get("warn_days", 3):
        return "bad"
    if fail_days > 0:
        return "warn"
    return "ok"


def apply_results(results, d=None, universe=None):
    """合并一次全量测速结果：{node_name: latency_ms(0=失败)}。
    universe：当前全部节点名；给出时只删除不在其中的节点记录（失败节点保留并计数），
    不给时按 results 的键清理（兼容旧调用）。
    d 给出时只在这份数据上合并（不落盘）；否则在 data.update() 的锁内读-改-写 data.json"""
    out = {}

    def merge(dd):
        cfg = health_cfg(dd)
        health = dd.get("health") or {}
        for name, latency in results.items():
            rec = health.get(name) or {"fail_days": 0, "fail_dates": [], "hidden": False}
            record_one(rec, latency > 0, latency)
            # 自动隐藏达到阈值的节点
            if rec["fail_days"] >= cfg.get("hide_days", 7):
                rec["hidden"] = True
            health[name] = rec
        # 清理已删除节点的记录
        all_nodes = set(results.keys()) if universe is None else set(universe) | set(results.keys())
        for name in list(health.keys()):
            if name not in all_nodes:
                del health[name]
        dd["health"] = health
        out["health"] = health

    if d is not None:
        merge(d)
    else:
        update(merge)
    return out["health"]


def merge_delay(members, code, data):
    """把 /group/…/delay 的应答整理成 {节点: 延迟(0=失败或缺席)}。
    clash API 只返回测速成功的节点，失败的直接缺席；全部失败时可能返回 504 或空对象。
    全集取自组的 all 成员；缺席可能只是没轮到测，调用方要用 nodeprobe.fill_absent 补测"""
    ok = data if code == 200 and isinstance(data, dict) else {}
    nodes = [n for n in (members or list(ok)) if isinstance(n, str) and n not in BUILTIN_POLICIES]
    results = {}
    for n in nodes:
        v = ok.get(n)
        results[n] = v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else 0
    return results


def unhide(name):
    """手动取消隐藏节点，清零计数重新评估"""
    found = []

    def fn(d):
        health = d.get("health") or {}
        rec = health.get(name)
        if rec:
            rec["hidden"] = False
            rec["fail_days"] = 0
            rec["fail_dates"] = []
            d["health"] = health
            found.append(True)
    if name not in (load().get("health") or {}):
        return False
    update(fn)
    return bool(found)


def get_records(d=None):
    """返回所有节点的健康记录"""
    d = d or load()
    return d.get("health") or {}


HEALTH_PROBE_BUDGET = 240  # 逐个补测的时间上限（每天一次的后台检查，比告警复核宽松；需小于 base.MASS_MAX_AGE）


def run_check():
    """执行一次全量健康检查：经核心 delay 接口批量测速"""
    HEALTH_STATE["running"] = True
    HEALTH_STATE["checked"] = 0
    try:
        # 用「🖐️ 手动选择」组测速（含全部节点），不影响 url-test 组的固定选择
        pg = core_json("/proxies/" + quote(G_MANUAL))
        if not pg:
            return False, "手动选择组不存在"
        members = manual_nodes(pg)
        with group_slot() as got:  # 与前端 / 定时测速 / 告警复核共用整组测速名额（honk 同时只受理 10 个测速请求）
            if not got:
                return False, "另有测速任务正在进行，本次未记录"
            code, raw = core("GET", f"/group/{quote(G_MANUAL)}/delay?url={quote(test_url(load()))}&timeout=5000", timeout=180)
        if core_refused(code, raw):  # 核心忙 / 正在重载：不是节点测速结果，不能全部记失败
            return False, "核心正忙或正在重载，本次未记录"
        if code not in (200, 504):  # 504：全部节点超时，按全部失败记录
            return False, f"测速接口返回 {code}"
        data = {}
        if code == 200:
            try:
                data = json.loads(raw)
            except Exception:
                return False, "测速结果解析失败"
        results = merge_delay(members, code, data)
        if not results:
            return False, "手动选择组里没有节点"
        universe = list(results)
        HEALTH_STATE["total"] = len(results)
        undecided = 0
        if code == 200:
            # 整组测速没轮到测的节点不在结果里：缺席不等于失败，逐个补测；
            # 补测也没有结论的节点（核心重载中、预算内没测完）本轮不记录，免得把可用节点记一天失败
            fails = sum(1 for v in results.values() if not v)
            HEALTH_STATE["checked"] = len(results) - fails
            base_n = HEALTH_STATE["checked"]
            results = fill_absent(results, HEALTH_PROBE_BUDGET, progress=lambda k: HEALTH_STATE.update(checked=base_n + k))
            undecided = len(universe) - len(results)
            if not results:
                return False, "核心没有返回测速结果，本次未记录"
        HEALTH_STATE["checked"] = len(universe)
        apply_results(results, universe=universe)
        HEALTH_STATE["last_run"] = int(time.time())
        ok_count = sum(1 for v in results.values() if v > 0)
        if undecided:
            return True, f"检查完成：{ok_count}/{len(universe)} 个节点正常，{undecided} 个未测出结果（本次不记录）"
        return True, f"检查完成：{ok_count}/{len(results)} 个节点正常"
    finally:
        HEALTH_STATE["running"] = False


_BG_LOCK = threading.Lock()


def run_check_once():
    """定时任务用：与手动触发（run_check_bg）共用锁内的 running 判断，不会同一时刻跑两次全量测速。
    以前定时任务只看了一眼 running 就开跑：恰好有人点「立即检查」时两边都进入 run_check"""
    with _BG_LOCK:
        if HEALTH_STATE["running"]:
            return True, "节点健康检查正在进行，跳过本次"
        HEALTH_STATE["running"] = True
    return run_check()


def run_check_bg():
    """后台线程执行检查，API 立即返回。
    「查看 running → 起线程 → 线程里才置 running」之间有空档：连点两下会同时跑两次全量测速（路由器上并发翻倍、
    health 记录被两次合并）。现在在锁内先置位"""
    with _BG_LOCK:
        if HEALTH_STATE["running"]:
            return False
        HEALTH_STATE["running"] = True

    def job():
        try:
            run_check()
        except Exception as e:
            from .errlog import log_err
            log_err("节点健康检查", e, tb=True)
        finally:
            HEALTH_STATE["running"] = False
    try:
        threading.Thread(target=job, daemon=True).start()
    except Exception:
        HEALTH_STATE["running"] = False
        raise
    return True
'''
_SRC['shunt.core_update'] = '''"""honk-core 更新 + GitHub 下载工具（面板更新 / honk 下载共用）。

honk 专用版：只保留 honk-core 的下载更新（honk.honk_install）与 GitHub API 工具，
其他核心的下载 / 切换 / 回滚逻辑已删除。
"""
import hashlib, json, os, re, shutil, shlex, threading, time, urllib.request, urllib.error
from collections import deque
from urllib.parse import quote, unquote

from .errlog import log_err
from .base import CORE_UPD, CORE_LOG, UA, dl_check, upd_begin, upd_busy_msg
from .data import load
from .sysopt import proxy_opener, sh, svc_restart
from .notify import WD, core_alive, notify

MANUAL_NOTE = "核心已手动停止，没有替你启动；下次启动核心时使用新程序"


GH_MIRRORS = ("https://ghfast.top/", "https://gh-proxy.com/")
"""GitHub 公开加速镜像前缀（2026-12 实测可用）：直连下不动时自动轮换，最后直连兜底。
可用环境变量 GH_PROXY 或面板「GitHub 加速」设置自定义前缀（排在最前面）。"""

GH_MODES = ("auto", "proxy", "direct")


def gh_mode():
    """GitHub 下载方式：环境变量 GH_MODE 优先，其次面板设置 gh_mode，默认 auto。
    auto=加速优先失败切直连；proxy=只走 GH 加速镜像；direct=只直连不走镜像。
    GitHub API 与 Token 无论哪档都只直连，永不发给镜像。"""
    m = os.environ.get("GH_MODE", "").strip().lower()
    if m in GH_MODES:
        return m
    try:
        m = str(load().get("gh_mode") or "auto").strip().lower()
    except Exception:
        m = "auto"
    return m if m in GH_MODES else "auto"


def gh_prefixes(gh="", mode=None):
    """加速前缀候选：用户自定义（参数或 GH_PROXY 环境变量）→ 内置镜像，去重保序。
    direct 档返回空（不走任何镜像）。"""
    if (mode or gh_mode()) == "direct":
        return []
    out = []
    for pre in (gh, os.environ.get("GH_PROXY", ""), *GH_MIRRORS):
        pre = (pre or "").strip()
        if pre and not pre.endswith("/"):
            pre += "/"
        if pre and pre not in out:
            out.append(pre)
    return out


def gh_order(gh="", direct_first=False, mode=None):
    """逐源重试的前缀顺序（空串=直连）：direct 只直连；proxy 只加速镜像；
    auto 加速→直连（direct_first 时直连→加速，校验清单优先来自 GitHub 本身）。"""
    mode = mode or gh_mode()
    if mode == "direct":
        return [""]
    pres = gh_prefixes(gh, mode)
    if mode == "proxy":
        return pres
    return ([""] + pres) if direct_first else (pres + [""])


def open_url(url, gh, timeout=20, headers=None, mirror=True, only_prefix=None):
    """GitHub 下载：按 gh_mode 三档（auto 加速→直连 / proxy 只加速 / direct 只直连）。
    headers 只加在 GitHub 自己的地址上（Token 绝不发给加速镜像）。
    mirror=False 时永不走任何加速镜像（校验清单 / API / atom 必须来自 GitHub 本身，
    否则镜像同时供 SHA256SUMS 和文件、校验自循环；proxy 档也不例外，拿不到校验就不自动装）；
    only_prefix 指定时只试这一个前缀（空串 = 只直连），供调用方逐源重试并校验"""
    mode = gh_mode()
    if "api.github.com" in url:
        tries = [(url, True), (url, False)]  # API / Token 永不走镜像，三档都直连
    elif only_prefix is not None:
        tries = [(only_prefix + url, False)] if only_prefix else [(url, True), (url, False)]
    elif mirror:
        tries = [(pre + url, False) for pre in gh_prefixes(gh, mode)]
        if mode != "proxy":
            tries += [(url, True), (url, False)]
    else:
        # mirror=False（校验清单 / API / atom）：三档都只直连（经本机 honk 代理或直连），
        # 用户自定义加速前缀也不用——校验来源必须与文件来源分离
        tries = [(url, True), (url, False)]
    errs = []
    for u, use_proxy in tries:
        eff_proxy = False
        try:
            eff_proxy = use_proxy and core_alive()
            dl_check(u, via_proxy=eff_proxy)  # SSRF 防护：直连时校验 DNS，走代理时由代理解析（字面内网 IP 永远拦截）
            hd = {"User-Agent": UA}
            if headers and u == url:
                hd.update(headers)
            req = urllib.request.Request(u, headers=hd)
            return proxy_opener(eff_proxy).open(req, timeout=timeout)
        except Exception as e:
            route = "(代理)" if eff_proxy else ("(核心未运行，直连)" if use_proxy else "(直连)")  # 每条线路标清楚，便于判断是代理还是直连不通
            errs.append(f"{u.split('/')[2]}{route}: {gh_err_text(e)[:160]}")
    raise IOError("；".join(errs))  # 每种方式的错误都保留：只看最后一次直连的错误容易误判原因


def gh_err_text(e):
    """HTTP 错误的文字：GitHub API 限流时 403 的原因短语不一定写 rate limit（HTTP/2 没有原因短语、新版返回 429），
    按 x-ratelimit-remaining: 0 / 429 认出来，并带上恢复时间（x-ratelimit-reset），gh_get 据此算准限流时长"""
    if isinstance(e, urllib.error.HTTPError) and e.code in (403, 429):
        h = e.headers or {}
        if e.code == 429 or str(h.get("x-ratelimit-remaining", "")).strip() == "0":
            reset = str(h.get("x-ratelimit-reset", "")).strip()
            return f"HTTP Error {e.code}: rate limit exceeded" + (f" (reset={reset})" if reset.isdigit() else "")
    return str(e)


class GhRateLimit(IOError):
    """GitHub API 限流：未登录每个出口 IP 每小时 60 次，家宽 CGNAT / 机场共享出口很容易被别人用完。
    这不是面板故障，校验值拿不到时更新照样进行（只是不走加速镜像），所以不记入「面板内部错误」"""


GH_RL = {"until": 0}
GH_RL_WAIT = 900  # 限流后 15 分钟内不再请求 GitHub API（再请求只会继续 403）
GH_CACHE = {}  # url -> (时间, 结果)：版本列表 5 分钟内重复查询直接用上次的结果
GH_CACHE_TTL = 300
GH_CACHE_MAX = 64
_GH_LOCK = threading.Lock()
GH_TOKEN_HINT = "；可在「设置 → 备份与更新 → 面板更新」填 GitHub Token（每小时 5000 次）"


def gh_token():
    """可选的 GitHub Token（设置里填写，或环境变量 SHUNT_GH_TOKEN）：只发给 api.github.com，额度从每 IP 60 次 / 小时变成 5000 次"""
    t = os.environ.get("SHUNT_GH_TOKEN", "")
    if not t:
        try:
            t = load().get("gh_token") or ""
        except Exception:
            t = ""
    return t.strip() if isinstance(t, str) else ""


def _rl_msg(mins, tok):
    return f"GitHub API 暂时限流（{'Token 额度已用完' if tok else '未登录每个 IP 每小时 60 次'}），约 {mins} 分钟后恢复" + ("" if tok else GH_TOKEN_HINT)


def _cache_get(key, ttl=GH_CACHE_TTL):
    with _GH_LOCK:
        hit = GH_CACHE.get(key)
    return hit[1] if hit and time.time() - hit[0] < ttl else None


def _cache_put(key, val):
    with _GH_LOCK:
        if len(GH_CACHE) >= GH_CACHE_MAX:
            for k in sorted(GH_CACHE, key=lambda k: GH_CACHE[k][0])[:GH_CACHE_MAX // 2]:
                GH_CACHE.pop(k, None)
        GH_CACHE[key] = (time.time(), val)


def gh_get(url, timeout=15, cache=True, opener=None):
    """GET 一个 GitHub API 地址（完整 URL）并解析 JSON：可选缓存 5 分钟、限流后 15 分钟内不再请求、有 Token 时带上。
    opener 默认 open_url（测试 / 调用方可以换成自己模块里的 open_url）"""
    if cache:
        hit = _cache_get(url)
        if hit is not None:
            return hit
    tok = gh_token()
    if time.time() < GH_RL["until"]:
        raise GhRateLimit(_rl_msg(max(1, int(GH_RL["until"] - time.time()) // 60 + 1), tok))
    kw = {"headers": {"Authorization": "Bearer " + tok, "Accept": "application/vnd.github+json"}} if tok else {}
    try:
        with (opener or open_url)(url, "", timeout=timeout, **kw) as r:
            j = json.loads(r.read(8 << 20))
    except IOError as e:
        low = str(e).lower()
        if "rate limit" in low or "http error 429" in low:
            wait = GH_RL_WAIT
            resets = [int(x) for x in re.findall(r"reset=(\\d+)", low)]
            if resets:  # GitHub 给了恢复时间：按它算（至少 1 分钟、最多 1 小时），提示的分钟数也准
                wait = min(3600, max(60, min(resets) - int(time.time())))
            GH_RL["until"] = time.time() + wait
            raise GhRateLimit(_rl_msg(max(1, (wait + 59) // 60), tok)) from e
        if tok and "http error 401" in low:
            raise IOError("GitHub Token 无效或已过期（HTTP 401），请在「面板更新」里重新填写或清空") from e
        raise
    if cache:
        _cache_put(url, j)
    return j


def gh_api(path, timeout=15, cache=False):
    """访问 GitHub API（绝不走第三方加速镜像：校验值必须来自 GitHub 本身）"""
    return gh_get("https://api.github.com" + path, timeout=timeout, cache=cache)


PRE_TAG = re.compile(r"-(alpha|beta|rc|pre)", re.I)


def gh_atom_tags(repo_url, timeout=15, opener=None):
    """不走 API 的版本列表：github.com/<仓库>/releases.atom（新 → 旧的版本标签，不受 API 每小时 60 次的限制）。
    订阅源里看不出哪个是预发布，调用方按标签名里的 -alpha / -beta / -rc 判断"""
    url = repo_url.rstrip("/") + ".atom"
    hit = _cache_get(url)
    if hit is not None:
        return hit
    with (opener or open_url)(url, "", timeout=timeout) as r:
        txt = r.read(4 << 20).decode("utf-8", "ignore")
    tags = []
    for m in re.finditer(r"/releases/tag/([^\\"'<>\\s]+)", txt):
        t = unquote(m.group(1))
        if t not in tags:
            tags.append(t)
    if not tags:
        raise IOError("GitHub 发布页里没有版本信息")
    _cache_put(url, tags)
    return tags


def pick_tag(tags, want):
    """want：stable 只要正式版、alpha 只要预发布、any 取最新一个；没有符合的返回空串"""
    for t in tags:
        pre = bool(PRE_TAG.search(t))
        if want == "any" or pre == (want == "alpha"):
            return t
    return ""


def _cached_digest(repo, tag, name):
    """查版本列表时 API 已经带回了每个文件的 digest：直接从缓存里找，省一次 API 请求"""
    pre = f"https://api.github.com/repos/{repo}/releases"
    with _GH_LOCK:
        vals = [v for k, (_, v) in GH_CACHE.items() if k.startswith(pre)]
    for v in vals:
        for rel in (v if isinstance(v, list) else [v]):
            if isinstance(rel, dict) and rel.get("tag_name") == tag:
                for a in rel.get("assets") or []:
                    if isinstance(a, dict) and a.get("name") == name and str(a.get("digest") or "").startswith("sha256:"):
                        return a["digest"][7:]
    return ""


def release_digest(repo_url, tag, name):
    """GitHub Release 资产的 SHA256（GitHub 自动计算，API 的 digest 字段）；拿不到返回空串"""
    m = re.match(r"https://github\\.com/([^/]+/[^/]+)/releases", repo_url)
    if not m:
        return ""
    hit = _cached_digest(m.group(1), tag, name)
    if hit:
        return hit
    try:
        j = gh_api(f"/repos/{m.group(1)}/releases/tags/{quote(tag)}", cache=True)
        for a in j.get("assets") or []:
            if a.get("name") == name and str(a.get("digest") or "").startswith("sha256:"):
                return a["digest"][7:]
    except Exception as e:
        if not isinstance(e, GhRateLimit):
            log_err("获取内核校验值", e)
    return ""


class HashReader:
    """边读边算 SHA256 的包装（流式解压时用）"""
    def __init__(self, r, prog=None, total=0):
        self.r, self.h, self.n, self.prog, self.total = r, hashlib.sha256(), 0, prog, total

    def read(self, k=-1):
        b = self.r.read(k)
        self.h.update(b)
        self.n += len(b)
        if self.total and self.prog:
            self.prog(min(1.0, self.n / self.total))
        return b



def _cu(stage, pct=None, msg=None):
    CORE_UPD["stage"] = stage
    if pct is not None:
        CORE_UPD["pct"] = pct
    CORE_UPD["log"].appendleft(f"{time.strftime('%H:%M:%S')} {msg or stage}")



CORE_FAIL_LOG = os.path.join(os.path.dirname(CORE_LOG), "shunt-core-fail.log")


def core_fail_log(n=3):
    """新核心启动失败、准备回滚时调用：必须在回滚重启之前取日志（init.d 的 start_pre 会清空核心日志，以前回滚后再读只剩旧核心的启动日志）。
    把核心日志末尾 60 行另存到 shunt-core-fail.log，报错行记入面板日志 / 诊断，返回最后 n 行报错（去掉颜色码）供提示用"""
    raw = sh(f"tail -n 60 {shlex.quote(CORE_LOG)}")[1]
    raw = re.sub(r"\\x1b\\[[0-9;]*m", "", raw)
    try:
        with open(CORE_FAIL_LOG, "w") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S") + " 核心启动失败时的日志\\n" + raw)
    except OSError:
        pass
    errs = [l.strip() for l in raw.splitlines() if re.search(r"FATAL|ERROR|panic|level=(?:error|fatal)", l)]
    msg = "\\n".join(errs[-n:])[-400:]
    log_err("核心启动失败", msg or raw.strip()[-300:] or "核心日志为空（进程可能没能启动）")
    return msg


def copy_replace(src, dst):
    """复制到临时文件再改名替换：dst 可能是正在运行（卡住 / 反复重启）的程序，直接覆盖写会因 ETXTBSY（Text file busy）失败，
    回滚恰恰在新程序起不来时发生，以前这一步失败会让回滚落空"""
    tmp = dst + ".rb"
    shutil.copy2(src, tmp)
    os.replace(tmp, dst)



def core_ver_key(v):
    """honk-core 版本比较键：v0.1.0-beta.8 -> (0, 1, 0, 8)；解析不了返回空元组（不判降级）"""
    return tuple(int(x) for x in re.findall(r"\\d+", str(v or ""))[:5])


def core_is_downgrade(new, cur):
    nk, ck = core_ver_key(new), core_ver_key(cur)
    return bool(nk and ck) and nk < ck


def _wait_alive(secs=30):
    for _ in range(secs):
        time.sleep(1)
        if core_alive():
            return True
    return False


def _rollback_core(HONK_BIN, honk_version, why):
    """恢复 .bak 并验活：重启后核心真响应且版本读得回来才算回滚成功，返回 (成功?, 说明)。
    以前换回文件就报「已恢复原版本」，旧核心没起来也假成功"""
    if not os.path.isfile(HONK_BIN + ".bak"):
        return False, "无旧版备份可恢复"
    copy_replace(HONK_BIN + ".bak", HONK_BIN)
    ver = honk_version()
    if WD["manual_stop"]:
        return bool(ver), f"已恢复为 {ver or '未知版本'}（{MANUAL_NOTE}）" if ver else "恢复后的 honk-core 版本读不出来"
    svc_restart(timeout=90, why=why)
    if _wait_alive():
        return True, f"已恢复原版本 {ver} 并确认核心响应"
    return False, f"已换回旧版 {ver or '未知'} 但核心 30 秒内仍无响应，请看核心日志"


def honk_update_job(gh, force=False):
    """honk-core 更新：下载 musl 静态版 → 校验当前配置 → 重启；失败恢复 .bak"""
    from .honk import HONK_BIN, HONK_CONF, check_honk_config, honk_install, honk_version
    try:
        cur = honk_version()
        _cu("获取版本", 3, "正在获取 honk-core 最新版本号")
        if cur and not force:
            # 装前先核远端版本：旧镜像把旧版当「最新」时直接拒绝，不动现有二进制（force=用户明确要求才放行）
            try:
                from .honk import honk_remote_version
                remote = honk_remote_version(gh)
            except Exception:
                remote = ""
            if core_is_downgrade(remote, cur):
                raise ValueError(f"远端 honk-core {remote} 低于本机 {cur}（多半是加速镜像缓存旧版），已取消更新，不会降级；稍后重试或换下载方式")
        nv, changed = honk_install(gh, force)
        if changed and cur and not force and core_is_downgrade(nv, cur):
            # 装后复核（远端版本取不到 / 与实际下载不一致时兜底）：降级了就换回 .bak 并验活
            rb_ok, rb_msg = _rollback_core(HONK_BIN, honk_version, "honk-core 被降级，恢复原版本")
            raise ValueError(f"下载到的 honk-core {nv} 低于本机 {cur}，拒绝降级；{rb_msg}")
        if not changed:
            CORE_UPD.update(ok=True, message=f"已是最新版本 {nv}，无需更新")
            return
        _cu("校验", 70, f"用 honk-core {nv} 检查当前配置")
        ok, err = check_honk_config(HONK_CONF)
        if not ok:
            rb_ok, rb_msg = _rollback_core(HONK_BIN, honk_version, "新版 honk-core 不兼容配置，恢复原版本")
            raise ValueError(f"新版 honk-core 不兼容当前配置，{rb_msg}：" + err)
        if WD["manual_stop"]:
            CORE_UPD.update(ok=True, message=f"honk-core 已从 {cur or '未安装'} 更新到 {nv}（{MANUAL_NOTE}）")
            return
        _cu("重启核心", 85, "正在重启核心")
        svc_restart(timeout=90, why=f"更新 honk-core 到 {nv}")
        if not _wait_alive():
            log = core_fail_log()
            rb_ok, rb_msg = _rollback_core(HONK_BIN, honk_version, "新版 honk-core 未响应，恢复原版本")
            raise ValueError(f"新版 honk-core {nv} 30 秒内未响应，{rb_msg}。" + ("报错：" + log if log else ""))
        CORE_UPD.update(ok=True, message=f"honk-core 已从 {cur or '未安装'} 更新到 {nv}")
        notify(f"⬆️ honk-core 内核已更新：{cur or '未安装'} → {nv}")
    except Exception as e:
        CORE_UPD.update(ok=False, message=str(e))
    finally:
        CORE_UPD["pct"] = 100
        _cu("完成" if CORE_UPD["ok"] else "失败", 100, CORE_UPD["message"])
        CORE_UPD["busy"] = False


def core_job_start(fn, *args):
    if not upd_begin("core"):  # 锁内检查并置忙：与面板更新、其他内核任务互斥
        return False, upd_busy_msg()
    CORE_UPD.update(stage="开始", pct=0, ok=None, message="", t=int(time.time()))
    CORE_UPD["log"].clear()
    threading.Thread(target=fn, args=args, daemon=True).start()
    return True, "已开始"


def core_upd_status():
    return {k: (list(v) if isinstance(v, deque) else v) for k, v in CORE_UPD.items()}

'''
_SRC['shunt.notify'] = '''"""Telegram 通知"""
import json, os, signal, socket, threading, time, urllib.request, urllib.error
from collections import deque
from urllib.parse import quote

from .base import CORE_UPD, G_MANUAL, test_url, CORE_LOG, NOTIFY_FILE, PANEL_DIR, SVC, WD_HOLD, mass_testing
from .data import load, read_json, write_json
from .corehttp import core, core_json
from .nodeprobe import confirm_all_down, group_slot, manual_nodes
from .core_common import CORE_PID
from .sysopt import SVC_OP, proxy_opener, sh, svc_restart
def tg_send(text, d=None):
    d = d or load()
    if not d.get("tg_token") or not d.get("tg_chat"):
        return False, "未配置 Telegram"
    body = json.dumps({"chat_id": d["tg_chat"], "text": f"[Shunt@{socket.gethostname()}]\\n{text}"}).encode()
    url = f"https://api.telegram.org/bot{d['tg_token']}/sendMessage"
    err = ""
    for use_proxy in (True, False):  # 先走代理，核心挂了再直连
        try:
            req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
            with proxy_opener(use_proxy).open(req, timeout=10) as r:
                if json.loads(r.read()).get("ok"):
                    return True, "已发送"
        except urllib.error.HTTPError as e:
            try:
                return False, json.loads(e.read()).get("description", str(e))
            except Exception:
                return False, str(e)
        except Exception as e:
            err = str(e)
    return False, "发送失败：" + err


def notify(text):
    threading.Thread(target=tg_send, args=(text,), daemon=True).start()


# ---------------------------------------------------------------- 故障自动直连 (watchdog) + 定期告警
# 「手动停止」标志落盘：以前只在内存里，面板一重启（在线更新、切 HTTPS、rc-service shunt restart）标志就丢了，
# 看门狗随即把用户手动停掉的核心又拉起来
STOP_FLAG = os.path.join(PANEL_DIR, "core_stopped")
# 看门狗事件落盘：以前只在内存里，面板一重启记录就没了。只留最近 WD_EVENTS_MAX 条，满了自动删掉最旧的
WD_EVENTS_FILE = os.path.join(PANEL_DIR, "wd_events.json")
WD_EVENTS_MAX = 20


def _load_wd_events():
    ev = read_json(WD_EVENTS_FILE, [])
    if not isinstance(ev, list):
        ev = []
    ev = [e for e in ev if isinstance(e, dict) and isinstance(e.get("t"), int) and isinstance(e.get("msg"), str)]
    return deque(ev[:WD_EVENTS_MAX], maxlen=WD_EVENTS_MAX)


WD = {"status": "ok", "fails": 0, "events": _load_wd_events(), "last_check": 0, "manual_stop": os.path.isfile(STOP_FLAG),
      "tp_off": False}


WD_STABLE = 300  # 看门狗重启后核心连续正常这么多秒，才算真正恢复（失败计数清零）


def set_manual_stop(on):
    """置位 / 清除「用户手动停止了核心」：内存 + 标志文件"""
    WD["manual_stop"] = bool(on)
    try:
        if on:
            with open(STOP_FLAG, "w") as f:
                f.write(str(int(time.time())))
        elif os.path.exists(STOP_FLAG):
            os.remove(STOP_FLAG)
    except OSError:
        pass


def wd_counts(events=None):
    """记录里的自动重启 / 切换直连 / 恢复次数"""
    c = {"restart": 0, "direct": 0, "recover": 0}
    # list() 在 C 层一次拷完：直接遍历 deque 时看门狗线程 appendleft 会抛「deque mutated during iteration」，/api/state 偶发 500
    for e in list(WD["events"] if events is None else events):
        k = e.get("kind")
        if k in c:
            c[k] += 1
    return c


def wd_event(msg, push=True, kind=""):
    e = {"t": int(time.time()), "msg": msg}
    if kind:
        e["kind"] = kind
    WD["events"].appendleft(e)  # deque(maxlen=20)：第 21 条进来时最旧的一条自动删除
    try:
        write_json(WD_EVENTS_FILE, list(WD["events"]))
    except OSError:
        pass
    print(time.strftime("%F %T"), "[watchdog]", msg, flush=True)
    if push:
        notify(msg)


def core_alive(timeout=5):
    code, _ = core("GET", "/version", timeout=timeout)
    return code == 200


def core_alive_confirmed(retries=2, gap=3):
    """看门狗用：一次 /version 超时不算无响应，再隔几秒复查，连续都失败才判定故障。
    小路由上 honk 加载大 GEO 数据、重载配置时控制接口会短暂卡几秒；一次超时就重启会误杀"""
    if core_alive():
        return True
    for _ in range(retries):
        time.sleep(gap)
        code, _ = core("GET", "/version", timeout=8)
        if code == 200:
            return True
    return False


def core_proc_alive():
    """核心进程是否还在（pid 文件 + kill 0）。用来区分「进程退出」和「进程在但控制接口卡住」"""
    try:
        with open(CORE_PID) as f:
            os.kill(int(f.read().strip()), 0)
        return True
    except Exception:
        return False


def core_fd_usage():
    """核心进程已用 / 上限文件句柄，如「1021/1024」；读不到返回空串。句柄用尽是控制接口无响应最常见的原因"""
    try:
        with open(CORE_PID) as f:
            pid = int(f.read().strip())
        used = len(os.listdir(f"/proc/{pid}/fd"))
        lim = ""
        with open(f"/proc/{pid}/limits") as f:
            for line in f:
                if line.startswith("Max open files"):
                    lim = line.split()[3]
        return f"{used}/{lim}" if lim else str(used)
    except Exception:
        return ""


HANG_LOG = os.environ.get("PANEL_HANG_LOG", "/var/log/shunt-core-hang.log")


def core_hang_dump(why):
    """控制接口无响应、进程仍在：重启前把核心日志末尾和 Go 协程栈（SIGQUIT）存进 HANG_LOG。
    start_pre 会清空核心日志，不存下来就无从知道核心当时卡在哪。只保留最近一次（最多约 512KB）"""
    try:
        with open(CORE_PID) as f:
            pid = int(f.read().strip())
        os.kill(pid, 0)
    except Exception:
        return False
    def tail(n):
        try:
            with open(CORE_LOG, "rb") as f:
                f.seek(0, 2)
                end = f.tell()
                f.seek(max(0, end - n))
                return end, f.read()
        except OSError:
            return 0, b""
    off, before = tail(64 * 1024)
    try:
        os.kill(pid, signal.SIGQUIT)  # Go 运行时收到 SIGQUIT 把所有协程栈打到 stderr（即核心日志）后退出
    except OSError:
        pass
    for _ in range(20):
        time.sleep(0.25)
        try:
            os.kill(pid, 0)
        except OSError:
            break
    time.sleep(0.3)
    end, _ = tail(0)
    dump = b""
    if end > off:
        try:
            with open(CORE_LOG, "rb") as f:
                f.seek(off)
                dump = f.read(448 * 1024)
        except OSError:
            pass
    try:
        with open(HANG_LOG, "wb") as f:
            f.write(("===== %s %s =====\\n----- 核心日志末尾 -----\\n" % (time.strftime("%F %T"), why)).encode())
            f.write(before)
            f.write("\\n----- SIGQUIT 协程栈 -----\\n".encode())
            f.write(dump)
        return True
    except OSError:
        return False


def core_last_error():
    """核心日志末尾 16KB 里最后一条 FATAL / ERROR / panic，写进看门狗事件，便于事后查原因"""
    try:
        with open(CORE_LOG, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 16 * 1024))
            lines = f.read().decode("utf-8", "ignore").splitlines()
    except OSError:
        return ""
    for line in reversed(lines):
        if "FATAL" in line or " ERROR " in line or "panic:" in line or "level=error" in line or "level=fatal" in line:
            return line.strip()[-160:]
    return ""


def watchdog_tick():
    if CORE_UPD["busy"]:  # 内核更新过程中核心会重启，不算故障
        return
    if time.time() < WD_HOLD["until"]:  # 面板自己正在重启 / 重载核心（含启动后的加载期）
        return
    d = load()
    WD["last_check"] = int(time.time())
    if not d.get("watchdog", True):
        WD["status"] = "off"
        if WD["tp_off"] and not WD["manual_stop"] and core_alive():
            WD["tp_off"] = False
        return
    if mass_testing():  # 全节点测速进行中：核心高负载，/version 可能超时，暂停故障判定
        return
    cname = "honk"
    if core_alive_confirmed():
        # 核心在跑（开机自启、SSH 手动 start）：「手动停止」已过时，恢复看门狗。
        # 只在没人控制服务时清（拿不到锁说明正在停止 / 启动，不能清）
        if WD["manual_stop"] and SVC_OP.acquire(blocking=False):
            try:
                if core_proc_alive():
                    set_manual_stop(False)
            finally:
                SVC_OP.release()
        if WD["status"] in ("restarting", "direct"):
            msg = f"{cname} 核心已恢复，eBPF 分流重新生效"
            WD["tp_off"] = False
            wd_event(msg, kind="recover")
        elif WD["tp_off"]:
            WD["tp_off"] = False
        WD["status"] = "ok"
        # 看门狗重启后核心要稳定运行 WD_STABLE 秒才把失败计数清零：以前一响应就清零，核心起来几十秒就崩溃（OOM、
        # 坏节点触发 panic）时会无限「重启 → 恢复 → 再崩」，每轮都推一条 Telegram；现在连续崩溃照样累计，第 3 次起改为直连 + 每 5 分钟重试
        if time.time() - WD.get("last_restart", 0) >= WD_STABLE:
            WD["fails"] = 0
        return
    if WD["manual_stop"]:
        WD["status"] = "stopped"
        return
    # core_alive_confirmed 最长要二十多秒，这期间可能开始了重载（设置 WD_HOLD）/ 内核更新 / 用户点了停止
    if _wd_yield():
        return
    # 拿服务锁再动手（重启、SIGQUIT 现场、撤透明代理）：拿不到说明面板 / 定时任务正在启停核心，这一轮跳过
    if not SVC_OP.acquire(blocking=False):
        return
    try:
        if _wd_yield():  # 拿锁前的瞬间可能刚开始重载 / 刚被手动停止
            return
        _wd_fail(d, cname)
    finally:
        SVC_OP.release()


def _wd_yield():
    """看门狗该让路：内核更新中、面板正在重启 / 重载核心（WD_HOLD）、核心被手动停止"""
    return bool(CORE_UPD["busy"]) or time.time() < WD_HOLD["until"] or bool(WD["manual_stop"])


def _wd_fail(d, cname):
    """确认核心无响应后的处理（调用方已持有 SVC_OP）：前 2 次自动重启，之后停掉核心让局域网直连，每 5 分钟再试一次"""
    WD["fails"] += 1
    if WD["fails"] <= 2:
        WD["status"] = "restarting"
        why = "控制接口无响应（进程仍在）" if core_proc_alive() else "进程已退出"
        err = core_last_error()
        fd = core_fd_usage() if core_proc_alive() else ""
        if fd:
            why += f"，文件句柄 {fd}"
        if fd and core_hang_dump(why):
            why += f"，现场已存到 {HANG_LOG}"
        wd_event(f"{cname} 核心{why}，第 {WD['fails']} 次自动重启" + (f"；日志最后一条错误：{err}" if err else ""),
                 push=WD["fails"] == 1, kind="restart")
        WD["last_restart"] = time.time()
        svc_restart(timeout=60, why="看门狗重启核心", cancel=lambda: WD["manual_stop"])
        return
    if WD["status"] != "direct":
        WD["status"] = "direct"
        # 停掉卡死的核心：eBPF 程序随进程退出摘除，局域网恢复直连，不把流量导向死核心
        sh(SVC + " stop", timeout=60)
        WD["tp_off"] = True
        wd_event(f"{cname} 核心重启 2 次仍无响应，已停掉核心，局域网暂时直连上网", kind="direct")
    elif WD["fails"] % 10 == 0:  # 直连状态下每 5 分钟再尝试拉起一次
        WD["last_restart"] = time.time()
        svc_restart(timeout=60, why="看门狗重启核心", cancel=lambda: WD["manual_stop"])


def load_notified():
    return read_json(NOTIFY_FILE, {})


NODE_CONFIRM_BUDGET = 90    # 逐个节点复核最多用多少秒（期间看门狗按「全节点测速中」暂停判定）


def check_nodes():
    """节点选择里所有节点都超时 → 通知（只在状态变化时发）"""
    d = load()
    if d.get("mode") == "direct" or not (d.get("tg_token") and d.get("tg_chat")):
        return  # 没配置 Telegram 时不必每 10 分钟测一遍全部节点
    # 用「🖐️ 手动选择」（select，含全部节点）测速
    pg = core_json("/proxies/" + quote(G_MANUAL))
    if not pg:
        return
    with group_slot(30) as got:  # 共用整组测速名额：排不上就跳过这一轮（10 分钟后再查），不叠加到正在进行的测速上
        if not got:
            return
        code, raw = core("GET", f"/group/{quote(G_MANUAL)}/delay?url={quote(test_url(load()))}&timeout=5000", timeout=30)
    # 只有 200（逐个节点的结果）和 504（全部节点超时）是测速结论；502 等是核心没应答（重载 / 重启中、请求超时），
    # 以前也当成「全部超时」，会误发一条「所有节点均测速超时」，下一轮又发「已恢复」
    if code not in (200, 504):
        return
    try:
        res = json.loads(raw) if code == 200 else {}
    except Exception:
        return
    if not isinstance(res, dict):
        return
    members = manual_nodes(pg)  # 手动选择里的策略组（v9.2.6 起）不算节点
    keep = set(members)
    all_down = not any(v for k, v in res.items() if (not keep or k in keep) and isinstance(v, int) and v > 0)
    st = load_notified()
    if all_down and not st.get("allnodes") and code == 200:
        # 200 却没有一个可用节点（也可能只是没轮到测），逐个节点复核后再告警
        all_down = confirm_all_down(members, NODE_CONFIRM_BUDGET)
        if all_down is None:
            return
    if all_down != bool(st.get("allnodes")):
        st["allnodes"] = all_down
        write_json(NOTIFY_FILE, st)
        notify("⚠️ 节点选择中的所有节点均测速超时，请检查订阅或网络" if all_down else "✅ 节点已恢复可用")
'''
_SRC['shunt.latency'] = '''"""节点延迟缓存"""
import base64, html, json, os, re, threading, time, urllib.parse, urllib.request, urllib.error
from urllib.parse import quote

from .errlog import log_err
from .base import BUILTIN_POLICIES, G_MANUAL, G_SEL, SIDE_GROUPS, NOTIFY_FILE, PANEL_DIR, UA, WD_INTERVAL, dl_check, read_full, test_url
from .data import load, read_json, write_json
from .core import refresh_regions
from .corehttp import core, core_json
from .groups import fake_providers
from .sysopt import proxy_opener
from .nodeprobe import NON_NODE_TYPES, group_slot, probe_nodes
from .notify import WD, check_nodes, core_alive, load_notified, notify, watchdog_tick
# 核心只在内存里保存最近几次测速记录：重载配置、重启、切换内核后全部清空，订阅节点的记录又分散在
# /proxies 与 /providers/proxies 两处，前端轮询时就会「一会有一会没有」。面板把每个节点最近一次的
# 测速结果（任意测速地址中时间最新的一条）缓存到文件，核心暂时没有记录时用缓存补上。
DELAY_FILE = os.path.join(PANEL_DIR, "delays.json")
BG_FILE = os.path.join(PANEL_DIR, "bg.img")  # 外观：自定义背景图（所有设备共用）
BG_MAX = 8 * 2**20
DELAYS = {"data": None, "saved": 0, "dirty": False}
RETEST = {"pending": False, "last": 0}
MAINSEL_FILE = os.path.join(PANEL_DIR, "mainsel.json")  # 面板里亲手切的主出口类选择组：重载 / 重启后核心选择丢了按这里补回
LBPICK_FILE = os.path.join(PANEL_DIR, "lbpick.json")  # 用户在面板里亲手让哪些内置选择组指向负载均衡组
LB_TYPES = ("LoadBalance",)
LB_MAIN = [G_SEL] + SIDE_GROUPS + ["🛡️ Google 专用"]  # 主出口类的内置选择组（含预览 Google 专用）


def note_pick(group, name, px=None):
    """面板切换选择组（PUT /proxies/<组>）成功后记下：指向负载均衡组的记入，改回其它的删除。
    fix_lb_sel 只放过这里记过的，其余来源（核心缓存里多年前的旧选择、升级迁移）一律改回默认"""
    if group not in LB_MAIN or not isinstance(name, str):
        return
    if px is None:
        px = (core_json("/proxies", timeout=5) or {}).get("proxies") or {}
    sel = read_json(MAINSEL_FILE, {})
    sel = sel if isinstance(sel, dict) else {}
    if sel.get(group) != name:
        sel[group] = name
        try:
            write_json(MAINSEL_FILE, sel)
        except OSError as e:
            log_err("记录主出口选择", e)
    picks = read_json(LBPICK_FILE, {})
    picks = picks if isinstance(picks, dict) else {}
    if (px.get(name) or {}).get("type") in LB_TYPES:
        picks[group] = name
    elif group in picks:
        picks.pop(group)
    else:
        return
    try:
        write_json(LBPICK_FILE, picks)
    except OSError as e:
        log_err("记录负载均衡选择", e)


def fix_lb_sel(px=None):
    """「🚀 节点选择」「🐟 漏网之鱼」等内置选择组指向负载均衡（⚖️ 轮询 / 哈希）组、又不是用户在面板里选的：改回默认第一项（竞技 / 节点选择）。
    来源：核心 cache 文件按组名记选择，旧版有过的「⚖️ X轮询」被删除后选择项一直留在缓存里，同名组恢复后内核自动还原成多年前的旧选择；
    返回改回的组"""
    if px is None:
        px = (core_json("/proxies", timeout=5) or {}).get("proxies") or {}
    picks = read_json(LBPICK_FILE, {})
    picks = picks if isinstance(picks, dict) else {}
    fixed = []
    sel = read_json(MAINSEL_FILE, {})
    for g, want in (sel if isinstance(sel, dict) else {}).items():  # 重新生成配置 / 核心缓存丢失后选择回到默认：按面板记录补回
        p = px.get(g) or {}
        alls = p.get("all") or []
        # 只补回「回到了默认第一项」的（配置重新生成 / 核心缓存丢失）：在别的面板 / App 里经核心接口改过的选择不覆盖
        if g in LB_MAIN and p.get("type") == "Selector" and p.get("now") != want and want in alls and p.get("now") == alls[0]:
            code, _ = core("PUT", "/proxies/" + quote(g, safe=""), {"name": want}, timeout=5)
            if code < 300:
                p["now"] = want
                print(time.strftime("%F %T"), f"[选择] {g} 已按面板记录恢复为 {want}", flush=True)
    for g in LB_MAIN:
        p = px.get(g) or {}
        now, alls = p.get("now"), p.get("all") or []
        if p.get("type") != "Selector" or not now or (px.get(now) or {}).get("type") not in LB_TYPES or picks.get(g) == now or not alls:
            continue
        to = next((n for n in alls if (px.get(n) or {}).get("type") not in LB_TYPES), alls[0])
        code, _ = core("PUT", "/proxies/" + quote(g, safe=""), {"name": to}, timeout=5)
        if code < 300:
            fixed.append(g)
            print(time.strftime("%F %T"), f"[选择] {g} 指向负载均衡组 {now}（不是在面板里选的），已改回 {to}", flush=True)
    return fixed


RETEST_BUDGET = 90  # 重载后逐个补测缺席节点的时间上限
RETEST_SETTLE = 15  # 核心起来后先等这么久：honk 自己的首轮健康检查（check_interval）会测一遍组成员，之后只补测还没有记录的
RETEST_SCORE_CAP = 24  # 全 score（无周期检查组）时补测上限：score 靠真实流量+有界探测选路，面板补测只是补延迟显示，
# 全量补测 162 个节点会把 score 省下的 Workers 配额一次吃回去（连存调参 20 次 = 3240 次），只均匀抽样这么多
_RETEST_LOCK = threading.Lock()  # 重载后补测互斥（以前各自「看一眼 pending 再置位」，同时进来会叠成两轮全量测速）


def _absent_nodes(px=None):
    """「🖐️ 手动选择」里核心还没有任何测速记录的节点；核心没应答返回 None。
    px 可由调用方传入复用（retest 还要按组策略决定补测抽样，不必再请求一次核心）"""
    if px is None:
        px = (core_json("/proxies", timeout=8) or {}).get("proxies")
    if not isinstance(px, dict) or not isinstance(px.get(G_MANUAL), dict):
        return None
    out = []
    for m in px[G_MANUAL].get("all") or []:
        p = px.get(m)
        if not isinstance(m, str) or m in BUILTIN_POLICIES:
            continue
        if isinstance(p, dict) and (p.get("all") is not None or p.get("type") in NON_NODE_TYPES):
            continue
        if not (isinstance(p, dict) and _hist_last(p)):
            out.append(m)
    return out


def _hist_last(p):
    """节点所有测速记录（history 与各地址的 extra.history）里时间最新的一条 → (延迟, 时间串)"""
    best = None
    lists = [p.get("history") or []] + [v.get("history") or [] for v in (p.get("extra") or {}).values() if isinstance(v, dict)]
    for h in lists:
        if h and isinstance(h[-1], dict) and "delay" in h[-1]:
            e = h[-1]
            if best is None or str(e.get("time") or "") > best[1]:
                best = (int(e.get("delay") or 0), str(e.get("time") or ""))
    return best


def delay_merge(px, prov_ok=True):
    """用核心的最新记录更新缓存，并给每个节点写入 _d（延迟）/ _dt（测速时间）。
    多个 /api/px 请求与 retest_soon 后台线程会同时调用：缓存的读改写和落盘都在 _DELAY_LOCK 内，
    不再出现「dictionary changed size during iteration」和两个线程同写一个 .tmp。
    prov_ok=False（订阅节点列表没取到）时不清理「已不存在」的节点，免得把订阅节点的缓存延迟全删掉"""
    with _DELAY_LOCK:
        if DELAYS["data"] is None:
            DELAYS["data"] = read_json(DELAY_FILE, {}) or {}
        data, now = DELAYS["data"], int(time.time())
        for name, p in px.items():
            if p.get("all") is not None:  # 策略组的延迟取当前节点，前端处理
                continue
            r = _hist_last(p)
            if r:
                old = data.get(name)
                if not old or old.get("ts") != r[1]:
                    # 历史：最近 12 次测速 [延迟, 时间戳]（0=失败），供综合评分（honk.node_score）；
                    # 旧格式没有 h，把旧的最近一次当作一条历史接上
                    hist = old.get("h") if isinstance(old, dict) else None
                    if not isinstance(hist, list):
                        hist = [[old["d"], old.get("at") or now]] if isinstance(old, dict) and "d" in old else []
                    hist = (hist + [[r[0], now]])[-12:]
                    data[name] = {"d": r[0], "ts": r[1], "at": now, "h": hist}
                    DELAYS["dirty"] = True
            c = data.get(name)
            if c:
                p["_d"], p["_dt"] = c["d"], c["at"]
                # 延迟年龄：缓存延迟以前不过期、不标时间，几天前的数字和刚测的一样显示。
                # _dage 秒数 + _dstale（>15 分钟）供前端标灰/加注，_dt 是测速时间戳
                p["_dage"] = max(0, now - int(c.get("at") or now))
                p["_dstale"] = p["_dage"] > 900  # 与前端 DSTALE 同口径（15 分钟；健康检查默认 600 秒一轮）
                from .honk import node_score
                sc = node_score(c.get("h"))
                if sc is not None:
                    p["_score"] = sc
                    # 评分样本数与最新样本年龄：旧样本算出的高分不能和刚测的一样显示
                    _h = [x for x in (c.get("h") or []) if isinstance(x, (list, tuple)) and x]
                    p["_score_n"] = len(_h)
                    _at = int(_h[-1][1]) if _h and len(_h[-1]) > 1 and isinstance(_h[-1][1], (int, float)) else int(c.get("at") or now)
                    p["_score_at"] = _at
                    p["_score_age"] = max(0, now - _at)
        if px and prov_ok:
            for n in [n for n in data if n not in px]:  # 节点已不存在
                data.pop(n)
                DELAYS["dirty"] = True
        if DELAYS["dirty"] and now - DELAYS["saved"] > 30:
            try:
                write_json(DELAY_FILE, data)
                DELAYS.update(saved=now, dirty=False)
            except OSError as e:
                log_err("保存延迟缓存", e)
    return px


_DELAY_LOCK = threading.Lock()


def _member_delay(px, name):
    """成员当前延迟：核心健康检查滑动平均（kernel.avg，urltest 选中依据）优先，退回最近一次 history；无记录 None"""
    p = px.get(name) or {}
    r = _hist_last(p) if isinstance(p, dict) else None
    return r[0] if r and r[0] > 0 else None


def _stale_urltest(px, tol):
    """滞后的自动组（urltest + fallback）-> {组名: 成员集}。判定：now 不在成员里 / now 无延迟记录 /
    成员过半无记录 / now 延迟比组内最低高过容差（容差 0 是有效值，不许被 or 吃掉）。
    fallback 以前不在覆盖内：主用活着但不是最快（900ms HK 主用、60ms JP 在组里）永远不触发
    覆盖测速，滑动平均不更新、生成排序也拿不到新数据；now 非最快（超容差）同样算滞后"""
    stale = {}
    for name, g in px.items():
        if not isinstance(g, dict) or str(g.get("type") or "").lower() not in ("urltest", "fallback"):
            continue
        members = [m for m in g.get("all") or [] if isinstance(m, str) and m in px
                   and isinstance(px[m], dict) and (px[m] or {}).get("all") is None]
        if len(members) < 2:
            continue
        avg = ((g.get("kernel") or {}).get("avg") or {}) if isinstance(g.get("kernel"), dict) else {}
        delays = {}
        for m in members:
            v = avg.get(m)
            delays[m] = int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 else _member_delay(px, m)
        known = [v for v in delays.values() if v]
        now = g.get("now")
        if now not in members or not delays.get(now) or len(known) * 2 < len(members) \\
                or (known and delays[now] > min(known) + tol):
            stale[name] = set(members)
    return stale


def _greedy_cover(stale):
    """贪心集合覆盖：从滞后组里挑最少几组测，成员并集盖住全部滞后组成员。
    节点滑动平均在内核里按节点共享，测覆盖组即更新其余组的判断依据（下一条新连接按新平均选），
    不必逐组全量测（10 组 × 162 成员 = 1620 次 Workers 请求/次重载，抵消 600 秒省的配额）"""
    left = set().union(*stale.values()) if stale else set()
    cand = dict(stale)
    pick = []
    while left and cand:
        # 按「新盖住成员 / 本组测速次数」挑：测一组要测它全部成员，后续轮次里
        # 只看新盖住数会为盖最后几个成员重测一个大半已覆盖的大组，配额白花
        name = max(cand, key=lambda n: (len(cand[n] & left) / max(1, len(cand[n])), len(cand[n] & left)))
        if not cand[name] & left:
            break
        pick.append(name)
        left -= cand.pop(name)
    return pick


def _cover_cost(px, names):
    """测这几组要花的测速次数：/group/<组>/delay 测组内全部成员，按成员数计"""
    return sum(len([m for m in (px.get(n) or {}).get("all") or [] if isinstance(m, str)]) for n in names)


def _pick_cover(px, stale):
    """覆盖组二选一，按测速次数比价：原生覆盖（通常是 Auto 全节点组）只有比本地贪心
    便宜才用。以前无条件优先原生：仅新加坡组 5 个成员滞后也测 Auto 162 次（32 倍
    overshoot），score 省下的配额被对齐测速吃回去。同价选本地贪心（直接测滞后组
    本身，now 立刻对齐，不必等下一条连接按共享平均重选）"""
    greedy = _greedy_cover(stale)
    native = _cover_via_native(px, stale)
    if native and _cover_cost(px, native) < _cover_cost(px, greedy):
        return native
    return greedy


def _cover_via_native(px, stale):
    """优先复用 honknative.cover_groups 的贪心覆盖（以手动选择组为被测组，返回盖住全部节点的
    自动组 tag，通常只有 auto 一组）；原生接口不可用 / 结果对不上滞后组时返回 [] 走本地贪心"""
    try:
        from .honknative import cover_groups
        from .corehttp import _honk_maps
        tags = cover_groups("manual") or []
        aliases = (_honk_maps() or [None])[0] or {}
    except Exception:
        return []
    want = set().union(*stale.values()) if stale else set()
    pick, covered = [], set()
    for t in tags:
        name = aliases.get(t, t)
        g = px.get(name)
        if not isinstance(g, dict) or str(g.get("type") or "").lower() != "urltest":
            continue
        mem = {m for m in g.get("all") or [] if isinstance(m, str)}
        if mem & want and not mem <= covered:
            pick.append(name)
            covered |= mem
    return pick if want <= covered else []


def _test_groups(names):
    done = []
    for name in names[:20]:
        with group_slot(wait=30) as got:
            if not got:
                break
            code, _raw = core("GET", f"/group/{quote(name, safe='')}/delay"
                              f"?url={quote(test_url(load()))}&timeout=5000", timeout=20)
        if code < 300:
            done.append(name)
    return done


def align_urltest_groups(px=None):
    """重载后主动测一轮「选中明显滞后」的 urltest / fallback 组，让 now 尽快对齐组内最低（v10.2.4）。
    .68 实测：重载清 history 后无流量组停在名单第一个（lazy 未触发检查），有流量组 now 也滞后
    组内最低 32–143ms，容差 20ms 解释不了。
    省配额（v10.2.8）：不再逐组全量测——贪心覆盖只测覆盖组（与 honknative.cover_groups
    的原生覆盖按测速次数比价、便宜者胜，共享滑动平均更新其余组），测完复核：仍滞后且（成员未被覆盖 / 仍缺记录）的组才补测一轮；
    仅 now 滞后但成员已被覆盖的组等下一条新连接按新平均重选，不再花配额。
    返回实际触发测速的组名列表；核心无应答返回 []"""
    if px is None:
        px = (core_json("/proxies", timeout=8) or {}).get("proxies")
    if not isinstance(px, dict):
        return []
    try:
        from .honk import honk_cfg
        _tol = honk_cfg(load()).get("tolerance")
        tol = max(0, int(_tol)) if _tol is not None else 20  # 容差 0 有效，旧写法 or 20 会把它吃掉
    except Exception:
        tol = 20
    stale = _stale_urltest(px, tol)
    if not stale:
        return []
    pick = _pick_cover(px, stale)
    done = _test_groups(pick)
    if done:
        # 复核：重读核心状态，未被覆盖成员盖住、或仍缺记录的滞后组补测；其余靠共享平均自愈
        covered = set()
        for n in done:
            covered |= {m for m in (px.get(n) or {}).get("all") or [] if isinstance(m, str)}
        px2 = (core_json("/proxies", timeout=8) or {}).get("proxies")
        if isinstance(px2, dict):
            kernel_picks(px2)
            again = {}
            for name, mem in _stale_urltest(px2, tol).items():
                if name in done:
                    continue
                g = px2.get(name) or {}
                avg = ((g.get("kernel") or {}).get("avg") or {}) if isinstance(g.get("kernel"), dict) else {}
                known = sum(1 for m in mem if avg.get(m) or _member_delay(px2, m))
                if not mem <= covered or known * 2 < len(mem) or not (avg.get(g.get("now")) or _member_delay(px2, g.get("now"))):
                    again[name] = mem
            if again:
                done += _test_groups(_greedy_cover(again))
    if done:
        print(time.strftime("%F %T"), f"[选中对齐] 已主动测速覆盖组：{'、'.join(done)}（滞后组 {len(stale)} 个）", flush=True)
    return done

_PERIODIC_TYPES = ("urltest", "fallback", "loadbalance")  # 核心按 check_interval 周期全量检查成员的组策略


def score_quota_summary(px=None):
    """智能评分（score）省配额汇总，供面板提示：score 组靠真实流量+有界探测、不做周期
    全量检查；但只要还有 urltest/fallback/loadbalance 组，核心仍按检查间隔周期测它们的
    成员——只把 YouTube 切 score、Auto/Google 还 urltest 时，周期检查量基本照旧，
    面板以前不汇总提示，用户以为已省配额。返回数据字段 + warnings（已有 warnings
    通道的接口直接并入）。px 缺省现读核心；核心无应答返回空汇总、不警告"""
    if px is None:
        try:
            px = (core_json("/proxies", timeout=3) or {}).get("proxies")
        except Exception:
            px = None
    score_groups, periodic_groups, periodic_members = [], [], set()
    if isinstance(px, dict):
        for name, g in px.items():
            if not isinstance(g, dict) or not isinstance(g.get("all"), list):
                continue
            t = str(g.get("type") or "").lower()
            if t == "score":
                score_groups.append(name)
            elif t in _PERIODIC_TYPES:
                periodic_groups.append(name)
                periodic_members |= {m for m in g["all"] if isinstance(m, str)}
    try:
        from .honk import honk_cfg
        interval = int(honk_cfg(load()).get("check_interval") or 600)
    except Exception:
        interval = 600
    warnings = []
    if score_groups and periodic_groups:
        shown = "、".join(periodic_groups[:8]) + (f" 等 {len(periodic_groups)} 个组" if len(periodic_groups) > 8 else "")
        warnings.append(f"智能评分（score）已用于 {len(score_groups)} 个组，但仍有周期检查组：{shown}。"
                        f"核心仍会每 {interval} 秒检查这些组的成员（并集约 {len(periodic_members)} 个节点，"
                        "核心可能按节点去重），只切个别组省不下多少检查量；"
                        "要省配额请把这些组也切到智能评分或手动选择")
    return {"score_groups": score_groups, "periodic_groups": periodic_groups,
            "periodic_members": len(periodic_members), "check_interval": interval,
            "warnings": warnings}


def score_quota_warnings(px=None):
    """score_quota_summary 的 warnings 列表（接口并入已有 warnings 通道用）"""
    try:
        return score_quota_summary(px)["warnings"]
    except Exception:
        return []


def _retest_targets(absent, px=None):
    """重载后补测名单：全 score（有 score 组、无周期检查组）时 absent 往往是全部节点，
    全量补测把 score 省的配额吃回去——只均匀抽样 RETEST_SCORE_CAP 个补延迟显示，
    其余靠 score 的真实流量观测/有界探测。有周期检查组时 absent 是健康检查没盖住的
    节点，照旧全补（数量通常小，且不补就一直没延迟记录）"""
    if not absent:
        return []
    s = score_quota_summary(px)
    if s["score_groups"] and not s["periodic_groups"] and len(absent) > RETEST_SCORE_CAP:
        step = len(absent) / RETEST_SCORE_CAP
        return [absent[int(i * step)] for i in range(RETEST_SCORE_CAP)]
    return list(absent)


def retest_soon(wait=6):
    """重载 / 重启后核心的测速记录清空：稍后在后台先测一轮滞后的 urltest 组对齐选中，
    再补测「🖐️ 手动选择」里还没有延迟记录的节点（逐个测，全局限并发）。
    正在补测时不再起第二轮（锁防叠加；不再用 60 秒间隔挡掉重载后的对齐）"""
    if not _RETEST_LOCK.acquire(blocking=False):
        return
    RETEST["pending"] = True

    def run():
        try:
            for _ in range(20):
                time.sleep(wait if _ == 0 else 3)
                if core_alive():
                    break
            fix_lb_sel()
            try:
                from .core import sync_mode
                sync_mode()  # 核心刚起来/重载后对账模式（手动启动、看门狗拉起都走这里补测）
            except Exception:
                pass
            # 以前起来就把全部节点测一遍，正好叠在 honk 自己的首轮健康检查上（同一批节点被测两遍）。
            # 现在先等 honk 的首轮，再只补测还没有测速记录的节点
            time.sleep(RETEST_SETTLE)
            try:
                align_urltest_groups()  # 无流量组 lazy 未触发、now 滞后最低：主动测一轮对齐（v10.2.4）
            except Exception as e:
                log_err("选中对齐测速", e)
            px = (core_json("/proxies", timeout=8) or {}).get("proxies")
            absent = _absent_nodes(px) if isinstance(px, dict) else _absent_nodes()
            targets = _retest_targets(absent, px if isinstance(px, dict) else None)
            if targets:
                if absent and len(targets) < len(absent):
                    print(time.strftime("%F %T"), f"[补测] 全智能评分：缺席节点 {len(absent)} 个只抽样补测 "
                          f"{len(targets)} 个（不全量测，省检查配额）", flush=True)
                probe_nodes(targets, RETEST_BUDGET)
            RETEST["last"] = time.time()
            proxies_merged()
        except Exception as e:
            log_err("定时测速", e)
        finally:
            RETEST["pending"] = False
            _RETEST_LOCK.release()
    try:
        threading.Thread(target=run, daemon=True).start()
    except Exception:
        RETEST["pending"] = False
        _RETEST_LOCK.release()
        raise


def bg_save(data_url):
    """data:image/...;base64,xxx → 保存背景图；只接受 JPEG / PNG / WebP / GIF"""
    m = re.match(r"data:image/[\\w.+-]+;base64,(.+)$", str(data_url or ""), re.S)
    if not m:
        return False, "图片格式不正确"
    try:
        raw = base64.b64decode(m.group(1), validate=False)
    except Exception:
        return False, "图片数据无法解析"
    if len(raw) > BG_MAX:
        return False, "图片不能超过 8MB"
    if bg_type(raw[:32]) is None:
        return False, "只支持 JPG / PNG / WebP / GIF / AVIF / BMP"
    _bg_write(raw)
    return True, "背景图已保存"


_BG_LOCK = threading.Lock()


def _bg_write(raw):
    """写背景图：上传与每日刷新 / 链接下载可能同时发生，以前共用 bg.img.tmp，两边各自 truncate + 写同一个文件，
    换上去的可能是两张图拼起来的坏文件（只显示出一部分）"""
    with _BG_LOCK:
        tmp = f"{BG_FILE}.tmp{threading.get_ident()}"
        try:
            with open(tmp, "wb") as f:
                f.write(raw)
            os.replace(tmp, BG_FILE)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)


BG_META = BG_FILE + ".json"  # 链接背景图：{"url": 链接, "daily": 每天刷新, "t": 上次下载时间}


def bg_meta():
    try:
        with open(BG_META) as f:
            m = json.load(f)
        return m if isinstance(m, dict) else {}
    except Exception:
        return {}


def bg_meta_save(m):
    try:
        if m:
            tmp = BG_META + ".tmp"
            with open(tmp, "w") as f:
                json.dump(m, f, ensure_ascii=False)
            os.replace(tmp, BG_META)
        elif os.path.exists(BG_META):
            os.remove(BG_META)
    except OSError as e:
        print("bg meta save error", e, flush=True)


def _bg_get(url, referer=""):
    """下载一次（先走代理，失败再直连）。返回 (内容, 最终地址, 错误)"""
    raw, final, err = None, url, ""
    for proxy in (True, False):
        # 每次新建 Request：走代理时 urllib 会把代理地址写进 Request，复用会让直连也连到代理端口
        h = {"User-Agent": UA, "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8"}
        if referer:
            h["Referer"] = referer
        req = urllib.request.Request(url, headers=h)
        try:
            with proxy_opener(proxy).open(req, timeout=20) as r:
                raw = read_full(r, BG_MAX + 1)
                final = getattr(r, "geturl", lambda: url)() or url
            return raw, final, ""
        except urllib.error.HTTPError as e:
            err = f"HTTP {e.code}"
        except Exception as e:
            err = str(e)[:120]
    return None, final, err


_BG_JSON_KEYS = ("imgurl", "url", "img", "image", "pic", "src", "link", "imgUrl", "image_url", "photo", "file")


def bg_extract_url(text, base):
    """随机图 PHP 接口常见的非图片返回：JSON（{"imgurl": "..."}、{"data": {"url": "..."}}、[{"url": ...}]）、
    纯文本的一行图片链接、HTML 页面（og:image / 第一个 <img>）。从中找出真正的图片地址（相对地址按 base 补全）"""
    text = (text or "").strip().lstrip("\\ufeff")
    cand = []
    if text[:1] in "[{":
        try:
            def walk(o, depth=0):
                if depth > 4:
                    return
                if isinstance(o, dict):
                    for k in _BG_JSON_KEYS:
                        v = o.get(k)
                        if isinstance(v, str):
                            cand.append(v)
                    for v in o.values():
                        if isinstance(v, (dict, list)):
                            walk(v, depth + 1)
                elif isinstance(o, list):
                    for v in o[:5]:
                        walk(v, depth + 1)
                        if isinstance(v, str):
                            cand.append(v)
            walk(json.loads(text))
        except ValueError:
            pass
    if not cand and re.match(r"^(https?:)?//\\S+$", text):
        cand.append(text)
    if not cand and "<" in text:
        for pat in (r"""<meta[^>]+(?:property|name)=["'](?:og:image|twitter:image)["'][^>]+content=["']([^"']+)""",
                    r"""<meta[^>]+content=["']([^"']+)["'][^>]+(?:property|name)=["'](?:og:image|twitter:image)""",
                    r"""<img[^>]+src=["']([^"']+)"""):
            mm = re.search(pat, text, re.I)
            if mm:
                cand.append(mm.group(1))
                break
    for c in cand:
        c = html.unescape(c.strip())
        u = urllib.parse.urljoin(base, c)
        if re.match(r"https?://\\S+$", u) and not c.startswith("data:"):
            return u
    return ""


def bg_fetch(url):
    """由路由器下载图片链接保存为背景图。必应每日壁纸这类接口会 302 跳到真实图片，urllib 自动跟随。
    随机图 PHP 接口（xxx.php、/api?format=json）有的直接回图片，有的回 JSON / 纯文本链接 / HTML，
    这里再取出其中的图片地址下载一次；防盗链返回 403 时带上本站 Referer 重试一次"""
    url = str(url or "").strip()
    if not re.match(r"https?://\\S+$", url):
        return False, "请输入 http(s) 开头的图片链接"
    target, err, raw = url, "", None
    for hop in range(2):
        try:
            dl_check(target)  # SSRF 防护：禁止内网目标（JSON 里取出的地址同样检查）
        except IOError as e:
            return False, str(e)
        raw, final, err = _bg_get(target)
        if raw is None and err == "HTTP 403":
            pu = urllib.parse.urlsplit(target)
            raw, final, err = _bg_get(target, f"{pu.scheme}://{pu.netloc}/")
        if raw is None:
            return False, "下载失败：" + (err or "无法连接")
        if len(raw) > BG_MAX:
            return False, "图片不能超过 8MB"
        if bg_type(raw[:32]) is not None:
            _bg_write(raw)
            return True, "背景图已下载到路由器"
        nxt = bg_extract_url(raw[:200000].decode("utf-8", "replace"), final) if hop == 0 else ""
        if not nxt:
            break
        target = nxt
    return False, "链接返回的不是图片（支持 JPG / PNG / WebP / GIF / AVIF / BMP，或返回图片地址的 JSON / 文本接口）"


def bg_type(head):
    if head[:3] == b"\\xff\\xd8\\xff":
        return "image/jpeg"
    if head[:8] == b"\\x89PNG\\r\\n\\x1a\\n":
        return "image/png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    if head[:4] == b"GIF8":
        return "image/gif"
    if head[4:8] == b"ftyp" and head[8:12] in (b"avif", b"avis"):
        return "image/avif"
    if head[:2] == b"BM" and len(head) >= 14:
        return "image/bmp"
    return None


def proxies_merged():
    """/proxies + 订阅节点（面板按订阅缓存拼出）合并成一份，并补上缓存的延迟"""
    a = core_json("/proxies", timeout=8)
    if a is None:
        return None
    px = dict(a.get("proxies") or {})
    try:
        pj = prov_json(px)
        prov, prov_ok = pj.get("providers") or {}, bool(pj)  # 核心没应答时 prov_json() 返回 {}
    except Exception:
        prov, prov_ok = {}, False
    for pv in prov.values():
        for n in pv.get("proxies") or []:
            if n and n.get("name"):
                cur = px.get(n["name"])
                if not cur:
                    px[n["name"]] = n
                elif not _hist_last(cur) and _hist_last(n):  # 同名节点：保留有测速记录的那份
                    cur["history"], cur["extra"] = n.get("history") or [], n.get("extra") or {}
    delay_merge(px, prov_ok)
    kernel_picks(px)
    nodes = [p for p in px.values() if p.get("all") is None and p.get("type") not in ("Direct", "Reject", "RejectDrop", "Pass", "Compatible", "Dns")]
    if nodes and not any("_d" in p for p in nodes):  # 一个延迟都没有（刚启动 / 刚重载）：后台补测
        retest_soon(1)
    return px


def kernel_picks(px):
    """自动选择组补上内核的实际判断依据（原生 API）：now 改成内核真实选中的成员（组还没被选过时不动、标 sel 为空），
    kernel.avg 是内核排序用的滑动平均，kernel.tol 是切换容差。读不到原生接口时原样不动"""
    try:
        from .honknative import group_picks
        from .corehttp import _honk_maps
        picks = group_picks()
        if not picks:
            return
        aliases = _honk_maps()[0] or {}
    except Exception:
        return
    for tag, k in picks.items():
        p = px.get(aliases.get(tag, tag))
        if not isinstance(p, dict) or not isinstance(p.get("all"), list):
            continue
        sel = aliases.get(k["sel"], k["sel"])
        if sel and sel in p["all"]:
            p["now"] = sel
        p["kernel"] = {"sel": sel, "avg": {aliases.get(n, n): v for n, v in k["avg"].items()},
                       "down": [aliases.get(n, n) for n in k["down"]], "tol": k["tol"], "kind": k.get("kind")}


def prov_json(px=None):
    """订阅节点（/providers/proxies 格式）：honk 无 provider 接口，由面板按订阅缓存拼出。
    px：调用方刚取到的 /proxies（复用，不再重复请求）"""
    return fake_providers(load(), px)
    return core_json("/providers/proxies") or {}


def px_slim(px):
    """/api/px 应答瘦身：每个节点 / 策略组的 history 与各测速地址的 extra.history 只留最后一条（前端只用最后一条）。
    每个地址保留最近 10 条记录时应答可能上 MB；
    瘦身后约 1/5。原地修改：px 是本次请求新解析出来的"""
    for p in px.values():
        if not isinstance(p, dict):
            continue
        h = p.get("history")
        if isinstance(h, list) and len(h) > 1:
            p["history"] = h[-1:]
        ex = p.get("extra")
        if isinstance(ex, dict):
            for k, v in list(ex.items()):
                if isinstance(v, dict) and isinstance(v.get("history"), list) and len(v["history"]) > 1:
                    ex[k] = dict(v, history=v["history"][-1:])
    return px


def check_subs():
    prov = prov_json().get("providers", {})
    names = {s["name"] for s in load()["subs"]}
    st = load_notified()
    changed = False
    now = time.time()
    for name, p in prov.items():
        si = p.get("subscriptionInfo") or {}
        if name not in names or not si:
            continue
        exp = int(si.get("Expire") or 0)
        k = "exp:" + name
        if exp and 0 < exp - now < 3 * 86400 and st.get(k) != exp:
            st[k] = exp
            changed = True
            notify(f"⏰ 订阅「{name}」将于 {time.strftime('%Y-%m-%d %H:%M', time.localtime(exp))} 到期")
        total, used = int(si.get("Total") or 0), int(si.get("Upload") or 0) + int(si.get("Download") or 0)
        k = "traffic:" + name
        high = total > 0 and used / total > 0.9
        if high and not st.get(k):
            notify(f"📶 订阅「{name}」流量已用 {used / total:.0%}（{used / 2**30:.1f} / {total / 2**30:.1f} GB）")
        if high != bool(st.get(k)):
            st[k] = high
            changed = True
    if changed:
        write_json(NOTIFY_FILE, st)

def monitor_loop():
    n = 0
    try:
        from .core import sync_mode
        sync_mode()  # 面板启动先对账一次：核心 cache 恢复的旧模式与面板记录不一致时立即纠正
    except Exception:
        pass
    while True:
        time.sleep(WD_INTERVAL)
        n += 1
        # refresh_regions 每 2 分钟周期核对（periodic=True）：生成配置不依赖评分/延迟（v10.2.5
        # 取消 Top10 裁剪与周期换血），只有订阅节点真变了才重载，不再清 history 拖慢 urltest 收敛
        for fn, every in ((watchdog_tick, 1), (check_nodes, 20), (check_subs, 120),
                          (lambda: refresh_regions(periodic=True), 4)):
            if n % every == 0 or (fn is check_subs and n == 2):
                try:
                    if fn is watchdog_tick or WD["status"] in ("ok", "off"):
                        fn()
                except Exception as e:
                    print("monitor error", fn.__name__, e, flush=True)
        if n % 2 == 0:  # 周期模式对账：看门狗重启核心/外部改模式后，面板记录与核心实际分叉不超过约 1 分钟
            try:
                from .core import sync_mode
                sync_mode()
            except Exception:
                pass
'''
_SRC['shunt.stats'] = '''"""流量统计"""
import threading, time

from .base import STATS_FILE
from .data import read_json, write_json
from .core import conns_snapshot
KEY_MAX = 1000  # 每天按设备 / 节点分别最多记多少个（60 天 × 上千个 IPv6 源地址时 stats.json 和内存会一直涨）
PAST_KEY_MAX = 200  # 本月已过去的日子：设备 / 节点明细只留流量最大的这么多个，其余并入「其他」
OTHER = "其他"


def _num(v):
    """字段异常（字符串 / None / 布尔 / 负数）一律当 0，不让一条坏连接拖垮整轮统计"""
    try:
        n = int(v)
    except (TypeError, ValueError):
        return 0
    return n if n > 0 and not isinstance(v, bool) else 0


def _top(m, n):
    """{名: [上, 下]} 只留流量最大的 n 个，其余合并进「其他」（总量不变）"""
    if len(m) <= n:
        return m
    items = sorted(((k, [_num(v[0]), _num(v[1])]) for k, v in m.items() if isinstance(v, (list, tuple)) and len(v) >= 2), key=lambda kv: -(kv[1][0] + kv[1][1]))
    out = {k: [v[0], v[1]] for k, v in items[:n - 1] if k != OTHER}
    rest = [0, 0]
    for k, v in items:
        if k not in out:
            rest[0] += v[0]
            rest[1] += v[1]
    out[OTHER] = rest
    return out


def compact_days(days, today, month):
    """统计只在本月汇总里用到设备 / 节点明细，「每天」只用上下行总量：
    - 不是本月的日子：去掉 dev / node 明细（以前 60 天 × 每天上千条 IPv6 源地址 / 节点全留在内存和 stats.json 里，几十 MB）
    - 本月已过去的日子：明细只留前 PAST_KEY_MAX 个
    原地修改，返回是否有变化"""
    changed = False
    for k, b in days.items():
        if k == today or not isinstance(b, dict):
            continue
        if not k.startswith(month):
            if b.get("dev") or b.get("node"):
                b["dev"], b["node"] = {}, {}
                changed = True
            continue
        for key in ("dev", "node"):
            m = b.get(key)
            if isinstance(m, dict) and len(m) > PAST_KEY_MAX:
                b[key] = _top(m, PAST_KEY_MAX)
                changed = True
    return changed


class Stats:
    def __init__(self):
        self.lock = threading.Lock()
        self.data = read_json(STATS_FILE, {"days": {}})
        if not isinstance(self.data, dict) or not isinstance(self.data.get("days"), dict):
            self.data = {"days": {}}
        self.conns, self.tot, self.saved = {}, None, time.time()
        self._compacted = ""  # 上次压缩时的日期：跨天后压缩一次昨天及更早的明细
        self._compact()

    def bucket(self, day):
        b = self.data["days"].setdefault(day, {"up": 0, "down": 0, "dev": {}, "node": {}})
        if not isinstance(b, dict):
            b = self.data["days"][day] = {"up": 0, "down": 0, "dev": {}, "node": {}}
        return b

    def poll(self):
        c = conns_snapshot(timeout=5, ttl=1)
        if c is None:
            # 快照失败不丢基线：旧写法把 conns/tot 清空，下一轮当首轮整段丢失（核心重启/热重载
            # 期间的流量全没了）。保留旧基线，恢复后按差值补记；核心真重启时累计变小走下面
            # tu<0 分支、连接 id 全换按新连接全量记，都不会重复或整段丢
            return
        if not isinstance(c, dict):
            return
        ut, dt = _num(c.get("uploadTotal")), _num(c.get("downloadTotal"))
        cur = {}
        with self.lock:
            b = self.bucket(time.strftime("%Y-%m-%d"))
            for key in ("up", "down"):
                b[key] = _num(b.get(key))
            for key in ("dev", "node"):
                if not isinstance(b.get(key), dict):
                    b[key] = {}
            first = self.tot is None
            pcu = pcd = 0  # 本轮各连接增量之和
            for x in c.get("connections") or []:
                if not isinstance(x, dict) or not x.get("id"):
                    continue  # 坏条目逐条跳过，不整轮失败（以前 int() 抛错后每轮都卡在同一条）
                up, dn = _num(x.get("upload")), _num(x.get("download"))
                cur[x["id"]] = (up, dn)
                if first:
                    continue
                pu, pd = self.conns.get(x["id"], (0, 0))
                du, dd = max(0, up - pu), max(0, dn - pd)
                if not du and not dd:
                    continue
                pcu += du
                pcd += dd
                meta = x.get("metadata") if isinstance(x.get("metadata"), dict) else {}
                src = meta.get("sourceIP") or "?"
                chains = x.get("chains") if isinstance(x.get("chains"), list) else []
                node = chains[0] if chains and isinstance(chains[0], str) else "DIRECT"
                for key, k in (("dev", src), ("node", node)):
                    m = b[key]
                    if k not in m and len(m) >= KEY_MAX:  # IPv6 隐私地址 / 大量订阅节点：每天的条目数封顶，其余并入「其他」
                        k = OTHER
                    e = m.setdefault(k, [0, 0])
                    if not isinstance(e, list) or len(e) < 2:
                        e = m[k] = [0, 0]
                    e[0] = _num(e[0]) + du
                    e[1] = _num(e[1]) + dd
            if not first:
                # 当天累计：核心累计计数的增量与各连接增量取大。累计计数变小（核心重启 / 热重载，
                # 或 honk 的 uploadTotal 只统计当前连接、连接关闭后变小）时只认连接增量，不再整段丢失或重复计入（v9.4.15）
                tu, td = ut - self.tot[0], dt - self.tot[1]
                b["up"] += max(tu, pcu) if tu >= 0 else pcu
                b["down"] += max(td, pcd) if td >= 0 else pcd
            self.tot = (ut, dt)
            self.conns = cur
        if time.time() - self.saved > 60:
            self.flush()

    def today(self):
        """顶栏「今日上传 / 下载」：当天累计，0 点换新的一天自动从 0 开始，核心重启不清零"""
        with self.lock:
            b = self.data["days"].get(time.strftime("%Y-%m-%d")) or {}
            return _num(b.get("up")), _num(b.get("down"))

    def _compact(self):
        today = time.strftime("%Y-%m-%d")
        if self._compacted == today:
            return
        with self.lock:
            compact_days(self.data["days"], today, today[:7])
        self._compacted = today

    def flush(self):
        self._compact()
        with self.lock:
            keep = sorted(self.data["days"])[-60:]
            self.data["days"] = {k: self.data["days"][k] for k in keep}
            write_json(STATS_FILE, self.data)
        self.saved = time.time()

    def report(self):
        """以前先 deepcopy 整份 60 天数据再汇总（/api/stats 每 30 秒一次，峰值翻倍）；现在在锁内直接汇总，只拷结果"""
        self._compact()
        today, month = time.strftime("%Y-%m-%d"), time.strftime("%Y-%m")
        with self.lock:
            days = self.data["days"]

            def agg(keys):
                r = {"up": 0, "down": 0, "dev": {}, "node": {}}
                for k in keys:
                    b = days[k]
                    if not isinstance(b, dict):
                        continue
                    r["up"] += _num(b.get("up"))
                    r["down"] += _num(b.get("down"))
                    for key in ("dev", "node"):
                        mm = b.get(key) if isinstance(b.get(key), dict) else {}
                        for n, v in mm.items():
                            if not isinstance(v, (list, tuple)) or len(v) < 2:
                                continue
                            e = r[key].setdefault(n, [0, 0])
                            e[0] += _num(v[0])
                            e[1] += _num(v[1])
                for key in ("dev", "node"):
                    # 明细只回前 100，但占比分母必须是全量：带上 *_total，前端拿截断列表求和会虚高
                    r[key + "_total"] = sum(u + dn for u, dn in r[key].values())
                    r[key] = sorted(([n, u, dn] for n, (u, dn) in r[key].items()), key=lambda x: -(x[1] + x[2]))[:100]
                return r
            out = {"today": agg([k for k in days if k == today]), "month": agg([k for k in days if k.startswith(month)]),
                   "days": [{"date": k, "up": _num(days[k].get("up")) if isinstance(days[k], dict) else 0, "down": _num(days[k].get("down")) if isinstance(days[k], dict) else 0} for k in sorted(days)]}
        out["arp"] = arp_table()
        return out

    def loop(self):
        while True:
            try:
                self.poll()
            except Exception as e:
                print("stats error", e, flush=True)
            time.sleep(2)  # 2 秒一轮（快照与连接页共享）：5 秒时存活不足一轮的短连接整段漏记


def arp_table():
    out = {}
    try:
        with open("/proc/net/arp") as f:
            for line in f.readlines()[1:]:
                p = line.split()
                if len(p) >= 4 and p[3] != "00:00:00:00:00:00":
                    out[p[0]] = p[3]
    except OSError:
        pass
    return out


STATS = None
'''
_SRC['shunt.unlock'] = '''"""流媒体解锁检测"""
import http.client, re, threading, urllib.request, urllib.error
from urllib.parse import quote

from .base import UA
from .sysopt import proxy_opener
def fetch(url, timeout=10, headers=None):
    h = {"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"}
    h.update(headers or {})
    req = urllib.request.Request(url, headers=h)
    try:
        with proxy_opener().open(req, timeout=timeout) as r:
            try:
                raw = r.read(600000)
            except http.client.IncompleteRead as e:
                raw = e.partial
            return r.status, r.geturl(), raw.decode("utf-8", "ignore")
    except urllib.error.HTTPError as e:
        try:
            body = e.read(200000).decode("utf-8", "ignore")
        except Exception:
            body = ""
        return e.code, e.geturl() if hasattr(e, "geturl") else url, body


def cf_loc(host):
    try:
        _, _, b = fetch(f"https://{host}/cdn-cgi/trace", timeout=8)
        m = re.search(r"^loc=([A-Z]{2})", b, re.M)
        ip = re.search(r"^ip=(\\S+)", b, re.M)
        return (m.group(1) if m else ""), (ip.group(1) if ip else "")
    except Exception:
        return "", ""


def ck_egress():
    loc, ip = cf_loc("www.cloudflare.com")
    return {"ok": bool(loc), "text": ip or "无法获取", "region": loc}


def ck_netflix():
    code, url, body = fetch("https://www.netflix.com/title/81280792")
    m = re.search(r'"requestCountry":\\{"id":"([A-Z]{2})"', body) or re.search(r'"country":"([A-Z]{2})"', body) \\
        or re.search(r"netflix\\.com/([a-z]{2})(?:-[a-z]{2})?/title", url)
    region = (m.group(1).upper() if m else "")
    if code == 200:
        return {"ok": True, "text": "完整解锁", "region": region}
    if code == 404:
        return {"ok": "partial", "text": "仅自制剧", "region": region}
    if code == 403:
        return {"ok": False, "text": "不可用（403）"}
    return {"ok": False, "text": f"未知（HTTP {code}）"}


def ck_chatgpt():
    _, _, b1 = fetch("https://ios.chat.openai.com/")
    code2, _, b2 = fetch("https://chatgpt.com/")
    region, _ = cf_loc("chatgpt.com")
    text = b1 + b2
    if "unsupported_country" in text:
        return {"ok": False, "text": "地区不支持", "region": region}
    if re.search(r"VPN|blocked|Access denied", b1, re.I) and "cf-" not in b1[:2000]:
        return {"ok": False, "text": "IP 被封锁", "region": region}
    if code2 in (200, 403) and region:
        return {"ok": True, "text": "可用", "region": region}
    return {"ok": False, "text": f"未知（HTTP {code2}）", "region": region}


def ck_disney():
    code, url, body = fetch("https://www.disneyplus.com/")
    if "unavailable" in url or "not available in your region" in body.lower():
        return {"ok": False, "text": "地区不支持"}
    m = re.search(r'"countryCode"\\s*:\\s*"([A-Z]{2})"', body) or re.search(r'Region:\\s*([A-Z]{2})', body) \\
        or re.search(r"disneyplus\\.com/(?:[a-z]{2}-)?([a-z]{2})(?:/|$)", url)
    region = m.group(1).upper() if m else ""
    if code == 200:
        return {"ok": True, "text": "可访问" if not region else "可用", "region": region}
    return {"ok": False, "text": f"不可用（HTTP {code}）", "region": region}


def ck_youtube():
    code, url, body = fetch("https://www.youtube.com/premium", headers={"Cookie": "CONSENT=YES+1"})
    if "www.google.cn" in body:
        return {"ok": False, "text": "不可用", "region": "CN"}
    m = re.search(r'"countryCode":"([A-Z]{2})"', body) or re.search(r'"INNERTUBE_CONTEXT_GL":"([A-Z]{2})"', body)
    region = m.group(1) if m else ""
    if "Premium is not available in your country" in body:
        return {"ok": False, "text": "Premium 不可用", "region": region}
    if code == 200 and ("ad-free" in body.lower() or "premium" in body.lower()):
        return {"ok": True, "text": "Premium 可用", "region": region}
    return {"ok": False, "text": f"未知（HTTP {code}）", "region": region}


def chain(group):
    """组当前实际用的节点链：🔍 Google → 地区组 → 节点名（corehttp 把面板组名翻译成 honk 组 tag）"""
    from .corehttp import core_json
    out, cur = [], group
    for _ in range(6):
        j = core_json("/proxies/" + quote(cur, safe=""), timeout=5) or {}
        nxt = j.get("now")
        if not nxt or nxt in out:
            break
        out.append(nxt)
        cur = nxt
    return out


def ck_google():
    """Google 判定的地区（YouTube Premium 页里的 countryCode，跳到 google.cn 即中国）+ 🔍 Google 组当前用的节点"""
    from .base import G_GG
    _, _, body = fetch("https://www.youtube.com/premium", headers={"Cookie": "CONSENT=YES+1"})
    m = re.search(r'"countryCode":"([A-Z]{2})"', body) or re.search(r'"INNERTUBE_CONTEXT_GL":"([A-Z]{2})"', body)
    region = "CN" if "www.google.cn" in body else (m.group(1) if m else "")
    try:
        via = chain(G_GG)
    except Exception:
        via = []
    node = via[-1] if via else "未知"
    if not region:
        return {"ok": False, "text": "无法判断（经 " + node + "）"}
    return {"ok": region != "CN", "text": ("被判为中国，经 " if region == "CN" else "经 ") + node, "region": region}


def ck_gemini():
    code, _, body = fetch("https://gemini.google.com/")
    if re.search(r'45631641(?:,null,true|\\\\?":true)', body):
        return {"ok": True, "text": "可用"}
    if code == 200:
        return {"ok": False, "text": "地区可能不支持"}
    return {"ok": False, "text": f"不可用（HTTP {code}）"}


UNLOCK = [("出口位置", ck_egress), ("Netflix", ck_netflix), ("ChatGPT", ck_chatgpt), ("Disney+", ck_disney),
          ("YouTube Premium", ck_youtube), ("Gemini", ck_gemini), ("Google 定位", ck_google)]


def unlock_test():
    out = [None] * len(UNLOCK)

    def one(i, name, fn):
        try:
            r = fn()
        except Exception as e:
            r = {"ok": False, "text": "检测失败：" + (str(e)[:60] or e.__class__.__name__)}
        r["name"] = name
        out[i] = r
    ths = [threading.Thread(target=one, args=(i, n, f)) for i, (n, f) in enumerate(UNLOCK)]
    [t.start() for t in ths]
    [t.join(30) for t in ths]
    return [o or {"name": UNLOCK[i][0], "ok": False, "text": "超时"} for i, o in enumerate(out)]
'''
_SRC['shunt.speedtest'] = '''"""「测速」页：国内（直连）/ 国外（经代理）带宽测速

- 国内：不走代理，直连下载国内大厂 CDN 上的大文件（腾讯、360），延迟测百度（与概览「直连」同一口径）
- 国外：面板本机的请求经 honk eBPF 按当前规则分流（Cloudflare 走代理），下载 Cloudflare 测速文件，延迟测 Google generate_204
- 每次多条连接并发下载 10 秒（单连接测不满百兆以上的宽带），文件读完就重新请求，结果是 10 秒内的平均速度，另记每秒的峰值
- 国内 12 条连接，同时分摊到所有能连上的下载源：腾讯等国内 CDN 对单条连接限速（约 25M），v8.7.0 只开 4 条连一个源时会卡在 100M 左右
- 国外 4 条连接，只用第一个能连上的下载源（经代理，多源没有意义）
- 测速在后台线程跑，前端轮询 GET /api/speed 显示实时速度；两项不能同时测（会互相抢带宽），同一时间只跑一个
- 最近 30 次结果保存在 speed_hist.json
"""
import os, threading, time, urllib.request

from .errlog import log_err
from .base import PANEL_DIR, UA
from .data import read_json, write_json
from .sysopt import direct_rtt, proxy_opener, site_rtt

HIST_FILE = os.path.join(PANEL_DIR, "speed_hist.json")
HIST_N = 30
DURATION = 10      # 下载计时（秒）
CONNS = 4          # 默认并发连接数（各项可用 conns 覆盖）
CHUNK = 1 << 16
KINDS = {
    "cn": {"name": "国内", "proxy": False, "ping": None, "conns": 12, "multi": True, "urls": [
        "https://dldir1.qq.com/weixin/Windows/WeChatSetup.exe",
        "https://down.360safe.com/se/360se_setup.exe",
        "https://dldir1v6.qq.com/weixin/Windows/WeChatSetup.exe",
    ]},
    "intl": {"name": "国外", "proxy": True, "ping": "https://www.google.com/generate_204", "conns": 4, "multi": False, "urls": [
        "https://speed.cloudflare.com/__down?bytes=50000000",  # Cloudflare 单次上限 50MB，读完重新请求
        "http://cachefly.cachefly.net/100mb.test",
    ]},
}
LOCK = threading.Lock()
JOB = {"kind": "", "running": False, "phase": "", "start": 0, "bytes": 0, "mbps": 0, "ms": None, "src": "", "result": {}}


def _host(u):
    return u.split("/")[2]


def _open(url, proxy, timeout=8):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Encoding": "identity", "Cache-Control": "no-cache"})
    return proxy_opener(proxy).open(req, timeout=timeout)


def _probe(u, proxy):
    try:
        r = _open(u, proxy)
        if r.status == 200:
            return u, r, ""
        r.close()
        return u, None, f"{_host(u)} HTTP {r.status}"
    except Exception as e:
        return u, None, f"{_host(u)}：{str(e)[:80]}"


def _pick(k):
    """返回能连上的下载源 [(url, 已打开的响应)] 和最后的错误。multi 的项同时试所有源、全部保留（按列表顺序）；
    否则依次试，取第一个能连上的"""
    err = "无可用下载源"
    if not k.get("multi"):
        for u in k["urls"]:
            u, r, e = _probe(u, k["proxy"])
            if r:
                return [(u, r)], ""
            err = e
        return [], err
    res = [None] * len(k["urls"])
    lk, late = threading.Lock(), [False]

    def one(i, u):
        r = _probe(u, k["proxy"])
        with lk:
            if not late[0]:
                res[i] = r
                return
        if r[1]:  # 10 秒后才连上的源：已经没人用它了，关掉响应，不留一条一直挂着的下载连接
            try:
                r[1].close()
            except Exception:
                pass
    ths = [threading.Thread(target=one, args=(i, u), daemon=True) for i, u in enumerate(k["urls"])]
    [t.start() for t in ths]
    end = time.time() + 10
    [t.join(max(0, end - time.time())) for t in ths]  # 合计最多等 10 秒（以前每个源各等 10 秒，最坏 30 秒）
    with lk:
        late[0] = True
    ok = [(u, r) for u, r, e in filter(None, res) if r]
    errs = [e for u, r, e in filter(None, res) if not r]
    return ok, (errs[-1] if errs else err)


def _core_mode():
    """核心实际模式 rule/global/direct；不可达返回 ""（未知）。带宽测速的流量由 eBPF 按
    模式分流：全局模式下「国内」也走代理、直连模式下「国外」也直连，标签必须查模式如实标注，
    旧写法不查模式，非规则模式下国内/国外标签是假的"""
    try:
        from .corehttp import core_json
        mode = str((core_json("/configs", timeout=3) or {}).get("mode") or "").lower()
        return mode if mode in ("rule", "global", "direct") else ""
    except Exception:
        return ""


def _via(kind, mode):
    """这次测速实际走什么 -> (via, 警告)。rule 模式按标签；global 全走代理；direct 全直连"""
    want = "proxy" if KINDS[kind]["proxy"] else "direct"
    if mode == "global" and want == "direct":
        return "proxy", "当前是全局模式：「国内」测速实际经代理，不是直连宽带"
    if mode == "direct" and want == "proxy":
        return "direct", "当前是直连模式：「国外」测速实际直连，不是经代理带宽"
    if not mode:
        return want, "核心模式未知（核心未运行？），国内/国外标签按规则模式标注，可能与实际出口不符"
    return want, ""


def _ping(k):
    try:
        if k["proxy"]:
            ms = site_rtt(k["ping"])
        else:
            ms = direct_rtt()
        return ms if ms and ms > 0 else -1
    except Exception:
        return -1


def run(kind, duration=DURATION, conns=None):
    """同步测一次，返回结果字典（后台线程里调用；单元测试直接调用）"""
    k = KINDS[kind]
    mode = _core_mode()
    via, warn = _via(kind, mode)
    conns = conns or k.get("conns") or CONNS
    JOB.update(phase="ping", bytes=0, mbps=0, ms=None, src="")
    ms = _ping(k)
    JOB.update(ms=ms, phase="connect")
    srcs, err = _pick(k)
    if not srcs:
        return {"ok": False, "kind": kind, "t": int(time.time()), "ms": ms, "error": err, "mode": mode, "via": via, "warn": warn}
    src = " + ".join(dict.fromkeys(_host(u) for u, _ in srcs))
    got = [0]
    lock = threading.Lock()
    t0 = time.time()
    JOB.update(src=src, phase="download", start=t0)
    end = t0 + duration
    errs = []

    def worker(url, r):
        while time.time() < end:
            try:
                if r is None:
                    r = _open(url, k["proxy"])
                while time.time() < end:
                    b = r.read(CHUNK)
                    if not b:
                        break
                    with lock:
                        got[0] += len(b)
            except Exception as e:
                errs.append(str(e)[:80])
                if len(errs) > conns * 3:
                    return
                time.sleep(0.3)
            finally:
                try:
                    r and r.close()
                except Exception:
                    pass
                r = None

    # 连接轮流分给各下载源；探测时打开的响应直接交给前几条连接用
    ths = [threading.Thread(target=worker, args=(srcs[i % len(srcs)][0], srcs[i][1] if i < len(srcs) else None), daemon=True) for i in range(conns)]
    [t.start() for t in ths]
    peak, last_b, last_t = 0.0, 0, t0
    while any(t.is_alive() for t in ths):
        time.sleep(0.5)
        now, n = time.time(), got[0]
        if now - last_t >= 1:
            peak = max(peak, (n - last_b) * 8 / (now - last_t) / 1e6)
            last_b, last_t = n, now
        JOB.update(bytes=n, mbps=round(n * 8 / max(now - t0, 0.001) / 1e6, 1))
        if now > end + 5:  # 卡住的连接不再等
            break
    dt = min(max(time.time() - t0, 0.001), duration)
    n = got[0]
    mbps = round(n * 8 / dt / 1e6, 1)
    res = {"ok": n > 0, "kind": kind, "t": int(time.time()), "ms": ms, "mbps": mbps, "peak": round(max(peak, mbps), 1),
           "mb": round(n / 1e6, 1), "src": src, "conns": conns, "mode": mode, "via": via, "warn": warn}
    if not n:
        res["error"] = errs[-1] if errs else "没有收到数据"
    return res


def hist():
    h = read_json(HIST_FILE, [])
    return h if isinstance(h, list) else []


def _save(res):
    h = (hist() + [res])[-HIST_N:]
    try:
        write_json(HIST_FILE, h)
    except OSError as e:
        log_err("speedtest", e)


def _job(kinds):
    try:
        for kind in kinds:
            JOB.update(kind=kind, phase="ping", bytes=0, mbps=0, ms=None, src="")
            try:
                res = run(kind)
            except Exception as e:
                log_err("speedtest", e)
                res = {"ok": False, "kind": kind, "t": int(time.time()), "error": str(e)[:120]}
            JOB["result"][kind] = res
            _save(res)
    finally:
        JOB.update(running=False, kind="", phase="")


def start(kind):
    """kind：cn / intl / all（先国内后国外）。已在测速时不重复开始，返回 False"""
    kinds = ["cn", "intl"] if kind == "all" else [kind] if kind in KINDS else []
    if not kinds:
        return False
    with LOCK:
        if JOB["running"]:
            return False
        JOB.update(running=True, kind=kinds[0], phase="ping", start=time.time(), bytes=0, mbps=0, ms=None, src="")
        for k in kinds:
            JOB["result"].pop(k, None)
    threading.Thread(target=_job, args=(kinds,), daemon=True).start()
    return True


def status():
    h = hist()
    last = {}
    for r in h:
        last[r.get("kind")] = r
    last.update(JOB["result"])
    return {"running": JOB["running"], "kind": JOB["kind"], "phase": JOB["phase"], "elapsed": round(time.time() - JOB["start"], 1) if JOB["running"] else 0,
            "duration": DURATION, "live": {"mbps": JOB["mbps"], "ms": JOB["ms"], "mb": round(JOB["bytes"] / 1e6, 1), "src": JOB["src"]},
            "last": {k: last.get(k) for k in KINDS}, "hist": h[::-1]}
'''
_SRC['shunt.ruletest'] = '''"""规则测试"""
import ipaddress, re, socket, threading, time, urllib.request

from .corehttp import core_json
from .logstream import core_stream
from .ruleutil import idna_domain

IP_ECHO = "https://api.ipify.org"  # 轻量 IP 回显，返回纯文本公网 IP（出口 IP 用）
def clean_target(t):
    t = t.strip()
    t = re.sub(r"^[a-z][a-z0-9+.\\-]*://", "", t, flags=re.I).split("/")[0].split("?")[0].split("#")[0]
    t = t.rpartition("@")[2]  # http://user:pw@host/ 里的用户信息不是目标（以前把「user:pw@host」整个当域名测）
    if t.startswith("["):
        return t[1:].split("]")[0]
    if t.count(":") == 1:
        t = t.split(":")[0]
    # 「example.com.」（FQDN 写法）与 example.com 是同一个域名；中文域名转 punycode 与规则/DNS 口径一致
    return idna_domain(t.lower().rstrip("."))


def is_ip(s):
    try:
        ipaddress.ip_address(s)
        return True
    except ValueError:
        return False


def chain_of(name, proxies):
    out, seen = [name], {name}
    while proxies.get(out[-1], {}).get("now") and proxies[out[-1]]["now"] not in seen:
        out.append(proxies[out[-1]]["now"])
        seen.add(out[-1])
    return out


def live_rule(host):
    """直接对目标发起 TCP 连接（honk eBPF 拦截后按规则分流），同时从 /connections
    按源端口捕获命中规则与链路。honk 无 mixed 入站口，不再用 CONNECT"""
    logs, stop = [], {}

    def reader():
        try:
            core_stream("/logs?level=info", logs.append, stop)
        except Exception:
            pass
    threading.Thread(target=reader, daemon=True).start()
    time.sleep(0.3)
    s = None
    try:
        s = socket.create_connection((host, 443), timeout=8)
        port = str(s.getsockname()[1])
        for _ in range(10):
            c = core_json("/connections") or {}
            for x in c.get("connections") or []:
                m = x.get("metadata") or {}
                if str(m.get("sourcePort")) == port:
                    return {"method": "live", "rule": x.get("rule"), "payload": x.get("rulePayload", ""),
                            "chain": list(reversed(x.get("chains") or [])), "note": "连接已建立（honk eBPF 分流）"}
            time.sleep(0.3)
        return {"error": "未在 /connections 捕获到连接（honk 可能未运行或连接太快结束）"}
    finally:
        if s is not None:
            s.close()
        stop["stop"] = True
        try:
            stop["sock"].shutdown(socket.SHUT_RDWR)
        except (KeyError, OSError):
            pass


def static_rule(host):
    """静态推演命中规则。无法静态判断的规则（geosite/geoip/逻辑/进程等）记入 uncertain：
    后面即使有确定命中也不能断言就是它（uncertain 可能先命中）；只剩 MATCH/final 兜底且
    前面有 uncertain 时不拿兜底当命中结论。IP 类规则在域名解析失败时同样 uncertain，
    不假排除。definitive=False / note 明说不确定。"""
    rules = (core_json("/rules") or {}).get("rules") or []
    proxies = (core_json("/proxies") or {}).get("proxies") or {}
    ips, uncertain = None, []

    def get_ips():
        """解析出的 IP 列表；域名解析失败/无记录返回 None（与「解析出但不命中」区分）"""
        nonlocal ips
        if ips is None:
            if is_ip(host):
                ips = [ipaddress.ip_address(host)]
            else:  # 经 honk DNS 路由解析（53 端口查询被 eBPF 拦截分流）
                found = _dns_lookup(host)
                ips = [ipaddress.ip_address(x) for x in found if is_ip(x)] or None
        return ips

    for r in rules:
        if str(r.get("proxy", "")).upper() == "PASS":
            continue  # PASS 跳过该规则、继续匹配后续
        t = re.sub(r"[-_]", "", str(r.get("type", ""))).lower()
        pl = str(r.get("payload", ""))
        hit = None
        if t == "domain":
            hit = host == pl.lower()
        elif t == "domainsuffix":
            p = pl.lower().lstrip("+.").lstrip(".")
            hit = host == p or host.endswith("." + p)
        elif t == "domainkeyword":
            hit = pl.lower() in host
        elif t == "domainregex":
            try:
                hit = bool(re.search(pl, host))
            except re.error:
                hit = None
        elif t in ("ipcidr", "ipcidr6"):
            try:
                net = ipaddress.ip_network(pl, strict=False)
                got = get_ips()
                hit = None if got is None else any(i in net for i in got if i.version == net.version)
            except ValueError:
                hit = None
        elif t == "geoip" and pl.lower() in ("private", "lan"):
            got = get_ips()
            hit = None if got is None else any(i.is_private for i in got)
        elif t == "dstport":
            hit = False
            for seg in re.split(r"[/,]", pl):
                a, _, z = seg.partition("-")
                z = z.strip() or a
                if a.strip().isdigit() and z.isdigit() and int(a) <= 443 <= int(z):
                    hit = True
        elif t == "match":
            hit = True
        geo_lan = t == "geoip" and pl.lower() in ("private", "lan") and hit is not None
        if hit is None or (t in ("geosite", "geoip", "ruleset", "and", "or", "not", "srcipcidr", "processname",
                                "processpath", "inport", "intype", "network", "srcport", "inname", "inuser") and not geo_lan):
            if len(uncertain) < 8:
                uncertain.append(f"{r.get('type')},{pl} → {r.get('proxy')}")
            continue
        if hit:
            if t == "match" and uncertain:
                return {"method": "static", "rule": "-", "payload": "", "chain": [],
                        "uncertain": uncertain, "definitive": False,
                        "note": "前面有无法静态判断的规则（见 uncertain），实际可能先命中它们；"
                                "MATCH/final 只是兜底，不作命中结论，请以实测连接/路由模拟为准"}
            out = {"method": "static", "rule": r.get("type"), "payload": pl,
                   "chain": chain_of(r.get("proxy"), proxies), "uncertain": uncertain,
                   "definitive": not uncertain}
            if uncertain:
                out["note"] = ("前面有无法静态判断的规则（见 uncertain），实际可能先命中它们，"
                               "此结果不确定，请以实测连接/路由模拟为准")
            return out
    out = {"method": "static", "rule": "-", "payload": "", "chain": [], "uncertain": uncertain,
           "definitive": not uncertain}
    if uncertain:
        out["note"] = "有无法静态判断的规则（见 uncertain），静态推演定不下来，请以实测连接/路由模拟为准"
    return out


def rule_test(target):
    host = clean_target(target)
    if not host:
        raise ValueError("请输入域名或 IP")
    res, live_err = None, ""
    try:
        res = live_rule(host)
        if "error" in res:
            live_err, res = res["error"], None
    except Exception as e:
        live_err = str(e)
    if res is None:
        res = static_rule(host)
        res["live_error"] = live_err
    res["host"] = host
    return res


def _dns_lookup(host):
    """经 honk DNS 路由解析 A 记录。核心没跑时返回空列表，不抛异常"""
    try:
        from .dnsleak import dns_probe_ip
        return dns_probe_ip(host)[1]
    except Exception:
        return []


def _fetch(url, proxy, timeout=10):
    """GET 一次（honk 无 mixed 口，proxy/direct 都由 eBPF 按规则分流，结果相同）：
    返回 {ok, status, ms} 或 {ok: False, error, ms}"""
    from .sysopt import proxy_opener
    t0 = time.time()
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with proxy_opener(proxy).open(req, timeout=timeout) as r:
            r.read(1 << 16)
            return {"ok": True, "status": r.status, "ms": int((time.time() - t0) * 1000)}
    except Exception as e:
        return {"ok": False, "ms": int((time.time() - t0) * 1000), "error": str(e)[:120]}


def _exit_ip():
    """查 api.ipify.org 的出口 IP（经 honk 分流，按该域名命中的规则走）。
    这不是目标域名的出口：目标走 youtube/ai/china 等不同规则时两者可以不同。
    拿不到时返回空串，不影响其他结果"""
    try:
        from .sysopt import proxy_opener
        with proxy_opener(True).open(IP_ECHO, timeout=8) as r:
            v = r.read(64).decode(errors="ignore").strip()
            return v if is_ip(v) else ""
    except Exception:
        return ""


def route_verify(target):
    """真实路由验证：命中规则 / 策略链（复用 rule_test）+ 真实请求 + DNS 解析 + 出口 IP。
    核心没跑、目标不通时返回可读的错误，不抛 500"""
    host = clean_target(target)
    if not host:
        raise ValueError("请输入域名或 IP")
    res = rule_test(target)
    res["dns"] = [host] if is_ip(host) else _dns_lookup(host)
    try:  # 内核路由模拟：内核自己说这个目标命中哪条规则、走哪个出站（与上面的实测互相印证）
        from .honknative import trace
        ok, tr = trace(host, ips=[x for x in res["dns"] if is_ip(x)])
        res["trace"] = tr if ok else {"error": tr}
    except Exception as e:
        res["trace"] = {"error": str(e)[:200]}
    chain = res.get("chain") or []
    res["exit_node"] = chain[-1] if chain else ""
    res["exit_ip"] = _exit_ip()
    res["exit_ip_note"] = ("exit_ip 是访问 api.ipify.org 的出口（按其命中规则），不代表目标域名出口；"
                           "目标出口以 chain / trace 为准")
    res["proxy"] = _fetch(f"https://{host}/", True)  # honk 下直连 / 代理两次请求都走 eBPF 分流、结果一致，只发一次（v9.4.13）
    return res

'''
_SRC['shunt.logstream'] = '''"""实时日志 (SSE)"""
import secrets, socket, threading, time

from .base import CTRL_HOST, CTRL_PORT
from .data import load

TICKETS = {}  # 日志流（EventSource 无法带请求头）用的一次性票据
TICKETS_MAX = 64  # 票据上限：脚本反复取票不用时，过期前也不会无限堆积
LOG_Q_MAX = 2000  # 每条日志流在面板里最多缓冲多少行（浏览器读得慢时丢最旧的）
LINE_MAX = 64 * 1024  # 单行上限：核心流里迟迟不出现换行时，缓冲不会无限增长
STREAMS_MAX = 4  # 同时打开的实时日志流上限：每条占一个线程 + 一条到核心的连接
_STREAMS = []  # 正在进行的日志流（webapi.logstream 的 stop 字典），最早的在前
_STREAMS_LOCK = threading.Lock()


def stream_begin(st):
    """登记一条新的日志流；超出上限时关掉最早的（多半是忘了关的标签页、断线重连前留下的旧连接）"""
    with _STREAMS_LOCK:
        _STREAMS.append(st)
        old = _STREAMS[:-STREAMS_MAX] if len(_STREAMS) > STREAMS_MAX else []
        del _STREAMS[:len(old)]
    for o in old:
        o["evicted"] = o["stop"] = True
        try:
            o["sock"].shutdown(socket.SHUT_RDWR)
        except (KeyError, OSError):
            pass
        ev = o.get("ev")
        if ev is not None:
            ev.set()


def stream_end(st):
    with _STREAMS_LOCK:
        if st in _STREAMS:
            _STREAMS.remove(st)


def streams_open():
    with _STREAMS_LOCK:
        return len(_STREAMS)


def core_stream(path, sink, stop, idle=None):
    """以原始 socket 读取 honk 的 chunked JSON 行流，逐行回调 sink；stop 被置位或连接断开时结束。
    idle: 超过该秒数没有数据视为断线（/traffic /memory 每秒推送，可用来发现半开连接）"""
    d = load()
    s = socket.create_connection((CTRL_HOST, CTRL_PORT), timeout=10)
    stop["sock"] = s
    if stop.get("stop"):  # 调用方在连接建立前就要求停止（浏览器已关掉日志页）：它的 shutdown 落空了，这里不能再无限期读下去
        s.close()
        return
    try:  # 任何路径（正常结束、非 200、解析出错）都关掉 socket，不靠引用计数回收
        s.settimeout(idle)
        s.sendall(f"GET {path} HTTP/1.1\\r\\nHost: {CTRL_HOST}\\r\\nAuthorization: Bearer {d['secret']}\\r\\nConnection: close\\r\\n\\r\\n".encode())
        f = s.makefile("rb")
        status = f.readline().decode("latin1")
        chunked = False
        while True:
            h = f.readline()
            if h in (b"\\r\\n", b"\\n", b""):
                break
            if h.lower().startswith(b"transfer-encoding:") and b"chunked" in h.lower():
                chunked = True
        if " 200" not in status:
            raise IOError("honk 返回 " + status.strip())
        buf = b""
        while not stop.get("stop"):
            if chunked:
                size_line = f.readline()
                if not size_line:
                    break
                size = int(size_line.split(b";")[0].strip() or b"0", 16)
                if size == 0:
                    break
                data = f.read(size)
                f.readline()
            else:
                data = f.readline()
                if not data:
                    break
            buf += data
            while b"\\n" in buf:
                line, buf = buf.split(b"\\n", 1)
                if line.strip():
                    sink(line.decode("utf-8", "ignore"))
            if len(buf) > LINE_MAX:  # 没有换行的超长数据：丢掉，不让缓冲无限增长
                buf = b""
    finally:
        s.close()


def ticket_new():
    """日志流（EventSource 无法带请求头）用的一次性票据，60 秒有效"""
    now = time.time()
    for k in [k for k, v in list(TICKETS.items()) if v <= now]:  # 多个请求线程同时取票据
        TICKETS.pop(k, None)
    while len(TICKETS) >= TICKETS_MAX:  # 先淘汰最早到期的
        items = list(TICKETS.items())  # 拷贝后再找：别的请求线程可能同时在取 / 用票据
        if not items:
            break
        TICKETS.pop(min(items, key=lambda kv: kv[1])[0], None)
    t = secrets.token_urlsafe(18)
    TICKETS[t] = now + 60
    return t


def ticket_use(t):
    exp = TICKETS.pop(str(t or ""), 0)
    return exp > time.time()
'''
_SRC['shunt.adblock'] = '''"""广告拦截（AdGuard Home 风格的域名过滤）"""
import hashlib, json, os, re, secrets, threading, time, urllib.request, urllib.error
from collections import deque

from .errlog import log_err
from .base import AB_DIR, AB_VIDEO_ALLOW, AB_STATS_FILE, UA, dl_check, read_full, udp_dns_query
from .data import _atomic_write, load, read_json, write_json
from .core import reload_core
from .notify import core_alive
from .sysopt import proxy_opener
from .ruletest import clean_target
from .logstream import core_stream
from .ruleutil import AB_PRIVACY_ALLOW, DOMAIN_RX, idna_domain, parse_ab_domain, strip_comment
from .yaml_lite import text_lines, trim_line
# 订阅 AdGuard/ABP（||domain^、@@||domain^）、hosts（0.0.0.0 domain）与纯域名列表，解析成本地域名文件：
#   ||a.com^ → "+.a.com"（含子域）；hosts / 纯域名 → "a.com"（仅该域名，与 AdGuard Home 语义一致）
# honk 生成配置时把这些域名内联成 domain()/qname() 规则，白名单优先于黑名单
CLASH_RX = re.compile(r"^(domain|domain-suffix),([^,\\s]+)(?:,.*)?$")
# ||a.com^ 拦截 a.com 及子域；|a.com^（AdGuard DNS 语法）只拦截 a.com 本身
ABP_RX = re.compile(r"^(@@)?(\\|\\|?)([^\\^/|$]+)\\^\\|?(?:\\$(.*))?$")
HOSTS_IPS = {"0.0.0.0", "127.0.0.1", "::", "::1", "0:0:0:0:0:0:0:0", "::0", "0", "255.255.255.255"}
HOSTS_SKIP = {"localhost", "localhost.localdomain", "local", "broadcasthost", "ip6-localhost", "ip6-loopback",
              "ip6-localnet", "ip6-mcastprefix", "ip6-allnodes", "ip6-allrouters", "ip6-allhosts", "0.0.0.0"}
AB_STATE = {"updating": False, "msg": "", "last": 0, "pending_ids": []}  # pending_ids：更新中又新增的列表，当前轮结束自动补下
AB_INLINE_LIMIT = 20000  # 单列表内联上限，与 honk.AB_INLINE_LIMIT 同值：超过的列表 honk 跳过不内联
AB_LOCK = threading.Lock()


def fmt_size(n):
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024 or u == "GB":
            return f"{n:.0f} {u}" if u == "B" else f"{n:.1f} {u}"
        n /= 1024


def list_id(url):
    return hashlib.md5(url.strip().encode()).hexdigest()[:8]


def norm_domain(s):
    s = idna_domain(s.strip()).lower().rstrip(".")
    if not s or "*" in s or not DOMAIN_RX.match(s):
        return None
    return s


# 元素隐藏 / 脚本注入规则（example.com##.ad、#@#、#?#、#$#、#%#）：只作用于页面元素，不能当成整站拦截
COSMETIC_RX = re.compile(r"#[@$?%]{0,3}#")
AB_PARSER = 6  # 解析器版本：变了就让已下载的列表尽快按新规则重新转换（见 schedule.ab_last_update）；v6 种子小列表 hosts 条目按后缀


AB_MODS = {"important", "badfilter"}  # 能用域名规则等价表达的修饰符；其余（$client= / $dnstype= / $denyallow= …）整条跳过


def parse_filter(text, plain_suffix=False, imp=None):
    """解析过滤列表文本。返回 (block_suffix, block_exact, allow_suffix, allow_exact, skipped)。
    - 行内注释（「||a.com^ # 说明」「a.com ! 说明」）去掉后照常解析，以前整行被当成无法识别跳过
    - 中文域名转成 punycode
    - $badfilter：取消本列表里同一条规则（同样的 @@、|| / |、域名和 $important；只看本列表）
    - $important：拦截规则照常放进 block，并另记到 imp["bs"] / imp["be"]，列表的 @@ 例外压不住它（见 ab_compose）；
      @@…$important 例外照常放进 allow，并记到 imp["as"] / imp["ae"]，连 $important 拦截也能放行。imp 为 None 时不收集"""
    bs, be, as_, ae = set(), set(), set(), set()
    skipped = 0
    abp = []  # [(allow, exact, dom, important)]：$badfilter 可能写在被取消的规则后面，最后统一处理
    bad = set()
    # text 可以是整段文本，也可以是逐行迭代器（下载的大列表流式解析，不把整份文件读进内存）
    for raw in (text_lines(text) if isinstance(text, str) else text):  # \\r\\n / \\n / 单独 \\r 换行一视同仁，去掉 BOM、首尾控制字符
        line = trim_line(raw)
        if not line or line[0] in "!#[":
            continue
        line = strip_comment(line)
        low = line.lower()
        if low.startswith("payload:"):
            continue
        if COSMETIC_RX.search(low):  # 以前按 # 截断后把「baike.baidu.com##.ad」当成拦截整个 baike.baidu.com
            skipped += 1
            continue
        if low.startswith("- "):  # Clash YAML payload：  - DOMAIN-SUFFIX,a.com / - '+.a.com'
            low = low[2:].strip().strip("'\\"")
            if not low:
                continue
        cm = CLASH_RX.match(low)
        if cm:  # Clash 规则列表：DOMAIN / DOMAIN-SUFFIX 可用，KEYWORD / IP 类无法用域名列表表达
            dom = norm_domain(cm.group(2))
            if dom:
                (bs if cm.group(1) == "domain-suffix" else be).add(dom)
            else:
                skipped += 1
            continue
        if re.match(r"^(?:domain-keyword|domain-regex|ip-cidr6?|ip-asn|geoip|geosite|process-name|user-agent|url-regex|dst-port|src-ip-cidr),", low):
            skipped += 1
            continue
        if low.startswith("|") or low.startswith("@@"):
            m = ABP_RX.match(low)
            if not m:
                # 允许 @@domain / @@|domain^ 之类的简写出现在用户白名单里
                if plain_suffix and low.startswith("@@") and norm_domain(low[2:].strip("|^")):
                    as_.add(norm_domain(low[2:].strip("|^")))
                else:
                    skipped += 1
                continue
            allow, pipes, dom, mods = m.groups()
            mset = {x.strip() for x in (mods or "").split(",")} - {""}
            # $dnsrewrite=ad-block.* 是 AdGuard DNS 弹窗列表的拦截写法，等价整域名拦截；改写到具体 IP 的不接受
            mset = {x for x in mset if not x.startswith("dnsrewrite=ad-block")}
            if mset - AB_MODS:
                skipped += 1  # $client= / $dnstype= / $denyallow= 等修饰符无法用域名规则等价表达
                continue
            dom = norm_domain(dom)
            if not dom:
                skipped += 1
                continue
            # 以前 |a.com^ / @@|a.com^ 被当成无法识别跳过，allow_exact 永远为空；用户白名单里的 @@|a.com^ 仍按后缀（兼容旧行为）
            exact = pipes == "|" and not plain_suffix
            key = (bool(allow), exact, dom, "important" in mset)
            if "badfilter" in mset:
                bad.add(key)
            else:
                abp.append(key)
            continue
        if low[0] in "|/" or any(c in low for c in "$^*/\\\\"):
            skipped += 1  # 正则、URL 规则、通配符等
            continue
        parts = low.split("#", 1)[0].split()
        if len(parts) >= 2 and parts[0] in HOSTS_IPS:
            for h in parts[1:]:
                dom = norm_domain(h)
                if dom and dom not in HOSTS_SKIP:
                    (bs if plain_suffix else be).add(dom)  # plain_suffix（默认种子小列表）：hosts 条目也按后缀拦截，父域吸收后体积最小
                elif h not in HOSTS_SKIP:
                    skipped += 1
        elif len(parts) == 1:
            dom = norm_domain(parts[0].lstrip("+."))
            if not dom:
                skipped += 1
            elif plain_suffix or parts[0].startswith("+.") or parts[0].startswith("."):
                bs.add(dom)
            else:
                be.add(dom)
        else:
            skipped += 1
    for key in abp:
        if key in bad:
            continue
        allow, exact, dom, important = key
        if allow:
            (ae if exact else as_).add(dom)
        else:
            (be if exact else bs).add(dom)
        if important and imp is not None:
            imp.setdefault(("a" if allow else "b") + ("e" if exact else "s"), set()).add(dom)
    return bs, be, as_, ae, skipped


def parents(dom, include_self):
    parts = dom.split(".")
    for i in range(0 if include_self else 1, len(parts)):
        yield ".".join(parts[i:])


def prune(suffix, exact):
    """去掉已被上级 +. 规则覆盖的条目"""
    suffix2 = {s for s in suffix if not any(p in suffix for p in parents(s, False))}
    exact2 = {e for e in exact if not any(p in suffix for p in parents(e, True))}
    return suffix2, exact2


def domain_lines(suffix, exact):
    suffix, exact = prune(suffix, exact)
    return sorted(["+." + x for x in suffix] + list(exact)), len(suffix) + len(exact)


def write_lines(path, lines):
    """唯一临时文件 + 改名（_atomic_write）：以前固定用 path + ".tmp"，后台下载列表后的合成与「保存广告拦截」同时写 allow.txt 时
    一方 os.replace 后另一方 FileNotFoundError，保存接口回 500"""
    _atomic_write(path, ("\\n".join(lines) + ("\\n" if lines else "")).encode(), mode=0o644)


def ab_meta():
    return read_json(os.path.join(AB_DIR, "meta.json"), {})


def ab_effective(d):
    """广告拦截真实生效口径 → dict。enabled（流量层）与场景 ads 同步，dns（DNS 层）独立开关：
    enabled 开 + dns 关 = 只拦流量不拦 DNS。真正决定生成层是否内联的还有 honk preset 总开关：
    preset 关时开着也不生效，如实报出来不假显示。dns_effective 是 DNS 层真实生效状态"""
    ab = d.get("adblock") if isinstance(d.get("adblock"), dict) else {}
    hk = d.get("honk") if isinstance(d.get("honk"), dict) else {}
    sc = hk.get("scenarios") if isinstance(hk.get("scenarios"), dict) else {}
    preset = bool(hk.get("preset", True))
    scenario_ads = bool(sc.get("ads", True))
    enabled = bool(ab.get("enabled"))
    dns = bool(ab.get("dns", True))
    effective = bool(preset and scenario_ads and enabled)
    return {"enabled": enabled, "dns": dns, "scenario_ads": scenario_ads,
            "preset": preset, "effective": effective, "dns_effective": bool(effective and dns)}


def _ab_file_lines(path):
    """文件非空行数（数到上限+1 就停）；文件不存在返回 None"""
    try:
        n = 0
        with open(path, encoding="utf-8", errors="ignore") as f:
            for ln in f:
                if ln.strip():
                    n += 1
                    if n > AB_INLINE_LIMIT:
                        break
        return n
    except OSError:
        return None


def ab_list_count(lid, meta=None):
    """列表实际条数以文件为准（以前优先 meta.count：文件被删/清空仍报 ok 假显示）。
    主文件不存在返回 None；meta 只作参考不再决定状态"""
    return _ab_file_lines(os.path.join(AB_DIR, lid + ".txt"))


def ab_list_state(l, d=None, meta=None):
    """单个列表的真实状态：disabled / missing（文件不存在）/ empty（文件在但拦截+例外都为空）/
    oversize（超内联上限，honk 跳过）/ ok。d 给出且总开关未生效时 ok 的列表也标 off"""
    if not l.get("enabled", True):
        return "disabled"
    n = ab_list_count(l["id"], meta)
    if n is None:
        return "missing"
    if n > AB_INLINE_LIMIT:
        return "oversize"
    if n == 0:
        # 只有 @@ 例外没有拦截条目的列表也算有效（例外仍要生效）；全空才是异常
        na = _ab_file_lines(os.path.join(AB_DIR, l["id"] + ".allow.txt")) or 0
        ni = _ab_file_lines(os.path.join(AB_DIR, l["id"] + ".impallow.txt")) or 0
        if not na and not ni:
            return "empty"
    if d is not None and not ab_effective(d)["effective"]:
        return "off"
    return "ok"


AB_LIST_MAX = 10 << 20  # 单个列表下载上限：最大的常用列表（HaGeZi Multi / AdGuard DNS）约 5–6 MB，超过 honk 也不内联（AB_INLINE_LIMIT）


def _stream_to(r, sink, limit):
    """响应体分块写进 sink（最多 limit 字节），不在内存里攒整份；提前断开按不完整报错（同 read_full）"""
    n = 0
    while True:
        chunk = r.read(65536)
        if not chunk:
            break
        n += len(chunk)
        if n > limit:
            raise ValueError("文件过大（超过 %d MB）" % (limit >> 20))
        sink.write(chunk)
    left = getattr(r, "length", None)
    if left:
        raise IOError(f"下载不完整：连接中途断开（收到 {n} 字节，还差 {left} 字节）")


def _iter_file_lines(path):
    """按行流式读（\\r\\n、\\n、单独 \\r 都算换行，去 BOM），与 text_lines 一致"""
    import codecs
    from .yaml_lite import _LINE_RX
    dec = codecs.getincrementaldecoder("utf-8")("ignore")
    carry, first = "", True
    with open(path, "rb") as f:
        while True:
            b = f.read(65536)
            buf = carry + dec.decode(b, final=not b)
            if first:
                buf, first = buf.lstrip("\\ufeff"), False
            parts = _LINE_RX.split(buf)
            carry = parts.pop() if b else ""
            yield from parts
            if not b:
                if carry:
                    yield carry
                return


def download(url, timeout=60, limit=AB_LIST_MAX, gh=None, sink=None):
    """依次尝试：GitHub 加速地址（设置了且是 GitHub 链接时）→ 经代理（mixed 端口，核心在跑时）→ 直连。
    全部失败时把每条路的原因都报出来（以前只报最后一条：国内直连 raw.githubusercontent.com 被 DNS 污染成 0.0.0.0，
    显示成「目标地址非公网，已拦截（SSRF 防护）」，真正的代理失败原因被盖掉）"""
    if gh is None:
        try:
            gh = (load().get("gh_proxy") or "").rstrip("/")
        except Exception:
            gh = ""
    gh = gh.rstrip("/")
    if "github" in url:  # GitHub 列表遵守下载方式三档；非 GitHub 地址镜像用不了，只能直连
        from .core_update import gh_order
        urls = [(pre + url) if pre else url for pre in gh_order(gh)]
    else:
        urls = [url]
    alive = core_alive()
    errs = []
    for u in urls:
        for use_proxy in ((True, False) if alive else (False,)):
            how = ("加速" if u != url else "") + ("经代理" if use_proxy else "直连")
            try:
                dl_check(u, via_proxy=use_proxy)  # SSRF 防护：直连时校验 DNS，走代理时由代理解析（字面内网 IP 永远拦截）
            except IOError as e:
                msg = str(e)
                if not use_proxy and "SSRF" in msg:
                    msg = "DNS 解析到非公网地址（可能被污染）"
                errs.append(f"{how}：{msg[:100]}")
                continue
            try:
                req = urllib.request.Request(u, headers={"User-Agent": UA})
                with proxy_opener(use_proxy).open(req, timeout=timeout) as r:
                    if sink is not None:  # 流式写文件：峰值内存与列表大小无关
                        sink.seek(0)
                        sink.truncate()
                        _stream_to(r, sink, limit)
                        return None
                    data = read_full(r, limit + 1)
                    if len(data) > limit:
                        raise ValueError("文件过大（超过 %d MB）" % (limit >> 20))
                    return data.decode("utf-8", "ignore")
            except Exception as e:
                errs.append(f"{how}：{str(e)[:100]}")
    if not alive:
        errs.append("核心未运行，未走代理")
    raise IOError("；".join(errs)[:300] or "下载失败")


def ab_fetch(lst, late=None, sfx=".new"):
    """下载并转换一个列表，写入 <id>.txt / <id>.allow.txt，返回 meta。late 置位（整体超时）后不再写文件"""
    os.makedirs(AB_DIR, exist_ok=True)
    raw = os.path.join(AB_DIR, lst["id"] + ".dl" + (sfx if late is not None else ""))
    try:
        with open(raw, "wb") as f:
            text = download(lst["url"], sink=f)
        imp = {}
        src = text if isinstance(text, str) else _iter_file_lines(raw)
        bs, be, as_, ae, skipped = parse_filter(src, plain_suffix=bool(lst.get("suffix")), imp=imp)
    finally:
        try:
            os.remove(raw)
        except OSError:
            pass
    lines, n = domain_lines(bs, be)
    alines, na = domain_lines(as_, ae)
    if not n and not na:
        raise ValueError("没有解析出任何域名，确认是 AdGuard / hosts / 域名列表格式")
    if late is not None and late.is_set():
        raise IOError("下载超时")
    sfx = sfx if late is not None else ""  # 并发更新：先写 .new，由调用方在锁内确认没超时再换上
    write_lines(os.path.join(AB_DIR, lst["id"] + ".txt" + sfx), lines)
    write_lines(os.path.join(AB_DIR, lst["id"] + ".allow.txt" + sfx), alines)
    # $important 拦截 / @@…$important 例外：单独存一份，由 ab_compose 汇总成 important.txt / allow-important.txt
    write_lines(os.path.join(AB_DIR, lst["id"] + ".imp.txt" + sfx), domain_lines(imp.get("bs", set()), imp.get("be", set()))[0])
    write_lines(os.path.join(AB_DIR, lst["id"] + ".impallow.txt" + sfx), domain_lines(imp.get("as", set()), imp.get("ae", set()))[0])
    return {"count": n, "allow": na, "skipped": skipped, "updated": int(time.time()), "error": "", "parser": AB_PARSER}


AB_LIST_FILES = (".txt", ".allow.txt", ".imp.txt", ".impallow.txt")  # 每个订阅列表转换出的文件


# 分范围的自定义黑名单：(设置键, 文件名)；对应 rule-provider ad-customcn / ad-customproxy
AB_SCOPED_BLACK = (("black_cn", "custom-cn.txt"), ("black_proxy", "custom-proxy.txt"))


def _read_domains(path, suffix, exact):
    """读 domain_lines 写出的文件（+.a.com / a.com）并入两个集合；文件不存在忽略"""
    try:
        with open(path) as f:
            for line in f:
                line = line.strip()
                if line.startswith("+."):
                    suffix.add(line[2:])
                elif line:
                    exact.add(line)
    except OSError:
        pass


def ab_compose(d):
    """根据用户黑/白名单与各列表的 @@ 规则生成 custom.txt / allow.txt，
    以及 $important：important.txt（不限范围的已启用列表里的 $important 拦截）和 allow-important.txt
    （能压过 $important 的放行：用户白名单 + 列表里的 @@…$important）。列表普通的 @@ 例外压不住 $important 拦截；
    限定了范围（只拦国内直连 / 国外代理）的列表，其 @@ 例外 / $important 只在本范围内生效，
    不进全局合成文件（生成层 honk._honk_ab_sets 按范围分别汇总，口径一致）"""
    with _COMPOSE_LOCK:  # 后台列表更新与保存接口可能同时合成：串行，几份文件来自同一次合成
        return _ab_compose(d)


_COMPOSE_LOCK = threading.RLock()


def _ab_compose(d):
    ab = d["adblock"]
    _imp = {}
    bs, be, cas, cae, _ = parse_filter("\\n".join(ab.get("black") or []), plain_suffix=True, imp=_imp)
    write_lines(os.path.join(AB_DIR, "custom.txt"), domain_lines(bs, be)[0])
    for key, fn in AB_SCOPED_BLACK:  # 分范围的自定义黑名单（其 @@/$important 不进全局合成，生成层按范围处理）
        bs, be, _, _, _ = parse_filter("\\n".join(ab.get(key) or []), plain_suffix=True)
        write_lines(os.path.join(AB_DIR, fn), domain_lines(bs, be)[0])
    ws, we, was, wae, _ = parse_filter("\\n".join(ab.get("white") or []), plain_suffix=True)
    ws = set(ws) | set(AB_VIDEO_ALLOW) | set(AB_PRIVACY_ALLOW)  # 内置视频/隐私白名单，与用户白名单同级
    suffix, exact = ws | was | cas, we | wae | cae  # 自定义黑名单里的 @@ 例外也进放行合成（与生成层一致）
    isuf, iex = set(suffix), set(exact)  # 用户白名单永远优先，$important 也压不过
    isuf |= _imp.get("as", set())
    iex |= _imp.get("ae", set())
    bsuf, bex = set(_imp.get("bs", set())), set(_imp.get("be", set()))  # 自定义黑名单的 $important
    _meta = ab_meta()
    for l in ab.get("lists", []):
        if not l.get("enabled", True):
            continue
        if ab_list_state(l, meta=_meta) == "oversize":
            continue  # 超限列表整份被 honk 跳过：它的 @@ 例外 / $important 也不能泄漏进合成文件压过别的列表
        if l.get("scope", "all") in ("cn", "proxy"):
            continue  # scoped 例外/$important 不全局化：不进 allow.txt/important.txt
        _read_domains(os.path.join(AB_DIR, l["id"] + ".allow.txt"), suffix, exact)
        _read_domains(os.path.join(AB_DIR, l["id"] + ".impallow.txt"), isuf, iex)
        _read_domains(os.path.join(AB_DIR, l["id"] + ".imp.txt"), bsuf, bex)
    write_lines(os.path.join(AB_DIR, "allow.txt"), domain_lines(suffix, exact)[0])
    write_lines(os.path.join(AB_DIR, "important.txt"), domain_lines(bsuf, bex)[0])
    # 没有 $important 拦截时放行名单没用：写成空文件
    write_lines(os.path.join(AB_DIR, "allow-important.txt"), domain_lines(isuf, iex)[0] if bsuf or bex else [])


def ab_builtin_refresh(d):
    """面板升级后内置视频白名单（AB_VIDEO_ALLOW）新增了条目、而 allow.txt 还是旧版合成的：重新合成一次。
    只在缺条目时做，不重载核心（核心启动前的 --gen 调用时新配置直接用上；运行中的由下次列表更新 / 保存生效）"""
    if not (d.get("adblock") or {}).get("enabled") or not os.path.isdir(AB_DIR):
        return False
    try:
        with open(os.path.join(AB_DIR, "allow.txt"), encoding="utf-8") as f:
            have = set(f.read().split())
    except OSError:
        have = set()
    if {"+." + x for x in list(AB_VIDEO_ALLOW) + list(AB_PRIVACY_ALLOW)} <= have:
        return False
    ab_compose(d)
    return True


def ab_apply():
    """列表文件变化后让 honk 生效：重新生成 config.dae（列表域名内联其中）并重载"""
    AB_CACHE.clear()
    return reload_core()


AB_WAIT = 240  # 串行下载广告列表整体最多等这么多秒


def adblock_update(ids=None, apply=True):
    """下载全部（或指定）启用的列表；在后台线程里调用"""
    with AB_LOCK:
        if AB_STATE["updating"]:
            if ids:  # 更新中新增的列表排队，当前轮结束自动补下（以前直接丢弃，要等下个定时周期）
                AB_STATE["pending_ids"] = sorted(set(AB_STATE.get("pending_ids") or []) | set(ids))
                return False, "正在更新中，新增列表已排队"
            return False, "正在更新中"
        AB_STATE.update(updating=True, msg="正在下载规则列表…")
    try:
        d = load()
        lists = [l for l in d["adblock"]["lists"] if l.get("enabled", True) and (not ids or l["id"] in ids)]
        meta = ab_meta()
        res = {}
        res_lock = threading.Lock()
        late = threading.Event()
        # 临时文件带本次更新的随机后缀：上一轮超时还卡着的线程迟到后清理半成品时，以前会删掉这一轮同名的 .new，
        # 这一轮就换不上新列表（meta 却记成已更新），或只换上 .txt 没换上 .allow.txt
        tag = ".new." + secrets.token_hex(4)

        def fail(l, err):
            m = dict(meta.get(l["id"]) or {})
            m.update(error=err, checked=int(time.time()))
            return m

        def one(l):
            try:
                r = ab_fetch(l, late, tag)
            except Exception as e:
                r = fail(l, str(e)[:200])
            with res_lock:
                new = [os.path.join(AB_DIR, l["id"] + s) for s in AB_LIST_FILES]
                if not late.is_set():
                    if not r.get("error"):
                        for p in new:
                            if os.path.exists(p + tag):
                                os.replace(p + tag, p)
                    res[l["id"]] = r
                for p in new:  # 迟到 / 失败留下的半成品
                    if os.path.exists(p + tag):
                        os.remove(p + tag)
        # 串行下载解析（一个后台线程逐个处理）：以前每个列表一个线程同时下载、各自整份读进内存再解析，
        # 几个大列表叠加峰值上百 MB；串行后峰值只有一个列表的解析集合
        def run_all():
            for l in lists:
                if late.is_set():
                    return
                one(l)
        th = threading.Thread(target=run_all, daemon=True)
        th.start()
        th.join(AB_WAIT)  # 整体最多等 AB_WAIT 秒，没轮到 / 没下完的记为超时
        with res_lock:  # 之后迟到的线程既不写列表文件也不改结果，meta 与磁盘上的文件一致
            late.set()
            res = dict(res)
            for l in lists:
                if l["id"] not in res:
                    res[l["id"]] = fail(l, "下载超时")
        meta.update(res)
        keep = {l["id"] for l in load()["adblock"]["lists"]}  # 已删除的列表不再留 meta（否则旧解析器标记会让每次重启都全部重下）
        meta = {k: v for k, v in meta.items() if k in keep}
        os.makedirs(AB_DIR, exist_ok=True)
        write_json(os.path.join(AB_DIR, "meta.json"), meta)
        ab_compose(load())
        bad = [l["name"] for l in lists if (res.get(l["id"]) or {}).get("error")]
        ok, msg = ab_apply() if apply else (True, "")
        AB_STATE["last"] = int(time.time())
        if bad and AB_STATE.get("retries", 0) < 3:
            AB_STATE["retry"] = int(time.time()) + 600  # 失败 10 分钟后由 sched_loop 真正触发补下（以前 retry 只写不读）
        elif not bad:
            AB_STATE.update(retry=0, retries=0)
        AB_STATE["msg"] = ("部分列表下载失败：" + "、".join(bad) if bad else "已更新 %d 个列表" % len(lists)) + ("" if ok else "；" + msg)
        return ok and not bad, AB_STATE["msg"]
    finally:
        with AB_LOCK:
            AB_STATE["updating"] = False
            pending = AB_STATE.pop("pending_ids", []) or []
            AB_STATE["pending_ids"] = []
        if pending:  # 排队的新增列表立即补下，不等定时
            threading.Thread(target=adblock_update, args=(pending,), daemon=True).start()


AB_CACHE = {}  # 列表路径 → (mtime, 后缀集合, 精确集合)：只给「查询域名」用，空闲 AB_IDLE 秒后整体释放
AB_IDLE = 300
_AB_GC = {"last": 0.0, "timer": None}
_AB_GC_LOCK = threading.Lock()


def _ab_touch():
    """记一次使用；没有待执行的释放定时器就起一个。几十万条的 HaGeZi / anti-AD 列表转成 set 要占几十 MB，
    以前查一次就常驻到下次更新，现在 5 分钟没人查就释放"""
    with _AB_GC_LOCK:
        _AB_GC["last"] = time.time()
        if _AB_GC["timer"] is None:
            _ab_arm(AB_IDLE)


def _ab_arm(delay):
    t = threading.Timer(delay, _ab_gc)
    t.daemon = True
    _AB_GC["timer"] = t
    t.start()


def _ab_gc():
    with _AB_GC_LOCK:
        left = _AB_GC["last"] + AB_IDLE - time.time()
        if left > 1:
            _ab_arm(left)
            return
        _AB_GC["timer"] = None
        AB_CACHE.clear()


def ab_sets(path):
    try:
        mt = os.path.getmtime(path)
    except OSError:
        return set(), set()
    _ab_touch()
    c = AB_CACHE.get(path)
    if c and c[0] == mt:
        return c[1], c[2]
    suf, ex = set(), set()
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line.startswith("+."):
                suf.add(line[2:])
            elif line:
                ex.add(line)
    AB_CACHE[path] = (mt, suf, ex)
    return suf, ex


def ab_match(host, sets):
    suf, ex = sets
    if host in ex:
        return host
    for p in parents(host, True):
        if p in suf:
            return "+." + p
    return None


def ab_check(target):
    """域名会被广告拦截吗——口径与 honk 生成层一致（以前 7 处不一致）：
    自定义黑/白名单按 parse_ab_domain 解析（|a.com^ 精确、@@、$important，与生成层同源）；
    内置视频/隐私白名单算放行；scoped（cn/proxy）拦截/例外只在本范围生效、结果标 maybe；
    自定义规则排在广告场景前，命中直连/代理规则时广告拦不到；场景追加域名按拖动顺序判定；
    DNS 层与流量层分别报（dns_blocked / blocked）。无法离线判定的（geosite 成员、scoped 范围）
    进 notes/maybe_blocked，不假报确定结论。"""
    if not isinstance(target, str):
        raise ValueError("请输入有效域名")
    host = clean_target(target)
    if not norm_domain(host):
        raise ValueError("请输入有效域名")
    d = load()
    ab = d["adblock"]
    eff = ab_effective(d)
    meta = ab_meta()
    states = {l["id"]: ab_list_state(l, meta=meta) for l in ab["lists"]}
    skipped = [l["name"] for l in ab["lists"] if states[l["id"]] == "oversize"]
    missing = [l["name"] for l in ab["lists"] if l.get("enabled", True)
               and states[l["id"]] in ("missing", "empty")]
    blocked, allowed, notes = [], [], []

    def _sets(entries):
        suf, ex = set(), set()
        for dom, _a, _i, exact in entries:
            (ex if exact else suf).add(dom)
        return suf, ex

    def _custom(key):
        """自定义黑名单一条列表 → (普通拦截, $important 拦截, @@ 例外, @@important 例外) 命中规则或 None"""
        blk, imp, allow, allow_imp = [], [], [], []
        for x in ab.get(key) or []:
            for dom, is_allow, is_imp, exact in parse_ab_domain(x):
                (allow_imp if is_allow and is_imp else allow if is_allow
                 else imp if is_imp else blk).append((dom, is_allow, is_imp, exact))
        return tuple(ab_match(host, _sets(v)) for v in (blk, imp, allow, allow_imp))

    # 白名单（用户 + 内置视频/隐私）：exact 口径与生成层一致（|a.com^ 只放行本身）
    white_entries = []
    for x in list(ab.get("white") or []):
        white_entries += parse_ab_domain(x)
    r_white = ab_match(host, _sets(white_entries))
    if r_white:
        allowed.append({"name": "自定义白名单", "rule": r_white})
    r_builtin = ab_match(host, (set(AB_VIDEO_ALLOW) | set(AB_PRIVACY_ALLOW), set()))
    if r_builtin:
        allowed.append({"name": "内置白名单（视频/隐私守卫）", "rule": r_builtin})
    imp_ok = bool(r_white or r_builtin)

    # 不限范围：自定义黑名单 + 订阅列表
    g_blk, g_imp, g_allow, g_allow_imp = _custom("black")
    if g_allow:
        allowed.append({"name": "自定义黑名单（@@ 例外）", "rule": g_allow})
    if g_allow_imp:
        imp_ok = True
        allowed.append({"name": "自定义黑名单（@@important 例外）", "rule": g_allow_imp})
    if g_imp:
        blocked.append({"name": "自定义黑名单（$important）", "rule": g_imp})
    elif g_blk:
        blocked.append({"name": "自定义黑名单", "rule": g_blk})
    imp_hit = bool(g_imp)
    for l in ab["lists"]:
        if not l.get("enabled", True) or states[l["id"]] == "oversize":
            continue  # 超限列表 honk 整份跳过，拦截与例外都不生效
        scope = l.get("scope") if l.get("scope") in ("cn", "proxy") else "all"
        if scope != "all":
            continue  # scoped 下面单独算 maybe，不进全局判定
        r = ab_match(host, ab_sets(os.path.join(AB_DIR, l["id"] + ".allow.txt")))
        if r:
            allowed.append({"name": l["name"] + "（@@ 例外）", "rule": r})
        r_imp = ab_match(host, ab_sets(os.path.join(AB_DIR, l["id"] + ".imp.txt")))
        r = ab_match(host, ab_sets(os.path.join(AB_DIR, l["id"] + ".txt")))
        if r_imp:
            imp_hit = True
            blocked.append({"name": l["name"] + "（$important）", "rule": r_imp})
        elif r:
            blocked.append({"name": l["name"], "rule": r})
        if ab_match(host, ab_sets(os.path.join(AB_DIR, l["id"] + ".impallow.txt"))):
            imp_ok = True
    global_hit = bool(blocked) and (not allowed or (imp_hit and not imp_ok))

    # scoped：只在国内直连（cn）/国外代理（proxy）范围内拦，离线无法判定该域名属哪边 → maybe
    maybe = []
    for scope, key, label in (("cn", "black_cn", "自定义黑名单（只拦国内直连）"),
                              ("proxy", "black_proxy", "自定义黑名单（只拦国外代理）")):
        s_blk, s_imp, s_allow, s_allow_imp = _custom(key)
        s_ok = imp_ok or bool(s_allow_imp)
        if (s_imp and not s_ok) or ((s_blk or s_imp) and not allowed and not s_allow and not s_ok):
            maybe.append({"name": label + ("（$important）" if s_imp else ""), "rule": s_imp or s_blk, "scope": scope})
    for l in ab["lists"]:
        if not l.get("enabled", True) or states[l["id"]] == "oversize":
            continue
        scope = l.get("scope") if l.get("scope") in ("cn", "proxy") else "all"
        if scope == "all":
            continue
        r = ab_match(host, ab_sets(os.path.join(AB_DIR, l["id"] + ".txt")))
        if not r:
            continue
        r_allow = ab_match(host, ab_sets(os.path.join(AB_DIR, l["id"] + ".allow.txt")))
        r_imp = ab_match(host, ab_sets(os.path.join(AB_DIR, l["id"] + ".imp.txt")))
        r_ia = ab_match(host, ab_sets(os.path.join(AB_DIR, l["id"] + ".impallow.txt")))
        if (r_imp and not imp_ok and not r_ia) or (not r_imp and not allowed and not r_allow):
            maybe.append({"name": l["name"] + ("（只拦国内直连）" if scope == "cn" else "（只拦国外代理）"),
                          "rule": r_imp or r, "scope": scope})
    if maybe:
        notes.append("限定范围的拦截命中：该域名属国内直连/国外代理哪边要看 geosite:cn 成员，离线定不下来")

    # 自定义规则排在广告场景前：命中 DOMAIN/SUFFIX/KEYWORD 规则时流量先走该规则，广告场景拦不到
    from .ruleutil import split_rule
    rule_decisive = None
    for raw in d.get("rules") or []:
        line = str(raw or "").strip()
        if not line or line.startswith("#"):
            continue
        match, policy, _f = split_rule(line)
        rtype = match.split(",", 1)[0].strip().upper()
        if rtype == "MATCH":
            break
        if "," not in match or policy.upper() == "PASS":
            continue
        value = match.split(",", 1)[1].strip().lower()
        hit = (rtype == "DOMAIN" and host == value.lstrip("+.").lstrip(".")) or \\
              (rtype == "DOMAIN-SUFFIX" and (host == value.lstrip("+.").lstrip(".")
                                             or host.endswith("." + value.lstrip("+.").lstrip(".")))) or \\
              (rtype == "DOMAIN-KEYWORD" and value and value in host)
        if hit:
            rule_decisive = (line, policy)
            break
        if rtype == "GEOSITE":
            notes.append(f"有 GEOSITE 自定义规则排在广告拦截前（{line}），是否先命中离线定不下来")
            break
    # 场景追加域名按拖动顺序：ads 追加 = 拦截；排在 ads 前的 china/steam/private/ai/media 追加先决定出口
    hk = d.get("honk") if isinstance(d.get("honk"), dict) else {}
    try:
        from .honk import honk_cfg
        hc = honk_cfg(d)
        order, extra, sc_on = hc["scenario_order"], hc["scenario_extra"], hc["scenarios"]
    except Exception:
        order, extra, sc_on = [], {}, {}
    extra_decisive = None
    for key in order:
        doms = extra.get(key) or []
        if not any(host == x or host.endswith("." + x) for x in doms):
            continue
        if key == "ads":
            extra_decisive = ("block", key)
        elif key in ("china", "steam", "private") and sc_on.get(key, True):
            extra_decisive = ("direct", key)
        elif key in ("ai", "media") and sc_on.get(key, True):
            extra_decisive = ("proxy", key)
        elif key.startswith("svc:"):
            extra_decisive = ("proxy", key)
        if extra_decisive:
            break
    if extra_decisive and extra_decisive[0] == "block" and not allowed:
        global_hit = True
        blocked.append({"name": "广告场景追加域名", "rule": host})
    if rule_decisive:
        notes.append(f"自定义规则先命中（{rule_decisive[0]}），广告场景排在其后、拦不到这条流量")
    if extra_decisive and extra_decisive[0] != "block":
        notes.append(f"场景「{extra_decisive[1]}」追加域名排在广告拦截前先决定出口，广告场景拦不到")
    if missing:
        notes.append("有列表文件缺失/为空、未生效：" + "、".join(missing[:5]))
    if not eff["dns"] and eff["enabled"]:
        notes.append("广告 DNS 层开关关着：只拦流量层，DNS 查询本身不 reject")
    if eff["dns"] and not eff["enabled"]:
        notes.append("广告总开关关着：DNS 层开关单独开也不会生效")
    # ads 拖到 china 后：路由层被国内直连影子（DNS 层仍可拦），确定性降级为 maybe 提示
    ads_shadow = "china" in order and "ads" in order and order.index("ads") > order.index("china")
    if ads_shadow and global_hit:
        notes.append("广告场景排在国内直连之后：国内域名路由层先直连、广告拦截可能被影子（DNS 层仍可拦）")
    decisive_escape = (bool(rule_decisive) and rule_decisive[1].upper() not in ("REJECT", "REJECT-DROP")) \\
        or (extra_decisive and extra_decisive[0] != "block")
    hit = global_hit and not decisive_escape
    return {"host": host, "enabled": eff["enabled"], "effective": eff["effective"],
            "dns": eff["dns"], "dns_effective": eff["dns_effective"],
            "scenario_ads": eff["scenario_ads"], "preset": eff["preset"],
            "blocked_by": blocked, "allowed_by": allowed, "skipped_lists": skipped,
            "missing_lists": missing, "maybe_blocked_by": maybe, "notes": notes,
            "maybe_blocked": bool(maybe) and eff["effective"] and not hit and not decisive_escape,
            "dns_blocked": bool(hit and eff["dns_effective"]),
            "blocked": bool(hit and eff["effective"])}


class AdStats:
    """订阅 honk debug 日志流（/logs?level=debug，与核心 log_level 无关、不用改核心日志级别），
    统计 DNS 请求数与广告拦截数；另按小时统计请求数、拦截数和 DNS 解析耗时（概览「域名过滤」）。
    honk v0.1.0-beta.7 实测：info 日志没有拦截记录，debug 日志每条 DNS 查询一行
    「DNS request route selected qtype=1 action=Reject / Upstream("remote")」，但不带域名——
    所以总数真实，被拦域名排行 / 各列表 hits 核心不提供明细（前端如实标注，不造假）。"""
    RX = re.compile(r"([a-z0-9_\\-]+(?:\\.[a-z0-9_\\-]+)+).*?\\b(?:block|reject)\\b", re.I)
    RX_ALL = re.compile(r"\\b(?:match|routing|outbound|dial)\\b", re.I)
    RX_ROUTE = re.compile(r"DNS request route selected qtype=(\\d+) action=(\\w+)")
    RX_OUTCOME = re.compile(r"DNS resolution outcome status=(\\w+) class=(\\w+) provenance=(\\w+)")
    PEND_MAX = 64  # 等结果的查询最多记这么多（结果行丢了也不会无限增长）
    REQ_BATCH = 100  # req 计数攒批：攒够这么多行或持锁时一次性合并，减少逐行加锁

    def __init__(self):
        self.lock = threading.Lock()
        self.data = read_json(AB_STATS_FILE, {"days": {}})
        self.data.setdefault("days", {})
        self.data.setdefault("hours", {})
        self.data.setdefault("dns5", {})
        self.dns_recent = deque(self.data.get("dns_recent") or [], maxlen=60)  # 最近 60 次原始耗时，刚启动时画曲线用
        # 最近 100 条 DNS 查询结果：c 缓存命中 / u 上游应答 / n 上游真实 NXDOMAIN / b 规则拦截（去广告、自定义 REJECT）/
        # a IPv6 关闭不解析 AAAA（qtype(aaaa) -> reject）/ f 查询失败。v9.4.42 前的 n 其实是全部 Reject（含 AAAA），
        # 语义不同，旧记录丢弃重新统计（dnsq_v）
        self.dnsq = deque(str(self.data.get("dnsq") or "")[-100:] if self.data.get("dnsq_v") == 2 else "", maxlen=100)
        self._dnsq_pend = []  # 还在等结果的上游查询在 dnsq 里距末尾的位置（1 = 最后一条），按先后顺序配对结果行
        self.saved = time.time()
        self._req_batch = 0  # 未持锁攒批的 req 增量（sink 系单线程调用，无竞争）

    def flush(self):
        """统计落盘（sink 里每 60 秒、关机时调用）"""
        with self.lock:
            self._merge_req_locked()
            self.data["dns_recent"] = list(self.dns_recent)
            self.data["dnsq"] = "".join(self.dnsq)
            self.data["dnsq_v"] = 2
            try:
                write_json(AB_STATS_FILE, self.data)
            except OSError:
                pass
            self.saved = time.time()

    def hour(self):
        return self.data["hours"].setdefault(time.strftime("%Y-%m-%d %H"), {"req": 0, "blk": 0, "dns": [0, 0]})

    def dns_sample(self, ms):
        with self.lock:
            h = self.hour()
            h["dns"][0] += ms
            h["dns"][1] += 1
            t = time.localtime()
            k = time.strftime("%Y-%m-%d %H:", t) + "%02d" % (t.tm_min // 5 * 5)  # 5 分钟一段，24 小时 288 段
            b = self.data["dns5"].setdefault(k, [0, 0])
            b[0] += ms
            b[1] += 1
            self.dns_recent.append(ms)

    def _merge_req_locked(self):
        """调用方已持锁：把攒批的 req 增量一次性合并"""
        if self._req_batch:
            self.hour()["req"] += self._req_batch
            self._req_batch = 0

    def _dnsq_push(self, code, pending=False):
        """调用方已持锁：记一条查询；pending 的先记 u，等结果行改成 c / n / f"""
        self.dnsq.append(code)
        self._dnsq_pend = [x + 1 for x in self._dnsq_pend if x < len(self.dnsq)]
        if pending:
            self._dnsq_pend.append(1)
            del self._dnsq_pend[:-self.PEND_MAX]

    def _dnsq_resolve(self, code):
        """调用方已持锁：最早一条还在等结果的查询定为 code（u 不用改）"""
        if not self._dnsq_pend:
            return
        off = self._dnsq_pend.pop(0)
        if code != "u" and 0 < off <= len(self.dnsq):
            self.dnsq[-off] = code

    def hit(self, host, prov):
        if host.startswith("["):
            host = host[1:-1]
        with self.lock:
            self._merge_req_locked()
            b = self.data["days"].setdefault(time.strftime("%Y-%m-%d"), {"count": 0, "top": {}, "lists": {}})
            b["count"] += 1
            if host != "?":  # 反查不到域名的未知连接只计总数，不进排行
                b["top"][host] = b["top"].get(host, 0) + 1
            key = prov[3:]
            b["lists"][key] = b["lists"].get(key, 0) + 1
            self.hour()["blk"] += 1
            if len(b["top"]) > 5000:  # 防止长尾域名无限增长
                b["top"] = dict(sorted(b["top"].items(), key=lambda x: -x[1])[:2000])

    def hit_total(self):
        """DNS 层拒绝一次（debug 日志不带域名）：只计总数与小时拦截，不进域名排行 / 列表 hits"""
        with self.lock:
            self._merge_req_locked()
            b = self.data["days"].setdefault(time.strftime("%Y-%m-%d"), {"count": 0, "top": {}, "lists": {}})
            b["count"] += 1
            self.hour()["blk"] += 1

    def sink(self, line):
        """honk debug 日志：DNS 路由行计请求 / 拦截与最近查询结果；含域名+block/reject 的行（路由层）记排行"""
        try:
            msg = json.loads(line).get("payload", line)
        except Exception:
            msg = line
        m = self.RX_ROUTE.search(msg)
        if m:
            qtype, action = int(m.group(1)), m.group(2)
            self._req_batch += 1
            if self._req_batch >= self.REQ_BATCH:
                with self.lock:
                    self._merge_req_locked()
            with self.lock:
                # 规则拒绝在请求路由阶段就定了（核心回 NODATA，不是 NXDOMAIN）：AAAA 单独算「IPv6 不解析」
                self._dnsq_push("a" if action == "Reject" and qtype == 28 else "b" if action == "Reject" else "u",
                                pending=action != "Reject")
            # qtype=28(AAAA) 的 Reject 是「IPv6 关闭不返回 AAAA」规则，不是广告拦截，不计数
            if action == "Reject" and qtype != 28:
                self.hit_total()
        elif "DNS resolution outcome" in msg:
            # 实测 beta.7 / debug.2026.12.21.1：每条查询一行「status=Accepted class=Positive|Nodata|Nxdomain
            # provenance=Upstream|Cache…」；Rejected 已在路由行记过
            mo = self.RX_OUTCOME.search(msg)
            if mo and mo.group(1) != "Rejected":
                st, cls, prov = mo.groups()
                code = "f" if st != "Accepted" else "c" if prov not in ("Upstream", "Fresh") else "n" if cls == "Nxdomain" else "u"
                with self.lock:
                    self._dnsq_resolve(code)
        elif "DNS resolution failed" in msg:  # 上游失败（回 SERVFAIL），没有 outcome 行
            with self.lock:
                self._dnsq_resolve("f")
        elif self.RX_ALL.search(msg):
            self._req_batch += 1
            if self._req_batch >= self.REQ_BATCH:
                with self.lock:
                    self._merge_req_locked()
            if "block" in msg.lower() or "reject" in msg.lower():
                mm = self.RX.search(msg)
                if mm:
                    self.hit(mm.group(1), "ad-custom")
        if time.time() - self.saved > 60:
            self.flush()

    def dns_probe(self):
        """经核心解析器查随机子域名（绕过缓存）：国内域名走直连 DNS、国外域名走代理 DNS，记录平均耗时"""
        ms = []
        for base in ("baidu.com", "google.com"):
            name = "shunt-%s.%s" % (secrets.token_hex(4), base)
            st = time.time()
            # 向公网 DNS 地址发 TXT 查询，honk eBPF 拦截 53 后按国内/国外分流到真实上游
            ok = udp_dns_query(name, 53, host="8.8.8.8", timeout=8, qtype=16)
            if ok:
                ms.append(max(1, int((time.time() - st) * 1000)))
        if ms:
            self.dns_sample(round(sum(ms) / len(ms)))

    def dns_loop(self):
        """启动后先连测 3 次（每 10 秒）让曲线马上有数据，之后每 60 秒一次"""
        time.sleep(8)
        n = 0
        while True:
            try:
                self.dns_probe()
            except Exception as e:
                log_err("广告拦截 DNS 统计", e)
            n += 1
            time.sleep(10 if n < 3 else 60)

    def today(self):
        """今天（本地自然日）拦截数"""
        with self.lock:
            return (self.data["days"].get(time.strftime("%Y-%m-%d")) or {}).get("count", 0)

    def report(self):
        """广告拦截页 / 概览「域名过滤」：今日拦截、域名排行、各列表命中、近 24 小时请求/拦截/DNS 耗时"""
        with self.lock:
            self._merge_req_locked()
            today_key = time.strftime("%Y-%m-%d")
            day = self.data["days"].get(today_key) or {"count": 0, "top": {}, "lists": {}}
            top = sorted(day.get("top", {}).items(), key=lambda x: -x[1])[:20]
            days = [{"date": k, "count": v.get("count", 0)}
                    for k, v in sorted(self.data["days"].items())[-14:]]
            now = time.time()
            hours = []
            for i in range(23, -1, -1):
                k = time.strftime("%Y-%m-%d %H", time.localtime(now - i * 3600))
                h = self.data["hours"].get(k) or {"req": 0, "blk": 0, "dns": [0, 0]}
                dns = h.get("dns") or [0, 0]
                hours.append({"hour": k, "req": h.get("req", 0), "blk": h.get("blk", 0),
                              "dns": round(dns[0] / dns[1]) if len(dns) > 1 and dns[1] else None})
            series, samples, total = [], 0, 0
            for i in range(287, -1, -1):  # 近 24 小时、5 分钟一段
                t = time.localtime(now - i * 300)
                k = time.strftime("%Y-%m-%d %H:", t) + "%02d" % (t.tm_min // 5 * 5)
                b = self.data["dns5"].get(k)
                if b and len(b) > 1 and b[1]:
                    series.append(round(b[0] / b[1])); samples += b[1]; total += b[0]
                else:
                    series.append(None)
            recent = list(self.dns_recent)
            if samples:
                dns = {"avg": round(total / samples), "series": series, "samples": samples,
                       "mode": "24h", "last": recent[-1] if recent else None}
            elif recent:
                dns = {"avg": round(sum(recent) / len(recent)), "series": recent,
                       "samples": len(recent), "mode": "recent", "last": recent[-1]}
            else:
                dns = {"avg": None, "series": [], "samples": 0, "mode": "24h", "last": None}
            q = "".join(self.dnsq)
            return {"today": day.get("count", 0), "top": [[k, v] for k, v in top],
                    "lists": dict(day.get("lists", {})), "days": days, "hours": hours,
                    "dns": dns,
                    # 前端概览「DNS 查询结果」要的对象格式（以前返回字符串，前端 q.total 永远 0、卡片空白）
                    "dnsq": {"total": len(q), "cached": q.count("c"), "upstream": q.count("u"),
                             "nx": q.count("n"), "blocked": q.count("b"), "aaaa": q.count("a"), "fail": q.count("f")}}

    def loop(self):
        while True:
            try:
                core_stream("/logs?level=debug", self.sink, {})
            except OSError:  # 内核未运行 / 断线，稍后重连
                pass
            except Exception as e:
                log_err("广告拦截统计", e)
            time.sleep(3)


AD_STATS = None

'''
_SRC['shunt.live'] = '''"""实时速率 / 内存（订阅 /traffic 与 /memory 流）"""
import json, socket, time

from .errlog import log_err
from .logstream import core_stream


LIVE = {"up": 0, "down": 0, "upTotal": 0, "downTotal": 0, "inuse": 0, "oslimit": 0, "t": 0}


def live_loop(path):
    def sink(line):
        try:
            j = json.loads(line)
        except Exception:
            return
        if path == "/memory":
            if j.get("inuse"):  # 首条消息固定为 0
                LIVE["inuse"], LIVE["oslimit"] = j["inuse"], j.get("oslimit", 0)
        else:
            LIVE.update({k: j.get(k, 0) for k in ("up", "down")})
            if "upTotal" in j or "downTotal" in j:
                LIVE.update(upTotal=j.get("upTotal", 0), downTotal=j.get("downTotal", 0), _nototal=False)
            else:  # honk 的 /traffic 不带累计值：改由 /api/live 按需从连接快照取。以前这里每 2 秒全量抓一次 /connections，
                LIVE["_nototal"] = True  # 没人打开面板也 24 小时不停（几百个连接时每次几百 KB JSON）
            LIVE["t"] = time.time()
    while True:
        try:
            core_stream(path, sink, {}, idle=15)
        except OSError:  # 内核未运行 / 断线，稍后重连
            pass
        except Exception as e:
            log_err("实时速率", e)
        LIVE.update(up=0, down=0, t=0) if path == "/traffic" else LIVE.update(inuse=0)
        time.sleep(3)


_MEM_ONCE = {"t": 0.0, "v": None}
MEM_ONCE_TTL = 10  # /api/live 每秒每个标签页一次：后台流没数据（核心停了 / 刚起）时不必每秒都新开一条到核心的连接


_PANEL_MEM = {"t": 0.0, "v": 0}


def panel_mem():
    """面板自身常驻内存（字节），5 秒缓存；读不到返回 0"""
    now = time.time()
    if now - _PANEL_MEM["t"] < 5:
        return _PANEL_MEM["v"]
    v = 0
    try:
        with open("/proc/self/status") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    v = int(line.split()[1]) * 1024
                    break
    except (OSError, ValueError, IndexError):
        pass
    _PANEL_MEM.update(t=now, v=v)
    return v


def memory_once():
    """不依赖后台线程：读取 /memory 流的前两行（首行恒为 0）；结果缓存 MEM_ONCE_TTL 秒"""
    now = time.time()
    if _MEM_ONCE["v"] is not None and now - _MEM_ONCE["t"] < MEM_ONCE_TTL:
        return dict(_MEM_ONCE["v"])
    v = _memory_once()
    _MEM_ONCE.update(t=time.time(), v=v)
    return dict(v)


def _memory_once():
    got = []
    stop = {}

    def sink(line):
        try:
            j = json.loads(line)
        except Exception:
            return
        got.append(j)
        if j.get("inuse") or len(got) >= 2:
            stop["stop"] = True
            try:
                stop["sock"].shutdown(socket.SHUT_RDWR)
            except (KeyError, OSError):
                pass
    try:
        core_stream("/memory", sink, stop, idle=3)
    except Exception:
        pass
    vals = [g for g in got if g.get("inuse")]
    return vals[-1] if vals else {"inuse": 0, "oslimit": 0}
'''
_SRC['shunt.lbtopo'] = '''"""「拓扑」页：负载均衡组（honk loadbalance 只有逐连接轮询：服务组 / 地区组 / 自定义组选了负载均衡）与成员节点的实时分布。

GET /api/lbtopo 只在打开「拓扑」页且页面可见时由前端每 2 秒请求一次：
- 成员、在线、延迟：proxies_merged()（与 /api/px 同一份，含缓存的延迟）
- 连接数、速度：conns_snapshot()（与连接页 / live / 统计共用的 2 秒快照，不额外请求内核）
  每条连接的 chains 是反向链 [节点, 组, 上层组…]，组 G 在 chains 里的前一个就是 G 选中的成员；
  速度 = 两次快照之间每条连接 upload / download 的差值 ÷ 间隔（新连接按全部字节计）。
- 顶层组（「当前链路」卡片和在用负载均衡组的起点）：规则真正引用到的策略组，见 rule_tops()。
  内核会把所有策略组都放进 GLOBAL，所以不能再拿 GLOBAL.all 当顶层（没在用的地区竞技 / 手动选择也会各出一张卡）。
"""
import threading, time

from .core import conns_snapshot
from .corehttp import core_json
from .latency import proxies_merged

_ST = {"t": 0.0, "prev": {}, "res": None, "rt": 0.0}
_RT = {"t": 0.0, "tops": None}  # 规则引用的顶层组：/rules 与模式只在重载 / 切换模式时变，缓存 5 秒
RULES_TTL = 5
_LK = threading.Lock()
_TERMINAL_NOW = {"DIRECT", "REJECT", "REJECT-DROP", "PASS", "COMPATIBLE"}
_CHAIN_TYPES = ("Selector", "URLTest", "Fallback", "Smart")


def _is_group(px, n):
    return isinstance(n, str) and n and isinstance(px.get(n), dict) and px[n].get("all") is not None


def rule_tops(px, rules, mode="rule", kind="honk"):
    """规则真正引用到的策略组（按规则顺序去重），即流量入口：
    /rules 每条的 proxy 就是目标；MATCH 是兜底，之后的规则不再生效。
    全局模式只走 GLOBAL 当前选中的组，直连模式不走任何组。
    只保留策略组；rules 为 None（核心没应答）时返回 None，由调用方退回旧口径。"""
    if not isinstance(px, dict) or rules is None:
        return None
    mode = str(mode or "rule").lower()
    out = []

    def add(n):
        if _is_group(px, n) and n != "GLOBAL" and n not in out:
            out.append(n)

    gl = px.get("GLOBAL") if isinstance(px.get("GLOBAL"), dict) else {}
    if mode == "direct":
        return out
    if mode == "global":
        add(gl.get("now"))
        return out
    for r in rules:
        if not isinstance(r, dict):
            continue
        add(r.get("proxy"))
        if str(r.get("type") or "").lower() == "match":
            break
    return out


def _rules_now(kind):
    """接口用：取 /rules 和当前模式（缓存 RULES_TTL 秒）。核心没应答时返回 None"""
    now = time.time()
    if _RT["tops"] is not None and now - _RT["t"] < RULES_TTL and _RT["tops"][2] == kind:
        return _RT["tops"]
    rj = core_json("/rules", timeout=5)
    cf = core_json("/configs", timeout=5) or {}
    if not isinstance(rj, dict):
        return None
    _RT.update(t=now, tops=(rj.get("rules") or [], cf.get("mode") or "rule", kind))
    return _RT["tops"]


def _top_groups(px):
    """旧口径（只在拿不到规则时兜底）：GLOBAL.all 里的非负载均衡组；没有 GLOBAL 时退化为不被其他组引用的非负载均衡组。
    负载均衡组本身也在 GLOBAL.all 里，但它永远是被到达的目标、不是入口——不把它算成顶层，
    否则顶层负载均衡组会永远显示。"""
    gl = px.get("GLOBAL")
    if isinstance(gl, dict) and isinstance(gl.get("all"), list):
        return [n for n in gl["all"] if isinstance(n, str) and isinstance(px.get(n), dict)
                and px[n].get("all") is not None and px[n].get("type") != "LoadBalance"]
    referenced = set()
    for p in px.values():
        if not isinstance(p, dict):
            continue
        for m in p.get("all") or []:
            if isinstance(m, str):
                referenced.add(m)
    return [n for n, p in px.items() if isinstance(p, dict) and p.get("all") is not None
            and p.get("type") != "LoadBalance" and n not in referenced]


def _active_lb(px, tops=None):
    """在活跃链路上的 LoadBalance 组名集合：从顶层策略组出发，沿当前选中（now）一路走下去。
    Selector/URLTest/Fallback/Smart 跟 now，LoadBalance 标记为在用并继续走它
    成员里是组的那些（嵌套组也跟进去）；now 指向 DIRECT/REJECT 等终端或不存在时停。防环、限深 10 层。"""
    if not isinstance(px, dict):
        return set()
    active, seen = set(), set()

    def walk(name, depth):
        if depth > 10 or name in seen:
            return
        seen.add(name)
        p = px.get(name)
        if not isinstance(p, dict):
            return
        t = p.get("type")
        if t == "LoadBalance":
            active.add(name)
            for m in p.get("all") or []:
                q = px.get(m) if isinstance(m, str) else None
                if isinstance(q, dict) and q.get("all") is not None:
                    walk(m, depth + 1)
            return
        if t in _CHAIN_TYPES:
            nxt = p.get("now")
            if isinstance(nxt, str) and nxt and nxt.upper() not in _TERMINAL_NOW:
                walk(nxt, depth + 1)

    for top in tops if tops is not None else _top_groups(px):
        walk(top, 0)
    return active


def _walk_chain(px, start):
    """从顶层组出发沿 now 走到底：落到节点返回完整 path（[顶层组, …, 节点]）；
    遇到 LoadBalance / 终端 / 不存在 / 环 / 超深（10 层）返回 None（不成链路卡片）。"""
    path, seen = [], set()
    cur = start
    while isinstance(cur, str) and cur and cur not in seen and len(path) < 10:
        seen.add(cur)
        p = px.get(cur)
        if not isinstance(p, dict):
            return None
        if p.get("type") == "LoadBalance":
            return None
        path.append(cur)
        if p.get("type") in _CHAIN_TYPES:
            nxt = p.get("now")
            if not isinstance(nxt, str) or not nxt or nxt.upper() in _TERMINAL_NOW:
                return None
            cur = nxt
            continue
        return path
    return None


def _merge_chains(walks):
    """walks: [(起点顶层组, path)]（按 GLOBAL.all 顺序）。path 互为后缀的合成一条链路，
    先出现的 path 为准；后来 walk 的起点若不在 path 里，记入 roots（共用这条链路的顶层组）。
    例如 漏网之鱼(now=节点选择) 与 节点选择都走 [节点选择, 地区组, jp] 时合成一条，roots 记两个。"""
    chains = []
    for start, path in walks:
        if not path:
            continue
        merged = False
        for c in chains:
            cp = c["path"]
            if (len(cp) <= len(path) and cp == path[-len(cp):]) or \\
               (len(path) <= len(cp) and path == cp[-len(path):]):
                if start not in cp and start not in c["roots"]:
                    c["roots"].append(start)
                merged = True
                break
        if not merged:
            chains.append({"path": list(path), "roots": [start]})
    for c in chains:
        c["_m"] = [c["path"]]  # 连接归属用的完整 path（合并后可能有多条）
    # 第二轮：顶层组之后的链路完全相同（如 Netflix → 节点选择 → 香港01 与 YouTube → 节点选择 → 香港01）合成一张卡：
    # path 只留共同部分，heads 记被合并的顶层组（前端画成第一个格子），roots 列出全部共用的组
    out, by_tail = [], {}
    for c in chains:
        tail = tuple(c["path"][1:])
        o = by_tail.get(tail) if tail else None
        if o is None:
            if tail:
                by_tail[tail] = c
            out.append(c)
            continue
        if "heads" not in o:
            o["heads"] = [o["path"][0]]
            o["path"] = list(tail)
        o["heads"].append(c["path"][0])
        o["roots"] += [r for r in c["roots"] if r not in o["roots"]]
        o["_m"] += c["_m"]
    return out


def _delay(p):
    """最近一次测速延迟；没测过返回 None（前端显示 --），0 为超时"""
    h = p.get("history") or []
    if h and isinstance(h[-1], dict):
        try:
            return int(h[-1].get("delay") or 0)
        except (TypeError, ValueError):
            return 0
    return None


def _delay_info(px, node, now, groups=()):
    """拓扑页延迟与核心选中同口径：优先核心健康检查的滑动平均（kernel.avg，urltest 就按它选），
    其次才用 history 最近一次。返回 (延迟, 来源 kernel/history/None, 时间戳)。
    以前只显示 history（面板另一时刻测的值），和核心选中依据对不上，看着像有低的却用高的。
    kernel 平均没有自带时间戳，时间记本次取数时刻（picks 缓存 ≤8 秒）"""
    for g in list(groups) + [n for n, p in px.items() if isinstance(p, dict) and isinstance(p.get("kernel"), dict)]:
        avg = ((px.get(g) or {}).get("kernel") or {}).get("avg") or {}
        if node in avg:
            try:
                return int(avg[node]), "kernel", int(now)
            except (TypeError, ValueError):
                pass
    p = px.get(node) or {}
    d = _delay(p)
    if d is None:
        return None, None, None
    h = p.get("history") or []
    t = str((h[-1] or {}).get("time") or "") if h and isinstance(h[-1], dict) else ""
    return d, "history", t or None


def lb_topo(px, conns, now, prev=None, prev_t=0.0, tops=None):
    """纯函数（测试用）：返回 (结果, 本次每条连接的 {id: (up, down)})。
    tops：规则引用的顶层组（rule_tops 的结果）；None 时按旧口径 _top_groups 兜底"""
    prev = prev or {}
    dt = now - prev_t if prev_t else 0
    fresh = not prev_t or dt <= 0 or dt > 15  # 第一次或间隔太久：速度记 0
    order = (px.get("GLOBAL") or {}).get("all") or []
    names = [n for n in order if (px.get(n) or {}).get("type") == "LoadBalance"]
    names += sorted(n for n, p in px.items() if isinstance(p, dict) and p.get("type") == "LoadBalance" and n not in names)
    if tops is None:
        tops = _top_groups(px)
    active = _active_lb(px, tops)  # 拓扑页只显示实时在用的负载均衡组
    total = len(names)
    stat = {g: {} for g in names}
    cur = {}
    conn_chains = []  # (反转后的自顶向下链, up 差值, down 差值)，供链路卡片归属
    for c in conns or []:
        if not isinstance(c, dict):
            continue
        try:
            up, dn = max(0, int(c.get("upload") or 0)), max(0, int(c.get("download") or 0))
        except (TypeError, ValueError):
            continue
        cid = c.get("id")
        if cid:
            cur[cid] = (up, dn)
        if fresh:
            du = dd = 0
        else:
            pu, pd = prev.get(cid, (0, 0))
            du, dd = max(0, up - pu), max(0, dn - pd)
        ch = c.get("chains") or []
        if ch and all(isinstance(x, str) for x in ch):
            conn_chains.append((tuple(reversed(ch)), du, dd))
        for i in range(1, len(ch)):
            g = ch[i]
            if g in stat:
                s = stat[g].setdefault(ch[i - 1], [0, 0, 0])
                s[0] += 1
                s[1] += du
                s[2] += dd
    # 当前链路卡片：顶层组沿 now 走到底落到节点的链路（走到 LB 组就停，由 LB 组卡片覆盖）；
    # path 互为后缀的合成一条，roots 合并。连接按反转后的自顶向下链以后缀匹配归属到链路卡片。
    chains = _merge_chains([(t, _walk_chain(px, t)) for t in tops])
    for c in chains:
        c["conns"] = 0
        c["up"] = 0
        c["down"] = 0
        c["delay"], c["delay_src"], c["delay_at"] = _delay_info(px, c["path"][-1], now, c["path"][:-1])
    for rch, du, dd in conn_chains:
        for c in chains:
            if any(len(rch) >= len(p) and list(rch[-len(p):]) == p for p in c["_m"]):
                c["conns"] += 1
                if not fresh:
                    c["up"] += int(du / dt)
                    c["down"] += int(dd / dt)
                break  # 链路 path 互不为后缀，一条连接最多命中一条卡片
    for c in chains:
        c.pop("_m", None)
    groups = []
    for g in names:
        p = px.get(g) or {}
        nodes, gc, gu, gd = [], 0, 0, 0
        down = set(((p.get("kernel") or {}).get("down") or [])) if isinstance(p.get("kernel"), dict) else set()
        for n in p.get("all") or []:
            q = px.get(n) or {}
            c, du, dd = stat[g].get(n, (0, 0, 0))
            up_s, dn_s = (0, 0) if fresh else (int(du / dt), int(dd / dt))
            ddly, dsrc, dat = _delay_info(px, n, now, (g,))
            # 死节点不显示在线：成员不在 /proxies 里（q 为空）或在内核 down 名单里都算不在线，
            # 旧写法 alive 缺省 True，消失的节点也画成在线
            nodes.append({"name": n, "type": q.get("type") or "",
                          "alive": bool(q) and q.get("alive", True) is not False and n not in down,
                          "delay": ddly, "delay_src": dsrc, "delay_at": dat,
                          "conns": c, "up": up_s, "down": dn_s})
            gc, gu, gd = gc + c, gu + up_s, gd + dn_s
        if g in active or gc > 0:  # 在活跃链路上，或当前有活动连接
            groups.append({"name": g, "strategy": "round-robin", "nodes": nodes, "conns": gc, "up": gu, "down": gd})
    return {"groups": groups, "total": total, "chains": chains, "t": now}, cur


def lb_topo_now():
    """接口用：多个页面同时打开时 1.5 秒内复用同一结果，避免间隔过短算出的速度失真"""
    with _LK:
        now = time.time()
        if _ST["res"] is not None and now - _ST["rt"] < 1.5:
            return _ST["res"]
        px = proxies_merged()
        if px is None:
            return None
        snap = conns_snapshot(timeout=5) or {}
        if snap and snap is _ST.get("snap") and _ST["res"] is not None:  # 连接快照还没更新（2 秒 TTL）：差值为 0，沿用上次结果
            return _ST["res"]
        _ST["snap"] = snap
        tops = None
        try:
            rr = _rules_now("honk")
            if rr is not None:
                tops = rule_tops(px, rr[0], rr[1], rr[2])
            elif _ST.get("tops") is not None:  # 核心这次没应答 /rules：沿用上次的顶层组
                tops = _ST["tops"]
        except Exception:
            tops = _ST.get("tops")
        _ST["tops"] = tops
        res, cur = lb_topo(px, snap.get("connections") or [], now, _ST["prev"], _ST["t"], tops)
        _ST.update(prev=cur, t=now, res=res, rt=now)
        return res
'''
_SRC['shunt.logclean'] = '''"""日志自动清理"""
import os, re, time

from .base import LOG_FILES, CORE_LOG
from .data import load
LOG_STATE = {"last": 0, "trimmed": []}
# init.d/shunt-core 的 start_pre 每次启动都 `: > mihomo.log` 清空核心日志：核心崩溃后看门狗 / 面板一重启，崩溃原因就没了。
# 面板在 rc-service start / restart 之前把当前日志末尾另存到 mihomo.log.prev（追加，最多 PREV_KEEP 行，按次分隔），
# 「日志」页在当前日志很短（刚重启）时把它一起显示
PREV_LOG = CORE_LOG + ".prev"
PREV_RUN_LINES = 200
PREV_KEEP = 600
_ANSI = re.compile(r"\\x1b\\[[0-9;]*m")
_FATAL = re.compile(r"panic:|FATAL|level=fatal|fatal error:")


def _tail_lines(path, n, cap=128 * 1024):
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - cap))
            raw = f.read()
    except OSError:
        return []
    lines = _ANSI.sub("", raw.decode("utf-8", "ignore")).splitlines()
    if size > cap and lines:
        lines = lines[1:]  # 第一行可能被截断
    return lines[-n:]


def core_log_keep(why="重启核心"):
    """启动 / 重启核心之前调用：把当前核心日志最后 PREV_RUN_LINES 行追加到 PREV_LOG（先写临时文件再改名）。
    日志为空（已经被清过）时不动 PREV_LOG，免得连续重启把真正的崩溃记录覆盖掉。
    上次运行里有 panic / fatal 时记入面板错误（「诊断」页可见）。返回是否保存了"""
    cur = _tail_lines(CORE_LOG, PREV_RUN_LINES)
    if not any(l.strip() for l in cur):
        return False
    old = _tail_lines(PREV_LOG, PREV_KEEP)
    head = f"===== {time.strftime('%F %T')} {why}前，上次运行的最后 {len(cur)} 行 ====="
    keep = old[-max(0, PREV_KEEP - len(cur) - 1):] if PREV_KEEP > len(cur) + 1 else []
    tmp = f"{PREV_LOG}.tmp{os.getpid()}"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write("\\n".join(keep + [head] + cur) + "\\n")
        os.replace(tmp, PREV_LOG)
    except OSError as e:
        try:
            os.remove(tmp)
        except OSError:
            pass
        print("save prev core log", e, flush=True)
        return False
    try:  # 已存过：清空当前日志，免得 init.d 的 start_pre 再存一遍
        open(CORE_LOG, "w").close()
    except OSError:
        pass
    bad = [l.strip() for l in cur if _FATAL.search(l)]
    if bad:
        from .errlog import log_err
        log_err("核心上次运行的致命错误", bad[-1][-280:])
    return True


def core_log_text(n=300):
    """「日志」页显示的核心日志：当前日志末尾 n 行；当前日志不足 n 行（刚重启过）时，前面补上 PREV_LOG 的末尾，
    这样核心崩溃 / 被重启后仍能看到上次退出前的报错"""
    cur = _tail_lines(CORE_LOG, n)
    if len(cur) >= n:
        return "\\n".join(cur)
    prev = _tail_lines(PREV_LOG, n - len(cur))
    if not prev:
        return "\\n".join(cur)
    return "\\n".join(prev + [f"===== 以上为上次运行的日志（{PREV_LOG}），以下为本次运行 ====="] + cur)


def log_sizes():
    out = []
    for p in LOG_FILES + ([PREV_LOG] if os.path.exists(PREV_LOG) else []):
        try:
            out.append({"path": p, "size": os.path.getsize(p)})
        except OSError:
            out.append({"path": p, "size": -1})
    return out


def trim_log(path, keep=200):
    """原地截断，只保留最后 keep 行。写入方（OpenRC output_log）以 O_APPEND 打开，截断后会继续追加到新末尾"""
    try:
        with open(path, "rb+") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - 256 * 1024))
            tail = f.read().splitlines(keepends=True)[-keep:]
            data = b"".join(tail)
            f.seek(0)
            f.write(data)
            f.truncate()
        return size - len(data)
    except OSError:
        return 0


def log_clean(force=False):
    limit = float(load().get("log_limit") or 5) * 1024 * 1024
    freed = 0
    for x in log_sizes():
        if x["size"] > 0 and (force or x["size"] > limit):
            freed += trim_log(x["path"])
    LOG_STATE["last"] = int(time.time())
    return freed


def log_loop():
    while True:
        try:
            freed = log_clean()
            if freed:
                print(time.strftime("%F %T"), f"[log] 日志超过上限，已截断释放 {freed // 1024} KB", flush=True)
        except Exception as e:
            print("log clean error", e, flush=True)
        time.sleep(60)
'''
_SRC['shunt.schedule'] = '''"""定时任务"""
import datetime, json, os, re, threading, time
from collections import deque
from urllib.parse import quote

from .errlog import log_err
from .base import G_MANUAL, PANEL_DIR, test_url
from .data import load, read_json, update, write_json
from .core import refresh_regions, reload_core
from .corehttp import core, core_json
from .nodeprobe import fill_absent, group_slot, manual_nodes
from .notify import core_alive
from .groups import sub_cache
from .subs import SUB_LOCK, update_subs  # 与订阅保存/删除清缓存共用一把锁（subs.drop_sub_cache）
from .sysopt import svc_restart
from .notify import WD
from .latency import bg_fetch, bg_meta, bg_meta_save
from .adblock import AB_PARSER, AB_STATE, ab_meta, adblock_update
from .health import health_cfg, run_check_once as health_run_check
SCHED = {"events": deque(maxlen=30), "done": {}, "sub_pending": {}}
# 每天定点任务的最近执行记录 {任务: {"date": 日期, "at": 当时的设定时刻}}，落盘到 sched_done.json：
# 面板重启后不会把今天已跑过的任务再跑一遍
DAILY_FILE = os.path.join(PANEL_DIR, "sched_done.json")
DAILY = {"data": None}
_DAILY_LOCK = threading.Lock()
HHMM = re.compile(r"([01]\\d|2[0-3]):[0-5]\\d")


def _daily():
    if DAILY["data"] is None:
        d = read_json(DAILY_FILE, {})
        DAILY["data"] = d if isinstance(d, dict) else {}
    return DAILY["data"]


def _daily_mark(k, today, at):
    _daily()[k] = {"date": today, "at": at}
    try:
        write_json(DAILY_FILE, DAILY["data"])
    except OSError as e:
        log_err("保存定时任务记录", e)


def daily_due(k, at, now_hm, today, catch_up_first=False):
    """每天定点任务是否该执行：到点或已过点（当天补跑）且今天还没跑过；返回 True 时已记为今天执行过（不会重复触发）。

    - 原来要求当前 HH:MM 正好等于设定值：循环被长任务卡住跨过那一分钟，当天就漏跑了
    - 第一次见到这个任务、或设定时刻刚被改过，而今天的时刻已经过了：默认记为今天已执行，从下一次开始
      （刚升级 / 开机 / 改时间时不会立刻把今天错过的任务全跑一遍，比如定时重启）；
      catch_up_first=True（订阅更新）则当天补跑（含正好到点那一分钟首次见到）：
      面板 08:05 才启动/刚升级，08:00 的订阅更新不该整天漏掉
    - 设定时刻无效（如 25:00）或为空：永不触发"""
    if not at or not HHMM.fullmatch(at):
        return False
    with _DAILY_LOCK:
        rec = _daily().get(k)
        if not isinstance(rec, dict):
            rec = None
        if rec is not None and rec.get("date") == today:
            if rec.get("at") != at:  # 今天已经跑过、之后改了时刻：只更新记录，明天按新时刻
                _daily_mark(k, today, at)
            return False
        if now_hm < at:  # 还没到点：记下设定时刻，到点时才认得出「这是没改过的时刻」
            if rec is None or rec.get("at") != at:
                _daily_mark(k, (rec or {}).get("date") or "", at)
            return False
        if (rec is None or rec.get("at") != at) and not catch_up_first:
            _daily_mark(k, today, at)
            return False
        _daily_mark(k, today, at)
        return True


def sub_update_times(value):
    """订阅定时更新时刻列表：sub_update 可存单个 "08:00" 或逗号分隔的多个 "08:00,20:00"，
    去重保序，只留合法 HH:MM。"""
    out = []
    for t in str(value or "").split(","):
        t = t.strip()
        if HHMM.fullmatch(t) and t not in out:
            out.append(t)
    return out


def sub_update_due(value, now_hm, today):
    """订阅双时段是否到点：每个时刻独立记账（sub_update@08:00 / @20:00），
    早上跑过不影响晚上再跑；任一时刻到点即触发一次。"""
    return any([daily_due(f"sub_update@{t}", t, now_hm, today, catch_up_first=True)
                for t in sub_update_times(value)])


def sched_event(msg):
    SCHED["events"].appendleft({"t": int(time.time()), "msg": msg})
    print(time.strftime("%F %T"), "[schedule]", msg, flush=True)


# ---------- 订阅更新：「定时更新订阅」（每天定点）与「订阅自动更新」（按间隔）共用一个任务 ----------
# 一把锁（SUB_LOCK）串行，同一轮的来源合并成一次下载、一次 refresh_regions（最多一次重载），
# 5 分钟内刚成功更新过的订阅定时任务不再重复拉取（SUB_DEDUP=300）；锁被占时定时 / 自动更新留在待办里下一轮再试，不丢弃
# SUB_LOCK 在 subs.py 定义（update_subs 持锁、保存/删除清缓存等锁），这里直接用同一把
SUB_DEDUP = 300  # 定时 / 自动更新去重窗：只合并几乎同时的触发（间隔自动 07:57 + 定点 08:00）。
# 以前 1800 秒：07:45 手动更新后 08:00 定点被误跳过，用户以为定点没执行；5 分钟足够防重复拉取
SUB_MANUAL_WAIT = 240  # 手动更新遇到另一次订阅更新正在进行：最多等这么久（不并发拉取同一批订阅）
SUB_CORE_WAIT = 150  # 核心正在重启 / 重载时，下载前最多等这么久（否则走代理的下载会失败、退回直连）
SUB_BUSY = {"what": ""}
SUB_SRC = {"daily": "定时更新订阅", "auto": "订阅自动更新", "retry": "失败重试", "manual": "手动更新"}
SUB_FILE = os.path.join(PANEL_DIR, "sub_sched.json")  # 两类订阅任务的上次结果 / 推迟原因（面板重启后仍显示）
SUB_STATUS = {"data": None}
_SUB_STATUS_LOCK = threading.Lock()
_SUB_REQ = threading.local()  # 定时循环交给 run_task("sub_update") 的参数（手动调用时为空：按手动处理）
_TS_RE = re.compile(r"(\\d{4}-\\d\\d-\\d\\dT\\d\\d:\\d\\d:\\d\\d)(?:\\.\\d+)?(Z|[+-]\\d\\d:?\\d\\d)?$")


def parse_ts(v):
    """RFC 3339 时间（纳秒小数、Z 或 +08:00）→ Unix 时间戳；零值 / 无法解析返回 0"""
    m = _TS_RE.match(str(v or "").strip())
    if not m:
        return 0
    try:
        t = datetime.datetime.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S")
        z = m.group(2)
        if z and z != "Z":
            sign = -1 if z[0] == "-" else 1
            hh, mm = int(z[1:3]), int(z[-2:])
            t -= sign * datetime.timedelta(hours=hh, minutes=mm)
        ts = int(t.replace(tzinfo=datetime.timezone.utc).timestamp())
    except (ValueError, OverflowError):
        return 0
    return ts if ts > 0 else 0


def sub_last_ok(name, d=None):
    """订阅最近一次成功拉取的时间（面板缓存，有节点才算）；拿不到返回 0"""
    c = sub_cache(name)
    return int(c.get("updated") or 0) if isinstance(c, dict) and c.get("nodes") else 0


def _sub_names(srcs):
    """合并各来源要更新的订阅：任一来源是「全部」就更新全部"""
    if not srcs or any(v is None for v in srcs.values()):
        return None
    return sorted({n for v in srcs.values() for n in (v or ())})


def _sub_label(srcs):
    names = [SUB_SRC.get(k, k) for k in ("daily", "auto", "retry", "manual") if k in (srcs or {})] or [SUB_SRC["daily"]]
    return names[0] if len(names) == 1 else " + ".join(names) + "（合并为一次）"


def _sub_origin(srcs):
    """失败重试的结果记在哪个来源上：重试继承上一次的来源"""
    out = [k for k in srcs if k in ("daily", "auto")]
    if "retry" in srcs:
        out += [k for k in SCHED.get("sub_retry_src") or () if k not in out]
    return tuple(out)


def sub_status():
    with _SUB_STATUS_LOCK:
        if SUB_STATUS["data"] is None:
            v = read_json(SUB_FILE, {})
            SUB_STATUS["data"] = v if isinstance(v, dict) else {}
        return {k: dict(v) for k, v in SUB_STATUS["data"].items() if isinstance(v, dict)}


def _sub_mark(srcs, ok, msg):
    """记下定时 / 自动更新的结果。ok 为 None 表示被推迟（保留上次结果，只记推迟原因）"""
    keys = _sub_origin(srcs)
    if not keys:
        return
    sub_status()
    now = int(time.time())
    with _SUB_STATUS_LOCK:
        data = SUB_STATUS["data"]
        for k in keys:
            rec = data.get(k) if isinstance(data.get(k), dict) else {}
            if ok is None:
                rec.update(deferred=str(msg)[:200], deferred_t=now)
            else:
                rec = {"t": now, "ok": bool(ok), "msg": str(msg)[:300], "deferred": "", "deferred_t": 0,
                       "merged": [SUB_SRC[x] for x in ("daily", "auto") if x in srcs and x != k]}
            data[k] = rec
        try:
            write_json(SUB_FILE, data)
        except OSError as e:
            log_err("保存订阅任务记录", e)


def sub_sched_view(d=None):
    """/api/state 的 sub_sched：两类订阅任务的上次结果、推迟原因、当前是否有订阅更新在进行"""
    st = sub_status()
    return {"daily": st.get("daily") or {}, "auto": st.get("auto") or {}, "busy": SUB_BUSY["what"],
            "pending": [SUB_SRC.get(k, k) for k in SCHED["sub_pending"]], "dedup_min": SUB_DEDUP // 60,
            "auto_by": "panel",
            "retry_at": int(SCHED.get("sub_retry") or 0)}


def _wait_core_ready(limit=SUB_CORE_WAIT):
    """核心正在重启（SVC_OP）或重载（RELOAD_LOCK）时先等它完成，再等控制接口应答：
    以前重启 / 重载期间开始的订阅下载判断「核心不在」只走直连，被墙的机场订阅就失败了。返回是否等过"""
    from .sysopt import SVC_OP
    from .core import RELOAD_LOCK
    waited = False
    for lk in (SVC_OP, RELOAD_LOCK):
        if lk.acquire(blocking=False):
            lk.release()
            continue
        waited = True
        if lk.acquire(timeout=limit):
            lk.release()
    if waited and not WD["manual_stop"]:
        end = time.time() + 30
        while time.time() < end and not core_alive():
            time.sleep(2)
    return waited


SUB_DAILY_DEDUP_MAX = 12 * 3600


def sub_dedup_win(d, sources):
    """定时 / 自动更新跳过「刚更新过」的订阅的时间窗（秒）"""
    return SUB_DEDUP


def sub_interval_due(d, now=None, done_at=0):
    """订阅间隔自动更新是否到期。关掉的方式有两种且都真关：
    定点时刻清空（schedule.sub_update 为空 = 不自动更新订阅，间隔也不跑；
    以前清空定点后间隔仍每天拉，用户关不掉）或 sub_interval=0。
    以前 sub_interval=0 还被 or 86400 复活成每天。"""
    sc = d.get("schedule") if isinstance(d.get("schedule"), dict) else {}
    if not sub_update_times(sc.get("sub_update")):
        return False
    try:
        iv = int(d.get("sub_interval") or 0)
    except (TypeError, ValueError):
        iv = 0
    if iv <= 0:
        return False
    iv = max(iv, 600)
    last = min([sub_cache(s["name"]).get("updated", 0) for s in d.get("subs") or []] or [0])
    return (now or time.time()) - max(last, done_at or 0) >= iv


def sub_job(sources=("manual",), names=None, dedup=False, wait=0):
    """更新订阅（全部或 names）：持 SUB_LOCK 串行，一次下载、一次 refresh_regions（有变化才重载）、恢复选择组。
    返回 (ok, 消息, 失败的订阅名)；锁被占且 wait 内没等到时返回 (None, 推迟原因, [])"""
    got = SUB_LOCK.acquire(timeout=wait) if wait else SUB_LOCK.acquire(blocking=False)
    if not got:
        return None, f"另一次订阅更新（{SUB_BUSY['what'] or '进行中'}）还没结束，等它完成后再执行", []
    prev_what = SUB_BUSY["what"]
    try:
        SUB_BUSY.update(what=_sub_label({k: None for k in sources}))
        d = load()
        allsubs = [s["name"] for s in d.get("subs") or [] if isinstance(s, dict) and s.get("name")]
        todo = [n for n in (allsubs if names is None else names) if n in allsubs]
        if not todo:
            return True, "没有需要更新的订阅", []
        skipped = []
        win = sub_dedup_win(d, sources) if dedup else 0
        if dedup:
            now = time.time()
            keep = []
            for n in todo:
                t = sub_last_ok(n, d)
                (skipped if t and 0 <= now - t < win else keep).append(n)
            todo = keep
        span = f"{win // 3600} 小时" if win >= 3600 else f"{win // 60} 分钟"
        note = f"；{'、'.join(skipped)[:80]} {span}内刚更新过，不重复拉取" if skipped else ""
        if not todo:
            return True, f"全部订阅 {span}内刚更新过，不重复拉取", []
        _wait_core_ready()
        sel = _selections()
        okl, bad = update_subs(todo, d=d)
        try:  # 一次下载只核对一次配置：有变化才重载（以前两套调度各重载一次）
            refresh_regions()
        except Exception as e:
            log_err("订阅更新：刷新地区分组", e)
        _restore_selections(sel)  # 更新订阅后重新生成配置：保留各选择组的选择
        failed = [e.split("：", 1)[0] for e in bad]
        if not bad:
            return True, "订阅已更新" + note, []
        return False, "以下订阅更新失败：" + "；".join(bad) + note, failed
    finally:
        SUB_BUSY.update(what=prev_what)
        SUB_LOCK.release()


LATENCY_PROBE_BUDGET = 60  # 定时测速逐个补测的时间上限（定时任务在 sched_loop 里同步执行，不能拖太久）


def _selections():
    """各选择组当前选中项（更新订阅、重新生成配置前记下）"""
    px = (core_json("/proxies", timeout=5) or {}).get("proxies") or {}
    return {n: p["now"] for n, p in px.items() if isinstance(p, dict) and p.get("type") == "Selector" and p.get("now") and n != "GLOBAL"}


def _restore_selections(sel):
    """更新订阅后重新生成配置：选择组被重置（如竞技又回到轮询）的按更新前的选择改回；选项已不存在的不动"""
    if not sel:
        return
    for _ in range(10):  # 等核心重载完
        if core_alive():
            break
        time.sleep(2)
    px = (core_json("/proxies", timeout=5) or {}).get("proxies") or {}
    for g, now in sel.items():
        p = px.get(g) or {}
        if p.get("type") == "Selector" and p.get("now") != now and now in (p.get("all") or []):
            code, _ = core("PUT", "/proxies/" + quote(g, safe=""), {"name": now}, timeout=5)
            if code < 300:
                print(time.strftime("%F %T"), f"[schedule] 更新订阅后恢复选择：{g} → {now}", flush=True)


def run_task(name):
    d = load()
    if name == "sub_update":
        # 「定时更新订阅」「订阅自动更新」「失败重试」「手动立即执行」统一走 sub_job：同一把锁、合并成一次下载和一次重载
        req = getattr(_SUB_REQ, "v", None) or {"sources": ("manual",), "wait": SUB_MANUAL_WAIT}
        _SUB_REQ.v = None
        ok, msg, failed = sub_job(**req)
        _SUB_REQ.failed = failed
        return ok, msg
    if name == "geo_update":
        from .honk import honk_geo_sync
        bad = honk_geo_sync(d.get("gh_proxy") or "", force=True)  # 定时更新必须真查：不传 force 时 6 小时内文件新就跳过，定点任务成假更新
        ok, msg = reload_core()
        if bad:
            return False, "部分 GEO 数据更新失败：" + "；".join(bad)[:200]
        return ok, msg
    if name == "core_restart":
        if WD["manual_stop"]:  # 用户手动停止了核心：定时重启不能替用户把它拉起来
            return True, "核心已手动停止，跳过定时重启"
        code, out = svc_restart(timeout=90, why="定时重启核心", cancel=lambda: WD["manual_stop"])
        if code == 0:
            from .core import sync_mode
            sync_mode()  # 定时重启后对账模式（核心 cache 可能恢复旧模式）
        return code == 0, "核心已重启" if code == 0 else out[-200:]
    if name == "latency":
        # 「🖐️ 手动选择」含全部节点（GLOBAL 在 honk 里不是组，/group/GLOBAL/delay 回 404）
        n, code = 0, 503
        pg = core_json("/proxies/" + quote(G_MANUAL))
        if pg:
            with group_slot() as got:  # 共用整组测速名额（honk 同时只受理 10 个测速请求，超出的回 503 会被当成节点失败）
                c2, r2 = core("GET", f"/group/{quote(G_MANUAL)}/delay?url={quote(test_url(d))}&timeout=5000", timeout=120) if got else (503, b"")
            try:
                res = json.loads(r2) if c2 == 200 else {}
            except Exception:
                res = {}
            members = manual_nodes(pg)  # 手动选择里的策略组（v9.2.6 起）不算节点
            keep = set(members)
            res = {k: v for k, v in res.items() if (not keep or k in keep) and isinstance(v, int) and not isinstance(v, bool) and v > 0} if isinstance(res, dict) else {}
            if c2 == 200:
                # 整组测速没轮到测的节点不在结果里，逐个补测
                res = fill_absent({m: res.get(m, 0) for m in members}, LATENCY_PROBE_BUDGET)
            n = sum(1 for v in res.values() if v > 0)
            code = 200 if c2 in (200, 504) else c2
        return code == 200, f"节点测速完成，{n} 个节点可达"
    if name == "adblock":
        return adblock_update()
    if name == "health":
        return health_run_check()  # 手动触发的检查还在跑时跳过（锁内判断），不叠加第二次全量测速
    return False, "未知任务"


TASK_NAMES = {"sub_update": "定时更新订阅", "core_restart": "定时重启核心", "geo_update": "定时更新 GEO",
              "latency": "自动测速", "adblock": "更新广告规则", "health": "节点健康检查"}


def _mem_trim():
    """归还 Python arena 碎片给系统（v10.2.11）：订阅/广告更新、配置生成的临时大对象
    释放后 RSS 不降，glibc 有 malloc_trim 就调，musl 没有则只做 gc。失败静默。"""
    try:
        import gc
        gc.collect()
        import ctypes
        ctypes.CDLL(None).malloc_trim(0)
    except Exception:
        pass


def sched_loop():
    n = 0
    while True:
        time.sleep(20)
        n += 1
        if n % 90 == 0:  # 每约 30 分钟归还一次 arena，不等 RSS 一路台阶涨
            _mem_trim()
        try:
            d = load()
            sc = d.get("schedule") or {}
            now = time.strftime("%H:%M")
            today = time.strftime("%Y-%m-%d")
            due = [k for k in ("core_restart", "geo_update") if daily_due(k, str(sc.get(k) or ""), now, today)]
            if sub_update_due(sc.get("sub_update"), now, today):  # 每天 08:00 / 20:00 两次，各自记账
                due.insert(0, "sub_update")
            pend = SCHED["sub_pending"]  # 订阅更新的待办来源 {来源: 订阅名列表或 None（全部）}；被推迟的留到下一轮
            if "sub_update" in due:
                pend["daily"] = None
            if SCHED.get("sub_retry") and time.time() >= SCHED["sub_retry"]:
                SCHED["sub_retry"] = 0
                pend["retry"] = SCHED.get("sub_retry_names")  # 上次失败的订阅：10 分钟后重试（定时、自动更新都有）
            # 节点健康检查：每天到点且启用时执行（已过点、今天还没跑也补跑）
            hcfg = health_cfg(d)
            if hcfg.get("enabled") and daily_due("health", str(hcfg.get("time") or ""), now, today):
                due.append("health")
            # 广告小列表自动更新（v9.4.19 恢复）：场景「广告域名拦截」开着且有启用列表时，
            # 按 adblock.interval（默认每天）下载，更新后热重载生效；大列表下载了也不内联
            _hk = d.get("honk") if isinstance(d.get("honk"), dict) else {}
            _sc = _hk.get("scenarios") if isinstance(_hk.get("scenarios"), dict) else {}
            _ab = d.get("adblock") if isinstance(d.get("adblock"), dict) else {}
            # interval=0 真关定时（以前 or 86400 把 0 变回每天）；总开关关也不下载。
            # 失败重试 AB_STATE["retry"] 以前只写不读是死代码：到点真正触发补下
            _iv = int(_ab.get("interval") or 0)
            # pending_update：data 迁移标记的待补下列表（如秋风换广告+隐私 URL 后旧内容还在用）：
            # 立即补下，不等 interval；interval=0（关定时）也补这一次，补完清标记
            _pending = any(isinstance(l, dict) and l.get("enabled", True) and l.get("pending_update")
                           for l in _ab.get("lists") or [])
            if _ab.get("enabled") and _hk.get("preset", True) and _sc.get("ads", True) and any(
                    isinstance(l, dict) and l.get("enabled", True) for l in _ab.get("lists") or []):
                if _pending and not (AB_STATE.get("retry") and time.time() < AB_STATE["retry"]):
                    due.append("adblock")  # 失败后等 AB_STATE retry（10 分钟）再补，不每 20 秒连打
                elif _iv and AB_STATE.get("retry") and time.time() >= AB_STATE["retry"]:
                    AB_STATE["retry"] = 0
                    due.append("adblock")
                elif _iv and time.time() - max(ab_last_update(), SCHED["done"].get("adblock", 0)) >= max(_iv, 3600):
                    due.append("adblock")
            mins = int(sc.get("latency") or 0)
            if mins and time.time() - SCHED["done"].get("latency", 0) >= mins * 60:
                due.append("latency")
            if d["subs"] and "auto" not in pend:  # 订阅自动更新由面板代劳（honk 不拉订阅）
                if sub_interval_due(d, done_at=SCHED["done"].get("sub_auto", 0)):
                    # 以前在这里直接下载 + 重载：与同一轮到点的「定时更新订阅」各拉一遍、各重载一次核心，
                    # 且不受锁保护（与手动更新并发）、失败不重试、不恢复选择组。现在并入同一个订阅任务
                    SCHED["done"]["sub_auto"] = time.time()
                    pend["auto"] = None
            if pend and "sub_update" not in due:
                due.insert(0, "sub_update")
            try:
                _bg_tick()
            except Exception as e:
                print("background image error", e, flush=True)
            for k in due:
                if k in ("latency", "adblock"):
                    SCHED["done"][k] = time.time()
                srcs = dict(pend) if k == "sub_update" else {}
                if k == "sub_update":
                    _SUB_REQ.failed = None
                    _SUB_REQ.v = {"sources": tuple(srcs) or ("daily",), "names": _sub_names(srcs), "dedup": True}
                try:  # 一个任务抛异常不能连累同一轮的其他任务（它们已被 daily_due 记成今天执行过，跳过就漏一天）
                    ok, msg = run_task(k)  # 订阅更新：选择组的保存 / 恢复在 sub_job 里
                except Exception as e:
                    log_err("定时任务：" + TASK_NAMES[k], e)
                    ok, msg = False, f"执行出错：{str(e)[:150]}"
                finally:
                    _SUB_REQ.v = None
                if k == "sub_update":
                    if ok is None:  # 另一次订阅更新（手动 / 换内核等）正在进行：保留待办，下一轮（20 秒后）再试，不丢弃
                        if not SCHED.get("sub_deferred"):
                            sched_event(f"{_sub_label(srcs)}：推迟，{msg}")
                        SCHED["sub_deferred"] = msg
                        _sub_mark(srcs, None, msg)
                        continue
                    SCHED["sub_deferred"] = ""
                    pend.clear()
                    _sub_mark(srcs, ok, msg)
                    tries = SCHED.get("sub_retries", 0)  # 失败（旧订阅保留不动）：10 分钟后只重试失败的订阅，最多 3 次
                    if not ok and tries < 3:
                        failed = getattr(_SUB_REQ, "failed", None)
                        SCHED.update(sub_retry=time.time() + 600, sub_retries=tries + 1, sub_retry_names=list(failed) if failed else None,
                                     sub_retry_src=_sub_origin(srcs))
                    else:
                        SCHED.update(sub_retry=0, sub_retries=0, sub_retry_names=None, sub_retry_src=())
                    sched_event(f"{_sub_label(srcs)}：{'✓' if ok else '✗'} {msg}")
                    continue
                if k == "adblock":
                    tries = AB_STATE.get("retries", 0)  # 自己的计数：以前复用了循环计数 n，广告规则一更新就把它改成重试次数
                    if not ok and tries < AB_RETRY_MAX:
                        AB_STATE.update(retry=time.time() + 600, retries=tries + 1)
                    elif ok:
                        AB_STATE["retries"] = 0
                        try:  # 补下成功清迁移标记（失败保留，下轮/重试再补）；没标记时不写盘
                            if any(isinstance(l, dict) and l.get("pending_update")
                                   for l in (load().get("adblock") or {}).get("lists") or []):
                                update(lambda dd: [l.pop("pending_update", None)
                                                   for l in (dd.get("adblock") or {}).get("lists") or []
                                                   if isinstance(l, dict)])
                        except Exception as e:
                            log_err("清广告列表待更新标记", e)
                if k != "latency" or not ok:
                    sched_event(f"{TASK_NAMES[k]}：{'✓' if ok else '✗'} {msg}")
        except Exception as e:
            print("schedule error", e, flush=True)


def _bg_tick():
    """每天更新一次背景图（在 sched_loop 里调用；出错不影响同一轮的定时任务）"""
    bm = bg_meta()
    if bm.get("daily") and bm.get("url") and time.time() - max(int(bm.get("t") or 0), SCHED["done"].get("bg", 0)) >= 86400:
        SCHED["done"]["bg"] = time.time()  # 失败也等一天，避免反复重试
        if bg_fetch(bm["url"])[0]:
            bm["t"] = int(time.time())
            bg_meta_save(bm)


AB_RETRY_MAX = 3  # 广告列表部分下载失败后的补下次数（每次间隔 10 分钟）


def ab_last_update():
    lists = load()["adblock"]["lists"]
    if any(isinstance(l, dict) and l.get("enabled", True) and l.get("pending_update") for l in lists):
        return 0  # 迁移待补下（如隐私版换 URL）：当作从未更新，立即到期
    off = {l["id"] for l in lists if not l.get("enabled", True)}
    meta = ab_meta()
    if any(l["id"] not in meta for l in lists if l.get("enabled", True)):
        return 0  # 有启用列表从没下载过（新加的）：立即到期，不等满一个 interval（以前按旧列表时间算，新列表干等）
    m = {k: v for k, v in meta.items() if k not in off}  # 停用列表的旧 meta 不影响定时更新（已删除列表的 meta 在更新时清掉）
    if any(isinstance(v, dict) and v.get("updated") and not v.get("error") and int(v.get("parser") or 1) < AB_PARSER for v in m.values()):
        return 0  # 旧解析器转换的列表（可能误拦整站）：当作从未更新，定时任务会尽快重新下载
    return max([max(v.get("updated", 0), v.get("checked", 0)) for v in m.values() if isinstance(v, dict)] or [0])
'''
_SRC['shunt.devices'] = '''"""设备名称"""
import ipaddress, os, re, socket, threading, time
from collections import deque

from .base import LEASE_FILES, CORE_LOG
from .data import load
from .stats import arp_table
from .ruletest import is_ip
RDNS = {}  # ip -> (name, 过期时间)
RDNS_Q = deque()
RDNS_MAX = 2048  # 反向解析缓存上限：IPv6 隐私地址每天换，局域网设备多时以前会一直涨
RDNS_Q_MAX = 256  # 待解析队列上限：一次 /api/devices 带上千个地址时不全部排队（解析是串行的，每个最多几秒）
RDNS_EV = threading.Event()


def read_leases():
    out = {}
    for path in LEASE_FILES:
        try:
            with open(path) as f:
                for line in f:
                    p = line.split()
                    if len(p) >= 4 and is_ip(p[2]):
                        out[p[2]] = (p[1].lower(), "" if p[3] == "*" else p[3])
        except OSError:
            pass
    return out


def read_hosts():
    out = {}
    try:
        with open("/etc/hosts") as f:
            for line in f:
                p = line.split("#", 1)[0].split()
                if len(p) >= 2 and is_ip(p[0]) and not ipaddress.ip_address(p[0]).is_loopback:
                    out.setdefault(p[0], p[1])
    except OSError:
        pass
    return out


def rdns_loop():
    while True:
        RDNS_EV.wait(30)
        RDNS_EV.clear()
        while RDNS_Q:
            ip = RDNS_Q.popleft()
            name = ""
            try:  # 不再改全局 socket 超时：那会让同时建立的订阅下载、核心更新等连接也只剩 2 秒
                name = socket.gethostbyaddr(ip)[0]
            except (OSError, UnicodeError, ValueError):  # 主机名含非法字符时抛 UnicodeError：以前整个反向解析线程退出，之后设备名再也不解析
                pass
            if name and (name == ip or name.endswith(".in-addr.arpa")):
                name = ""
            RDNS[ip] = (name.split(".")[0] if name.endswith((".lan", ".local", ".home", ".localdomain")) else name, time.time() + 1800)
        # 顺手清理过期条目：RDNS 只增不减会导致无界增长；device_map 对缺失 key 会重新入队，语义不变
        now = time.time()
        # list() 先拷贝：请求线程里的 device_map 会同时往 RDNS 写，直接遍历会抛「dictionary changed size」让反查线程退出（之后设备名一直不更新）
        for ip in [k for k, v in list(RDNS.items()) if v[1] <= now]:
            RDNS.pop(ip, None)
        if len(RDNS) > RDNS_MAX:  # 仍超上限：按过期时间淘汰最早的
            for ip, _ in sorted(list(RDNS.items()), key=lambda kv: kv[1][1])[:len(RDNS) - RDNS_MAX]:
                RDNS.pop(ip, None)


def device_map(ips):
    d = load()
    custom = {k.lower(): v for k, v in (d.get("devices") or {}).items()}
    arp, leases, hosts = arp_table(), read_leases(), read_hosts()
    out = {}
    for ip in ips:
        if not ip or ip == "?":
            continue
        mac = (arp.get(ip) or leases.get(ip, ("", ""))[0] or "").lower()
        name, src = custom.get(ip.lower()) or (custom.get(mac) if mac else None), "备注"
        if not name and leases.get(ip, ("", ""))[1]:
            name, src = leases[ip][1], "DHCP"
        if not name and hosts.get(ip):
            name, src = hosts[ip], "hosts"
        if not name:
            r = RDNS.get(ip)
            if r and r[1] > time.time():
                name, src = r[0], "反向解析"
            elif (not r or r[1] <= time.time()) and len(RDNS_Q) < RDNS_Q_MAX and len(RDNS) < RDNS_MAX * 2 \\
                    and is_ip(ip) and ipaddress.ip_address(ip).is_private and ip not in RDNS_Q:
                RDNS[ip] = ("", time.time() + 300)
                RDNS_Q.append(ip)
                RDNS_EV.set()
        out[ip] = {"name": name or "", "mac": mac, "src": src if name else ""}
    return out


def tun_runtime_error(dev, wait=4):
    """等待 TUN 网卡出现；失败时从核心日志里找出原因"""
    for _ in range(wait * 2):
        if os.path.exists(f"/sys/class/net/{dev}/tun_flags"):  # 必须是 TUN 网卡，避免与 eth0 等同名网卡误判
            return ""
        time.sleep(0.5)
    try:
        with open(CORE_LOG, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 64 * 1024))
            lines = f.read().decode("utf-8", "ignore").splitlines()
        for line in reversed(lines):
            if "TUN" in line and ("error" in line.lower() or "fatal" in line.lower()):
                m = re.search(r'msg="(.*)"', line)
                return (m.group(1) if m else line)[-240:]
    except OSError:
        pass
    return f"未检测到网卡 {dev}"
'''
_SRC['shunt.diag'] = '''"""网络诊断（honk 专用版）"""
import json, os, re, secrets, shutil, socket, threading, time, urllib.request, urllib.error

from .errlog import ERRS, log_err
from .base import CONF_DIR
from .corehttp import core
from .core_common import core_pid
from .sysopt import proxy_opener

# honk 没有本地 DNS 监听口：发往公网 53 的查询被 eBPF 拦截后按 dns 路由分流，
# 诊断就向一个公网 DNS 地址发查询，验证拦截 + 上游是否通
DNS_PROBE_SERVER = ("223.5.5.5", 53)


def dns_probe(server=DNS_PROBE_SERVER, name="www.baidu.com"):
    """发一个最小的 A 查询（经 honk DNS 路由）"""
    qid = secrets.randbits(16)
    pkt = qid.to_bytes(2, "big") + b"\\x01\\x00\\x00\\x01\\x00\\x00\\x00\\x00\\x00\\x00"
    pkt += b"".join(bytes([len(x)]) + x.encode() for x in name.split(".")) + b"\\x00\\x00\\x01\\x00\\x01"
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(4)
    try:
        st = time.time()
        s.sendto(pkt, server)
        while True:
            data = s.recv(1500)
            if len(data) >= 12 and int.from_bytes(data[:2], "big") == qid and data[2] & 0x80:
                break
        rcode, an = data[3] & 0x0F, int.from_bytes(data[6:8], "big")
        return rcode == 0 and an > 0, int((time.time() - st) * 1000), rcode
    finally:
        s.close()


def _scrub(s):
    """诊断页脱敏：异常信息里可能带文件绝对路径或 URL 中的账号密码，展示前替换"""
    s = re.sub(r"'/[^']*'", "'<路径>'", s)
    s = re.sub(r'"/[^"]*"', '"<路径>"', s)
    s = re.sub(r"(https?://[^/\\s:]+:)[^/@\\s]+@", r"\\1***@", s)
    return s


def proc_mem(pid="self"):
    """/proc/<pid>/status 的 VmRSS / VmHWM（常驻 / 峰值，MB）；读不到返回 None"""
    try:
        with open(f"/proc/{pid}/status") as f:
            txt = f.read()
    except OSError:
        return None
    out = {}
    for k in ("VmRSS", "VmHWM"):
        m = re.search(rf"^{k}:\\s+(\\d+)\\s*kB", txt, re.M)
        out[k] = int(m.group(1)) / 1024 if m else 0.0
    return out


def mem_report():
    """面板与 honk-core 各自的内存，和系统可用内存（MB）。给诊断页用，也方便在旁路由上核对 free -m / ps"""
    out = {"panel": proc_mem(), "core": None, "avail": 0.0, "total": 0.0}
    pid = core_pid()
    if pid:
        out["core"] = proc_mem(pid)
    try:
        with open("/proc/meminfo") as f:
            txt = f.read()
        for k, key in (("MemAvailable", "avail"), ("MemTotal", "total")):
            m = re.search(rf"^{k}:\\s+(\\d+)\\s*kB", txt, re.M)
            if m:
                out[key] = int(m.group(1)) / 1024
    except OSError:
        pass
    return out


PANEL_RSS_WARN = 120  # 面板常驻内存超过这么多 MB 提示（正常 30~60 MB）


def diagnose():
    out = []

    def item(name, ok, detail, fix=""):
        out.append({"name": name, "ok": ok, "detail": detail, "fix": fix if ok is not True else ""})

    # list() 先拷贝：别的线程 log_err 时直接遍历 deque 会抛「deque mutated during iteration」，诊断页 500
    recent = [e for e in list(ERRS) if time.time() - e["t"] < 86400]
    if recent:
        item(f"面板内部错误（24 小时内 {len(recent)} 条）", "warn",
             "；".join(f"{time.strftime('%m-%d %H:%M', time.localtime(e['t']))} {e['where']}：{_scrub(e['msg'])}" for e in recent[:5])[:600],
             "完整记录在面板日志，反馈问题时请附上")

    code, ver = core("GET", "/version", timeout=5)
    if code != 200:  # 加载 GEO / 重载时控制接口会短暂卡几秒，复查一次再下结论（与看门狗一致）
        time.sleep(2)
        code, ver = core("GET", "/version", timeout=8)
    alive = code == 200
    if alive:
        try:
            item("honk 核心", True, json.loads(ver).get("version", ""))
        except Exception:
            item("honk 核心", True, "")
    elif core_pid():
        item("honk 核心", False, "进程在运行，但控制器（Clash API）无响应：内核可能卡死或内存不足",
             "执行 rc-service shunt-core restart；反复出现请用 dmesg | grep -i oom 查是否被系统杀掉")
    else:
        item("honk 核心", False, "核心进程未运行（可能已崩溃或被系统杀掉）",
             "在顶部点「启动」，或执行 rc-service shunt-core restart 并查看核心日志")
    from .honk import HONK_BIN, HONK_CONF, check_honk_config, honk_health
    if os.path.isfile(HONK_BIN) and os.path.isfile(HONK_CONF):
        ok, err = check_honk_config(HONK_CONF)
        item("配置校验 (honk mock 启动)", ok, "通过" if ok else err[-200:], "在设置中撤销最近的修改，或恢复 honk 配置快照")
    elif not os.path.isfile(HONK_BIN):
        item("honk-core 二进制", False, f"{HONK_BIN} 不存在", "在面板「内核更新」里下载安装 honk-core")
    for x in honk_health():
        item("honk " + x["name"], x["ok"], x.get("detail", ""), x.get("fix", ""))
    try:
        with open("/proc/sys/net/ipv4/ip_forward") as f:
            fwd = f.read().strip() == "1"
    except OSError:
        fwd = False
    item("IPv4 转发", fwd, "已开启" if fwd else "未开启（旁路由透明代理需要）",
         "sysctl -w net.ipv4.ip_forward=1，并写入 /etc/sysctl.conf")
    if alive:
        for name, label, fix in (("www.baidu.com", "国内域名解析（直连 DNS）", "检查 设置 → DNS 中的直连 DNS 是否可达"),
                                 ("www.google.com", "国外域名解析（代理 DNS）", "检查代理 DNS 设置；代理 DNS 依赖节点可用")):
            try:
                ok, ms, rc = dns_probe(name=name)
                item(label, ok, f"{name} 用时 {ms} ms" if ok else f"返回码 {rc}", fix)
            except Exception as e:
                item(label, False, str(e)[:120], fix + "；确认 honk 正在拦截 53 端口查询")

    def reach(url):
        st = time.time()
        try:
            req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "curl/8"})
            try:
                proxy_opener().open(req, timeout=8).close()
            except urllib.error.HTTPError:
                pass
            return True, int((time.time() - st) * 1000)
        except Exception as e:
            return False, str(e)[:100]
    res = {}
    ths = [threading.Thread(target=lambda k=k, u=u: res.__setitem__(k, reach(u))) for k, u in
           (("cn", "https://www.baidu.com"), ("proxy", "https://www.gstatic.com/generate_204"))]
    [t.start() for t in ths]
    [t.join(12) for t in ths]
    for k, label, fix in (("cn", "本机访问国内（直连）", "检查旁路由的网关 / DNS 设置（应指向主路由）"),
                          ("proxy", "本机访问国外（经 honk 分流）", "当前节点不可用：去「节点」测速并切换，或更新订阅")):
        ok, v = res.get(k, (False, "超时"))
        item(label, ok, f"{v} ms（完整请求：DNS + TCP + TLS + 首包，比概览的复用连接延迟高）" if ok else v, fix)
    try:
        mr = mem_report()
        pm, cm = mr["panel"] or {}, mr["core"] or {}
        parts = [f"面板 {pm.get('VmRSS', 0):.0f} MB（峰值 {pm.get('VmHWM', 0):.0f}）"]
        if cm:
            parts.append(f"honk-core {cm.get('VmRSS', 0):.0f} MB（峰值 {cm.get('VmHWM', 0):.0f}）")
        if mr["total"]:
            parts.append(f"系统可用 {mr['avail']:.0f} / {mr['total']:.0f} MB")
        low = mr["total"] and mr["avail"] < max(32, mr["total"] * 0.1)
        high = pm.get("VmRSS", 0) > PANEL_RSS_WARN
        item("内存占用", "warn" if (low or high) else True, "；".join(parts),
             "系统可用内存不足：减少订阅 / 节点数量、关闭 debug 日志，或重启面板（rc-service shunt restart）")
    except Exception as e:
        log_err("诊断：内存占用", e)
    try:
        du = shutil.disk_usage(CONF_DIR)
        free = du.free / 2**20
        item("磁盘空间", True if free > 100 else "warn" if free > 20 else False, f"剩余 {free:.0f} MB",
             "清理日志（设置 → 日志清理）或扩容")
    except OSError:
        pass
    return out
'''
_SRC['shunt.dnsleak'] = '''"""DNS 防泄露"""
import copy, json, os, re, secrets, socket, threading, time

from .base import udp_dns_query, CN_DNS, DNS_DEFAULT, G_SEL
from .data import load
from .dnsutil import dns_cfg
from .ruleutil import dns_policy_of
from .sysopt import sh
from .notify import core_alive
from .unlock import fetch
RESOLV_FILE = os.environ.get("PANEL_RESOLV", "/etc/resolv.conf")
CN_GEO = re.compile(r"(?i)^(?:cn|private|.*@cn|.*-cn|tld-cn|geolocation-cn)$")
CN_DOMAIN = re.compile(r"(?i)^[+*.]*[\\w.\\-]*\\.(?:cn|lan|local|arpa|home|localdomain)$")


def is_cn_dns(x):
    x = x.split("#", 1)[0]
    return bool(CN_DNS.search(x)) or x.startswith(("system", "dhcp://"))


def antileak_dns(cur):
    """一键防泄露：默认上游走代理 DNS + 国内域名走直连 DNS + 阻止客户端绕过（honk 按 geosite:cn/private 分流上游）"""
    dc = copy.deepcopy(cur)
    dc["block_bypass"] = True
    dc["direct"] = [x for x in dc["direct"] if "#" not in x] or list(DNS_DEFAULT["direct"])
    proxy = []
    for x in dc["proxy"]:
        if is_cn_dns(x) or x.startswith("rcode://"):
            continue  # 国内 / 本机 DNS 不能作为代理 DNS
        if not dns_policy_of(x):
            x = x.split("#", 1)[0] + "#" + G_SEL
        proxy.append(x)
    dc["proxy"] = proxy or list(DNS_DEFAULT["proxy"])
    return dc


def host_match(pattern, name):
    pattern = pattern.lower()
    if pattern.startswith("+."):
        return name == pattern[2:] or name.endswith(pattern[1:])
    if pattern.startswith("."):
        return name.endswith(pattern)
    if "*" in pattern:
        return bool(re.fullmatch(re.escape(pattern).replace(r"\\*", r"[^.]+"), name))
    return name == pattern


def _dns_split_state(d):
    """生成层真实分流状态：(preset, china 场景, 有节点可用)。
    preset/china 关时 geosite:cn 不走直连 DNS、落 fallback 代理 DNS；无节点时代理 DNS 实际直连查询"""
    hk = d.get("honk") if isinstance(d.get("honk"), dict) else {}
    sc = hk.get("scenarios") if isinstance(hk.get("scenarios"), dict) else {}
    has_nodes = bool(d.get("nodes") or d.get("subs"))
    return bool(hk.get("preset", True)), bool(sc.get("china", True)), has_nodes


def dns_route(name, d):
    """估算一个域名由哪组上游解析（按生成层真实状态：preset+china 开时 cn→直连、其余→代理；
    关时 cn 也落代理 DNS；无节点时代理 DNS 实际直连）。
    honk 不支持 hosts 静态记录：填了 hosts 也不会生效，不能声称它会直接返回静态记录"""
    dc = dns_cfg(d)
    preset, china, has_nodes = _dns_split_state(d)
    short = lambda xs: "、".join(x.replace("https://", "").replace("/dns-query", "") for x in xs[:2]) + (" 等" if len(xs) > 2 else "")
    note = ""
    for h in dc["hosts"]:
        if host_match(h["domain"], name):
            note = f"hosts 里有 {h['domain']}，但 honk 不支持 hosts 静态记录、已忽略，仍按 DNS 分流查询上游；"
            break
    proxy_label = f"代理 DNS（{short(dc['proxy'])})" if dc["proxy"] else "默认代理 DNS（未设置代理 DNS）"
    if not has_nodes:
        proxy_label += "，但当前无可用节点、实际直连查询（上游能看到家里 IP）"
    if preset and china:
        return note + f"geosite:private → 本机上游；geosite:cn → 直连 DNS（{short(dc['direct'])}）；其他域名 → {proxy_label}"
    return note + (f"预设/国内直连场景关着：geosite:private → 本机上游；其余（含国内域名）→ {proxy_label}，"
                   f"直连 DNS（{short(dc['direct'])}）只作默认上游")


def dns_probe_ip(name, server=("223.5.5.5", 53)):
    """发 A 查询（经 honk eBPF 拦截后按 DNS 路由分流），返回 (rcode, [IP])"""
    qid = secrets.randbits(16)
    pkt = qid.to_bytes(2, "big") + b"\\x01\\x00\\x00\\x01\\x00\\x00\\x00\\x00\\x00\\x00"
    pkt += b"".join(bytes([len(x)]) + x.encode() for x in name.split(".")) + b"\\x00\\x00\\x01\\x00\\x01"
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(4)
    try:
        s.sendto(pkt, server)
        data = _recv_reply(s, qid)
    finally:
        s.close()
    rcode, ips, ok = parse_a_records(data)
    if not ok:
        raise ValueError(f"DNS 应答格式错误（{len(data)} 字节）")
    return rcode, ips


def _recv_reply(s, qid):
    """读取与 qid 匹配的 DNS 应答：丢弃 ID 不符的迟到 / 串号报文，直到超时"""
    while True:
        data = s.recv(1500)
        if len(data) >= 12 and int.from_bytes(data[:2], "big") == qid and data[2] & 0x80:
            return data


def parse_a_records(data):
    """解析应答里的 A 记录，返回 (rcode, [IP], 完整)；截断 / 格式错误时不再抛 IndexError"""
    if len(data) < 12:
        return 0, [], False
    rcode, an = data[3] & 0x0F, int.from_bytes(data[6:8], "big")
    pos, ips = [12], []

    def skip_name():
        i = pos[0]
        while i < len(data):
            n = data[i]
            if n == 0:
                pos[0] = i + 1
                return True
            if n & 0xC0 == 0xC0:
                pos[0] = i + 2
                return pos[0] <= len(data)
            i += n + 1
        return False
    if not skip_name():  # 问题部分
        return rcode, ips, False
    pos[0] += 4
    for _ in range(an):
        if not skip_name() or pos[0] + 10 > len(data):
            return rcode, ips, False
        i = pos[0]
        typ, rdlen = int.from_bytes(data[i:i + 2], "big"), int.from_bytes(data[i + 8:i + 10], "big")
        i += 10
        if i + rdlen > len(data):
            return rcode, ips, False
        if typ == 1 and rdlen == 4:
            ips.append(".".join(str(b) for b in data[i:i + 4]))
        pos[0] = i + rdlen
    return rcode, ips, True


def resolv_servers():
    try:
        with open(RESOLV_FILE) as f:
            return [l.split()[1] for l in f if l.strip().startswith("nameserver") and len(l.split()) > 1]
    except OSError:
        return []


def _leak_probe(name):
    """让 honk 解析一个随机子域名，触发上游查询：向公网 DNS 地址发 TXT 查询，
    honk eBPF 拦截 53 端口后按 qname 路由到代理 DNS 上游"""
    try:
        udp_dns_query(name, 53, host="8.8.8.8", qtype=16, timeout=10)
    except Exception:
        pass


def leak_live():
    """经代理访问 bash.ws 的 DNS 泄露测试：经 honk DNS 路由解析一组随机子域名，
    再读取 bash.ws 记录到的递归解析器 IP / 国家"""
    out = {"ok": None, "resolvers": [], "egress": [], "error": "", "source": "bash.ws"}
    try:
        code, _, tid = fetch("https://bash.ws/id", timeout=10)
        tid = tid.strip()
        if code != 200 or not re.fullmatch(r"[a-z0-9]{6,40}", tid):
            raise IOError(f"获取测试 ID 失败（HTTP {code}）")
        ths = [threading.Thread(target=_leak_probe, args=(f"{i}.{tid}.bash.ws",)) for i in range(1, 9)]
        [t.start() for t in ths]
        [t.join(12) for t in ths]
        time.sleep(1)
        code, _, body = fetch(f"https://bash.ws/dnsleak/test/{tid}?json", timeout=15)
        items = json.loads(body)
        if isinstance(items, dict):  # 没收到任何解析请求时 bash.ws 返回 {"error": "No DNS servers found..."}，以前当列表遍历报 'str' object has no attribute 'get'
            out["error"] = "bash.ws 没有记录到解析请求（代理 DNS 可能不可用）"
            return out
        for x in items if isinstance(items, list) else []:
            if not isinstance(x, dict):
                continue
            e = {"ip": x.get("ip"), "country": (x.get("country") or "").upper(), "country_name": x.get("country_name") or "",
                 "org": x.get("asn") or x.get("org") or ""}
            if x.get("type") == "dns":
                e["cn"] = e["country"] == "CN"
                out["resolvers"].append(e)
            elif x.get("type") == "ip":
                out["egress"].append(e)
        if not out["resolvers"]:
            out["error"] = "bash.ws 没有记录到解析请求（代理 DNS 可能不可用）"
        else:
            out["ok"] = not any(r["cn"] for r in out["resolvers"])
    except Exception as e:
        out["error"] = "在线检测失败：" + (str(e)[:160] or e.__class__.__name__)
    return out


def leak_check(live=True):
    d = load()
    dc = dns_cfg(d)
    items = []

    def item(name, ok, detail, fix=""):
        items.append({"name": name, "ok": ok, "detail": detail, "fix": fix if ok is not True else ""})

    from .honk import _honk_dns_upstream
    cn_up = _honk_dns_upstream(d, "direct", "https://223.5.5.5/dns-query")
    os_up = _honk_dns_upstream(d, "proxy", "https://8.8.8.8/dns-query")
    preset, china, has_nodes = _dns_split_state(d)
    alive = core_alive()
    # 以前恒报 True：preset/china 关、无节点、核心停时分流根本不是描述的那样，如实分级
    if not alive:
        item("DNS 分流方式", False, "核心未运行，客户端 DNS 不经过 honk 分流（以下为配置口径，启动后才生效）",
             "启动核心后重新检测")
    elif not (preset and china):
        item("DNS 分流方式", "warn",
             "预设/国内直连场景关着：geosite:private → 本机，其余（含国内域名）全部落代理 DNS，"
             "国内域名不走直连 DNS（不泄露给国内解析器，但国内 CDN 答案可能不准）",
             "打开预设与「国内直连」场景恢复 cn 直连分流")
    elif not has_nodes:
        item("DNS 分流方式", "warn",
             "geosite:cn → 直连 DNS、其余 → 代理 DNS，但当前无可用节点，代理 DNS 实际直连查询、上游能看到家里 IP",
             "添加可用节点/订阅")
    else:
        item("DNS 分流方式", True,
             "honk eBPF 拦截 53 端口查询：geosite:private → 本机，geosite:cn → 直连 DNS，其余 → 代理 DNS")
    bad_ns = [os_up] if is_cn_dns(os_up) else []
    if bad_ns:
        item("默认上游（未知 / 国外域名）", False, "代理 DNS 是国内 / 本机解析器：" + os_up,
             "从代理 DNS 中删除它，国内 DNS 只放在直连 DNS")
    elif not has_nodes:
        item("默认上游（未知 / 国外域名）", "warn",
             f"代理 DNS {os_up} 当前无节点可用、实际直连查询（上游能看到家里 IP，不是经节点）",
             "添加可用节点/订阅")
    elif not dc["proxy"]:
        item("默认上游（未知 / 国外域名）", "warn",
             f"未设置代理 DNS，honk 用默认 {os_up} 经节点查询", "在 设置 → DNS 添加代理 DNS，如 https://1.1.1.1/dns-query")
    else:
        item("默认上游（未知 / 国外域名）", True, f"代理 DNS 经节点查询：{os_up}（honk 每组只用第一个上游）")
    if preset and china:
        if is_cn_dns(cn_up):
            item("国内域名分流", True, f"geosite:cn → 直连 DNS（{cn_up}），geosite:private → 本机，其余走代理 DNS")
        else:
            item("国内域名分流", "warn", f"直连 DNS 是国外解析器 {cn_up}：国内域名查询会发给它、CDN 答案可能不准",
                 "直连 DNS 改国内解析器（如 https://223.5.5.5/dns-query）")
    else:
        item("国内域名分流", "warn", "预设/国内直连场景关着，国内域名也走代理 DNS（不发给国内 DNS，但解析/CDN 可能受影响）",
             "打开预设与「国内直连」场景")
    item("阻止客户端绕过 DNS", True if dc["block_bypass"] and alive else "warn",
         "已拒绝局域网设备的 DoT / DoQ（853）与常见公共 DoH 服务器" if dc["block_bypass"] and alive else
         "已开启但核心未运行，当前不生效" if dc["block_bypass"] else
         "未开启：浏览器 / 手机的“安全 DNS”、私人 DNS 可能直连国内 DoH，绕过 honk",
         "启动核心" if dc["block_bypass"] else "在 设置 → DNS 点「一键防泄露」开启")
    item("DNS 劫持", True if alive else False,
         "honk eBPF 拦截发往任意 DNS 服务器的 53 端口查询并按规则分流" if alive else "核心未运行，客户端 DNS 不经过 honk",
         "启动核心")
    has6 = bool(re.search(r"inet6 [23]", sh("ip -o -6 addr show scope global 2>/dev/null")[1]))
    if not d.get("ipv6"):
        item("IPv6", "warn" if has6 else True, "本机有公网 IPv6：客户端可能通过主路由下发的 IPv6 DNS（RDNSS）绕过 honk"
             if has6 else "未开启 IPv6，honk DNS 不返回 AAAA",
             "在主路由关闭 IPv6 DNS 下发 / DHCPv6，或开启 IPv6")
    else:
        item("IPv6", True, "IPv6 已开启，DNS 同时处理 AAAA")
    rs = resolv_servers()
    item("旁路由本机解析", True if rs else "warn",
         ("/etc/resolv.conf：" + "、".join(rs[:3]) + "。面板自身的外网请求经 honk 分流（远端解析）")
         if rs else "/etc/resolv.conf 没有 nameserver", "把 /etc/resolv.conf 指向主路由或国内 DNS（如 223.5.5.5）")
    out = {"items": items, "live": None}
    if live and alive:
        try:
            rc, ips = dns_probe_ip("www.google.com")
            item("客户端查询测试", True if ips else "warn",
                 f"www.google.com → {', '.join(ips) or '无记录'}（只能证明能解析，不能证明上游是谁；"
                 "泄露与否以在线检测的上游解析器为准）",
                 "检查代理 DNS 与节点是否可用")
        except Exception as e:
            item("客户端查询测试", False, f"DNS 查询失败：{e}", "确认 honk 正在运行并拦截 53 端口")
        out["live"] = leak_live()
        lv = out["live"]
        if lv["ok"] is True:
            item("在线泄露检测", True, "上游解析器：" + "、".join(f"{r['ip']}（{r['country'] or '?'} {r['org'][:30]}）" for r in lv["resolvers"][:4]))
        elif lv["ok"] is False:
            cn = [r for r in lv["resolvers"] if r["cn"]]
            item("在线泄露检测", False, "发现国内解析器：" + "、".join(f"{r['ip']}（{r['org'][:30]}）" for r in cn[:4]), "点击「一键应用防泄露设置」")
        else:
            item("在线泄露检测", "warn", lv["error"], "确认节点可用后重试；离线时以上配置检查仍然有效")
    elif live:
        item("在线泄露检测", "warn", "核心未运行，只做了配置检查", "启动核心后重试")
    out["bad"] = sum(1 for x in items if x["ok"] is False)
    out["warn"] = sum(1 for x in items if x["ok"] == "warn")
    out["ok"] = out["bad"] == 0 and out["warn"] == 0  # 只有全部真通过才报安全
    return out
'''
_SRC['shunt.ipinfo'] = '''"""公网 IP 与归属地查询（概览页展示）"""
import json
import re
import shlex
import subprocess
import threading
import time

import urllib.request

from .base import UA
from .corehttp import core
from .errlog import log_err
from .sysopt import proxy_opener, sh

IP_ECHO = "https://api.ipify.org"  # 返回纯文本公网 IP
# 国内 IP 回显（返回纯文本 / 含 IP 的一行）：国内网站在规则模式下按 geosite:cn / GEOIP,CN 直连，
# 本机流量被 honk eBPF 分流时，国内站点按规则直连，仍能拿到真实公网 IP
CN_ECHO = ("https://4.ipw.cn", "http://ip.3322.net", "https://ddns.oray.com/checkip")
_IPV4 = re.compile(r"(?<![0-9.])((?:25[0-5]|2[0-4]\\d|1?\\d?\\d)(?:\\.(?:25[0-5]|2[0-4]\\d|1?\\d?\\d)){3})(?![0-9.])")
GEO_URL = "http://ip-api.com/json/%s?lang=zh-CN&fields=status,country,regionName,city"

_CACHE = {"t": 0, "v": None, "fail": 0, "next": 0}
_TTL = 600  # 两边都查到才缓存 10 分钟；公网 IP 变化不频繁
_LOCK = threading.Lock()


def _backoff(n):
    """查询失败后的重试间隔：5、10、20、40、60、60… 秒"""
    return min(60, 5 * 2 ** max(0, n - 1))


def reset():
    """核心重启 / 切换后作废缓存：出口可能变了，失败的结果也立刻允许重查"""
    _CACHE.update(t=0, v=None, fail=0, next=0)
    _GEN[0] += 1


def core_ready():
    """代理出口查询的前提：honk 控制接口有响应（无 mixed 入站口，本机流量由 eBPF 分流）"""
    try:
        code, _ = core("GET", "/version", timeout=3)
        return code == 200
    except Exception:
        return False


def _fetch(url, via_proxy, timeout=10):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with proxy_opener(via_proxy).open(req, timeout=timeout) as r:
            return r.read().decode(errors="ignore").strip()
    except Exception:
        return ""


def _phys_iface():
    """物理网卡：优先默认路由的非 TUN dev；退化为第一个 UP 的非 TUN/非 lo 网卡。"""
    try:
        out = subprocess.check_output(["ip", "-4", "route", "show", "default"],
                                      text=True, timeout=5)
        for line in out.splitlines():
            m = re.search(r"\\bdev (\\S+)", line)
            if m and not _is_tun(m.group(1)):
                return m.group(1)
    except Exception:
        pass
    try:
        out = subprocess.check_output(["ip", "-o", "link", "show"], text=True, timeout=5)
        for line in out.splitlines():
            m = re.search(r"^\\d+: (\\S+?):.*state UP", line)
            if m and m.group(1) != "lo" and not _is_tun(m.group(1)):
                return m.group(1)
    except Exception:
        pass
    return None


def _is_tun(dev):
    """是否 TUN/TAP 类虚拟网卡（直连查询绑定物理网卡时避开）：tun*/utun*、容器网桥，
    以及内核标记为 TUN/TAP 的网卡（/sys/class/net/<dev>/tun_flags）"""
    if not dev:
        return False
    if (dev.startswith("tun") or dev.startswith("utun")
            or dev.startswith("docker") or dev.startswith("br-") or dev.startswith("veth")):
        return True
    try:
        import os
        return os.path.exists(f"/sys/class/net/{dev}/tun_flags")
    except Exception:
        return False


def _first_ipv4(txt):
    m = _IPV4.search(txt or "")
    return m.group(1) if m else ""


def _fetch_cn_ip():
    """取国内 IP 查询服务。若代理按规则直连中国网站，可拿到真实公网 IP；
    响应自带中文归属地（格式：当前 IP：x.x.x.x  来自于：...），无需再查 geo。"""
    try:
        # 带浏览器 UA：默认 Python-urllib UA 被 myip.ipip.net 回 400（日志反复报，v10.2.11）
        req = urllib.request.Request("https://myip.ipip.net", headers={"User-Agent": UA})
        with proxy_opener(True).open(req, timeout=10) as r:
            txt = r.read().decode(errors="ignore")
        m = re.search(r"当前 IP：([0-9.]+)\\s*来自于：(.+)", txt)
        if m:
            return m.group(1).strip(), m.group(2).strip()
    except Exception as e:
        log_err("出口 IP 查询 (myip.ipip.net)", e)
    return "", ""


def _cn_echo_proxy(avoid=""):
    """问国内 IP 回显服务（规则模式下这些国内站点直连）→ (第一个不等于 avoid（代理出口）的 IPv4, 是否有服务答出了代理出口)"""
    seen = False
    for url in CN_ECHO:
        ip = _first_ipv4(_fetch(url, True, timeout=6))
        if ip and ip != avoid:
            return ip, seen
        seen = seen or bool(ip)
    return "", seen


def _fetch_direct_ip(avoid=""):
    """直连取公网 IP，结果等于 avoid（代理出口 IP）的视为又被核心接管走了代理，丢弃继续试下一个：
    1. 绑定物理网卡问国内 IP 回显（国内站点即使被 TUN 接管也按规则直连）
    2. 绑定物理网卡问 https://1.1.1.1/cdn-cgi/trace、api.ipify.org
    3. 不绑网卡、不走代理：国内回显、1.1.1.1、api.ipify.org
    全部拿不到真实 IP 时返回空串（以前会把代理出口当成本地公网显示）"""
    def ok(ip):
        return ip if ip and ip != avoid else ""

    dev = _phys_iface()
    bind = f"--interface {shlex.quote(dev)} " if dev else ""
    if bind:
        for url in CN_ECHO:
            code, out = sh(f"curl -s {bind}--max-time 6 {shlex.quote(url)}", timeout=10)
            ip = ok(_first_ipv4(out) if code == 0 else "")
            if ip:
                return ip
        code, out = sh(f"curl -s {bind}--max-time 8 https://1.1.1.1/cdn-cgi/trace", timeout=12)
        m = re.search(r"^ip=([0-9a-fA-F:.]+)", out or "", re.M) if code == 0 else None
        if m and ok(m.group(1)):
            return m.group(1)
        code, out = sh(f"curl -s {bind}--max-time 8 {IP_ECHO}", timeout=12)
        out = (out or "").strip()
        if code == 0 and re.fullmatch(r"[0-9a-fA-F:.]+", out) and ok(out):
            return out
    # 不绑网卡、也不走代理（核心重启时本机 DNS 可能指向还没起来的核心，所以国内回显之后再试字面 IP 的 1.1.1.1）
    for url in CN_ECHO:
        code, out = sh(f"curl -s --noproxy '*' --max-time 6 {shlex.quote(url)}", timeout=10)
        ip = ok(_first_ipv4(out) if code == 0 else "")
        if ip:
            return ip
    code, out = sh("curl -s --noproxy '*' --max-time 8 https://1.1.1.1/cdn-cgi/trace", timeout=12)
    m = re.search(r"^ip=([0-9a-fA-F:.]+)", out or "", re.M) if code == 0 else None
    if m and ok(m.group(1)):
        return m.group(1)
    return ok(_fetch(IP_ECHO, False))


_LOC_SUFFIX = re.compile(r"(?:省|市|自治区|特别行政区|壮族自治区|回族自治区|维吾尔自治区)$")


def loc_dedup(loc):
    """归属地去掉相邻重复的地名：「中国 重庆 重庆 电信」→「中国 重庆 电信」，「北京市 北京」也算重复"""
    out = []
    for p in (loc or "").split():
        prev = out[-1] if out else ""
        # 完全相同，或只差一个「市 / 省」后缀（重庆市 / 重庆）才算重复；吉林省 / 吉林市 是两级地名，保留
        if out and (p == prev or (_LOC_SUFFIX.sub("", p) == _LOC_SUFFIX.sub("", prev) and (p == _LOC_SUFFIX.sub("", p) or prev == _LOC_SUFFIX.sub("", prev)))):
            if len(p) < len(out[-1]):
                out[-1] = p  # 保留更短的写法（重庆 而不是 重庆市）
            continue
        out.append(p)
    return " ".join(out)


GEO_URL2 = "https://ipwho.is/%s?lang=zh-CN"  # 备用归属地服务（HTTPS）


def _geo_parse(txt):
    try:
        j = json.loads(txt or "{}")
    except ValueError:
        return ""
    if j.get("status") == "success":  # ip-api.com
        return " ".join(p for p in (j.get("country"), j.get("regionName"), j.get("city")) if p)
    if j.get("success") is True:  # ipwho.is
        return " ".join(p for p in (j.get("country"), j.get("region"), j.get("city")) if p)
    return ""


def _geo(ip):
    """归属地：ip-api.com 直连 → 经内核 mixed 端口 → 备用 ipwho.is。
    以前只直连 ip-api.com 一次：路由器本机 DNS 指向内核时，ip-api.com 可能被解析成 Fake-IP 而直连不通，
    或撞上 ip-api 免费版每分钟 45 次的限额，代理出口就只有 IP 没有归属地"""
    if not ip:
        return ""
    ready = None
    for url, via_proxy in ((GEO_URL, False), (GEO_URL, True), (GEO_URL2, True), (GEO_URL2, False)):
        if via_proxy:
            if ready is None:
                ready = core_ready()
            if not ready:
                continue
        loc = _geo_parse(_fetch(url % ip, via_proxy, timeout=8))
        if loc:
            return loc
    log_err("IP 归属地查询", RuntimeError(f"{ip} 所有归属地服务都没有结果"))
    return ""


def _query():
    """代理出口强制经核心 mixed 端口；本地公网先经代理问国内服务（规则直连中国网站时拿到真实 IP，myip.ipip.net 自带中文归属地），
    拿不到或与出口相同时改为绕过核心直连查询。两边并行，避免串行超时累加到半分钟以上。
    v9.2.19：任何一路查到的「本地公网」等于代理出口都不采用（以前 TUN 模式下直连查询也被接管，本地公网显示成代理出口）；
    国内回显服务经代理端口查到的也是代理出口时，说明国内网站没有直连（全局模式，或规则 / 规则集把国内站点指向了节点），
    返回 cn_proxied=True，概览提示「国内网站经代理出口」——百度 / 淘宝延迟偏高通常就是这个原因"""
    res = {}

    def proxy_side():
        ip = _fetch(IP_ECHO, True) if core_ready() else ""
        res["proxy"] = {"ip": ip, "loc": loc_dedup(_geo(ip))}

    t = threading.Thread(target=proxy_side, daemon=True)
    t.start()
    ready = core_ready()
    cn_ip, cn_loc = _fetch_cn_ip() if ready else ("", "")
    t.join(40)
    proxy_ip = (res.get("proxy") or {}).get("ip", "")
    cn_proxied = False
    direct_ip, direct_loc = cn_ip, cn_loc
    if ready and proxy_ip and (not cn_ip or cn_ip == proxy_ip):
        alt, seen = _cn_echo_proxy(avoid=proxy_ip)  # myip.ipip.net 不通 / 限流时换别的国内回显再问一次
        if alt:
            direct_ip, direct_loc = alt, ""
        elif cn_ip == proxy_ip or seen:
            cn_proxied = True
    if not direct_ip or direct_ip == proxy_ip:
        direct_ip = _fetch_direct_ip(avoid=proxy_ip)
        direct_loc = ""
    if direct_ip and not direct_loc:
        direct_loc = _geo(direct_ip)
    out = {"direct": {"ip": direct_ip, "loc": loc_dedup(direct_loc)},
           "proxy": res.get("proxy") or {"ip": "", "loc": ""}}
    if cn_proxied:
        out["cn_proxied"] = True
        if not direct_ip:
            out["direct"]["note"] = "国内网站也经代理出口，查不到真实公网 IP"
    return out


_EMPTY = {"direct": {"ip": "", "loc": ""}, "proxy": {"ip": "", "loc": ""}}
_WAIT = 45  # 别人正在查时最多等这么久（一次查询最慢约 40 秒）
_INFLIGHT = None  # 正在进行的查询：threading.Event，查完 set
_GEN = [0]  # reset() 加一：重启前发出的查询结果不再写进缓存


def _from_cache(now):
    """缓存可用就返回（失败退避期内带 retry），否则 None。调用方持有 _LOCK"""
    v = _CACHE["v"]
    if v is None:
        return None
    if not _CACHE["fail"] and now - _CACHE["t"] < _TTL:
        return v
    if _CACHE["fail"] and now < _CACHE["next"]:
        return dict(v, retry=max(1, int(_CACHE["next"] - now + 0.999)))
    return None


def _store(v, gen):
    """记下查询结果，返回给调用方的值。调用方持有 _LOCK"""
    now = time.time()
    # 国内网站也经代理出口（cn_proxied）时本地公网本来就查不到：同样缓存，不按失败退避每分钟重查一轮
    if v["proxy"]["ip"] and (v["direct"]["ip"] or v.get("cn_proxied")):
        if gen == _GEN[0]:
            # 归属地缺一边时只缓存 2 分钟（_TTL - 120 秒前视为过期），下次再补查
            full = v["proxy"]["loc"] and (v["direct"]["loc"] or not v["direct"]["ip"])
            _CACHE.update(t=now if full else now - _TTL + 120, v=v, fail=0, next=0)
        return v
    if gen != _GEN[0]:
        return dict(v, retry=5)
    _CACHE["fail"] += 1
    wait = _backoff(_CACHE["fail"])
    _CACHE.update(t=now, v=v, next=now + wait)
    return dict(v, retry=wait)


def get_ipinfo(query=None):
    """返回 {"direct": {"ip","loc"}, "proxy": {"ip","loc"}, "retry": 秒}；查不到的一边 ip 为空串。
    以前查询失败（核心刚重启、开机网络未就绪）的空结果也缓存 10 分钟，前端又只在进概览时拉一次，于是一直显示「-」。
    现在只有两边都查到才缓存；有失败就按 5→60 秒退避重查，retry 告诉前端多久后再来拉。
    以前整个查询（最慢约 40 秒）都在 _LOCK 里，几个页面 / 请求同时来就一个接一个排队，最后一个要等几分钟。
    现在同一时间只查一次：其他调用方有旧结果就先拿旧结果（带 retry 让前端稍后再拉），没有就等这次查询，最多等 _WAIT 秒"""
    global _INFLIGHT
    query = query or _query
    with _LOCK:
        hit = _from_cache(time.time())
        if hit is not None:
            return hit
        ev, owner = _INFLIGHT, _INFLIGHT is None
        if owner:
            ev = _INFLIGHT = threading.Event()
        gen = _GEN[0]
        stale = _CACHE["v"]
    if not owner:
        if stale is not None:
            return dict(stale, retry=3)
        ev.wait(_WAIT)
        with _LOCK:
            hit = _from_cache(time.time())
            v = _CACHE["v"]
        if hit is not None:
            return hit
        return dict(v if v is not None else _EMPTY, retry=3 if not ev.is_set() else 5)
    v = None
    try:
        v = query()
    except Exception as e:
        log_err("出口 IP 查询", e)
    finally:
        with _LOCK:
            out = _store(v if isinstance(v, dict) and "direct" in v and "proxy" in v else _EMPTY, gen)
            _INFLIGHT = None
        ev.set()
    return out
'''
_SRC['shunt.migrate'] = '''"""v5 → v6 升级：保留节点选择"""
import os, time
from urllib.parse import quote

from .base import PANEL_DIR
from .data import legacy_map, read_json, write_json
from .corehttp import core, core_json
from .notify import core_alive
SEL_FILE = os.path.join(PANEL_DIR, "selected.json")


def snapshot_selections(force=False):
    """记录各手动选择组当前选中的节点 / 分组（升级改名前调用）"""
    if os.path.isfile(SEL_FILE) and not force:
        return None
    j = core_json("/proxies", timeout=5)
    if not j:
        return None
    sel = {n: p["now"] for n, p in (j.get("proxies") or {}).items() if p.get("type") == "Selector" and p.get("now") and n != "GLOBAL"}
    write_json(SEL_FILE, sel)
    return sel


def restore_selections():
    """按新名称恢复升级前的选择；返回恢复的组数"""
    sel = read_json(SEL_FILE, None)
    if not isinstance(sel, dict) or not sel:
        return 0
    mp = legacy_map()
    proxies = (core_json("/proxies", timeout=5) or {}).get("proxies") or {}
    if not proxies:
        return 0  # 核心还没起来：保留快照下次启动再恢复，以前照删不误、选择永久丢失
    n = 0
    for g, now in sel.items():
        g2, now2 = mp.get(g, g), mp.get(now, now)
        p = proxies.get(g2) or {}
        if p.get("type") == "Selector" and now2 in (p.get("all") or []) and p.get("now") != now2:
            code, _ = core("PUT", "/proxies/" + quote(g2, safe=""), {"name": now2})
            n += code < 300
    try:
        os.remove(SEL_FILE)
    except OSError:
        pass
    print(time.strftime("%F %T"), f"[upgrade] 已按新名称恢复 {n} 个策略组的选择", flush=True)
    return n


def startup_migrate():
    """面板升级后首次启动：恢复升级前记下的策略组选择"""
    for _ in range(30):
        if core_alive():
            break
        time.sleep(2)
    else:
        return
    try:
        from .core import sync_mode
        sync_mode()  # 面板启动/升级后对账模式，不等下次保存
    except Exception:
        pass
    if os.path.isfile(SEL_FILE):
        restore_selections()
'''
_SRC['shunt.https'] = '''"""HTTPS"""
import os, shlex, socket, ssl, sys
from http.server import ThreadingHTTPServer

from .base import CERT, KEY, PANEL_DIR, PANEL_SVC
from .sysopt import sh


def _lan_ip():
    """本机局域网 IP：UDP connect 只查路由出口地址，不实际发包；拿不到返回空串"""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:  # connect 失败（无默认路由）时也关掉 socket
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except OSError:
        return ""


def gen_cert():
    if not sh("command -v openssl")[1]:
        sh("apk add --no-cache openssl", timeout=120)
    os.makedirs(PANEL_DIR, exist_ok=True)
    san = "DNS:shunt.lan"
    ip = _lan_ip()
    if ip:
        san += f",IP:{ip}"
    code, out = sh(f"openssl req -x509 -newkey rsa:2048 -nodes -days 3650 -subj '/CN=Shunt' "
                   f"-addext 'subjectAltName={san}' "
                   f"-keyout '{KEY}' -out '{CERT}'", timeout=120)
    if code == 0:
        os.chmod(KEY, 0o600)
    return code == 0, out


def https_ready(d):
    return bool(d.get("https")) and os.path.isfile(CERT) and os.path.isfile(KEY)


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        e = sys.exc_info()[1]
        if isinstance(e, (ssl.SSLError, ConnectionError, socket.timeout, BrokenPipeError)):
            return  # 浏览器用 http 访问 https 端口、客户端断开等，静默忽略
        super().handle_error(request, client_address)


_DEFAULT_RESTART = "rc-service " + PANEL_SVC + " restart"  # 可信默认值（含参数，直接拼）


def restart_self():
    cmd = os.environ.get("PANEL_RESTART")
    if cmd is None:
        cmd = _DEFAULT_RESTART
    else:
        cmd = shlex.quote(cmd)  # 环境变量来源不可信：整体引用为单个词，防止注入
    sh(f"(sleep 1; {cmd}) >/dev/null 2>&1 &")
'''
_SRC['shunt.access'] = '''"""访问控制"""
import ipaddress, os, time

from .data import load
# 面板没有密码：只接受局域网来源，Host 必须是 IP / 局域网名（防 DNS 重绑定），改动类请求必须带自定义头（防跨站请求）
# 100.64.0.0/10（运营商 CGNAT，也含 Tailscale）不再算局域网：同段陌生设备无密码不能当管理员。
# Tailscale 用户靠面板密码或显式 allow_cgnat 放行（webapi.guard / share_get 按 ip_is_cgnat 单独判）
CGNAT_NET = ipaddress.ip_network("100.64.0.0/10")
LAN_EXTRA = []
LAN_SUFFIX = (".lan", ".local", ".home", ".internal", ".home.arpa", ".localdomain", ".router", ".intranet", ".ts.net")
ACL = {"t": 0, "public": False, "hosts": set()}


def acl_cfg():
    if time.time() - ACL["t"] > 5:
        d = load()
        env = {h.strip().lower() for h in os.environ.get("PANEL_ALLOW_HOSTS", "").split(",") if h.strip()}
        ACL.update(t=time.time(), public=bool(d.get("allow_public")) or os.environ.get("PANEL_ALLOW_PUBLIC") == "1",
                   hosts={str(h).strip().lower() for h in d.get("allow_hosts") or [] if str(h).strip()} | env)
    return ACL


def ip_is_lan(ip):
    try:
        a = ipaddress.ip_address(str(ip).split("%")[0])
    except ValueError:
        return False
    if getattr(a, "ipv4_mapped", None):
        a = a.ipv4_mapped
    return a.is_private or a.is_loopback or a.is_link_local or any(a in n for n in LAN_EXTRA)


def ip_is_cgnat(ip):
    """来源是否在 100.64.0.0/10（CGNAT / Tailscale 段）"""
    try:
        a = ipaddress.ip_address(str(ip).split("%")[0])
    except ValueError:
        return False
    if getattr(a, "ipv4_mapped", None):
        a = a.ipv4_mapped
    return a.version == 4 and a in CGNAT_NET


def host_name(host):
    h = (host or "").strip().lower()
    if h.startswith("["):
        return h[1:h.find("]")] if "]" in h else h[1:]
    return h.rsplit(":", 1)[0] if h.count(":") == 1 else h


def host_ok(host):
    h = host_name(host).rstrip(".")
    if not h:
        return False  # 空 Host 拒绝
    try:
        ipaddress.ip_address(h)
        return True
    except ValueError:
        pass
    a = acl_cfg()
    # 单标签主机名只放行 localhost（防 DNS 重绑定绕过）；其余单标签需用户显式加入允许列表
    return a["public"] or h == "localhost" or h.endswith(LAN_SUFFIX) or h in a["hosts"]
'''
_SRC['shunt.auth'] = '''"""可选的面板密码（默认关闭，不强制设置；无密码时接口常驻提醒字段见 no_password_warning）。

设置后所有 /api 请求都要先登录：浏览器用登录后下发的 HttpOnly 会话 Cookie，脚本用请求头
`X-Shunt-Auth: <密码>` 或 `Authorization: Bearer <密码>`。X-Shunt 头、Origin、来源地址 / Host 检查照旧先做。
data.json 里只存 PBKDF2 哈希（panel_password）；会话令牌 = 过期时间 + 随机 jti + HMAC 签名
（签名密钥由密码哈希派生、与密码校验分离），登出把 jti 哈希持久化撤销（panel_session_revoked），
面板重启后撤销仍有效；改密码 / 关闭密码后旧会话全部失效。旧版确定性令牌（无 jti）不再接受，需重新登录。
登录与请求头密码共用同一套按来源 IP 的失败锁定，请求头路径不能绕过限速爆破。
"""
import hashlib, hmac, secrets, threading, time
from http.cookies import SimpleCookie

from .data import load, update
from .access import acl_cfg

COOKIE = "shunt_session"
SESSION_TTL = 30 * 86400
ITER = 200000  # 新设密码的 PBKDF2 轮数（旧哈希按其记录的轮数校验兼容，登录时提示改密码升级）；只在登录 / 改密码时算，请求头校验有缓存
MIN_LEN = 8  # 只约束新设 / 修改密码；旧的短密码仍可登录，登录响应带 password_warn 提示改长
MAX_LEN = 256
FAIL_MAX, FAIL_LOCK = 5, 60  # 同一来源连续输错 5 次锁 60 秒
AUTH = {"t": 0, "hash": ""}
_FAILS = {}  # ip → [连续失败次数, 锁定到期时间]
_OK = {}  # (哈希, sha256(密码)) → True：请求头带密码的脚本不必每次算 PBKDF2
_LOCK = threading.Lock()
_VERIFY_SEM = threading.BoundedSemaphore(4)  # PBKDF2 并发上限：防局域网设备用并发登录 / 请求头密码打满路由器 CPU
_REVOKED = {"t": 0, "v": {}}  # jti 哈希 → 过期时间（持久化在 data.json panel_session_revoked，缓存 5 秒）


def hash_password(pw, salt=None, it=ITER):
    salt = salt or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), bytes.fromhex(salt), it)
    return f"pbkdf2_sha256${it}${salt}${dk.hex()}"


def stored_iters(stored):
    """已存哈希的 PBKDF2 轮数（解析不了返回 0）：判断旧哈希是否该提示升级"""
    try:
        algo, it, salt, dk = str(stored or "").split("$")
        return int(it) if algo == "pbkdf2_sha256" else 0
    except ValueError:
        return 0


def verify_password(pw, stored):
    if not isinstance(pw, str) or not pw or len(pw) > MAX_LEN or not isinstance(stored, str) or not stored:
        return False
    key = (stored, hashlib.sha256(pw.encode("utf-8", "surrogatepass")).hexdigest())
    if _OK.get(key):
        return True
    try:
        algo, it, salt, dk = stored.split("$")
        it = int(it)
        # 轮数 / 盐 / 摘要长度都设界：data.json 被改成天文轮数时不能让一次登录算到天荒地老
        if algo != "pbkdf2_sha256" or not (1000 <= it <= 2000000) or len(salt) != 32 or len(dk) != 64:
            return False
        bytes.fromhex(salt); bytes.fromhex(dk)
    except (ValueError, TypeError):
        return False
    if not _VERIFY_SEM.acquire(timeout=5):  # 并发校验已满：拒绝而不是排队堆线程（攻击时合法登录稍后重试）
        return False
    try:
        ok = hmac.compare_digest(hash_password(pw, salt, it), stored)
    finally:
        _VERIFY_SEM.release()
    if ok:
        if len(_OK) > 16:
            _OK.clear()
        _OK[key] = True
    return ok


def auth_hash(fresh=False):
    """当前密码哈希（空串 = 没有设置密码）；缓存 5 秒，与 acl_cfg 一致"""
    if fresh or time.time() - AUTH["t"] > 5:
        h = load().get("panel_password")
        AUTH.update(t=time.time(), hash=h if isinstance(h, str) else "")
    return AUTH["hash"]


def auth_on():
    return bool(auth_hash())


def set_password(pw):
    """设置 / 清除（pw 为空）面板密码；返回新的哈希。格式不对抛 ValueError"""
    pw = pw or ""
    if not isinstance(pw, str):
        raise ValueError("密码格式不正确")
    if pw and not (MIN_LEN <= len(pw) <= MAX_LEN):
        raise ValueError(f"密码长度应为 {MIN_LEN}～{MAX_LEN} 个字符")
    h = hash_password(pw) if pw else ""
    # 改 / 关密码后旧令牌靠哈希变化全部失效，撤销名单一并清掉不留垃圾
    update(lambda d: d.update(panel_password=h, panel_session_revoked={}))
    AUTH.update(t=time.time(), hash=h)
    _REVOKED.update(t=time.time(), v={})
    _OK.clear()
    return h


def _session_key(stored):
    """会话签名密钥与密码哈希分离派生：哈希泄露不能直接当签名密钥用（仍须先破 PBKDF2）"""
    return hmac.new(stored.encode(), b"shunt-session-key-v2", hashlib.sha256).digest()


def _jti_hash(jti):
    return hashlib.sha256(jti.encode()).hexdigest()


def _revoked(fresh=False):
    if fresh or time.time() - _REVOKED["t"] > 5:
        v = load().get("panel_session_revoked")
        now = time.time()
        _REVOKED.update(t=now, v={str(k): float(x) for k, x in v.items()
                                  if isinstance(x, (int, float)) and x > now} if isinstance(v, dict) else {})
    return _REVOKED["v"]


def session_new(stored=None, now=None):
    stored = auth_hash() if stored is None else stored
    exp = int((now or time.time()) + SESSION_TTL)
    jti = secrets.token_hex(16)  # 随机 jti：同秒两次登录令牌也不同，登出可按 jti 单独撤销
    sig = hmac.new(_session_key(stored), f"shunt-session:{exp}:{jti}".encode(), hashlib.sha256).hexdigest()
    return f"{exp}.{jti}{sig}"  # jti(32 hex)+sig(64 hex) 拼在第二段，格式仍是 exp.xxx


def _parse_session(token):
    exp, _, rest = str(token or "").partition(".")
    if len(rest) != 96:
        return None  # 旧版确定性令牌（64 hex 签名、无 jti）不接受，重新登录
    try:
        return int(exp), rest[:32], rest[32:]
    except ValueError:
        return None


def session_ok(token, stored=None, now=None):
    stored = auth_hash() if stored is None else stored
    if not stored or not isinstance(token, str):
        return False
    parsed = _parse_session(token)
    if not parsed:
        return False
    exp, jti, sig = parsed
    if exp < (now or time.time()):
        return False
    good = hmac.new(_session_key(stored), f"shunt-session:{exp}:{jti}".encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(good, sig):
        return False
    # 撤销检查只在令牌本身有效时查（伪造令牌不触发读盘）；显式传 stored 的单元调用也查同一份名单
    return _jti_hash(jti) not in _revoked()


def session_revoke(token):
    """真登出：把令牌 jti 哈希持久化撤销（重启仍有效），只清 cookie 不够。返回是否撤销了一个有效令牌"""
    parsed = _parse_session(token)
    if not parsed or not session_ok(token):
        return False
    exp, jti, _ = parsed
    now = time.time()

    def fn(d):
        v = d.get("panel_session_revoked")
        v = {str(k): float(x) for k, x in v.items() if isinstance(x, (int, float)) and x > now} if isinstance(v, dict) else {}
        v[_jti_hash(jti)] = exp
        if len(v) > 200:  # 名单有界：只留过期最晚的 200 条
            v = dict(sorted(v.items(), key=lambda kv: kv[1])[-200:])
        d["panel_session_revoked"] = v
    update(fn)
    _REVOKED["t"] = 0
    _revoked(fresh=True)
    return True


def cookie_token(headers):
    raw = headers.get("Cookie") or ""
    if COOKIE not in raw:
        return ""
    try:
        c = SimpleCookie()
        c.load(raw)
    except Exception:
        return ""
    return c[COOKIE].value if COOKIE in c else ""


def header_password(headers):
    pw = headers.get("X-Shunt-Auth") or ""
    if not pw:
        a = headers.get("Authorization") or ""
        if a[:7].lower() == "bearer ":
            pw = a[7:].strip()
    return pw


def login_locked(ip):
    """返回还要等几秒（0 = 没锁）。登录与请求头密码共用同一份按 IP 记录"""
    if not ip:
        return 0
    with _LOCK:
        f = _FAILS.get(ip)
        return max(0, int(f[1] - time.time()) + 1) if f and f[1] > time.time() else 0


def note_fail(ip):
    """记一次密码失败（登录 / 请求头 / 改密码验当前密码共用）；达到上限锁定 FAIL_LOCK 秒"""
    if not ip:
        return
    with _LOCK:
        if len(_FAILS) > 1000:
            _FAILS.clear()
        f = _FAILS.setdefault(ip, [0, 0])
        if f[1] > time.time():
            return  # 已锁定：不延长锁定（防攻击者把主人 IP 永久锁死）
        f[0] += 1
        if f[0] >= FAIL_MAX:
            f[0], f[1] = 0, time.time() + FAIL_LOCK


def note_ok(ip):
    if ip:
        with _LOCK:
            _FAILS.pop(ip, None)


def request_ok(headers, ip=None):
    """没设密码时永远放行；设了密码时要有效会话 Cookie 或正确的密码请求头。
    请求头密码与登录共用 IP 失败锁定：锁定期内即使密码正确也拒绝，错一次记一次"""
    stored = auth_hash()
    if not stored:
        return True
    if session_ok(cookie_token(headers), stored):
        return True
    pw = header_password(headers)
    if not pw:
        return False
    if login_locked(ip):
        return False
    if verify_password(pw, stored):
        note_ok(ip)
        return True
    note_fail(ip)
    return False


def login_attempt(ip, pw):
    """校验登录密码，记录失败次数；返回 (成功?, 会话令牌或提示)"""
    wait = login_locked(ip)
    if wait:
        return False, f"密码错误次数过多，请 {wait} 秒后再试"
    stored = auth_hash(fresh=True)
    if not stored:
        return True, ""
    if verify_password(pw, stored):
        note_ok(ip)
        return True, session_new(stored)
    note_fail(ip)
    return False, "密码错误"


def password_warn(pw=None):
    """密码强度 / 旧哈希提醒（空串 = 无）：旧短密码能登录但提示改长，旧轮数哈希提示改一次密码升级。
    pw 只在刚登录成功时传（能判断长度）；不传时只看哈希轮数"""
    stored = auth_hash()
    if not stored:
        return ""
    warns = []
    if isinstance(pw, str) and pw and len(pw) < MIN_LEN:
        warns.append(f"当前面板密码少于 {MIN_LEN} 位，建议在 设置 → 通知与安全 → 面板密码 改一个更长的")
    if 0 < stored_iters(stored) < ITER:
        warns.append("面板密码哈希是旧轮数，建议改一次密码升级（旧密码仍可登录）")
    return "；".join(warns)


def no_password_warning():
    """没设密码时的常驻提醒（不强制设密码，局域网无密码照常使用；前端常驻展示此字段即可）"""
    if auth_on():
        return ""
    return ("面板没有设置密码：局域网里能打开这个地址的设备都能管理代理（含导出订阅与节点）。"
            "只在自己局域网用可以不设；家里有访客 / 智能设备同网段时，建议在 设置 → 通知与安全 → 面板密码 设置密码")


def cookie_header(token, secure=False, clear=False):
    parts = [f"{COOKIE}={'' if clear else token}", "Path=/", "HttpOnly", "SameSite=Strict",
             "Max-Age=" + ("0" if clear else str(SESSION_TTL))]
    if secure:
        parts.append("Secure")
    return "; ".join(parts)


def exposure_warning(d=None):
    """允许外网访问 / 允许了额外域名但没有设置密码时的提醒（空串 = 不需要提醒）"""
    if auth_on():
        return ""
    a = acl_cfg()
    if a["public"]:
        why = "已允许外网访问面板（--allow-public on）"
    elif a["hosts"]:
        why = "已允许通过域名 " + "、".join(sorted(a["hosts"])[:3]) + " 访问面板（--allow-host）"
    else:
        return ""
    return (why + "，但面板没有设置密码，能打开这个地址的人都能管理代理。请在 设置 → 通知与安全 → 面板密码 设置密码，"
            "或在路由器上执行：python3 /opt/mihomo-panel/server.py --password <新密码>")

'''
_SRC['shunt.update_guard'] = '''"""面板更新失败自动回滚"""
import os

from .errlog import log_err
from .base import AUTO_TAIL, BASE, G_AUTO, G_DIRECT, G_MANUAL, G_SEL, LB_PREFIX, LB_TAIL, PANEL_VERSION, PORT, SIDE_GROUPS, local_file
from .data import LB_ALL, map_refs
from .sysopt import sh
GUARD = os.path.join(BASE, ".update-guard.sh")
ROLLBACK_NOTE = os.path.join(BASE, ".rollback-note")


def update_guard_script(files, expect_version=""):
    """更新后由独立的 shell 脚本检查新面板：90 秒内新版（版本号对上）没起来就把 .backup 里的旧版本放回去并重启。
    探活核版本：旧面板进程还活着（重启失败 / 混跑）时 manifest 照样 200，以前误判更新成功；
    现在 /api/auth/status 的 panel_version 必须等于期望新版才算成功。回滚后同样核旧版本号验活，
    验不过在 .rollback-note 里如实写回滚未确认，不假报成功。expect_version 为空 / ? 时退回只探 manifest"""
    bak = os.path.join(BASE, ".backup")
    cps = "\\n".join(f"  if [ -f '{bak}/{f}' ]; then cp '{bak}/{f}' '{local_file(f)}.new' && mv '{local_file(f)}.new' '{local_file(f)}'; fi" for f in files)
    restart = os.environ.get("PANEL_RESTART", "rc-service shunt restart 2>/dev/null || rc-service mihomo-panel restart")  # 回滚时服务可能已改名
    expect = expect_version if expect_version and expect_version != "?" else ""
    probe = f"""python3 - "$1" <<'PY'
import json, ssl, sys, urllib.request
want = sys.argv[1]
ctx = ssl._create_unverified_context()
op = urllib.request.build_opener(urllib.request.ProxyHandler({{}}), urllib.request.HTTPSHandler(context=ctx))
for scheme in ("http", "https"):
    try:
        req = urllib.request.Request(f"{{scheme}}://127.0.0.1:{PORT}/api/auth/status", headers={{"X-Shunt": "1"}})
        with op.open(req, timeout=5) as r:
            j = json.loads(r.read().decode("utf-8", "replace") or "{{}}")
        if not want or j.get("panel_version") == want:
            sys.exit(0)
    except Exception:
        pass
    try:  # 老版本面板没有 panel_version 字段 / 接口异常时 manifest 兜底（只在不核版本时算成功）
        op.open(f"{{scheme}}://127.0.0.1:{PORT}/manifest.webmanifest", timeout=5)
        if not want:
            sys.exit(0)
    except Exception:
        pass
sys.exit(1)
PY"""
    return f"""#!/bin/sh
# 由 Shunt 面板生成：在线更新后自动检查，新版启动失败时回滚（探活核版本号，旧进程活着不算新版成功）
probe() {{
{probe}
}}
sleep 30
i=0
while [ $i -lt 6 ]; do
  probe '{expect}' && {{ rm -f "$0"; exit 0; }}
  i=$((i+1)); sleep 10
done
{cps}
{restart} >/dev/null 2>&1
i=0
while [ $i -lt 6 ]; do
  sleep 10
  if probe '{PANEL_VERSION}'; then
    echo "新版面板 90 秒内没有启动成功，已自动恢复为 v{PANEL_VERSION} 并确认面板响应" > '{ROLLBACK_NOTE}'
    echo "[update-guard] 新版面板启动失败，已回滚到 v{PANEL_VERSION} 并验活通过" >> /var/log/mihomo-panel.log
    rm -f "$0"; exit 0
  fi
  i=$((i+1))
done
echo "新版面板启动失败，已换回 v{PANEL_VERSION} 的文件并重启，但 60 秒内没确认面板响应，请手动检查面板服务" > '{ROLLBACK_NOTE}'
echo "[update-guard] 回滚文件已恢复但面板未确认响应" >> /var/log/mihomo-panel.log
rm -f "$0"
"""


def start_update_guard(files, expect_version=""):
    try:
        with open(GUARD, "w") as f:
            f.write(update_guard_script(files, expect_version))
        os.chmod(GUARD, 0o755)
        sh(f"(command -v setsid >/dev/null && setsid sh '{GUARD}' || sh '{GUARD}') >/dev/null 2>&1 &")
    except OSError as e:
        log_err("更新回滚守护", e)

def group_kind(n, custom=()):
    if n in custom:
        return "custom"
    if n == G_SEL:
        return "select"
    if n == G_MANUAL:
        return "manual"
    if n == G_AUTO:
        return "auto"
    if n == G_DIRECT:
        return "direct"
    if n in SIDE_GROUPS:
        return "service"
    if n.startswith(LB_PREFIX) and n.endswith((LB_TAIL,) + tuple(LB_ALL.values())):
        return "lb"
    if n.endswith(AUTO_TAIL):
        return "region"
    return "other"


def group_meta(d, cfg):
    cn = {g["name"] for g in d.get("custom_groups") or []}
    meta = {}
    for g in cfg["proxy-groups"]:
        n = g["name"]
        meta[n] = {"kind": group_kind(n, cn), "type": g["type"], "strategy": g.get("strategy", ""), "filter": g.get("filter", ""),
                   "subs": bool(g.get("use")), "icon": g.get("icon", "")}
    return meta


def rename_policy(d, old, new):
    """策略组改名 / 删除（new 为节点选择）时同步更新自定义规则、规则集、其他自定义组、DNS 的引用；返回受影响条目数"""
    return map_refs(d, {old: new}, drop={old} if new == G_SEL else ())
'''
_SRC['shunt.static'] = '''"""静态资源：gzip + ETag"""
import base64, gzip, hashlib, os, re

from .base import BASE
STATIC = {}
STATIC_TYPES = {"index.html": "text/html", "icon.svg": "image/svg+xml", "icon-180.png": "image/png", "icon-512.png": "image/png"}
MANIFEST = {"name": "Shunt 分流", "short_name": "Shunt", "description": "honk 旁路由面板", "start_url": "/", "scope": "/",
            "display": "standalone", "background_color": "#f2f2f7", "theme_color": "#0a84ff",
            "icons": [{"src": "/icon-180.png", "sizes": "180x180", "type": "image/png"},
                      {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any maskable"}]}


def static_file(name):
    """返回 (原始, gzip, etag, 类型)；按文件修改时间缓存。图标文件缺失时（旧版面板在线更新上来）从 index.html 内嵌的图标取"""
    path = os.path.join(BASE, name)
    try:
        st = os.stat(path)
        key = (st.st_mtime_ns, st.st_size)
    except OSError:
        if not name.endswith(".png"):
            return None
        idx = static_file("index.html")
        m = re.search(rb'rel="apple-touch-icon" href="data:image/png;base64,([A-Za-z0-9+/=]+)"', idx[0]) if idx else None
        if not m:
            return None
        raw = base64.b64decode(m.group(1))
        return raw, None, '"i%s"' % hashlib.md5(raw).hexdigest()[:16], "image/png"
    c = STATIC.get(name)
    if c and c[0] == key:
        raw, gz, etag, ctype = c[1]
        if raw is None:  # 缓存只存 gzip（v10.2.11 省常驻），要原文时现解
            raw = gzip.decompress(gz)
        return raw, gz, etag, ctype
    with open(path, "rb") as f:
        raw = f.read()
    gz = gzip.compress(raw, 6) if not name.endswith(".png") else None
    etag = '"%s"' % hashlib.md5(raw).hexdigest()[:16]
    ctype = STATIC_TYPES.get(name, "application/octet-stream")
    # index.html 原文 583KB+gzip 215KB 双份常驻；只缓存 gzip，原文按需解压（浏览器基本都带 gzip）
    STATIC[name] = (key, (None if gz is not None else raw, gz, etag, ctype))
    return raw, gz, etag, ctype
'''
_SRC['shunt.share'] = '''"""订阅分享（v9.2.0）：选几个节点生成一个订阅链接，由面板按令牌提供，给手机 / 电脑上的客户端直接订阅。

- 每个分享：标题、节点（手动节点或某个订阅里的节点，按名字引用，订阅更新后自动跟上新参数）、令牌（32 位十六进制）、
  启用 / 停用、可选的访问地址（域名 / IP，留空用打开面板时的地址）和协议前缀（http / https）。
- 链接 /share/<令牌>：默认返回 base64 分享链接列表（v2rayN / NekoBox / Shadowrocket 等通用）；?format=clash 或客户端 UA
  是 Clash / Stash 时返回 Clash 配置（proxies + 一个选择组）。令牌就是凭据：停用、删除或「换新链接」后旧链接立刻失效。
- 访问控制与面板相同：默认只允许局域网访问（面板打开了「允许外网访问」才能从外网订阅）；不需要面板密码（客户端带不了），
  也不检查 Host 白名单（只读、凭令牌）。
- 二维码在浏览器里生成（web/js/33-qr.js），不连任何外部服务。
"""
import base64, json, os, re, secrets, time
from urllib.parse import quote

from .base import CONF_DIR
from .data import safe
from .errlog import log_err

MAX_SHARES = 50
MAX_NODES = 500
_TOKEN = re.compile(r"^[0-9a-f]{32}$")
_SHARE_CACHE = {}  # 订阅名 → (文件签名, [节点])


# ---------------------------------------------------------------- 节点来源
def _sig(path):
    try:
        st = os.stat(path)
        return st.st_mtime_ns, st.st_size
    except OSError:
        return None


def _sub_nodes(s):
    """一个订阅的节点（Clash 格式的字典）：用面板订阅缓存"""
    from .groups import sub_cache_path, sub_removed
    gone = set(sub_removed(s))
    paths = [sub_cache_path(s["name"]), os.path.join(CONF_DIR, "providers", safe(s["name"]) + ".yaml")]
    for path in paths:
        sig = _sig(path)
        if sig is None:
            continue
        hit = _SHARE_CACHE.get(path)
        if hit and hit[0] == sig:
            nodes = hit[1]
        else:
            try:
                if path.endswith(".json"):
                    with open(path) as f:
                        nodes = (json.load(f) or {}).get("nodes") or []
                else:
                    from .subs import parse_sub_text
                    with open(path, encoding="utf-8", errors="ignore") as f:
                        nodes = parse_sub_text(f.read())[0]
            except (OSError, ValueError) as e:
                log_err("订阅分享：读取订阅节点", e)
                continue
            _SHARE_CACHE[path] = (sig, nodes)
        # sing-box JSON 订阅的节点只有原样的出站（_sb），没有 server / port
        # （shadowsocks、socks…）：以前照样列为可选节点，选了以后 base64 分享里没有它，Clash 配置里写成 type: shadowsocks，
        # 客户端报 unsupport proxy type 整份加载失败。这类节点分享不了，不再列出
        nodes = [p for p in nodes if isinstance(p, dict) and not p.get("_sb")]
        if nodes:
            return [p for p in nodes if str(p.get("name") or "") not in gone]
    return []


def sub_proxies(d):
    """{订阅名: [节点字典]}"""
    return {s["name"]: _sub_nodes(s) for s in d.get("subs") or [] if isinstance(s, dict) and s.get("name")}


def share_candidates(d, subs=None):
    """可选节点：[{sub, name, type}]（手动节点 sub 为空）。subs：已算好的 sub_proxies(d)"""
    out = [{"sub": "", "name": n["proxy"]["name"], "type": n["proxy"].get("type", "")}
           for n in d.get("nodes") or [] if isinstance(n, dict) and isinstance(n.get("proxy"), dict) and n["proxy"].get("name")]
    for sub, lst in (sub_proxies(d) if subs is None else subs).items():
        out += [{"sub": sub, "name": str(p.get("name")), "type": p.get("type", "")} for p in lst]
    return out


def resolve(d, refs, subs=None):
    """引用 → 节点字典（找不到的跳过）。subs：已算好的 sub_proxies(d)，一次列出多个分享时共用（以前每个分享都把全部订阅读一遍）"""
    manual = {n["proxy"]["name"]: n["proxy"] for n in d.get("nodes") or [] if isinstance(n, dict) and isinstance(n.get("proxy"), dict)}
    index = {}  # 订阅名 → {节点名: 节点}（同名取第一个，与以前逐个查找的结果相同）：以前每个引用都线性扫一遍整个订阅
    out = []
    for r in refs or []:
        if not r.get("sub"):
            p = manual.get(r.get("name"))
        else:
            if r["sub"] not in index:
                if subs is None:
                    subs = sub_proxies(d)
                idx = {}
                for x in subs.get(r["sub"]) or []:
                    idx.setdefault(str(x.get("name")), x)
                index[r["sub"]] = idx
            p = index[r["sub"]].get(r.get("name"))
        if p:
            p = dict(p)
            p.pop("dialer-proxy", None)  # 前置节点只在本机存在，分享出去没有意义
            out.append(p)
    return out


# ---------------------------------------------------------------- 节点 → 分享链接
def _qs(pairs):
    return "&".join(f"{k}={quote(str(v), safe='')}" for k, v in pairs if v not in (None, "", False))


def _hostport(p):
    h = str(p["server"])
    return (f"[{h}]" if ":" in h else h) + f":{int(p['port'])}"


def _tls_q(p, sni_key):
    q = [("sni", p.get(sni_key) or p.get("sni") or p.get("servername") or "")]
    if p.get("alpn"):
        q.append(("alpn", ",".join(p["alpn"]) if isinstance(p["alpn"], list) else p["alpn"]))
    if p.get("client-fingerprint"):
        q.append(("fp", p["client-fingerprint"]))
    if p.get("skip-cert-verify"):
        q.append(("allowInsecure", 1))
    return q


def _transport_q(p):
    net = p.get("network") or "tcp"
    q = []
    if net == "ws":
        o = p.get("ws-opts") or {}
        q += [("type", "httpupgrade" if o.get("v2ray-http-upgrade") else "ws"), ("path", o.get("path") or "/"),
              ("host", (o.get("headers") or {}).get("Host") or "")]
    elif net == "grpc":
        q += [("type", "grpc"), ("serviceName", (p.get("grpc-opts") or {}).get("grpc-service-name") or "")]
    elif net == "h2":
        o = p.get("h2-opts") or {}
        q += [("type", "h2"), ("path", o.get("path") or "/"), ("host", ",".join(o.get("host") or []))]
    elif net == "http":
        o = p.get("http-opts") or {}
        path = o.get("path") or ["/"]
        q += [("type", "tcp"), ("headerType", "http"), ("path", path[0] if isinstance(path, list) else path),
              ("host", ",".join((o.get("headers") or {}).get("Host") or []))]
    elif net == "tcp":
        q.append(("type", "tcp"))
    else:  # xhttp / kcp / quic 等分享链接表达不了的传输：以前一律写成 type=tcp，客户端按裸 TCP 去连，节点不通
        raise ValueError(f"不支持分享 {net} 传输")
    return q


def to_link(p):
    """Clash 节点字典 → 分享链接；不支持的协议（http 等）返回 ""。"""
    t = p.get("type")
    name = "#" + quote(str(p.get("name") or ""), safe="")
    try:
        hp = _hostport(p)
        if t in ("wireguard", "wg"):
            if not p.get("private-key") or not p.get("public-key") or not p.get("address"):
                return ""
            q = [("publickey", p["public-key"]), ("address", p["address"])]
            if p.get("preshared-key"):
                q.append(("presharedkey", p["preshared-key"]))
            if p.get("allowed-ips"):
                q.append(("allowedips", ",".join(p["allowed-ips"]) if isinstance(p["allowed-ips"], list) else p["allowed-ips"]))
            if p.get("mtu"):
                q.append(("mtu", str(p["mtu"])))
            if p.get("keepalive"):
                q.append(("keepalive", str(p["keepalive"])))
            return f"wireguard://{quote(str(p['private-key']), safe='')}@{hp}?" + "&".join(
                f"{k}={quote(str(v), safe=',/')}" for k, v in q) + name
        if t == "ss":
            ui = base64.urlsafe_b64encode(f"{p['cipher']}:{p['password']}".encode()).decode().rstrip("=")
            plug = ""
            if p.get("plugin") == "obfs":
                o = p.get("plugin-opts") or {}
                plug = "?plugin=" + quote(f"obfs-local;obfs={o.get('mode', 'http')};obfs-host={o.get('host', '')}", safe="")
            elif p.get("plugin") == "v2ray-plugin":
                o = p.get("plugin-opts") or {}
                plug = "?plugin=" + quote(f"v2ray-plugin;mode={o.get('mode', 'websocket')};host={o.get('host', '')};path={o.get('path', '/')}"
                                          + (";tls" if o.get("tls") else ""), safe="")
            elif p.get("plugin"):
                return ""
            return f"ss://{ui}@{hp}{plug}{name}"
        if t == "vmess":
            net = p.get("network") or "tcp"
            if net not in ("tcp", "ws", "grpc", "h2", "http"):  # 同 _transport_q：表达不了的传输不分享，免得写成 tcp 连不上
                return ""
            j = {"v": "2", "ps": str(p.get("name") or ""), "add": str(p["server"]), "port": str(p["port"]), "id": p["uuid"],
                 "aid": str(p.get("alterId") or 0), "scy": p.get("cipher") or "auto", "net": net, "type": "none", "host": "", "path": "",
                 "tls": "tls" if p.get("tls") else "", "sni": p.get("servername") or ""}
            if net == "ws":
                o = p.get("ws-opts") or {}
                j.update(path=o.get("path") or "/", host=(o.get("headers") or {}).get("Host") or "")
                if o.get("v2ray-http-upgrade"):  # HTTPUpgrade 节点：以前照写 net=ws，客户端按 WebSocket 去连 HTTPUpgrade 服务端，连不上
                    j["net"] = "httpupgrade"
            elif net == "grpc":
                j["path"] = (p.get("grpc-opts") or {}).get("grpc-service-name") or ""
            elif net == "h2":
                o = p.get("h2-opts") or {}
                j.update(path=o.get("path") or "/", host=",".join(o.get("host") or []))
            elif net == "http":
                o = p.get("http-opts") or {}
                path = o.get("path") or ["/"]
                j.update(net="tcp", type="http", path=path[0] if isinstance(path, list) else path,
                         host=",".join((o.get("headers") or {}).get("Host") or []))
            if p.get("alpn"):
                j["alpn"] = ",".join(p["alpn"]) if isinstance(p["alpn"], list) else p["alpn"]
            if p.get("client-fingerprint"):
                j["fp"] = p["client-fingerprint"]
            if p.get("skip-cert-verify"):  # v9.2.4：以前漏写，自签证书的 vmess 节点分享后在客户端连不上（vless / trojan 本来就带）
                j["allowInsecure"] = "1"
            return "vmess://" + base64.b64encode(json.dumps(j, ensure_ascii=False).encode()).decode()
        if t == "vless":
            q = [("encryption", p.get("encryption") or "none")]
            if p.get("reality-opts"):
                ro = p["reality-opts"]
                q += [("security", "reality"), ("pbk", ro.get("public-key") or ""), ("sid", ro.get("short-id") or "")] + _tls_q(p, "servername")
            elif p.get("tls"):
                q += [("security", "tls")] + _tls_q(p, "servername")
            if p.get("flow"):
                q.append(("flow", p["flow"]))
            q += _transport_q(p)
            return f"vless://{quote(str(p['uuid']), safe='')}@{hp}?{_qs(q)}{name}"
        if t == "trojan":
            ro = p.get("reality-opts")
            if ro:  # 以前丢掉 reality 参数写成普通 TLS，客户端连不上
                q = [("security", "reality"), ("pbk", ro.get("public-key") or ""), ("sid", ro.get("short-id") or "")] + _tls_q(p, "sni") + _transport_q(p)
            else:
                q = [("security", "tls")] + _tls_q(p, "sni") + _transport_q(p)
            return f"trojan://{quote(str(p['password']), safe='')}@{hp}?{_qs(q)}{name}"
        if t == "hysteria2":
            q = _tls_q(p, "sni")
            if p.get("obfs"):
                q += [("obfs", p["obfs"]), ("obfs-password", p.get("obfs-password") or "")]
            if p.get("ports"):
                q.append(("mport", p["ports"]))
            return f"hysteria2://{quote(str(p.get('password') or ''), safe='')}@{hp}?{_qs(q)}{name}"
        if t == "tuic":
            if not p.get("uuid"):  # TUIC v4（只有 token）：v5 链接格式表达不了，以前分享出「tuic://:@…」
                return ""
            q = _tls_q(p, "sni") + [("congestion_control", p.get("congestion-controller") or "bbr"),
                                    ("udp_relay_mode", p.get("udp-relay-mode") or "native")]
            if p.get("disable-sni"):
                q.append(("disable_sni", 1))
            return f"tuic://{quote(str(p.get('uuid') or ''), safe='')}:{quote(str(p.get('password') or ''), safe='')}@{hp}?{_qs(q)}{name}"
        if t == "anytls":
            return f"anytls://{quote(str(p.get('password') or ''), safe='')}@{hp}?{_qs(_tls_q(p, 'sni'))}{name}"
        if t == "hysteria":
            q = [("upmbps", p.get("up") or ""), ("downmbps", p.get("down") or ""), ("auth", p.get("auth-str") or ""),
                 ("obfsParam", p.get("obfs") or "")] + _tls_q(p, "sni")
            return f"hysteria://{hp}?{_qs(q)}{name}"
        if t == "socks5":
            ui = ""
            if p.get("username"):
                ui = base64.urlsafe_b64encode(f"{p['username']}:{p.get('password') or ''}".encode()).decode().rstrip("=") + "@"
            return f"socks://{ui}{hp}{name}"
    except (KeyError, TypeError, ValueError):
        return ""
    return ""


# ---------------------------------------------------------------- Clash 格式
def _yv(v):
    """YAML 标量 / 流式集合：JSON 是 YAML 的子集，字符串一律用 JSON 双引号（中文、emoji、特殊字符都安全）"""
    return json.dumps(v, ensure_ascii=False)


_CLASH_BUILTIN = {"DIRECT", "REJECT", "REJECT-DROP", "PASS", "COMPATIBLE", "GLOBAL"}


def _uniq(name, used):
    """名字在 used 里已存在时依次加「 2」「 3」…，返回新名字并记入 used"""
    n, k = name, 2
    while n in used:
        n, k = f"{name} {k}", k + 1
    used.add(n)
    return n


def clash_text(title, proxies):
    # Clash 不允许重名——两个订阅里同名的节点（如都叫「香港 01」）或节点与选择组同名时整份配置加载失败，
    # 客户端订阅报 duplicate name。重名的节点依次加「 2」「 3」，选择组名也避开节点名和内置名字
    used = set(_CLASH_BUILTIN)
    proxies = [dict(p, name=_uniq(str(p.get("name")), used)) for p in proxies]
    title = _uniq(title, used)
    names = [p["name"] for p in proxies]
    lines = ["# Shunt 订阅分享：" + title.replace("\\n", " "), "proxies:"]
    lines += ["  - {" + ", ".join(f"{_yv(k)}: {_yv(v)}" for k, v in p.items()) + "}" for p in proxies]
    lines += ["proxy-groups:", "  - {" + f'"name": {_yv(title)}, "type": "select", "proxies": {_yv(names or ["DIRECT"])}' + "}",
              "rules:", "  - " + _yv("MATCH," + title)]
    return "\\n".join(lines) + "\\n"


def base64_text(proxies):
    links = [x for x in (to_link(p) for p in proxies) if x]
    return base64.b64encode("\\n".join(links).encode()).decode()


# ---------------------------------------------------------------- 提供订阅（/share/<令牌>）
def find(d, token):
    if not _TOKEN.match(token or ""):
        return None
    return next((s for s in d.get("shares") or [] if isinstance(s, dict) and secrets.compare_digest(str(s.get("token") or ""), token)), None)


def serve(token, fmt="", ua=""):
    """→ (状态码, 内容 bytes, Content-Type, 额外响应头)"""
    from .data import load
    d = load()
    s = find(d, token)
    if not s or not s.get("enabled", True):
        return 404, b"not found", "text/plain", {}
    proxies = resolve(d, s.get("nodes"))
    fmt = (fmt or "").lower()
    if not fmt:
        fmt = "clash" if re.search(r"clash|mihomo|stash|meta", ua or "", re.I) else "base64"
    title = str(s.get("title") or "Shunt")
    head = {"Content-Disposition": "attachment; filename*=UTF-8''" + quote(title + (".yaml" if fmt == "clash" else ".txt")),
            "profile-title": "base64:" + base64.b64encode(title.encode()).decode(), "profile-update-interval": "24"}
    if fmt == "clash":
        return 200, clash_text(title, proxies).encode(), "text/yaml", head
    return 200, base64_text(proxies).encode(), "text/plain", head


# ---------------------------------------------------------------- 接口（/api/share）
def _clean_refs(refs):
    out = []
    for r in refs if isinstance(refs, list) else []:
        if isinstance(r, dict) and isinstance(r.get("name"), str) and r["name"]:
            x = {"sub": str(r.get("sub") or ""), "name": r["name"][:200]}
            if x not in out:
                out.append(x)
    return out[:MAX_NODES]


def _clean(b, old=None):
    s = dict(old or {})
    if "title" in b or not old:
        title = str(b.get("title") or "").strip()[:60]
        if not title:
            raise ValueError("请填写标题")
        s["title"] = title
    if "nodes" in b or not old:
        refs = _clean_refs(b.get("nodes"))
        if not refs:
            raise ValueError("请至少选择一个节点")
        s["nodes"] = refs
    if "host" in b:
        host = str(b.get("host") or "").strip()
        if host and not re.fullmatch(r"[A-Za-z0-9.\\-]+(?::\\d{1,5})?|\\[[0-9A-Fa-f:.]+\\](?::\\d{1,5})?", host):
            raise ValueError("访问地址只能是域名或 IP（可带 :端口）")
        s["host"] = host
    if "scheme" in b:
        s["scheme"] = "https" if b.get("scheme") == "https" else "http"
    s.setdefault("host", "")
    s.setdefault("scheme", "http")
    s.setdefault("enabled", True)
    return s


def share_view(d, subs=None):
    if subs is None and any(isinstance(s, dict) and any(isinstance(r, dict) and r.get("sub") for r in s.get("nodes") or [])
                            for s in d.get("shares") or []):
        subs = sub_proxies(d)  # 只在有分享引用订阅节点时读一遍，所有分享共用
    out = []
    for s in d.get("shares") or []:
        if not isinstance(s, dict):
            continue
        out.append({"id": s.get("id"), "title": s.get("title"), "token": s.get("token"), "enabled": s.get("enabled", True),
                    "host": s.get("host") or "", "scheme": s.get("scheme") or "http", "nodes": s.get("nodes") or [],
                    "n": len(resolve(d, s.get("nodes"), subs)), "t": s.get("t") or 0, "path": "/share/" + str(s.get("token"))})
    return out


def share_api_get():
    from .data import load
    d = load()
    subs = sub_proxies(d)
    return 200, {"shares": share_view(d, subs), "candidates": share_candidates(d, subs)}


def share_api_post(b):
    """action: add | edit（id）| toggle（id, enabled）| rotate（id，换令牌）| delete（id）"""
    from .data import load, update
    act = b.get("action")
    sid = str(b.get("id") or "")
    res = {}

    def fn(d):
        lst = [s for s in d.get("shares") or [] if isinstance(s, dict)]
        i = next((k for k, s in enumerate(lst) if s.get("id") == sid), -1)
        if act == "add":
            if len(lst) >= MAX_SHARES:
                raise ValueError(f"分享最多 {MAX_SHARES} 个")
            s = _clean(b)
            s.update(id=secrets.token_hex(4), token=secrets.token_hex(16), t=int(time.time()))
            lst.append(s)
            res["msg"] = f"已生成分享「{s['title']}」"
        elif i < 0:
            raise LookupError("找不到这个分享")
        elif act == "edit":
            lst[i] = _clean(b, lst[i])
            res["msg"] = "已保存"
        elif act == "toggle":
            lst[i]["enabled"] = bool(b.get("enabled"))
            res["msg"] = "已启用" if lst[i]["enabled"] else "已停用：旧链接暂时无法订阅"
        elif act == "rotate":
            lst[i]["token"] = secrets.token_hex(16)
            res["msg"] = "已换新链接：旧链接立即失效"
        elif act == "delete":
            res["msg"] = f"已删除分享「{lst[i].get('title')}」"
            lst.pop(i)
        else:
            raise KeyError(act)
        if lst:
            d["shares"] = lst
        else:
            d.pop("shares", None)
    try:
        update(fn)
    except ValueError as e:
        return 400, {"message": str(e)}
    except KeyError:  # KeyError 是 LookupError 的子类，要先接
        return 400, {"message": "未知操作"}
    except LookupError as e:
        return 404, {"message": str(e)}
    return 200, {"message": res.get("msg", ""), "shares": share_view(load())}
'''
_SRC['shunt.webapi_base'] = '''"""HTTP 接口公共部分：路由表 ROUTES / @api_route、敏感值打码、状态视图、订阅缓存同步、启停任务等（webapi*.py 共用）"""
import json, re, threading, time
from urllib.parse import urlparse

from .errlog import log_err
from . import adblock
from .base import BUILTIN_POLICIES, G_SEL, SIDE_GROUPS, SVC, wd_hold
from .data import config_version, load
from .links import reserved_names
from .groups import NODE_LIST_MAX, all_node_names, honk_groups, node_name_ok, provider_nodes, provider_rev, rx, sub_cache, sub_outbounds, sub_orig_nodes, sub_removed
from .dnsutil import dns_cfg
from .corehttp import core
from .subs import drop_sub_cache, update_subs
from .sysopt import SVC_OP, core_procs, kill_core_procs, rc_run, sh, svc_restart
from .notify import core_alive, core_proc_alive, set_manual_stop
from .latency import retest_soon
ROUTES = {}  # (方法, 路径) → H 的处理函数；api() 先处理前缀 / 条件路由，再查这张表

# GET 也要求 X-Shunt 头的机密接口：返回内容含订阅 URL / 节点密码 / TG token 等机密，局域网零凭证可拖库
SENSITIVE_GET = ("/api/backup", "/api/backup/list", "/api/config", "/api/history")  # 兼容：现在所有 /api GET 都要求请求头
OPEN_GET = ("/api/favicon", "/api/logstream")  # <img> / EventSource 带不了自定义头（logstream 用一次性票据）
# 设置了面板密码时不需要登录的接口：登录本身、登录状态；日志流用 /api/logticket（要登录）换来的一次性票据
AUTH_OPEN = ("/api/auth/status", "/api/auth/login", "/api/logstream")

_SVC_CACHE = {}  # {"v": (t, st, code, version)}：rc-service 状态 + 核心 /version 缓存 10 秒
_SVC_LOCK = threading.Lock()  # 启动 / 停止 / 重启同一时间只允许一个
SVC_JOB = {"busy": False, "act": "", "ok": None, "message": "", "t": 0}  # 最近一次启停操作，GET /api/service 返回给前端轮询
SVC_NAMES = {"start": "启动", "stop": "停止", "restart": "重启"}


def _svc_do(act):
    """执行启停并确认结果，返回 (成功?, 提示)"""
    if act == "stop":
        with SVC_OP:  # 看门狗 / 定时任务正在重启核心时，等它做完再停，不并发跑两个 rc-service
            set_manual_stop(True)  # 拿到锁后置位（并落盘）：之后看门狗不会再把它拉起来，面板重启后也记得
            wd_hold(150, "手动停止")
            try:
                code, out = rc_run("stop", timeout=90)
                for _ in range(80):  # rc-service 的返回值不可靠，以 pid 为准，每 0.1 秒查一次，最多等 8 秒
                    if not core_proc_alive():
                        break
                    time.sleep(0.1)
                # pid 文件之外还有核心进程（OpenRC 被 zap 过、旧服务名留下的、SSH 手动运行的）：rc-service 管不到，
                # 以前这里直接报「已停止」，实际核心还占着端口在跑，顶栏一直显示运行中
                stray = kill_core_procs() if not core_proc_alive() else 0
                if not core_proc_alive() and not core_procs():
                    if stray:
                        log_err("api/service stop", Exception(f"结束了 {stray} 个不在 pid 文件里的残留核心进程"))
                    return True, "核心已停止" + (f"（另外结束了 {stray} 个不受服务管理的残留核心进程）" if stray else "")
            finally:
                wd_hold(0, "手动停止", reset=True)
        set_manual_stop(False)  # 没停下来：交还给看门狗，避免核心卡死后再也没人拉起
        log_err("api/service stop", Exception(f"停止后核心进程仍在（rc 返回 {code}）：{out[-200:]}"))
        return False, "核心进程仍在运行，停止失败：" + (out[-200:] or "无输出")
    set_manual_stop(False)
    with SVC_OP:
        if not core_proc_alive() and core_procs():  # 服务没在跑却有核心进程：残留孤儿占着端口，新核心会起不来
            n = kill_core_procs()
            log_err("api/service " + act, Exception(f"启动前结束了 {n} 个不受服务管理的残留核心进程"))
    if act == "restart":
        code, out = svc_restart(timeout=90, why="手动重启")  # 与看门狗、切换内核同一入口：含看门狗暂停和 IP 信息重查
    else:
        with SVC_OP:
            wd_hold(150, "手动启动")
            code, out = rc_run("start", timeout=90)
            wd_hold(60, "手动启动", reset=True)
    if code == 124:
        return False, f"核心{SVC_NAMES[act]}超时，请 SSH 检查 `{SVC} status` 和核心日志"
    # 后台启动的服务 rc 总返回 0，要自己确认：控制接口一应答就算成功（start_post 已等到端口就绪，通常第一次就成）；
    # 进程在但接口还没起来（加载大规则集）最多等 8 秒，每 0.1 秒查一次，期间进程退出立即判失败
    for i in range(80):
        if not core_proc_alive():
            if i >= 6:  # 前 0.6 秒 pid 文件可能还没写好
                break
        elif core_alive(timeout=2):
            try:
                from .core import sync_mode
                sync_mode()  # 手动启动/重启后对账模式（以前这条路不 sync，核心 cache 恢复旧模式与面板分叉）
            except Exception:
                pass
            retest_soon()
            return True, f"核心已{SVC_NAMES[act]}"
        time.sleep(0.1)
    else:
        if core_proc_alive():
            retest_soon()  # 控制接口还没起来：retest_soon 里会再 sync_mode 对账
            return True, f"核心已{SVC_NAMES[act]}（控制接口仍在加载）"
    return False, "核心没有运行起来，请查看核心日志：" + (out[-200:] or "无输出")


def _svc_job(act):
    try:
        ok, msg = _svc_do(act)
    except Exception as e:
        log_err("api/service " + act, e)
        ok, msg = False, f"{SVC_NAMES[act]}失败：{e}"
    finally:
        _SVC_CACHE.pop("v", None)  # 状态缓存作废，前端马上拿到真实运行状态
    SVC_JOB.update(busy=False, ok=ok, message=msg, t=time.time())
    _SVC_LOCK.release()
_GRP_CACHE = {}  # {"v": ((配置版本, 订阅节点名单版本), groups, gmeta)}：避免每次 /api/state 完整生成


def _svc_status():
    """/api/state 每 15 秒/标签页轮询：起 shell 查服务状态 + 调核心 /version，10 秒内复用缓存"""
    now = time.time()
    v = _SVC_CACHE.get("v")
    if v is not None and now - v[0] < 10:
        return v[1], v[2], v[3]
    # 启停 / 重启进行中（面板按钮、看门狗、定时任务都持有 SVC_OP）：不再调 rc-service status。
    # OpenRC 在服务 stopping/starting 期间会让 status 等独占锁，以前 /api/state 跟着卡到重启做完（最长 60 秒），
    # 前端每次 loadState 都在等它，表现为点「重启」后整个面板卡死。这期间按 pid 判断，且不写缓存
    if not SVC_OP.acquire(blocking=False):
        alive = core_proc_alive()
        code, ver = core("GET", "/version", timeout=2) if alive else (502, b"")
        st = "started" if alive and code == 200 else "starting"
        try:
            version = json.loads(ver).get("version", "-") if code == 200 else "-"
        except Exception:
            version = "-"
        return st, code, version
    try:
        _, st = sh(SVC + " status", timeout=5)
    finally:
        SVC_OP.release()
    code, ver = core("GET", "/version", timeout=3)
    try:
        version = json.loads(ver).get("version", "-") if code == 200 else "-"
    except Exception:
        version = "-"
    _SVC_CACHE["v"] = (now, st, code, version)
    return st, code, version


def apply_mode_api(mode):
    """模式/暂停接口切核心模式并查返回值 → (ok, warnings)。与 core.apply_mode 同口径，
    但走本模块的 core()（测试打桩点）；PATCH 失败 ok=False，调用方回滚落盘。
    切 global 另把 GLOBAL 出口设为 🚀 节点选择当前选中，失败只警告不假成功"""
    code, _raw = core("PATCH", "/configs", {"mode": str(mode).capitalize()})
    if code >= 300:
        return False, [f"切换核心模式失败（HTTP {code}，核心可能未运行）"]
    warnings = []
    if mode == "global":
        for method in ("PUT", "PATCH"):
            code, _raw = core(method, "/proxies/GLOBAL", {"name": G_SEL})
            if code < 300:
                break
        else:
            warnings.append(f"全局模式出口未能设为「{G_SEL}」当前节点（HTTP {code}），全局流量可能走 GLOBAL 组原有选择，请在节点页确认")
    return True, warnings


def api_route(path, *methods):
    def deco(fn):
        for m in methods:
            assert (m, path) not in ROUTES, (m, path)
            ROUTES[(m, path)] = fn
        return fn
    return deco


_MASK_WORDS = ("password", "passwd", "uuid", "token", "psk", "secret", "privatekey")


def _mask_val(v):
    """敏感值掩盖中间：长值露头 3 + 尾 2，短值全打码"""
    s = str(v)
    return f"{s[:3]}******{s[-2:]}" if len(s) > 6 else "******"


def mask_secret(v):
    """/api/state 里的 TG token：空值保持空（前端据此显示「未配置」），非空打码"""
    return _mask_val(v) if isinstance(v, str) and v else (v or "")


def mask_url(u):
    """订阅 URL 打码：保留协议和主机（去掉 user:pass@），路径与查询串（通常带 token）打码"""
    if not isinstance(u, str) or not u:
        return u or ""
    try:
        sp = urlparse(u)
    except ValueError:
        return _mask_val(u)
    head = f"{sp.scheme}://{sp.netloc}"
    if not sp.scheme or not sp.netloc or not u.startswith(head):
        return _mask_val(u)
    rest = u[len(head):]
    host = f"{sp.scheme}://{sp.netloc.rpartition('@')[2]}"
    return host + ("/" + _mask_val(rest.lstrip("/")) if rest.strip("/") else rest)


def unmask(new, cur, masker):
    """前端把打码后的占位值原样提交回来 = 没改：换回服务端保存的原值"""
    if isinstance(new, str) and isinstance(cur, str) and cur and new.strip() == masker(cur):
        return cur
    return new


def state_subs(subs):
    return [dict(s, url=mask_url(s.get("url"))) if isinstance(s, dict) else s for s in subs or []]


def _mask_cfg(o):
    """递归掩盖配置里的敏感字段（key 含 password/uuid/token/psk/secret/privatekey 等，去掉 -_ 后匹配）"""
    if isinstance(o, dict):
        return {k: (_mask_val(v) if isinstance(v, str) and any(w in k.lower().replace("-", "").replace("_", "")
                                                              for w in _MASK_WORDS) else _mask_cfg(v))
                for k, v in o.items()}
    if isinstance(o, list):
        return [_mask_cfg(x) for x in o]
    return o


def config_view(d=None, masked=True):
    """配置文本视图（/api/config）：honk config.dae；masked 时掩盖节点 URI 与 secret"""
    d = d or load()
    from .honk import build_honk
    txt, warns = build_honk(d)
    if masked:
        txt = re.sub(r"(?m)^(\\s*'[^']+'|\\s*[\\w-]+):\\s*'[a-z][\\w+.\\-]*://[^']*'", r"\\1: '***'", txt)
        txt = re.sub(r"(?m)^(\\s*secret:\\s*)'[^']*'", r"\\1'***'", txt)
    return txt + ("\\n# 兼容提示：\\n" + "\\n".join("# " + w for w in warns) if warns else "")


def find_cycle(groups):
    """策略组之间的循环引用，返回环路径或 None"""
    gmap = {g["name"]: [m for m in g.get("proxies", [])] for g in groups}
    state, stack = {}, []

    def dfs(n):
        state[n] = 1
        stack.append(n)
        for m in gmap.get(n, []):
            if m in gmap:
                if state.get(m) == 1:
                    return stack[stack.index(m):] + [m]
                if not state.get(m):
                    c = dfs(m)
                    if c:
                        return c
        state[n] = 2
        stack.pop()
        return None

    for n in gmap:
        if not state.get(n):
            c = dfs(n)
            if c:
                return c
    return None


def validate_groups(d):
    """检查自定义组：重名、成员不存在、循环引用（面板生成配置时把成员里的组展开成节点）"""
    errs = []
    nodes = all_node_names(d)
    fixed = reserved_names()
    seen = set()
    for cg in d.get("custom_groups") or []:
        n = cg["name"]
        if n in seen:
            errs.append(f"策略组重名：{n}")
        if n in fixed:
            errs.append(f"「{n}」与内置策略组或策略同名")
        if n in nodes:
            errs.append(f"「{n}」与节点同名")
        seen.add(n)
    groups, _meta = honk_groups(d)
    names = set(groups) | BUILTIN_POLICIES | set(nodes)
    for cg in d.get("custom_groups") or []:
        miss = [m for m in cg.get("proxies") or [] if m not in names]
        if miss:
            errs.append(f"「{cg['name']}」的成员不存在：" + "、".join(miss[:5]))
        if cg["name"] in (cg.get("proxies") or []):
            errs.append(f"「{cg['name']}」不能包含自己")
        if cg.get("expose", True):
            bad = [m for m in cg.get("proxies") or [] if m in SIDE_GROUPS]
            if bad:  # expose 的组会出现在分流组候选里，再引用分流组就成环（前端文案一直这么说，后端以前不拦）
                errs.append(f"「{cg['name']}」加入了分流组候选，不能再引用分流组：" + "、".join(bad))
    return errs


def ad_today():
    """顶栏「广告拦截」：今天（本地自然日）拦截数，与概览「今日拦截广告」同一口径"""
    return adblock.AD_STATS.today() if adblock.AD_STATS else 0


def state_groups(d):
    """/api/state 的策略组名单与元数据（honk 实际生成的组）。按（配置版本, 订阅节点名单版本）缓存；
    生成失败时返回空名单（记日志），不让整个面板 500"""
    provider_nodes()
    key = (config_version(), provider_rev())
    gv = _GRP_CACHE.get("v")
    if gv is not None and gv[0] == key:
        return gv[1], gv[2]
    try:
        groups, gmeta = honk_groups(d)
    except Exception as e:
        log_err("/api/state：生成策略组", e, tb=True)
        return [], {}
    _GRP_CACHE["v"] = (key, groups, gmeta)
    return groups, gmeta


def state_nodes(d):
    """手动节点的摘要；残缺的条目跳过，不让整个 /api/state 500"""
    out = []
    for n in d.get("nodes") or []:
        try:
            px = n["proxy"]
            out.append({"name": px["name"], "type": px["type"], "server": px["server"], "port": px["port"]})
        except (KeyError, TypeError):
            continue
    return out


def parse_node_items(b):
    """{items: [{sub, name}]} → ([(订阅名, 节点原名)], 错误提示)"""
    items = b.get("items") if isinstance(b, dict) else None
    if not isinstance(items, list) or not items:
        return [], "请选择要删除的节点"
    if len(items) > NODE_LIST_MAX:
        return [], f"一次最多删除 {NODE_LIST_MAX} 个节点"
    out = []
    for x in items:
        if not isinstance(x, dict) or not isinstance(x.get("sub"), str) or not x["sub"] or not node_name_ok(x.get("name")):
            return [], "节点格式不正确（需要订阅名和节点名）"
        k = (x["sub"], x["name"])
        if k not in out:
            out.append(k)
    return out, ""


def sub_nodes_view(d):
    """/api/subs/nodes：[{name, known, nodes: [{name, orig, groups}], removed}]"""
    refs = {}
    for g in d.get("custom_groups") or []:
        for x in (g.get("sub_nodes") or []) if isinstance(g, dict) else []:
            if isinstance(x, dict):
                refs.setdefault((x.get("sub"), x.get("name")), []).append(g.get("name"))
    lists = {k: [(tag, str(p.get("name") or "")) for tag, p in v] for k, v in sub_outbounds(d).items()}
    known = sub_orig_nodes(d)
    out = []
    for s in d["subs"]:
        gone = sub_removed(s)
        nodes = [{"name": disp, "orig": o, "groups": refs.get((s["name"], o), [])} for disp, o in lists.get(s["name"], []) if o not in gone]
        out.append({"name": s["name"], "known": s["name"] in known, "nodes": nodes, "removed": gone})
    return {"subs": out, "core": "honk"}


SUB_FETCH_KEYS = ("url", "filter", "exclude")  # 面板下载订阅时就按筛选 / 排除过滤，缓存里只有过滤后的节点


def sub_caches_sync(prev, d):
    """恢复设置 / 快照改动了订阅时，清理换链接/删除订阅的面板缓存。
    返回需要重新下载的订阅名（新增 / 链接、筛选、排除变化）"""
    old = {s["name"]: s for s in (prev or {}).get("subs") or [] if isinstance(s, dict) and s.get("name")}
    new = {s["name"]: s for s in d.get("subs") or [] if isinstance(s, dict) and s.get("name")}
    for n, s in old.items():
        if n not in new or new[n].get("url") != s.get("url"):
            drop_sub_cache(n)
    for n in new:
        if n not in old:
            drop_sub_cache(n)
    return [n for n, s in new.items() if n not in old or any(s.get(k) != old[n].get(k) for k in SUB_FETCH_KEYS)]


def sub_refetch(names):
    """重新下载 sub_caches_sync 返回的订阅；返回附加提示（失败原因）"""
    if not names:
        return ""
    _, bad = update_subs(names)
    return ("；订阅下载失败（稍后自动重试或在订阅页手动更新）：" + "；".join(bad)[:300]) if bad else ""


def removed_only_left(name, flt, exc, gone):
    """编辑订阅筛选/排除后，是否只剩「已从订阅删除」的节点。按面板订阅缓存判断；没有缓存时不判断"""
    if not gone:
        return False
    nodes = sub_cache(name).get("nodes") or []
    if not nodes:
        return False
    rf, re_ = (rx(flt) if flt else None), (rx(exc) if exc else None)
    if (flt and rf is None) or (exc and re_ is None):
        return False
    left = {str(p.get("name")) for p in nodes if isinstance(p, dict)
            and (not rf or rf.search(str(p.get("name")))) and not (re_ and re_.search(str(p.get("name"))))}
    return bool(left) and left <= set(gone)


# 备份 / 恢复设置认的键。旧版 data.json 里的 rulesets / tun / tproxy / proxy_mode / sniffer（mihomo / sing-box 时代，
# honk 用不到）不在其中：恢复旧备份时这些键被忽略，不校验也不报 400
RESTORE_KEYS = ("mode", "subs", "rules", "bypass", "tests", "sub_interval", "region_groups",
                "nodes", "ipv6", "watchdog", "tg_token", "tg_chat", "log_limit", "adblock", "dns",
                "devices", "schedule", "groups_cfg", "custom_groups", "gh_proxy", "gh_mode", "honk")


def renames_note(renames):
    """「；已自动改名：A → A_2、B → B_2」，没有改名时为空"""
    return ("；已自动改名：" + "、".join(f"{a} → {b}" for a, b in renames)) if renames else ""


def probe_data(d):
    """保存前完整生成一次 honk 配置：会抛异常的数据不让写进 data.json。返回错误提示或 None"""
    try:
        from .honk import build_honk
        build_honk(d)
        honk_groups(d)
        dns_cfg(d)
        for n in d.get("nodes") or []:
            n["proxy"]["name"], n["proxy"]["type"], n["proxy"]["server"], n["proxy"]["port"]
    except Exception as e:
        log_err("保存前检查配置", e)
        return f"数据格式不正确，未保存：{type(e).__name__}: {e}"[:300]
    return None
'''
_SRC['shunt.webapi_nodes'] = '''"""HTTP 接口：节点 / 策略组 / 连接 / 实时数据 / 设备（类 H 的一部分，由 webapi.H 继承）"""
import copy, re, time

from . import stats
from .base import GROUP_TYPES, G_AUTO, G_MANUAL, G_OTHER, G_SEL, G_STREAM, GROUPS_CFG_DEAD, PRIMARY_REGIONS, REGIONS, test_url
from .data import _data_key, auto_name, config_version, lb_names, load, update
from .links import add_links
from .groups import all_node_names, builtin_member_names, clean_custom_group, clean_keywords, gcfg, honk_groups, kw_match, provider_nodes, provider_rev, region_plan, rx
from .core import conns_snapshot, last_warnings, refresh_regions, reload_core
from .latency import RETEST, proxies_merged, px_slim
from .stats import arp_table
from .ruletest import is_ip
from .live import LIVE, memory_once, panel_mem
from .lbtopo import lb_topo_now
from .devices import device_map, read_leases
from .update_guard import rename_policy
from .webapi_base import api_route, validate_groups

_GROUPS_CACHE = {}  # {"v": ((config_version, provider_rev), payload)}


class NodesAPI:
    """路由处理方法：@api_route 在类定义时登记到 ROUTES，方法里的 self 是 webapi.H 的实例"""

    def groups_info(self):
        # 数据版本缓存（v10.2.9）：配置保存自增 config_version、订阅节点名单变化推进
        # provider_rev，两者都没变时直接返回上次组装结果，不再每次全量组装（22.6ms→约 2ms）
        provider_nodes()
        key = (config_version(), provider_rev(), _data_key())  # 外部改 data.json 也失效
        hit = _GROUPS_CACHE.get("v")
        if hit is not None and hit[0] == key:
            return self.send(200, hit[1])
        payload = self._groups_payload()
        _GROUPS_CACHE["v"] = (key, payload)
        return self.send(200, payload)

    def _groups_payload(self):
        d = load()
        names = all_node_names(d)
        plan = region_plan(d, names, [s["name"] for s in d.get("subs") or []])
        gnames, meta = honk_groups(d)
        regions = [{"name": r[0], "total": r[4], "manual": len(r[3]), "unknown": r[5],
                    "groups": [g for g in gnames if g in [auto_name(r[0])] + lb_names(r[0])]} for r in plan]
        from .honk import HONK_POLICIES, HONK_SERVICE_GROUPS, honk_cfg
        hc = honk_cfg(d)
        gp, gn = hc["group_policies"], hc["group_nodes"]
        members = builtin_member_names(d, names)  # 真实成员（media/ai/地区/scope 范围），以前一律报全部节点数
        def _eff(tag, pol):
            # google/youtube/ai_service 选 loadbalance 生成时降级 urltest（轮询换 IP 会断下载/AI 风控）：
            # policy 保留用户保存值，effective_policy 报真实生效，downgraded 标明降级，不假显示轮询
            down = pol == "loadbalance" and tag in ("google", "youtube", "ai_service")
            return ("urltest" if down else pol), down
        builtin = [{"tag": "proxy", "name": G_SEL, "policy": hc["proxy_policy"], "scope": hc["proxy_scope"],
                    "node": hc["proxy_node"], "members": len(members["proxy"])},
                   {"tag": "auto", "name": G_AUTO, "policy": gp.get("auto", "urltest"),
                    "node": gn.get("auto", ""), "members": len(members["auto"])},
                   {"tag": "manual", "name": G_MANUAL, "policy": "selector",  # 手动选择恒 selector（v10.2.4）
                    "node": gn.get("manual", ""), "members": len(members["manual"])}]
        for tag, name, kind, desc in HONK_SERVICE_GROUPS:
            pol = gp.get(tag) or (gp.get("streaming") if tag in ("youtube", "netflix") else None) or "urltest"
            eff, down = _eff(tag, pol)
            builtin.append({"tag": tag, "name": name, "policy": pol, "effective_policy": eff,
                            "downgraded": down, "node": gn.get(tag, ""),
                            "members": len(members.get(tag, names)), "desc": desc, "service": True})
        # 🎬 其他流媒体独立入口：以前只有 youtube/netflix 能改，streaming 组在界面上无处可调
        _spol = gp.get("streaming", "urltest")
        builtin.append({"tag": "streaming", "name": G_STREAM, "policy": _spol, "effective_policy": _spol,
                        "downgraded": False, "node": gn.get("streaming", ""),
                        "members": len(members["streaming"]),
                        "desc": "Disney / Spotify / Bahamut 等其他流媒体", "service": True})
        from .honk import honk_region_code
        for r in regions:  # 地区竞技组也可切策略 / 固定节点（以前生成配置认 group_policies 里的地区键，接口却拒绝，界面只能看不能改）
            code = honk_region_code(r["name"])
            builtin.append({"tag": code, "name": auto_name(r["name"]), "policy": gp.get(code, "urltest") if code else "urltest",
                            "node": gn.get(code, "") if code else "",
                            "members": len(members.get(code, [])) if code else r["total"]})
        for _b in builtin:
            _b["exit"] = hc["group_exits"].get(_b["tag"], "")
        # interval/tolerance 以 honk.check_interval/tolerance 为准（保存时两处同步），url 即统一测速地址
        cfg = dict(gcfg(d), tolerance=hc["tolerance"], interval=hc["check_interval"],
                   test_url=test_url(d))
        gwarn = []
        if members.get("_scope_invalid"):  # 存量 scope 无法识别：明示，不静默按全部节点显示/生成
            gwarn.append(f"节点范围「{hc['proxy_scope']}」无法识别，已按空范围处理；请重新选择范围或清空")
        _fixed = [hc["proxy_node"]] + list(hc["group_nodes"].values())
        for _fn in dict.fromkeys(x for x in _fixed if x and names and x not in names):
            gwarn.append(f"固定节点「{_fn}」已不存在，切换该组策略时会自动清除，也可手动取消固定")
        return {"cfg": cfg, "warnings": gwarn, "region_groups": d["region_groups"], "custom": d["custom_groups"],
                               "regions": regions, "groups": gnames, "manual": names, "nodes": names,
                               "meta": meta, "core": "honk", "types": GROUP_TYPES,
                               "builtin": builtin, "honk_policies": list(HONK_POLICIES),
                               "proxy_policy": hc["proxy_policy"], "proxy_scope": hc["proxy_scope"], "proxy_node": hc["proxy_node"],
                               "group_policies": gp, "group_nodes": gn, "group_exits": hc["group_exits"],
                               "region_names": [r[0] for r in REGIONS], "primary": PRIMARY_REGIONS, "selector": gnames,
                               "test_url": test_url(d)}

    def save_proxy_policy(self, b):
        """🚀 节点选择 / 内置组策略切换：保存后重新生成 config.dae 并重载核心（校验失败自动撤销）。
        body: {policy, scope?, node?, clear?} 改 proxy；{tag, policy, node?, clear?} 改 auto/manual/服务组/streaming/地区组。
        scope 不传 = 保留现有范围（以前不传就被清成全部）；传空串才是明确清范围。
        降级/固定节点不生效等情况走 warnings 回显，不假成功"""
        from .honk import HONK_POLICIES, HONK_SERVICE_GROUPS, _HONK_REGION_CODES, honk_cfg
        pol = str(b.get("policy") or "")
        if pol not in HONK_POLICIES:
            return self.send(400, {"message": "策略只能是 selector / urltest / fallback / loadbalance / score"})
        tag = str(b.get("tag") or "proxy")
        if tag not in ("proxy", "auto", "manual", "streaming", "other") + tuple(t for t, _, _, _ in HONK_SERVICE_GROUPS) + tuple(_HONK_REGION_CODES):
            return self.send(400, {"message": "不支持切换策略的组：" + tag})
        warnings = []
        clear = bool(b.get("clear"))  # 取消固定节点（回到组内第一个 / 自动）
        exit_node = str(b["exit"]).strip()[:200] if "exit" in b and b["exit"] is not None else None  # 组 exit 落地节点名，空串=清除
        if exit_node:
            _d_exit = load()
            _names = all_node_names(_d_exit)
            if not _names:
                return self.send(400, {"message": "当前没有可用节点，exit 落地无法设置（先加节点/订阅）"})
            if exit_node not in _names:
                from .honk import honk_group_tags
                if exit_node in honk_group_tags(_d_exit) or exit_node in ("proxy", "auto", "manual", "streaming", "other"):
                    return self.send(400, {"message": f"exit 只能填节点名，不能填组名：{exit_node}"})
                return self.send(400, {"message": f"exit 落地节点不存在：{exit_node}"})
            _members_exit = builtin_member_names(_d_exit, _names)
            if tag in _members_exit and not _members_exit[tag]:
                return self.send(400, {"message": f"组 {tag} 当前没有成员（地区无节点或范围为空），exit 落地设置了也不会生成，已拒绝保存"})
            if str(b.get("node") or "").strip() == exit_node:
                return self.send(400, {"message": "exit 落地节点与固定节点相同（自指成环），请换一个落地节点或取消固定"})
            warnings.append("exit 落地已设置：该组选中节点后再经落地节点出去（链式两跳），UDP 需落地节点支持")
        node = str(b.get("node") or "")[:200]
        d0 = load()
        hc0 = honk_cfg(d0)
        if tag == "proxy":
            scope = str(b["scope"])[:60] if "scope" in b and b["scope"] is not None else hc0["proxy_scope"]
            # 🌐 其他 / 🌐 其他竞技 也是合法范围（以前漏了，其他竞技卡片点选必 400）
            valid_scopes = {"", "其他", "其他竞技", G_OTHER, auto_name(G_OTHER)} | {r[0] for r in REGIONS} | {auto_name(r[0]) for r in REGIONS}
            if scope not in valid_scopes:
                return self.send(400, {"message": f"节点范围无效：{scope}（应为地区名或空=全部）"})
        else:
            scope = hc0["proxy_scope"]
            if b.get("scope"):
                warnings.append("scope 只对 🚀 节点选择有效，本次已忽略")
        # 失效固定节点不卡死切换：clear 时忽略随附的旧 node；node 正是已存的失效固定
        # （前端回显旧值）时按清除处理；没传 node 时已存固定已失效也自动清，都给警告
        stored_fixed = hc0["proxy_node"] if tag == "proxy" else hc0["group_nodes"].get(tag, "")
        _names0 = all_node_names(d0)
        if clear and node:
            node = ""
        elif node and stored_fixed == node and _names0 and node not in _names0:
            warnings.append(f"固定节点「{node}」已不存在，已清除固定")
            node, clear = "", True
        elif not node and not clear and stored_fixed and _names0 and stored_fixed not in _names0:
            warnings.append(f"固定节点「{stored_fixed}」已不存在，已自动清除")
            clear = True
        # 固定节点校验：节点必须存在；区外固定以前静默失效（default 不在成员里被换成第一个）
        if node:
            names = all_node_names(d0)
            if names and node not in names:
                return self.send(400, {"message": f"固定节点不存在：{node}"})
            if pol != "selector":
                warnings.append("固定节点只在手动选择（selector）时生效；当前策略下节点由核心自动选，固定值已保存、切回手动时生效")
            else:
                members = builtin_member_names(d0, names)
                pool = members.get(tag, names)
                if tag == "proxy" and scope:
                    # proxy 范围成员按新 scope 算（builtin_member_names 用的是旧 scope）
                    tmp = dict(d0, honk=dict(d0.get("honk") or {}, proxy_scope=scope))
                    pool = builtin_member_names(tmp, names)["proxy"]
                if names and node not in pool:
                    if tag == "streaming" or tag in tuple(t for t, _, _, _ in HONK_SERVICE_GROUPS):
                        warnings.append(f"固定节点不在该组默认成员范围内，已补进成员保证生效：{node}")
                    else:
                        return self.send(400, {"message": f"固定节点「{node}」不在该组成员范围内，选了也不会生效；"
                                                          "请先扩大范围（清 scope / 换地区）或改选范围内节点"})
        eff_pol = pol
        if tag == "manual" and pol != "selector":
            # 手动选择恒 selector：存量/前端传 urltest 时纠正并明示，不再生成 urltest 的 manual 组（v10.2.4）
            warnings.append("手动选择固定为手动选节点（selector），已忽略传入的策略")
            pol = eff_pol = "selector"
        if pol == "loadbalance" and tag in ("google", "youtube", "ai_service"):
            eff_pol = "urltest"
            warnings.append("该组选负载均衡会降级为最低延迟（urltest）：honk 只有逐连接轮询、没有粘性会话，"
                            "换出口 IP 会让下载卡住 / AI 风控；保存值保留，实际按最低延迟生成")

        def fn(d):
            h = d.setdefault("honk", {})
            if not isinstance(h, dict):
                h = d["honk"] = {}
            if tag == "proxy":
                h["proxy_policy"], h["proxy_scope"] = pol, scope
                if node:
                    h["proxy_node"] = node
                elif clear:
                    h.pop("proxy_node", None)
            else:
                gps = h.get("group_policies") if isinstance(h.get("group_policies"), dict) else {}
                gps[tag] = pol
                h["group_policies"] = gps
                gns = h.get("group_nodes") if isinstance(h.get("group_nodes"), dict) else {}
                if node:
                    gns[tag] = node
                elif clear:
                    gns.pop(tag, None)
                h["group_nodes"] = gns
            if exit_node is not None:
                ges = h.get("group_exits") if isinstance(h.get("group_exits"), dict) else {}
                if exit_node:
                    ges[tag] = exit_node
                else:
                    ges.pop(tag, None)
                h["group_exits"] = ges
        prev = update(fn)
        ok, msg = reload_core(prev)
        label = {"selector": "手动选择", "urltest": "最低延迟", "fallback": "故障转移",
                 "loadbalance": "负载均衡（逐连接轮询）", "score": "智能评分"}[eff_pol]
        if ok:
            try:
                from .latency import score_quota_warnings
                warnings += [w for w in score_quota_warnings() if w not in warnings]
            except Exception:
                pass
            warnings += [w for w in last_warnings()
                         if any(k in w for k in ("负载均衡", "固定", "exit", "代理链", "智能评分", "beta.8", "空闲暂停"))
                         and w not in warnings]
        return self.send(200 if ok else 500,
                         {"message": f"策略已切换为{label}" + (f"（{scope}）" if tag == "proxy" and scope else "") if ok else msg,
                          "warnings": warnings, "policy": pol, "effective_policy": eff_pol,
                          "downgraded": eff_pol != pol, "scope": scope if tag == "proxy" else hc0["proxy_scope"]})

    def save_groups_cfg(self, b):
        gc = gcfg(load())
        warnings = []
        dead = [k for k in GROUPS_CFG_DEAD if k in b]
        if dead:  # 旧前端还传 lb/rr/auto/lazy/type：明确告知无作用，不假装保存生效
            warnings.append("以下旧设置在 honk 版已无作用，已忽略：" + "、".join(dead))
        for k in ("extra", "other"):
            if k in b:
                gc[k] = bool(b[k])
        try:
            if "interval" in b:
                gc["interval"] = int(b["interval"])
            if "tolerance" in b:
                gc["tolerance"] = int(b["tolerance"])
        except (TypeError, ValueError):
            return self.send(400, {"message": "测速间隔 / 容差必须是数字"})
        if not 30 <= gc["interval"] <= 3600:
            return self.send(400, {"message": "测速间隔应在 30–3600 秒之间（honk 健康检查间隔，0 不能关闭）"})
        if not 0 <= gc["tolerance"] <= 1000:
            return self.send(400, {"message": "容差应在 0–1000 ms 之间"})
        if "url" in b:
            u = str(b["url"]).strip()
            if not re.match(r"^https?://\\S+$", u):
                return self.send(400, {"message": "测速地址必须是 http(s) 链接"})
            gc["url"] = u

        def fn(d):
            d["groups_cfg"] = gc
            if "region_groups" in b:
                d["region_groups"] = bool(b["region_groups"])
            # interval/tolerance 真正生效处是 honk.check_interval/tolerance：两处同步写，
            # 以前只写 groups_cfg，改了间隔不生效（容差之前已同步，间隔这次补上）
            h = d.get("honk") if isinstance(d.get("honk"), dict) else {}
            if "interval" in b:
                h["check_interval"] = gc["interval"]
                d["ci_manual"] = True  # 显式设的间隔（含手动 60）：600 迁移不再覆盖
            if "tolerance" in b:
                h["tolerance"] = gc["tolerance"]
            d["honk"] = h
        test = load()
        fn(test)
        errs = validate_groups(test)
        if errs:
            return self.send(400, {"message": "；".join(errs[:3])})
        prev = update(fn)
        ok, msg = reload_core(prev)
        return self.send(200 if ok else 500, {"message": "策略组设置已生效" if ok else msg,
                                              "warnings": warnings, "test_url": gc["url"]})

    def save_custom_group(self, b):
        try:
            g = clean_custom_group(b)
        except ValueError as e:
            return self.send(400, {"message": str(e)})
        orig = str(b.get("orig") or "").strip()
        cur = load()
        if orig and not any(x["name"] == orig for x in cur["custom_groups"]):
            return self.send(404, {"message": f"策略组不存在：{orig}"})
        if g["name"] != orig and any(x["name"] == g["name"] for x in cur["custom_groups"]):
            return self.send(400, {"message": f"已存在同名策略组：{g['name']}"})
        info = {"refs": 0}

        def fn(d):
            if orig:
                d["custom_groups"] = [g if x["name"] == orig else x for x in d["custom_groups"]]
                if g["name"] != orig:
                    info["refs"] = rename_policy(d, orig, g["name"])
            else:
                d["custom_groups"].append(g)
        test = copy.deepcopy(cur)
        fn(test)
        errs = validate_groups(test)
        if errs:
            return self.send(400, {"message": "；".join(errs[:3])})
        prev = update(fn)
        ok, msg = reload_core(prev)
        if not ok:
            return self.send(500, {"message": msg})
        extra = f"，已同步更新 {info['refs']} 处引用" if info["refs"] else ""
        warnings = []
        if g.get("interval"):
            warnings.append("自定义组单独测速间隔在 honk 版不生效（全组共用核心健康检查间隔），已保存但按全局间隔测速")
        if not g.get("expose", True):
            warnings.append("该组已设为不加入分流组候选：场景/服务集出口下拉里不再出现（已引用它的出口保持不变）")
        warnings += [w for w in last_warnings() if g["name"] in w and w not in warnings]
        return self.send(200, {"message": ("已保存策略组 " if orig else "已创建策略组 ") + g["name"] + extra,
                               "warnings": warnings})

    def delete_custom_group(self, b):
        name = str(b.get("name") or "")
        cur = load()
        if not any(x["name"] == name for x in cur["custom_groups"]):
            return self.send(404, {"message": f"策略组不存在：{name}"})
        users = [x["name"] for x in cur["custom_groups"] if name in x.get("proxies", [])]
        if users and not b.get("force"):
            return self.send(409, {"message": f"「{name}」被其他策略组引用：{'、'.join(users)}。确认删除会同时从这些组中移除它", "users": users})
        info = {"refs": 0}

        def fn(d):
            d["custom_groups"] = [x for x in d["custom_groups"] if x["name"] != name]
            info["refs"] = rename_policy(d, name, G_SEL)
        prev = update(fn)
        ok, msg = reload_core(prev)
        if not ok:
            return self.send(500, {"message": msg})
        extra = f"，{info['refs']} 处引用已改为「{G_SEL}」" if info["refs"] else ""
        return self.send(200, {"message": f"已删除 {name}{extra}"})

    @api_route("/api/groups", "GET")
    def api_groups_get(self, m, p, b, q):
        return self.groups_info()

    @api_route("/api/proxy-policy", "POST")
    def api_proxy_policy_post(self, m, p, b, q):
        return self.save_proxy_policy(b)

    @api_route("/api/groups/cfg", "PUT")
    def api_groups_cfg_put(self, m, p, b, q):
        return self.save_groups_cfg(b)

    @api_route("/api/groups", "POST")
    def api_groups_post(self, m, p, b, q):
        return self.save_custom_group(b)

    @api_route("/api/groups", "DELETE")
    def api_groups_delete(self, m, p, b, q):
        return self.delete_custom_group(b)

    @api_route("/api/groups/preview", "POST")
    def api_groups_preview_post(self, m, p, b, q):
        flt = str(b.get("filter") or "").strip()
        try:
            keywords = clean_keywords(b.get("keywords"))
        except ValueError as e:
            return self.send(400, {"message": str(e)})
        kw_mode = b.get("kw_mode") or "any"
        if kw_mode not in ("any", "all"):
            return self.send(400, {"message": "动态组关键词匹配方式只能是 any / all"})
        if not flt and not keywords:
            return self.send(200, {"matched": [], "total": 0})
        r = rx(flt) if flt else None
        if flt and r is None:
            return self.send(400, {"message": "正则无效"})
        d = load()
        manual = [n["proxy"]["name"] for n in d["nodes"]]
        allnodes = all_node_names(d) if b.get("subs", True) else manual
        hit = [n for n in allnodes
               if (r is None or r.search(n)) and (not keywords or kw_match(n, keywords, kw_mode))]
        return self.send(200, {"matched": hit[:200], "total": len(hit), "of": len(allnodes)})

    @api_route("/api/groups/refresh", "POST")
    def api_groups_refresh_post(self, m, p, b, q):
        ok, msg = refresh_regions()
        if not ok and msg == "核心未运行":  # 与其他「核心未运行」一样返回 502
            return self.send(502, {"message": msg})
        return self.reply(ok, msg)

    @api_route("/api/direct_delay", "GET")
    def api_direct_delay_get(self, m, p, b, q):
        """直连国内延迟：DIRECT 是国内直连，单独测百度"""
        from .sysopt import direct_rtt
        return self.send(200, {"ms": direct_rtt()})

    @api_route("/api/px", "GET")
    def api_px_get(self, m, p, b, q):
        px = proxies_merged()
        if px is None:
            return self.send(502, {"message": "核心未运行或无法连接"})
        return self.send(200, {"proxies": px_slim(px), "retesting": RETEST["pending"],
                               "test_url": test_url(load())})  # 面板测速统一用这个地址（节点带 _d/_dt/_dage/_dstale）

    @api_route("/api/lbtopo", "GET")
    def api_lbtopo_get(self, m, p, b, q):
        r = lb_topo_now()
        if r is None:
            return self.send(502, {"message": "核心未运行或无法连接"})
        return self.send(200, r)

    @api_route("/api/nodes", "POST")
    def api_nodes_post(self, m, p, b, q):
        d = load()
        added, errs = add_links(str(b.get("links") or ""), d["nodes"], d)
        if not added:
            return self.send(400, {"message": "没有可导入的节点" + ("：\\n" + "\\n".join(errs) if errs else "")})
        prev = update(lambda d: d["nodes"].extend(added))
        ok, msg = reload_core(prev)
        msg = (f"已导入 {len(added)} 个节点" if ok else msg) + ("；忽略：" + "；".join(errs) if errs else "")
        return self.reply(ok, msg)

    @api_route("/api/nodes", "DELETE")
    def api_nodes_delete(self, m, p, b, q):
        # names 必须是文本列表：以前传成字符串会被拆成单个字符、传成数字 / 对象直接 500
        b = b if isinstance(b, dict) else {}
        names = b.get("names") if "names" in b else [b.get("name")]
        if not isinstance(names, list) or not names or not all(isinstance(x, str) and x for x in names):
            return self.send(400, {"message": "names 必须是节点名称列表"})
        names = set(names)
        prev = update(lambda d: d.update(nodes=[n for n in d["nodes"] if n["proxy"]["name"] not in names]))
        return self.reply(*reload_core(prev))

    @api_route("/api/conns", "GET")
    def api_conns_get(self, m, p, b, q):
        # 精简后的连接列表：只保留前端用到的字段（/connections 走 2 秒共享快照）
        c = conns_snapshot(timeout=5)
        if c is None:
            return self.send(502, {"message": "核心未运行或无法连接"})
        keep = ("sourceIP", "host", "sniffHost", "destinationIP", "destinationPort", "network")
        out = [{"id": x.get("id"), "start": x.get("start"), "upload": x.get("upload", 0), "download": x.get("download", 0),
                "rule": x.get("rule"), "rulePayload": x.get("rulePayload"), "chains": x.get("chains"),
                "metadata": {k: (x.get("metadata") or {}).get(k) for k in keep}} for x in c.get("connections") or []]
        return self.send(200, {"connections": out})

    @api_route("/api/conns/stats", "GET")
    def api_conns_stats_get(self, m, p, b, q):
        """概览只要两个数字：连接数和来源设备数，不必把整份连接列表（几十到几百 KB）传给前端"""
        c = conns_snapshot(timeout=5)
        if c is None:
            return self.send(502, {"message": "核心未运行或无法连接"})
        conns = c.get("connections") or []
        devs = {(x.get("metadata") or {}).get("sourceIP") for x in conns}
        devs.discard(None)
        devs.discard("")
        return self.send(200, {"count": len(conns), "devices": len(devs), "by": conn_segments(conns)})

    @api_route("/api/live", "GET")
    def api_live_get(self, m, p, b, q):
        out = dict(LIVE)
        if time.time() - out["t"] > 5:  # 后台 /traffic 流未就绪（核心刚启动或已停止）时退回连接快照
            c = conns_snapshot(timeout=3)
            out.update(up=0, down=0, upTotal=(c or {}).get("uploadTotal", 0), downTotal=(c or {}).get("downloadTotal", 0))
            out["stale"] = True
        elif out.pop("_nototal", False):  # honk：累计流量只在有人看时从连接快照取（与流量统计共用 2 秒快照）
            c = conns_snapshot(timeout=3) or {}
            out.update(upTotal=int(c.get("uploadTotal") or 0), downTotal=int(c.get("downloadTotal") or 0))
        out.pop("_nototal", None)
        if stats.STATS:  # 顶栏显示当天累计（stats.json 持久化，核心重启 / 面板重启不清零，0 点换日）
            out["upTotal"], out["downTotal"] = stats.STATS.today()
        if not out["inuse"]:
            out.update(memory_once())
        out["panel_mem"] = panel_mem()
        out["running"] = time.time() - LIVE["t"] < 5 or bool(out.get("inuse"))
        return self.send(200, out)

    @api_route("/api/devices", "GET")
    def api_devices_get(self, m, p, b, q):
        ips = set(arp_table()) | set(read_leases())
        if stats.STATS:  # 统计里的设备：只有本月的日子留明细（stats.compact_days），且每天有上限
            with stats.STATS.lock:
                for b2 in stats.STATS.data["days"].values():
                    ips |= set(b2.get("dev") or {})
            ips.discard(stats.OTHER)
        c = conns_snapshot(timeout=5) or {}  # 与连接页 / 统计共用 2 秒快照，不再单独全量抓取
        ips |= {(x.get("metadata") or {}).get("sourceIP") for x in c.get("connections") or []}
        return self.send(200, {"map": device_map(sorted(i for i in ips if i)), "custom": load()["devices"]})

    @api_route("/api/devices", "PUT")
    def api_devices_put(self, m, p, b, q):
        devs, devs_in = {}, b.get("devices") or {}
        if not isinstance(devs_in, dict):
            return self.send(400, {"message": "devices 必须是对象"})
        for k, v in devs_in.items():
            k, v = str(k).strip().lower().replace("-", ":"), str(v).strip()[:40]
            if k and v and (is_ip(k) or re.fullmatch(r"([0-9a-f]{2}:){5}[0-9a-f]{2}", k)):
                devs[k] = v
        update(lambda d: d.update(devices=devs))
        return self.send(200, {"message": f"已保存 {len(devs)} 个设备备注"})

    @api_route("/api/ipinfo", "GET")
    def api_ipinfo_get(self, m, p, b, q):
        from .ipinfo import get_ipinfo
        return self.send(200, get_ipinfo())


def conn_segments(conns, top=4):
    """活动连接按出站分段（概览环形图）：连接 chains 第一个是实际拨号的节点、最后一个是规则命中的分流组
    （honk Clash 兼容 /connections，已翻译成面板组名）。节点是 DIRECT / REJECT 的归「直连」「拦截」，
    其余按分流组计；前 top 个组单列，剩下合成「其他」。返回 [[名称, 数量], ...]，按数量从多到少"""
    cnt = {}
    for x in conns:
        ch = [c for c in (x.get("chains") or []) if isinstance(c, str) and c]
        leaf = ch[0] if ch else ""
        key = "直连" if leaf in ("DIRECT", "direct") else "拦截" if leaf in ("REJECT", "block") else (ch[-1] if ch else "其他")
        cnt[key] = cnt.get(key, 0) + 1
    other = cnt.pop("其他", 0)
    rows = sorted(cnt.items(), key=lambda kv: -kv[1])
    other += sum(v for _, v in rows[top:])
    rows = rows[:top] + ([("其他", other)] if other else [])
    return [[k, v] for k, v in rows]
'''
_SRC['shunt.webapi_subs'] = '''"""HTTP 接口：订阅增删、更新、订阅节点移除 / 恢复（类 H 的一部分，由 webapi.H 继承）"""
import re
from contextlib import contextmanager

from .base import DEFAULT_EXCLUDE
from .data import load, update
from .groups import NODE_LIST_MAX, node_name_ok, sub_orig_nodes, sub_removed
from .core import refresh_regions, reload_core
from .subs import drop_sub_cache, update_subs
from . import schedule as SCH
from .validate import sub_name_clash
from .webapi_base import api_route, mask_url, unmask, parse_node_items, sub_nodes_view, removed_only_left


@contextmanager
def _sub_mutation_lock():
    """订阅保存/删除/节点增删与定时更新共用 SUB_LOCK（RLock，update_subs/drop_sub_cache 嵌套安全）：
    以前保存/删除不持锁就 reload，与定时更新竞态时旧 URL 节点可能被当新结果、重载互相覆盖。
    等锁超时 yield False，调用方回 409 不硬闯"""
    got = SCH.SUB_LOCK.acquire(timeout=SCH.SUB_MANUAL_WAIT)
    try:
        yield got
    finally:
        if got:
            SCH.SUB_LOCK.release()


def _subs_update(self, names):
    """更新订阅并核对地区分组（持 schedule.SUB_LOCK 调用）"""
    okl, bad = update_subs(names)
    ok2, msg2 = refresh_regions()
    msg = ("已更新：" + "；".join(okl) if not bad else "更新失败：" + "；".join(bad)) + ("；" + msg2 if msg2 and "无变化" not in msg2 else "")
    return self.reply(not bad, msg)


class SubsAPI:
    """路由处理方法：@api_route 在类定义时登记到 ROUTES，方法里的 self 是 webapi.H 的实例"""

    @api_route("/api/subs/update", "POST")
    def api_subs_update_post(self, m, p, b, q):
        name = b.get("name") or ""
        if not isinstance(name, str):
            return self.send(400, {"message": "name 必须是订阅名称"})
        allsubs = [s["name"] for s in load()["subs"]]
        if name and name not in allsubs:  # 订阅已被删除（另一个页面 / 定时任务）：以前照样去更新，报一串看不懂的核心错误
            return self.send(404, {"message": f"订阅不存在：{name}"})
        names = allsubs if not name else [name]
        # 与「定时更新订阅」「订阅自动更新」共用一把锁：正在定时 / 自动更新时先等它完成，不并发拉取同一批订阅、各重载一次核心
        if not SCH.SUB_LOCK.acquire(timeout=SCH.SUB_MANUAL_WAIT):
            return self.send(409, {"message": f"订阅正在{SCH.SUB_BUSY['what'] or '更新'}，请稍后再试"})
        prev_what = SCH.SUB_BUSY["what"]
        try:
            SCH.SUB_BUSY["what"] = "手动更新"
            return _subs_update(self, names)
        finally:
            SCH.SUB_BUSY["what"] = prev_what
            SCH.SUB_LOCK.release()

    @api_route("/api/subs", "POST")
    def api_subs_post(self, m, p, b, q):
        with _sub_mutation_lock() as got:
            if not got:
                return self.send(409, {"message": f"订阅正在{SCH.SUB_BUSY['what'] or '更新'}，请稍后再试"})
            return self._api_subs_post_locked(b)

    def _api_subs_post_locked(self, b):
        name, url = str(b.get("name") or "").strip(), str(b.get("url") or "").strip()
        cur = next((s for s in load()["subs"] if isinstance(s, dict) and s.get("name") == name), None)
        if cur:  # 编辑订阅时表单里是打码后的 URL：没改就沿用原链接
            url = unmask(url, cur.get("url"), mask_url)
        if not name or not url.startswith("http"):
            return self.send(400, {"message": "名称或订阅链接无效"})
        other = sub_name_clash(name, [s.get("name") for s in load()["subs"] if isinstance(s, dict) and s.get("name")])
        if other:  # 「机场 A」和「机场_A」会共用同一个缓存文件，互相覆盖
            return self.send(400, {"message": f"与已有订阅「{other}」只差符号，会共用同一个缓存文件，请改个名字"})
        flt, exc = str(b.get("filter") or "").strip(), str(b["exclude"] if "exclude" in b else DEFAULT_EXCLUDE).strip()
        for pat in (flt, exc):
            try:
                re.compile(pat)
            except re.error as e:
                return self.send(400, {"message": f"正则表达式无效：{pat}（{e}）"})
        if (cur and cur.get("url") == url
                and (flt, exc) != (cur.get("filter") or "", cur.get("exclude", DEFAULT_EXCLUDE) or "")
                and removed_only_left(name, flt, exc, sub_removed(cur))):
            return self.send(400, {"message": f"按新的筛选 / 排除规则，订阅「{name}」只剩已从订阅删除的节点，订阅里一个节点都没有；"
                                              "请先在节点页恢复需要的节点，或调整筛选规则"})
        def save_sub(d):
            old = next((s for s in d["subs"] if s["name"] == name), None)
            new = {"name": name, "url": url, "filter": flt, "exclude": exc}
            if old and old.get("panel") and old.get("url") == url:  # 面板绑定的订阅：没换链接时保留登录信息
                new["panel"] = old["panel"]
            if old and sub_removed(old):  # 编辑订阅时保留「从订阅删除」的节点名单
                new["removed"] = sub_removed(old)
            # 编辑时留在原位置：订阅顺序一变，不同订阅的同名节点去重后缀（「HK (2)」）会互换
            if old:
                d["subs"] = [new if s["name"] == name else s for s in d["subs"]]
            else:
                d["subs"].append(new)
        prev = update(save_sub)
        return self._sub_saved(prev, name, cur, url)

    def _sub_saved(self, prev, name, cur, url):
        """订阅已写入 data.json 后的流程：清旧缓存 → 下载 / 重载核心。api_subs_post 与面板账号登录共用"""
        if not cur or cur.get("url") != url:  # 新订阅 / 换了链接：旧缓存不能再用
            drop_sub_cache(name)
        okl, bad = update_subs([name])  # 先由面板下载节点，再生成 honk 配置
        ok, msg = reload_core(prev)
        if ok and bad:
            ok, msg = False, "订阅已保存，但下载失败：" + "；".join(bad)
        return self.reply(ok, msg if not ok else "已添加：" + "；".join(okl))

    @api_route("/api/subs/panel-login", "POST")
    def api_subs_panel_login(self, m, p, b, q):
        """Xboard / V2Board 面板账号登录：登录 → 拿订阅地址 → 按现有订阅结构创建 / 更新订阅 → 走现有流程拉节点。
        密码只用来登录，不存储、不记日志；只存 token"""
        from .panellogin import panel_login
        name = str(b.get("name") or "").strip()
        host = str(b.get("host") or "").strip()
        email = str(b.get("email") or "").strip()
        password = b.get("password") if isinstance(b.get("password"), str) else ""
        if not name or not host or not email or not password:
            return self.send(400, {"message": "请填写名称、面板地址、邮箱和密码"})
        other = sub_name_clash(name, [s.get("name") for s in load()["subs"] if isinstance(s, dict) and s.get("name")])
        if other:  # 「机场 A」和「机场_A」会共用同一个缓存文件，互相覆盖
            return self.send(400, {"message": f"与已有订阅「{other}」只差符号，会共用同一个缓存文件，请改个名字"})
        cur = next((s for s in load()["subs"] if isinstance(s, dict) and s.get("name") == name), None)
        try:
            url, panel = panel_login(host, email, password)
        except (ValueError, IOError) as e:
            return self.send(400, {"message": str(e)[:150]})

        def save_sub(d):
            old = next((s for s in d["subs"] if s["name"] == name), None)
            new = {"name": name, "url": url, "filter": "", "exclude": DEFAULT_EXCLUDE, "panel": panel}
            if old and sub_removed(old):  # 重新登录时保留「从订阅删除」的节点名单
                new["removed"] = sub_removed(old)
            # 编辑时留在原位置：订阅顺序一变，同名节点去重后缀会互换
            if old:
                d["subs"] = [new if s["name"] == name else s for s in d["subs"]]
            else:
                d["subs"].append(new)
        with _sub_mutation_lock() as got:  # 登录请求在锁外，保存 + 下载 + reload 在锁内
            if not got:
                return self.send(409, {"message": f"订阅正在{SCH.SUB_BUSY['what'] or '更新'}，请稍后再试"})
            prev = update(save_sub)
            return self._sub_saved(prev, name, cur, url)

    @api_route("/api/subs", "DELETE")
    def api_subs_delete(self, m, p, b, q):
        with _sub_mutation_lock() as got:  # 删除 + reload 全程持锁，与定时更新串行
            if not got:
                return self.send(409, {"message": f"订阅正在{SCH.SUB_BUSY['what'] or '更新'}，请稍后再试"})
            prev = update(lambda d: d.update(subs=[s for s in d["subs"] if s["name"] != b.get("name")]))
            ok, msg = reload_core(prev)
            if ok and isinstance(b.get("name"), str) and b["name"] and not any(s["name"] == b["name"] for s in load()["subs"]):
                drop_sub_cache(b["name"])  # 以后用同名重新添加（换了链接）时不会先加载这份旧节点
            return self.reply(ok, msg)

    @api_route("/api/subs/nodes", "GET")
    def api_subs_nodes_get(self, m, p, b, q):
        """订阅节点清单（节点页「从订阅删除」、策略组编辑器勾选订阅节点用）：
        每个节点给出显示名（去重改名后的名字）与原名（存进 data.json 的就是原名），以及引用它的自定义组"""
        return self.send(200, sub_nodes_view(load()))

    @api_route("/api/subs/nodes/remove", "POST")
    def api_subs_nodes_remove(self, m, p, b, q):
        items, err = parse_node_items(b)
        if err:
            return self.send(400, {"message": err})
        subs = {s["name"]: s for s in load()["subs"]}
        miss = sorted({x[0] for x in items if x[0] not in subs})
        if miss:
            return self.send(404, {"message": "订阅不存在：" + "、".join(miss[:3])})
        for sname in {x[0] for x in items}:
            if len(set(sub_removed(subs[sname])) | {n for s2, n in items if s2 == sname}) > NODE_LIST_MAX:
                return self.send(400, {"message": f"订阅「{sname}」删除的节点过多（最多 {NODE_LIST_MAX} 个）"})
        # 不能把一个订阅的节点全部删掉（订阅会一个节点都没有）；不要这个订阅应直接删除订阅
        left = sub_orig_nodes(load())
        for sname in {x[0] for x in items}:
            if left.get(sname) and left[sname] <= {n for s2, n in items if s2 == sname}:
                return self.send(400, {"message": f"不能删除订阅「{sname}」的全部节点（至少保留一个）；不需要这个订阅可以在「订阅」页直接删除"})
        info = {"n": 0}

        def fn(d):
            for s in d["subs"]:
                add = [n for s2, n in items if s2 == s["name"]]
                if not add:
                    continue
                cur = sub_removed(s)
                new = [n for n in add if n not in cur]
                info["n"] += len(new)
                s["removed"] = cur + new
        return self.sub_nodes_apply(fn, info, lambda n: f"已从订阅删除 {n} 个节点")

    @api_route("/api/subs/nodes/restore", "POST")
    def api_subs_nodes_restore(self, m, p, b, q):
        sname = b.get("sub")
        if not isinstance(sname, str) or not sname:
            return self.send(400, {"message": "缺少订阅名"})
        if not any(s["name"] == sname for s in load()["subs"]):
            return self.send(404, {"message": f"订阅不存在：{sname}"})
        allx = bool(b.get("all"))
        names = b.get("names")
        if not allx:
            if not isinstance(names, list) or not names or len(names) > NODE_LIST_MAX or not all(node_name_ok(x) for x in names):
                return self.send(400, {"message": "请选择要恢复的节点"})
            names = set(names)
        info = {"n": 0}

        def fn(d):
            for s in d["subs"]:
                if s["name"] != sname:
                    continue
                cur = sub_removed(s)
                keep = [] if allx else [n for n in cur if n not in names]
                info["n"] = len(cur) - len(keep)
                if keep:
                    s["removed"] = keep
                else:
                    s.pop("removed", None)
        return self.sub_nodes_apply(fn, info, lambda n: f"已恢复 {n} 个节点")

    def sub_nodes_apply(self, fn, info, done):
        """删除 / 恢复订阅节点：持 SUB_LOCK 改 data.json → 重载核心（失败回滚；手动停止时只写配置）"""
        with _sub_mutation_lock() as got:
            if not got:
                return self.send(409, {"message": f"订阅正在{SCH.SUB_BUSY['what'] or '更新'}，请稍后再试"})
            return self._sub_nodes_apply_locked(fn, info, done)

    def _sub_nodes_apply_locked(self, fn, info, done):
        prev = update(fn)
        if not info["n"]:
            return self.send(200, {"message": done(0)})
        ok, msg = reload_core(prev)
        return self.reply(ok, done(info["n"]) + ("；" + msg if "手动停止" in msg else "") if ok else msg)
'''
_SRC['shunt.webapi_rules'] = '''"""HTTP 接口：规则、规则模式、规则测试、广告拦截、DNS、域名历史 / 查询（类 H 的一部分，由 webapi.H 继承）"""
import copy, os, threading, time
from urllib.parse import parse_qs

from . import adblock
from .base import AB_DIR, AB_PRESETS, AB_SEED, DNS_DEFAULT, DNS_LISTS, G_SEL
from .data import HISTORY_FILE, HISTORY_SKIP, load, migrate_names, read_json, update
from .ruleutil import AB_SCOPES, complete_rule, norm_rule
from .dnsutil import bad_rule_policies, dns_cfg, dns_warnings, rule_policy_names, validate_dns, validate_rules
from .core import core_mode, last_warnings, reload_core
from .corehttp import core
from .ruletest import clean_target, route_verify, rule_test
from .adblock import AB_CACHE, AB_STATE, ab_check, ab_compose, ab_effective, ab_list_state, ab_meta, adblock_update, list_id, parse_filter
from .dnsleak import antileak_dns, dns_route, leak_check
from .webapi_base import api_route, apply_mode_api, sub_caches_sync, sub_refetch


class RulesAPI:
    """路由处理方法：@api_route 在类定义时登记到 ROUTES，方法里的 self 是 webapi.H 的实例"""

    def save_adblock(self, b):
        cur = load()["adblock"]
        lists = []
        seen = set()
        # 形状校验：lists 里混了非对象、black/white 不是列表时以前回 500；black 是字符串时还会被逐字符拆成条目
        if not isinstance(b.get("lists", []), list) or not all(isinstance(x, dict) for x in b.get("lists", [])):
            return self.send(400, {"message": "列表格式不正确"})
        for key in ("black", "black_cn", "black_proxy", "white"):
            if not isinstance(b.get(key, []), list):
                return self.send(400, {"message": "黑名单 / 白名单格式不正确"})
        try:
            int(b.get("interval", cur["interval"]) or 0)
        except (TypeError, ValueError):
            return self.send(400, {"message": "更新间隔无效"})
        cur_by_id = {x.get("id"): x for x in cur.get("lists") or [] if isinstance(x, dict)}
        seed_urls = {x["url"] for x in AB_SEED if x.get("suffix")}
        for l in b.get("lists", cur["lists"]):
            url = str(l.get("url") or "").strip()
            name = str(l.get("name") or "").strip()[:40] or (url.split("/")[2] if url.count("/") >= 2 else "")
            if not url.startswith(("http://", "https://")):
                return self.send(400, {"message": f"列表地址无效：{url or '(空)'}"})
            lid = list_id(url)
            if lid in seen:
                continue
            seen.add(lid)
            scope = l.get("scope") or "all"
            if scope not in AB_SCOPES:
                return self.send(400, {"message": f"列表「{name or lid}」的生效范围无效"})
            item = {"id": lid, "name": name or lid, "url": url, "enabled": bool(l.get("enabled", True))}
            if scope != "all":
                item["scope"] = scope  # 默认的「全部」不写入，旧配置 / 旧前端提交的列表保持原样
            # suffix 标记保留：以前保存时被剥掉，种子小列表 hosts 条目从后缀拦截退回精确拦截，覆盖面悄悄变小。
            # 前端没传时按现有同 id 列表 / 种子名单恢复
            suffix = l.get("suffix", (cur_by_id.get(lid) or {}).get("suffix", url in seed_urls))
            if suffix:
                item["suffix"] = True
            lists.append(item)
        clean = lambda xs: [str(x).strip() for x in xs if str(x).strip()][:20000]
        new = {"enabled": bool(b.get("enabled", cur["enabled"])), "lists": lists,
               "black": clean(b.get("black", cur["black"])), "white": clean(b.get("white", cur["white"])),
               "black_cn": clean(b.get("black_cn", cur.get("black_cn") or [])),
               "black_proxy": clean(b.get("black_proxy", cur.get("black_proxy") or [])),
               "interval": int(b.get("interval", cur["interval"]) or 0), "dns": bool(b.get("dns", cur["dns"]))}
        if new["interval"] not in (0, 21600, 43200, 86400, 259200, 604800):
            return self.send(400, {"message": "更新间隔无效"})
        for key, label in (("black", "黑名单"), ("black_cn", "国内直连黑名单"), ("black_proxy", "国外代理黑名单"), ("white", "白名单")):
            bs, be, as_, ae, sk = parse_filter("\\n".join(new[key]), plain_suffix=True)
            if sk:
                bad = [x for x in new[key] if not any(parse_filter(x, plain_suffix=True)[:4])]
                return self.send(400, {"message": f"{label}中有无法识别的条目：" + "；".join(bad[:5])})
        # enabled（流量层）与场景 ads 同步写；dns（DNS 层）独立开关，不再强制与 enabled 一致
        # （生成层本就支持 dns=False 只关 DNS reject、保留路由拦截，以前保存时被改回同值是死开关）
        warnings = []
        if new["dns"] and not new["enabled"]:
            warnings.append("广告总开关关着：DNS 层开关单独开也不会生效，打开总开关后两层按各自开关生效")
        elif new["enabled"] and not new["dns"]:
            warnings.append("广告 DNS 层已关：只拦流量层，DNS 查询本身不 reject")

        def _save(d):
            d["adblock"] = new
            h = d.get("honk") if isinstance(d.get("honk"), dict) else {}
            sc = h.get("scenarios") if isinstance(h.get("scenarios"), dict) else {}
            sc["ads"] = new["enabled"]
            h["scenarios"] = sc
            d["honk"] = h
        prev = update(_save)
        need = [l["id"] for l in lists if l["enabled"] and not os.path.isfile(os.path.join(AB_DIR, l["id"] + ".txt"))]
        ab_compose(load())
        ok, msg = reload_core(prev)
        if not ok:
            ab_compose(load())
            return self.send(500, {"message": msg, "warnings": warnings})
        AB_CACHE.clear()
        eff = ab_effective(load())
        if new["enabled"] and not eff["effective"]:
            warnings.append("honk 预设总开关关着：广告拦截暂未生效，打开预设后自动生效")
        meta = ab_meta()
        for l in lists:
            if not l["enabled"]:
                continue
            st = ab_list_state(l, meta=meta)
            if st == "oversize":
                warnings.append(f"列表「{l['name']}」超过 2 万条内联上限，honk 已跳过不生效（它的例外规则也不生效），请换小列表或关掉")
            elif st == "empty":
                warnings.append(f"列表「{l['name']}」本地文件为空、未生效，请点更新列表重新下载")
            elif st == "missing" and l["id"] not in need:
                warnings.append(f"列表「{l['name']}」本地文件缺失、未生效，请点更新列表重新下载")
        warnings += [w for w in last_warnings() if "广告" in w and w not in warnings]
        if need and new["enabled"]:
            # 新列表立即下载（更新中则排队补下），不等定时周期
            threading.Thread(target=adblock_update, args=(need,), daemon=True).start()
            return self.send(200, {"message": "已保存，正在下载新增的列表…", "warnings": warnings,
                                   "effective": eff["effective"]})
        if need:
            warnings.append("有广告列表还没下载：打开广告拦截时会自动下载")
        return self.send(200, {"message": "已保存并生效" if eff["effective"] or not new["enabled"] else "已保存（预设关着，暂未生效）",
                               "warnings": warnings, "effective": eff["effective"]})

    def save_dns(self, b):
        d0 = load()
        cur = dns_cfg(d0)
        if b.get("reset"):
            dc = copy.deepcopy(DNS_DEFAULT)
        elif b.get("preset") == "antileak":
            dc = antileak_dns(cur)
        else:
            dc = dict(cur)
            for k in DNS_LISTS:
                if k in b:
                    if not isinstance(b[k], list):
                        return self.send(400, {"message": f"{k} 应为列表"})
                    dc[k] = [str(x).strip() for x in b[k] if str(x).strip()]
            if "block_bypass" in b:
                dc["block_bypass"] = bool(b["block_bypass"])
            if "hosts" in b:
                if not isinstance(b["hosts"], list):
                    return self.send(400, {"message": "hosts 应为列表"})
                dc["hosts"] = b["hosts"]
        dc = dns_cfg({"dns": dc})
        errs = validate_dns(dc, d0)
        if errs:
            return self.send(400, {"message": "；".join(errs[:5])})
        prev = update(lambda d: d.update(dns=dc))
        ok, msg = reload_core(prev)  # 重新生成 config.dae 并重启 honk，DNS 上游立即生效
        if ok:
            core("POST", "/cache/dns/flush")
        done = "已应用防泄露设置" if b.get("preset") == "antileak" else "DNS 设置已生效（honk 每组只用第一个上游）"
        return self.send(200 if ok else 500, {"message": done if ok else msg,
                                              "warnings": dns_warnings(dc) if ok else []})

    @api_route("/api/ruletest", "POST")
    def api_ruletest_post(self, m, p, b, q):
        try:
            return self.send(200, rule_test(str(b.get("target") or "")))
        except ValueError as e:  # 空目标（如只填了 http://）：给出原因，不再 500「内部错误」
            return self.send(400, {"message": str(e)})

    @api_route("/api/routetest", "POST")
    def api_routetest_post(self, m, p, b, q):
        """真实路由验证：命中规则 / 策略链 + 真实请求（代理 vs 直连）+ DNS 解析 + 出口 IP"""
        try:
            return self.send(200, route_verify(str(b.get("target") or "")))
        except ValueError as e:  # 空目标：给出原因，不再 500「内部错误」
            return self.send(400, {"message": str(e)})

    @api_route("/api/rules/check", "GET")
    def api_rules_check(self, m, p, b, q):
        """规则检查：重复、不支持的类型/非法值/失效策略（与保存校验同一口径）、MATCH/PASS 语义提示。
        conflicts 兼容旧前端；warnings 为可保存但语义需注意的提示"""
        d = load()
        rules = [r for r in d.get("rules") or [] if isinstance(r, str) and r.strip() and not r.strip().startswith("#")]
        seen, dup = {}, []
        for r in rules:
            if r in seen:
                dup.append(r)
            seen[r] = 1
        conflicts = [{"rule": r, "note": "重复规则，后面的不会生效"} for r in dup[:20]]
        errors, warnings = validate_rules(rules, d)
        for e in errors[:20]:
            conflicts.append({"rule": e.rsplit("：", 1)[-1], "note": e})
        return self.send(200, {"conflicts": conflicts, "dedup": dup[:20], "warnings": warnings,
                               "errors": errors})

    @api_route("/api/rules", "PUT")
    def api_rules_put(self, m, p, b, q):
        rules_in = b.get("rules")
        # 必须是文本列表：以前缺省 / 传成数字时 500，[1] 这类非文本条目被跳过后当成空列表，把全部规则清空
        if not isinstance(rules_in, list) or not all(isinstance(r, str) for r in rules_in):
            return self.send(400, {"message": "rules 必须是规则文本列表"})
        d0 = load()
        pol = rule_policy_names(d0)  # 策略名本身带「 #」的规则不当成行内注释截掉
        rules = [complete_rule(norm_rule(r.strip(), pol), G_SEL) for r in rules_in if r.strip()]
        # 类型/值/策略全校验：不支持的类型（DOMAIN-REGEX/WILDCARD、AND/OR/NOT、RULE-SET、SRC-PORT、
        # NETWORK、DST-PORT 多值等）以前保存成功、生成时静默跳过，现在明确拒绝并说明哪条
        errors, warnings = validate_rules([r for r in rules if not r.startswith("#")], d0, pol)
        if errors:
            return self.send(400, {"message": "；".join(errors[:5]), "errors": errors, "warnings": warnings})
        prev = update(lambda d: d.update(rules=rules))
        ok, msg = reload_core(prev)
        if ok:
            warnings += [w for w in last_warnings() if "规则" in w and w not in warnings]
        return self.send(200 if ok else 500, {"message": msg, "warnings": warnings})

    @api_route("/api/mode", "PUT")
    def api_mode_put(self, m, p, b, q):
        mode = b.get("mode")
        if mode not in ("rule", "global", "direct"):
            return self.send(400, {"message": "模式无效"})
        if core_mode(max_age=0) is None:
            # 核心停/不可达：只保存为预设模式，启动后 sync_mode 自动对账；不 reload 把核心拉起来，
            # 也不假报已切换（以前必 502，核心停时连预设都存不了）
            update(lambda d: (d.update(mode=mode), d.pop("pause_prev", None)))
            return self.send(200, {"message": "核心未运行，模式已保存为预设，核心启动后自动生效",
                                   "warnings": [], "mode": mode, "core_mode": None, "preset": True})
        prev = update(lambda d: (d.update(mode=mode), d.pop("pause_prev", None)))  # 手动选了模式 = 结束「暂停代理」
        ok, msg = reload_core(prev)
        warnings = []
        if ok:
            ok, warnings = apply_mode_api(mode)  # 查 PATCH 返回值：以前不查，核心没运行时也假报切换成功
        if not ok:
            # 回滚落盘：面板记录与核心实际保持一致，不留假显示（只退 mode/pause_prev，不动并发保存的其他项）
            def _revert(d):
                d["mode"] = prev.get("mode") or "rule"
                if prev.get("pause_prev"):
                    d["pause_prev"] = prev["pause_prev"]
                else:
                    d.pop("pause_prev", None)
            update(_revert)
            return self.send(502, {"message": "；".join(warnings) or msg, "warnings": warnings,
                                   "mode": prev.get("mode") or "rule", "core_mode": core_mode(max_age=0)})
        return self.send(200, {"message": "ok", "warnings": warnings, "mode": mode,
                               "core_mode": core_mode(max_age=0)})

    @api_route("/api/adblock", "GET")
    def api_adblock_get(self, m, p, b, q):
        d = load()
        meta = ab_meta()
        eff = ab_effective(d)
        rep = adblock.AD_STATS.report() if adblock.AD_STATS else {"today": 0, "top": [], "lists": {}, "days": []}
        lists, loaded, warnings = [], {}, []
        for l in d["adblock"]["lists"]:
            st = ab_list_state(l, d, meta)
            m = meta.get(l["id"]) or {}
            # skipped（解析时跳过的不支持条目数）/ file_count（文件实际条数）显式给出供 UI 显示，
            # 不再只靠 meta.count（文件删了/空了 meta 还在，以前报 ok 假显示）
            # meta 里已有 skipped/file_count 等键时不能再以同名关键字传 dict()（v10.2.10 回归：
            # dict() got multiple values for keyword argument 'skipped'，广告页接口 500）
            row = {**l, **m, "hits": rep["lists"].get(l["id"], 0), "state": st,
                   "effective": (st == "ok"), "skipped": int(m.get("skipped") or 0),
                   "file_count": adblock.ab_list_count(l["id"], meta)}
            lists.append(row)
            if st == "ok":  # loaded 只算真正内联进配置的（以前关着/超限也报条数，假显示）
                if row["file_count"] is not None:
                    loaded["ad-" + l["id"]] = row["file_count"]
            elif st == "oversize":
                warnings.append(f"列表「{l['name']}」超过 2 万条内联上限，已跳过不生效")
            elif st == "missing":
                warnings.append(f"列表「{l['name']}」本地文件缺失，未生效，请更新列表")
            elif st == "empty":
                warnings.append(f"列表「{l['name']}」本地文件为空，未生效，请更新列表")
        if eff["enabled"] and not eff["effective"]:
            warnings.append("honk 预设总开关关着，广告拦截暂未生效")
        if eff["effective"] and not eff["dns"]:
            warnings.append("广告 DNS 层开关关着：只拦流量层，DNS 查询本身不 reject")
        return self.send(200, {**{k: v for k, v in d["adblock"].items() if k != "lists"}, "lists": lists,
                               "presets": AB_PRESETS, "dup_rs": [], "stats": rep, "updating": AB_STATE["updating"], "msg": AB_STATE["msg"],
                               "custom_hits": rep["lists"].get("custom", 0),
                               "custom_cn_hits": rep["lists"].get("customcn", 0), "custom_proxy_hits": rep["lists"].get("customproxy", 0),
                               "loaded": loaded, "effective": eff["effective"], "dns_effective": eff["dns_effective"],
                               "scenario_ads": eff["scenario_ads"],
                               "preset": eff["preset"], "warnings": warnings,
                               # 默认四源（秋风广告+隐私+AdAway+AdGuard 悬浮弹窗+EasyList China），前端文案按此显示，别再写三源
                               "default_sources": [x["name"] for x in AB_SEED]})

    @api_route("/api/adblock", "PUT")
    def api_adblock_put(self, m, p, b, q):
        # 广告拦截 v9.4.14 起已恢复，接口同步恢复（v9.4.13 移除时代的 410 残留，v9.4.22 修）
        return self.save_adblock(b)

    @api_route("/api/adblock/update", "POST")
    def api_adblock_update_post(self, m, p, b, q):
        if AB_STATE["updating"]:
            return self.send(200, {"message": "正在更新中"})
        threading.Thread(target=adblock_update, daemon=True).start()
        return self.send(200, {"message": "正在更新广告规则…"})

    @api_route("/api/adblock/check", "POST")
    def api_adblock_check_post(self, m, p, b, q):
        try:
            return self.send(200, ab_check(str(b.get("domain") or "")))
        except ValueError as e:  # 无效域名：给出原因，不再 500「内部错误」
            return self.send(400, {"message": str(e)})

    @api_route("/api/dns", "PUT")
    def api_dns_put(self, m, p, b, q):
        return self.save_dns(b)

    @api_route("/api/dnsleak", "GET")
    def api_dnsleak_get(self, m, p, b, q):
        return self.send(200, leak_check(live="nolive" not in parse_qs(q)))

    @api_route("/api/history", "GET")
    def api_history_get(self, m, p, b, q):
        h = read_json(HISTORY_FILE, [])
        return self.send(200, [{"id": x["id"], "t": x["t"], "changed": x["changed"]} for x in h])

    @api_route("/api/history", "POST")
    def api_history_post(self, m, p, b, q):
        h = {x["id"]: x for x in read_json(HISTORY_FILE, [])}
        snap = h.get(str(b.get("id") or ""))
        if not snap:
            return self.send(404, {"message": "快照不存在"})

        def apply_snap(d):
            # HISTORY_SKIP 含安全字段（面板密码/会话撤销/TG token/外网开关等）：历史恢复
            # 保留当前值，不退旧密码、不复活已登出令牌，与 deadman 回滚同口径
            d.update({k: v for k, v in snap["data"].items() if k not in HISTORY_SKIP})
            migrate_names(d)
        prev = update(apply_snap)
        note = sub_refetch(sub_caches_sync(prev, load()))
        ab_compose(load())
        ok, msg = reload_core(prev)  # reload 各路径已 sync_mode 对账恢复后的模式
        warnings = last_warnings() if ok else []
        if ok:  # 恢复后若 score 与周期检查组并存，汇总提示并入已有 warnings 通道
            from .latency import score_quota_warnings
            warnings += [w for w in score_quota_warnings() if w not in warnings]
        return self.send(200 if ok else 500,
                         {"message": ("已恢复到 " + time.strftime("%m-%d %H:%M", time.localtime(snap["t"])) + " 的配置" + note) if ok else msg,
                          "warnings": warnings, "core_mode": core_mode(max_age=0)})

    @api_route("/api/dnsquery", "POST")
    def api_dnsquery_post(self, m, p, b, q):
        name = clean_target(str(b.get("name") or ""))
        qtype = str(b.get("type") or "A").upper()
        if not name or qtype not in ("A", "AAAA", "CNAME", "MX", "TXT", "NS", "HTTPS", "SRV", "PTR"):
            return self.send(400, {"message": "请输入域名并选择记录类型"})
        if qtype != "A":
            return self.send(200, {"name": name, "type": qtype, "ms": 0, "status": None, "answer": [],
                                   "policy": dns_route(name, load()),
                                   "unsupported": "honk 专用版域名查询只支持 A 记录（经 honk DNS 路由）"})
        from .dnsleak import dns_probe_ip
        st = time.time()
        try:
            rc, ips = dns_probe_ip(name)
        except Exception as e:
            return self.send(502, {"message": f"查询失败：{e}"})
        return self.send(200, {"name": name, "type": qtype, "ms": int((time.time() - st) * 1000),
                               "status": rc, "answer": [{"type": 1, "data": ip} for ip in ips],
                               "policy": dns_route(name, load())})
'''
_SRC['shunt.webapi_sys'] = '''"""HTTP 接口：状态、面板密码、代理方式、核心启停 / 切换 / 更新、面板更新、设置、备份恢复、定时任务、健康度、日志、测速、背景图等（类 H 的一部分，由 webapi.H 继承）"""
import copy, os, re, ssl, threading, time
from urllib.parse import parse_qs

from .errlog import log_err
from . import base, share, stats
from .base import (
    CERT, DEFAULT_EXCLUDE, DNS_DEFAULT, KEY, PANEL_VERSION, UPD_STATE, upd_begin,
    upd_busy_msg, WD_HOLD, WD_INTERVAL
)
from .data import config_version, load, migrate_names, normalize, read_json, update, write_json
from .links import RISK_TEXT, node_risk
from .groups import provider_rev
from .dnsutil import dns_cfg, validate_rules
from .core import UI_LAYOUT_FILE, core_mode, delay_history, device_traffic, geo_traffic, last_warnings, reload_core
from .core_common import core_conf_path
from .panel_update import CHANNELS, self_rollback, self_update
from .core_update import CORE_UPD, core_upd_status
from .sysopt import opt_apply, opt_status
from .notify import WD, WD_EVENTS_MAX, core_proc_alive, tg_send, wd_counts
from .latency import BG_FILE, bg_fetch, bg_meta, bg_meta_save, bg_save
from .logstream import ticket_new
from .adblock import ab_compose, ab_effective, fmt_size
from .logclean import LOG_STATE, log_clean, log_sizes
from .schedule import SCHED, TASK_NAMES, run_task, sched_event, sub_sched_view
from .diag import diagnose
from .https import gen_cert, restart_self
from .auth import (auth_on, cookie_header, cookie_token, exposure_warning, login_attempt, login_locked,
                   no_password_warning, note_fail, note_ok, password_warn, request_ok as auth_request_ok,
                   session_new, session_revoke, set_password, verify_password, auth_hash)
from .validate import clean_fields, rename_sub_clashes, rename_sub_refs
from .webapi_base import (
    _SVC_LOCK, SVC_JOB, SVC_NAMES, _svc_job, _svc_status, api_route, mask_secret, unmask, state_subs, config_view, ad_today,
    state_groups, state_nodes, sub_caches_sync, sub_refetch, RESTORE_KEYS, renames_note, probe_data
)


_META_CACHE = {}  # {"v": ((配置版本, 订阅节点名单版本), node_meta)}：/api/state 每 15 秒 / 标签页一次，以前每次都把全部节点重新转一遍 URI


def state_node_meta(d):
    """/api/state 的 node_meta：节点名 → {label, hint, risk: [代码], risk_text}。
    risk：ws_plain 明文 ws（无 TLS）、insecure 跳过证书校验（按面板交给 honk 的 URI 判断，与核心实际行为一致）"""
    # 订阅更新后节点名不变、内容变了（换了传输 / TLS）时 provider_rev 不变：再加 5 分钟的时间片兜底
    key = (config_version(), provider_rev(), int(time.time() // 300))
    v = _META_CACHE.get("v")
    if v is not None and v[0] == key:
        return v[1]
    from .honk import _honk_collect_nodes, honk_node_meta
    meta = honk_node_meta(d)
    try:
        nodes = _honk_collect_nodes(d, [])
    except Exception as e:
        log_err("/api/state：节点风险提示", e)
        nodes = []
    for n in nodes:
        risk = node_risk(n.get("uri"))
        if not risk:
            continue
        txt = "；".join(RISK_TEXT[r] for r in risk)
        for k in {n["name"], n["tag"]}:
            e = dict(meta.get(k) or {"label": "", "hint": ""})
            e.update(risk=risk, risk_text=txt)
            meta[k] = e
    _META_CACHE["v"] = (key, meta)
    return meta


def _wd_paused():
    """看门狗这会儿为什么不检查（内核更新中 / 面板正在重启或重载核心）：前端据此不把「很久没检查」标红"""
    if CORE_UPD["busy"]:
        return "内核更新中"
    if time.time() < WD_HOLD["until"]:
        return WD_HOLD["why"] or "核心重启 / 重载中"
    return ""


def _exposed_groups(groups, d):
    """场景/服务集出口候选：expose=False 的自定义组不出现（以前 expose 是死开关，关了照样在下拉里）。
    groups 为 honk_group_options 的 [[tag, 名称], ...]；已引用它的出口不受影响，只是不再作为候选"""
    hidden = {g["name"] for g in d.get("custom_groups") or []
              if isinstance(g, dict) and g.get("name") and not g.get("expose", True)}
    return [g for g in groups if g[1] not in hidden] if hidden else groups


# honk 专用版的更新通道：data.json 里存的可能是恢复旧备份带入的 stable/preview，
# 后端必须如实回这个真实值并标 mismatch，前端据此显示并让用户改回 honk，
# 不能 UI 恒显 honk、后端却按 stable 查（长期收不到 honk 更新还误报已最新）
_CHANNEL_NAMES = {"stable": "正式版", "preview": "预览版", "honk": "honk 版"}


def _update_channel(d):
    """data.json 里真实存的更新通道；缺失/未知值按 panel_update 的口径落 stable（如实暴露，不冒充 honk）"""
    ch = (d or {}).get("update_channel")
    return ch if ch in CHANNELS else "stable"


def _channel_warning(ch):
    if ch == "honk":
        return ""
    return (f"当前后端更新通道是{_CHANNEL_NAMES.get(ch, ch)}（{ch}），不是 honk 通道"
            "（可能是恢复旧备份带入的）：检查结果不代表 honk 版是否最新，"
            "请在「面板更新」里把通道改回 honk 版")


def _with_channel(info, ch):
    """给检查/更新结果补真实通道与 mismatch 警告，前端据此不把非 honk 通道的「已最新」当 honk 最新"""
    if not isinstance(info, dict):
        return info
    out = dict(info)
    out["channel"] = ch
    out["channel_expected"] = "honk"
    out["channel_mismatch"] = ch != "honk"
    w = _channel_warning(ch)
    if w:
        out["channel_warning"] = w
        ws = [x for x in (out.get("warnings") or []) if x != w]
        out["warnings"] = [w] + ws
    return out


class SysAPI:
    """路由处理方法：@api_route 在类定义时登记到 ROUTES，方法里的 self 是 webapi.H 的实例"""

    @api_route("/api/state", "GET")
    def api_state_get(self, m, p, b, q):
        d = load()
        st, code, version = _svc_status()
        groups, gmeta = state_groups(d)
        out = {"running": "started" in st or code == 200, "version": version, "groups": groups, "group_meta": gmeta,
               "nodes": state_nodes(d), "default_exclude": DEFAULT_EXCLUDE, "sched_events": list(SCHED["events"])[:20], "sub_sched": sub_sched_view(d),
               "panel_version": PANEL_VERSION, "update_channel": _update_channel(d),
               "update_channel_expected": "honk", "update_channel_mismatch": _update_channel(d) != "honk",
               "update_channel_warning": _channel_warning(_update_channel(d)), "core": "honk",
               "wd": {"status": WD["status"], "last_check": WD["last_check"], "events": list(WD["events"]),
                      "counts": wd_counts(), "max": WD_EVENTS_MAX,
                      # now / interval：前端据此判断「上次检查」是否过久（看门狗线程停了），不依赖浏览器时钟
                      "now": int(time.time()), "interval": WD_INTERVAL, "paused": _wd_paused()}}
        for k in ("mode", "subs", "rules", "bypass", "tests", "sub_interval", "ipv6", "https", "watchdog", "tg_token",
                  "tg_chat", "log_limit", "schedule", "devices", "gh_proxy", "gh_mode"):
            out[k] = d.get(k)
        # 与 /api/config 一致：订阅 URL（常带 token）和 TG token 打码；前端原样提交回来时由 unmask() 换回原值
        out["subs"] = state_subs(d.get("subs"))
        out["tg_token"] = mask_secret(d.get("tg_token"))
        out["gh_token"] = mask_secret(d.get("gh_token"))  # GitHub Token 同样只回打码值
        try:
            out["dns"] = dns_cfg(d)
        except Exception as e:
            log_err("/api/state：DNS 设置", e)
            out["dns"] = copy.deepcopy(DNS_DEFAULT)
        _eff = ab_effective(d)
        out["adblock_on"] = _eff["effective"]  # 真实生效口径（以前硬编码 False，顶栏永远显示关）
        out["adblock_effective"] = _eff["effective"]
        out["core_mode"] = core_mode()  # 核心实际模式，None=不可达/未知；与 mode 不一致时前端明示不假显示
        out["mode_mismatch"] = bool(out["core_mode"] and out["core_mode"] != (d.get("mode") or "rule"))
        out["block_bypass"] = bool(out["dns"].get("block_bypass"))
        out["bypass_supported"] = False  # honk 版不支持绕过设备：bypass 名单保留兼容但不生效，明示不假装
        if d.get("bypass"):
            out["bypass_note"] = "honk 版不支持绕过设备，名单已保存但不生效"
        from .base import test_url as _test_url
        out["test_url"] = _test_url(d)
        try:
            from .honk import honk_cfg
            _hc = honk_cfg(d)
            out["node_meta"] = state_node_meta(d)
            out["proxy_policy"], out["proxy_scope"], out["proxy_node"] = _hc["proxy_policy"], _hc["proxy_scope"], _hc["proxy_node"]
            out["group_policies"], out["group_nodes"] = _hc["group_policies"], _hc["group_nodes"]
        except Exception:
            out["proxy_policy"], out["proxy_scope"], out["proxy_node"] = "selector", "", ""
            out["group_policies"], out["group_nodes"] = {}, {}
            out["node_meta"] = {}
        out["paused"] = bool(d.get("pause_prev"))  # 一键暂停代理中（直连，记着原模式）
        # warn=外网暴露强提醒；no_password_warn=无密码常驻提醒（不强制设密码，局域网照常无密码用，前端常驻展示即可）
        out["auth"] = {"enabled": auth_on(), "warn": exposure_warning(),
                       "no_password_warn": no_password_warning(), "password_warn": password_warn()}
        return self.send(200, out)

    @api_route("/api/auth/status", "GET")
    def api_auth_status_get(self, m, p, b, q):
        # panel_version 供更新守护探活核版本（旧进程活着不算新版成功）
        return self.send(200, {"enabled": auth_on(), "logged_in": auth_request_ok(self.headers, self.client_address[0]),
                               "warn": exposure_warning(), "no_password_warn": no_password_warning(),
                               "password_warn": password_warn(), "panel_version": PANEL_VERSION})

    @api_route("/api/auth/login", "POST")
    def api_auth_login_post(self, m, p, b, q):
        if not auth_on():
            return self.send(200, {"message": "面板没有设置密码", "enabled": False})
        pw = b.get("password") if isinstance(b.get("password"), str) else ""
        ok, tok = login_attempt(self.client_address[0], pw)
        if not ok:
            return self.send(429 if "秒后" in tok else 401, {"message": tok, "auth": True})
        self._cookie = cookie_header(tok, secure=isinstance(self.connection, ssl.SSLSocket))
        # 旧短密码 / 旧轮数哈希：能登录，但明确提示改密码（不强制、不锁人）
        return self.send(200, {"message": "已登录", "enabled": True, "password_warn": password_warn(pw)})

    @api_route("/api/auth/logout", "POST")
    def api_auth_logout_post(self, m, p, b, q):
        session_revoke(cookie_token(self.headers))  # 真登出：服务端撤销令牌 jti，旧 cookie 复制走也用不了
        self._cookie = cookie_header("", secure=isinstance(self.connection, ssl.SSLSocket), clear=True)
        return self.send(200, {"message": "已退出登录"})

    @api_route("/api/auth/password", "POST")
    def api_auth_password_post(self, m, p, b, q):
        """设置 / 修改 / 关闭面板密码。已设置密码时要先登录（route 已检查），并且要再输一次当前密码"""
        new = b.get("password", "")
        if not isinstance(new, str):
            return self.send(400, {"message": "密码格式不正确"})
        if auth_on():
            ip = self.client_address[0]
            if login_locked(ip):  # 改密码验当前密码与登录共用锁定，不能拿它当爆破入口
                return self.send(429, {"message": "密码错误次数过多，请稍后再试"})
            if not verify_password(b.get("current") if isinstance(b.get("current"), str) else "", auth_hash(fresh=True)):
                note_fail(ip)
                return self.send(403, {"message": "当前密码不正确"})
            note_ok(ip)
        try:
            h = set_password(new)
        except ValueError as e:
            return self.send(400, {"message": str(e)})
        secure = isinstance(self.connection, ssl.SSLSocket)
        self._cookie = cookie_header(session_new(h), secure=secure) if h else cookie_header("", secure=secure, clear=True)
        return self.send(200, {"message": "已设置面板密码" if h else "已关闭面板密码", "enabled": bool(h)})

    @api_route("/api/ping", "GET")
    def api_ping_get(self, m, p, b, q):
        """轻量心跳：前端 15 秒轮询，version 变化时才拉全量 /api/state。
        version = 配置版本（data.json 每次 save 自增）+ 订阅节点名单版本（新订阅下载完、节点增删时地区组会变）"""
        return self.send(200, {"ok": True, "core": "honk", "version": f"{config_version()}.{provider_rev()}",
                               "ad_today": ad_today(), "core_mode": core_mode(),
                               "mode": load().get("mode") or "rule"})  # 核心模式变化不改配置版本：ping 带上供前端对账

    @api_route("/api/config", "GET")
    def api_config_get(self, m, p, b, q):
        txt = config_view(load(), masked=True)
        if "download" in parse_qs(q):
            return self.send(200, txt.encode(), "text/plain")
        return self.send(200, {"text": txt, "path": core_conf_path(), "size": len(txt.encode()), "core": "honk"})

    @api_route("/api/sysopt", "GET")
    def api_sysopt_get(self, m, p, b, q):
        return self.send(200, opt_status())

    @api_route("/api/sysopt", "POST")
    def api_sysopt_post(self, m, p, b, q):
        ids = b.get("ids")
        if not isinstance(ids, list):
            return self.send(400, {"message": "参数错误"})
        if base.SYSTEMD:  # v9.2.0 Debian / Ubuntu：系统优化项是按 Alpine（apk / OpenRC local.d）写的，不在 systemd 系统上改动
            return self.send(400, {"message": "系统优化目前只支持 Alpine（Debian / Ubuntu 请按发行版习惯自行调整 sysctl）"})
        ok, msg, errs = opt_apply([str(i) for i in ids])
        return self.send(200, {"ok": ok, "message": msg, "errors": errs} | opt_status())

    @api_route("/api/speed", "GET")
    def api_speed_get(self, m, p, b, q):
        """「测速」页：当前进度 + 各项最近一次结果 + 历史"""
        from . import speedtest
        return self.send(200, speedtest.status())

    @api_route("/api/speed", "POST")
    def api_speed_post(self, m, p, b, q):
        from . import speedtest
        kind = str(b.get("kind") or "")
        if kind not in ("cn", "intl", "all"):
            return self.send(400, {"message": "参数错误"})
        ok = speedtest.start(kind)
        return self.send(200, {"ok": ok, "message": "" if ok else "正在测速，请稍候"} | speedtest.status())

    @api_route("/api/bg", "GET")
    def api_bg_get(self, m, p, b, q):
        bm = bg_meta()
        try:
            return self.send(200, {"exists": True, "v": int(os.path.getmtime(BG_FILE)), "size": os.path.getsize(BG_FILE),
                                   "url": bm.get("url", ""), "daily": bool(bm.get("daily"))})
        except OSError:
            return self.send(200, {"exists": False})

    @api_route("/api/bg", "POST")
    def api_bg_post(self, m, p, b, q):
        ok, msg = bg_save(b.get("data"))
        if not ok:
            return self.send(400, {"message": msg})
        bg_meta_save({})  # 改为上传的图片：不再按链接刷新
        return self.send(200, {"message": msg, "v": int(os.path.getmtime(BG_FILE))})

    @api_route("/api/bg/url", "POST")
    def api_bg_url_post(self, m, p, b, q):
        url = str(b.get("url") or "").strip() or bg_meta().get("url", "")
        ok, msg = bg_fetch(url)
        if not ok:
            return self.send(400, {"message": msg})
        bg_meta_save({"url": url, "daily": bool(b.get("daily")), "t": int(time.time())})
        return self.send(200, {"message": msg, "v": int(os.path.getmtime(BG_FILE))})

    @api_route("/api/bg/daily", "POST")
    def api_bg_daily_post(self, m, p, b, q):
        bm = bg_meta()
        if not bm.get("url"):
            return self.send(400, {"message": "当前背景图不是链接图片"})
        bm["daily"] = bool(b.get("daily"))
        bg_meta_save(bm)
        return self.send(200, {"message": "已开启每天自动更新" if bm["daily"] else "已关闭每天自动更新"})

    @api_route("/api/bg", "DELETE")
    def api_bg_delete(self, m, p, b, q):
        try:
            os.remove(BG_FILE)
        except OSError:
            pass
        bg_meta_save({})
        return self.send(200, {"message": "已移除背景图"})

    @api_route("/api/coreswitch", "GET")
    def api_coreswitch_get(self, m, p, b, q):
        d = load()
        from .honk import HONK_SCENARIOS, HONK_SERVICE_SETS, build_honk, honk_cfg, honk_group_options, honk_version
        text, warn = build_honk(d)
        return self.send(200, {"core": "honk", "versions": {"honk": honk_version()},
                               "honk_cfg": honk_cfg(d), "warn": warn, "busy": CORE_UPD["busy"],
                               "scenarios": HONK_SCENARIOS, "groups": _exposed_groups(honk_group_options(text), d),
                               "service_sets": [[n, lab, geos] for n, lab, geos in HONK_SERVICE_SETS]})

    @api_route("/api/honk/scenes", "GET")
    def api_honk_scenes_get(self, m, p, b, q):
        """规则页「场景与服务集优先级」专用的轻量接口：不跑 honk-core -v，出口组下拉直接读已生成的 config.dae，
        读不到（还没生成过）才现场生成一份。/api/coreswitch 要整份生成配置再跑一次二进制，路由器上要几秒"""
        d = load()
        from .honk import HONK_CONF, HONK_SCENARIOS, HONK_SERVICE_SETS, build_honk, honk_cfg, honk_group_options
        try:
            with open(HONK_CONF, encoding="utf-8") as f:
                groups = honk_group_options(f.read())
        except OSError:
            groups = []
        if len(groups) <= 1:  # 只有 direct：文件不在或没有 group 段
            groups = honk_group_options(build_honk(d)[0])
        return self.send(200, {"honk_cfg": honk_cfg(d), "scenarios": HONK_SCENARIOS,
                               "groups": _exposed_groups(groups, d),
                               "service_sets": [[n, lab, geos] for n, lab, geos in HONK_SERVICE_SETS]})

    @api_route("/api/honk/preset", "POST")
    def api_honk_preset_post(self, m, p, b, q):
        from .honk import HONK_SCENARIOS, SC_EXTRA_KEYS, SC_TARGET_KEYS, SVC_KEYS, _sc_extra, _sc_order, _svc_sets, honk_cfg
        cur = honk_cfg(load())
        warnings = []
        if "preset" in b:
            cur["preset"] = bool(b["preset"])
        sc = b.get("scenarios")
        if isinstance(sc, dict):
            keys = {x["key"] for x in HONK_SCENARIOS}
            for k, v in sc.items():
                if k in keys:
                    cur["scenarios"][k] = bool(v)
        if isinstance(b.get("scenario_order"), list):
            cur["scenario_order"] = _sc_order(b["scenario_order"])
        if isinstance(b.get("scenario_targets"), dict):
            cur["scenario_targets"] = {k: str(v)[:40] for k, v in b["scenario_targets"].items()
                                       if k in SC_TARGET_KEYS and isinstance(v, str) and v}
        if isinstance(b.get("service_sets"), dict):
            ss = dict(cur["service_sets"])
            for k, v in b["service_sets"].items():
                if k in ss and isinstance(v, dict):
                    ss[k] = dict(ss[k], **{x: v[x] for x in ("on", "target") if x in v})
            cur["service_sets"] = _svc_sets(ss)
        if isinstance(b.get("scenario_extra"), dict):
            ex = dict(cur["scenario_extra"])
            for k, v in b["scenario_extra"].items():
                if k in SC_EXTRA_KEYS or k in SVC_KEYS:
                    ex[k] = v
            cur["scenario_extra"] = _sc_extra(ex)
        if isinstance(b.get("check_interval"), (int, float)):
            cur["check_interval"] = max(30, min(3600, int(b["check_interval"])))
        if isinstance(b.get("tolerance"), (int, float)):
            cur["tolerance"] = max(0, min(1000, int(b["tolerance"])))
        if "idle_pause" in b:
            cur["idle_pause"] = bool(b["idle_pause"])
        if isinstance(b.get("idle_timeout"), (int, float)):
            cur["idle_timeout"] = max(60, min(86400, int(b["idle_timeout"])))
        if "tcp_udp_affinity" in b:
            cur["tcp_udp_affinity"] = bool(b["tcp_udp_affinity"])
        if isinstance(b.get("chains"), list):
            _named = [c for c in b["chains"] if isinstance(c, dict) and str(c.get("name") or "").strip()]
            if len(_named) > 20:
                warnings.append(f"代理链有 {len(_named)} 条，超过上限 20 条，只保存前 20 条，其余 {len(_named) - 20} 条已丢弃")
            for _c in _named[:20]:
                _hops = [h for h in (_c.get("hops") or []) if isinstance(h, str) and h.strip()]
                if len(_hops) > 4:
                    warnings.append(f"代理链「{str(_c.get('name')).strip()[:60]}」有 {len(_hops)} 跳，超过上限 4 跳，只保留前 4 跳，出口节点已变，请确认")
                if len(str(_c.get("name") or "").strip()) > 60:
                    warnings.append("代理链名超过 60 字已截断，引用该链名的地方请同步改名")
            from .honk import _honk_clean_name
            cur["chains"] = [{"name": _honk_clean_name(c.get("name"), 60),
                              "hops": [_honk_clean_name(h) for h in (c.get("hops") or []) if isinstance(h, str) and h.strip()][:4]}
                             for c in _named][:20]
        if isinstance(b.get("deadman"), (int, float)):
            cur["deadman"] = max(0, min(3600, int(b["deadman"])))
        # fast_top 已取消（v10.2.5 全部节点进组）：旧前端传来直接忽略，不存不生效
        if "dns_cache" in b:
            cur["dns_cache"] = bool(b["dns_cache"])
        if isinstance(b.get("dns_cache_ttl"), (int, float)):
            cur["dns_cache_ttl"] = max(0, min(86400, int(b["dns_cache_ttl"])))
        if b.get("dns_remote_mode") in ("doh", "udp"):
            cur["dns_remote_mode"] = b["dns_remote_mode"]
        for k in ("lan_interface", "wan_interface"):
            if k in b:
                v = str(b[k] or "").strip()
                if v and not re.fullmatch(r"[A-Za-z0-9_.\\\\-,]+", v):
                    return self.send(400, {"message": "接口名只能含字母数字 . _ - 和逗号"})
                if v:
                    cur[k] = v
                else:
                    cur.pop(k, None)  # 清空 = 回到自动探测
        if cur.get("idle_pause", True) and int(cur.get("idle_timeout") or 1800) < int(cur.get("check_interval") or 600):
            warnings.append(f"空闲暂停秒数（{cur['idle_timeout']}）小于健康检查间隔（{cur['check_interval']} 秒）："
                            "组可能还没测完一轮就暂停，建议空闲秒数不小于检查间隔")
        prev = load()
        def _apply(d):
            d["honk"] = cur
            # 场景 ads 与广告页总开关统一：改场景只同步 adblock.enabled；dns 是独立开关原样保留
            # （以前连 dns 一起改，广告页单独关 DNS 层后保存预设就被改回开，存不住）
            ab = d.get("adblock") if isinstance(d.get("adblock"), dict) else {}
            ab["enabled"] = bool(cur["scenarios"].get("ads", True))
            ab.setdefault("dns", True)
            d["adblock"] = ab
        update(_apply)
        ok, msg = reload_core(prev=prev)
        if ok:
            eff = ab_effective(load())
            if eff["enabled"] and not eff["effective"]:
                warnings.append("honk 预设总开关关着：广告拦截暂未生效，打开预设后自动生效")
            warnings += [w for w in last_warnings() if w not in warnings]
            _hidden = {g["name"] for g in load().get("custom_groups") or []
                       if isinstance(g, dict) and not g.get("expose", True)}
            if _hidden:
                try:
                    from .honk import honk_group_tags
                    _tags = honk_group_tags(load())
                    _used = set((cur.get("scenario_targets") or {}).values()) | {
                        v.get("target") for v in (cur.get("service_sets") or {}).values() if isinstance(v, dict)}
                    for _hn in _hidden:
                        if _tags.get(_hn) in _used:
                            warnings.append(f"出口仍引用未加入候选的自定义组「{_hn}」，保持生效但下拉里不再出现")
                except Exception:
                    pass
            if eff["effective"]:  # 刚打开广告拦截：还没下载的列表立即补下，不等定时
                import os as _os
                from .base import AB_DIR as _AB_DIR
                from .adblock import adblock_update as _ab_upd
                need = [l["id"] for l in load()["adblock"]["lists"]
                        if l.get("enabled", True) and not _os.path.isfile(_os.path.join(_AB_DIR, l["id"] + ".txt"))]
                if need:
                    threading.Thread(target=_ab_upd, args=(need,), daemon=True).start()
                    warnings.append("有广告列表还没下载，已开始后台下载，下载完自动生效")
        return self.send(200 if ok else 500, {"message": msg, "warnings": warnings})

    @api_route("/api/coreupdate/status", "GET")
    def api_coreupdate_status_get(self, m, p, b, q):
        return self.send(200, core_upd_status())

    @api_route("/api/selfupdate", "GET")
    def api_selfupdate_get(self, m, p, b, q):
        d = load()
        ch = _update_channel(d)
        ok, info = self_update(False, d.get("gh_proxy") or "", ch)
        # 检查结果三状态（update/latest/error）都在 info.status；再补真实通道，
        # 后端是 stable/preview（旧备份残留）时前端不得把该通道的「已最新」显示成 honk 已最新
        return self.send(200, _with_channel(info, ch))

    @api_route("/api/selfupdate", "POST")
    def api_selfupdate_post(self, m, p, b, q):
        if b.get("action") == "rollback":
            return self.reply(*self_rollback())
        if b.get("action") == "channel":  # 保存更新通道，只保存选择不下载；honk 专用版只接受改回 honk
            ch = b.get("channel")
            if ch not in CHANNELS:
                return self.send(400, {"message": "未知的更新通道"})
            if ch != "honk":
                cur = _update_channel(load())
                return self.send(400, _with_channel(
                    {"message": f"honk 专用版不能切换到{_CHANNEL_NAMES.get(ch, ch)}通道，只能使用 honk 通道"}, cur))
            update(lambda d: d.__setitem__("update_channel", ch))
            return self.send(200, _with_channel({"message": "已切换到 honk 版通道"}, ch))
        d = load()
        ch = _update_channel(d)
        if ch != "honk":  # 旧备份残留非 honk 通道时拒绝应用更新，防止把正式/预览版装到 honk 面板上
            return self.send(409, _with_channel(
                {"message": "已取消更新：" + _channel_warning(ch)}, ch))
        ok, info = self_update(True, d.get("gh_proxy") or "", ch)
        return self.send(200 if ok else 500, _with_channel(info, ch))

    @api_route("/api/landing", "GET", "POST")
    def api_landing_unsupported(self, m, p, b, q):
        return self.send(400, {"message": "honk 专用版不支持链式代理/落地节点", "unsupported": True})

    @api_route("/api/share", "GET")
    def api_share_get(self, m, p, b, q):
        return self.send(*share.share_api_get())

    @api_route("/api/share", "POST")
    def api_share_post(self, m, p, b, q):
        return self.send(*share.share_api_post(b if isinstance(b, dict) else {}))

    @api_route("/api/stats", "GET")
    def api_stats_get(self, m, p, b, q):
        if not stats.STATS:  # 统计未初始化回空数据是假成功：明确 503 + 原因，字段保留兼容前端
            return self.send(503, {"ok": False, "message": "流量统计尚未初始化（核心未运行或统计线程未启动），暂无数据",
                                   "today": {}, "month": {}, "days": [], "arp": {}})
        return self.send(200, stats.STATS.report())

    @api_route("/api/logs/info", "GET")
    def api_logs_info_get(self, m, p, b, q):
        return self.send(200, {"files": log_sizes(), "limit": load()["log_limit"], "last": LOG_STATE["last"]})

    @api_route("/api/logs/clean", "POST")
    def api_logs_clean_post(self, m, p, b, q):
        freed = log_clean(force=True)
        return self.send(200, {"message": f"已清理，释放 {fmt_size(freed)}", "files": log_sizes()})

    @api_route("/api/diag", "GET")
    def api_diag_get(self, m, p, b, q):
        return self.send(200, diagnose())

    @api_route("/api/schedule", "PUT")
    def api_schedule_put(self, m, p, b, q):
        sc = {}
        for k in ("sub_update", "core_restart", "geo_update"):
            v = str(b.get(k) or "").strip()
            # sub_update 可存逗号分隔的多个时刻（08:00,20:00 两次），去重保序
            parts = [t.strip() for t in v.split(",") if t.strip()] if k == "sub_update" else ([v] if v else [])
            if any(not re.fullmatch(r"([01]\\d|2[0-3]):[0-5]\\d", t) for t in parts):
                return self.send(400, {"message": f"时间格式应为 HH:MM：{v}"})
            sc[k] = ",".join(dict.fromkeys(parts))
        try:  # latency:"abc" / [1] 以前 int() 抛异常回 500
            lat = int(b.get("latency") or 0)
        except (TypeError, ValueError):
            return self.send(400, {"message": "定时测速间隔无效"})
        sc["latency"] = lat if lat in (0, 10, 30, 60, 180) else 0
        update(lambda d: d.update(schedule=sc))
        return self.send(200, {"message": "定时任务已保存"})

    @api_route("/api/schedule/run", "POST")
    def api_schedule_run_post(self, m, p, b, q):
        k = b.get("task")
        if k not in TASK_NAMES:
            return self.send(400, {"message": "未知任务"})
        ok, msg = run_task(k)
        if ok is None:  # 订阅：另一次订阅更新等了 4 分钟还没结束
            return self.send(409, {"message": msg})
        sched_event(f"手动执行 {TASK_NAMES[k]}：{'✓' if ok else '✗'} {msg}")
        return self.reply(ok, msg)

    @api_route("/api/service", "GET")
    def api_service_get(self, m, p, b, q):
        return self.send(200, dict(SVC_JOB, alive=core_proc_alive()))

    @api_route("/api/service", "POST")
    def api_service_post(self, m, p, b, q):
        act = b.get("action")
        if act == "reload":
            ok, msg = reload_core(force=True)
            return self.send(200 if ok else 500, {"message": msg, "warnings": last_warnings() if ok else [],
                                                  "core_mode": core_mode(max_age=0)})
        if act in ("restart", "stop", "start"):
            if not _SVC_LOCK.acquire(blocking=False):  # 防连点 / 多标签页同时操作：两个 rc-service 并发会互相打断
                return self.send(409, {**SVC_JOB, "message": f"正在{SVC_NAMES.get(SVC_JOB['act'], '')}核心，请稍候"})
            SVC_JOB.update(busy=True, act=act, ok=None, message="", t=time.time())
            threading.Thread(target=_svc_job, args=(act,), daemon=True).start()  # 后台执行：请求立即返回，前端轮询结果
            return self.send(202, {**SVC_JOB, "message": f"正在{SVC_NAMES[act]}核心…"})
        if act == "geo":
            return self.reply(*run_task("geo_update"))
        return self.send(400, {"message": "未知操作"})

    @api_route("/api/settings", "PUT")
    def api_settings_put(self, m, p, b, q):
        # block_bypass 以前只能走 /api/dns，设置页传了被静默忽略：这里补齐全链
        extra = {}
        if "block_bypass" in b:
            extra["block_bypass"] = bool(b.pop("block_bypass"))
        if "home_geo" in b:  # 家标记坐标覆盖：{"lat":..,"lon":..} / false 关闭 / null 回默认重庆
            hg = b.pop("home_geo")
            if hg is None or hg is False:
                extra["home_geo"] = hg
            elif isinstance(hg, dict) and isinstance(hg.get("lat"), (int, float)) and not isinstance(hg.get("lat"), bool) \\
                    and isinstance(hg.get("lon"), (int, float)) and not isinstance(hg.get("lon"), bool) \\
                    and -90 <= hg["lat"] <= 90 and -180 <= hg["lon"] <= 180:
                extra["home_geo"] = {"lat": hg["lat"], "lon": hg["lon"]}
            else:
                return self.send(400, {"message": "home_geo 应为 {lat, lon} 坐标、false（关闭）或 null（默认重庆）"})
        b.pop("fast_top", None)  # 已取消（v10.2.5）：旧前端传来忽略，不存不生效、不触发重载
        allowed = {"bypass", "tests", "sub_interval", "region_groups", "ipv6", "watchdog", "tg_token", "tg_chat",
                   "log_limit", "gh_proxy", "gh_token", "gh_mode"}
        if "gh_proxy" in b:
            b["gh_proxy"] = str(b["gh_proxy"] or "").strip()
            if b["gh_proxy"] and not re.match(r"^https?://[\\w.\\-:]+/?$", b["gh_proxy"]):
                return self.send(400, {"message": "GitHub 加速地址格式应为 https://ghfast.top/"})
            if b["gh_proxy"] and not b["gh_proxy"].endswith("/"):
                b["gh_proxy"] += "/"
        if "gh_token" in b:  # 打码的 Token 原样提交回来 = 没改；ghp_… / github_pat_… 只含字母数字下划线
            b["gh_token"] = unmask(str(b["gh_token"] or "").strip(), load().get("gh_token"), mask_secret)
            if b["gh_token"] and not re.match(r"^[A-Za-z0-9_]{20,255}$", b["gh_token"]):
                return self.send(400, {"message": "GitHub Token 格式不对，应为 ghp_ 或 github_pat_ 开头的一串字母数字"})
        if "tg_token" in b:  # 打码的 token 原样提交回来 = 没改
            b["tg_token"] = unmask(b["tg_token"], load().get("tg_token"), mask_secret)
        if "log_limit" in b and b["log_limit"] not in (1, 2, 5, 10, 20):
            return self.send(400, {"message": "日志上限只能是 1 / 2 / 5 / 10 / 20 MB"})
        try:  # 形状校验：残缺的绕过设备 / 延迟站点直接 400，不写进 data.json
            new = clean_fields(b, allowed)
        except ValueError as e:
            return self.send(400, {"message": str(e)})
        warnings = []
        if new.get("bypass"):
            warnings.append("honk 版不支持绕过设备：名单已保存但不生效")
        def _apply(d):
            d.update(new)
            if "home_geo" in extra:
                if extra["home_geo"] is None:
                    d.pop("home_geo", None)
                else:
                    d["home_geo"] = extra["home_geo"]
            if "block_bypass" in extra:
                dc = dns_cfg(d)
                dc["block_bypass"] = extra["block_bypass"]
                d["dns"] = dc
        test = load()
        _apply(test)
        err = probe_data(test)
        if err:
            return self.send(400, {"message": err})
        prev = update(_apply)
        msg = "已保存"
        # ipv6/block_bypass 都要重生成才生效；bypass 保留原有重载触发兼容旧前端（配置无变化时不重启核心）
        if (set(new) & {"sub_interval", "region_groups", "ipv6", "bypass"}) or "block_bypass" in extra:
            ok, msg = reload_core(prev)
            if not ok:
                return self.send(500, {"message": msg, "warnings": warnings})
            warnings += [w for w in last_warnings() if w not in warnings]
        if "watchdog" in b and not b["watchdog"]:
            WD["status"] = "off"
        return self.send(200, {"message": msg, "warnings": warnings})

    @api_route("/api/https", "PUT")
    def api_https_put(self, m, p, b, q):
        on = bool(b.get("enable"))
        if on and not (os.path.isfile(CERT) and os.path.isfile(KEY)):
            ok, out = gen_cert()
            if not ok:
                return self.send(500, {"message": "生成证书失败（需要 openssl）：" + out[-200:]})
        update(lambda d: d.update(https=on))
        restart_self()
        return self.send(200, {"message": "面板将以 " + ("HTTPS" if on else "HTTP") + " 重启", "scheme": "https" if on else "http"})

    @api_route("/api/tg/test", "POST")
    def api_tg_test_post(self, m, p, b, q):
        d = load()
        if "tg_token" in b:
            d.update(tg_token=unmask(b.get("tg_token", ""), d.get("tg_token"), mask_secret), tg_chat=b.get("tg_chat", ""))
        if not str(d.get("tg_token") or "").strip() or not str(d.get("tg_chat") or "").strip():
            # 没填 Token / Chat ID 是请求的问题，不是服务端出错：回 400（以前经 reply 回 500）
            return self.send(400, {"message": "未配置 Telegram：请先填写 Bot Token 和 Chat ID"})
        return self.reply(*tg_send("✅ 测试消息：通知已配置成功", d))


    @api_route("/api/geo-traffic", "GET")
    def api_geo_traffic(self, m, p, b, q):
        return self.send(200, geo_traffic((parse_qs(q or "").get("range") or ["24h"])[0]))

    @api_route("/api/device-traffic", "GET")
    def api_device_traffic(self, m, p, b, q):
        return self.send(200, device_traffic())

    @api_route("/api/delay-history", "GET")
    def api_delay_history(self, m, p, b, q):
        return self.send(200, delay_history())

    @api_route("/api/ui-layout", "GET")
    def api_ui_layout_get(self, m, p, b, q):
        return self.send(200, read_json(UI_LAYOUT_FILE, {}) or {})

    @api_route("/api/ui-layout", "POST")
    def api_ui_layout_post(self, m, p, b, q):
        if isinstance(b, dict):
            keep={k:str(v)[:200000] for k,v in b.items() if k in ("shunt_ov_layout","mp_skin","mp_theme","mp_layout","mp_bg","shunt_ov_group")}
            write_json(UI_LAYOUT_FILE, keep)
        return self.send(200, {"ok": True})

    @api_route("/api/backup", "GET")
    def api_backup_get(self, m, p, b, q):
        d = load()
        out = {k: v for k, v in d.items()
               if k not in ("secret", "panel_password", "panel_session_revoked", "gh_token")}  # 密码哈希 / 会话撤销名单 / GitHub Token 不导出
        # ui-layout 不在 data.json 里：以前导出 JSON 必丢布局。带上它，导入端写回 UI_LAYOUT_FILE
        out["ui_layout"] = read_json(UI_LAYOUT_FILE, {}) or {}
        out["_export_note"] = ("未导出（导入时保留本机现值）：面板密码、GitHub Token、核心 secret；"
                               "https / allow_hosts / allow_public / update_channel / ui_layout 已包含在导出中")
        return self.send(200, out)

    @api_route("/api/backup/list", "GET")
    def api_backup_list(self, m, p, b, q):
        from . import backup as backup_mod
        return self.send(200, {"backups": backup_mod.list()})

    @api_route("/api/backup/create", "POST")
    def api_backup_create(self, m, p, b, q):
        from . import backup as backup_mod
        ok, name = backup_mod.create()
        return self.send(200 if ok else 500, {"ok": ok, "name": name if ok else "",
                                              "message": name if ok else "备份失败：%s" % name})

    @api_route("/api/backup/restore", "POST")
    def api_backup_restore(self, m, p, b, q):
        # 与面板在线更新 / 内核更新互斥：以前恢复不占忙标志，与在线更新同时进行时两边交替覆盖 server.py / index.html，
        # 可能留下新旧混合的文件；内核替换到一半时恢复又会 restart_self 重启面板
        if not upd_begin("panel"):
            return self.send(409, {"message": upd_busy_msg()})
        try:
            code, obj = self._backup_restore(b)
        finally:
            UPD_STATE["busy"] = False
        # 先放开忙标志再回应：以前在 finally 之前就发出了响应，前端紧接着再点（或连点两个备份）会偶尔被误报 409「面板正在更新」
        return self.send(code, obj)

    def _backup_restore(self, b):
        from . import backup as backup_mod
        st = {}

        def check(raw):
            """与「恢复设置」相同的校验：CLEANERS 形状校验 → 订阅名冲突自动改名 → 补默认值 / 迁移 → 试生成配置。
            当前的 core / secret 保留（切换内核与控制密钥不随备份回退）"""
            if not isinstance(raw, dict):
                raise ValueError("data.json 不是 JSON 对象")
            vals = clean_fields(raw, RESTORE_KEYS)
            d = copy.deepcopy(raw)
            d.update(vals)
            if "subs" in vals:
                d["subs"], st["renames"] = rename_sub_clashes(vals["subs"])
                d["custom_groups"] = rename_sub_refs(d.get("custom_groups"), st["renames"])
            try:
                normalize(d)
            except Exception as e:
                raise ValueError(f"{type(e).__name__}: {e}"[:300])
            cur = load()
            for k in ("core", "secret"):
                d[k] = cur[k]
            d.pop("panel_password", None)  # 面板密码也保留当前的：快照里的旧密码 / 没有密码都不带回来
            if cur.get("panel_password"):
                d["panel_password"] = cur["panel_password"]
            # 会话撤销名单同样保留当前的：恢复旧备份不能让已登出的令牌复活
            d.pop("panel_session_revoked", None)
            if cur.get("panel_session_revoked"):
                d["panel_session_revoked"] = cur["panel_session_revoked"]
            err = probe_data(d)
            if err:
                raise ValueError(err)
            return d

        def apply(new):
            def fn(d):
                keep = {k: d[k] for k in ("core", "secret") if k in d}
                d.clear()
                d.update(copy.deepcopy(new))
                d.update(keep)
            st["prev"] = update(fn)

        ok, msg = backup_mod.restore(str(b.get("name") or "").strip(), check_data=check, apply_data=apply)
        restored = ok  # 程序文件（server.py / index.html）已换成备份里的版本
        if ok and "prev" in st:
            note = sub_refetch(sub_caches_sync(st["prev"], load()))
            if note:
                msg += note.lstrip("；") + "；"
            ab_compose(load())
            rok, rmsg = reload_core(st["prev"])
            msg += ("核心已重载：" if rok else "设置已撤销：") + rmsg
            ok = rok
        if restored:
            # index.html 按文件修改时间立即换成备份版本，正在运行的却还是当前的 server.py：不重启就是新旧前后端混跑。
            # 以前要用户自己重启面板，前端的「是否现在重启」又判断了后端从不返回的 j.ok，从来不会出现
            restart_self()
            msg += "；面板正在重启"
        # 程序文件已换（面板要重启）时也回 200，前端据 restart 刷新页面；ok=False 表示设置部分已撤销（见 message）
        return (200 if ok or restored else 500, {"message": msg + renames_note(st.get("renames")), "ok": ok, "restart": restored})

    @api_route("/api/backup/delete", "POST")
    def api_backup_delete(self, m, p, b, q):
        from . import backup as backup_mod
        ok, msg = backup_mod.delete(str(b.get("name") or "").strip())
        if not ok and msg in ("非法文件名", "不是有效的备份文件", "备份不存在"):  # 参数问题返回 400 / 404，不是 500
            return self.send(404 if msg == "备份不存在" else 400, {"message": msg})
        return self.reply(ok, msg)

    @api_route("/api/health/status", "GET")
    def api_health_status(self, m, p, b, q):
        from . import health as health_mod
        return self.send(200, {"running": health_mod.HEALTH_STATE["running"],
                               "last_run": health_mod.HEALTH_STATE["last_run"],
                               "total": health_mod.HEALTH_STATE["total"],
                               "checked": health_mod.HEALTH_STATE["checked"],
                               "cfg": health_mod.health_cfg(),
                               "records": health_mod.get_records()})

    @api_route("/api/health/check", "POST")
    def api_health_check(self, m, p, b, q):
        from . import health as health_mod
        ok = health_mod.run_check_bg()
        return self.send(200, {"ok": ok, "message": "已开始检查" if ok else "检查正在进行中"})

    @api_route("/api/health/unhide", "POST")
    def api_health_unhide(self, m, p, b, q):
        from . import health as health_mod
        name = str(b.get("node_id") or "").strip()
        ok = health_mod.unhide(name) if name else False
        if not ok:  # 404 而不是 500：不是服务器内部错误
            return self.send(404, {"message": "节点不存在"})
        return self.reply(True, "已取消隐藏")

    @api_route("/api/health/cfg", "PUT")
    def api_health_cfg(self, m, p, b, q):
        from . import health as health_mod
        cfg = health_mod.health_cfg()
        if "enabled" in b:
            cfg["enabled"] = bool(b["enabled"])
        if "time" in b:
            t = str(b["time"]).strip()
            if not re.fullmatch(r"([01]\\d|2[0-3]):[0-5]\\d", t):
                return self.send(400, {"ok": False, "message": "时间格式应为 HH:MM"})
            cfg["time"] = t
        for k in ("warn_days", "hide_days"):
            if k in b:
                try:
                    v = int(b[k])
                    if v < 1 or v > 30:
                        raise ValueError
                    cfg[k] = v
                except (ValueError, TypeError):
                    return self.send(400, {"ok": False, "message": f"{k} 应为 1-30 的整数"})
        if cfg["warn_days"] >= cfg["hide_days"]:
            return self.send(400, {"ok": False, "message": "标红天数应小于隐藏天数"})
        health_mod.save_health_cfg(cfg)
        return self.send(200, {"ok": True, "cfg": cfg})

    @api_route("/api/restore", "POST")
    def api_restore_post(self, m, p, b, q):
        try:  # 恢复残缺 / 旧格式的备份：任何一项形状不对都整体拒绝，不写进 data.json
            vals = clean_fields(b, RESTORE_KEYS)
        except ValueError as e:
            return self.send(400, {"message": "备份内容无效：" + str(e)})
        # RESTORE_KEYS 之外以前被静默丢弃的字段：逐个校验后一并恢复，丢什么不再无提示
        extra, extra_warn = {}, []
        try:
            if "https" in b:
                if not isinstance(b["https"], bool):
                    raise ValueError("https 应为 true / false")
                extra["https"] = b["https"]
                if b["https"] and not (os.path.isfile(CERT) and os.path.isfile(KEY)):
                    extra_warn.append("备份里开启了 HTTPS 但本机没有证书：已保存设置，生成证书前面板仍以 HTTP 运行")
            if "allow_public" in b:
                if not isinstance(b["allow_public"], bool):
                    raise ValueError("allow_public 应为 true / false")
                extra["allow_public"] = b["allow_public"]
                if b["allow_public"] and not auth_on():
                    extra_warn.append("备份里允许外网访问但本机没设面板密码：强烈建议立即设置密码")
            if "allow_cgnat" in b:
                if not isinstance(b["allow_cgnat"], bool):
                    raise ValueError("allow_cgnat 应为 true / false")
                extra["allow_cgnat"] = b["allow_cgnat"]
            if "allow_hosts" in b:
                hosts = b["allow_hosts"]
                if not isinstance(hosts, list) or len(hosts) > 50 or any(
                        not isinstance(h, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.\\-]{0,252}", h.strip()) for h in hosts):
                    raise ValueError("allow_hosts 应为域名列表")
                extra["allow_hosts"] = [h.strip().lower() for h in hosts]
            if "update_channel" in b:
                if b["update_channel"] not in CHANNELS:
                    raise ValueError("update_channel 不是已知更新通道")
                extra["update_channel"] = b["update_channel"]
                if b["update_channel"] != "honk":  # 旧备份带入非 honk 通道：如实恢复但警告，前端显示后可改回
                    extra_warn.append("备份里的更新通道是" + _CHANNEL_NAMES.get(b["update_channel"], b["update_channel"])
                                      + f"（{b['update_channel']}），不是 honk 通道：面板更新将按该通道检查、"
                                      "收不到 honk 版更新，请到「面板更新」把通道改回 honk 版")
            ui_layout = b.get("ui_layout")
            if ui_layout is not None and not isinstance(ui_layout, dict):
                raise ValueError("ui_layout 应为 JSON 对象")
        except ValueError as e:
            return self.send(400, {"message": "备份内容无效：" + str(e)})
        if not vals and not extra and not ui_layout:
            return self.send(400, {"message": "备份内容无效：没有可恢复的设置"})
        renames = []
        if "subs" in vals:  # 订阅名只差符号会共用同一个节点缓存文件：自动改名
            vals["subs"], renames = rename_sub_clashes(vals["subs"])
            if "custom_groups" in vals:  # 自定义组勾选的订阅节点跟着改指新订阅名
                vals["custom_groups"] = rename_sub_refs(vals["custom_groups"], renames)

        def apply_backup(d):
            d.update(copy.deepcopy(vals))
            d.update(copy.deepcopy(extra))
            if renames and "custom_groups" not in vals:  # 备份里没有自定义组：沿用的现有组里勾选的订阅节点也跟着改指新订阅名
                d["custom_groups"] = rename_sub_refs(d.get("custom_groups"), renames)
            migrate_names(d)  # 旧版备份里的地区组名自动换成新名称
        test = load()
        apply_backup(test)
        err = probe_data(test)
        if err:
            return self.send(400, {"message": "备份内容无效：" + err})
        prev = update(apply_backup)
        if isinstance(ui_layout, dict) and ui_layout:
            keep = {k: str(v)[:200000] for k, v in ui_layout.items()
                    if k in ("shunt_ov_layout", "mp_skin", "mp_theme", "mp_layout", "mp_bg", "shunt_ov_group")}
            if keep:
                write_json(UI_LAYOUT_FILE, keep)
        note = sub_refetch(sub_caches_sync(prev, load()))
        ab_compose(load())
        ok, msg = reload_core(prev)  # reload 各路径已 sync_mode 对账恢复后的模式
        warnings = list(extra_warn)
        if ok:
            # 旧备份里的不支持规则类型不拒绝恢复（兼容），但明确提示哪些不会生效
            errs, warns = validate_rules([r for r in load().get("rules") or [] if isinstance(r, str)], load())
            warnings += errs + warns + [w for w in last_warnings() if w not in errs + warns]
            if load().get("bypass"):
                warnings.append("备份里的绕过设备名单在 honk 版不生效")
        return self.send(200 if ok else 500,
                         {"message": ("已恢复，" if ok else "") + msg + renames_note(renames) + (note if ok else ""),
                          "warnings": warnings, "core_mode": core_mode(max_age=0)})

    @api_route("/api/logticket", "POST")
    def api_logticket_post(self, m, p, b, q):
        return self.send(200, {"ticket": ticket_new()})
'''
_SRC['shunt.webapi_native'] = '''"""HTTP 接口：honk 原生接口相关（按出站统计、流量 / 内存历史、DNS 缓存、geodata 元数据）、
一键暂停 / 恢复代理、已应用配置版本（honk 快照）回滚。类 NativeAPI 由 webapi.H 继承"""
import json, math, os, re, threading, time

from .data import HISTORY_SKIP, load, migrate_names, update
from .core import core_mode, last_warnings, reload_core
from .corehttp import core
from .ruletest import clean_target
from .webapi_base import api_route, apply_mode_api, sub_caches_sync, sub_refetch

# ---- Native 统计容错（v10.3.14）：核心畸形响应单项降级、短缓存 + 并行，单项不拖垮整卡 ----
_NATIVE_STATS_TTL = 10.0        # 成功/部分成功缓存秒数（统计页 30 秒轮询，多 tab 共用一份）
_NATIVE_STATS_ERR_TTL = 5.0     # 全失败短缓存：核心挂起时不让每个 tab 都去撞内核限流
_NATIVE_STATS_WAIT = 6.0        # 三项并行总等待上限（单项核心超时 5 秒，串行最坏 15 秒）
_NATIVE_STATS_CACHE = {"t": 0.0, "ttl": 0.0, "v": None}
_NATIVE_STATS_LOCK = threading.Lock()
_NATIVE_NODES_CACHE = {"t": 0.0, "v": None}
_NATIVE_NODES_LOCK = threading.Lock()


def _native_cache_clear():
    with _NATIVE_STATS_LOCK:
        _NATIVE_STATS_CACHE.update(t=0.0, ttl=0.0, v=None)
    with _NATIVE_NODES_LOCK:
        _NATIVE_NODES_CACHE.update(t=0.0, v=None)


def _native_sanitize(v, _depth=0):
    """核心 JSON 清洗：非有限数（Infinity/NaN，json.loads 会放行）/负数/巨数一律钳制，
    字符串截断、容器限深限宽。统计口径都是非负计数，负数只可能是畸形响应"""
    if v is None or isinstance(v, bool):
        return v
    if isinstance(v, int):
        return min(max(v, 0), 1 << 62)
    if isinstance(v, float):
        if not math.isfinite(v):
            return 0
        return min(max(v, 0.0), float(1 << 62))
    if isinstance(v, str):
        return v[:500]
    if _depth >= 6:
        return None
    if isinstance(v, dict):
        return {str(k)[:120]: _native_sanitize(x, _depth + 1) for k, x in list(v.items())[:200]}
    if isinstance(v, (list, tuple)):
        return [_native_sanitize(x, _depth + 1) for x in list(v)[:500]]
    return str(v)[:500]


def _native_one(fn):
    """单项统计：异常/畸形形状只降级这一项，绝不冒泡成整端点 500"""
    try:
        ok, r = fn()
    except Exception as e:  # counters 为 list、Infinity 计数等畸形响应都在这里兜住
        return {"error": f"核心返回了无法解析的统计数据（{type(e).__name__}），该项已跳过"}
    if not ok:
        return {"error": str(r)[:300] if r else "核心未返回该项统计"}
    if not isinstance(r, dict):
        return {"error": "核心返回的统计形状无法识别，该项已跳过"}
    return _native_sanitize(r)


def _native_stats_cached(fns):
    now = time.monotonic()
    with _NATIVE_STATS_LOCK:
        if _NATIVE_STATS_CACHE["v"] is not None and now - _NATIVE_STATS_CACHE["t"] < _NATIVE_STATS_CACHE["ttl"]:
            return _NATIVE_STATS_CACHE["v"]
    from concurrent.futures import ThreadPoolExecutor, wait  # 惰性导入：concurrent.futures 不进面板启动常驻
    out = {}
    pool = ThreadPoolExecutor(max_workers=len(fns))
    try:
        futs = {pool.submit(_native_one, fn): key for key, fn in fns}
        done, pending = wait(futs, timeout=_NATIVE_STATS_WAIT)
        for fut in done:
            out[futs[fut]] = fut.result()
        for fut in pending:  # 超时项单独降级，其余照常返回；后台线程跑完即弃，不堵请求
            out[futs[fut]] = {"error": "核心统计响应超时，该项已跳过"}
    finally:
        pool.shutdown(wait=False)
    out = {key: out[key] for key, _ in fns}
    ttl = _NATIVE_STATS_ERR_TTL if all("error" in v for v in out.values()) else _NATIVE_STATS_TTL
    with _NATIVE_STATS_LOCK:
        _NATIVE_STATS_CACHE.update(t=time.monotonic(), ttl=ttl, v=out)
    return out


def _native_rows(j, *keys):
    """核心列表形状容错：裸 list / {nodes|items|data|...: [...]} / {id: {...}} 映射都认"""
    if isinstance(j, list):
        return [x for x in j if isinstance(x, dict)]
    if isinstance(j, dict):
        for k in keys:
            v = j.get(k)
            if isinstance(v, list):
                return [x for x in v if isinstance(x, dict)]
            if isinstance(v, dict):
                return [dict(x, id=x.get("id") or kk) for kk, x in v.items() if isinstance(x, dict)]
        # {id: node} 映射形状（值全是 dict 且带 name/id）
        vals = [v for v in j.values() if isinstance(v, dict)]
        if vals and len(vals) == len(j) and all(("name" in v or "id" in v) for v in vals):
            return [dict(v, id=v.get("id") or k) for k, v in j.items()]
    return None


def _native_time_key(v):
    """history 排序键：ISO 字符串 / epoch 秒 / epoch 毫秒统一成可比 float，认不出排最后"""
    if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v):
        return float(v) / 1000.0 if v > 1e12 else float(v)
    if isinstance(v, str):
        s = v.strip()
        try:
            f = float(s)
            return f / 1000.0 if f > 1e12 else f
        except ValueError:
            pass
        try:
            from datetime import datetime
            return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
        except ValueError:
            return float("inf")
    return float("inf")


def _native_latency(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(f) or f < 0:
        return None
    return int(round(min(f, 1e9)))


def _native_probe_rows(j):
    """节点详情 health/history 形状容错：health 可为 list / 单 dict / {transport: {...}}，
    history 可为 list / {k: {...}}；字段名 observed_at|at|time、latency_ms|latency|delay 都认"""
    if not isinstance(j, dict):
        return []
    health = j.get("health")
    if isinstance(health, dict):
        health = [dict(v, transport=v.get("transport") or k) if isinstance(v, dict) else v
                  for k, v in health.items()] if health and not health.get("history") else [health]
    rows = []
    for h in health or []:
        if not isinstance(h, dict):
            continue
        hist = h.get("history")
        if isinstance(hist, dict):
            hist = list(hist.values())
        for x in hist or []:
            if not isinstance(x, dict):
                continue
            at = x.get("observed_at", x.get("at", x.get("time", x.get("timestamp"))))
            lat = _native_latency(x.get("latency_ms", x.get("latency", x.get("delay", x.get("ms")))))
            rows.append({"at": at if isinstance(at, (str, int, float)) else None,
                         "latency_ms": lat,
                         "transport": str(h.get("transport") or x.get("transport") or "")[:20]})
    return rows


class NativeAPI:
    """路由处理方法：@api_route 在类定义时登记到 ROUTES，方法里的 self 是 webapi.H 的实例"""

    @api_route("/api/honk/outbounds", "GET")
    def api_honk_outbounds(self, m, p, b, q):
        from .honknative import outbound_stats
        r = _native_one(outbound_stats)  # 畸形计数（Infinity 等）降级 503，不 500
        return self.send(503 if "error" in r else 200, {"message": r["error"]} if "error" in r else r)

    @api_route("/api/honk/native-stats", "GET")
    def api_honk_native_stats(self, m, p, b, q):
        """Native API 统计聚合（beta.8）：DNS 统计 / 用量 / 每规则字节。三项并行 + 短缓存，
        单项畸形/超时/失败只降级该项（{"error": ...}），整端点不 500、不串行等 15 秒"""
        from .honknative import dns_stats, rule_bytes, usage
        return self.send(200, _native_stats_cached((("dns", dns_stats), ("usage", usage), ("rules", rule_bytes))))

    @api_route("/api/honk/probe-history", "GET")
    def api_honk_probe_history(self, m, p, b, q):
        """节点探测历史：/nodes 形状容错（list/dict/映射）、重名节点合并去重、history 按时间排序。
        以前只认 {nodes:[...]} 一种形状且取第一个重名，核心换形状就整功能死、重名串话"""
        from urllib.parse import parse_qs, quote
        from .honknative import native, native_err
        name = (parse_qs(q or "").get("name") or [""])[0][:200]
        if not name:
            return self.send(400, {"message": "缺节点名"})
        with _NATIVE_NODES_LOCK:
            cached = _NATIVE_NODES_CACHE["v"] if time.monotonic() - _NATIVE_NODES_CACHE["t"] < 10 else None
        if cached is not None:
            rows = cached
        else:
            code, j = native("GET", "/nodes", timeout=3)
            rows = _native_rows(j, "nodes", "items", "data", "results") if code == 200 else None
            if rows is None:
                return self.send(503, {"message": native_err(code, j) if code != 200 else "核心返回的节点列表形状无法识别"})
            with _NATIVE_NODES_LOCK:
                _NATIVE_NODES_CACHE.update(t=time.monotonic(), v=rows)
        ids = []
        for n in rows:
            if str(n.get("name") or n.get("tag") or n.get("label") or "") == name:
                nid = str(n.get("id") or n.get("node_id") or n.get("tag") or "")
                if nid and nid not in ids:
                    ids.append(nid)
        if not ids:
            return self.send(503, {"message": f"核心里找不到节点「{name}」"})
        ids = ids[:8]  # 重名再多也只查前 8 个，防撞内核限流

        def _detail(nid):
            code, j = native("GET", f"/nodes/{quote(nid, safe='')}", timeout=3)
            return nid, code, j
        hist, warnings = [], []
        if len(ids) == 1:
            results = [_detail(ids[0])]
        else:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=len(ids)) as pool:
                results = list(pool.map(_detail, ids))
        for nid, code, j in results:
            if code != 200 or not isinstance(j, dict):
                warnings.append(f"重名节点 {nid} 的探测历史读取失败（{native_err(code, j)}）")
                continue
            hist.extend(_native_probe_rows(j))
        if not hist and warnings and len(warnings) == len(results):
            return self.send(503, {"message": warnings[0]})
        seen, uniq = set(), []
        for x in hist:  # 重名合并后同一条探测可能重复出现，去重
            k = (str(x["at"]), x["latency_ms"], x["transport"])
            if k not in seen:
                seen.add(k)
                uniq.append(x)
        uniq.sort(key=lambda x: _native_time_key(x["at"]))
        out = {"name": name, "history": uniq[-10:]}
        if len(ids) > 1:
            out["duplicates"] = len(ids)
        if warnings:
            out["warnings"] = warnings
        return self.send(200, out)

    @api_route("/api/honk/history", "GET")
    def api_honk_history(self, m, p, b, q):
        from .honknative import history
        r = _native_one(lambda: history(600))
        return self.send(503 if "error" in r else 200, {"message": r["error"]} if "error" in r else r)

    @api_route("/api/honk/geodata", "GET")
    def api_honk_geodata(self, m, p, b, q):
        from .honknative import geodata_info
        r = _native_one(geodata_info)
        if "error" in r:
            return self.send(503, {"message": r["error"]})
        rows = []
        for a in r.get("assets") if isinstance(r.get("assets"), list) else []:
            if isinstance(a, dict):
                try:
                    size = int(a.get("size_bytes") or 0)
                except (TypeError, ValueError, OverflowError):
                    size = 0
                rows.append({"kind": str(a.get("kind") or ""), "size": size, "modified": a.get("modified_at"),
                             "sha256": str(a.get("sha256") or "")[:12], "source": str(a.get("source_redacted") or "")})
        return self.send(200, {"assets": rows})

    @api_route("/api/honk/dnscache", "GET")
    def api_honk_dnscache(self, m, p, b, q):
        from urllib.parse import parse_qs
        from .honknative import dns_cache
        qs = parse_qs(q or "")
        dom = clean_target((qs.get("domain") or [""])[0])[:253]
        r = _native_one(lambda: dns_cache(dom, 200))
        return self.send(503 if "error" in r else 200, {"message": r["error"]} if "error" in r else r)

    @api_route("/api/honk/dnscache", "DELETE", "POST")
    def api_honk_dnscache_del(self, m, p, b, q):
        """删单条（id）/ 某域名全部（name）/ 清空（all）"""
        from .honknative import dns_cache_delete
        if b.get("all"):
            code, _ = core("POST", "/cache/dns/flush")
            return self.reply(code < 300, "DNS 缓存已清空" if code < 300 else f"清空失败（HTTP {code}）")
        ok, msg = dns_cache_delete(str(b.get("id") or ""), clean_target(str(b.get("name") or "")))
        return self.reply(ok, msg)

    @api_route("/api/pause", "GET")
    def api_pause_get(self, m, p, b, q):
        d = load()
        cm = core_mode()
        return self.send(200, {"paused": bool(d.get("pause_prev")), "mode": d.get("mode") or "rule",
                               "prev": d.get("pause_prev") or "", "core_mode": cm,
                               "mode_mismatch": bool(cm and cm != (d.get("mode") or "rule"))})

    @api_route("/api/pause", "POST")
    def api_pause_post(self, m, p, b, q):
        """一键暂停代理：记住当前模式、切到直连（核心不停、局域网不断，DNS 与广告拦截照常）；恢复时回到原模式。
        honk 的原生暂停 / 恢复接口在 beta.7 未开放（404 capability_not_supported），这里用运行时模式切换实现，不重启核心"""
        on = bool(b.get("on"))
        cur = load()
        if on and cur.get("pause_prev"):
            # 已暂停再点：先复核核心实际模式。面板记着暂停、核心却漂回 rule/global（重启恢复旧模式等）
            # 时以前直接假成功，流量其实还在走代理；不一致就重新切 direct，切不动如实 502
            cm = core_mode(max_age=0)
            if cm == "direct":
                return self.send(200, {"message": "代理已经是暂停状态", "mode": "direct",
                                       "core_mode": cm, "paused": True})
            ok, warnings = apply_mode_api("direct")
            if not ok:
                return self.send(502, {"message": "；".join(warnings) or "核心模式复核失败，暂停未生效",
                                       "warnings": warnings, "mode": cur.get("mode") or "direct",
                                       "core_mode": core_mode(max_age=0), "paused": True})
            return self.send(200, {"message": "代理已暂停（核心模式已复核并重新切到直连）", "warnings": warnings,
                                   "mode": "direct", "core_mode": core_mode(max_age=0), "paused": True})
        if on:
            prev_mode = cur.get("mode") if cur.get("mode") in ("rule", "global") else "rule"
            prev = update(lambda d: d.update(mode="direct", pause_prev=prev_mode))
            target = "direct"
        else:
            target = cur.get("pause_prev") or (cur.get("mode") if cur.get("mode") in ("rule", "global") else "rule")
            prev = update(lambda d: (d.update(mode=target), d.pop("pause_prev", None)))
        ok, msg = reload_core(prev)
        warnings = []
        if ok:
            ok, warnings = apply_mode_api(target)
            msg = msg if ok else "；".join(warnings)
        if not ok:
            # PATCH 失败回滚落盘：以前 mode/pause_prev 已写盘，面板显示暂停、核心还在原模式
            def _revert(d):
                d["mode"] = cur.get("mode") or "rule"
                if cur.get("pause_prev"):
                    d["pause_prev"] = cur["pause_prev"]
                else:
                    d.pop("pause_prev", None)
            update(_revert)
            return self.send(502, {"message": msg, "warnings": warnings,
                                   "mode": cur.get("mode") or "rule", "core_mode": core_mode(max_age=0),
                                   "paused": bool(cur.get("pause_prev"))})
        return self.send(200, {"message": "代理已暂停：所有设备临时直连（核心未停，DNS 与广告拦截照常，点「恢复代理」回到原来的模式）" if on
                               else f"代理已恢复（{ {'rule': '规则', 'global': '全局'}.get(target, target) }模式）",
                               "warnings": warnings, "mode": target, "core_mode": core_mode(max_age=0),
                               "paused": bool(on)})

    @api_route("/api/honk/snapshots", "GET")
    def api_honk_snapshots(self, m, p, b, q):
        from .honk import honk_deadman_state, honk_snapshots
        try:
            snaps = honk_snapshots()
        except Exception:  # 畸形 meta.time 等打崩列表接口时降级为空列表，不 500
            snaps = []
        rows = []
        for x in snaps[:15] if isinstance(snaps, list) else []:
            if not isinstance(x, dict) or not x.get("id"):
                continue
            t = x.get("time")
            rows.append({"id": str(x["id"])[:120],
                         "time": int(t) if isinstance(t, (int, float)) and math.isfinite(t) and t > 0 else 0,
                         "label": str(x.get("label") or "")[:60]})
        try:
            dm = honk_deadman_state()
        except Exception:
            dm = {}
        # score 配额汇总数据字段：只切个别组 score、其余组仍周期检查时面板据此提示
        # （warnings 已含汇总文案）；核心无应答为空汇总，不拖垮快照列表
        from .latency import score_quota_summary
        return self.send(200, {"snapshots": rows, "deadman": _native_sanitize(dm) if isinstance(dm, dict) else {},
                               "score_quota": score_quota_summary()})

    @api_route("/api/honk/snapshots", "POST")
    def api_honk_snapshot_restore(self, m, p, b, q):
        """回滚到某次应用前的配置：取快照里的 data.json（面板设置）按配置快照的规则恢复并重新生成、校验、应用。
        只恢复 config.dae 没用：面板下次保存会按当前 data.json 重新生成，回滚就被覆盖了"""
        from .honk import _honk_snap_dir
        if b.get("action") == "create":  # 手动保存快照（改大设置前先存一份，保留最近 15 份）
            from .honk import honk_snapshot
            try:
                sid = honk_snapshot("手动保存")
            except Exception as e:
                return self.send(500, {"message": f"保存配置快照失败：{e}"})
            return self.send(200, {"message": f"已保存配置快照 {sid}", "id": sid})
        sid = str(b.get("id") or "")
        if not re.fullmatch(r"[A-Za-z0-9_.\\-]+", sid) or sid in (".", ".."):
            return self.send(400, {"message": "快照 id 无效"})
        folder = os.path.join(_honk_snap_dir(), sid)
        try:
            with open(os.path.join(folder, "data.json"), encoding="utf-8") as f:
                snap = json.load(f)
        except (OSError, ValueError):
            return self.send(404, {"message": "快照不存在或已损坏"})
        try:  # meta 畸形（手改/旧版损坏）不打崩回滚：时间未知照样能恢复 data
            with open(os.path.join(folder, "meta.json"), encoding="utf-8") as f:
                meta = json.load(f)
            if not isinstance(meta, dict):
                meta = {}
        except (OSError, ValueError):
            meta = {}
        if not isinstance(snap, dict) or not snap:
            return self.send(400, {"message": "这份快照没有面板设置可恢复"})

        def apply_snap(d):
            # HISTORY_SKIP 含安全字段（面板密码/会话撤销/TG token/外网开关等）：恢复保留
            # 当前值，不退旧密码、不复活已登出令牌，与 deadman 回滚同口径
            d.update({k: v for k, v in snap.items() if k not in HISTORY_SKIP and k != "pause_prev"})
            d.pop("pause_prev", None)  # 快照恢复后清掉当前暂停标记：以前残留，面板显示暂停、模式却是快照的
            migrate_names(d)
        prev = update(apply_snap)
        note = sub_refetch(sub_caches_sync(prev, load()))
        from .adblock import ab_compose
        ab_compose(load())
        ok, msg = reload_core(prev)  # reload 各路径已 sync_mode 对账回滚后的模式
        try:
            mt = int(float(meta.get("time")))
            when = time.strftime("%m-%d %H:%M", time.localtime(mt)) if 0 < mt < 4102444800 else "未知时间"
        except (TypeError, ValueError, OverflowError):
            when = "未知时间"
        warnings = last_warnings() if ok else []
        if ok:  # 恢复后若 score 与周期检查组并存，汇总提示并入已有 warnings 通道
            from .latency import score_quota_warnings
            warnings += [w for w in score_quota_warnings() if w not in warnings]
        return self.send(200 if ok else 500, {"message": f"已回滚到 {when} 应用前的配置" + note if ok else msg,
                                              "warnings": warnings,
                                              "core_mode": core_mode(max_age=0)})
'''
_SRC['shunt.webapi'] = '''"""HTTP：请求处理类 H（连接 / 安全检查 / 路由分发）。各组接口在 webapi_nodes / webapi_subs / webapi_rules / webapi_sys，公共部分在 webapi_base"""
import gzip, ipaddress, json, os, re, shutil, socket, ssl, threading, time
from http.server import BaseHTTPRequestHandler
from collections import deque
from urllib.parse import parse_qs, unquote, urlparse

from .errlog import log_err
from . import share
from .base import MAX_BODY, upd_begin, upd_busy_msg
from .data import load
from .links import q1
from .groups import sub_provider_nodes
from .core import refresh_regions, reload_core
from .corehttp import core
from .subs import update_subs
from .groups import fake_providers
from .core_update import CORE_UPD, MANUAL_NOTE, core_alive, core_is_downgrade, core_job_start
from .sysopt import delay_test, favicon, svc_restart
from .notify import WD
from .latency import BG_FILE, bg_type, note_pick
from .unlock import unlock_test
from .logstream import LOG_Q_MAX, core_stream, stream_begin, stream_end, ticket_use
from .nodeprobe import BUSY_BODY, DELAY_CAP, UI_BUDGET, delay_capped, fill_group, group_slot, probe_nodes, probe_slot, tcp_probe_nodes
from .access import acl_cfg, host_name, host_ok, ip_is_cgnat, ip_is_lan
from .auth import auth_on, request_ok as auth_request_ok
from .static import MANIFEST, STATIC_TYPES, static_file
from .webapi_base import ROUTES, OPEN_GET, AUTH_OPEN
from .webapi_nodes import NodesAPI
from .webapi_subs import SubsAPI
from .webapi_rules import RulesAPI
from .webapi_sys import SysAPI
from .webapi_native import NativeAPI


class H(NodesAPI, SubsAPI, RulesAPI, SysAPI, NativeAPI, BaseHTTPRequestHandler):
    # HTTP/1.1 长连接：每秒的 /api/live 等轮询复用同一条 TCP / TLS 连接，不再每次握手。
    # 约定：每个响应都带准确的 Content-Length（204 / 304 无 body），流式响应发 Connection: close；
    # 请求体在路由前完整读掉，读不了的（超限、chunked）回应后关闭连接，避免残留字节被当成下一个请求
    protocol_version = "HTTP/1.1"
    timeout = 30  # 读请求/TLS 握手的超时：空闲的长连接 30 秒后关闭，卡住不发数据的连接不再永久占用线程（日志流只写不读，不受影响）
    _want_close = False  # 本次响应后关闭连接（end_headers 时补发 Connection: close）
    _started = False  # 本次响应的状态行是否已发出
    _raw = b""  # 本次请求已读入的请求体
    _body_bad = False  # 请求体是畸形 JSON（以前当空对象触发默认动作，如 pause 畸形=恢复代理、https 畸形=关 HTTPS）
    _cookie = ""  # 本次响应要下发的 Set-Cookie（登录 / 退出 / 改密码）

    def send_response(self, code, message=None):
        self._started = True
        super().send_response(code, message)

    def end_headers(self):
        if self._want_close and not self.close_connection:
            self.send_header("Connection", "close")  # send_header 会同时置 close_connection
        super().end_headers()

    def log_message(self, *a):
        pass

    def gzip_ok(self):
        # 解析 Accept-Encoding：gzip;q=0 是明确拒绝压缩，不能只看子串（v10.2.9 核实：
        # index.html 本就有 gzip+ETag+no-cache，测量时未带 Accept-Encoding 才显得未压缩）
        for part in (self.headers.get("Accept-Encoding") or "").split(","):
            name, _, params = part.strip().partition(";")
            if name.strip().lower() in ("gzip", "*"):
                q = params.replace(" ", "").lower()
                return not q.startswith("q=0") or q not in ("q=0", "q=0.0", "q=0.00", "q=0.000")
        return False

    def sec_headers(self):
        self.send_header("X-Frame-Options", "SAMEORIGIN")  # 防点击劫持
        if self._cookie:
            self.send_header("Set-Cookie", self._cookie)
            self._cookie = ""
        if isinstance(self.connection, ssl.SSLSocket):  # 启用 HTTPS 后才有意义
            self.send_header("Strict-Transport-Security", "max-age=31536000")

    def send(self, code, obj, ctype="application/json"):
        body = obj if isinstance(obj, bytes) else json.dumps(obj, ensure_ascii=False).encode()
        if code < 200 or code in (204, 304):  # 这些状态码不允许带 body：写了会污染长连接上的下一个响应
            self.send_response(code)
            self.send_header("Cache-Control", "no-store")
            self.sec_headers()
            self.end_headers()
            return
        zipped = len(body) > 1400 and ctype in ("application/json", "text/html", "text/plain") and self.gzip_ok()
        if zipped:  # 连接列表、节点列表等较大的 JSON 压缩后通常只有 1/5～1/10
            body = gzip.compress(body, 5)
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        if zipped:
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.sec_headers()
        self.end_headers()
        self.wfile.write(body)

    def send_static(self, name):
        f = static_file(name)
        if not f:
            return self.send(404, {"message": "not found"})
        raw, gz, etag, ctype = f
        inm = [x.strip().removeprefix("W/") for x in (self.headers.get("If-None-Match") or "").split(",")]
        if etag in inm or "*" in inm:  # 浏览器已有最新版本，不再传输（ETag 是内容哈希，面板更新后必变）
            self.send_response(304)
            self.send_header("ETag", etag)
            self.send_header("Cache-Control", "no-cache")
            self.sec_headers()
            self.end_headers()
            return
        body = gz if gz is not None and self.gzip_ok() else raw
        self.send_response(200)
        self.send_header("Content-Type", ctype + ("; charset=utf-8" if ctype.startswith("text/") else ""))
        if body is gz:
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("ETag", etag)
        # 页面每次打开都向服务器确认（未变化时只回 304），面板更新后立即生效；图标缓存 1 天
        self.send_header("Cache-Control", "no-cache" if name == "index.html" else "public, max-age=86400")
        self.sec_headers()
        self.end_headers()
        self.wfile.write(body)

    def pending_body(self):
        """请求声明的 body 长度；无法按长度读取（chunked 等）返回 -1，Content-Length 非法返回 -2"""
        te = (self.headers.get("Transfer-Encoding") or "").strip().lower()
        if te and te != "identity":
            return -1
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return -2
        return n if n >= 0 else -2

    def read_body(self):
        """把请求体完整读掉（长连接上不能留下未读字节）。返回错误响应已发出时为 False"""
        self._raw = b""
        n = self.pending_body()
        if n == 0:
            return True
        self._want_close = True  # 下面任何一条错误路径都不再复用这条连接
        if n == -1:
            self.send(411, {"message": "不支持分块传输的请求体，请带上 Content-Length"})
            return False
        if n == -2:
            self.send(400, {"message": "Content-Length 无效"})
            return False
        if n > MAX_BODY:  # 防止超大 body 耗尽路由器内存
            self.send(413, {"message": "请求体过大"})
            return False
        raw = self.rfile.read(n)
        if len(raw) < n:  # 客户端中途断开
            self.close_connection = True
            return False
        self._raw = raw
        self._want_close = False
        return True

    def body(self):
        self._body_bad = False
        if not self._raw:
            return {}
        try:
            return json.loads(self._raw)
        except Exception:
            self._body_bad = True  # api() 据此回 400，绝不把畸形 JSON 当空对象执行默认动作
            return {}

    def do_GET(self): self.route("GET")
    def do_POST(self): self.route("POST")
    def do_PUT(self): self.route("PUT")
    def do_DELETE(self): self.route("DELETE")
    def do_PATCH(self): self.route("PATCH")

    def deny(self, why):
        if self.path.startswith("/api/"):
            return self.send(403, {"message": why})
        from html import escape as html_escape
        html = ("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'>"
                "<title>Shunt</title><div style='font:15px/1.7 system-ui;max-width:640px;margin:40px auto;padding:0 16px'>"
                f"<h3>访问被拒绝</h3><p>{html_escape(why)}</p></div>")
        return self.send(403, html.encode(), "text/html")

    def guard(self, m, p):
        """返回拒绝原因；空串表示放行"""
        a = acl_cfg()
        ip = self.client_address[0]
        # 100.64.0.0/10 收紧：这是运营商 CGNAT 段（也含 Tailscale），不再无条件算局域网。
        # 设了面板密码（请求随后还要过登录校验）或显式 allow_cgnat 时才放行；无密码时拒绝，
        # 免得同 CGNAT 段的陌生设备无密码全管理员。192.168/10/172.16 等真局域网照旧无密码可用
        _cgnat = ip_is_cgnat(ip)
        _cgnat_ok = _cgnat and (auth_on() or bool(load().get("allow_cgnat")))  # 设了密码 / 显式放行才算可信来源
        if _cgnat and not a["public"] and not _cgnat_ok:
            return (f"你的地址 {ip} 在运营商 CGNAT 段（100.64.0.0/10），面板没有设置密码时不按局域网放行。"
                    "请先在局域网内打开面板设置密码（设置 → 通知与安全 → 面板密码），之后此段可凭密码访问；"
                    "Tailscale 用户也可先设密码再访问")
        if not a["public"] and not ip_is_lan(ip) and not _cgnat_ok:
            return (f"面板默认只允许局域网访问，你的地址 {ip} 不是局域网地址。确实需要从外网访问时，"
                    "在路由器上执行：python3 /opt/mihomo-panel/server.py --allow-public on（请同时用 --password 设置面板密码）")
        host = self.headers.get("Host") or ""
        if not host_ok(host):
            h = host_name(host)
            return (f"域名 {h} 不在允许列表（防止 DNS 重绑定攻击）。用 IP 访问，或在路由器上执行："
                    f"python3 /opt/mihomo-panel/server.py --allow-host {h}")
        if m not in ("GET", "HEAD") and p.startswith("/api/"):
            origin = self.headers.get("Origin")
            if origin and origin != "null" and urlparse(origin).netloc.lower() != host.lower():
                return "跨站请求已拒绝"
            if "X-Shunt" not in self.headers and "X-Token" not in self.headers:  # X-Token：兼容旧版脚本
                return "缺少 X-Shunt 请求头，跨站请求已拒绝（脚本调用接口请加上 -H 'X-Shunt: 1'）"
        if m in ("GET", "HEAD") and p.startswith("/api/") and p not in OPEN_GET:
            # GET 也要求请求头：机密接口（备份、配置、历史）之外，测速（下载 50 MB）、批量延迟 / 解锁 / DNS 泄露检测等
            # 都很耗资源，不能让局域网里任意网页用 <img src> 跨站触发。前端 api() 总会带 X-Shunt
            if "X-Shunt" not in self.headers and "X-Token" not in self.headers:
                return "缺少 X-Shunt 请求头，跨站请求已拒绝（脚本调用请加上 -H 'X-Shunt: 1'）"
        return ""

    def route(self, m):
        self._want_close, self._started, self._raw, self._cookie, self._body_bad = False, False, b"", "", False
        u = urlparse(self.path)
        p = u.path
        if m == "GET" and p.startswith("/share/"):  # 订阅分享（v9.2.0）：凭令牌只读，客户端带不了面板密码 / 请求头
            return self.share_get(p[len("/share/"):], u.query)
        why = self.guard(m, p)
        if why:
            if self.pending_body():  # 被拒绝的请求不读它的 body，回应后直接关闭连接
                self._want_close = True
            return self.deny(why)
        if p.startswith("/api/") and p not in AUTH_OPEN and not auth_request_ok(self.headers, self.client_address[0]):  # 设置了面板密码：要先登录（请求头密码与登录共用 IP 锁定）
            if self.pending_body():
                self._want_close = True
            return self.send(401, {"message": "未登录", "auth": True})
        if not self.read_body():
            return
        if m == "GET" and (p in ("/", "/index.html") or p.lstrip("/") in STATIC_TYPES):
            return self.send_static("index.html" if p == "/" else p.lstrip("/"))
        if m == "GET" and p == "/manifest.webmanifest":
            return self.send(200, json.dumps(MANIFEST, ensure_ascii=False).encode(), "application/manifest+json")
        if m == "GET" and p == "/bg":  # 背景图：CSS url() 无法带登录头，只读、不含敏感信息
            try:
                with open(BG_FILE, "rb") as f:
                    raw = f.read()
            except OSError:
                return self.send(404, {"message": "未设置背景图"})
            self.send_response(200)
            self.send_header("Content-Type", bg_type(raw[:32]) or "application/octet-stream")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "public, max-age=31536000, immutable")  # 前端用 ?v=修改时间 刷新
            self.end_headers()
            self.wfile.write(raw)
            return
        if not p.startswith("/api/"):
            return self.send(404, {"message": "not found"})
        if p == "/api/logstream" and m == "GET":  # EventSource 无法带自定义头，用 /api/logticket 换来的一次性票据
            qs = parse_qs(u.query)
            if not ticket_use(q1(qs, "ticket")):
                return self.send(401, {"message": "未登录"})
            return self.logstream(q1(qs, "level", default="info"))
        try:
            return self.api(m, p, u.query)
        except (BrokenPipeError, ConnectionResetError):
            raise
        except Exception as e:
            log_err(f"{m} {p}", e, tb=True)  # 堆栈只写服务端日志
            if self._started:  # 响应头已发出一半：无法再回 500，关闭连接让客户端知道响应不完整
                self.close_connection = True
                return
            return self.send(500, {"message": "内部错误"})

    def share_get(self, token, query):
        a = acl_cfg()
        _cgnat = ip_is_cgnat(self.client_address[0])
        _cgnat_ok = _cgnat and bool(load().get("allow_cgnat"))  # 分享带不了面板密码，只认显式 allow_cgnat
        if _cgnat and not a["public"] and not _cgnat_ok:
            return self.deny("订阅分享不向运营商 CGNAT 段（100.64.0.0/10）开放（与面板相同的收紧；Tailscale 需显式开启 allow_cgnat）")
        if not a["public"] and not ip_is_lan(self.client_address[0]) and not _cgnat_ok:  # 与面板相同：默认只给局域网（CGNAT 显式放行除外）
            return self.deny("订阅分享默认只允许局域网访问（面板打开「允许外网访问」后才能从外网订阅）")
        if self.pending_body():
            self._want_close = True
        code, body, ctype, head = share.serve(token.strip("/"), q1(parse_qs(query), "format", "fmt"), self.headers.get("User-Agent") or "")
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in head.items():
            self.send_header(k, v)
        self.sec_headers()
        self.end_headers()
        self.wfile.write(body)

    def logstream(self, level):
        if level not in ("debug", "info", "warning", "error"):
            level = "info"
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        self._want_close = True  # 事件流没有长度，结束即关闭连接
        self.end_headers()
        # 队列有上限：浏览器读得慢（手机切后台、弱网）时 wfile.write 阻塞，debug 级日志每秒上千行，
        # 以前 deque 不设上限会一直涨到面板 OOM；满了丢最旧的并告诉前端丢了多少
        q, stop = deque(maxlen=LOG_Q_MAX), {}
        ev = threading.Event()
        stop["ev"] = ev
        lost = [0]

        def sink(line):
            if len(q) >= LOG_Q_MAX:
                lost[0] += 1
            q.append(line)
            ev.set()

        stream_begin(stop)  # 同时打开的日志流有上限：超出时最早的那条被关掉（浏览器标签页没关、断线重连留下的）

        cname = "honk"

        def reader():
            try:
                core_stream(f"/logs?level={level}", sink, stop)
                sink(json.dumps({"type": "warning", "payload": "日志流已结束（%s 可能已重启），正在重连…" % cname}))
            except ConnectionRefusedError:  # 核心进程不在（重启中 / 已停止 / 崩溃）：控制端口没人监听
                sink(json.dumps({"type": "warning", "payload": "%s 内核未运行或正在重启，等待恢复…" % cname, "retry": 1}))
            except Exception as e:
                sink(json.dumps({"type": "error", "payload": "无法连接 %s 日志流：%s" % (cname, e)}))
            stop["ended"] = True
            ev.set()

        threading.Thread(target=reader, daemon=True).start()
        try:
            while True:
                ev.wait(15)
                ev.clear()
                if not q and not stop.get("ended"):
                    self.wfile.write(b": ping\\n\\n")  # 心跳，同时探测浏览器是否断开
                if lost[0]:
                    n, lost[0] = lost[0], 0
                    self.wfile.write(b"data: " + json.dumps({"type": "warning", "payload": f"浏览器接收太慢，已丢弃 {n} 条日志"},
                                                             ensure_ascii=False).encode() + b"\\n\\n")
                while q:
                    self.wfile.write(b"data: " + q.popleft().encode() + b"\\n\\n")
                self.wfile.flush()
                if stop.get("evicted"):  # 同时打开的日志流太多，这条最早的被关掉：告诉前端别自动重连
                    self.wfile.write(b"data: " + json.dumps({"type": "warning", "evicted": 1, "payload":
                                     "实时日志在其他页面打开得太多，这个页面已断开（切换日志级别或重新进入日志页可重新连接）"},
                                     ensure_ascii=False).encode() + b"\\n\\n")
                    self.wfile.flush()
                    break
                if stop.get("ended"):
                    break
        except Exception:
            pass
        finally:
            stream_end(stop)
            stop["stop"] = True
            try:
                stop["sock"].shutdown(socket.SHUT_RDWR)
            except (KeyError, OSError):
                pass

    def reply(self, ok, msg):
        return self.send(200 if ok else 500, {"message": msg})

    def api(self, m, p, q):
        b = self.body() if m in ("POST", "PUT", "PATCH", "DELETE") else {}
        if self._body_bad:
            return self.send(400, {"message": "请求体不是合法 JSON，未执行任何操作"})
        if not isinstance(b, dict):
            return self.send(400, {"message": "请求体必须是 JSON 对象"})
        if p == "/api/core/configs/geo" and m != "POST":
            return self.send(405, {"message": "该接口只支持 POST"})
        if p.startswith("/api/core/"):
            sub = p[len("/api/core"):]
            if sub == "/providers/proxies" and m == "GET":
                return self.send(200, fake_providers(load()))
            if sub.startswith("/providers/proxies/") and m == "PUT":
                okl, bad = update_subs([unquote(sub.rsplit("/", 1)[1])])
                if not bad:
                    refresh_regions()
                return self.send(204 if not bad else 502, b"" if not bad else {"message": "；".join(bad)})
            if sub.startswith("/providers/proxies/") and sub.endswith("/healthcheck"):
                sname = unquote(sub[len("/providers/proxies/"):-len("/healthcheck")])
                nodes = sub_provider_nodes(load()).get(sname)
                if nodes is None:
                    return self.send(404, {"message": "订阅不存在"})
                if not nodes:
                    return self.send(502, {"message": "订阅里没有节点，健康检查没有结果（不是全部健康）"})
                res = probe_nodes(nodes, UI_BUDGET)
                if not any(isinstance(v, (int, float)) and v > 0 for v in res.values()) and not all(v is None for v in res.values()):
                    # 全部测出失败（0）/ 部分失败部分无结论且无一成功：以前回 204 假成功
                    return self.send(502, {"message": f"健康检查无一成功：{len(nodes)} 个节点全部失败或无结论"})
                if all(v is None for v in res.values()):
                    # 核心不可用：TCP 直连拨测兜底（并发 12 / 2.5s），只报参考结果，
                    # 不写延迟缓存、不冒充经代理延迟（与 HonkLoom 的 tcp 模式一致）
                    tcp = tcp_probe_nodes(nodes)
                    alive = sum(1 for v in tcp.values() if v["delay"])
                    udp = sum(1 for v in tcp.values() if v["udp_only"])
                    return self.send(502, {"message": f"核心无应答，测速没有结果；TCP 直连拨测参考："
                                                      f"{alive}/{len(nodes)} 个节点服务器可达"
                                                      + (f"，{udp} 个纯 UDP 节点（hy2/tuic/juicity）TCP 测不了" if udp else "")})
                return self.send(204, b"")
            m_gd = re.match(r"^/group/([^/?]+)/delay$", sub) if m == "GET" else None
            if m_gd:
                # 整组测速限并发：概览「测速」一次发十几个组、节点页「全部测速」两个组，叠上定时测速时
                # 超出 honk 的 10 个测速名额，多出来的请求回 503，前端 / 健康记录都当成节点失败
                with group_slot() as got:
                    if not got:
                        return self.send(503, BUSY_BODY)
                    code, raw = core("GET", sub + ("?" + q if q else ""), timeout=60)
                code, raw = fill_group(unquote(m_gd.group(1)), code, raw, UI_BUDGET)
                return self.send(code, raw or b"{}")
            if sub == "/configs/geo" and m == "POST":
                from .honk import honk_geo_sync
                bad = honk_geo_sync(load().get("gh_proxy") or "")
                ok, msg = reload_core()
                return self.send(204 if not bad and ok else 502, b"" if not bad and ok else {"message": "；".join(bad) or msg})
            if sub.startswith("/configs") and m == "PUT":
                return self.reply(*reload_core(force=True))
            slow = p.endswith("/delay") or p.endswith("/healthcheck")
            if m == "GET" and re.match(r"^/proxies/[^/?]+/delay$", sub):  # 单节点测速：与后台补测共用名额
                with probe_slot() as got:
                    if not got:
                        return self.send(503, BUSY_BODY)
                    code, raw = core(m, sub + ("?" + q if q else ""), None, timeout=DELAY_CAP)
                if delay_capped(code, raw):  # 面板侧截止：按超时回给前端（与核心自己的超时同一个状态码）
                    return self.send(504, {"message": "测速超时"})
                return self.send(code, raw or b"{}")
            code, raw = core(m, sub + ("?" + q if q else ""), b if b else None, timeout=60 if slow else 10)
            m_sel = re.match(r"^/api/core/proxies/([^/?]+)$", p) if m == "PUT" and code < 300 else None
            if m_sel:
                note_pick(unquote(m_sel.group(1)), b.get("name"))
            return self.send(code, raw or b"{}")
        if p == "/api/coreupdate" and m in ("GET", "POST"):
            want = (q1(parse_qs(q), "core") if m == "GET" else b.get("core")) or "honk"
            if want != "honk":
                return self.send(400, {"message": "honk 专用版只支持更新 honk-core，其他核心已删除"})
            from .honk import HONK_BIN, honk_remote_version, honk_version
            if m == "GET":
                info = {"current": honk_version() or "未安装", "arch": os.uname().machine, "channel": "stable",
                        "backup": honk_version(HONK_BIN + ".bak"), "remote": "", "busy": CORE_UPD["busy"], "core": "honk"}
                try:
                    info["remote"] = honk_remote_version(load().get("gh_proxy") or "")
                except Exception as e:
                    info["message"] = "获取最新版本失败：" + str(e)
                    return self.send(502, info)
                cur = honk_version()
                info["stale"] = core_is_downgrade(info["remote"], cur)
                info["latest"] = not info["stale"]  # 远端低于本机（旧镜像）不是「有新版」，UI 不应提示更新/降级
                if info["stale"]:
                    info["message"] = f"远端 honk-core {info['remote']} 低于本机 {cur}（多半是加速镜像缓存旧版），不会降级"
                return self.send(200, info)
            from .core_update import honk_update_job
            if b.get("action") == "rollback":
                if not honk_version(HONK_BIN + ".bak"):
                    return self.send(400, {"message": "没有可回滚的 honk-core 备份"})
                if not upd_begin("core"):
                    return self.send(409, {"message": upd_busy_msg()})
                manual = WD["manual_stop"]
                try:
                    tmp = HONK_BIN + ".swap"
                    shutil.copy2(HONK_BIN, tmp)
                    os.replace(HONK_BIN + ".bak", HONK_BIN)
                    os.replace(tmp, HONK_BIN + ".bak")
                    ver = honk_version()
                    if not ver:
                        raise IOError("回滚后的 honk-core 版本读不出来")
                    if not manual:
                        svc_restart(timeout=90, why="回滚 honk-core")
                        # 验活：核心真响应才算回滚成功；不响应就换回回滚前的版本再重启，不假报成功
                        for _ in range(30):
                            time.sleep(1)
                            if core_alive():
                                break
                        else:
                            shutil.copy2(HONK_BIN, tmp)
                            os.replace(HONK_BIN + ".bak", HONK_BIN)
                            os.replace(tmp, HONK_BIN + ".bak")
                            svc_restart(timeout=90, why="回滚 honk-core 未响应，换回原版本")
                            return self.send(502, {"message": f"回滚到 honk-core {ver} 后核心 30 秒内无响应，已换回回滚前的版本"})
                except Exception as e:
                    return self.send(500, {"message": f"回滚 honk-core 失败：{e}"})
                finally:
                    CORE_UPD["busy"] = False
                return self.reply(True, f"已回滚到 honk-core {honk_version()}" + (f"（{MANUAL_NOTE}）" if manual else "并确认核心响应"))
            ok, msg = core_job_start(honk_update_job, load().get("gh_proxy") or "", bool(b.get("force")))
            return self.send(200 if ok else 409, {"message": msg})
        if p == "/api/delay":
            return self.send(200, delay_test(force=q1(parse_qs(q), "force") == "1"))
        if p == "/api/favicon":
            b, ct = favicon(q1(parse_qs(q), "u", default=""))
            if not b:
                return self.send(404, {"message": "无图标"})
            self.send_response(200)
            self.send_header("Content-Type", ct)
            self.send_header("Content-Length", str(len(b)))
            self.send_header("Cache-Control", "max-age=86400")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'none'; sandbox")
            self.sec_headers()
            self.end_headers()
            return self.wfile.write(b)
        if p == "/api/unlock":
            return self.send(200, unlock_test())
        if p == "/api/logs" and m == "GET":
            from .logclean import core_log_text
            return self.send(200, {"log": core_log_text(300)})
        fn = ROUTES.get((m, p))
        if fn:
            if p == "/api/subs/panel-login":
                # 机场面板返回非 dict JSON（数组 / 字符串）时 panellogin 里 .get 抛 AttributeError 以前回 500；
                # 这是上游返回格式问题，回 400 说清（根治应在 panellogin._api 校验 dict）
                try:
                    return fn(self, m, p, b, q)
                except (AttributeError, TypeError) as e:
                    log_err("面板账号登录：上游返回格式异常", e)
                    return self.send(400, {"message": "机场面板返回格式异常（不是预期的 JSON 对象），登录未完成"})
            return fn(self, m, p, b, q)
        return self.send(404, {"message": "not found"})
'''
_SRC['shunt.cli'] = '''"""命令行入口与面板启动（honk 专用版）"""
import os, signal, ssl, sys, threading, time

from .errlog import log_err
from . import adblock, stats
from .base import CERT, KEY, PANEL_DIR, PANEL_VERSION, PORT
from .data import load, update
from .core_common import write_core_file
from .sysopt import opt_fix_ulimit, opt_migrate_confd, rfile
from .latency import monitor_loop
from .stats import Stats
from .adblock import AdStats
from .live import live_loop
from .logclean import log_loop
from .schedule import sched_loop
from .devices import rdns_loop
from .migrate import snapshot_selections, startup_migrate
from .https import Server, gen_cert, https_ready
from .update_guard import ROLLBACK_NOTE
from .auth import auth_on, exposure_warning, set_password
from .webapi import H


def gen_honk_config(d=None):
    """按当前设置生成 honk config.dae 并写 core 文件（恒 honk），返回配置路径"""
    from .honk import write_honk_config
    d = d or load()
    write_core_file("honk")
    return write_honk_config(d)


def core_prep():
    """启动/重启核心前：修正文件句柄、生成 honk 配置。失败返回 False，init.d 照旧 --gen"""
    try:
        opt_fix_ulimit()
    except Exception as e:
        log_err("文件句柄修正", e)
    try:
        _startup_ab_refresh(load())
        gen_honk_config()
        return True
    except Exception as e:
        log_err("启动核心前生成 honk 配置", e)
        return False


def default_tz():
    """设备没设时区（无 /etc/localtime 也无 TZ，Alpine 默认即 UTC）时按北京时间算「今天」：
    广告拦截 / 流量的今日统计在本地 0 点清零，定时任务的时刻也按北京时间。设备自己设了时区则以设备为准"""
    if os.environ.get("TZ") or os.path.exists("/etc/localtime"):
        return False
    os.environ["TZ"] = "CST-8"
    time.tzset()
    return True


def _startup_ab_refresh(d):
    """启动/重启核心前刷新广告拦截合成文件（allow.txt 等内置白名单守卫）。
    广告拦截 v9.4.14 起已恢复：列表缓存是生成 config.dae 的唯一数据源，绝不能删
    （v9.4.13 移除时代的 rmtree 残留曾让每次核心重启后广告规则全部消失，v9.4.22 修）。
    禁用时也不删，用户重新启用时缓存还在。"""
    try:
        if (d.get("adblock") or {}).get("enabled"):
            adblock.ab_builtin_refresh(d)
    except Exception as e:
        log_err("刷新广告拦截列表", e)


def main():
    """命令行入口：带参数时执行一次性命令，否则启动面板"""
    default_tz()
    if "--bypass" in sys.argv or "--tpenv" in sys.argv:
        print("honk 专用版已移除 tproxy 参数接口（--tpenv/--bypass），init 脚本需同步更新", file=sys.stderr)
        sys.exit(2)
    if "--gen" in sys.argv:  # init.d/shunt-core 启动前调用：生成 honk 配置
        try:
            opt_fix_ulimit()
        except Exception as e:
            print("文件句柄修正失败：", e, file=sys.stderr)
        dd = load()
        _startup_ab_refresh(dd)
        print(gen_honk_config(dd))
        sys.exit(0)
    if "--allow-public" in sys.argv:  # 允许 / 禁止从外网（非局域网地址）访问面板
        on = (sys.argv[sys.argv.index("--allow-public") + 1:] or ["on"])[0] in ("on", "1", "yes", "true")
        update(lambda x: x.update(allow_public=on))
        print(("已允许外网访问面板" + ("" if auth_on() else "。面板还没有设置密码，强烈建议执行 python3 /opt/mihomo-panel/server.py --password <新密码> 设置"))
              if on else "已恢复为只允许局域网访问")
        sys.exit(0)
    if "--password" in sys.argv:  # 设置面板密码（默认没有密码）；--password off 关闭
        args = sys.argv[sys.argv.index("--password") + 1:]
        if not args:
            print("面板密码：" + ("已设置" if auth_on() else "未设置") + "（--password <新密码> 设置，--password off 关闭）")
            sys.exit(0)
        pw = "" if args[0] in ("off", "-", "") else args[0]
        try:
            set_password(pw)
        except ValueError as e:
            print(e)
            sys.exit(1)
        print("已设置面板密码，打开面板时需要登录" if pw else "已关闭面板密码")
        sys.exit(0)
    if "--allow-host" in sys.argv:  # 允许用这个域名访问面板（DDNS、反向代理等）；--allow-host -x 删除
        args = sys.argv[sys.argv.index("--allow-host") + 1:]
        if not args:
            print("当前允许的域名：", ", ".join(load().get("allow_hosts") or []) or "（无，IP 和 .lan/.local 等局域网域名始终允许）")
            sys.exit(0)
        h = args[0].strip().lower()

        def _ah(x):
            cur = [y for y in x.get("allow_hosts") or [] if y != h.lstrip("-")]
            x["allow_hosts"] = cur if h.startswith("-") else cur + [h]
        update(_ah)
        print(("已删除 " if h.startswith("-") else "已允许 ") + h.lstrip("-"))
        sys.exit(0)
    if "--snapshot" in sys.argv:  # install.sh 升级前调用：记下各组当前选择，新配置生效后由面板恢复
        print("saved" if snapshot_selections() is not None else "skip")
        sys.exit(0)
    if "--gen-cert" in sys.argv:
        ok, out = gen_cert()
        print(out)
        sys.exit(0 if ok else 1)
    print(time.strftime("%F %T"), f"[面板] 启动 v{PANEL_VERSION}", flush=True)  # 面板每次启动留一行，对照日志查「面板为什么重启」（v9.4.16）
    d = load()
    try:  # v6.8.2 起没有登录会话，删掉旧版留下的会话文件
        os.remove(os.path.join(PANEL_DIR, "sessions.json"))
    except FileNotFoundError:
        pass
    _startup_ab_refresh(d)
    signal.signal(signal.SIGTERM, lambda *a: sys.exit(0))  # 让 finally 有机会保存统计
    STATS = stats.STATS = Stats()
    AD_STATS = adblock.AD_STATS = AdStats()
    for target, args in ((STATS.loop, ()), (monitor_loop, ()), (AD_STATS.loop, ()), (AD_STATS.dns_loop, ()), (live_loop, ("/traffic",)),
                         (live_loop, ("/memory",)), (log_loop, ()), (sched_loop, ()), (rdns_loop, ()), (startup_migrate, ())):
        threading.Thread(target=target, args=args, daemon=True).start()
    try:
        opt_migrate_confd()
        opt_fix_ulimit()
    except Exception as e:
        log_err("文件句柄修正", e)
    if os.path.isfile(ROLLBACK_NOTE):
        log_err("面板在线更新", rfile(ROLLBACK_NOTE))
        os.remove(ROLLBACK_NOTE)
    try:
        warn = exposure_warning()
        if warn:  # 允许外网 / 额外域名访问却没有密码：启动时记一条，面板顶部也会一直提示
            print("警告：" + warn, flush=True)
            log_err("面板安全", warn)
    except Exception as e:
        log_err("面板密码", e)
    srv = Server(("0.0.0.0", PORT), H)
    scheme = "http"
    if https_ready(d):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2  # 禁用 TLS 1.0/1.1
        ctx.load_cert_chain(CERT, KEY)
        srv.socket = ctx.wrap_socket(srv.socket, server_side=True, do_handshake_on_connect=False)
        scheme = "https"
    print(f"Shunt listening on {scheme}://0.0.0.0:{PORT}", flush=True)
    try:
        srv.serve_forever()
    finally:
        STATS.flush()
        AD_STATS.flush()
'''


class _Importer:
    """从 _SRC 加载 shunt 包；把源码登记到 linecache，异常堆栈能显示出错的那一行。
    不继承 importlib.abc 的基类（meta_path 只要求 find_spec / create_module / exec_module）：
    import importlib.abc 会连带导入 importlib.resources、pathlib、inspect、typing 等约 20 个用不到的模块"""

    @staticmethod
    def path(name):
        return name.replace(".", "/") + ("/__init__.py" if name == "shunt" else ".py")

    def find_spec(self, name, path=None, target=None):
        if name in _SRC:
            return importlib.util.spec_from_loader(name, self, origin=self.path(name), is_package=name == "shunt")
        return None

    def create_module(self, spec):
        return None

    def exec_module(self, mod):
        fn, src = self.path(mod.__name__), _SRC[mod.__name__]
        mod.__file__ = fn
        # 惰性登记（linecache 的 lazycache 格式）：要显示异常堆栈时才把源码拆成行；
        # 以前启动时就为全部模块拆好，常驻约 1.5 MB 的行字符串
        linecache.cache[fn] = (lambda src=src: src,)
        code = _CODES.get(mod.__name__)
        exec(code if code is not None else compile(src, fn, "exec"), mod.__dict__)


def _codes():
    """内嵌模块的字节码缓存（__pycache__/server-embedded.<解释器>.bin）。exec 字符串没有 .pyc，
    每次启动面板、--gen、命令行都要把约 50 万字节的源码重新编译一遍，路由器上要一两秒；
    缓存按解释器版本 + 源码校验和失效（server.py 换了就重新编译），读写失败照旧现编译"""
    tag = sys.implementation.cache_tag
    if not tag or os.environ.get("PANEL_NO_CODE_CACHE"):
        return {}
    crc = n = 0
    for k, v in _SRC.items():
        b = (k + "=" + v).encode("utf-8", "surrogatepass")
        crc, n = zlib.crc32(b, crc), n + len(b)
    key = f"{tag} {n} {crc}".encode()
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "__pycache__", f"server-embedded.{tag}.bin")
    try:
        with open(path, "rb") as f:
            if f.readline().rstrip(b"\n") == key:
                codes = marshal.loads(zlib.decompress(f.read()))
                if isinstance(codes, dict) and set(codes) == set(_SRC):
                    return codes
    except Exception:
        pass
    codes = {n: compile(s, _Importer.path(n), "exec") for n, s in _SRC.items()}
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = f"{path}.{os.getpid()}.tmp"
        with open(tmp, "wb") as f:
            f.write(key + b"\n")
            f.write(zlib.compress(marshal.dumps(codes)))  # 压缩后约 400KB，解压只要几毫秒
        os.replace(tmp, path)
    except Exception:  # 只读目录等：不缓存
        try:
            os.remove(tmp)
        except Exception:
            pass
    return codes


_CODES = _codes()
sys.meta_path.insert(0, _Importer())
import shunt  # noqa: E402

shunt.load(os.path.abspath(__file__))
_CODES.clear()  # 全部模块已加载：模块顶层字节码不再需要（之后才导入的模块照旧现编译）
for _m in shunt._loaded:  # 兼容 `import server` / runpy 的脚本（selftest.sh、离线包构建）：所有名字在这里都能拿到
    globals().update((k, v) for k, v in vars(_m).items() if not k.startswith("__") and k != "_link")


class _Facade(types.ModuleType):
    """`server.X = ...`（测试打桩）同时改掉各模块里的同名变量"""

    def __setattr__(self, k, v):
        super().__setattr__(k, v)
        shunt.setvar(k, v)


if __name__ != "__main__" and isinstance(sys.modules.get(__name__), types.ModuleType):
    sys.modules[__name__].__class__ = _Facade

if __name__ == "__main__":
    shunt.cli.main()
