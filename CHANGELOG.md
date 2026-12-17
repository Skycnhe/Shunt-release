# 更新记录与详细说明

## v9.4.18 实验（shunt-honk 分支）：运行逻辑 / 规则 / 节点检测按 HonkLoom 对齐，概览出口卡加服务组标签页
data.json 格式不变；已保存的设置（容差、DNS、订阅排除正则、测速间隔）都不覆盖，只改默认值与生成逻辑。保留 Shunt 自己的布局、主题与特色功能（服务组、低延迟优选、看门狗、热重载），不搬 HonkLoom 界面与文案。
- 守卫补齐：本机其他代理 / DNS / 穿透进程（honkloom、AdGuardHome、mosdns、mihomo、sing-box、clash、frpc、xray、v2ray）、BT 下载（qbittorrent、transmission-da、aria2c）、DSCP 4 标记流量一律 direct(must)，不再代理套代理 / BT 进节点
- urltest 容差默认 20 → 50 ms（没保存过容差的设备生效；已保存的不动）
- DNS 默认上游对齐：国内阿里 223.5.5.5 DoH 直连、国外 Google 8.8.8.8 DoH 经节点选择组（新装默认值，用户已配置不覆盖；honk 每组只用第一个上游，默认列表不再列用不上的备选）
- 订阅信息节点默认排除正则补全：官网 / 套餐 / 免费 / 订阅 / 重置 / 直连 / 续费 / 应急 / 公告 / 通知 / 网址 / 客服等（只作新订阅默认值）
- 节点测速对齐：Clash API delay timeout 5000、http://www.gstatic.com/generate_204（免 TLS 握手）、并发 8；核心无应答时订阅测速走 TCP 直连拨测兜底（并发 12、超时 2.5 秒），hy2 / tuic / juicity 纯 UDP 节点只标注测不了、不判死；TCP 结果只是参考，不写延迟缓存、不参与低延迟优选
- 组空成员防膨胀：明确选了地区范围但该地区暂时没节点、自定义组筛选匹配不到节点时，生成空组（final direct）并提示，不再扩大成全部节点或回退节点选择；成员仍按精确 tag 过滤
- 订阅下载对齐：UA 仍 clash.meta 优先（v2rayN 兜底保留，机场按 UA 下发不同格式）、单次超时 30 → 20 秒、内容上限 5 MB 且超限明确报错保留旧节点（不再静默截断解析出一半）；协议白名单补 juicity / hysteria（honk-core 本就支持），ssr / snell 照旧跳过；节点去重指纹补 scheme / host 小写（去备注、query 排序、vmess 去 ps 原已有）
- 概览「🚀 节点选择」卡加分组标签页：节点选择 / YouTube / AI 服务 / Google / Telegram / Netflix / 漏网之鱼，标签带成员数，点节点直接切换该组出口（服务组选节点即固定手动选择，与节点页同一逻辑）；测速测当前标签组；可折叠到只剩当前出口一行；组内没节点时给出引导而不是空白。站点延迟默认加 Claude（AI 连通性），原有站点与卡片样式不变
- 没照抄的：check_interval 保留面板默认 60 秒（不改 HonkLoom 的 300 秒，故障转移空窗就是测速间隔，300 秒意味着节点挂了最长 5 分钟才切走）；OneDrive 仍走代理、ECS 仍不写、保存仍热重载不断流、订阅更新仍自动应用（热重载）、广告场景默认关与低延迟优选 / 看门狗等 Shunt 特色保留
- 测试：新增 tests/test_honkloom_align.py；真 honk-core v0.1.0-beta.7 校验含守卫 / juicity / 空组的生成配置

