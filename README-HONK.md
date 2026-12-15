# Shunt + honk 核心（eBPF 透明代理）安装说明

honk 是 Shunt 面板新增的代理核心（[daeuniverse/honk](https://github.com/daeuniverse/honk)），
用 eBPF 在内核里做透明代理，不走 mihomo / sing-box 的 TUN / TProxy 路径，转发开销更低。
面板负责生成配置（`/etc/honk/config.dae`），核心二进制在 `/usr/local/bin/honk-core`，
geo 数据在 `/etc/honk/geo`，面板通过 Clash API（`127.0.0.1:9090`）和它通信。

只支持 **x86_64 / aarch64**，宿主机内核要 **6.12+ 且带 BTF**。Alpine（OpenRC）和
Debian / Ubuntu（systemd）用同一条安装命令，honk-core 是 musl 静态版，两边通用。

> 命令分两类，看清在哪执行：
> - **【容器内】**：在装 Shunt 的容器或设备里执行（SSH 进容器后粘贴）
> - **【宿主机】**：在 Proxmox 宿主机上执行（PVE 网页控制台 → 宿主机 → Shell，或 SSH 宿主机）
>
> 裸机 / 虚拟机装 Shunt 的，没有容器这一层：宿主机命令直接在本机执行即可，跳过 LXC 配置那节。

## 一、先检测环境（可选，不装任何东西）【容器内】

只检测、逐项报告缺什么，不需要 root：

```sh
curl -fsSL https://raw.githubusercontent.com/Skycnhe/Shunt-release/shunt-honk/install.sh -o /tmp/install.sh
SHUNT_HONK_CHECK=1 sh /tmp/install.sh
```

Alpine 精简系统可能还没有 curl，用 wget 版：

```sh
wget -qO /tmp/install.sh https://raw.githubusercontent.com/Skycnhe/Shunt-release/shunt-honk/install.sh
SHUNT_HONK_CHECK=1 sh /tmp/install.sh
```

检测不通过时会明确列出缺的项，并打印宿主机侧要执行的命令（就是下面第三节那些）。

## 二、一键安装（面板 + honk 核心）【容器内】

一条命令，Alpine / Debian 通用（root 执行）：

```sh
curl -fsSL https://raw.githubusercontent.com/Skycnhe/Shunt-release/shunt-honk/install.sh | PANEL_BRANCH=shunt-honk SHUNT_HONK=1 sh
```

没有 curl 时（Alpine 初始系统）：

```sh
wget -qO- https://raw.githubusercontent.com/Skycnhe/Shunt-release/shunt-honk/install.sh | PANEL_BRANCH=shunt-honk SHUNT_HONK=1 sh
```

国内网络加 `--cn`（apk 换国内镜像、GitHub 下载走加速代理）：

```sh
curl -fsSL https://raw.githubusercontent.com/Skycnhe/Shunt-release/shunt-honk/install.sh | PANEL_BRANCH=shunt-honk SHUNT_HONK=1 sh -s -- --cn
```

这条命令会：装面板和 mihomo（和普通安装完全一样）、补齐依赖包
（python3 / curl / ca-certificates / iproute2 / nftables 等）、额外下载最新 honk-core
（musl full 版，校验 SHA256SUMS 后装到 `/usr/local/bin/honk-core`；honk 目前还没有
正式版发布，脚本会自动取最新 v* 预发布版并跳过 debug 滚动包，安装时会注明）和 geo 数据
（geosite.dat / geoip.dat 到 `/etc/honk/geo`），最后跑一遍 honk 环境检测并报告结果。

**默认核心不变**：装完还是 mihomo 在跑，确认环境就绪后再到面板里切换（第四节）。
已经装过 honk-core 时重跑会跳过下载；更新 honk 核心加 `--update-core`：
`... | PANEL_BRANCH=shunt-honk SHUNT_HONK=1 sh -s -- --update-core`。

## 三、宿主机准备（PVE LXC 容器必做）

honk 要加载 eBPF 程序、挂 tc 钩子、用 NFQUEUE，容器没有自己的内核，
这些都得宿主机先准备好。检测报告里缺哪项就补哪项，全套如下。

### 3.1 加载内核模块并开机自加载【宿主机】

```sh
modprobe sch_ingress cls_bpf nft_queue xt_NFQUEUE
printf 'sch_ingress\ncls_bpf\nnft_queue\nxt_NFQUEUE\n' > /etc/modules-load.d/honk.conf
```

### 3.2 开启 IP 转发并持久化【宿主机】

```sh
sysctl -w net.ipv4.ip_forward=1
echo 'net.ipv4.ip_forward=1' > /etc/sysctl.d/99-honk.conf
```

（容器内的转发由安装脚本设置；这里是宿主机这一层，两层都要开。）

### 3.3 LXC 特权容器配置【宿主机】

honk 需要特权容器：PVE 里选中容器 →「选项」→「特权容器」为「是」
（新建时不要勾「无特权容器」；已建的无特权容器改不了，只能重建或备份恢复时改），
「功能」里勾选 nesting。

然后把下面三行加进容器配置文件（`<ID>` 换成容器编号，如 103）：

```sh
cat >> /etc/pve/lxc/<ID>.conf <<'EOF'
lxc.cgroup2.devices.allow: c 10:200 rwm
lxc.mount.entry: /dev/net/tun dev/net/tun none bind,create=file
lxc.mount.entry: bpffs sys/fs/bpf bpf defaults,create=dir 0 0
EOF
pct restart <ID>
```

三行分别是：放行 tun 设备、把宿主机 `/dev/net/tun` 绑进容器、把 bpffs 挂进容器
（eBPF 程序和 map 的 pin 目录）。改完必须重启容器才生效。

### 3.4 检查内核 / BTF / bpffs【宿主机或容器内】

看内核版本和 BTF（容器里 `uname -r` 看到的也是宿主机内核）：

```sh
uname -r # 需要 6.12 或更高
ls -l /sys/kernel/btf/vmlinux # 存在才有 BTF，没有就只能升级宿主机内核
lsmod | grep -E 'sch_ingress|cls_bpf|nft_queue|xt_NFQUEUE'
sysctl net.ipv4.ip_forward # 应为 1
```

重启容器后在【容器内】复查：

```sh
mount | grep ' /sys/fs/bpf ' # 应看到 bpf 类型挂载
ls -l /dev/net/tun # 应存在
SHUNT_HONK_CHECK=1 sh /tmp/install.sh # 全项 [OK] 就可以切核心了
```

## 四、在面板里切换到 honk 核心

1. 打开面板（`http://<容器IP>:8080`），确认订阅已导入、节点正常（和 mihomo 共用同一份订阅与规则）。
2. 「设置 → 核心 → 内核」点选 **honk**，再点「切换到 honk」并确认。面板会下载/校验 honk-core、生成 `/etc/honk/config.dae` 并重启核心服务；失败会自动切回原核心。
3. 回到首页看核心状态为运行中、节点延迟能测出来；客户端网关和 DNS 指向容器 IP，上网验证。
4. honk 自己做透明代理，面板的「代理方式」（TProxy / TUN）设置对 honk 不生效，
旧的 nftables 规则会在切换时自动撤掉，不用手动清理。
5. 切回 mihomo / sing-box 也是同一处选择，规则会自动挂回。

## 五、honk 模式不支持的功能

以下功能在 honk 核心下不可用（面板里相关设置不会生效，介意就继续用 mihomo / sing-box）：

- **链式代理**（节点套节点）
- **节点聚合**（多节点负载均衡组）
- **7890 混合端口**（HTTP / SOCKS 入口；honk 只有透明代理，没有本地代理端口）
- **FakeIP**（honk 用真实 IP 分流，DNS 行为和 mihomo FakeIP 模式不同）
- **SSR、Snell 节点**（订阅里这类节点会被跳过）
- **自定义屏蔽清单订阅、RULE-SET 规则**（广告拦截开关改走 category-ads-all + 面板黑白名单）

## 六、常见问题

### 核心崩溃循环 / 切过去就起不来

先看日志，别反复重启：

```sh
# 【容器内】
tail -n 50 /var/log/mihomo.log # 所有核心的日志都在这里，honk 的报错也在
rc-service shunt-core status # Alpine
systemctl status shunt-core # Debian，再加 journalctl -u shunt-core -n 50
```

常见原因按顺序查：

1. **环境没就绪**：重跑 `SHUNT_HONK_CHECK=1 sh /tmp/install.sh`，缺 bpffs / NFQUEUE / 转发
就按第三节在宿主机补，补完重启容器。
2. **geo 数据缺失**：`ls -l /etc/honk/geo` 应有 geosite.dat 和 geoip.dat；
没有就重跑第二节的安装命令（会补下载）。
3. **配置问题**：`/etc/honk/config.dae` 由面板生成，不要手改（改了会被覆盖）；
日志里报配置语法错时，先切回 mihomo 保证上网，再检查订阅节点里有没有
honk 不支持的类型（SSR / Snell 等）。
4. **9090 端口被占**：别的代理核心还活着占着 Clash API 端口，见下面两条。

### 冲突代理警告：不要同时开两个透明代理

honk 的 eBPF 钩子和其它透明代理（mihomo TUN、sing-box TUN、open-box、dae 等）
同时挂在网卡上会互相打架，表现为断网、DNS 异常或流量绕圈。切 honk 前确认
其它代理已停：面板切换核心会自动停旧核心，但**面板之外的代理**（手动装的
sing-box、open-box 面板等）要自己停掉并禁用开机自启。

### open-box 残留清理

装过 open-box（openbox 面板 + 自带 sing-box）的，残留进程会占 9090 / 7890 端口，
让 honk 起不来或面板误判核心状态。彻底删除：

```sh
systemctl disable --now openbox openbox-panel 2>/dev/null
rm -rf /opt/open-box
rm -f /etc/systemd/system/openbox.service /etc/systemd/system/openbox-panel.service /usr/local/bin/open-box
systemctl daemon-reload
ss -tlnp | grep -E ':9090|:7890' # 应无输出；还有占用就看是哪个进程
```

Alpine 上没有 systemd，把第一行和最后一行换成 `rc-service openbox stop`、
`rc-update del openbox`（服务名以 `ls /etc/init.d | grep -i open` 为准）。

### 切到 honk 后局域网没网

先切回 mihomo 恢复，再查：宿主机模块是否加载（3.4）、容器是否特权 + 三行配置
是否写对且重启过（3.3）、客户端网关 / DNS 是否指向容器 IP。honk 不挂
nftables 规则，`nft list ruleset` 里没有 mihomo_panel 表是正常的，不是故障。
