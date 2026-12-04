# 更新记录与详细说明

## v11.7.20 正式版：百度 / 淘宝等国内站点不再连到海外 IP、本地公网不再显示成代理出口、站点延迟不再偏高、代理 DNS 带国内网段 ECS
本版移植 shunt 分支 9.2.19 / 9.2.21 / 9.2.23 / 9.2.25 的修复（Python 与 Go 两个后端）；data.json 格式不变。
- 修复（本地公网）：TUN 模式下「本地公网」与「代理出口」显示同一个境外 IP。直连查询首选的 1.1.1.1 被内置规则固定走「🚀 节点选择」；找物理网卡时不认面板自己的 TUN 网卡（默认名 Meta）；查到的结果等于代理出口也照样显示。现在先经代理端口问国内 IP 回显（myip.ipip.net 不通时换 4.ipw.cn / ip.3322.net / ddns.oray.com），再绑定物理网卡直连问国内回显，最后才试 1.1.1.1 / ipify；面板配置的 TUN 网卡名、sing-box 常见名和内核标记为 TUN 的网卡都不当物理网卡；等于代理出口的结果都不采用，查不到时显示「-」并说明原因
- 新提示（概览）：国内 IP 回显经代理端口查到的也是代理出口时，「本地公网」旁显示「⚠ 国内网站经代理出口」（全局模式，或规则 / 规则集把国内站点指向了节点），这种结果同样缓存 10 分钟
- 修复（站点延迟）：站点不肯复用连接或第二次请求失败时，改用经 mixed 端口 CONNECT 的耗时（核心连上目标后才回 200，约一次到目标的往返），不再显示首次总耗时
- 修复（分流，mihomo）：经节点发出的代理 DNS 加上国内网段 ECS（ecs=223.5.5.0/24），名单外的国内域名经海外节点解析也拿到国内 CDN 的 IP、命中 GEOIP,CN 直连；用户自己写了 ecs= 的不动。nameserver 是并发查询、用最先回来的结果，Cloudflare 忽略 ECS 又常先回：列表里还有别的服务器时生成配置时去掉 Cloudflare，只剩一个时补 dns11.quad9.net；全是 Cloudflare 时原样保留。DNS 设置页里的列表不变
- 修复（分流，sing-box）：规则匹配前的解析（route 的 resolve，带 client_subnet）以前用代理 DNS 列表第一个，默认是 1.1.1.1，ECS 不起作用。现在用列表里第一个支持 ECS 的服务器（默认 dns.google），全是 Cloudflare 时用 dns11.quad9.net（同一出口）
- 修复（分流，sing-box）：sing-box 的 resolve 结果会被直连出站直接拿来连（mihomo 直连时会用直连 DNS 重新解析）。国内名单（cn-apps / geosite:cn / private）以前也经代理 DNS 解析，百度对 Google 的 ECS 不认，www.baidu.com 拿到 103.235.46.x 海外 IP 再直连，延迟 200 ms 上下。现在名单内的域名用直连 DNS 解析，名单外的照旧用带 ECS 的代理 DNS；关闭「国内域名走直连 DNS」时保持一条解析不变
- 测试：新增 tests/test_v11720.py、tests/test_v11720_resolve.py 与 internal/{ipinfo,mihomo,sysopt,singbox}/fix_v11720_test.go；parity 17/17 一致

