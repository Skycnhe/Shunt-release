# 更新记录与详细说明

## v9.2.52 实验（shunt-honk 分支）：修复 YouTube 封面黑屏、视频无法播放（广告白名单误打直连）
data.json 格式不变。
- 修复（真机根因）：广告拦截白名单是「例外放行」不是「直连」，但 honk 路由生成把 allow / allow-important 写成 `-> direct`，内置视频白名单里的 ytimg.com、googlevideo.com 等国外视频 CDN 被打成直连，国内直连被墙超时——YouTube 页面能开（geosite:youtube 走流媒体组）、封面黑屏、视频不播。改为国内白名单（geosite:cn）直连、国外白名单走代理，国外视频 CDN 跟流媒体组（与 geosite:youtube 同出口）；DNS 层白名单原本就是国内 default / 国外 remote，不变
- 修复：面板 IPv6 关闭时 DNS 请求拒 AAAA（qtype(aaaa) -> reject），避免客户端拿 AAAA 走主路由 IPv6 绕开旁路由或卡 IPv6；IPv6 开启时不加此规则
- 测试：样例订阅 + 广告拦截开启生成 config.dae，断言 ytimg/googlevideo 不再无条件直连、国外视频 CDN -> streaming、IPv6 关时含 qtype(aaaa) 拒、开时不含；真 honk-core v0.1.0-beta.7 --mock-ebpf 校验运行

