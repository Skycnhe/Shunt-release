#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# systemd 版核心服务的辅助脚本（shunt-core.service 调用），逻辑与 Alpine 的 init.d/shunt-core 相同：
#   pre  清空并留存上次的核心日志、生成 /etc/honk/config.dae
#   run  写 pid 文件后 exec honk-core（日志写 /var/log/mihomo.log）
# 唯一核心 honk-core（eBPF 透明代理，不需要 TProxy / TUN / nftables 规则）。
export DAE_LOCATION_ASSET="/etc/honk/geo"
case "$1" in
pre)
    for f in /var/log/mihomo.log; do
        if [ -f "$f" ] && [ -s "$f" ]; then
            mv -f "$f.2" "$f.3" 2>/dev/null; mv -f "$f.1" "$f.2" 2>/dev/null; mv -f "$f" "$f.1" 2>/dev/null
        fi
        : > "$f" 2>/dev/null
    done
    mkdir -p /etc/honk/geo
    if python3 /opt/mihomo-panel/server.py --gen >/var/log/mihomo-gen.log 2>&1; then
        rm -f /etc/honk/.gen-failed
    else
        date +%s > /etc/honk/.gen-failed 2>/dev/null
        echo "honk 配置生成失败（看 /var/log/mihomo-gen.log）$([ -f /etc/honk/config.dae ] && echo '，暂用旧配置启动' || echo '')" >&2
    fi
    if [ ! -x /usr/local/bin/honk-core ]; then
        echo "honk-core 未安装（/usr/local/bin/honk-core 不存在），请在面板「设置 → 核心 → honk 核心」下载，或重新运行 install.sh" >&2
        exit 1
    fi
    if [ ! -f /etc/honk/config.dae ]; then
        echo "honk 配置 /etc/honk/config.dae 不存在（生成失败？看面板日志）" >&2
        exit 1
    fi
    ;;
run)
    echo $$ > /run/shunt-core.pid
    exec /usr/local/bin/honk-core -c /etc/honk/config.dae >>/var/log/mihomo.log 2>&1
    ;;
esac
