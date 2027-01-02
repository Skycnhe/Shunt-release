#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Shunt 分流（honk 专用版）—— honk eBPF 旁路由面板一键安装（Alpine Linux / Debian、Ubuntu + systemd）
# 唯一核心 honk-core（daeuniverse/honk 的 musl 静态版 + geo 数据），面板与核心一起装好即用。
# 用法: sh install.sh [--cn] [--update-core] [--https] [--selftest] [--honk-check]
# 一键安装（无需先下载仓库）:
#   curl -fsSL https://raw.githubusercontent.com/Skycnhe/Shunt-release/shunt-honk/install.sh | PANEL_BRANCH=shunt-honk SHUNT_HONK=1 sh
#   国内加速（推荐）：curl -fsSL https://ghfast.top/https://raw.githubusercontent.com/Skycnhe/Shunt-release/shunt-honk/install.sh | PANEL_BRANCH=shunt-honk SHUNT_HONK=1 sh
#   备选加速：      curl -fsSL https://gh-proxy.com/https://raw.githubusercontent.com/Skycnhe/Shunt-release/shunt-honk/install.sh | PANEL_BRANCH=shunt-honk SHUNT_HONK=1 sh
#   没有 curl 时：  wget -qO- https://ghfast.top/https://raw.githubusercontent.com/Skycnhe/Shunt-release/shunt-honk/install.sh | PANEL_BRANCH=shunt-honk SHUNT_HONK=1 sh
#   GitHub 下载默认自动走加速镜像（ghfast.top → gh-proxy.com → 直连，失败自动换下一个，校验失败也换源重试）；
#   可用 GH_PROXY=https://你的加速地址/ 自定义加速前缀（排在最前面）。依赖缺失自动补齐（Alpine apk / Debian apt）。
#   下载方式 GH_MODE=auto|proxy|direct（默认 auto）：auto=加速优先失败切直连，proxy=只走 GH 加速，direct=只直连。
#   例：curl -fsSL https://ghfast.top/https://raw.githubusercontent.com/Skycnhe/Shunt-release/shunt-honk/install.sh | GH_MODE=proxy PANEL_BRANCH=shunt-honk SHUNT_HONK=1 sh
#   --cn           国内网络：apk 换国内镜像（GitHub 加速默认已开，此参数主要换 apk 源）
#   --update-core  重新下载最新 honk-core 与 geo 数据
#   --https        生成自签名证书并让面板使用 https://（也可之后在“设置”里开关）
#   --selftest     安装后用真实核心校验多种配置场景（selftest.sh）
#   --honk / SHUNT_HONK=1   兼容旧命令，honk 版默认即装 honk-core，此参数可省略
#   --honk-check   只检测 honk 运行环境（内核 / BTF / bpffs / NFQUEUE / 转发 / 依赖包）就退出，
#                  不需要 root、不安装任何东西；也可用环境变量 SHUNT_HONK_CHECK=1
# 系统要求：x86_64 / aarch64，宿主机内核 6.12+、BTF、bpffs、NFQUEUE；LXC 需特权容器（见 README.md）
set -e
SRC="$(cd "$(dirname "$0")" && pwd)"
GH="${GH_PROXY:-}"   # 自定义加速前缀（可选），如 GH_PROXY=https://ghfast.top/
# GitHub 下载加速镜像（公开前缀代理，2026-12 实测可用；失败自动轮换，最后直连兜底）
GH_MIRRORS="https://ghfast.top/ https://gh-proxy.com/"
GH_MODE="${GH_MODE:-auto}"
case "$GH_MODE" in auto|proxy|direct) ;; *) GH_MODE=auto ;; esac
# 下载源顺序（DIRECT=直连）：auto 加速→直连，proxy 只加速，direct 只直连
case "$GH_MODE" in
  proxy) GH_PRES="$GH $GH_MIRRORS" ;;
  direct) GH_PRES="DIRECT" ;;
  *) GH_PRES="$GH $GH_MIRRORS DIRECT" ;;
esac
# 下载一个 GitHub 地址到文件：自定义加速 → 加速镜像 → 直连，逐个尝试（连接超时 8 秒快速换源）。
# 用法 gh_dl <url> <outfile> [总超时秒]；没有 curl 时用 wget 兜底
gh_dl() {
  _u="$1"; _o="$2"; _t="${3:-180}"
  for _pre in $GH_PRES; do
    [ "$_pre" = DIRECT ] && _pre=""
    if command -v curl >/dev/null 2>&1; then
      curl -fsSL --connect-timeout 8 --retry 1 -m "$_t" -o "$_o" "${_pre}$_u" 2>/dev/null && [ -s "$_o" ] && return 0
    elif command -v wget >/dev/null 2>&1; then
      wget -q -T 30 -O "$_o" "${_pre}$_u" 2>/dev/null && [ -s "$_o" ] && return 0
    else
      return 1
    fi
    rm -f "$_o"
  done
  return 1
}
# 只直连下载（不走任何加速镜像）：SHA256SUMS 等校验清单必须来自 GitHub 本身，
# 否则镜像同时供清单和文件、校验自循环。拿不到清单就不自动装未校验文件
gh_dl_direct() {
  _u="$1"; _o="$2"; _t="${3:-60}"
  if command -v curl >/dev/null 2>&1; then
    curl -fsSL --connect-timeout 8 --retry 1 -m "$_t" -o "$_o" "$_u" 2>/dev/null && [ -s "$_o" ] && return 0
  elif command -v wget >/dev/null 2>&1; then
    wget -q -T 30 -O "$_o" "$_u" 2>/dev/null && [ -s "$_o" ] && return 0
  fi
  rm -f "$_o"; return 1
}
# 同 gh_dl，但下载后按 MAN（git blob sha1）/ SUMS（sha256）校验，校验不过换下一个源重试
gh_dl_verify() {
  _u="$1"; _o="$2"; _f="$3"
  for _pre in $GH_PRES; do
    [ "$_pre" = DIRECT ] && _pre=""
    if command -v curl >/dev/null 2>&1; then
      curl -fsSL --connect-timeout 8 --retry 1 -m 120 -o "$_o" "${_pre}$_u" 2>/dev/null || { rm -f "$_o"; continue; }
    elif command -v wget >/dev/null 2>&1; then
      wget -q -T 30 -O "$_o" "${_pre}$_u" 2>/dev/null || { rm -f "$_o"; continue; }
    else
      return 1
    fi
    [ -s "$_o" ] || { rm -f "$_o"; continue; }
    if [ -f "$MAN" ]; then
      _want=$(awk -v f="$_f" '$2==f{print $1}' "$MAN")
      _got=$({ printf 'blob %d\000' "$(wc -c < "$_o")"; cat "$_o"; } | sha1sum | cut -d' ' -f1)
      [ -n "$_want" ] && [ "$_want" = "$_got" ] && return 0
      echo "!! $_f 经 ${_pre:-直连} 下载校验失败，换源重试"
    elif [ -f "$SUMS" ]; then
      _want=$(awk -v f="$_f" '{p=$2; sub(/^\*/, "", p)} p==f{print $1}' "$SUMS")
      _got=$(sha256sum "$_o" | cut -d' ' -f1)
      [ -n "$_want" ] && [ "$_want" = "$_got" ] && return 0
      echo "!! $_f 经 ${_pre:-直连} 下载与 SHA256SUMS 不一致，换源重试"
    else
      return 0
    fi
    rm -f "$_o"
  done
  return 1
}
REPO="${PANEL_REPO:-Skycnhe/Shunt-release}"; BRANCH="${PANEL_BRANCH:-shunt-honk}"
CN=""; UPDATE_CORE=""; HTTPS=""; SELFTEST=""; HONK=1; HONK_CHECK="${SHUNT_HONK_CHECK:-}"; HONK_FAILED=""; FAIL=""
# 原子安装：先写同目录临时名再 mv，运行中的面板/服务不读到半截文件；已有文件留 .bak
atomic_install() {  # $1=src $2=dst $3=mode
  _d=$(dirname "$2"); mkdir -p "$_d" || return 1
  _t="$2.new$$"
  install -m "$3" "$1" "$_t" || { rm -f "$_t"; return 1; }
  [ -f "$2" ] && cp -p "$2" "$2.bak" 2>/dev/null || true
  mv -f "$_t" "$2"
}
# data.json 原子改写（python 读改写经临时文件+fsync+replace，保留 600）
# 代码必须经参数传：以前用 stdin heredoc 传代码、函数内 python3 - <<'PYEOF' 又占了 stdin，
# exec(sys.stdin.read()) 恒读到空串——--https 标志/更新通道都没写上却报成功（假成功）
data_rewrite() {  # $1 为 python 代码，变量 d 为 dict，改完自动落盘；空代码算失败不假报
  [ -n "$1" ] || return 1
  python3 - "$1" <<'PYEOF'
import json, os, sys
p = os.environ.get("PANEL_DATA_JSON", "/etc/mihomo-panel/data.json")
with open(p) as f:
    d = json.load(f)
exec(sys.argv[1])
tmp = "%s.new%d" % (p, os.getpid())
fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, "w") as f:
    json.dump(d, f, ensure_ascii=False, indent=2)
    f.flush(); os.fsync(f.fileno())
os.replace(tmp, p)
os.chmod(p, 0o600)
dfd = os.open(os.path.dirname(p), os.O_RDONLY)
try: os.fsync(dfd)
finally: os.close(dfd)
PYEOF
}
for a in "$@"; do
  case "$a" in
    --cn) CN=1 ;;
    --update-core) UPDATE_CORE=1 ;;
    --https) HTTPS=1 ;;
    --selftest) SELFTEST=1 ;;
    --honk) HONK=1 ;;
    --honk-check) HONK_CHECK=1 ;;
    *) echo "未知参数 $a"; exit 1 ;;
  esac
done

# ---- honk 核心（daeuniverse/honk，eBPF 透明代理，唯一核心）----
# 下载 honk-core（musl 静态版，Alpine / Debian 通用）到 /usr/local/bin/honk-core、
# geo 数据到 /etc/honk/geo。依赖包由下面的 PKGS 与 apt 清单自动补齐；honk_check 只检测并报告。
HONK_MISSING=""
honk_host_hints() {
  cat <<'EOF'
   容器里补不了的要在宿主机（PVE）上做，逐条粘贴执行：
   # 1) 宿主机加载 eBPF / NFQUEUE 模块，并开机自加载
   modprobe sch_ingress cls_bpf nft_queue xt_NFQUEUE
   printf 'sch_ingress\ncls_bpf\nnft_queue\nxt_NFQUEUE\n' > /etc/modules-load.d/honk.conf
   # 2) 宿主机开启 IP 转发并持久化
   sysctl -w net.ipv4.ip_forward=1
   echo 'net.ipv4.ip_forward=1' > /etc/sysctl.d/99-honk.conf
   # 3) PVE 特权容器：把下面三行加进 /etc/pve/lxc/<ID>.conf（<ID> 换容器编号），然后重启容器
   #    lxc.cgroup2.devices.allow: c 10:200 rwm
   #    lxc.mount.entry: /dev/net/tun dev/net/tun none bind,create=file
   #    lxc.mount.entry: bpffs sys/fs/bpf bpf defaults,create=dir 0 0
   # 4) 内核需 6.12+ 且带 BTF：uname -r 看版本，ls /sys/kernel/btf/vmlinux 看 BTF（不够只能升级宿主机）
   补齐后在容器里重跑检测：SHUNT_HONK_CHECK=1 sh install.sh
EOF
}
# 只检测不安装：逐项报告，缺的汇总到 HONK_MISSING 并打印宿主机补法；全过返回 0
honk_check() {
  HONK_MISSING=""
  echo ">> honk 环境检测（架构 / 内核 / BTF / bpffs / NFQUEUE / 转发 / 依赖包）"
  case "$(uname -m)" in
    x86_64) echo "   [OK] 架构 x86_64" ;;
    aarch64|arm64) echo "   [OK] 架构 aarch64" ;;
    *) HONK_MISSING="$HONK_MISSING arch"; echo "   [缺] 架构 $(uname -m)：honk 只支持 x86_64 / aarch64" ;;
  esac
  # 内核 >= 6.12（容器里 uname -r 就是宿主机内核，正是要查的那个）
  _kr=$(uname -r); _kmaj=${_kr%%.*}; _krest=${_kr#*.}; _kmin=${_krest%%.*}
  case "$_kmaj" in ''|*[!0-9]*) _kmaj=0 ;; esac
  case "$_kmin" in ''|*[!0-9]*) _kmin=0 ;; esac
  if [ "$_kmaj" -gt 6 ] || { [ "$_kmaj" = 6 ] && [ "$_kmin" -ge 12 ]; }; then
    echo "   [OK] 内核 $_kr（>= 6.12）"
  else
    HONK_MISSING="$HONK_MISSING kernel"; echo "   [缺] 内核 $_kr < 6.12：honk 需要 6.12+（容器看宿主机内核，只能升级宿主机）"
  fi
  if [ -e /sys/kernel/btf/vmlinux ]; then echo "   [OK] BTF（/sys/kernel/btf/vmlinux）"
  else HONK_MISSING="$HONK_MISSING btf"; echo "   [缺] BTF：没有 /sys/kernel/btf/vmlinux，宿主机内核需开启 CONFIG_DEBUG_INFO_BTF"; fi
  if grep -q ' /sys/fs/bpf bpf ' /proc/mounts 2>/dev/null; then echo "   [OK] bpffs 已挂载（/sys/fs/bpf）"
  else HONK_MISSING="$HONK_MISSING bpffs"; echo "   [缺] bpffs 未挂载：/sys/fs/bpf 不是 bpf 文件系统"; fi
  if [ -e /proc/net/nf_queue ] || grep -qwE 'nft_queue|xt_NFQUEUE|nfnetlink_queue' /proc/modules 2>/dev/null; then
    echo "   [OK] NFQUEUE 模块已加载"
  elif modinfo nft_queue >/dev/null 2>&1; then
    HONK_MISSING="$HONK_MISSING nfqueue"; echo "   [缺] NFQUEUE 模块存在但未加载（宿主机 modprobe nft_queue xt_NFQUEUE）"
  else
    HONK_MISSING="$HONK_MISSING nfqueue"; echo "   [缺] NFQUEUE 模块未加载（nft_queue / xt_NFQUEUE）"
  fi
  if [ "$(sysctl -n net.ipv4.ip_forward 2>/dev/null)" = 1 ]; then echo "   [OK] IPv4 转发已开启"
  else HONK_MISSING="$HONK_MISSING ip_forward"; echo "   [缺] IPv4 转发未开启（net.ipv4.ip_forward=0）"; fi
  if [ -c /dev/net/tun ]; then echo "   [OK] /dev/net/tun 存在"
  else HONK_MISSING="$HONK_MISSING tun"; echo "   [缺] 没有 /dev/net/tun（LXC 靠宿主机配置放行，见下）"; fi
  _miss_cmd=""
  for c in curl python3 ip nft tar sha256sum; do command -v $c >/dev/null 2>&1 || _miss_cmd="$_miss_cmd $c"; done
  [ -e /etc/ssl/certs/ca-certificates.crt ] || _miss_cmd="$_miss_cmd ca-certificates"
  if [ -z "$_miss_cmd" ]; then
    echo "   [OK] 依赖包齐全（curl python3 iproute2 nftables tar coreutils ca-certificates）"
  else
    HONK_MISSING="$HONK_MISSING pkgs"
    echo "   [缺] 依赖命令缺失:$_miss_cmd（正式安装时自动补齐；手动装：Alpine 用 apk add python3 curl ca-certificates iproute2 nftables，Debian 用 apt-get install -y 同名包）"
  fi
  if [ -x /usr/local/bin/honk-core ]; then echo "   [OK] honk-core 已安装（/usr/local/bin/honk-core）"
  else echo "   [--] honk-core 未安装（正式安装时自动下载）"; fi
  if [ -z "$HONK_MISSING" ]; then echo ">> honk 环境检测通过"; return 0; fi
  echo "!! honk 环境检测未通过，缺:$HONK_MISSING"
  honk_host_hints
  return 1
}
# 下载 honk-core + geo 数据。失败只大声报告并置 HONK_FAILED，不中止面板安装
# （面板能打开但核心起不来，补齐网络后重跑安装即可）
honk_install() {
  case "$(uname -m)" in
    x86_64) HONK_ARCH=x86_64 ;;
    aarch64|arm64) HONK_ARCH=aarch64 ;;
    *) echo "!! honk 只支持 x86_64 / aarch64，本机 $(uname -m)：无法安装 honk-core"; HONK_FAILED=1; return 0 ;;
  esac
  mkdir -p /etc/honk/geo
  # 能在本机补的先补（裸机 / 特权容器有效；普通容器里失败也不要紧，结尾检测会给宿主机命令）
  sysctl -qw net.ipv4.ip_forward=1 2>/dev/null || true
  for m in sch_ingress cls_bpf nft_queue xt_NFQUEUE; do modprobe "$m" 2>/dev/null || true; done
  grep -q ' /sys/fs/bpf bpf ' /proc/mounts 2>/dev/null || mount -t bpf bpf /sys/fs/bpf 2>/dev/null || true
  if [ -x /usr/local/bin/honk-core ] && [ -z "$UPDATE_CORE" ] \
      && /usr/local/bin/honk-core -v >/dev/null 2>&1; then
    echo ">> honk-core 已安装且能运行，跳过下载（更新 honk 核心请加 --update-core）"
  else
    echo ">> 获取 honk 最新版本（daeuniverse/honk）"
    _tmp=$(mktemp -d)
    # 用 GitHub API 拿资产直链（版本号在资产名里的写法以发布页为准，不猜）：先试最新正式版，
    # 没有正式版时（honk 目前只有预发布）取发布列表里最新一个带 musl full 包的发布。
    # SHA256SUMS 与资产在同一发布目录下，直接由资产地址推导，保证校验的是同一批文件
    # 只取 v* 版本标签，跳过 debug 滚动预发布（debug 包不是给用户装的）
    _api_json=""
    # GitHub API 永不走加速镜像，三档都直连
    _api_json=$(curl -fsSL --connect-timeout 8 --retry 1 -m 20 "https://api.github.com/repos/daeuniverse/honk/releases?per_page=20" 2>/dev/null || true)
    _url=$(printf '%s' "$_api_json" \
      | HONK_ARCH="$HONK_ARCH" python3 -c '
import json, os, sys
arch = os.environ["HONK_ARCH"]
try:
    rels = json.load(sys.stdin)
except Exception:
    rels = []
for r in rels if isinstance(rels, list) else []:
    if not str(r.get("tag_name") or "").startswith("v"):
        continue
    for a in r.get("assets") or []:
        u = str(a.get("browser_download_url") or "")
        if u.endswith("-" + arch + "-unknown-linux-musl-full.tar.gz"):
            print(u); raise SystemExit
' 2>/dev/null || true)
    _ver=""; _sums_url=""
    if [ -n "$_url" ]; then
      _ver=$(printf '%s' "$_url" | sed -n 's#.*/releases/download/\([^/]*\)/.*#\1#p')
      _sums_url="${_url%/*}/SHA256SUMS"
      echo ">> honk 版本 $_ver（v* 预发布 / 正式版，已跳过 debug 滚动包）"
    else
      # API 完全不通时的兜底：跟随 releases/latest 跳转拿 tag，按命名规律拼资产名
      _ver=""
      for _pre in $GH_PRES; do
        [ "$_pre" = DIRECT ] && _pre=""
        _ver=$(curl -fsSI --connect-timeout 8 -m 20 "${_pre}https://github.com/daeuniverse/honk/releases/latest" 2>/dev/null | sed -n 's/^[Ll]ocation:.*\/tag\///p' | tr -d '\r' | head -n1)
        [ -n "$_ver" ] && break
      done
      if [ -n "$_ver" ]; then
        _url="https://github.com/daeuniverse/honk/releases/download/$_ver/honk-core-$_ver-$HONK_ARCH-unknown-linux-musl-full.tar.gz"
        _sums_url="https://github.com/daeuniverse/honk/releases/download/$_ver/SHA256SUMS"
      fi
    fi
    _asset=${_url##*/}
    if [ -z "$_url" ]; then
      echo "!! 取不到 honk 最新版本（GitHub 不通？可设置 GH_PROXY=加速前缀），honk-core 未安装"; HONK_FAILED=1
    elif ! gh_dl_direct "$_sums_url" "$_tmp/SHA256SUMS" 60; then
      echo "!! 直连 GitHub 取不到 honk 的 SHA256SUMS（校验清单不走加速镜像，防自循环），不安装未校验的 honk-core"; HONK_FAILED=1
    else
      _want=$(awk -v f="$_asset" '{p=$2; sub(/^\*/, "", p)} p==f{print $1}' "$_tmp/SHA256SUMS")
      # 资产逐源下载并校验：某个加速镜像下错包/不完整时自动换下一个源
      _got=""
      for _pre in $GH_PRES; do
        [ "$_pre" = DIRECT ] && _pre=""
        if command -v curl >/dev/null 2>&1; then
          curl -fL --connect-timeout 8 --retry 1 -m 300 -o "$_tmp/$_asset" "${_pre}$_url" 2>/dev/null || continue
        else
          wget -q -T 60 -O "$_tmp/$_asset" "${_pre}$_url" 2>/dev/null || continue
        fi
        _got=$(sha256sum "$_tmp/$_asset" 2>/dev/null | cut -d' ' -f1)
        [ -n "$_want" ] && [ "$_want" = "$_got" ] && break
        echo "!! honk-core 经 ${_pre:-直连} 下载校验不一致，换源重试"
        _got=""; rm -f "$_tmp/$_asset"
      done
      if [ -z "$_want" ] || [ -z "$_got" ]; then
        echo "!! honk-core 下载失败或与 SHA256SUMS 不一致（各加速源与直连都试过），honk-core 未安装"; HONK_FAILED=1
      else
        echo ">> honk-core $_ver SHA256 校验通过"
        # 只取压缩包里的 honk-core 一个文件；--no-same-owner 避免 Alpine 上 tar 按包内 uid chown 失败
        mkdir -p "$_tmp/x"
        # 安全解压：只取 honk-core 普通文件，拒绝链接/路径穿越/超大成员（不整包 tar -x）
        if python3 - "$_tmp/$_asset" "$_tmp/x/honk-core" <<'PYEOF'
import os, sys, tarfile
src, dst = sys.argv[1], sys.argv[2]
with tarfile.open(src, "r:gz") as tf:
    count = 0
    for m in tf:
        count += 1
        if count > 64:
            raise SystemExit("成员过多")
        if m.issym() or m.islnk() or m.name.startswith("/") or ".." in m.name.split("/"):
            raise SystemExit("含链接/路径穿越成员: " + m.name)
        if m.isfile() and os.path.basename(m.name) == "honk-core":
            if m.size > 200 << 20:
                raise SystemExit("honk-core 异常过大")
            data = tf.extractfile(m).read(200 << 20)
            with open(dst, "wb") as f:
                f.write(data)
            break
    else:
        raise SystemExit("包里没有 honk-core")
PYEOF
        then
          _bin="$_tmp/x/honk-core"
          if [ -x /usr/local/bin/honk-core ]; then
            cp /usr/local/bin/honk-core /usr/local/bin/honk-core.bak.new$$ \
              && mv /usr/local/bin/honk-core.bak.new$$ /usr/local/bin/honk-core.bak
          fi
          atomic_install "$_bin" /usr/local/bin/honk-core 755
          echo ">> honk-core 已安装到 /usr/local/bin/honk-core"
        else
          echo "!! 解压 honk-core 失败（包里没找到 honk-core？），honk-core 未安装"; HONK_FAILED=1
        fi
      fi
    fi
    rm -rf "$_tmp"
  fi
  # GEO 校验下载：.sha256sum 只直连 GitHub 取（防镜像自循环），dat 可走镜像但必须校验；
  # 已有文件先校验、坏了重下；两个都下好校验再一起换，不留新旧配对混版
  _geo_base="https://github.com/Loyalsoldier/v2ray-rules-dat/releases/latest/download"
  _geo_ok=1; _geo_staged=""
  for f in geosite.dat geoip.dat; do
    _want=""
    _sums_tmp=$(mktemp)
    if gh_dl_direct "$_geo_base/$f.sha256sum" "$_sums_tmp" 60; then
      _want=$(awk -v f="$f" '{p=$2; sub(/^\*/, "", p); n=split(p,a,"/")} a[n]==f{print $1}' "$_sums_tmp")
    fi
    rm -f "$_sums_tmp"
    if [ -s /etc/honk/geo/$f ] && [ -z "$UPDATE_CORE" ]; then
      if [ -n "$_want" ] && [ "$(sha256sum /etc/honk/geo/$f | cut -d' ' -f1)" = "$_want" ]; then
        echo ">> geo 数据 $f 已存在且校验通过，跳过"
        continue
      elif [ -z "$_want" ]; then
        echo "!! 取不到 $f 的校验值（直连 GitHub 失败）：保留现有文件未校验，网络恢复后重跑 --update-core 复核"
        continue
      else
        echo "!! 现有 geo 数据 $f 校验不一致，重新下载"
      fi
    fi
    if [ -z "$_want" ]; then
      echo "!! 取不到 $f 的校验值（直连 GitHub 失败），不安装未校验的 geo 数据"; HONK_FAILED=1; _geo_ok=""
      continue
    fi
    echo ">> 下载 honk geo 数据 $f（Loyalsoldier/v2ray-rules-dat，SHA256 校验）"
    _staged=/etc/honk/geo/$f.tmp$$
    if gh_dl "$_geo_base/$f" "$_staged" 300 && [ -s "$_staged" ] \
        && [ "$(sha256sum "$_staged" | cut -d' ' -f1)" = "$_want" ]; then
      _geo_staged="$_geo_staged $f"
    else
      rm -f "$_staged"
      echo "!! 下载 $f 失败或校验不一致（加速镜像与直连都试过）：honk 缺 geo 数据起不来，补齐网络后重跑安装"; HONK_FAILED=1; _geo_ok=""
    fi
  done
  if [ -n "$_geo_ok" ]; then
    for f in $_geo_staged; do mv -f /etc/honk/geo/$f.tmp$$ /etc/honk/geo/$f; done
  else
    # 一对里只成一个且现有配对齐全时不换，保留旧配对；缺文件时先装下好的
    if [ -s /etc/honk/geo/geosite.dat ] && [ -s /etc/honk/geo/geoip.dat ]; then
      for f in $_geo_staged; do rm -f /etc/honk/geo/$f.tmp$$; done
      [ -n "$_geo_staged" ] && echo "!! geo 只下好一部分，已保留现有配对不混版"
    else
      for f in $_geo_staged; do mv -f /etc/honk/geo/$f.tmp$$ /etc/honk/geo/$f; done
    fi
  fi
  return 0
}
if [ -n "$HONK_CHECK" ]; then
  if honk_check; then exit 0; else exit 1; fi
fi
[ "$(id -u)" = 0 ] || { echo "请用 root 运行"; exit 1; }

# 系统：Alpine（OpenRC，原有方式，不变）/ Debian、Ubuntu（systemd，v9.2.0）
OS=alpine
if [ ! -f /etc/alpine-release ]; then
  if [ -f /etc/debian_version ] && command -v systemctl >/dev/null 2>&1 && [ -d /run/systemd/system ]; then OS=debian
  else echo "本脚本只支持 Alpine Linux，或使用 systemd 的 Debian / Ubuntu"; exit 1; fi
fi
REL=$(cut -d. -f1,2 /etc/alpine-release 2>/dev/null)
ONLINE_DEPS=1
if [ "$OS" = debian ]; then
  [ -n "$CN" ] && echo ">> 国内模式：GitHub 加速镜像自动轮换（apt 软件源保持系统设置）"
  echo ">> 安装依赖（apt）"
  export DEBIAN_FRONTEND=noninteractive
  apt-get update >/dev/null 2>&1 || echo "!! apt-get update 失败，继续尝试安装"
  for p in curl wget ca-certificates python3 nftables iproute2 gzip tar tzdata kmod coreutils python3-yaml; do
    dpkg -s "$p" >/dev/null 2>&1 || apt-get install -y --no-install-recommends "$p" >/dev/null 2>&1 \
      || { apt-get update >/dev/null 2>&1; apt-get install -y --no-install-recommends "$p" >/dev/null 2>&1 || echo "!! 依赖 $p 安装失败"; }
  done
  [ -n "$HTTPS" ] && { dpkg -s openssl >/dev/null 2>&1 || apt-get install -y openssl >/dev/null 2>&1; }
  ONLINE_DEPS=""
fi
if [ -n "$ONLINE_DEPS" ]; then
if [ -n "$CN" ]; then
  MIRROR="${APK_MIRROR:-mirrors.ustc.edu.cn}"
  echo ">> 国内模式：apk 镜像 $MIRROR，GitHub 加速镜像自动轮换"
  sed -i -E "s#https?://[^/]+/alpine#https://$MIRROR/alpine#g" /etc/apk/repositories
fi

echo ">> 补齐软件源（main + community）"
BASE=$(sed -n -E 's#^(https?://[^ ]*/alpine)/.*#\1#p' /etc/apk/repositories | head -n1)
BASE="${BASE:-https://dl-cdn.alpinelinux.org/alpine}"
sed -i -E "s@^#[[:space:]]*(.*/v$REL/community)@\1@" /etc/apk/repositories
for r in main community; do
  grep -Eq "^[^#].*/(v$REL|edge|latest-stable)/$r/?[[:space:]]*$" /etc/apk/repositories || echo "$BASE/v$REL/$r" >> /etc/apk/repositories
done

echo ">> 安装依赖"
PKGS="curl wget ca-certificates python3 nftables iproute2 gzip tar tzdata kmod coreutils"
if ! apk update >/dev/null 2>&1; then
  echo "!! apk update 失败，自动换国内镜像重试"
  sed -i -E "s#https?://[^/]+/alpine#https://mirrors.ustc.edu.cn/alpine#g" /etc/apk/repositories
  apk update >/dev/null 2>&1 || { echo "!! apk update 仍失败，请检查网络/软件源"; exit 1; }
fi
for p in $PKGS; do
  apk add --no-cache "$p" >/dev/null 2>&1 || {
    echo "!! 依赖 $p 安装失败，换国内镜像重试"
    sed -i -E "s#https?://[^/]+/alpine#https://mirrors.ustc.edu.cn/alpine#g" /etc/apk/repositories
    apk update >/dev/null 2>&1
    apk add --no-cache "$p" >/dev/null 2>&1 || echo "!! 依赖 $p 仍安装失败"
  }
done
fi
for c in curl python3 nft ip tar sha256sum; do command -v $c >/dev/null || { echo "!! 缺少 $c，安装中止"; exit 1; }; done
update-ca-certificates >/dev/null 2>&1 || true

# 通过 wget | sh 运行时本地没有项目文件：从 GitHub 拉取（文件清单见仓库的 update-files.txt）
# 本地源必须完整（server/index/selftest/init/systemd 齐全）才认：当前目录里 stray 的
# 一个 server.py 不能冒充源码包。SHUNT_FORCE_DOWNLOAD=1 强制走下载
_src_complete=""
if [ -z "${SHUNT_FORCE_DOWNLOAD:-}" ] && [ -f "$SRC/server.py" ] && [ -f "$SRC/index.html" ] \
    && [ -f "$SRC/selftest.sh" ] && [ -f "$SRC/init.d/shunt" ] && [ -f "$SRC/init.d/shunt-core" ] \
    && [ -f "$SRC/systemd/shunt-core.sh" ] && [ -f "$SRC/systemd/shunt.service" ]; then
  _src_complete=1
fi
if [ -z "$_src_complete" ]; then
  SRC=$(mktemp -d)
  # 能连上 GitHub API 时锁定到具体提交，并按 Git blob SHA1 校验每个文件；连不上时只能不校验
  MAN="$SRC/.manifest"
  REF=$(python3 - "$REPO" "$BRANCH" "$MAN" <<'PY' 2>/dev/null
import json, sys, urllib.request
repo, br, out = sys.argv[1:4]
get = lambda u: json.load(urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "shunt-install"}), timeout=15))
c = get(f"https://api.github.com/repos/{repo}/commits/{br}")
t = get(f"https://api.github.com/repos/{repo}/git/trees/{c['commit']['tree']['sha']}?recursive=1")
open(out, "w").write("".join(f"{x['sha']} {x['path']}\n" for x in t["tree"] if x["type"] == "blob"))
print(c["sha"])
PY
)
  SUMS="$SRC/.sha256sums"
  if [ -z "$REF" ]; then
    REF="$BRANCH"; rm -f "$MAN"
    # API 限流 / 不通时改用发布分支里的 SHA256SUMS 校验；清单只从 GitHub 直连取（不走加速镜像，
    # 否则镜像同时供清单和文件、校验自循环）
    if gh_dl_direct "https://raw.githubusercontent.com/$REPO/$BRANCH/SHA256SUMS" "$SUMS" 60; then
      if grep -q ' server.py$' "$SUMS" && command -v sha256sum >/dev/null 2>&1; then echo ">> GitHub API 不可用，改用 SHA256SUMS 校验（清单直连 GitHub 取得）"; else rm -f "$SUMS"; fi
    else
      rm -f "$SUMS"
    fi
    if [ ! -f "$SUMS" ] && [ "${SHUNT_ALLOW_UNVERIFIED:-}" != 1 ]; then
      echo "!! 无法从 GitHub 本身取得校验值（API 与 SHA256SUMS 直连都失败）：不自动安装未校验文件，安装中止。"
      echo "   检查网络 / 代理后重试；确认风险要继续时加 SHUNT_ALLOW_UNVERIFIED=1 重跑"
      exit 1
    fi
    [ -f "$SUMS" ] || echo "!! SHUNT_ALLOW_UNVERIFIED=1：下载的文件不做完整性校验（自担风险）"
  fi
  RAW="https://raw.githubusercontent.com/$REPO/$REF"
  echo ">> 下载面板文件 ($REPO@$REF，加速镜像自动轮换)"
  FILES="server.py index.html selftest.sh init.d/shunt init.d/shunt-core systemd/shunt.service systemd/shunt-core.service systemd/shunt-core.sh systemd/rc-service systemd/rc-update"
  if gh_dl_verify "$RAW/update-files.txt" "$SRC/update-files.txt" "update-files.txt"; then
    L=$(sed 's/#.*//' "$SRC/update-files.txt" | tr -s ' \t\r' '\n' | grep -E '^[A-Za-z0-9_][A-Za-z0-9_./-]*$' | grep -v '\.\.' | tr '\n' ' ')
    [ -n "$L" ] && FILES="update-files.txt $L"
  fi
  for f in $FILES; do
    mkdir -p "$SRC/$(dirname "$f")"
    gh_dl_verify "$RAW/$f" "$SRC/$f" "$f" || { echo "!! 下载 $f 失败或校验不一致（加速镜像与直连都试过，可设置 GH_PROXY=加速前缀 后重试）"; exit 1; }
  done
fi

case "$(uname -m)" in
  x86_64|aarch64|arm64) ;;
  *) echo "不支持的架构 $(uname -m)（honk 只支持 x86_64 / aarch64）"; exit 1 ;;
esac

# 面板目录沿用历史路径 /opt/mihomo-panel、数据 /etc/mihomo-panel（升级覆盖不丢设置）
mkdir -p /etc/mihomo-panel /opt/mihomo-panel /etc/honk/geo
# honk-core + geo 数据（唯一核心）：依赖已由上面的 PKGS / apt 逻辑补齐；
# 放在服务重启之前，重启直接用新二进制
honk_install

echo ">> 安装面板"
atomic_install "$SRC/server.py" /opt/mihomo-panel/server.py 644 || FAIL=1
atomic_install "$SRC/index.html" /opt/mihomo-panel/index.html 644 || FAIL=1
atomic_install "$SRC/selftest.sh" /opt/mihomo-panel/selftest.sh 755 || FAIL=1
for f in icon.svg icon-180.png icon-512.png; do
  [ -f "$SRC/$f" ] && { atomic_install "$SRC/$f" /opt/mihomo-panel/$f 644 || FAIL=1; }
done
if [ "$OS" = debian ]; then
  # systemd：服务单元 + 核心辅助脚本；rc-service / rc-update 兼容层（面板和文档里的命令照常可用，系统已有 OpenRC 时不装）
  mkdir -p /opt/mihomo-panel/systemd
  for f in shunt-core.sh rc-service rc-update; do
    atomic_install "$SRC/systemd/$f" /opt/mihomo-panel/systemd/$f 755 || FAIL=1
  done
  atomic_install "$SRC/systemd/shunt.service" /etc/systemd/system/shunt.service 644 || FAIL=1
  atomic_install "$SRC/systemd/shunt-core.service" /etc/systemd/system/shunt-core.service 644 || FAIL=1
  for c in rc-service rc-update; do
    if ! command -v $c >/dev/null 2>&1 || [ "$(command -v $c)" = "/usr/local/sbin/$c" ]; then
      atomic_install "$SRC/systemd/$c" /usr/local/sbin/$c 755 || FAIL=1
    fi
  done
  systemctl daemon-reload || FAIL=1
else
# v7.7.6 起服务名为 shunt（面板）/ shunt-core（核心）：覆盖安装旧版时先停掉并删除旧服务
for s in mihomo-panel mihomo; do
  if [ -f /etc/init.d/$s ]; then
    rc-service $s stop >/dev/null 2>&1; rc-update del $s default >/dev/null 2>&1; rc-service $s zap >/dev/null 2>&1; rm -f /etc/init.d/$s
  fi
done
atomic_install "$SRC/init.d/shunt" /etc/init.d/shunt 755 || FAIL=1
atomic_install "$SRC/init.d/shunt-core" /etc/init.d/shunt-core 755 || FAIL=1
fi

if [ ! -f /etc/mihomo-panel/data.json ]; then
  printf '{"secret":"","mode":"rule","subs":[],"rules":[],"update_channel":"honk"}\n' > /etc/mihomo-panel/data.json.new$$
  chmod 600 /etc/mihomo-panel/data.json.new$$
  mv /etc/mihomo-panel/data.json.new$$ /etc/mihomo-panel/data.json
  NEWPW=1
fi
chmod 600 /etc/mihomo-panel/data.json
# 面板在线更新通道固定 honk（honk 专用版只跟 shunt-honk 分支，不切回多核心正式版）
if data_rewrite 'd["update_channel"] = "honk"'; then echo ">> 面板更新通道：honk"
else echo "!! 没能把更新通道设为 honk，可在面板「设置 → 备份与更新」里切换"; FAIL=1; fi

if [ -n "$HTTPS" ]; then
  echo ">> 生成自签名证书"
  if python3 /opt/mihomo-panel/server.py --gen-cert >/dev/null; then
    if data_rewrite 'd["https"] = True'; then echo ">> HTTPS 已开启（证书已生成、https 标志已写入）"
    else echo "!! 证书已生成但 https 标志没能写入 data.json：面板仍以 HTTP 运行，可在设置里开启 HTTPS"; FAIL=1; fi
  else
    echo "!! 生成自签名证书失败：未开启 HTTPS，面板仍以 HTTP 运行（装 openssl 后可在设置里开启）"
    FAIL=1
  fi
fi

# 开启 IP 转发并持久化（honk eBPF 透明代理需要）。非特权容器里这些都会失败：
# 逐条容错只警告不中止（以前 sysctl 裸奔在 set -e 下装一半退出，结尾的特权提示都打不出来）
mkdir -p /etc/sysctl.d 2>/dev/null || true
printf 'net.ipv4.ip_forward=1\n' > /etc/sysctl.d/99-mihomo-panel.conf 2>/dev/null \
  || echo "!! 写不了 /etc/sysctl.d/99-mihomo-panel.conf（非特权容器？IP 转发要在宿主机开启，见结尾检测报告）"
grep -q '^net.ipv4.ip_forward' /etc/sysctl.conf 2>/dev/null \
  || echo 'net.ipv4.ip_forward=1' >> /etc/sysctl.conf 2>/dev/null || true
sysctl -qw net.ipv4.ip_forward=1 2>/dev/null \
  || echo "!! 容器内开不了 IP 转发（net.ipv4.ip_forward）：非特权容器要在宿主机开启，见结尾检测报告的宿主机命令"
[ "$OS" = alpine ] && { rc-update add sysctl boot >/dev/null 2>&1 || true; }  # systemd 开机自动加载 /etc/sysctl.d

# 运行环境：容器（LXC / Docker）没有自己的内核，eBPF 模块、bpffs、设备要在宿主机上准备
CT=""
if [ -e /dev/.lxc-boot-id ] || grep -q ' lxcfs ' /proc/self/mountinfo 2>/dev/null || grep -q '/lxc' /proc/1/cgroup 2>/dev/null; then CT=lxc
elif [ -f /.dockerenv ] || [ -f /run/.containerenv ] || grep -Eq '/(docker|kubepods)' /proc/1/cgroup 2>/dev/null; then CT=docker; fi
[ -n "$CT" ] && echo ">> 检测到 $CT 容器：内核模块、bpffs、设备由宿主机提供（LXC 需特权容器）"
# honk eBPF 需要的模块：裸机上加载并设开机自加载（容器里由宿主机负责，见结尾检测报告）
if [ -z "$CT" ]; then
  for m in sch_ingress cls_bpf nft_queue xt_NFQUEUE; do
    modprobe "$m" 2>/dev/null || echo "!! 无法加载内核模块 $m（honk 可能起不来）"
    if [ "$OS" = debian ]; then
      mkdir -p /etc/modules-load.d 2>/dev/null || true
      grep -qx "$m" /etc/modules-load.d/honk.conf 2>/dev/null || echo "$m" >> /etc/modules-load.d/honk.conf 2>/dev/null || true
    else
      grep -qx "$m" /etc/modules 2>/dev/null || echo "$m" >> /etc/modules 2>/dev/null || true
    fi
  done
  grep -q ' /sys/fs/bpf bpf ' /proc/mounts 2>/dev/null || mount -t bpf bpf /sys/fs/bpf 2>/dev/null || true
fi
[ -c /dev/net/tun ] || { mkdir -p /dev/net 2>/dev/null && mknod /dev/net/tun c 10 200 2>/dev/null && chmod 666 /dev/net/tun 2>/dev/null; } || echo "!! 建不了 /dev/net/tun（非特权容器要在宿主机放行，见结尾检测报告）"

# 升级安装：先记下各策略组当前选择（v6 地区组改名，如「🇺🇸 美国」→「🇺🇸 美国自动优选」），面板启动后按新名称恢复
[ -z "$NEWPW" ] && python3 /opt/mihomo-panel/server.py --snapshot >/dev/null 2>&1 || true
python3 /opt/mihomo-panel/server.py --gen >/dev/null || { echo "!! 生成 honk 配置失败（面板启动后会再生成；核心起不来时看结尾检测报告）"; FAIL=1; }
if [ -n "$SELFTEST" ]; then
  echo ">> 校验配置"
  sh /opt/mihomo-panel/selftest.sh || { echo "!! 自检未全部通过，请把输出反馈给作者"; FAIL=1; }
fi
# 服务启停失败只警告不中止：结尾 honk_check 的特权 / 环境提示必须能打出来
if [ "$OS" = debian ]; then
  systemctl enable shunt-core.service shunt.service >/dev/null 2>&1 || { echo "!! 服务开机自启设置失败"; FAIL=1; }
  systemctl restart shunt-core.service || { echo "!! shunt-core 服务启动失败（见结尾检测报告）"; FAIL=1; }
  systemctl restart shunt.service || { echo "!! shunt 面板服务启动失败"; FAIL=1; }
else
rc-update add shunt-core default >/dev/null 2>&1 || { echo "!! shunt-core 开机自启设置失败"; FAIL=1; }
rc-update add shunt default >/dev/null 2>&1 || { echo "!! shunt 开机自启设置失败"; FAIL=1; }
rc-service shunt-core restart || { echo "!! shunt-core 服务启动失败（非特权容器？见结尾检测报告）"; FAIL=1; }
rc-service shunt restart || { echo "!! shunt 面板服务启动失败"; FAIL=1; }
fi

# honk 环境检测放最后：IP 转发等已由上面的流程设置好，报告的是最终状态；缺什么当场报清并给宿主机命令
echo
honk_check || true

PORT=$(sed -n 's/^[[:space:]]*\(export[[:space:]]\{1,\}\)\{0,1\}PANEL_PORT=["'"'"']\{0,1\}\([0-9]\{1,5\}\).*/\2/p' /etc/conf.d/shunt 2>/dev/null | tail -n 1)
PORT=${PORT:-8080}
IP=$(ip -4 route get 1.1.1.1 2>/dev/null | sed -n 's/.*src \([0-9.]*\).*/\1/p')
SCHEME=http; grep -q '"https": *true' /etc/mihomo-panel/data.json && [ -f /etc/mihomo-panel/cert.pem ] && SCHEME=https
echo
echo "========= Shunt 分流 · 安装完成 ========="
echo " 面板地址: ${SCHEME}://${IP:-本机IP}:${PORT}"
[ "$SCHEME" = https ] && echo " （自签名证书，浏览器提示不安全时选择继续访问）"
echo " 面板默认没有密码、只允许局域网访问（100.64/10 CGNAT 段无密码不放行）：局域网设备都能管理，建议在 设置 → 通知与安全 → 面板密码 设置密码"
echo " 客户端把 网关 和 DNS 都设为 ${IP:-本机IP} 即可走透明代理"
echo " honk eBPF 透明代理（无 7890 代理口 / FakeIP）；DNS、广告拦截、分流预设都在面板里配置"
echo " 配置自检: sh /opt/mihomo-panel/selftest.sh"
if [ -n "$HONK_FAILED" ]; then echo " honk-core 安装未完成（见上方 !! 提示）：面板能打开但核心起不来，补齐后重跑安装命令"
elif [ -n "$HONK_MISSING" ]; then echo " honk-core 已装好，但环境还缺:$HONK_MISSING（按上方宿主机命令补齐、重启容器后核心自动接管）"
else echo " honk 环境就绪，核心已启动：添加订阅后即可分流（设置 → 核心 → honk 核心可体检 / 更新 / 快照）"; fi
[ "$OS" = debian ] && echo " 服务: systemctl restart shunt-core / shunt（rc-service 命令同样可用）；日志: /var/log/mihomo.log、journalctl -u shunt-core" \
  && echo " 系统防火墙（ufw / firewalld）需要自己放行面板端口和局域网转发"
echo "==========================================="
# 关键步骤失败时 exit 非 0（以前装一半失败也 exit 0，自动化/用户都以为装好了）
if [ -n "$FAIL" ] || [ -n "$HONK_FAILED" ] || [ -n "$HONK_MISSING" ]; then
  echo "!! 安装未完全成功（见上方 !! 提示），修复后重跑安装命令"
  exit 1
fi
exit 0
