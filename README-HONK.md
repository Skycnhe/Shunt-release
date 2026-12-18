<p align="center"><img src="icon.svg" width="96" alt="Shunt"></p>

<h1 align="center">Shunt 分流（honk 专用版）</h1>

<p align="center">旁路由一键透明代理 + Web 管理面板，唯一核心 <b>honk-core</b>（eBPF 内核透明代理）：无 TUN / TProxy 规则、无 7890 代理口、无 FakeIP，转发在内核里完成</p>

Shunt 装在 **旁路由**（Alpine Linux 或 Debian / Ubuntu，软路由、PVE 虚拟机、特权 LXC 容器、旧电脑、ARM 小板子都行）上。局域网设备把 **网关和 DNS** 指向旁路由即可分流：国内直连、国外走代理，手机、电视、游戏机不用逐台装客户端。订阅、节点、策略组、规则、DNS、广告拦截、核心与面板更新都在网页里完成。

> Shunt 只负责分流和管理，**不提供节点**。第一次用请准备好自己的订阅链接或节点链接。
>
> 本分支（`shunt-honk`）是 honk 专用版：只有 honk 一个核心，面板布局与正式版 Shunt 相同。需要 mihomo / sing-box 多核心的请用正式版分支 `shunt`。

## 功能

- **订阅与节点**：Clash YAML / Base64 订阅、手动节点链接（ss / vmess / vless / trojan / hysteria2 / tuic / anytls / socks）；订阅分享（二维码）；节点延迟测速、地区分组（竞技 urltest 自动选最低延迟）
- **策略组**：手动选择、自动测速、故障转移（主备优先按顺序探活）、负载均衡（honk 只有逐连接轮询）自定义组；YouTube / AI / Netflix 等分流组候选
- **分流规则**：内置分流（国内直连、国外代理、流媒体 / AI / 游戏等）+ 自定义规则（DOMAIN / DOMAIN-SUFFIX / DOMAIN-KEYWORD / GEOSITE / GEOIP / IP-CIDR / SRC-IP-CIDR / DST-PORT / PROCESS-NAME）；HonkLoom 分流预设（AI / 流媒体 / 广告 / 国内直连等场景开关）
- **DNS 分流**：`geosite:cn / private` → 直连 DNS，其余 → 代理 DNS（经节点发出）；每组只用一个上游（直连组优先第一个 https DoH），支持 IP / udp / tcp / https 上游；DNS 泄露检测
- **广告拦截**：订阅 AdGuard / ABP / hosts 列表，域名内联进 `config.dae`，DNS 层 + 路由层同时拦截，白名单优先
- **监控**：连接、流量统计、日志、测速、流媒体解锁检测、设备流量
- **核心管理**（设置 → 核心 → honk 核心）：系统体检、配置快照 / 恢复、应用后 60 秒核心不通自动恢复上一份配置、honk-core 在线下载 / 更新 / 回滚（SHA256 校验）
- **面板**：在线更新（honk 通道）、备份 / 恢复、可选密码、HTTPS、Telegram 通知、定时任务、故障自动直连看门狗

## 系统要求

| 项目 | 要求 |
|---|---|
| 架构 | x86_64 / aarch64 |
| 系统 | Alpine Linux（OpenRC）或 Debian / Ubuntu（systemd） |
| 宿主机内核 | **6.12+**，且带 BTF（`/sys/kernel/btf/vmlinux` 存在） |
| 内核功能 | bpffs 已挂载（`/sys/fs/bpf`）、NFQUEUE 模块（`nft_queue` / `xt_NFQUEUE`）、`sch_ingress` / `cls_bpf` 模块 |
| 转发 | `net.ipv4.ip_forward=1`（安装脚本自动设置并持久化） |
| LXC 容器 | **特权容器**（unprivileged 不行），并按下面「宿主机准备」放行 tun 设备与 bpffs |

先检测环境（不需要 root、不装任何东西，缺什么会逐项报告并给出宿主机命令）：

```sh
curl -fsSL https://raw.githubusercontent.com/Skycnhe/Shunt-release/shunt-honk/install.sh -o install.sh
SHUNT_HONK_CHECK=1 sh install.sh
```

## 宿主机准备（PVE / LXC 场景）

容器里补不了的要在**宿主机**上做。裸机 / 虚拟机直接装可跳过本节，安装脚本会自动加载模块、开转发。

**宿主机上执行**（逐条粘贴）：

```sh
# 1) 加载 eBPF / NFQUEUE 模块，并开机自加载
modprobe sch_ingress cls_bpf nft_queue xt_NFQUEUE
printf 'sch_ingress\ncls_bpf\nnft_queue\nxt_NFQUEUE\n' > /etc/modules-load.d/honk.conf

# 2) 开启 IP 转发并持久化
sysctl -w net.ipv4.ip_forward=1
echo 'net.ipv4.ip_forward=1' > /etc/sysctl.d/99-honk.conf
```

**PVE 容器配置**：把下面三行加进宿主机的 `/etc/pve/lxc/<ID>.conf`（`<ID>` 换成容器编号），容器需为**特权容器**，然后重启容器：

```
lxc.cgroup2.devices.allow: c 10:200 rwm
lxc.mount.entry: /dev/net/tun dev/net/tun none bind,create=file
lxc.mount.entry: bpffs sys/fs/bpf bpf defaults,create=dir 0 0
```

**容器里执行**：重启后重跑上面的环境检测，全部 `[OK]` 再安装。

> 内核低于 6.12 或没有 BTF 只能升级宿主机内核，容器里无解。

## 一键安装

在旁路由上用 root 执行；重复执行就是覆盖升级，订阅和设置保留。安装脚本自动补依赖（Alpine 用 apk、Debian 用 apt），下载面板 + honk-core（musl 静态版，SHA256 校验）+ geo 数据，装好服务并启动：

国内网络推荐加速版（脚本内下载也会自动走加速镜像轮换，依赖自动补齐）：

```sh
curl -fsSL https://ghfast.top/https://raw.githubusercontent.com/Skycnhe/Shunt-release/shunt-honk/install.sh | PANEL_BRANCH=shunt-honk SHUNT_HONK=1 sh
```

备选加速 / 没有 curl 时：

```sh
curl -fsSL https://gh-proxy.com/https://raw.githubusercontent.com/Skycnhe/Shunt-release/shunt-honk/install.sh | PANEL_BRANCH=shunt-honk SHUNT_HONK=1 sh
wget -qO- https://ghfast.top/https://raw.githubusercontent.com/Skycnhe/Shunt-release/shunt-honk/install.sh | PANEL_BRANCH=shunt-honk SHUNT_HONK=1 sh
```

直连版：

```sh
curl -fsSL https://raw.githubusercontent.com/Skycnhe/Shunt-release/shunt-honk/install.sh | PANEL_BRANCH=shunt-honk SHUNT_HONK=1 sh
```

GitHub 下载方式三档：`GH_MODE=auto`（默认，加速镜像 ghfast.top → gh-proxy.com 失败自动切直连，校验不一致换源）/ `GH_MODE=proxy`（只走 GH 加速）/ `GH_MODE=direct`（只直连）。例：`curl -fsSL https://ghfast.top/https://raw.githubusercontent.com/Skycnhe/Shunt-release/shunt-honk/install.sh | GH_MODE=proxy PANEL_BRANCH=shunt-honk SHUNT_HONK=1 sh`。可用 `GH_PROXY=https://你的加速地址/` 自定义加速前缀。装好后也可在面板「设置 → 备份与更新 → 面板更新 → 下载方式」里选自动 / GH 加速 / 直连，面板更新、honk-core、GEO 数据都按所选方式下载；GitHub API 与 Token 无论哪档都只直连，不发给镜像。`--cn` 额外把 apk 换国内镜像。

可选参数：`--update-core` 重新下载最新 honk-core 与 geo；`--https` 面板启用自签名 HTTPS；`--selftest` 安装后自检。`--honk` / `SHUNT_HONK=1` 为兼容旧命令可省略（本版默认即 honk）。

装完打开 `http://旁路由IP:8080`，添加订阅，客户端把**网关和 DNS** 都设为旁路由 IP 即可透明代理。

## 核心在线更新

面板「设置 → 核心 → honk 核心」：

- **检查更新 / 下载更新 honk-core**：从 GitHub（daeuniverse/honk）下载官方 musl 静态版，SHA256 校验通过才替换并重启，失败自动恢复旧版本；下载方式与自定义加速前缀在「备份与更新 → 面板更新」里选
- **回滚 honk-core**：恢复到更新前的备份版本
- **系统体检**：逐项检查内核 / BTF / bpffs / NFQUEUE / 转发 / geo / 配置
- **配置快照**：保存 / 恢复 `config.dae` 快照；每次应用新配置后 60 秒内核心不通，会自动恢复上一份可用配置

面板本身在「设置 → 备份与更新 → 面板更新」在线更新（honk 通道，固定跟 `shunt-honk` 分支）。

## 不支持的功能

honk eBPF 的能力边界，以下功能本版没有（旧数据里残留的配置会被跳过并在面板提示）：

- 链式代理 / 落地出口（honk 内核支持，面板暂未实现）、WARP 节点
- 7890 mixed 代理口（HTTP / SOCKS 入站）、FakeIP
- 规则集订阅（RULE-SET / rule-providers）
- 带宽择优、入口旁路、绕过设备、代理方式切换（TProxy / TUN）
- DNS 的 Hosts 静态解析、nameserver-policy 自定义策略、每组多个上游并发（每组只用一个）
- ssr / snell / wireguard / http 代理节点（会被跳过）
- 策略组嵌套（honk 内核支持 group() 嵌套，面板暂未使用：成员分组会自动展开成节点；地区哈希 / 轮询组不生成，引用自动指向同地区竞技组）

## 目录与服务

| 路径 | 说明 |
|---|---|
| `/opt/mihomo-panel/` | 面板程序（历史目录名沿用，升级不丢设置） |
| `/etc/mihomo-panel/data.json` | 面板数据（订阅、规则、设置） |
| `/usr/local/bin/honk-core` | honk 核心 |
| `/etc/honk/config.dae` | 面板生成的 honk 配置 |
| `/etc/honk/geo/` | geoip / geosite 数据 |
| `/var/log/mihomo.log` | 核心日志（历史文件名沿用） |

服务名 `shunt`（面板）/ `shunt-core`（honk-core）：Alpine 用 `rc-service shunt-core restart`，Debian 用 `systemctl restart shunt-core`（rc-service 兼容命令同样可用）。
