#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# honk 专用版自检：用真实 honk-core（--mock-ebpf）校验面板生成的 config.dae（多种场景）。
# 用法: sh selftest.sh            （设备上默认 /usr/local/bin/honk-core 与 /etc/honk/geo）
#       HONK_BIN=/tmp/honk-core GEO_DIR=/tmp/geo sh selftest.sh
SRC="$(cd "$(dirname "$0")" && pwd)"
[ -f "$SRC/server.py" ] || SRC=/opt/mihomo-panel
HONK_BIN="${HONK_BIN:-/usr/local/bin/honk-core}"
GEO_DIR="${GEO_DIR:-/etc/honk/geo}"
[ -x "$HONK_BIN" ] || { echo "找不到 honk-core（$HONK_BIN），请先在面板「设置 → 核心」下载"; exit 1; }
echo ">> honk-core: $("$HONK_BIN" -v 2>&1 | head -n1)"
WORK="$(mktemp -d /tmp/honk-selftest.XXXXXX)"
[ -n "$KEEP" ] || trap 'rm -rf "$WORK"' EXIT
mkdir -p "$WORK/conf/adblock" "$WORK/honk"
printf '{}\n' > "$WORK/data.json"
printf '+.tracker.example.net\nbanner.example.net\n' > "$WORK/conf/adblock/aabbccdd.txt"

PANEL_OFFLINE=1 PANEL_DATA="$WORK/data.json" MIHOMO_DIR="$WORK/conf" \
HONK_DIR="$WORK/honk" HONK_BIN="$HONK_BIN" HONK_GEO_DIR="$GEO_DIR" \
python3 - "$SRC" "$WORK" <<'EOF'
import copy, os, sys
src, work = sys.argv[1], sys.argv[2]
sys.path.insert(0, src)
import server

PASS = FAIL = 0
def base():
    d = server.load()
    d["nodes"] = [
        {"link": "", "proxy": {"name": "JP 01", "type": "ss", "server": "127.0.0.1", "port": 30001,
                               "cipher": "aes-128-gcm", "password": "pw", "udp": True}},
        {"link": "", "proxy": {"name": "US 01", "type": "ss", "server": "127.0.0.1", "port": 30002,
                               "cipher": "aes-128-gcm", "password": "pw", "udp": True}}]
    d["rules"] = ["DOMAIN-SUFFIX,openai.com,🚀 节点选择", "GEOSITE,cn,DIRECT", "MATCH,🚀 节点选择"]
    return d

def check(name, d, needles=(), absent=()):
    global PASS, FAIL
    try:
        txt, _warn = server.build_honk(d)
        for n in needles:
            assert n in txt, "缺 " + n
        for n in absent:
            assert n not in txt, "不应有 " + n
        p = os.path.join(work, name + ".dae")
        with open(p, "w") as f:
            f.write(txt)
        ok, err = server.check_honk_config(p)
        assert ok, err
        print("✓ [honk] " + name); PASS += 1
    except Exception as e:
        print("✗ [honk] %s: %s" % (name, e)); FAIL += 1

d = base()
check("基础分流-urltest-selector", d, ["policy: urltest", "policy: selector"], ["category-ads-all"])

d = base()
d["adblock"] = {"enabled": True, "interval": 86400, "dns": True,
                "lists": [{"id": "aabbccdd", "name": "样例列表", "enabled": True, "scope": "all",
                           "url": "https://example.com/ads.txt"}],
                "black": ["ads.example.com"], "black_cn": [], "black_proxy": [],
                "white": ["good.example.com"]}
check("广告拦截开", d, ["tracker.example.net", "full: banner.example.net",
                        "ads.example.com", "good.example.com", "&& !domain("], ["category-ads-all"])
d2 = copy.deepcopy(d); d2["honk"] = {"scenarios": {"ads": False}}  # honk 版广告拦截开关是场景「广告域名拦截」
check("广告拦截关", d2, [], ["tracker.example.net", "ads.example.com"])

d = base()
d["dns"] = copy.deepcopy(d["dns"]); d["dns"]["direct"] = ["223.5.5.5"]; d["dns"]["proxy"] = ["8.8.8.8"]
check("DNS-udp上游", d, ["223.5.5.5", "8.8.8.8", "geosite: cn"])

d = base(); d["nodes"] = []; d["rules"] = []
check("无节点直连", d, ["fallback: direct"])

print("通过 %d，失败 %d" % (PASS, FAIL))
sys.exit(1 if FAIL else 0)
EOF
