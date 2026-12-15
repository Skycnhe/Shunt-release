#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Shunt 分流 —— mihomo 旁路由面板一键安装 (Alpine Linux；v9.2.0 起也支持 Debian / Ubuntu + systemd)
# 用法: sh install.sh [--cn] [--update-core] [--https] [--selftest] [--honk] [--honk-check]
# 离线安装包（面板 + 全部内核 + 依赖，GitHub Releases「offline」）:
#   一键: wget -qO- https://raw.githubusercontent.com/Skycnhe/Shunt-release/shunt/offline.sh | sh
#   本地: tar xzf shunt-offline-aarch64-alpine3.24.tar.gz && sh shunt-offline/install.sh
# 一键安装（无需先下载仓库）:
#   国外: wget -qO- https://raw.githubusercontent.com/Skycnhe/Shunt-release/shunt/install.sh | sh
#   国内: wget -qO- https://ghfast.top/https://raw.githubusercontent.com/Skycnhe/Shunt-release/shunt/install.sh | sh -s -- --cn
#   --cn           国内网络：apk 换国内镜像，GitHub 下载走加速代理（默认 https://ghfast.top/，可用 GH_PROXY 覆盖）
#   --update-core  重新下载最新 mihomo 核心
#   --https        生成自签名证书并让面板使用 https://（也可之后在“设置”里开关）
#   --selftest     安装后用真实核心校验多种配置场景（selftest.sh）
#   --honk         额外安装 honk 核心（eBPF 透明代理，daeuniverse/honk 的 musl 静态版 + geo 数据）；
#                  也可用环境变量 SHUNT_HONK=1。不改变默认核心，装完在面板「设置 → 核心 → 内核」里切换。
#                  只支持 x86_64 / aarch64，宿主机需内核 6.12+、BTF、bpffs、NFQUEUE（见 README-HONK.md）
#   --honk-check   只检测 honk 运行环境（内核 / BTF / bpffs / NFQUEUE / 转发 / 依赖包）就退出，
#                  不需要 root、不安装任何东西；也可用环境变量 SHUNT_HONK_CHECK=1
set -e
SRC="$(cd "$(dirname "$0")" && pwd)"
GH="${GH_PROXY:-}"   # 国内可设置 GH_PROXY=https://ghfast.top/ 加速
REPO="${PANEL_REPO:-Skycnhe/Shunt-release}"; BRANCH="${PANEL_BRANCH:-shunt}"
CN=""; UPDATE_CORE=""; HTTPS=""; SELFTEST=""; HONK="${SHUNT_HONK:-}"; HONK_CHECK="${SHUNT_HONK_CHECK:-}"; HONK_FAILED=""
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
# honk 实验分支：带 --honk / SHUNT_HONK=1 时默认从 shunt-honk 分支下载面板文件
# （否则 install.sh 虽从 shunt-honk 拉取，面板文件却会装回正式版 shunt 分支，面板里没有 honk 入口）。
# 显式设置 PANEL_BRANCH 时以用户设置为准。
if [ -n "$HONK" ] && [ -z "${PANEL_BRANCH:-}" ]; then BRANCH=shunt-honk; fi

# ---- honk 核心（daeuniverse/honk，eBPF 透明代理）----
# 默认不装：--honk / SHUNT_HONK=1 时才额外下载 honk-core（musl 静态版，Alpine / Debian 通用）到
# /usr/local/bin/honk-core、geo 数据到 /etc/honk/geo，不改变默认核心（面板里手动切换）。
# 依赖包 python3 / curl / ca-certificates / iproute2 / nftables / tar / coreutils 已在下面的
# PKGS 与 apt 清单里，由现有逻辑自动补齐，这里不重复安装；honk_check 只检测并报告。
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
  else echo "   [--] honk-core 未安装（--honk / SHUNT_HONK=1 安装时自动下载）"; fi
  if [ -z "$HONK_MISSING" ]; then echo ">> honk 环境检测通过"; return 0; fi
  echo "!! honk 环境检测未通过，缺:$HONK_MISSING"
  honk_host_hints
  return 1
}
# 下载 honk-core + geo 数据。失败只大声报告并置 HONK_FAILED，不中止面板安装（mihomo 照常可用，
# 补齐后重跑带 --honk 的安装即可）；不切换默认核心
honk_install() {
  case "$(uname -m)" in
    x86_64) HONK_ARCH=x86_64 ;;
    aarch64|arm64) HONK_ARCH=aarch64 ;;
    *) echo "!! honk 只支持 x86_64 / aarch64，本机 $(uname -m)：跳过 honk-core 下载（面板与 mihomo 不受影响）"; HONK_FAILED=1; return 0 ;;
  esac
  mkdir -p /etc/honk/geo
  # 能在本机补的先补（裸机 / 特权容器有效；普通容器里失败也不要紧，结尾检测会给宿主机命令）
  sysctl -qw net.ipv4.ip_forward=1 2>/dev/null || true
  for m in sch_ingress cls_bpf nft_queue xt_NFQUEUE; do modprobe "$m" 2>/dev/null || true; done
  grep -q ' /sys/fs/bpf bpf ' /proc/mounts 2>/dev/null || mount -t bpf bpf /sys/fs/bpf 2>/dev/null || true
  if [ -x /usr/local/bin/honk-core ] && [ -z "$UPDATE_CORE" ]; then
    echo ">> honk-core 已安装，跳过下载（更新 honk 核心请加 --update-core）"
  else
    echo ">> 获取 honk 最新版本（daeuniverse/honk）"
    _tmp=$(mktemp -d)
    # 用 GitHub API 拿资产直链（版本号在资产名里的写法以发布页为准，不猜）：先试最新正式版，
    # 没有正式版时（honk 目前只有预发布）取发布列表里最新一个带 musl full 包的发布。
    # SHA256SUMS 与资产在同一发布目录下，直接由资产地址推导，保证校验的是同一批文件
    # 只取 v* 版本标签，跳过 debug 滚动预发布（debug 包不是给用户装的）
    _url=$(curl -fsSL --retry 2 -m 20 'https://api.github.com/repos/daeuniverse/honk/releases?per_page=20' 2>/dev/null \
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
      _ver=$(curl -fsSI -m 20 "${GH}https://github.com/daeuniverse/honk/releases/latest" 2>/dev/null | sed -n 's/^[Ll]ocation:.*\/tag\///p' | tr -d '\r' | head -n1)
      if [ -n "$_ver" ]; then
        _url="https://github.com/daeuniverse/honk/releases/download/$_ver/honk-core-$_ver-$HONK_ARCH-unknown-linux-musl-full.tar.gz"
        _sums_url="https://github.com/daeuniverse/honk/releases/download/$_ver/SHA256SUMS"
      fi
    fi
    _asset=${_url##*/}
    if [ -z "$_url" ]; then
      echo "!! 取不到 honk 最新版本（GitHub API 不通？国内请加 --cn 或设置 GH_PROXY），honk-core 未安装"; HONK_FAILED=1
    elif ! curl -fL --retry 3 -o "$_tmp/$_asset" "${GH}$_url"; then
      echo "!! 下载 honk-core 失败（$_asset，国内请加 --cn 或设置 GH_PROXY），honk-core 未安装"; HONK_FAILED=1
    elif [ -z "$_sums_url" ] || ! curl -fsSL --retry 3 -o "$_tmp/SHA256SUMS" "${GH}$_sums_url"; then
      echo "!! 取不到 honk 的 SHA256SUMS，不安装未校验的 honk-core"; HONK_FAILED=1
    else
      _want=$(awk -v f="$_asset" '{p=$2; sub(/^\*/, "", p)} p==f{print $1}' "$_tmp/SHA256SUMS")
      _got=$(sha256sum "$_tmp/$_asset" | cut -d' ' -f1)
      if [ -z "$_want" ] || [ "$_want" != "$_got" ]; then
        echo "!! honk-core 与 SHA256SUMS 不一致（下载不完整或被篡改），安装中止（仅 honk，面板继续）"; HONK_FAILED=1
      else
        echo ">> honk-core $_ver SHA256 校验通过"
        # 只取压缩包里的 honk-core 一个文件；--no-same-owner 避免 Alpine 上 tar 按包内 uid chown 失败
        mkdir -p "$_tmp/x"
        if tar --no-same-owner -xzf "$_tmp/$_asset" -C "$_tmp/x" && _bin=$(find "$_tmp/x" -type f -name honk-core | head -n1) && [ -n "$_bin" ]; then
          [ -x /usr/local/bin/honk-core ] && cp /usr/local/bin/honk-core /usr/local/bin/honk-core.bak
          install -m 755 "$_bin" /usr/local/bin/honk-core.new && mv /usr/local/bin/honk-core.new /usr/local/bin/honk-core
          echo ">> honk-core 已安装到 /usr/local/bin/honk-core"
        else
          echo "!! 解压 honk-core 失败（包里没找到 honk-core？），honk-core 未安装"; HONK_FAILED=1
        fi
      fi
    fi
    rm -rf "$_tmp"
  fi
  for f in geosite.dat geoip.dat; do
    if [ -s /etc/honk/geo/$f ] && [ -z "$UPDATE_CORE" ]; then continue; fi
    echo ">> 下载 honk geo 数据 $f（Loyalsoldier/v2ray-rules-dat）"
    if curl -fL --retry 3 -o /etc/honk/geo/$f.tmp "${GH}https://github.com/Loyalsoldier/v2ray-rules-dat/releases/latest/download/$f" \
        && [ -s /etc/honk/geo/$f.tmp ]; then
      mv -f /etc/honk/geo/$f.tmp /etc/honk/geo/$f
    else
      rm -f /etc/honk/geo/$f.tmp
      echo "!! 下载 $f 失败（国内请加 --cn 或设置 GH_PROXY）：honk 缺 geo 数据起不来，补齐网络后重跑 --honk"; HONK_FAILED=1
    fi
  done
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
# 离线安装包：同目录有 offline/（内核、geo 数据、apk 依赖），全程不需要联网
OFF=""; [ -f "$SRC/server.py" ] && [ -f "$SRC/offline/VERSION" ] && OFF="$SRC/offline"
PKGS="curl wget ca-certificates python3 nftables iptables ip6tables iproute2 gzip tar tzdata kmod coreutils"
[ -n "$HTTPS" ] && PKGS="$PKGS openssl"
ONLINE_DEPS=1
if [ -n "$OFF" ] && [ "$OS" = debian ]; then
  echo ">> 离线安装包：内核与 geo 数据用包里的，依赖用 apt 安装（包内的 apk 依赖只适用于 Alpine）"
elif [ -n "$OFF" ]; then
  echo ">> 离线安装包：$(tr '\n' ' ' < "$OFF/VERSION")"
  BREL=$(sed -n 's/^alpine=//p' "$OFF/VERSION"); BARCH=$(sed -n 's/^arch=//p' "$OFF/VERSION")
  [ "$BARCH" = "$(uname -m)" ] || { echo "!! 安装包是 $BARCH 的，本机是 $(uname -m)，请下载对应架构的包"; exit 1; }
  [ "$BREL" = "$REL" ] || echo "!! 安装包按 Alpine $BREL 打包，本机是 $REL：包内依赖装不上时会改为联网安装"
  echo ">> 安装依赖（包内离线源）"
  if apk add --no-network --allow-untrusted --repositories-file /dev/null --repository "$OFF/apk" $PKGS openssl py3-yaml >/tmp/shunt-apk.log 2>&1; then
    ONLINE_DEPS=""
  else
    echo "!! 包内依赖安装失败（详情 /tmp/shunt-apk.log），改为联网安装"
  fi
fi
if [ "$OS" = debian ]; then
  [ -n "$CN" ] && GH="${GH:-https://ghfast.top/}" && echo ">> 国内模式：GitHub 加速 $GH（apt 软件源保持系统设置）"
  echo ">> 安装依赖（apt）"
  export DEBIAN_FRONTEND=noninteractive
  apt-get update >/dev/null 2>&1 || echo "!! apt-get update 失败，继续尝试安装"
  for p in curl wget ca-certificates python3 nftables iproute2 gzip tar tzdata kmod coreutils conntrack python3-yaml; do
    dpkg -s "$p" >/dev/null 2>&1 || apt-get install -y --no-install-recommends "$p" >/dev/null 2>&1 || echo "!! 依赖 $p 安装失败"
  done
  [ -n "$HTTPS" ] && { dpkg -s openssl >/dev/null 2>&1 || apt-get install -y openssl >/dev/null 2>&1; }
  ONLINE_DEPS=""
fi
if [ -n "$ONLINE_DEPS" ]; then
if [ -n "$CN" ]; then
  GH="${GH:-https://ghfast.top/}"
  MIRROR="${APK_MIRROR:-mirrors.ustc.edu.cn}"
  echo ">> 国内模式：apk 镜像 $MIRROR，GitHub 加速 $GH"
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
apk update >/dev/null || { echo "!! apk update 失败，请检查网络/软件源（国内请加 --cn）"; exit 1; }
for p in $PKGS; do apk add --no-cache "$p" >/dev/null 2>&1 || echo "!! 依赖 $p 安装失败"; done
fi
for c in curl python3 nft ip gunzip; do command -v $c >/dev/null || { echo "!! 缺少 $c，安装中止"; exit 1; }; done
update-ca-certificates >/dev/null 2>&1 || true

# 通过 wget | sh 运行时本地没有项目文件：从 GitHub 拉取（文件清单见仓库的 update-files.txt）
if [ ! -f "$SRC/server.py" ]; then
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
    # v9.2.2：API 限流 / 不通时改用发布分支里的 SHA256SUMS 校验（先从 GitHub 直接取，取不到再走加速地址）
    if curl -fsSL --retry 2 -m 20 -o "$SUMS" "https://raw.githubusercontent.com/$REPO/$BRANCH/SHA256SUMS" 2>/dev/null \
        || { [ -n "$GH" ] && curl -fsSL --retry 2 -m 20 -o "$SUMS" "${GH}https://raw.githubusercontent.com/$REPO/$BRANCH/SHA256SUMS" 2>/dev/null; }; then
      if grep -q ' server.py$' "$SUMS" && command -v sha256sum >/dev/null 2>&1; then echo ">> GitHub API 不可用，改用 SHA256SUMS 校验"; else rm -f "$SUMS"; fi
    else
      rm -f "$SUMS"
    fi
    [ -f "$SUMS" ] || echo "!! 无法访问 GitHub API，分支里也取不到 SHA256SUMS：下载的文件不做完整性校验"
  fi
  RAW="${GH}https://raw.githubusercontent.com/$REPO/$REF"
  echo ">> 下载面板文件 ($REPO@$REF)"
  FILES="server.py index.html tproxy.sh selftest.sh init.d/shunt init.d/shunt-core systemd/shunt.service systemd/shunt-core.service systemd/shunt-core.sh systemd/rc-service systemd/rc-update"
  if curl -fsSL --retry 3 -o "$SRC/update-files.txt" "$RAW/update-files.txt"; then
    L=$(sed 's/#.*//' "$SRC/update-files.txt" | tr -s ' \t\r' '\n' | grep -E '^[A-Za-z0-9_][A-Za-z0-9_./-]*$' | grep -v '\.\.' | tr '\n' ' ')
    [ -n "$L" ] && FILES="update-files.txt $L"
  fi
  for f in $FILES; do
    mkdir -p "$SRC/$(dirname "$f")"
    curl -fsSL --retry 3 -o "$SRC/$f" "$RAW/$f" || { echo "!! 下载 $f 失败（国内请加 --cn 或设置 GH_PROXY）"; exit 1; }
    if [ -f "$MAN" ]; then
      want=$(awk -v f="$f" '$2==f{print $1}' "$MAN")
      got=$({ printf 'blob %d\000' "$(wc -c < "$SRC/$f")"; cat "$SRC/$f"; } | sha1sum | cut -d' ' -f1)
      [ -n "$want" ] && [ "$want" = "$got" ] || { echo "!! $f 校验失败（可能被篡改或下载不完整），安装中止"; exit 1; }
    elif [ -f "$SUMS" ]; then
      want=$(awk -v f="$f" '{p=$2; sub(/^\*/, "", p)} p==f{print $1}' "$SUMS")
      got=$(sha256sum "$SRC/$f" | cut -d' ' -f1)
      [ -n "$want" ] && [ "$want" = "$got" ] || { echo "!! $f 与 SHA256SUMS 不一致（可能被篡改、下载不完整或分支刚好在更新，可稍后重试），安装中止"; exit 1; }
    fi
  done
fi

case "$(uname -m)" in
  x86_64) ARCH=amd64-compatible ;;
  aarch64|arm64) ARCH=arm64 ;;
  armv7l|armv8l) ARCH=armv7 ;;
  *) echo "不支持的架构 $(uname -m)"; exit 1 ;;
esac

mkdir -p /etc/mihomo/providers /etc/mihomo-panel /opt/mihomo-panel /etc/sing-box/rules
if [ -n "$OFF" ]; then
  # 内核：没装过或带 --update-core 时用包里的（旧的留 .bak，面板里可回滚）
  for b in mihomo mihomo-smart sing-box; do
    [ -f "$OFF/bin/$b" ] || continue
    if [ ! -x /usr/local/bin/$b ] || [ -n "$UPDATE_CORE" ]; then
      [ -x /usr/local/bin/$b ] && ! cmp -s "$OFF/bin/$b" /usr/local/bin/$b && cp /usr/local/bin/$b /usr/local/bin/$b.bak
      cp "$OFF/bin/$b" /usr/local/bin/$b.new && chmod 755 /usr/local/bin/$b.new && mv /usr/local/bin/$b.new /usr/local/bin/$b
      echo ">> 安装内核 $b"
    fi
  done
  for f in geoip.dat geosite.dat geoip.metadb Model.bin; do
    [ -f "$OFF/geo/$f" ] && { [ -s /etc/mihomo/$f ] && [ -z "$UPDATE_CORE" ] || cp "$OFF/geo/$f" /etc/mihomo/$f; }
  done
  for f in "$OFF"/sb-rules/*; do [ -f "$f" ] && { [ -s "/etc/sing-box/rules/${f##*/}" ] || cp "$f" /etc/sing-box/rules/; }; done
elif [ ! -x /usr/local/bin/mihomo ] || [ -n "$UPDATE_CORE" ]; then
  echo ">> 获取 mihomo 最新版本"
  VER=$(curl -fsSL --retry 3 "${GH}https://github.com/MetaCubeX/mihomo/releases/latest/download/version.txt" | tr -d ' \r\n')
  [ -n "$VER" ] || VER=$(curl -fsSL https://api.github.com/repos/MetaCubeX/mihomo/releases/latest | sed -n 's/.*"tag_name": *"\([^"]*\)".*/\1/p' | head -n1)
  [ -n "$VER" ] || { echo "获取版本失败，可设置 GH_PROXY 后重试"; exit 1; }
  echo ">> 下载 mihomo $VER ($ARCH)"
  # 下载中断时 gunzip 会报错：只有完整解压成功才替换，不留半截二进制
  if curl -fL "${GH}https://github.com/MetaCubeX/mihomo/releases/download/$VER/mihomo-linux-$ARCH-$VER.gz" | gunzip > /usr/local/bin/mihomo.new \
      && [ -s /usr/local/bin/mihomo.new ]; then
    chmod +x /usr/local/bin/mihomo.new && mv /usr/local/bin/mihomo.new /usr/local/bin/mihomo
  else
    rm -f /usr/local/bin/mihomo.new; echo "!! 下载 mihomo 失败，可设置 GH_PROXY 后重试"; exit 1
  fi
fi

for f in geoip.dat geosite.dat geoip.metadb; do
  # 先写 .tmp，完整下载成功才 mv：中断留下的残缺文件非空，以前会被 [ -s ] 当成已下载而跳过，mihomo 加载不了
  [ -s /etc/mihomo/$f ] || { echo ">> 下载 $f"
    if curl -fL --retry 3 -o /etc/mihomo/$f.tmp "${GH}https://github.com/MetaCubeX/meta-rules-dat/releases/download/latest/$f" \
        && [ -s /etc/mihomo/$f.tmp ]; then mv -f /etc/mihomo/$f.tmp /etc/mihomo/$f
    else rm -f /etc/mihomo/$f.tmp; echo "!! 下载 $f 失败（国内请加 --cn 或设置 GH_PROXY）"; exit 1; fi; }
done

# honk 核心（可选）：依赖包已由上面的 PKGS / apt 逻辑补齐，这里只下载 honk-core + geo 数据；
# 放在服务重启之前，当前核心已是 honk 时重启直接用新二进制。不带 --honk 时完全不走这条路
[ -n "$HONK" ] && honk_install

echo ">> 安装面板"
cp "$SRC/server.py" "$SRC/index.html" "$SRC/tproxy.sh" "$SRC/selftest.sh" /opt/mihomo-panel/
for f in icon.svg icon-180.png icon-512.png; do [ -f "$SRC/$f" ] && cp "$SRC/$f" /opt/mihomo-panel/; done
chmod +x /opt/mihomo-panel/tproxy.sh /opt/mihomo-panel/selftest.sh
if [ "$OS" = debian ]; then
  # systemd：服务单元 + 核心辅助脚本；rc-service / rc-update 兼容层（面板和文档里的命令照常可用，系统已有 OpenRC 时不装）
  mkdir -p /opt/mihomo-panel/systemd
  cp "$SRC/systemd/shunt-core.sh" "$SRC/systemd/rc-service" "$SRC/systemd/rc-update" /opt/mihomo-panel/systemd/
  chmod 755 /opt/mihomo-panel/systemd/shunt-core.sh /opt/mihomo-panel/systemd/rc-service /opt/mihomo-panel/systemd/rc-update
  cp "$SRC/systemd/shunt.service" "$SRC/systemd/shunt-core.service" /etc/systemd/system/
  for c in rc-service rc-update; do
    if ! command -v $c >/dev/null 2>&1 || [ "$(command -v $c)" = "/usr/local/sbin/$c" ]; then
      install -m 755 "$SRC/systemd/$c" /usr/local/sbin/$c
    fi
  done
  systemctl daemon-reload
else
# v7.7.6 起服务名为 shunt（面板）/ shunt-core（核心）：覆盖安装旧版时先停掉并删除旧服务
for s in mihomo-panel mihomo; do
  if [ -f /etc/init.d/$s ]; then
    rc-service $s stop >/dev/null 2>&1; rc-update del $s default >/dev/null 2>&1; rc-service $s zap >/dev/null 2>&1; rm -f /etc/init.d/$s
  fi
done
cp "$SRC/init.d/shunt" "$SRC/init.d/shunt-core" /etc/init.d/
chmod +x /etc/init.d/shunt /etc/init.d/shunt-core
fi

if [ ! -f /etc/mihomo-panel/data.json ]; then
  printf '{"secret":"","mode":"rule","tproxy":true,"subs":[],"rules":[]}\n' > /etc/mihomo-panel/data.json
  NEWPW=1
fi
chmod 600 /etc/mihomo-panel/data.json
# 从预览分支安装（PANEL_BRANCH=xxx-preview）：面板的在线更新通道设为预览版，以后的在线更新继续跟预览分支；其余配置不动
case "$BRANCH" in *-preview|*-honk)
  UPD_CH=preview; [ "$BRANCH" = "${BRANCH%-honk}" ] || UPD_CH=honk
  UPD_CH="$UPD_CH" python3 - <<'PY' && echo ">> 面板更新通道：$UPD_CH" || echo "!! 没能把更新通道设为 $UPD_CH，可在面板「设置 → 备份与更新」里切换"
import json, os
p = "/etc/mihomo-panel/data.json"
d = json.load(open(p))
if d.get("update_channel") != os.environ["UPD_CH"]:
    d["update_channel"] = os.environ["UPD_CH"]
    json.dump(d, open(p, "w"), ensure_ascii=False, indent=2)
PY
  ;;
esac

if [ -n "$HTTPS" ]; then
  echo ">> 生成自签名证书"
  python3 /opt/mihomo-panel/server.py --gen-cert >/dev/null
  python3 - <<'EOF'
import json
p = "/etc/mihomo-panel/data.json"
d = json.load(open(p)); d["https"] = True
json.dump(d, open(p, "w"), ensure_ascii=False, indent=2)
EOF
fi

# 开启转发并持久化（IPv6 转发由 tproxy.sh 在开启 IPv6 透明代理时设置）
mkdir -p /etc/sysctl.d
printf 'net.ipv4.ip_forward=1\n' > /etc/sysctl.d/99-mihomo-panel.conf
grep -q '^net.ipv4.ip_forward' /etc/sysctl.conf 2>/dev/null || echo 'net.ipv4.ip_forward=1' >> /etc/sysctl.conf
sysctl -qw net.ipv4.ip_forward=1
[ "$OS" = alpine ] && { rc-update add sysctl boot >/dev/null 2>&1 || true; }  # systemd 开机自动加载 /etc/sysctl.d

# 运行环境检测：容器（LXC / Docker）没有自己的内核，模块和设备要在宿主机上准备
CT=""
if [ -e /dev/.lxc-boot-id ] || grep -q ' lxcfs ' /proc/self/mountinfo 2>/dev/null || grep -q '/lxc' /proc/1/cgroup 2>/dev/null; then CT=lxc
elif [ -f /.dockerenv ] || [ -f /run/.containerenv ] || grep -Eq '/(docker|kubepods)' /proc/1/cgroup 2>/dev/null; then CT=docker; fi
[ -n "$CT" ] && echo ">> 检测到 $CT 容器：内核模块、TUN 设备由宿主机提供"
# TUN 模式需要 tun 内核模块；TProxy 需要 nft_tproxy。加载并写入 /etc/modules 开机自动加载（容器里由宿主机负责）
if [ -z "$CT" ]; then
  for m in tun nft_tproxy; do
    modprobe "$m" 2>/dev/null || echo "!! 无法加载内核模块 $m（精简内核可能不支持，对应的代理方式将不可用）"
    if [ "$OS" = debian ]; then
      mkdir -p /etc/modules-load.d; grep -qx "$m" /etc/modules-load.d/shunt.conf 2>/dev/null || echo "$m" >> /etc/modules-load.d/shunt.conf
    else
      grep -qx "$m" /etc/modules 2>/dev/null || echo "$m" >> /etc/modules
    fi
  done
fi
[ -c /dev/net/tun ] || { mkdir -p /dev/net && mknod /dev/net/tun c 10 200 2>/dev/null && chmod 666 /dev/net/tun; }
TUN_OK=""; [ -c /dev/net/tun ] && python3 -c "import fcntl,os,struct;f=os.open('/dev/net/tun',os.O_RDWR);fcntl.ioctl(f,0x400454ca,struct.pack('16sH',b'shuntprobe',0x1001))" 2>/dev/null && TUN_OK=1
# 探测语句与 tproxy.sh 实际下发的写法一致：inet 表里 tproxy ip 前不加 meta nfproto ipv4 时 nft 会拒绝，以前因此误报 TProxy 不可用
TP_OK=""; nft -f - 2>/dev/null <<'NFT' && TP_OK=1
table inet shunt_probe { chain p { type filter hook prerouting priority mangle; meta nfproto ipv4 meta l4proto tcp tproxy ip to 127.0.0.1:1 } }
NFT
nft delete table inet shunt_probe 2>/dev/null || true
[ -n "$TP_OK" ] && echo ">> TProxy 可用（nftables tproxy）" || echo "!! TProxy 不可用：内核缺少 nft_tproxy / nf_tables"
[ -n "$TUN_OK" ] && echo ">> TUN 可用（/dev/net/tun）" || echo "!! TUN 不可用：没有 /dev/net/tun 或无权创建网卡"
if [ "$CT" = lxc ] && { [ -z "$TP_OK" ] || [ -z "$TUN_OK" ]; }; then
  echo "   PVE 宿主机上这样设置后重启容器（<ID> 换成容器编号）："
  [ -z "$TP_OK" ] && echo "     modprobe nft_tproxy && echo nft_tproxy >> /etc/modules"
  [ -z "$TUN_OK" ] && { echo "     在 /etc/pve/lxc/<ID>.conf 末尾加两行："
    echo "       lxc.cgroup2.devices.allow: c 10:200 rwm"
    echo "       lxc.mount.entry: /dev/net/tun dev/net/tun none bind,create=file"; }
  echo "     容器需在 选项 → 功能 里勾选 nesting；非特权容器不能用 TProxy 时可改用特权容器"
fi
[ -z "$TP_OK" ] && [ -z "$TUN_OK" ] && echo "!! TProxy 和 TUN 都不可用：只能把设备的 HTTP/SOCKS 代理指向本机 7890 端口使用"

# 升级安装：先记下各策略组当前选择（v6 地区组改名，如「🇺🇸 美国」→「🇺🇸 美国自动优选」），面板启动后按新名称恢复
[ -z "$NEWPW" ] && python3 /opt/mihomo-panel/server.py --snapshot >/dev/null 2>&1 || true
python3 /opt/mihomo-panel/server.py --gen >/dev/null
if [ -n "$SELFTEST" ]; then
  echo ">> 校验配置"
  sh /opt/mihomo-panel/selftest.sh || echo "!! 自检未全部通过，请把输出反馈给作者"
fi
if [ "$OS" = debian ]; then
  systemctl enable shunt-core.service shunt.service >/dev/null 2>&1
  systemctl restart shunt-core.service
  systemctl restart shunt.service
else
rc-update add shunt-core default >/dev/null
rc-update add shunt default >/dev/null
rc-service shunt-core restart
rc-service shunt restart
fi

# honk 环境检测放最后：IP 转发等已由上面的流程设置好，报告的是最终状态；缺什么当场报清并给宿主机命令
if [ -n "$HONK" ]; then
  echo
  honk_check || true
fi

PORT=$(sed -n 's/^[[:space:]]*\(export[[:space:]]\{1,\}\)\{0,1\}PANEL_PORT=["'"'"']\{0,1\}\([0-9]\{1,5\}\).*/\2/p' /etc/conf.d/shunt 2>/dev/null | tail -n 1)
PORT=${PORT:-8080}
IP=$(ip -4 route get 1.1.1.1 2>/dev/null | sed -n 's/.*src \([0-9.]*\).*/\1/p')
SCHEME=http; grep -q '"https": *true' /etc/mihomo-panel/data.json && [ -f /etc/mihomo-panel/cert.pem ] && SCHEME=https
echo
echo "========= Shunt 分流 · 安装完成 ========="
echo " 面板地址: ${SCHEME}://${IP:-本机IP}:${PORT}"
[ "$SCHEME" = https ] && echo " （自签名证书，浏览器提示不安全时选择继续访问）"
echo " 面板不需要密码，默认只允许局域网访问"
echo " 客户端把 网关 和 DNS 都设为 ${IP:-本机IP} 即可走透明代理"
echo " 代理方式（TProxy / TUN / 关闭）、DNS、广告拦截都在面板“设置 / 广告拦截”里配置"
echo " 配置自检: sh /opt/mihomo-panel/selftest.sh"
if [ -n "$HONK" ]; then
  if [ -n "$HONK_FAILED" ]; then echo " honk 核心安装未完成（见上方 !! 提示），补齐后重跑带 --honk 的安装命令"
  elif [ -n "$HONK_MISSING" ]; then echo " honk-core 已装好，但环境还缺:$HONK_MISSING（按上方宿主机命令补齐、重启容器后再切换）"
  else echo " honk 环境就绪：面板「设置 → 核心 → 内核」切换到 honk 即可（默认核心不变）"; fi
fi
[ "$OS" = debian ] && echo " 服务: systemctl restart shunt-core / shunt（rc-service 命令同样可用）；日志: /var/log/mihomo.log、journalctl -u shunt-core" \
  && echo " 系统防火墙（ufw / firewalld）需要自己放行面板端口和局域网转发"
echo "==========================================="
