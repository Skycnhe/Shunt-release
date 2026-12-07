# 更新记录与详细说明

## v11.7.28 正式版：DNS 层广告拦截的白名单不再强制走直连 DNS
data.json 格式不变。来自对分流规则、DNS、直连 DNS、广告拦截、策略组、测速之间冲突的检查。
- 修复（广告拦截 DNS 层 × 直连 DNS）：打开「DNS 层拦截」后，白名单里的域名以前一律交给直连 DNS 解析。白名单里的国外域名（比如为了让某个网站正常而放行的 Google / YouTube 统计域名）在 redir-host 模式下会拿到国内 DNS 的结果，可能是被污染的 IP，连接失败。现在白名单只是「不拦」：
  - sing-box：DNS 规则改成「命中拦截列表且不在白名单」才返回 NXDOMAIN，放行的域名继续按国内直连 / 代理 DNS 的分流选上游，与没开 DNS 层拦截时完全一样
  - mihomo：nameserver-policy 表达不了交集，白名单改走默认上游（有代理 DNS 时经节点并带国内 ECS，国内域名照样拿到国内 CDN 的地址）
  Python 与 Go 后端同步。路由层的广告拦截规则不变
- 测试：新增 tests/test_ab_allow_dns.py、internal/singbox 与 internal/mihomo 的 TestV11728*（旧代码失败）
- 复查结论（无需改动）：分流规则顺序（DNS 防绕过 → 广告拦截 → 自定义规则 → 规则集 → 内置分流）两个内核一致；国内名单 / 局域网域名的 DNS 上游两个内核一致；策略组测速地址统一为 gstatic generate_204，Google 专用组已复用竞技组；健康检查、带宽择优、定时测速默认关闭，不和策略组自动测速抢节点

