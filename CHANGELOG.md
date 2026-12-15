# 更新记录与详细说明

## v9.2.46 实验（shunt-honk 分支）：honk 专用版，删除其他核心
data.json 格式不变：旧 core 值（mihomo / sing-box 等）自动迁移为 honk。
- 只留 honk-core 一个核心：删除 sing-box、mihomo（含 Smart）等其他核心的配置生成、下载/更新、核心切换、tproxy 规则生成与内核缓存；核心选择默认且唯一 honk，切换核心接口返回明确不支持
- 广告拦截列表在 honk 下真正生效：订阅列表、自定义黑白名单、$important/@@ 例外、限定范围（只拦国内/国外）域名内联进 config.dae 的 domain()/qname() 规则，配合 category-ads-all 拒绝；列表没下载时给出提示
- DNS：国内域名走直连 DNS、国外走代理 DNS、private 走本机、广告域名拒绝；直连/代理各用第一个上游（DoH 优先，udp/tcp/IP 上游也认），面板改 DNS 后重载立即生效
- honk-core 在线更新保留：检查 daeuniverse/honk 最新 v* 版（跳过 debug 滚动预发布）、下载 musl 静态版（aarch64/x86_64）、SHA256 校验、旧版 .bak 回滚、更新后 config.dae mock 校验失败自动回滚
- 不支持（接口返回明确提示，不再 500）：链式代理/落地、WARP、主备故障转移、切换不断连、入口旁路、带宽择优、规则集 RULE-SET、TProxy/TUN 代理方式切换、7890 mixed 口、FakeIP
- README / install.sh / init 脚本改为 honk 专用版：一键安装只装 honk 面板 + honk-core（musl 静态版）+ GEO 数据，设置页只留 honk 核心卡片（下载/更新/回滚），删核心切换与 WARP/落地/带宽择优/规则集等死入口

