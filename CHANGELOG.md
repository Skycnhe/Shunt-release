# 更新记录与详细说明

## v9.2.23 正式版：sing-box 分流前解析改用支持 ECS 的 DNS，mihomo 并发查询去掉不支持 ECS 的 Cloudflare
data.json 格式不变。
- 修复（分流，sing-box）：规则匹配 GEOIP,CN 前的解析（route 的 resolve，带国内网段 client_subnet）以前用代理 DNS 列表第一个，默认是 1.1.1.1；Cloudflare 忽略 ECS，名单外的国内域名还是拿到海外 CDN 的 IP、落进「漏网之鱼」走代理。现在用列表里第一个支持 ECS 的服务器（默认 dns.google），列表里全是 Cloudflare 时用 Quad9 的 ECS 入口 dns11.quad9.net（同一出口）
- 修复（分流，mihomo）：nameserver 是并发查询、用最先回来的结果，Cloudflare 常先回不带国内网段的结果，9.2.21 加的 ECS 被抵消。列表里还有支持 ECS 的服务器时，生成配置时去掉 Cloudflare；只剩一个时补 dns11.quad9.net 保持冗余；全是 Cloudflare 时原样保留。DNS 设置页里的列表不变
- 核实（规则集）：Perfect-Rules 的 ai / youtube / google / crypto / disney / apple 规则集都没有把国内站点指向节点；apple 规则集默认直连
- 测试：tests/test_v9219.py 增加 Cloudflare 识别、mihomo 去掉 Cloudflare、sing-box resolve 用 dns.google / 全 Cloudflare 时用 Quad9 的断言；真实内核 corecheck 通过

