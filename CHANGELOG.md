# 更新记录与详细说明

## v9.2.25 正式版：sing-box 下百度等国内网站不再连到海外 IP（延迟 200 ms 上下）
data.json 格式不变。
- 修复（分流，sing-box）：分流前的解析（route 的 resolve）对所有域名都用代理 DNS。sing-box 的直连出站会直接用这次解析的结果（mihomo 直连时会用直连 DNS 重新解析），百度不认 Google 转来的 ECS，www.baidu.com 拿到 103.235.46.x / 103.235.47.x 海外 IP 再直连，概览里百度、淘宝延迟 200 ms 上下甚至超时。现在国内名单（内置国内 App 名单、geosite:cn、private）里的域名用直连 DNS 解析，名单外的仍用带国内网段 ECS 的代理 DNS；DNS 设置里关掉「分流」时与以前相同
- 测试：新增 tests/test_v9225.py（两条 resolve 的顺序、服务器与 ECS、关掉分流时只有一条、规则集缺失时反选条件的处理）；真实内核 corecheck 通过

