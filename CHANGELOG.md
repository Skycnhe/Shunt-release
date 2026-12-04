# 更新记录与详细说明

## v9.2.21 正式版：mihomo 代理 DNS 带国内网段 ECS，名单外的国内网站不再被分到代理
data.json 格式不变。
- 修复（分流）：mihomo 经节点发出的代理 DNS 带上国内网段 ECS（223.5.5.0/24，sing-box 版本早已这样做）。GEOIP,CN 匹配前要先解析域名，不在 geosite:cn 里的国内域名经海外节点解析会拿到海外 CDN 的 IP，GEOIP,CN 不命中、落到「漏网之鱼」走代理。只影响分流判断用的解析，真正直连时仍由直连 DNS 解析，不暴露真实 IP；自己写了 ecs= 的 DNS 保持原样。Cloudflare（1.1.1.1）不支持 ECS，dns.google 支持
- 测试：tests/test_v9219.py 增加 with_ecs 与生成配置的断言（只有 nameserver 带 ECS，直连 / 节点域名 / 默认 DNS 不带）；真实内核 corecheck 通过

