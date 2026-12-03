# 更新记录与详细说明

## v11.7.16 正式版：国内短视频「刷到一半卡一下」相关修复——测速变化不再每 10 分钟断开全部连接、广告拦截不再误拦国内 App 视频域名、拒绝不再变成静默丢弃、直连 DNS 多服务器并发
本版只移植预览版 11.7.15 的这四项修复（与预览版行为相同），不包含其他预览专属改动；data.json 格式不变。
- 修复（魔改内核 reF1nd / MiChongs）：负载均衡组（⚖️ 哈希 / 轮询）按测速结果筛成员，以前每次生成配置都读最新测速，测速一变成员就变：看门狗每 10 分钟的地区分组核对、更新广告 / 规则集 / 订阅都判定「配置变了」，SIGHUP 重载 sing-box，正在播放的视频（直连的也一样）全部断开，重载后补测又可能让下一轮再变。现在与 shunt 分支一致：成员按固定快照（lbsnap.json）筛，只在真正重载时按最新测速刷新；新配置与运行中的只差负载均衡成员时不重载（快照退回原来那份），其他设置变化照常重载、成员同时更新。官方内核没有负载均衡组，不受影响
- 修复：广告拦截列表排在国内 App 直连名单之前，常用列表（秋风、anti-AD、AdGuard DNS、HaGeZi）会拦掉国内 App 自己的视频 / 资源域名。内置视频白名单补上：视频号视频与缩略图（wxsnsdy.tc.qq.com、wxsnsdythumb.wxs.qq.com、wxsnsdyvip.wxs.qq.com）、B站 PCDN（szbdyd.com）、抖音资源下发与主接口（gecko.snssdk.com、ib.snssdk.com）、字节日志 / 安全 SDK（log.snssdk.com、mssdk.bytedance.com）、字节静态资源（sf3-ttcdn-tos.pstatp.com）、快手 zt 接口（zt.gifshow.com）与抖音 / 快手 / 小红书视频 CDN（zjcdn.com、kwaicdn.com、xhscdn.com）。纯广告 SDK（穿山甲 pangolin）与纯统计（data.bilibili.com、mon.zijieapi.com、小红书 t2 / apm-fe / spider-tracker 等）照常拦截。规则集预设 ads（GEOSITE,category-ads-all → REJECT）是你自己选的规则，未改
- 修复：sing-box 的拒绝（REJECT）以前没写 no_drop，同一条规则 30 秒内拒绝超过 50 次就临时改成静默丢弃（日志「dropped due to flooding」），TProxy / TUN 下 App 收不到拒绝要等到超时。现在拒绝规则都带 `no_drop: true`，始终立即拒绝；REJECT-DROP 照旧丢弃
- 改进：直连 DNS 以前只用列表第一个（默认 doh.pub），它不通或抖一下，交给直连 DNS 的查询就要等到超时。内核为 sing-box 1.14 及以上时，这些查询（国内域名的非 A / AAAA 查询、Fake-IP 过滤名单里的国内域名、广告白名单走直连 DNS 的、redir-host 模式下的国内域名）对列表里的全部直连服务器并发查询（evaluate + race），先回 NOERROR / NXDOMAIN 的直接作答，全部失败才照旧交给第一个（与 mihomo 的 nameserver 并发一致）；默认会多出 dns.alidns.com 一个服务器，原有服务器的编号不变。低于 1.14 的内核、直连 DNS 只填了一个时配置与以前完全相同。限制：sing-box 的出站拨号解析（route.default_domain_resolver，Fake-IP 下直连连接拨号前的解析）只能指定一个服务器，仍是列表第一个
- 核实（arm64 sing-box 1.14.6、1.15.0-alpha.15、1.14.6-reF1nd、1.15.0-alpha.15-reF1nd，正式版 11.7.14 与本版对比）：魔改内核下测速变化后两个后端生成的配置以前负载均衡成员不同、看门狗核对与重载各触发一次 SIGHUP，修复后配置不变、0 次，改其他设置时照常重载并按新测速更新成员；开 8 个常用广告列表时上面这些国内 App 域名以前全部 reject、修复后不再拒绝，连续拒绝 70 次以前出现 24 行 flooding 丢弃、修复后 0；把直连第一个服务器换成不通的地址，以前交给直连 DNS 的查询 12 秒超时，修复后约 0.1 秒内由 alidns 作答（Fake-IP 与 redir-host 都试过）。149 个国内短视频测试主机名的匹配结果与预览版 11.7.15 完全相同，实际存在的国内视频 CDN 全部直连
- 测试：新增 tests/test_v11716.py、internal/core/fix_v11716_test.go、internal/singbox/fix_v11716_test.go；no_drop 让几处 reject 用例的期望值加上 no_drop；版本断言移入新测试

