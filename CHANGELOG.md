# 更新记录与详细说明

## v9.4.42 实验（shunt-honk 分支）：DNS 查询结果拆出规则拦截
- 概览「DNS 查询结果」以前把核心所有按规则拒绝的查询都算成「查无此名」，其实这类查询核心回的是空应答（NODATA），不是 NXDOMAIN；上游真正返回 NXDOMAIN 的反而算进了「上游应答」。
- 现在按核心 debug 日志里每条查询的结果（status / class / provenance，beta.7 与 debug.2026.12.21.1 真内核实测）分成：缓存命中、上游应答、规则拦截（去广告列表 / 自定义拒绝规则）、查无此名（只算上游真实 NXDOMAIN）、IPv6 不解析（IPv6 关闭时拒 AAAA，有才显示）、查询失败（有才显示）。鼠标停在每项上有说明。
- 升级后旧的最近 100 条记录语义不同，清空重新统计。

## v9.4.41 实验（shunt-honk 分支）：默认补订 EasyList China
- 默认三个小列表（AdAway、悬浮弹窗、秋风纯广告）不收国内网页广告联盟：百度联盟 cpro.baidu.com、广点通 gdt.qq.com、阿里妈妈 tanx.com 等都漏拦，国内网页的悬浮 / 角落广告去不掉。
- 升级后自动订阅一次 EasyList China（Adblock Plus 官方中文列表，整域名约 5800 条，与现有组合几乎不重叠，在单列表 2 万条内联上限内）。已手动订阅过的不重复加，之后删掉或关掉不再加回。
- 说明：DNS / 域名拦截只能拦广告从独立域名加载的情况。网站自己域名下发的悬浮层（第一方广告）拦不了，需要浏览器装 uBlock Origin 之类做元素隐藏。

## v9.4.40 实验（shunt-honk 分支）：去掉活动连接圆环
- 代理模式卡里活动连接圆环被拉成椭圆圈线，去掉圆环只留连接数和设备数。

## v9.4.39 实验（shunt-honk 分支）：活动连接并入代理模式卡
- 活动连接移到代理模式右边空白处合并一行，活动连接独立卡去掉，不再两边留大空隙。

## v9.4.38 实验（shunt-honk 分支）：活动连接卡空隙修复
- 活动连接卡被拖成整行时，标题、连接数、设备数和圆环居中成组排列，不再左右拉开留大空隙。

## v9.4.37 实验（shunt-honk 分支）：分流 / 广告规则修正 + 活动连接卡片恢复
data.json 格式不变。
- AI、Google、YouTube、Telegram、Netflix、其他流媒体组：节点全挂或手选节点不可用时断开（final: block），不再回落直连——直连本来不通，AI 服务看到国内 IP 还有封号风险。🚀 节点选择、漏网之鱼、地区组、自定义组仍回落直连
- 微软国内 CDN（geosite:microsoft@cn：Windows 更新、Office、Xbox 下载等）直连并用国内 DNS，不再整组走代理
- 广告 DNS 拒绝提前到用户自定义规则之后、各分流规则之前：挂在 Google、国内 App 名单等下面的广告域名在 DNS 层就拦（以前只靠路由层拦）
- 去掉重复的 domain(geosite: private) -> direct
- 「暂停代理」改为代理模式卡片标题行里的文字按钮：v9.4.36 的按钮把同一排的活动连接等卡片撑高、变形，现恢复原样

## v9.4.36 实验（shunt-honk 分支）：接入 honk 原生接口 + 一键暂停代理 + 内核配置回滚 + 收尾
data.json 格式不变（新增可选键 pause_prev）。升级后第一次应用配置时核心会完整重启一次（原生接口是重启级设置），之后照常热重载。
- 生成的 config.dae 打开 honk 原生接口（只监听 127.0.0.1:9092，随机 token 鉴权，只读，不开 config_write；关闭流 / 日志 / DNS 历史记录省内存）
- 规则页「真实路由验证」新增「内核模拟」：honk 自己给出目标命中的规则和出站（routing/trace，不建连接），和实测结果互相印证
- 统计页新增「内核出站统计」：每个节点 / 策略组 / 直连的活动连接、累计连接、上传、下载、错误数（核心启动以来，热重载不清零）
- 概览流量曲线打开页面即用内核记录的近 5 分钟数据补满，不再从空白开始；内存悬停提示加核心近 10 分钟峰值
- DNS 页新增「DNS 缓存」：查看内核缓存、按域名筛选、删单条 / 删某域名 / 清空
- 设置 → 核心显示内核已加载的 GeoIP / GeoSite（大小、文件时间），可「立即更新地理数据」
- 概览「代理模式」下新增「⏸ 暂停代理 / ▶ 恢复代理」：记住原模式切直连，核心不停、不断网（honk 原生暂停接口未开放，用运行时模式切换实现）；手动选模式即结束暂停
- 设置 → 备份与更新新增「已应用的内核配置」：每次应用前自动保存的 15 份，可一键回滚（恢复那次的面板设置并重新校验、应用）
- 单节点测速面板侧 8 秒截止：死节点不再拖住测速名额和整组补测，超时按「超时」显示
- 应用配置时核心被迫完整重启（重启级设置、内存不够、热重载未确认）会在提示里说明原因
- 删除 honk 版用不了的 Docker 镜像文件、offline.sh 离线安装（之前会装成 mihomo 版）；说明书加 honk 版说明、去掉带宽择优与离线包 / Docker 章节；README 与 README-HONK 一致
- 日志级别保持 info：面板的配置校验和热重载确认依赖 info 级日志行，降到 warn 会导致校验永远失败

## v9.4.35 实验（shunt-honk 分支）：内存口径统一为核心+面板合计
data.json 格式不变。
- 顶部内存与概览「实时流量和内存占用」卡片统一显示 honk-core + 面板常驻合计（原顶部只算核心、卡片算合计，两个数对不上），悬停看分项

## v9.4.34 实验（shunt-honk 分支）：实时流量卡片改为实时流量和内存占用
data.json 格式不变。
- 概览「实时流量」卡片改名「实时流量和内存占用」，卡片内与下载/上传并排显示内存占用（honk-core + 面板常驻合计，悬停看分项），每秒随实时数据刷新；累计流量保留
- /api/live 新增 panel_mem（面板自身 VmRSS，5 秒缓存）

## v9.4.33 实验（shunt-honk 分支）：全面审查修复 + 内存优化 + 平滑切换 + 删除 honk 用不了的功能
data.json 格式兼容：旧键（rulesets / tun / tproxy / proxy_mode / sniffer / bw_cfg / google_guard / dns 旧子键）留在文件里，不再读写，恢复旧备份不报错。
- 内存：广告/大域名列表在 routing 里写成 full: 通配极占内存，超过 16 条的 domain() 改为分块正则（同 8000 条广告域名：honk-core 常驻 168→59 MB，热重载峰值 334→111 MB）；流量统计历史明细裁剪（面板常驻 28→2 MB）；日志流队列/连接数/票据设上限；广告列表流式下载解析、单列表上限 10 MB；连接快照 10 秒无人用即释放；反解缓存与订阅并发下载设上限；内存 ≤512 MB 的机器写 max_concurrent_dials 32、DNS 缓存 4096
- 测速风暴：honk 同时只受理 10 个测速，第 11 个起回 503 被当成节点失败（误隐藏节点、误报全部超时）。整组测速最多 2 个并发、单节点 8 个，503 核心忙不记失败；概览测速分批、全部测速串行；重载后补测去重、只补未测节点；定时与手动健康检查不再叠加
- 平滑切换：组成员按声明顺序写，测速名次变化不再改配置文本触发重载；平时沿用上轮低延迟成员，只有定时检查才重选，并带滞回（比第 N 名慢 25%+30 ms 内保留）；default_mode 固定 Rule、模式改走运行时切换（切规则/全局/直连不再重启核心断流）；热重载与最低延迟切换只影响新连接
- 广告规则：白名单不再被当成出口（原来白名单域名被强制送国外 DNS + 代理，抢在 AI/流媒体规则前）；改为「拦截且非白名单 → block」，白名单域名走正常分流
- DNS：国外上游所在组是负载均衡时改走自动/地区组，不再每次查询换节点
- 节点：socks:// / socks5h:// / hy:// 手动链接原样写入会让整份配置起不来，已改写；Hysteria v1、SS 插件、httpupgrade/h2/http 传输节点内核用不了，生成时跳过并提示；节点页给明文 WS / 不验证书节点加风险提示
- 故障转移「主备优先」原来不起作用且提示写反：现按用户顺序排在 node {} 最前；负载均衡如实标注只有逐连接轮询
- 删除 honk-core beta.7 完全用不了的功能：带宽择优、Google 专用组、固定节点（📌）、GLOBAL 测速、系统优化里的直连/经代理测速（已被测速页取代）、规则集、嗅探/TUN/TProxy/代理方式、DNS Fake-IP 等 mihomo 专属设置、负载均衡哈希/粘性选项、无入口的旧多核心接口与测试

## v9.4.32 实验（shunt-honk 分支）：修检查更新被 SHA256SUMS 卡死、热重载成功却判未确认重启
data.json 格式不变。只修这两处。
- 检查更新：公库 SHA256SUMS 只有 server.py / index.html 两行、缺 update-files.txt，面板要求清单含部署清单，每条镜像线都报「SHA256SUMS 内容不完整」作废，只能退 GitHub API，限流时检查更新直接失败。现发布清单列全分发文件（含 update-files.txt）；面板侧缺部署清单条目时用内置文件列表兜底，不再整线作废（server.py 条目缺失或哈希不符仍报错）
- 热重载未确认根因：honk-core beta.7 成功日志是「SIGHUP reload request N applied outcome=Committed」，面板旧匹配串「SIGHUP reload applied」对不上，热重载明明成功也等到超时去全量重启核心（断流）。现按真日志格式匹配 applied / Noop / rejected；日志仍没等到结果时再用核心 Clash API 核对 /configs 的 generation，变大即新配置已生效、不重启，没变才保守重启；timeout / rejected 把核心日志新增片段记入面板日志留证

## v9.4.31 实验（shunt-honk 分支）：调整布局按钮移到顶栏
data.json 格式不变。只移按钮位置。
- 「调整布局」从概览底部移到顶栏（代理状态右侧、搜索图标左侧空位），不用滚到底找；调整中按钮变「完成」再点退出
- 概览底部只在调整模式保留提示条（恢复默认/完成），平时不再占一行

## v9.4.30 实验（shunt-honk 分支）：只修活动连接圆环溢出
data.json 格式不变。只动这一处。
- 根因：概览卡片内容自适应规则把活动连接小圆环（.ring.sm）也按大圆环放大（最高 84px），且居中偏移固定，圆环溢出状态卡上下边
- 修复：大圆环自适应规则排除小圆环；小圆环随卡片宽度在 34–46px 间自适应，改用 translateY(-50%) 垂直居中，任何尺寸都不溢出

## v9.4.29 实验（shunt-honk 分支）：紧急修调整模式卡死、卡片重叠、延迟卡柱状图溢出
data.json 格式不变。只修 bug，不加功能。
- 卡死根因：自动对齐吸附用 Math.round，阈值如 97 会舍回 96，碰撞条件永远成立进死循环——点完成/变窄变宽/拖动松手就整页卡死。改向上取整且 y 严格递增，加迭代上限兜底
- MutationObserver 旧版概览每次数据重绘都全量扫描十张卡片、补装手柄又触发自身；改只在手柄真被冲掉时、合并到一帧补装
- 进调整模式卡片多顶部内边距，自由定位旧坐标互相重叠；进/出调整模式都按当前高度重新对齐
- 固定高度卡片内容被 flex 压缩，网站延迟卡柱状图溢出卡外；内容不再压缩，延迟卡固定高度时内部滚动，柱状图限高裁剪

## v9.4.28 实验（shunt-honk 分支）：概览卡片紧凑布局，空隙收紧
data.json 格式不变。
- 用户反馈调整后卡片空隙太大：概览网格 gap 桌面 16→8px、手机 10→6px，卡片内边距收紧（手机 14/15→10/11px），标题下边距、节点/延迟小卡间距与内边距、拓扑链路行距一并减小，行高收紧
- 调整后自动对齐：拖动/调大小/点完成时卡片 x 吸附 12 列网格、y 吸附 6px 并与邻卡边缘对齐，再向上紧凑补空不重叠；高度同步吸附 6px
- 只动概览间距与对齐，不影响拖动调大小/自由位置/字体自适应

## v9.4.27 实验（shunt-honk 分支）：修网站延迟卡不能调整大小/位置，所有卡片统一可调
data.json 格式不变。
- 根因：网站延迟卡（o5）本身就是渲染容器，站点测速每轮 innerHTML 重绘把拖动标签和八向手柄一起冲掉，点「调整布局」后很快就没法拖了；其余卡片手柄装在外层、重绘只动内层，所以只有延迟卡中招
- 修复：手柄装饰改为可重复补装，测速重绘后立即补回；再加 MutationObserver 兜底，任何卡片的手柄被重绘冲掉都自动补装，十张卡片统一可拖位置、可四边四角调大小

## v9.4.26 实验（shunt-honk 分支）：紧急修复概览布局崩坏，卡片不再挤成左侧窄条
data.json 格式不变。
- 根因：9.4.25 自由拖放把卡片改绝对定位后，旧样式 width:auto!important 盖掉了卡片宽度，卡片缩成内容最小宽、文字竖排挤在左侧；保存的旧布局还会一直带进新版
- 修复：绝对定位卡片宽度改由 CSS 按列宽计算；旧保存布局自动迁移——清掉崩坏的位置/高度，手机恢复默认全宽堆叠；只有真拖过的卡片才绝对定位，默认网格流式补空
- 卡片最小宽度：手机最少 6 列（半宽）、桌面最少 3 列，拖/点 ◀ 都不能再缩成窄条；手机字体缩放封顶，不再撑大
- 网络拓扑图限高内部滚动，手机全宽时链路横向紧凑排列，不再纵向拉长占满屏

## v9.4.25 实验（shunt-honk 分支）：概览负载均衡卡改为网络拓扑图，修左右调整仍失效
data.json 格式不变。
- 概览「当前负载均衡」卡改为「网络拓扑图」：局域网设备 → 旁路由（Shunt·honk）→ 分流组链路 → 节点 → 出口，每条活动链路一行，带连接数/速率/延迟；负载均衡组健康与流量在卡内下方汇总；无活动连接时显示当前选中链路
- 修左右调整真机仍失效：拓扑卡原有内联 grid-column:1/-1 盖掉拖动宽度、手机样式 width:100% 盖掉网格列宽。现宽度由 JS 内联 span 强制生效并清 width 限制；手柄层级提高并加 pointer capture；编辑标签新增 ◀ ▶ 变窄/变宽按钮，拖不动时点按也能左右调整
- 卡片缩小后可自由拖动到任意位置（不再固定网格排位），位置保存到本浏览器，刷新后保留；拖动时置顶
- 内容随卡片宽度自适应：拓扑窄卡自动改纵向排列；卡片内字体随宽高明显缩放（3 列约 0.74 倍、6 列约 0.93 倍、12 列约 1.3 倍，固定高度再按高度微调）

## v9.4.24 实验（shunt-honk 分支）：修手机上概览卡片不能左右/上下调整，内容随卡片大小真正自适应
data.json 格式不变。
- 根因：旧版 ≤720px 媒体查询把概览网格压成单列、卡片强制全宽并把八向手柄 display:none，手机上任何方向都调不了（桌面正常）。现手机同样 12 列网格，左右/上下/四角都能拖；首次在手机开启布局默认全宽（和旧单列观感一致），拖小后其他卡片 dense 自动补空
- 手柄加大并可见：左右/上下边手柄带主色把手条，手机触摸区 22px、四角 30px；补 pointercancel 清理，拖动被系统打断不卡状态
- 内容自适应做实：每张卡片都是容器，标题/大数字/表格/圆环/芯片/按钮字号用 cqi 随卡片宽度连续缩放（不再只有两个断点）；窄卡（≤300px）内部网格改单列、出口卡纵排、节点卡整行；固定高度时流量图表和热力/节点/DNS/拓扑/看门狗列表伸缩填充，不再留空或溢出

## v9.4.23 实验（shunt-honk 分支）：概览布局流式补空、八向调大小、内容自适应
data.json 格式不变。本版基于 v9.4.22，9.4.18–9.4.22 的 HonkLoom 对齐、广告小列表三源与核心重启不丢规则全部保留。
- 概览卡片网格改 dense 流式布局：调小/调大卡片后，后面的卡片自动补进空位，不再留空洞
- 卡片大小可上下左右调整：四边+四角共八个拖动手柄，宽按 12 列吸附、高按像素，双击角恢复自动高度
- 卡片内信息自动适配：容器查询按卡片宽度缩放标题/大数字/表格，图表拖动时实时重绘，内容换行不溢出

## v9.4.22 实验（shunt-honk 分支）：修复核心重启后广告拦截规则全部消失
data.json 格式不变。真机复现确认的根因：启动路径残留 v9.4.13「广告拦截已移除」时代的清理逻辑，每次核心启动/重启前把广告列表缓存目录整删，重新生成的 config.dae 里广告域名全部消失（更新广告规则→热重载未确认→重启核心→缓存被删→规则没了，连续两次手动更新都复现）。
- `_startup_ab_refresh` 改为只刷新合成文件（内置白名单守卫缺条目时重新合成 allow.txt），启用/禁用都不再删除列表缓存；--gen、core_prep、面板启动三个调用点语义一致
- PUT /api/adblock 与 POST /api/adblock/update 恢复（v9.4.13 的 410 残留）：分别走 save_adblock 与后台 adblock_update；前端目前只用 GET 统计与定时任务手动触发，恢复后无死入口
- 更新到本版后手动更新一次广告规则（或等定时更新）即可恢复，之后核心重启/面板重启规则不再消失
- 测试：新增启动刷新不删缓存 + 生成配置含广告域名 + 接口不再 410 回归用例；test_adblock + test_honk_config 全过

## v9.4.21 实验（shunt-honk 分支）：默认广告列表升级为国内外最优小列表组合（秋风纯广告 + AdAway + 悬浮弹窗）
data.json 新增 ab_rev=2 一次性标记与种子列表 suffix 标记，其余格式不变。用户要把刚生成的最优去广告规则直接进面板：
- 默认订阅补齐国内源：秋风纯广告版（Only.Ads，有效约 650 条，只含广告，不含隐私/推送/PCDN）+ AdAway（约 6540 条）+ AdGuard 悬浮弹窗（约 1004 条）；首次升级自动加入并启用，可在规则页关掉/删掉，删掉后不再加回；已删过 AdAway/弹窗的设备只补秋风，不回加旧源，用户自定义列表不动
- 三源按后缀语义合并：种子列表带 suffix 标记，AdAway 的 hosts 精确条目也按后缀拦截，生成 honk 配置时跨列表去重 + 父域吸收，实测三源真实域名合并后 5706 条（与独立生成的最优规则文件 5704 条一致，差 2 条为注册表版 AdAway 条数差）；解析器升 v6，升级后广告列表会尽快重新下载转换，热重载生效
- 内置白名单补 p3-tt.byteimg.com（字节通用图片 CDN，秋风曾误杀抖音图片）；googlevideo.com / ytimg.com 本就在内置视频白名单，三者实测均不被三源拦截
- 预设新增「秋风纯广告（小列表）」并标注默认已订阅，原「秋风广告规则」改名完整版（广告+隐私+不受欢迎）保留可选
- 测试：test_adblock 20 项（种子一次、rev2 只补新源、suffix hosts 解析、白名单守卫）+ test_honk_config 33 项全过；三源真实列表走面板解析器合并生成 5706 条校验

## v9.4.20 实验（shunt-honk 分支）：默认订阅国外去广告 + 悬浮弹窗小列表
data.json 新增 ab_rev 一次性标记，其余格式不变。用户要最优方案，候选列表全部实测有效条数后只选 ≤2 万内联上限的：
- 默认订阅 AdAway 小列表（国外广告域名，有效约 6540 条）+ AdGuard DNS Popup Hosts（悬浮 / 弹窗广告，约 1004 条）：首次升级自动加入广告列表并启用，可在规则页关掉 / 删掉，删掉后不再加回；解析器升 v5，升级后广告列表会尽快重新下载，热重载生效
- 修复 Popup 列表整表不生效：它的规则带 `$dnsrewrite=ad-block.*` 修饰符，以前解析器整条跳过（1004 条全跳）；现在等价整域名拦截，改写到具体 IP 的仍跳过
- 没选的：OISD Small 有效约 6.9 万条、EasyList 约 4.8 万条（都超内联上限，加了会被跳过，预设已标注）、CJX Lite 整域名规则仅 1 条（浏览器元素隐藏为主，旁路由用不上）、1Hosts Lite / HaGeZi Light / StevenBlack 均 9 万条以上
- 内存估算：两列表合计约 7500 条域名，生成配置约 0.5 MB，核心常驻预计只多几 MB 到十几 MB，远低于 category-ads-all 的约 500 MB
- 测试：新增 $dnsrewrite 解析与默认订阅一次（删后不回加）用例；用两列表真实域名生成 config.dae，真 honk-core v0.1.0-beta.7 校验通过

## v9.4.19 实验（shunt-honk 分支）：广告拦截改小体积高效规则，只用订阅小列表
data.json 格式不变。用户选最优方案：去掉让 honk 常驻多占约 500 MB、热重载峰值翻倍的 geosite 大集。
- `geosite:category-ads-all` 彻底移除：DNS 与路由都不再生成，开关开着也不会再加载大集
- 场景「广告域名拦截」改回内联订阅小列表（DNS reject + 路由 block，白名单/黑名单/$important 优先级与视频 CDN 放行不变，googlevideo 仍无条件走 YouTube 组）；默认开，没保存过场景开关的设备更新后生效，已手动关掉的保持关、到规则页打开即可
- 单个列表超过 2 万条自动跳过并在生成警告里点名（anti-AD / HaGeZi / AdGuard DNS 这类大集不再内联）；秋风、Frogeye 等小列表照常。列表文件仍在磁盘，跳过不删
- 恢复广告列表后台自动更新：场景开着且有启用列表时按 adblock.interval（默认每天）下载，更新后热重载生效，不用手动点
- 测试：tests/test_honk_config.py 广告用例改 v9.4.19（小列表内联、大列表跳过、关场景不生成）；真 honk-core v0.1.0-beta.7 校验含小列表内联的生成配置通过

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

## v9.4.17 实验（shunt-honk 分支）：「广告域名拦截」场景默认关
- 用户 2 GB 容器实测：开着这条 `geosite:category-ads-all`，honk 常驻约 1 GB，低延迟优选热重载反复超时、控制接口卡死触发看门狗重启；关掉后内存明显下降
- 新装和从没保存过场景开关的设备默认关；已手动开着的保持开。规则页说明改为如实标出内存代价
- 更正 v9.4.16 说明：面板日志是北京时间，核心日志 `/var/log/mihomo.log` 是 UTC

## v9.4.16 实验（shunt-honk 分支）：核心 / 面板每次重启都在面板日志留原因
- 以前保存设置时热重载没确认（内存不够、核心拒绝、超时）会静默改成完整重启核心，面板日志里什么都没有，看起来像「无缘无故重启」
- 现在每次重启核心都写一行带时间的 `[核心] 重启：原因`（应用新配置 + 热重载失败的具体原因、手动重启、看门狗、定时重启、更新 / 回滚 honk-core、断网自动回滚）
- 面板每次启动写一行 `[面板] 启动 v版本`；`[error]` 行也带上时间
- 日志时间是系统时间（Alpine 默认 UTC，北京时间减 8 小时）

## v9.4.15 实验（shunt-honk 分支）：顶栏流量改为「今日上传 / 今日下载」，按天累计
- 以前顶栏显示核心自己的累计计数：核心重启、热重载（改设置、低延迟优选、看门狗）都会归零，honk 的计数连接关闭后也会变小，看起来一会就清零
- 现在显示当天 0 点起的累计（和「统计」页同一份 stats.json 数据，持久化保存）：核心 / 面板重启不清零，第二天 0 点自动从 0 开始
- 统计口径：核心累计计数的增量与各连接增量取大，计数变小时只认连接增量，不再丢失或重复计入；「统计」页的每日流量同样受益
- 测试：新增 tests/test_stats_today.py

## v9.4.14 实验（shunt-honk 分支）：规则页加回「广告域名拦截」场景（只用 GeoSite）
- 规则页「场景规则优先级」恢复「广告域名拦截」，默认开：只生成一条 `geosite:category-ads-all`（DNS 拒绝 + 路由 block），和 HonkLoom 一样，不内联订阅列表、几乎不占内存；按拖动的优先级生效，可追加域名
- 以前保存过场景开关、并且当时关着的，保持关闭，到规则页打开即可
- 广告拦截页 / 订阅列表 / 黑白名单仍不恢复（v9.4.13 已移除）

## v9.4.13 实验（shunt-honk 分支）：移除广告拦截，分流只用 GeoIP / GeoSite；清掉重复与无效功能
data.json 格式不变（旧的 adblock 字段保留但不再生效）。分流规则与数据借鉴 HonkLoom：
- 移除广告拦截：config.dae 不再内联任何订阅列表、黑白名单和 `geosite: category-ads-all`，规则页场景去掉「广告域名拦截」。以前分流、DNS 各内联一份几十万条域名，honk 常驻内存和热重载峰值都翻倍
- 去掉「广告拦截」页（导航、域名过滤）、概览「今日拦截广告」卡片与「域名过滤」卡片、顶栏广告拦截计数；不再定时下载列表，启动时删除以前下载的列表文件；`PUT /api/adblock`、`POST /api/adblock/update` 返回 410。概览「DNS 查询结果」照常显示
- 规则测试只留一个「测试」按钮（原「真实路由验证」，含命中规则、策略链、出口、DNS、实际请求）；去掉 honk 下与「经代理」结果相同的「直连」对照请求
- 设置 → 核心：去掉「系统体检」（检查项已全部包含在「网络诊断」里）和「保存配置快照 / 快照列表」（恢复的 config.dae 下次保存或低延迟优选就被面板重新生成覆盖，不起作用；要回退设置用「备份与更新 → 配置快照」）。重载前自动快照与断网自动回滚不变
- 去掉只显示固定文字的「代理方式」：概览状态卡与设置卡片（看门狗开关保留）
- 测试同步

## v9.4.12 实验（shunt-honk 分支）：热重载撑爆内存、切换节点被误判重启
data.json 格式不变。用户 1 GB 容器实测：honk 常驻 430 MB，SIGHUP 热重载时新旧两份运行时同时驻留，峰值 985 MB，撑爆内存；重载变慢后面板 5 秒没等到结果就当失败去重启核心。
- 热重载前检查可用内存（MemAvailable，容器里按容器上限）：装不下再一份核心时不发 SIGHUP。保存设置改走重启（先停旧进程，峰值只有一份），低延迟优选跳过这一轮
- 低延迟优选永不重启核心：核心拒绝、内存不够或没确认时把旧配置放回去，选中结果不落盘，下一轮再试，磁盘和核心始终一致
- 结果判定补全：`SIGHUP reload committed with degraded datapath` 算已切换；`SIGHUP refused` / `reload aborted` 等算拒绝；日志出现 `SIGHUP reload request`（核心正在处理）时最多等 30 秒，不再 5 秒就判失败
- 建议：honk 版容器内存至少 2 GB（常驻约 450–530 MB，热重载峰值约 2 倍）
- 新增 tests/test_hup.py

## v9.4.11 实验（shunt-honk 分支）：限定国内范围的广告拦截会拦掉所有国内网站、域名后缀误伤，低延迟优选热重载确认
data.json 格式不变。用 honk-core v0.1.0-beta.7 原生接口 routing/trace 逐条核对实际命中规则后修复：
- 严重：广告拦截里「仅国内」范围的自定义黑名单 / 订阅列表生成 `domain(列表) && domain(geosite: cn) -> block`，honk 会把同一规则里多个正向 domain() 合并成「或」（官方文档写明，trace 实测），等于「列表或任意国内域名」，只要这类列表非空就拦掉百度、淘宝、QQ 等全部国内网站。改为 `&& !domain(geosite: geolocation-!cn)`（否定条件不合并），只拦列表里的国内域名
- 域名后缀误伤：honk 的 `suffix:` 按原始文本比后缀，`suffix: ad.com` 也命中 `bad.com`、`suffix: ads.example.com` 命中 `cnads.example.com`。生成配置里的后缀统一写成「本名 + .本名」（`full: x, suffix: .x`），只匹配域名本身和子域名：自定义规则、广告拦截、白名单、国内 App 名单、AI / 视频 CDN、追加域名、DNS 规则全部生效
- 低延迟优选热重载：以前只发 SIGHUP 不看结果，核心拒绝时还跑旧成员、磁盘已是新配置；现在按核心日志确认，未确认就重启核心让配置一致
- 新增测试：同一规则不得出现多个正向 domain()/qname()、后缀边界、真二进制校验带范围黑名单的配置；corecheck 同步

## v9.4.10 实验（shunt-honk 分支）：分流/DNS 复查修复，规则顺序不再互相影子
data.json 格式不变。
- 用户自定义规则与局域网直连提到广告规则之前：白名单里的 nas.local 不再被送代理、黑名单里的 router.lan 不再被拦，自定义 DIRECT 能救回被广告列表拦的域名（DNS 层同样优先）
- AI / 流媒体 / 服务集强制排在国内直连之前，拖动顺序也不能把它们拖到 china 后面被 geosite:cn 直连影子掉（googlevideo 坑不再以拖动形式复活）
- 「阻止客户端绕过 DNS」在 honk 版真正生效：开启后拒绝局域网设备的 DoT/DoQ（853）与常见公共 DoH 域名/IP，浏览器/手机安全 DNS 不能绕开广告拦截与 DNS 分流
- DNS 白名单与 $important 顺序与路由层一致（allow_imp > important > allow）；AI 的 openai/anthropic/google-gemini 集补进国外 DNS；googlevideo/ytimg/nflxvideo 国外 DNS 不再依赖广告拦截开关；B站 PCDN szbdyd.com 补国内 DNS
- 白名单里的 youtube.com/netflix.com 跟对应服务组同出口，不再走 proxy 与视频流出口不一致
- DNS 响应层国内名单直接接受，不再国外重查；bootstrap 双解析器（国外优先、国内备用）；面板填了 hosts 时明确提示 honk 不支持已忽略（honk 每组仍只用一个上游，设置页已有说明）
- IPv6 关闭时局域网 AAAA 照常走本地解析，非局域网字面 IPv6 地址直接拦，不再落漏网之鱼失败

## v9.4.9 实验（shunt-honk 分支）：分流规则审计修复，国内外域名不再搞错
data.json 格式不变。
- OneDrive 移出国内直连，并入 Microsoft 服务集走代理（以前直连易限速/打不开）
- GitHub/Cloudflare/Microsoft 等国外服务集去掉 !geosite:cn 条件无条件走代理，被 cn 收录的国外域名不再落国内直连被墙（同 googlevideo 坑）；Bilibili 港澳台、TikTok 的 cn 部分保留直连
- DNS 分流给 YouTube/Telegram/AI/Netflix 与各国外服务集加国外 DNS 并排在 geosite:cn 前，不再被国内 DNS 解析成国内 IP 后误直连
- 国内 App 名单（snssdk.com 等不在 geosite:cn 的国内域名）现在生成直连规则并用国内 DNS，不再落漏网之鱼走代理白耗节点流量
- 广告白名单按可判定国内（国内 App 名单/.cn）直连、其余国外无条件走代理与国外 DNS
- Steam 国内 CDN（steamcontent.com）保留直连并固定国内 DNS 解析到国内节点
- DNS 审计一并修：Disney/Spotify/Bahamut 与 ChatGPT/Claude/Gemini/Cursor 域名补进国外 DNS，apple-cn/国内游戏/AI/Steam 国内集补进国内 DNS，局域网私有域名 DNS 提到最前走本地上游，去掉 ECS auto（不再把家里真实网段发给国外 DNS）

## v9.4.8 实验（shunt-honk 分支）：修 YouTube 视频 CDN 误直连，googlevideo 不再打不开/断流
data.json 格式不变。
- 根因：内置视频白名单 AB_VIDEO_ALLOW 合成进 allow.txt 后，googlevideo.com/ytimg.com 出现在白名单规则里带 geosite:cn 条件直连，且 YouTube 组规则带 !geosite:cn 条件，命中 cn 时视频 CDN 被直连被墙（真机实测 YouTube 打不开/断流，手机同节点正常）
- 现在 googlevideo/ytimg 无条件走 YouTube 组、nflxvideo 走 Netflix 组，DNS 也走国外上游；广告拦截关掉时流媒体场景规则同样显式带视频 CDN
- 顺带修同类误分流：抖音/B站等国内视频 CDN 以前被送 streaming/proxy，现在无条件直连；国外视频 CDN（ttvnw/vimeocdn 等）走流媒体组

## v9.4.7 实验（shunt-honk 分支）：保存设置改热重载核心，不再断流 1–2 秒
data.json 格式不变。
- 以前面板每次保存设置、广告列表 / 订阅 / GEO 自动更新都全量重启 honk-core，重启期间拒绝新连接，YouTube 等长连接断流 1–2 秒
- 现在先给运行中的 honk-core 发 SIGHUP 热重载新 config.dae，并以核心日志新增的 applied 行为准确认生效，连接不中断（真 honk-core v0.1.0-beta.7 沙箱实测：容差 20→50 热重载 0.1 秒应用、进程不变）
- 改到 wan_interface / check_interval / clash_api 等核心拒绝热重载的字段时（日志 reload rejected，旧配置继续跑），自动回退全量重启；手动重载按钮行为不变

## v9.4.6 实验（shunt-honk 分支）：「调整布局」按钮移到概览页右下角
data.json 格式不变。
- 「调整布局」从概览页右上角移到页面最底部右下角，不再占顶部位置
- 编辑布局时工具条（恢复默认 / 完成）固定在屏幕底部，滚动长页面也能随时点到
- 手机上工具条停在底部标签栏上方，并隐藏拖动缩放提示

## v9.4.5 实验（shunt-honk 分支）：背景图链接支持随机图 PHP 接口
data.json 格式不变。
- 以前链接必须直接返回图片，随机图 PHP 接口（如 api.php?format=json）返回 JSON、纯文本链接或 HTML 时报「不是 JPG / PNG / WebP / GIF 图片」
- 现在自动从 JSON（imgurl / url / img / pic 等字段，含嵌套）、一行文本链接、HTML（og:image / 第一张图）中取出图片地址再下载一次；取出的地址同样做内网拦截
- 防盗链返回 403 时带上本站 Referer 重试一次
- 新增支持 AVIF、BMP 格式

## v9.4.4 实验（shunt-honk 分支）：概览卡片可以调整位置和大小
data.json 格式不变。
- 概览页右上角新增「调整布局」：拖卡片左上角标签换位置，拖右下角三角调整宽度（按 12 列吸附，最少 3 列）和高度，双击三角恢复自动高度
- 「恢复默认」回到原来的排版；布局只保存在当前浏览器（localStorage shunt_ov_layout），不同设备各自独立
- 手机（≤720px）只按排好的顺序单列显示，宽高设置不生效

## v9.4.3 实验（shunt-honk 分支）：「场景与服务集优先级」打开、修改不再卡几秒
data.json 格式不变。
- 原因：卡片读的是 /api/coreswitch，每次都要整份重新生成 honk 配置并运行一次 honk-core -v，路由器上要几秒；而且要等规则页的整体状态（loadState）读完才发请求。每次开关 / 拖动 / 改出口后还要等核心重载完再重新拉一遍
- 新增轻量接口 /api/honk/scenes：出口组下拉直接读已生成的 config.dae，不跑二进制；规则页打开时第一时间发请求，不再等整体状态
- 本机浏览器缓存上一次的结果，打开规则页立刻显示，拿到最新数据后再更新
- 开关、拖动、改出口、追加域名立刻在界面生效，后台提交；核心重载期间的连续修改合并排队、重载完一次提交，不再提示「请稍候」把修改丢掉；提交失败会恢复成服务器上的真实状态

## v9.4.2 实验（shunt-honk 分支）：规则页「当前生效规则」可隐藏
data.json 格式不变。
- 「当前生效规则」标题右侧新增「隐藏 / 显示」按钮：隐藏后搜索框和表格一起收起，只留标题与条数；状态记在本机浏览器，刷新后保持

## v9.4.1 实验（shunt-honk 分支）：规则页「场景与服务集优先级」——拖动排序、出口组、追加域名，新增 16 个服务集
data.json 新增 honk.scenario_order / scenario_targets / scenario_extra / service_sets，旧配置自动补默认值，不用迁移。
- 规则页新卡片「场景与服务集优先级」：按住 ≡ 上下拖动排序（手机触屏可用，靠近屏幕边缘自动滚动），越靠上越先匹配；每行一个开关。设置页原来的场景勾选改为指向规则页的链接
- AI 服务、国际流媒体、服务集可单独选出口策略组（下拉选项来自当前配置里的策略组 + proxy / direct），组被删了自动回默认并提示
- 点开一行查看包含的 geosite / 域名，可追加域名（每行一个、含子域名，最多 300 条，走这一行的出口）
- 新增服务集（默认开、走 proxy、排在 Steam / 国内直连前）：GitHub、Docker、Cloudflare、TikTok、X (Twitter)、Instagram、Reddit、Blizzard、Nintendo、Microsoft（含 Xbox）、Epic Games、LINE、Twitch、Bilibili（港澳台）、WhatsApp、Discord
- 去重没加的：Google / Telegram 已是内置服务组规则；Perplexity 的域名全在 AI 场景的 category-ai-!cn 里；Xbox 的域名全在 geosite:microsoft 里
- 服务集出口不是直连时带 `&& !domain(geosite: cn)`：国服、国内 CDN 部分仍走国内直连（例如 Bilibili 53 个域名里 48 个属于 geosite:cn，选 proxy 只影响港澳台部分）
- 不随排序移动的：局域网 IP 直连始终最前；自定义规则、广告订阅始终在场景前；Google / Telegram 规则始终在国内 IP 直连前（防谷歌商店卡 99% 复发）
- 「阻断国外 QUIC」不再依赖分流预设总开关

## v9.3.5 实验（shunt-honk 分支）：谷歌商店下载卡住——谷歌 / YouTube / AI 组不再用轮询负载均衡
data.json 格式不变。
- 问题：honk-core 的负载均衡（loadbalance）只有轮询（round_robin），没有 mihomo 的一致性哈希 / 粘性会话（beta.7 组策略只有 selector / urltest / load_balance / fallback）。谷歌组选了负载均衡时，同一次下载的各条连接从不同节点出去、出口 IP 一直变；谷歌商店的下载与校验地址绑定出口 IP，下载到 99% 卡住。YouTube 视频流、AI 服务风控同理
- 修复：🔍 Google、📹 YouTube、🤖 AI 服务三个组选了负载均衡时按最低延迟（urltest）生成，并在面板提示原因；其他组（含漏网之鱼、自定义组）不变
- 配合 v9.3.4（谷歌域名一律走国外 DNS、不再拿谷歌国内 IP 被直连）一起解决卡 99%

## v9.3.4 实验（shunt-honk 分支）：国内外分流修复——局域网直连、谷歌商店卡 99%
data.json 格式不变。用真 honk-core 的路由追踪接口（/api/v1/routing/trace）逐条核对生成规则的实际走向后修复：
- 修复：局域网直连 `dip(geoip: private)` 排在「阻断国外 QUIC」后面，内网设备之间的 UDP 443（局域网 HTTP/3、投屏等）被当成国外 QUIC 拦掉；现在排在它前面。另外以前只在分流预设的「局域网」场景开着时才生成，关掉预设后内网流量会走代理；现在始终生成。自定义规则仍排在最前（可以把某个内网段指定走代理）
- 核对：geoip:private 含 10/8、172.16/12、192.168/16、100.64/10（CGNAT / Tailscale）、127/8、169.254/16、fc00::/7、fe80::/10 等；去往内网 53 端口的 DNS 不直连，仍交给 honk 的 DNS 分流
- 修复谷歌商店下载到 99% 卡住：geosite:cn 含 google-cn（dl.google.com、c.android.clients.google.com、update.googleapis.com 等 112 个域名），这些域名被国内 DNS 解析成谷歌国内 IP（geoip:cn）；连接没带上域名（QUIC、嗅探失败）时被 `dip(geoip: cn)` 直连，卡在下载完成后的校验 / 安装。现在 DNS 里 `qname(geosite: google) -> remote` 排在 `geosite: cn` 前，谷歌域名一律用国外 DNS、拿国外 IP，走「谷歌」组；国外 IP 的 QUIC 被拦后回落 TCP
- 新增：`dip(geoip: telegram) -> telegram`，Telegram 客户端直接连 IP（不带域名）时也走 Telegram 组，以前落到漏网之鱼

## v9.3.3 实验（shunt-honk 分支）：低延迟优选——自动组只用最快的 10 个节点
data.json 格式不变（新增可选设置 honk.fast_top，默认 10，0 关闭）。
- 问题：策略选了「负载均衡」时，honk-core 在组内全部存活节点里轮流用（round_robin，不看延迟），几百 ms 的节点也会轮到；「故障转移」按成员顺序取第一个存活的，也不看延迟；内核没有「只用最快 N 个」的选项（实测 beta.7 的组配置接口只能改容差、测速间隔，改不了成员）
- 新增：面板按实测延迟给 最低延迟 / 负载均衡 / 故障转移 组（⚡ 全局自动、各地区组、服务组、自定义组，以及「🚀 节点选择」选了这几种策略时）只放最快的 10 个节点、按延迟从低到高排序；没测通的不放，没测过的排在后面补位；测过的节点不到一半时不筛选。手动选择组、手动选节点的组不动；手动固定的节点始终保留
- 新增：每 30 分钟（面板启动 3 分钟后第一次）逐个测一遍全部节点、更新延迟缓存，各组成员有变化就热重载 honk-core（SIGHUP，不重启进程、已有连接不断；仍有 deadman 断网回滚保护）。已选节点只有掉线或比当前第 10 名慢 30ms 以上才换，避免来回切
- 生成的 config.dae 里被筛选的组注释会写「低延迟优选 10/N」；接口 POST /api/honk/preset 可传 fast_top（0–100）

## v9.3.2 实验（shunt-honk 分支）：DNS 上游修复、局域网主机名解析、在线更新校验清单、CI
data.json 格式不变。只用 honk 已支持的能力（规则集 / 自定义 DNS 策略 / 带宽择优 / 链式代理等 honk 不支持的不加），改动都用真 honk-core v0.1.0-beta.7 --mock-ebpf 校验过。
- 修复：DNS 页填裸 IPv6 上游（如 2400:3200::1）会写成 udp://2400:3200::1（没方括号、没端口），整份配置校验失败；现在写成 udp://[2400:3200::1]:53，带端口的 [v6]:port、v4:port 也按原端口输出；不是 IP 的裸写法跳过并换下一个上游
- 修复：局域网私有域名（geosite:private，如 router.lan、nas.local）固定发给 127.0.0.1:53，旁路由本机没跑 DNS 时全部解析失败；现在本机 53 端口有 DNS 在监听就照旧用本机，否则用 /etc/resolv.conf 里第一个非回环 nameserver（一般是主路由），都没有才退回 127.0.0.1
- 修复（公开仓库）：shunt-honk 分支的 SHA256SUMS 只列了 14 个文件、缺 update-files.txt，面板「检查更新」的 SHA256SUMS 线路每条都报「内容不完整」，只能走 GitHub API（未登录每小时 60 次、国内常不通），加速镜像形同虚设；现在按 publish.sh 口径列出分支全部文件；顺带删掉误提交进公开仓库的 __pycache__/server.cpython-312.pyc（约 720 KB）
- CI：Check 工作流接上 shunt-honk（构建一致性、pyflakes、单元测试、脚本语法、生成 config.dae；corecheck 用真 honk-core 校验）；清掉 26 个未使用的导入
- 测试：恢复设置 / 快照 / 版本备份的订阅缓存处理、面板代码缓存与惰性导入这些仍在用的功能，旧用例按 honk 版改写后重新启用（不再跳过）；新增 DNS 上游与局域网 DNS 用例

## v9.3.1 实验（shunt-honk 分支）：代码检查与测试修复——自定义规则校验、地区组策略、失效开关、停止保护
data.json 格式不变。用真 honk-core v0.1.0-beta.7 --mock-ebpf 校验各类生成配置（节点协议、自定义组、规则、广告拦截、IPv6、无节点、DNS UDP 等十余种组合）并接上模拟核心逐页巡检（桌面 / 手机，无脚本错误）后修了下面这些。
- 修复：自定义规则里的中文域名（DOMAIN / DOMAIN-SUFFIX，以及广告拦截自定义黑白名单）原样写进配置，DNS 查询和 SNI 都是 xn-- 形式，规则永远不命中；现在转成 punycode
- 修复：自定义规则的值不合法时原样写进配置：带空格的域名规则永远不生效，DOMAIN-KEYWORD 里有 && 之类字符会让整份配置校验失败、之后什么设置都保存不了；现在域名 / 关键字 / GEOSITE / GEOIP / IP 段先校验，不合法的跳过并在警告里列出；IP 段按标准写法输出（1.2.3.4 → 1.2.3.4/32）；GEOIP,LAN 映射为 honk 的 geoip:private；逻辑规则（AND / OR / NOT）只报一条「不支持」，不再多报一条认不出的策略
- 修复：「策略组」页的「测速容差」改了不生效（v9.2.58 起生成配置只读「设置 → 核心 → honk 核心」里的容差）；现在两处是同一个值，任一处保存都生效
- 修复：地区竞技组（🇭🇰 香港竞技等）生成配置早就支持单独设策略，接口却拒绝、界面只能看；现在策略组页可给地区组切 手动 / 最低延迟 / 故障转移 / 负载均衡，手动时可固定节点；⚡ 全局自动选择、🖐️ 手动选择 也认固定节点。内置组的节点下拉加「默认（组内第一个节点）」，可取消固定
- 修复：节点页点自动测速 / 故障转移组的节点会提示「已固定」，实际 honk 不支持临时固定（核心回 selection is unsupported）；现在提示到策略组页改成手动选择，页面说明同步改正
- 移除失效功能：「🛡️ Google 专用组」开关在 honk 版只会重载核心、配置不变，后台还每 10 分钟去切一个不存在的组；开关去掉、接口明确返回不支持、后台任务不再启动（🔍 Google 本身就是独立服务组，可单独选策略 / 固定节点）
- 改进：OpenRC 停止核心先 SIGTERM 等 15 秒让 honk-core 卸载 eBPF、恢复网卡，超时再 SIGKILL（以前没有设，直接杀可能残留 eBPF 导致断网）；honk.py 的 tarfile 改为下载核心时才导入，面板常驻少占内存；快照恢复按钮的参数改用 jsq 转义；策略组页内置组表格在宽屏下不再挤掉「成员」列
- 测试：本分支没有接 CI，测试集一直是红的（485 个用例 172 个失败，基本都是测已移除的 mihomo / sing-box 多核心代码）。整文件只测已移除功能的 60 个测试文件移到 tests/legacy_multicore/（不参与 discover，保留备查），其余文件里过时的 82 个用例标记跳过；新增 tests/test_honk_config.py（中文域名、非法值、GEOIP LAN、逻辑规则警告、地区组策略与固定节点、接口切换 / 取消固定、容差同步、Google 专用组不支持；设 HONK_TEST_BIN 时用真 honk-core 校验生成配置）。现在 411 个用例全过（跳过 82）

## v9.2.58 实验（shunt-honk 分支）：urltest 测速间隔与容差优化（60 秒 / 20ms）
data.json 新增 honk.tolerance（默认 20）；honk.check_interval 默认 300 改 60。迁移：旧版设置页没有测速间隔输入框、每次保存预设自动写入旧默认 300，无 tolerance 键且间隔为 300 的视为旧默认自动迁到 60；新设置页保存过（带 tolerance 键）后 300 是明确选择，保留不覆盖。自定义策略组自己的容差不变。
- 优化（真机反馈）：YouTube 组曾停在 200ms 节点、组内有 92ms 节点，5 分钟测速间隔 + 50ms 容差切换太迟钝。默认测速间隔缩短到 60 秒、容差调小到 20ms，节点选择 / 地区组 / 服务组 / 其他流媒体统一用新容差（以前服务组和地区组写死 50）
- 新增：「设置 → 核心 → honk 核心」可调测速间隔（30–3600 秒）与容差（0–1000ms），保存重载核心生效，校验失败自动撤销；设置页小字说明间隔太短、容差太小会频繁切换、长连接可能重连断流
- 字段核对：check_interval（全局，秒）与 tolerance（组，ms）以真 honk-core v0.1.0-beta.7 --mock-ebpf 验证，60s / 20 / 0 均合法
- DNS 优化：开启 honk 乐观缓存（optimistic_cache，默认缓存 600 秒、容量 16384，真二进制核对字段，TTL 为整数秒），过期先回旧答案后台刷新，重复打开站点不再等国外上游经代理查询（真机实测 0.28s）；设置页可开关、调缓存时长。国外 DNS 可选 DoH（默认，稳）/ UDP（少一轮 TLS 握手更快，需节点支持 UDP 转发，不支持时国外解析失败，设置页已说明）。国内直连解析与广告拦截不变
- QUIC：阻断 QUIC 默认开且不再依赖分流预设开关（以前关预设 QUIC 规则也跟着消失），非国内 UDP 443 拦截、YouTube 回落 TCP 走代理；设置页标注默认开
- 广告列表性能：规则生成时同集合内归一——父域 suffix 已覆盖的子域、被 suffix 覆盖的 exact 冗余规则删掉（白名单/例外/$important 各集合独立归一，优先级与拦截语义不变）。合成四万八千条（四千父域各带九子域）归一后八千条；真机四万多条列表同理减少核心匹配量
- 节点协议提示：节点列表标注协议类型（如 VLESS+WS+TLS、SS、TROJAN+TCP+TLS），WS+TLS 等封装层多、握手慢的给轻量提示，不自动删节点

## v9.2.57 实验（shunt-honk 分支）：服务组可单独选策略 / 固定节点
data.json 新增 honk.group_nodes（各组固定节点），旧 streaming 策略自动作为 YouTube/Netflix 默认。
- 修复真机问题：策略里无法选择 YouTube 走什么节点。以前 YouTube/Netflix 共用 streaming 组、Google/Telegram/漏网之鱼共用 proxy 组，节点页只显示自动测速只读、策略组页也没有入口。现在 YouTube、Google、Telegram、AI 服务、Netflix、漏网之鱼各拆独立 honk 组（youtube/google/telegram/ai_service/netflix/final），streaming 只留 Disney/Spotify/Bahamut 等其他流媒体
- 节点页策略选择卡与策略组页两处一致可操作：每组可选最低延迟 / 故障转移 / 轮询·哈希（honk loadbalance 不区分）/ 手动固定节点，手动时下拉选具体节点；保存后写进 config.dae 对应组 policy/default 并重载核心，校验失败自动撤销。组卡片里点节点即固定到该服务组
- 作用范围如实标注：YouTube 含 ytimg/googlevideo 视频 CDN 同出口，Netflix 含 nflxvideo，Google/Telegram 走 geosite:google/telegram，漏网之鱼是 fallback；手动固定地区外节点时自动补进该组成员，保证选了真生效

## v9.2.56 实验（shunt-honk 分支）：修复加速镜像缓存旧版误报降级更新
data.json 格式不变。
- 修复真机误报：面板刚自更新到 v9.2.55 后再检查更新，ghfast.top 加速镜像缓存还是旧版，检查返回「有 1 个文件可更新（远端 v9.2.54）」——实际是镜像缓存延迟，照提示更新会降级。检查更新改为每条线路独立评估：某条线路远端版本号低于本机时不报更新，自动换下一线路（另一镜像 / 本机代理直连）核对，以不低于本机的结果为准；全部线路都低于本机时显示「已是最新」并注明镜像缓存延迟，不提示降级
- 真正执行更新时同样拦截降级：下载到的远端版本低于本机直接取消并说明原因（回滚走「回滚」功能，不受影响）

## v9.2.55 实验（shunt-honk 分支）：修复面板更新同版本误报有更新（非本平台文件不比对）
data.json 格式不变。
- 修复真机误报：Alpine 刚更新到最新版后检查更新仍报「有更新」，changed 列的是 systemd/shunt.service、systemd/shunt-core.service、systemd/shunt-core.sh、systemd/rc-service、systemd/rc-update——这些是 Debian/systemd 文件，Alpine 安装时根本没装到本机，本地不存在被判为有变更。更新比对（检查与真正更新）改为只比本平台实际安装的文件：Alpine/OpenRC 不比 systemd/*、Debian/systemd 不比 init.d/*，同版本无实际变更时正确显示「已是最新」
- systemd 文件按实际安装位置比对与替换：*.service 对 /etc/systemd/system/、rc-service/rc-update 兼容层对 /usr/local/sbin/（以前只对面板目录，Debian 上同样会误报）；单元文件更新后自动 systemctl daemon-reload

## v9.2.54 实验（shunt-honk 分支）：面板更新检查改轻量核对、失败与已最新分开显示
data.json 格式不变。
- 修复面板「检查更新」查不到新版：以前检查要把 12 个面板文件全量下载逐个比对，慢线路下多线路串行重试很容易超过前端 90 秒超时，看起来像查不到。改为轻量核对：先取 SHA256SUMS 与本地文件哈希比对，有变更才下载 server.py 读远端版本号；清单拿不到再退 GitHub API 树哈希比对
- 检查与下载可使用本机代理：本机流量经 honk eBPF 透明分流，检查请求按下载方式三档逐源重试（自动：GH 加速→本机代理/直连；GH 加速：只走镜像；直连：只走本机代理/直连），一条路失败自动换下一条，界面标注实际走的线路
- 顶栏 GitHub 图标与面板更新卡仓库链接改指向 shunt-honk 分支（https://github.com/Skycnhe/Shunt-release/tree/shunt-honk）；顶栏下载图标仍是更新入口，点击去设置页检查更新（honk 通道）
- 检查结果三状态分开显示：有更新 / 已是最新 / 检查失败（失败列明各线路原因，绝不报成已是最新）；检查失败不写顶栏 6 小时缓存，手动检查先清缓存

## v9.2.53 实验（shunt-honk 分支）：广告拦截计数、拓扑链路、概览卡片高度
data.json 格式不变。
- 修复广告拦截不计数：honk info 日志没有拦截记录，面板改订阅 /logs?level=debug（与核心 log_level 无关），按「DNS request route selected … action=Reject」真实计数（AAAA 拒绝不计入），连接请求数、今日/累计拦截、最近 DNS 查询结果（缓存/上游/查无此名/失败）都显示真实数据并持久化到 adblock_stats.json。honk 不提供被拦域名与各列表命中明细，排行处如实标注、不造假
- 修复概览「DNS 查询结果」空白：后端 dnsq 返回字符串、前端要对象格式，统一为对象
- 修复拓扑页无图：/rules 应答的 proxy 是 honk ASCII tag 没翻译回面板组名，顶层组全对不上、当前链路为空；翻译层补上 rules[].proxy。概览「当前负载均衡」无负载均衡组时显示当前链路
- 概览卡片高度按内容自适应：两栏不再等高拉伸留白，节点选择/地区延迟卡内容多时卡内滚动，移动端单列不留大片空白

## v9.2.52 实验（shunt-honk 分支）：修复 YouTube 封面黑屏、视频无法播放（广告白名单误打直连）
data.json 格式不变。
- 修复（真机根因）：广告拦截白名单是「例外放行」不是「直连」，但 honk 路由生成把 allow / allow-important 写成 `-> direct`，内置视频白名单里的 ytimg.com、googlevideo.com 等国外视频 CDN 被打成直连，国内直连被墙超时——YouTube 页面能开（geosite:youtube 走流媒体组）、封面黑屏、视频不播。改为国内白名单（geosite:cn）直连、国外白名单走代理，国外视频 CDN 跟流媒体组（与 geosite:youtube 同出口）；DNS 层白名单原本就是国内 default / 国外 remote，不变
- 修复：面板 IPv6 关闭时 DNS 请求拒 AAAA（qtype(aaaa) -> reject），避免客户端拿 AAAA 走主路由 IPv6 绕开旁路由或卡 IPv6；IPv6 开启时不加此规则
- 测试：样例订阅 + 广告拦截开启生成 config.dae，断言 ytimg/googlevideo 不再无条件直连、国外视频 CDN -> streaming、IPv6 关时含 qtype(aaaa) 拒、开时不含；真 honk-core v0.1.0-beta.7 --mock-ebpf 校验运行

## v9.2.51 实验（shunt-honk 分支）：修复旁路由模式无法代理（lan_interface 自动探测）
data.json 可选 honk.lan_interface / wan_interface 手填覆盖，留空自动探测。
- 修复（真机根因）：config.dae 只有 wan_interface: auto、无 lan_interface 时 honk 只处理本机流量，LAN 客户端 DNS 查询直接 connection refused、旁路由无法代理。生成配置时默认自动探测默认路由网卡写入 lan_interface，单网卡旁路由 wan/lan 同为 eth0 也写
- 新增：「设置 → 核心 → honk 核心」可手填 LAN / WAN 接口覆盖（清空回自动探测）；系统体检加 lan_interface 检查项

## v9.2.50 实验（shunt-honk 分支）：节点选择恢复策略入口 + 修复 honk-core 服务启动参数
data.json 新增 honk.proxy_policy / proxy_scope / proxy_node / group_policies（旧数据默认手动选择，行为不变）。
- 新增（策略入口）：「🚀 节点选择」顶部恢复策略选择：⚡ 最低延迟（urltest）/ 🛟 故障转移（fallback）/ ⚖️ 轮询·哈希（loadbalance，honk 不区分轮询与哈希，界面如实标注）/ 各地区竞技（只在该地区节点里选最低延迟）；选单个节点恢复手动固定。策略直接写进 config.dae 的 proxy 组 policy，保存后重载核心；顶部「策略选择」下拉同步含策略选项与全部组（不再为空）
- 新增（策略组页）：「内置策略组」卡显示各组当前策略与成员数，🚀 节点选择 / ⚡ 全局自动选择 / 🖐️ 手动选择可切换策略类型，保存后重新生成 config.dae 并重载验证
- 修复（真机必修）：init.d/shunt-core 与 systemd/shunt-core.sh 用了 `honk-core run -c ...`，但 honk-core v0.1.0-beta.7 没有 run 子命令（报错 unrecognized subcommand 'run'），Alpine 上 shunt-core 服务 crashed、核心起不来。统一改为 `honk-core -c /etc/honk/config.dae`（真二进制 --help 核对：-c/--config 为顶层参数）；面板内 mock 校验启动原本就是对的

## v9.2.49 实验（shunt-honk 分支）：面板更新加 GH 加速代理选项，可选加速或者直连
data.json 新增 gh_mode（默认 auto），旧数据自动补默认值。
- 新增（下载方式三档）：「设置 → 备份与更新 → 面板更新」加「下载方式」选择：自动（加速优先，失败切直连）/ GH 加速（只走加速镜像）/ 直连（不走镜像），保存到 data.json；自定义加速前缀保留，排在内置镜像前面
- 面板在线更新、honk-core 下载/更新、GEO 数据、GitHub 广告列表都按所选方式下载；GitHub API 与 Token 无论哪档都只直连，永不发给镜像
- install.sh 支持 GH_MODE=auto|proxy|direct（默认 auto），README 说明；安装脚本里 GitHub API 改为只直连

## v9.2.48 实验（shunt-honk 分支）：修复订阅重复节点导致配置校验失败
data.json 格式不变。
- 修复真机添加订阅报错「nodes[N]: node ID duplicates another node」：honk 的 node ID 按 URI 内容计算（不看节点名），订阅里同端点同凭据的重复节点（同一节点列多次或不同名字）会让整份 config.dae 校验失败、订阅添加被撤销。现生成节点时按去掉名字后的 URI 内容去重（vmess 去 ps、query 排序），保留第一个，被去掉的名字在自定义组引用时自动映射到保留的节点，面板给出去掉数量提示

## v9.2.47 实验（shunt-honk 分支）：安装自动补依赖 + GitHub 加速镜像兜底
data.json 格式不变。
- 修复 Alpine 最小容器一键安装直接中止：install.sh 的 PKGS 变量未定义，依赖一个没装就报「缺少 python3，安装中止」。现 Alpine/Debian 自动补齐全部依赖（python3、curl、wget、ca-certificates、iproute2、nftables、tar、coreutils 等），apk 失败自动换国内镜像重试，没有 curl 时下载走 wget 兜底
- GitHub 下载默认走加速镜像自动轮换（ghfast.top → gh-proxy.com → 直连，连接超时快速换源）：面板文件、honk-core、geo 数据都覆盖；下载后 SHA256/校验不一致自动换下一个源重试。可用 GH_PROXY=加速前缀 自定义（排最前）
- 面板内 honk-core 在线更新、geo 下载、面板在线更新同样加加速兜底；校验清单（SHA256SUMS/API）优先直连 GitHub，直连不通才走镜像
- README 一键安装给出加速版命令（ghfast.top / gh-proxy.com / wget 版），直连版保留

## v9.2.46 实验（shunt-honk 分支）：honk 专用版，删除其他核心
data.json 格式不变：旧 core 值（mihomo / sing-box 等）自动迁移为 honk。
- 只留 honk-core 一个核心：删除 sing-box、mihomo（含 Smart）等其他核心的配置生成、下载/更新、核心切换、tproxy 规则生成与内核缓存；核心选择默认且唯一 honk，切换核心接口返回明确不支持
- 广告拦截列表在 honk 下真正生效：订阅列表、自定义黑白名单、$important/@@ 例外、限定范围（只拦国内/国外）域名内联进 config.dae 的 domain()/qname() 规则，配合 category-ads-all 拒绝；列表没下载时给出提示
- DNS：国内域名走直连 DNS、国外走代理 DNS、private 走本机、广告域名拒绝；直连/代理各用第一个上游（DoH 优先，udp/tcp/IP 上游也认），面板改 DNS 后重载立即生效
- honk-core 在线更新保留：检查 daeuniverse/honk 最新 v* 版（跳过 debug 滚动预发布）、下载 musl 静态版（aarch64/x86_64）、SHA256 校验、旧版 .bak 回滚、更新后 config.dae mock 校验失败自动回滚
- 不支持（接口返回明确提示，不再 500）：链式代理/落地、WARP、主备故障转移、切换不断连、入口旁路、带宽择优、规则集 RULE-SET、TProxy/TUN 代理方式切换、7890 mixed 口、FakeIP
- README / install.sh / init 脚本改为 honk 专用版：一键安装只装 honk 面板 + honk-core（musl 静态版）+ GEO 数据，设置页只留 honk 核心卡片（下载/更新/回滚），删核心切换与 WARP/落地/带宽择优/规则集等死入口

## v9.2.45 实验（shunt-honk 分支）：新增 honk 核心后端（eBPF 透明代理）
data.json 新增 honk 字段（分流策略预设开关），其余格式不变。本条目只在 shunt-honk 实验分支，不进正式版。
- 新增第四个内核 honk（daeuniverse/honk honk-core，musl 静态版 Alpine / Debian 通用，x86_64 / aarch64）：设置 → 核心 → 内核切换里选择，切换时自动下载 honk-core 与 geosite/geoip 数据、生成并校验 config.dae、失败自动切回原内核；要求宿主机内核 6.12+、BTF、bpffs，PVE LXC 需特权容器
- 分流：订阅由面板下载解析（ssr / snell 跳过），策略组映射为 proxy / auto（urltest 自动最低延迟）/ manual / 地区组 / 自定义组，自定义规则与广告拦截（category-ads-all + 黑白名单）直接映射，DNS 国内直连 / 国外经代理分流
- HonkLoom 分流策略预设：ai_service（AI 服务）、streaming（流媒体）组与私有直连 / 广告拒绝 / QUIC 阻断 / Steam 直连 / 国内直连场景开关，在内核卡片里可开关
- 系统体检（内核 / BTF / bpffs / NFQUEUE / IP 转发 / 冲突代理）、配置快照（保留 15 份可恢复）、应用新配置后 60 秒断网自动回滚
- 不支持：链式代理、节点聚合、7890 mixed 代理口、FakeIP、自定义屏蔽清单订阅、规则集 RULE-SET（honk 模式下忽略并在兼容提示里明说）
- 安装：README-HONK.md 有一键安装命令与 PVE 宿主机 / LXC 特权准备命令

## v9.2.44 正式：「广告拦截」和规则集 ads 同时开着时提示重复
data.json 格式不变。
- 新增提示：「广告拦截」页打开、同时规则集里还有拦广告的规则集（目标是 REJECT、内容含 GEOSITE category-ads*，如预设 ads）时，两边都在拦广告。广告拦截页顶部显示「规则集里的 X 也在拦广告，和这里重复」，规则页该规则集下也给出同样提示，建议删掉规则集、只用带白名单的「广告拦截」页（规则集排在内置分流之前，白名单管不到它）。/api/adblock 新增 dup_rs
- 测试：tests/test_ad_dup.py

## v9.2.42 正式：看门狗在内核更新 / 核心重载期间不再误报「很久没检查」
data.json 格式不变。来自一次全面 BUG 检查。
- 修复（误报）：上一版加的「已 N 分钟没有检查」标红，在内核更新（下载慢时可能超过 10 分钟）或面板重启 / 重载核心期间也会出现，而这时看门狗本来就按设计暂停。/api/state 的 wd 新增 paused（暂停原因，空表示在正常检查），暂停期间卡片显示「暂停检查：原因」，不再标红
- 测试：tests/test_wd_view.py 新增暂停原因用例
- 复查结论（无需改动）：pyflakes、pylint 错误级、go vet、staticcheck 剩下的都是误报（循环里一定赋值的变量、先占位后赋值的全局变量等）；Python 与 Go 生成的 sing-box 配置 17/17 一致

## v9.2.40 正式：看门狗卡片能看出它有没有在工作：上次检查跨天带日期、停了会标红，记录停在很久以前时说明原因
data.json 格式不变。来自用户反馈「看门狗里的记录还是 11 月的，感觉没用」。
- 排查结论：看门狗本身在正常工作（每 30 秒检查一次核心是否响应），记录只在核心出故障、自动重启或恢复时才写，核心一直正常时就停在上一次出事的时候
- 修复（显示）：「上次检查」以前只显示时分秒，看门狗线程若停了几天，旧时间看上去和今天的一样，无从发现。现在不是今天的会带日期；超过 10 分钟（或 4 个检查周期）没检查会标红「已 N 分钟没有检查」。/api/state 的 wd 新增 now、interval，按面板时间判断，不受浏览器时钟影响
- 改进：核心正常且记录是一天以前的，卡片上会写「核心已连续 N 天没有出故障」，并说明记录只在出故障、重启或恢复时新增；没有记录时也说明这一点
- 测试：新增 tests/test_wd_view.py

## v9.2.38 正式：Google 专用组开关有了页面入口；定时更新 GEO 不再与内核自动更新重复
data.json 格式不变。来自对功能重复、重叠、冲突、无效入口的检查。
- 修复（无效入口）：「🛡️ Google 专用组」后端早有开关接口 /api/gguard，页面上却没有入口，想关掉只能手动调接口。现在「策略组」页加了开关，点了直接保存并重载；关闭后不再生成这组，🔍 Google、📹 YouTube 改回默认选项
- 修复（重复）：mihomo 下设了「定时更新 GEO」时，面板到点更新一次，内核自己的 geo-auto-update 每 24 小时又更新一次。现在设了定时就由面板按点更新，内核的自动更新关掉；没设时照旧由内核每 24 小时更新。改定时后下次应用配置时生效
- 测试：新增 tests/test_overlap_v2.py
- 复查结论（无需改动）：前端调用的接口后端都有，没有页面引用不存在的元素或函数；前端脚本没有同名函数互相覆盖（几处有意的包装除外）；设置项没有存了却没人读的；静态检查只剩误报

## v9.2.36 正式：DNS 层广告拦截的白名单不再强制走直连 DNS
data.json 格式不变。来自对分流规则、DNS、直连 DNS、广告拦截、策略组、测速之间冲突的检查。
- 修复（广告拦截 DNS 层 × 直连 DNS）：打开「DNS 层拦截」后，白名单里的域名以前一律交给直连 DNS 解析。白名单里的国外域名（比如为了让某个网站正常而放行的 Google / YouTube 统计域名）在 redir-host 模式下会拿到国内 DNS 的结果，可能是被污染的 IP，连接失败。现在白名单只是「不拦」：
  - sing-box：DNS 规则改成「命中拦截列表且不在白名单」才返回 NXDOMAIN，放行的域名继续按国内直连 / 代理 DNS 的分流选上游，与没开 DNS 层拦截时完全一样
  - mihomo：nameserver-policy 表达不了交集，白名单改走默认上游（有代理 DNS 时经节点并带国内 ECS，国内域名照样拿到国内 CDN 的地址）
  路由层的广告拦截规则不变
- 测试：新增 tests/test_ab_allow_dns.py（旧代码失败）
- 复查结论（无需改动）：分流规则顺序（DNS 防绕过 → 广告拦截 → 自定义规则 → 规则集 → 内置分流）两个内核一致；国内名单 / 局域网域名的 DNS 上游两个内核一致；策略组测速地址统一为 gstatic generate_204，Google 专用组已复用竞技组；健康检查、带宽择优、定时测速默认关闭，不和策略组自动测速抢节点

## v9.2.34 正式：WARP 优选测完不再误报失败
data.json 格式不变。来自对面板全部功能的复查。
- 修复（WARP 端点优选）：非 TUN 模式（TProxy / 未开透明代理）下优选测完后，提示总是「优选失败：cannot access local variable 'msg'」，结果列表其实已经测出来了。原因是后台测速函数里给提示变量重新赋值，Python 把它当成了局部变量。现在提示正常显示「共测 N 个，M 个可用」
- 清理（界面英文翻译）：两处重复的词条（分享、网络）去掉，翻译结果不变
- 测试：tests/test_warp.py 新增 test_scan_message_direct_mode（旧代码失败）

## v9.2.31 正式：Google 组不再重复测速；订阅一天不再拉两遍
data.json 格式不变，组名不变（已有的选择照常有效）。
- 改进（🛡️ Google 专用，mihomo）：某个地区里没有一个节点带中国 / 中转字样时，🛡️ Google 日本 / 美国和日本 / 美国竞技成员完全一样，🛡️ Google 自动和 ⚡ 全局自动选择也一样，以前两组各自测速、各自切换（切换记录里一次出现两条）。现在这种情况下 Google 组只是指向对应竞技组的选择组，同一批节点只测一遍；有中转节点的地区照旧单独测速并排除它们
- 改进（订阅，mihomo）：「定时更新订阅」到点时，内核在半个「订阅自动更新」间隔内（默认 12 小时，最多 12 小时）已经拉过的订阅不再重复拉取，以前一天两套机制各拉一遍；手动更新不受影响
- 测试：新增 tests/test_gguard_dedup.py、tests/test_sub_daily_dedup.py（旧代码均失败）

## v9.2.29 正式：入口旁路不再放过国内 DoH / DoT
data.json 格式不变。来自对面板功能互相冲突的检查。
- 修复（入口旁路 × 阻止客户端绕过 DNS）：两个都打开时，阿里 / 腾讯 / 百度 / 字节等国内公共 DNS 的地址在大陆 IP 段里，被入口旁路直接放行、到不了内核，「阻止客户端绕过 DNS」对这几家的 DoH（443）/ DoT（853）实际没拦住，设备照样绕过面板 DNS。现在开了「阻止客户端绕过 DNS」时，这些地址从入口直连集合里扣掉、始终进内核；切换这个开关会重新生成直连集合
- 测试：新增 tests/test_entry_doh.py（旧代码 2 项失败，修复后通过）

## v9.2.27 正式版：版本备份恢复后紧接着再操作不再被误报「面板正在更新」
data.json 格式不变。
- 修复（版本备份恢复）：恢复接口先发出响应、之后才清掉「面板正在更新」的忙标志。前端紧接着再恢复（或连点两个备份）时偶尔被误报 409「面板正在更新，请稍后再试」。现在先清忙标志再回应；Go 后端本来就是先清再回应，不受影响
- 测试：新增 tests/test_restore_busy_order.py

## v9.2.25 正式版：sing-box 下百度等国内网站不再连到海外 IP（延迟 200 ms 上下）
data.json 格式不变。
- 修复（分流，sing-box）：分流前的解析（route 的 resolve）对所有域名都用代理 DNS。sing-box 的直连出站会直接用这次解析的结果（mihomo 直连时会用直连 DNS 重新解析），百度不认 Google 转来的 ECS，www.baidu.com 拿到 103.235.46.x / 103.235.47.x 海外 IP 再直连，概览里百度、淘宝延迟 200 ms 上下甚至超时。现在国内名单（内置国内 App 名单、geosite:cn、private）里的域名用直连 DNS 解析，名单外的仍用带国内网段 ECS 的代理 DNS；DNS 设置里关掉「分流」时与以前相同
- 测试：新增 tests/test_v9225.py（两条 resolve 的顺序、服务器与 ECS、关掉分流时只有一条、规则集缺失时反选条件的处理）；真实内核 corecheck 通过

## v9.2.23 正式版：sing-box 分流前解析改用支持 ECS 的 DNS，mihomo 并发查询去掉不支持 ECS 的 Cloudflare
data.json 格式不变。
- 修复（分流，sing-box）：规则匹配 GEOIP,CN 前的解析（route 的 resolve，带国内网段 client_subnet）以前用代理 DNS 列表第一个，默认是 1.1.1.1；Cloudflare 忽略 ECS，名单外的国内域名还是拿到海外 CDN 的 IP、落进「漏网之鱼」走代理。现在用列表里第一个支持 ECS 的服务器（默认 dns.google），列表里全是 Cloudflare 时用 Quad9 的 ECS 入口 dns11.quad9.net（同一出口）
- 修复（分流，mihomo）：nameserver 是并发查询、用最先回来的结果，Cloudflare 常先回不带国内网段的结果，9.2.21 加的 ECS 被抵消。列表里还有支持 ECS 的服务器时，生成配置时去掉 Cloudflare；只剩一个时补 dns11.quad9.net 保持冗余；全是 Cloudflare 时原样保留。DNS 设置页里的列表不变
- 核实（规则集）：Perfect-Rules 的 ai / youtube / google / crypto / disney / apple 规则集都没有把国内站点指向节点；apple 规则集默认直连
- 测试：tests/test_v9219.py 增加 Cloudflare 识别、mihomo 去掉 Cloudflare、sing-box resolve 用 dns.google / 全 Cloudflare 时用 Quad9 的断言；真实内核 corecheck 通过

## v9.2.21 正式版：mihomo 代理 DNS 带国内网段 ECS，名单外的国内网站不再被分到代理
data.json 格式不变。
- 修复（分流）：mihomo 经节点发出的代理 DNS 带上国内网段 ECS（223.5.5.0/24，sing-box 版本早已这样做）。GEOIP,CN 匹配前要先解析域名，不在 geosite:cn 里的国内域名经海外节点解析会拿到海外 CDN 的 IP，GEOIP,CN 不命中、落到「漏网之鱼」走代理。只影响分流判断用的解析，真正直连时仍由直连 DNS 解析，不暴露真实 IP；自己写了 ecs= 的 DNS 保持原样。Cloudflare（1.1.1.1）不支持 ECS，dns.google 支持
- 测试：tests/test_v9219.py 增加 with_ecs 与生成配置的断言（只有 nameserver 带 ECS，直连 / 节点域名 / 默认 DNS 不带）；真实内核 corecheck 通过

## v9.2.19 正式版：概览「本地公网」不再显示成代理出口、国内网站经代理出口时提示、淘宝等站点延迟不再显示成 2 秒
data.json 格式不变。
- 修复（本地公网）：TUN 模式下本机流量被核心接管，「本地公网」与「代理出口」显示同一个境外 IP。原因有三：直连查询首选 https://1.1.1.1/cdn-cgi/trace，而内置规则把 1.1.1.1 固定走「🚀 节点选择」；找物理网卡时不认面板自己的 TUN 网卡（默认名 Meta，也可自定义），直连查询可能绑到 TUN 上；查到的结果等于代理出口也照样当本地公网显示。现在先经代理端口问国内 IP 回显（myip.ipip.net 不通时换 4.ipw.cn / ip.3322.net / ddns.oray.com，规则模式下国内站点直连），再绑定物理网卡直连问国内回显，最后才试 1.1.1.1 / ipify；面板配置的 TUN 网卡名、sing-box 常见名和内核标记为 TUN 的网卡都不当物理网卡；任何一路查到的 IP 等于代理出口都不采用，确实查不到时显示「-」并说明原因，不再把代理出口当本地公网
- 新提示（概览）：国内 IP 回显服务经代理端口查到的也是代理出口时，说明国内网站没有直连（开着全局模式，或自定义规则 / 规则集把国内站点指向了节点），「本地公网」旁显示「⚠ 国内网站经代理出口」，悬停说明怎么查。百度 / 淘宝延迟偏高通常就是这个原因。这种结果同样缓存 10 分钟，不按失败每分钟重查
- 修复（站点延迟）：站点不肯复用连接（回 Connection: close）或第二次请求失败时，以前显示「DNS + TCP + TLS + 首包」的首次总耗时，淘宝在国内直连也常显示 2000 ms 上下。现在请求显式带 Connection: keep-alive，仍不能复用时改用经 mixed 端口 CONNECT 的耗时（核心连上目标后才回 200，约一次到目标的往返）
- 核实：规则模式下 baidu.com / taobao.com 在内置 cn-apps 名单（DIRECT），排在 GEOSITE,cn / GEOIP,CN 之前；内置规则顺序未改动
- 测试：新增 tests/test_v9219.py（TUN 网卡识别、直连查询丢弃代理出口且首选国内回显、全部被接管时为空、cn_proxied 提示与缓存、myip.ipip.net 不通时换回显、keep-alive 与 CONNECT 耗时回退），版本断言移入 test_version

## v9.2.17 正式版：带宽择优失败后不再每 20 秒重跑、规则冲突提示正确处理 PASS
本版只移植 9.2.16 预览版的这两处修复（与预览版行为相同），不包含其他预览专属改动；data.json 格式不变。
- 修复（带宽择优）：一轮在测带宽之前就失败时（节点全部测速超时、核心没在运行、指定的节点都已失效），「上次测试」时间不更新，定时任务每 20 秒就重来一轮，每轮都对「🖐️ 手动选择」里全部节点测一次延迟——断网或节点全挂时一小时上百轮，设置的 2 小时周期不起作用。现在失败后至少隔 10 分钟再试；测出结果后照旧按设置的周期，手动「立即测试」不受影响，界面上的「上次测试」不因失败的一轮改变
- 修复（规则冲突提示）：同一域名 / IP 的几条规则里第一条目标是 PASS 时，冲突提示把 PASS 当成「生效的那条」，说后面真正生效的规则「不生效」。PASS 命中后会继续往下匹配（生成配置时的去重本来就这样处理），现在冲突提示同样跳过 PASS，以它后面第一条非 PASS 规则为生效的那条；没有 PASS 的规则提示不变
- 核实：负载均衡（一致性哈希 / 轮询）、国内直连与广告拦截白名单（157 个国内视频主机名在默认与开 8 个广告列表时分流结果与 9.2.15 相同）、规则去重 / 同地址规则集合并、在线更新的 SHA256SUMS 与内核 SHA256 校验复核正常；40 份随机组合设置在 mihomo v1.19.34 与 4 个 sing-box 内核上校验通过
- 测试：新增 tests/test_v9217.py（与预览版 test_v9216 相同的用例），版本断言移入此文件

## v9.2.15 正式版：国内短视频「刷到一半卡一下」相关修复（mihomo 嗅探不改目标、广告拦截不再误拦国内短视频 App 域名、sing-box 拒绝不再变丢弃、直连 DNS 首选 + 备用）
本版只移植 9.2.14 预览版的这几处修复（与预览版行为相同），不包含其他预览专属改动（TUN 默认协议栈、多队列等不变）；data.json 格式不变。
- 修复（mihomo）：嗅探以前会把连接目标改成嗅探到的域名并丢掉原 IP（HTTP 写了 override-destination: true，TLS / QUIC 继承 mihomo 默认 true）。抖音 / 快手 / B站等用 HTTPDNS / PCDN 按 IP 直连 CDN，被改成域名后再重新解析：公网解析不了的 PCDN 名（如 xy…xy.mcdn.bilivideo.cn）连接重试 4–5 秒后失败，能解析的也丢了 App 选好的节点、多一次 DoH，刷视频时卡一下再换源。现在 override-destination 全部为 false：嗅探出的域名仍用来匹配规则（国内 App 名单照样命中直连），连接发往原 IP；Fake-IP 连接本来就带域名，不受影响
- 修复（广告拦截）：广告规则排在国内 App 直连名单之前，常用列表（秋风、anti-AD、AdGuard DNS、HaGeZi、隐私追踪）会拦掉国内短视频 App 自己的域名：微信视频号视频与缩略图（wxsnsdy.tc.qq.com、wxsnsdythumb / wxsnsdyvip.wxs.qq.com）、B站 PCDN（szbdyd.com）、抖音资源下发与安全 SDK（gecko.snssdk.com、mssdk.bytedance.com）等，先失败再回落。内置视频白名单补上这些具体域名与抖音 / 快手 / 小红书视频 CDN（zjcdn.com、kwaicdn.com、xhscdn.com），共 21 个；广告 SDK（pangolin-*、adkwai 等）照拦，不放行整个 App 主域，规则顺序与自定义规则优先级不变。升级后开着广告拦截的设备在面板 / 核心启动时自动补进白名单
- 修复（sing-box）：reject 动作加 no_drop。以前同一规则 30 秒内拒绝超过 50 次就临时改成静默丢弃（实测第 51 次起日志出现「dropped due to flooding」），TProxy / TUN 下客户端收不到任何回应、要等超时；mihomo 的 REJECT 一直是立即拒绝。REJECT-DROP 仍是丢弃
- 修复（sing-box 1.14+）：直连 DNS 以前只用列表第一个（默认 doh.pub），第二个（alidns）被丢掉，首选一抖国内域名就解析超时。现在走直连 DNS 的 DNS 规则改成首选 + 备用同时查询（evaluate + race），谁先给出 NOERROR / NXDOMAIN 用谁，都没有有效结果时返回首选的结果，与 mihomo 并发查询直连 DNS 一致。只在内核 1.14 及以上启用（evaluate / race 是 1.14 新增）；DNS 策略或 Fake-IP 过滤引用了可能含 IP 的规则集时（1.14 用了 evaluate 后会拒绝这种写法）保持原来的单服务器写法。出站拨号时的域名解析（route.default_domain_resolver，Fake-IP 下国内连接用它）sing-box 只能指定一个服务器，仍是首选
- 核实：用 mihomo v1.19.34 与 arm64 sing-box 1.14.6、1.15.0-alpha.15、1.14.6-reF1nd、1.15.0-alpha.15-reF1nd 真实复现修复前失败、修复后通过——同一 IP 以 PCDN 名作 SNI / Host：修复前 curl 35 / 52 失败（DNS SERVFAIL），修复后连上且仍按 cn-apps 直连；开 8 个常用广告列表时 18 个国内 App 域名修复前 REJECT、修复后 DIRECT，广告 SDK 与 doubleclick 等仍 REJECT，166 个国内视频域名的分流结果其余不变（mihomo 与 sing-box 一致）；连续 70 次被拒修复前 20 次被改成丢弃、修复后 0 次（4 个 sing-box 内核）；直连 DNS 首选不通时修复前查询 12 秒超时失败、修复后 0.1–0.2 秒由备用答出（4 个内核）；默认 / 广告拦截 / DNS 层拦截 / redir-host / TUN / DNS 策略 / hosts / 无代理 DNS 等配置 `sing-box check` 全部通过
- 测试：新增 tests/test_v9215.py（嗅探三种协议都不改目标、白名单内容与不含广告 SDK / App 主域、合成进 allow / allow-important、规则顺序不变、升级后补合成、reject no_drop 与 REJECT-DROP、直连 DNS 首选 + 备用规则形状、旧内核 / 单服务器 / rcode / IP 规则集不启用、版本门控），旧测试里 reject 的断言加上 no_drop，版本断言移入 test_version 与新测试

## v9.2.12 正式版：规则集名带括号时配置生成失败的两处修复（同地址合并后的自定义规则引用、切换不断连开关规则）
本版只移植 9.2.13 预览版的这两处修复（与预览版行为相同），不包含其他预览专属改动；data.json 格式不变。
- 修复（v9.2.9 引入）：两个规则集地址、类型、格式都相同时，生成配置只保留第一个，并把自定义规则里的 RULE-SET 改指它。被合并的那个名字带括号（如「ads(副本)」「Netflix(美区)」，名称校验允许）时没有改过去：mihomo 报「rule set [ads(副本)] not found」整份配置加载失败（保存规则 / 规则集、订阅更新、改任何设置都被拒绝回滚），sing-box 把这条自定义规则（含 AND / OR 逻辑规则里的引用）当成不支持跳过。现在按规则集的完整名字改指，带不带括号都一样
- 修复（切换不断连）：规则集名里括号不成对（如「AI)x」「(y」）时，打开「切换不断连」后生成的开关规则 `AND,((RULE-SET,AI)x),…)` 让 mihomo 报「missing '('」整份配置加载失败，sing-box 跳过这两条开关规则。现在这类规则集不生成开关（「切换不断连」列表里显示为非热切换），切换时照旧写入目标并重新生成配置；括号成对的名字（「G(谷歌)」）照常热切换
- 核实：用 mihomo v1.19.34 `-t` 与 arm64 sing-box 1.14.6、1.15.0-alpha.15、1.14.6-reF1nd、1.15.0-alpha.15-reF1nd `check` 复现（修复前 mihomo 失败、sing-box 跳过规则）并验证修复后全部通过、没有跳过的规则
- 测试：新增 tests/test_v9212.py（带括号名字的普通 / 逻辑规则改指、长名优先与只换完整名字、不带括号的行为不变、mihomo 规则引用的规则集都在 rule-providers 里、sing-box 不再跳过、括号不成对的规则集不生成开关且逻辑规则括号成对、成对括号的照常热切换），版本断言移入 test_version 与新测试

## v9.2.11 正式版：规则集「更新」修复——一并重下 geosite 分类、同地址合并的规则集可更新、失败原因留在该行
本版只移植 9.2.12 预览版的规则集更新修复（规则集预设功能的修复，与预览版行为相同），不包含其他预览专属改动；data.json 格式不变。
- 修复（sing-box）：单个规则集点「更新」只重下那份 yaml，它引用的 geosite-*.srs 已有就不再下载——ads 这类只有一条 GEOSITE 的规则集「更新」等于没更新。现在一并重新下载它引用的分类（只下它引用的，首次下载不重复）；启动、保存设置时的普通同步照旧
- 修复：同地址被合并的规则集点「更新」，mihomo 下以前回「resource not found」（配置里没有它的 rule-provider），sing-box 下什么也没下载却提示「已更新」；现在都更新保留的那个。sing-box 下不存在的规则集回 404、.mrs（sing-box 用不了）回 400 并说明原因，不再一律提示「已更新」。mihomo 下合并掉的规则集「规则数」也显示保留者的数值（/api/rules/check 新增 rs_alias）
- 改动：「更新」按钮更新中显示「更新中…」；失败时原因除了 toast 还留在该规则集名下（「上次更新失败：…」），成功后清除。mihomo 下载规则集也按分流规则走（cdn.jsdelivr.net 等境外地址经 🚀 节点选择），下载类错误附上「请确认对应节点可用」；mihomo 下规则集更新请求的等待时间由 10 秒放宽到 60 秒
- 核实：用 mihomo v1.19.34 与 arm64 sing-box 1.14.6 真实跑了 8 个预设 + 中文名规则集 + 同地址副本的「更新」流程：mihomo 下同地址副本经面板转给保留者回 204（以前 404），sing-box 下单个更新重写对应的 geosite-*.srs、外部 .mrs 回 400、不存在回 404，`sing-box check` 通过
- 测试：新增 tests/test_v9211.py（单个更新重下 geosite 且首次不重复、同地址合并更新保留者、404 / 400 / 下载失败原因、mihomo 合并规则集转发与 60 秒、rs_alias、前端），版本断言移入 test_version 与新测试

## v9.2.10 正式版：修复 sing-box 下规则集更新后「规则数」一直显示 0
- 修复（sing-box）：规则 → 规则集订阅列表的「规则数」以前一直显示 0（面板给前端的规则集信息里写死 0，规则集更新、下载成功后也不变）。现在按转换后的规则集文件统计条目数；.srs 规则集（二进制，数不出来）、还没下载或文件读不出时显示「-」。同地址合并掉的规则集按保留的那个显示规则数与更新时间。mihomo 下规则数由内核提供，不受影响
- 界面：classical 规则集里有 GEOSITE 分类的（如 Perfect-Rules 的 ads / ai / youtube / google / apple / disney / crypto），规则数旁提示「含 geosite 分类」（鼠标悬停显示分类）：这部分规则在对应的 geosite-*.srs 里，不计入条目数，只有 GEOSITE 的规则集条目数为 0 属正常
- 测试：新增 tests/test_v9210.py（未下载为空、下载后按文件计数、.srs 与损坏文件为空、更新后计数变化、同地址合并按保留的统计、geo 提示、前端），版本断言移入此文件；用 mihomo v1.19.34 `-t` 与 arm64 sing-box 1.14.6、1.15.0-alpha.15、1.14.6-reF1nd、1.15.0-alpha.15-reF1nd `check` 重新校验了加入全部 8 个预设后生成的配置

## v9.2.9 正式版：转正 v9.2.11 预览的规则集「一键添加」预设（Perfect-Rules 8 个）、生成配置时规则去重 / 同地址规则集合并、规则页冲突提示
本版只移植这一项功能（与 9.2.11 预览版行为相同），不包含其他预览专属改动；data.json 格式不变。
- 新功能（规则 → 规则集订阅）：新增「一键添加预设」列表，可多选后一次添加 n0de-sudo/Perfect-Rules 的 8 个规则集（classical / yaml，jsDelivr 地址，每天更新）：ads → REJECT、ai → 🤖 AI 服务、youtube → 📹 YouTube、google → 🔍 Google、crypto / disney / software → 🚀 节点选择、apple → DIRECT（国内有 CDN，App Store / iCloud / 系统更新直连更快；Apple TV+ 等境外服务需要时改成节点选择）。每个预设附说明；已有同名或同地址的规则集不重复添加（原有的快速添加按钮同样按地址去重）
- 新功能：规则集列表的「策略」改成下拉框，添加后可直接改目标
- 说明：规则集排在内置分流之前。ai / youtube / google 与内置 GEOSITE category-ai-!cn / youtube / google 是同一分类，默认目标与内置相同，结果一致；改了目标后规则集旁会提示「与内置 XX 分流重叠，规则集优先」。ai 预设是 category-ai-!cn，DeepSeek / 豆包 / Kimi 等国内 AI 不在内，照常直连。规则集命中的流量不再经过内置的 QUIC 屏蔽等后续规则（与以前所有规则集一样）。software 预设按进程名匹配，只对面板本机的程序生效，旁路由下局域网设备的程序匹配不到
- 改动：打开「Gemini 跟随 Google」且有规则集覆盖 Gemini 域名（AI / Google 分类）、目标又不是 🔍 Google 时，Gemini 的 17 条域名规则提到规则集前面，Gemini 照旧走 🔍 Google（否则 ai 预设会把 Gemini 拉到 🤖 AI 服务，同一会话被拆到两个出口）。没有这类规则集时规则顺序与以前完全相同
- 新功能（规则去重）：生成配置时，自定义规则、规则集、内置规则里匹配部分完全相同（同类型同值、同 no-resolve / src 参数）的规则只保留第一条——后面那条本来就不会命中，去掉不改变任何连接的命中结果；策略为 PASS 的规则命中后会继续匹配，不算遮挡。同一地址（且类型、格式相同）的规则集只保留第一个，自定义规则里引用后者的 RULE-SET 改指前者（内容相同）；被 DNS 策略引用的不合并
- 新功能（冲突提示）：自定义规则下方列出同一域名 / IP / 分类被多条规则指向不同策略的情况（哪条先生效、哪些不再命中）和重复规则，规则集旁提示与内置分流 / 前面规则的重叠；只提示，不改你的选择。范围：DOMAIN / DOMAIN-SUFFIX / IP-CIDR / GEOSITE / GEOIP 同类型同值，规则集按预设内容、MetaCubeX geosite 地址的文件名和 sing-box 转换时记下的 GEOSITE 分类比对；不下载、不展开远程规则集做全量交叉比对，DOMAIN 与 DOMAIN-SUFFIX 之间的包含关系、逻辑规则也不比对。接口 GET /api/rules/check
- 修复（sing-box）：classical 规则集里的 GEOSITE,分类（Perfect-Rules 的 ads / ai / youtube / google / apple / disney / crypto 都是这种写法）以前被跳过，只有 GEOSITE 的规则集转换时报「没有解析出任何规则」、整个规则集无效。现在转换时记下分类（rs-<名>.json.geo），引用这个规则集的路由规则 / DNS 规则同时引用 geosite-分类.srs（同一条规则里是「或」，命中范围与 mihomo 相同），首次下载时同一轮补下对应的 .srs；GEOIP 仍跳过并提示
- 修复（sing-box）：PROCESS-NAME-WILDCARD 以前不支持被跳过，现在转成匹配进程路径最后一段的 process_path_regex（* 任意串、? 单个字符）
- 测试：新增 tests/test_v929.py（预设内容与默认目标、与内置分流目标一致、去重的各种边界、4000 份随机规则表去重前后命中结果逐个相同、面板生成配置去重前后命中相同、同地址规则集合并与 DNS 引用、冲突 / 重叠提示、Gemini 规则位置、sing-box GEOSITE 透传与首次下载补 .srs、进程名通配、接口与前端），版本断言移入此文件；用 mihomo v1.19.34 `-t` 与 arm64 sing-box 1.14.6、1.15.0-alpha.15、1.14.6-reF1nd、1.15.0-alpha.15-reF1nd `check` 校验了加入全部 8 个预设（含一个同地址重复规则集、重复 / 冲突自定义规则）后生成的配置

## v9.2.8 正式版：订阅解析与分享链接修复——TUIC v4 节点不再让 sing-box 配置整份失效，SOCKS5 用户名、trojan REALITY、vmess HTTPUpgrade 分享不再出错
- 修复（sing-box）：订阅里有 TUIC v4 节点（只有 token、没有 uuid）时，以前照样写成 uuid 为空的 tuic 出站，`sing-box check` 报「invalid uuid」，整份 sing-box 配置用不了（订阅更新、改任何设置都失败）。现在这类节点（以及 uuid 不是标准 UUID 的 tuic 节点）跳过，计入「订阅中有 N 个节点的协议 sing-box 不支持…已跳过」；mihomo 不受影响
- 修复：导入 `socks5://user@host:1080` 这类只带用户名的 SOCKS5 链接时，用户名能当 Base64 解码（user、abcd 等长度是 4 的倍数的名字）就被解成乱码，节点认证失败。现在只有解出来确实是「用户名:密码」才按 Base64 处理（v2rayN 的 `socks://base64(user:pass)@…` 照常识别）
- 修复：导入 `trojan://…?security=reality&pbk=…&sid=…`（trojan + REALITY）以前丢掉 REALITY 参数，按普通 TLS 连接，节点不通。现在与 vless 一样读出 public-key / short-id（没写 fp 时按 chrome）
- 修复（订阅分享）：vmess 的 HTTPUpgrade 节点以前在 Base64 分享里写成 `net: ws`，客户端按 WebSocket 去连，连不上，现在写 `httpupgrade`；xhttp 等分享链接表达不了的传输以前一律写成 `type=tcp`，现在这类节点不进 Base64 分享（Clash 格式照常原样提供）；trojan REALITY 节点以前丢掉 pbk / sid 写成普通 TLS，现在照写 REALITY 参数；TUIC v4 节点以前写成 `tuic://:@…`，现在不进 Base64 分享
- 测试：新增 tests/test_v928.py（TUIC v4 跳过且 v5 保留、只带用户名的 SOCKS5 链接、HTTPUpgrade / xhttp / trojan REALITY / TUIC v4 分享与回读、trojan REALITY 导入），版本断言移入此文件；用 mihomo v1.19.34 `-t` 与 sing-box 1.14.6、1.15.0-alpha.15、1.15.0-alpha.15-reF1nd `check` 校验了 33 条各协议分享链接 + 18 个 Clash 订阅节点生成的配置

## v9.2.7 正式版：修复 mihomo 下健康检查 / 带宽择优 / 全部超时告警漏掉订阅节点
- 修复（mihomo，v9.2.6 引入）：健康检查、定时节点测速、带宽择优测速、「所有节点均测速超时」告警从「🖐️ 手动选择」取节点时，只认核心 /proxies 里列出的节点，而 mihomo 的 /proxies 不列订阅（proxy-provider）里的节点，订阅节点全被漏掉：只有订阅节点时健康检查 / 带宽择优报「手动选择组里没有节点」（或把策略组当节点记录），有手动节点时只测手动节点，手动节点不通就误报一条「所有节点均测速超时」。现在只去掉核心认得的策略组和 DIRECT 等内置出站，其余成员（含订阅节点）都按节点统计；sing-box 不受影响
- 测试：新增 tests/test_v927.py（订阅节点保留、只有订阅节点时健康检查与带宽择优正常、订阅节点可用时不误报），版本断言移入此文件

## v9.2.6 正式版：「🖐️ 手动选择」加入哈希 / 轮询 / 带宽择优等策略组
- 修复：「🖐️ 手动选择」以前只列节点，哈希 / 轮询负载均衡组、🚀 带宽择优、地区竞技、⚡ 全局自动选择和自定义策略组（含故障转移）都不在里面，手动选择里选不到这些组（sing-box 与 mihomo 生成的配置都是这样）。现在已启用的策略组排在节点前面，顺序为：地区竞技 → 地区哈希 → 地区轮询 → 🚀 带宽择优（打开带宽择优时）→ ⚡ 全局自动选择 → 自定义策略组，后面照旧是全部节点
- 不加入的组：被关闭而没有生成的（如关掉哈希 / 轮询、带宽择优没打开）、没有成员的空组、成员里（含链式代理的前置）会绕回「🖐️ 手动选择」的组（如成员含「🚀 节点选择」或各分流组的自定义组），避免分组成环导致内核无法加载。sing-box 官方内核下地区哈希 / 轮询按原规则并入同地区竞技组；魔改版内核下作为 loadbalance 出现
- 修复：健康检查、定时节点测速、带宽择优测速、「所有节点均测速超时」告警以前用手动选择组的全部成员当节点；现在按核心返回的类型只取其中的节点，策略组的测速结果不计入
- 测试：新增 tests/test_v926.py（mihomo / sing-box 官方 / 魔改版下成员包含这些组且排在节点前、禁用与空组不出现、成环的组不出现、整份配置无环、测速只统计节点），版本断言移入此文件

## v9.2.5 正式版：只转正 v9.2.6 预览的订阅任务冲突修复——「每天更新订阅」与「订阅自动更新」不再撞车，同一时间只更新一次、只重载一次核心，结果与推迟原因显示在面板上
本版只移植这一项修复，不包含 9.2.5 预览版的新功能（板子性能体检、多队列、设备实时流量、故障切换记录、配置快照回滚等）。
两个设置都保留原样（时间、间隔不改，data.json 格式不变）；只改它们的执行方式。
- 修复（sing-box）：「订阅自动更新」（按间隔，由面板下载）与「每天更新订阅」（按时间点）以前是两套互不相干的调度。两者同一轮到期时（默认 04:00 + 24 小时最容易碰上），先由自动更新下载全部订阅并重载一次核心，紧接着定时任务再下载一遍、再重载一次，连接断两次。现在两者合并为同一个订阅任务：同一轮里只下载一次、只核对 / 重载一次配置，事件里显示「定时更新订阅 + 订阅自动更新（合并为一次）」
- 修复：定时任务到点时，30 分钟内刚成功更新过的订阅不再重复拉取（sing-box 看面板缓存的更新时间，mihomo 看内核记录的 updatedAt——mihomo 的「订阅自动更新」由内核按间隔自己做，以前内核几分钟前刚拉过，定时任务照样再拉一遍）。手动「立即执行」/ 订阅页「更新」不受影响，照常拉取
- 修复：定时更新、自动更新与手动更新以前没有共用的锁，可以同时拉同一个订阅、同时重载核心。现在共用一把锁串行执行：手动更新遇到定时 / 自动更新正在进行时等它完成（最多 4 分钟，超时回 409 说明原因）；定时 / 自动更新遇到别的订阅更新正在进行时推迟到下一轮（20 秒后）再试，不再并发、也不丢弃
- 修复（sing-box）：同一个订阅正在被另一次更新下载（编辑订阅、换内核或上一次超时的下载线程还没结束）时，不再起第二个下载线程同时写同一个缓存文件，而是等那一次的结果
- 修复（sing-box）：「订阅自动更新」以前失败只记一条事件，要等满一个间隔（默认 24 小时）才再试，也不像定时任务那样在重新生成配置后恢复各选择组的选择。现在两者行为一致：失败 10 分钟后只重试失败的订阅（最多 3 次），更新后恢复选择组
- 修复：核心正在重启（如「每天重启核心」、看门狗、手动重启）或重载时开始的订阅下载，以前判断「核心不在」只走直连，被墙的机场订阅就会失败。现在先等重启 / 重载完成（最多 150 秒）、控制接口应答后再下载
- 界面：设置 → 定时任务「每天更新订阅」、设置 → 订阅与分组「订阅自动更新间隔」下方说明两者的关系，并显示各自上次运行时间、结果（✓ / ✗ 和消息、是否与另一个合并执行）、被推迟的原因与时间、正在进行的订阅更新、失败重试的时间。mihomo 下说明自动更新由内核负责。记录保存在 sub_sched.json，面板重启后仍显示
- 接口：/api/state 新增 sub_sched；/api/schedule/run 的 sub_update 在另一次订阅更新 4 分钟内没结束时返回 409
- 测试：新增 tests/test_v925.py（同一轮两者到期只下载 / 重载一次、刚更新过的订阅不重复拉取、只拉过期的订阅、自动更新恢复选择组、失败只重试失败的订阅、手动更新进行中时推迟且不丢弃、手动更新与定时任务串行、核心重启中先等再下载、同一订阅并发只下载一次、mihomo updatedAt 解析与去重、旧设置不变、坏记录文件、前端），版本断言移入此文件

## v9.2.4 正式版：切换不断连、直连不进内核（入口旁路）、链式代理 HTTP / HTTPS 出口、主备故障转移、订阅分享、界面多语言、Debian / Ubuntu 安装（实验性）、容器内系统优化、在线更新改用 SHA256SUMS 校验 + 深度审查修复（汇总 9.2.0–9.2.4 预览版，与 v9.2.4 预览版相同）
新开关全部默认关闭或只在用到时生效：不打开、不使用时生成的 mihomo / sing-box 配置和 nftables 规则与 9.1.17 相同。
- 切换不断连（规则 → 规则集订阅，默认关）：每个规则集可切「原目标 / 直连 / 拒绝」，只改写开关规则集文件，配置不变、内核不重启，已建立的连接不断；没打开时照旧重新生成配置，提示里写明是热切换、已重载还是已重启
- 直连不进内核 / 入口旁路（设置 → 网络，默认关，仅 TProxy）：大陆 IP（仅 Fake-IP 下）、节点服务器 IP、自定义 IP-CIDR → DIRECT 网段在 nftables 入口直接放行；状态按 nftables 里真实的规则和集合条数显示（大陆 IP / 节点 / 自定义分别计数），没生效时写明原因，打开 / 修改后立即重载、内核不重启；同一卡片可开「关闭连接时清理连接跟踪」（需要 conntrack）
- 链式代理：原「SOCKS5 落地」扩展为 SOCKS5 / HTTP / HTTPS 出口（HTTPS 可填 SNI、跳过证书校验），前置可选节点、地区竞技组、全局自动或自定义策略组，保存时拒绝环路
- 主备故障转移（策略组「故障转移」→「主备优先」）：成员顺序即优先级，主用恢复自动切回；sing-box 下由面板探活切换 selector，不重启内核；新接口 /api/failover
- 订阅分享（订阅页底部）：选节点生成 /share/<令牌> 链接，默认 base64，Clash / mihomo / Stash 客户端或 ?format=clash 返回 Clash 配置；二维码在浏览器本地生成，可停用、换链接、编辑、删除，默认只允许局域网访问
- 界面多语言（设置 → 外观）：简体中文 / 繁體中文 / English（English 覆盖主要界面，其余保持简体）
- Debian / Ubuntu（systemd）安装（实验性，尚未在真机上充分测试）：install.sh 用 apt 装依赖、服务交给 systemd，启停 / 看门狗 / 在线更新照常可用；系统防火墙需自行放行，「系统优化」只支持 Alpine；Alpine、离线包和 Docker 不变
- 系统优化在 PVE LXC / Docker 容器里能开的都开：RPS 对容器 veth 网卡生效、调频文件可写时开 CPU 性能模式、有 CAP_SYS_TIME 时装 chrony；开不了的显示「由宿主机控制」并给出宿主机命令、当前调频和时钟偏差，不再一律「不支持」
- 在线更新：GitHub API 限流 / 连不上时写明真实原因（限流及恢复时间、代理 / 直连各自的错误、分支不存在），改用发布分支里的 SHA256SUMS 校验（publish.sh 发布时生成），校验通过才走加速镜像，都拿不到时「未校验」只从 GitHub 直接下载；下载中途断开或超过上限时报「下载不完整」并换线路，不再装上半截文件；install.sh 同样用 SHA256SUMS 校验，从预览分支安装时自动设为预览通道；修复 PANEL_RAW 结尾斜杠 / 已是 -preview / 带加速前缀的处理，检查更新不再改写全局通道
- 修复：订阅分享的 Clash 配置在节点重名（或节点与标题、DIRECT 等内置名字同名）时客户端报 duplicate name 整份加载失败，现在自动改名为「名字 2」…；vmess 分享保留「跳过证书校验」；sing-box JSON 订阅节点无法转换，不再列为可分享
- 修复：切到 mihomo Smart（或内核更新时给没在用的内核生成校验配置）时 TUN 协议栈按错的内核检测 gVisor，现在按目标内核各自检测
- 优化：分享列表一次请求只读一遍订阅；节点筛选 / 排除正则缓存最多 512 条；读文件后立即关闭，单测无资源警告；build.py 检查模块间重名顶层名字
- 正式版说明：从 9.1.17 正式版在线更新或重新执行一键安装即可升级，订阅和设置保留

## v9.2.4 预览版：深度审查修复——切到 Smart 内核时 TUN 协议栈按错的内核判断、在线更新可能装上半截文件、订阅分享的 vmess 丢「跳过证书校验」和 sing-box 订阅节点导致 Clash 配置加载失败；减少重复读取与资源泄漏
- 修复：mihomo / Smart 的 TUN 协议栈（mixed / gvisor 在内核没编译 gVisor 时自动改 system）以前按「data.json 里当前的内核」检测 gVisor，而不是这次要生成配置的内核：从 mihomo 切到 Smart（或从 sing-box 切过来）、以及内核更新时给没在用的内核生成校验配置，都拿另一个程序的检测结果决定协议栈，两个程序一个有 gVisor 一个没有时 TUN 会起不来或被无谓改成 system。现在按目标内核（mihomo / mihomo-smart）各自检测；生成配置也少读一次整份 data.json
- 修复：面板在线更新下载文件时，连接中途断开（没收满 Content-Length）或文件超过 4 MB 上限，以前都静默返回前半截。有校验值时会校验失败，但「未校验」更新（GitHub API 和 SHA256SUMS 都拿不到）时半截的 tproxy.sh、init.d 脚本、图标等照样被装上。现在这两种情况都报「下载不完整」/「超过上限」并换下一条线路，全部失败就不更新；commits.atom、SHA256SUMS 的读取同样处理
- 修复：订阅分享导出 vmess 链接时漏写「跳过证书校验」（vless / trojan / hysteria2 等本来就带），自签证书的 vmess 节点分享后客户端连不上；现在写 allowInsecure，再导入（含本面板）时保留。没勾这项时生成的链接与以前完全相同
- 修复：sing-box JSON 订阅里的节点只保存了原样的 sing-box 出站，没有 server / port，类型也是 sing-box 的名字（shadowsocks、socks…），以前照样出现在订阅分享的可选节点里：选了以后 base64 分享里没有它，Clash 配置里写成 type: shadowsocks，客户端报 unsupport proxy type 整份配置加载失败。这类节点无法转换成分享格式，现在不再列为可选（已选的不再写进分享内容）
- 优化：订阅分享列表（/api/share）以前每个分享都把全部订阅的节点读一遍、每个引用再线性查找一遍，分享多、订阅节点多时打开订阅页明显变慢；现在一次请求只读一遍订阅、按名字建索引查找（同名节点仍取第一个，结果与以前相同）
- 优化：节点筛选 / 排除正则的编译缓存以前只增不减（排除名单里拼着用户删掉的节点名，每删一次节点就多一条），常驻进程内存会慢慢涨；现在最多缓存 512 条，超出后清空重建，并修好清空时可能的并发读取问题
- 资源：读 /proc/cpuinfo（选 x86 内核版本）、/proc/sys/net/ipv4/ip_forward（诊断页）以及 tools/build.py、tools/corecheck.py 里的文件改为用完立即关闭；单测里的未关闭文件、未关闭的测试 HTTP 服务监听 socket 一并修掉，全部单测在 -W always::ResourceWarning 下不再有资源警告
- 测试：tests/test_restore.py 的版本备份恢复用例偶发 409「面板正在更新」（接口先发响应、随后才清忙标志，上一个用例紧接着发下一个请求时撞上），每个用例开始前等忙标志清掉
- 已核实不需要再改的旧问题：链式代理前置组含自身已在保存时拒绝；广告拦截 $important 已不被其他列表的 @@ 例外压住
- 测试：新增 tests/test_v924.py（Smart / mihomo 目标内核分别检测 gVisor 且不读 data.json、截断 / 超限 / 完整下载、vmess 跳过证书校验往返、sing-box JSON 节点不列出、分享列表订阅只读一遍且同名取第一个、正则缓存上限、build 工具无 ResourceWarning、源码里没有 open().read() 写法），版本断言移到 9.2.4

## v9.2.3 预览版：修复订阅分享的 Clash 配置在节点重名时整份加载失败
- 修复：订阅分享（/share/<令牌>）给 Clash / mihomo / Stash 客户端返回的 Clash 配置里，选了两个同名节点（例如两个订阅里都有「香港 01」，或手动节点与订阅节点同名）、或节点与分享标题同名时，节点名 / 选择组名重复，客户端更新订阅直接报 duplicate name、一个节点都用不了。现在重名的节点依次改名为「名字 2」「名字 3」…，选择组名同样避开节点名和 DIRECT / REJECT 等内置名字；不重名时生成的内容与以前完全相同，base64 分享链接不受影响
- 测试：新增 tests/test_v923.py（两个订阅同名节点、节点与标题同名、节点名为 DIRECT、改名后与已有名字再次冲突，均按 mihomo 规则检查名字唯一、选择组成员与节点一一对应）

## v9.2.2 预览版：修复预览通道在线更新在 GitHub API 限流 / 连不上时一律提示「预览通道暂时没有可用版本」；API 不可用时改用 SHA256SUMS 校验
- 修复：面板「设置 → 备份与更新 → 面板更新」选了预览版通道后，检查 / 更新提示「预览通道暂时没有可用版本（或 GitHub API 受限），可切回正式版」而无法更新，预览分支其实是好的。原因：预览通道必须先经 GitHub API 取到分支最新提交和文件校验值，API 一失败就直接拒绝，且不说是哪种失败。未登录的 GitHub API 每个出口 IP 每小时只有 60 次，家宽 CGNAT、机场共享出口、PVE 宿主机和多台容器共用出口时很容易被别人用完（顶栏打开页面时的自动检查、内核版本检查也在消耗同一额度）；国内直连 api.github.com 也常常超时。正式版通道同样的情况会退回不校验下载，所以只有预览版出问题
- 现在出错时写明真实原因：GitHub API 限流（按 GitHub 返回的 x-ratelimit-reset 算出约几分钟后恢复，未填 Token 时提示可填 GitHub Token）、代理 / 直连两条线路各自的网络错误（核心没运行时注明「核心未运行，直连」）、分支不存在（404）、更新地址 PANEL_RAW 不是 raw.githubusercontent.com 地址；GitHub 用 429 或不带原因短语的 403 表示限流时也能认出
- 新增不用 API 的校验来源：从 github.com/<仓库>/commits/<分支>.atom 取分支最新提交号（不占 API 额度），再取同一提交里的 SHA256SUMS，逐个文件按 SHA-256 校验；atom 也取不到时取分支当前的 SHA256SUMS（发布中途文件被换掉会校验失败，不会装上混合版本）。提交号和 SHA256SUMS 只从 GitHub 直接取（经代理再直连），校验通过的文件才允许走「GitHub 加速」镜像，镜像返回的内容不一致时自动改从 GitHub 下载
- 连 SHA256SUMS 也拿不到时（例如 9.2.2 之前发布的分支没有这个文件），预览版和正式版一样「未校验」更新：只从 GitHub 直接下载、不走加速镜像，检查结果和更新结果里标明「未校验」及原因，不再直接拒绝；部署清单 update-files.txt 照样读取（路径安全检查不变），读不到时用内置列表
- tools/publish.sh 发布时在公开仓库分支里生成 SHA256SUMS（全部文件，预览版按改过版本号后的 server.py 计算），并检查部署清单里的每个文件都在其中；install.sh 在 GitHub API 不可用时同样改用 SHA256SUMS 校验下载的文件，从预览分支安装（PANEL_BRANCH=xxx-preview）时自动把面板更新通道设为预览版（其余配置不动；升级安装本来就保留 /etc/mihomo-panel 下的订阅和设置）
- 预览通道其他问题：PANEL_RAW 结尾带斜杠、本身已是 -preview 分支（以前会拼成 shunt-preview-preview）、带加速前缀（https://ghfast.top/https://raw.githubusercontent.com/…）时都能正确处理，自定义分支名（如 shunt-singbox → shunt-singbox-preview）照旧；检查更新不再修改全局通道变量（以前出错后会一直停在预览、并发检查会互相影响）；切换通道时清掉顶栏缓存的「有更新」状态；GitHub API 返回的文件树按哈希缓存，检查后紧接着更新少用一次 API 额度
- 9.2.1 及更早的面板卡在这个提示时，用预览分支的一键安装命令覆盖安装一次即可（见 README「一键安装」），之后在线更新正常
- 测试：新增 tests/test_v922.py（模拟 GitHub：API 正常 / 限流 / 网络不通、atom + SHA256SUMS 校验通过 / 不一致 / 镜像篡改后改从 GitHub 下载 / 分支 SHA256SUMS、未校验下载不走镜像、分支 404、非 GitHub 地址、各种提示文字、代理 / 直连线路标注、429、通道全局变量不被修改、publish.sh --dry-run 生成的 SHA256SUMS 能通过 sha256sum -c 且覆盖部署清单、install.sh 与前端源码检查）

## v9.2.1 预览版：系统优化在 PVE LXC / Docker 容器里能开的都开、开不了的给出宿主机命令；修复入口旁路打开后状态不准
- 修复：多核网络分流（RPS）在 LXC 容器里显示「不支持：未找到物理网卡」。以前只认有 device 链接的物理网卡，容器里的网卡是 veth，一律判为没有网卡；其实容器自己网络命名空间里的 veth 也能做 RPS（收包软中断分摊到多核）。现在没有物理网卡时改为选真正承载流量的以太网卡（默认路由网卡 + 其余 UP 的以太网卡），排除 lo / docker / 网桥 / TUN / WireGuard 等虚拟网卡，逐个队列试写（原值写回）能写就开启；RFS 全局流表（net.core.rps_sock_flow_entries）在容器里只读时只跳过它，RPS 照常生效（以前所有 sysctl 只读时整项被判为不可用）。掩码按本容器可用的 CPU（cpuset）计算，超过 32 核按内核要求逗号分组；开机脚本按网卡名重新写入（容器重启时 veth 重建）。真的写不进去（非特权容器 / /sys 只读挂载 / Docker 没加 --privileged）时写明原因，并给出在 PVE 宿主机上对网桥 / 物理网卡开启 RPS 的命令（含开机自动执行）。有物理网卡的裸机 / 虚拟机行为不变
- 修复：CPU 性能模式在容器里一律显示「不支持：CPU 调频由宿主机控制」。现在调频文件存在且可写（特权容器挂了可写的 /sys）就能直接开启；写不进去时显示「由宿主机控制」（不再当成错误），只读显示当前调频模式和频率，并给出宿主机上的一行命令和开机保持的写法
- 修复：时间同步在容器里一律显示「不支持」。现在按 CAP_SYS_TIME 判断：容器有这项能力（LXC 保留 sys_time / Docker --cap-add SYS_TIME）时照常安装并启动 chrony；没有时改为测量本机时钟和标准时间的偏差（NTP：ntp.aliyun.com / time.cloudflare.com，连不上时用明文 HTTP 的 Date 头），显示「时钟偏差 X ms（正常 / 偏差偏大 / 偏差过大：TLS 握手会失败）」，并给出宿主机上安装 chrony 的命令。测量在后台进行、结果缓存 10 分钟，打开设置页不会被卡住
- 其余系统优化项同样处理：网络缓冲区 / TCP 优化 / 连接跟踪表 / 文件句柄 / BBR 在容器里因全局参数只读、模块没加载或句柄硬上限太低而开不了（或只开了一部分）时，标为「由宿主机控制」，附可复制的宿主机命令（只含容器里改不了的那几个参数：sysctl.d 文件、modprobe + modules-load.d、PVE 的 lxc.prlimit.nofile / Docker 的 --ulimit）；真正不支持的才显示「不支持」。系统优化卡片标出 LXC 容器是否为非特权容器。裸机 Alpine 的判断和写入不变
- 修复：直连不进内核（入口旁路）打开后状态不准。以前「生效中 / 未生效」只看开关和代理方式：TUN / 关闭模式下只显示「未生效」不说原因；规则没有重载、规则表不存在、集合为空、核心已停止时反而显示「生效中」；面板重启后集合条数显示成 0。现在状态按 nftables 里真实挂着的规则判断（prerouting 链里有没有入口旁路规则、entry_direct / entry_direct6 各有多少元素），并分别显示大陆 IP / 节点 / 自定义三个集合的条数（大陆 IP 因 DNS 不是 Fake-IP 没加入时单独注明，不再让整项看起来没生效；节点地址解析不出来时说明）；没生效时写明原因和办法（改为 TProxy、启动核心、改 Fake-IP、点「重新生成集合」、容器缺 CAP_NET_ADMIN、没有 nft 命令）。打开 / 修改 / 重新生成时由面板进程直接算好透明代理参数交给 tproxy.sh，立即原子替换 nft 表，内核不重启、已有连接不断。集合条数记在 entry-bypass.nft 文件头里，面板重启后照常显示
- 测试：新增 tests/test_v921.py（模拟 /sys、/proc：LXC veth / 非特权只读 / Docker / 裸机物理网卡的 RPS，CPU 掩码，调频可写 / 只读 / 不可见，CAP_SYS_TIME 解析，本地 SNTP 服务器测偏差，偏差缓存，容器里只读 sysctl 的宿主机命令，入口旁路的 nft 状态解析、各种未生效原因、集合条数跨重启保留、立即重载）和前端源码检查

## v9.2.0 预览版：切换不断连、直连不进内核（入口旁路）、链式代理 HTTP / HTTPS 出口、sing-box 主备故障转移、订阅分享、界面多语言、Debian / Ubuntu 安装
新功能全部默认关闭或只在用到时生效：不打开、不使用时生成的 mihomo / sing-box 配置和 nftables 规则与 9.1.17 相同。
- 切换不断连（规则页「规则集订阅」，默认关）：打开后每个规则集多一组「原目标 / 直连 / 拒绝」切换。切换只改写两份很小的开关规则集文件（mihomo：文件型 rule-provider + PUT /providers/rules 重新读取；sing-box：本地 source 规则集，内核监视文件自动重新加载），配置文件一个字节都不变、内核不重启：下载、视频、SSH 等已建立的连接不断，新连接 1 秒内按新线路走。没打开时切换也能用，但会重新生成配置（mihomo 热重载，sing-box 重启、连接会断）；提示里写明这次是「热切换」「已重载」还是「已重启」。核心没运行、或刚打开开关还没重载成功时自动退回重新生成。DNS 行为不随切换改变（规则集目标本来就不决定 DNS）
- 直连不进内核 / 入口旁路（设置 → 网络，默认关，只在 TProxy 模式生效）：目标落在「直连集合」里的连接在 nftables 入口直接放行、不进内核。集合 = 中国大陆 IP（只在 DNS 为 Fake-IP 时加入：代理域名拿到的是占位地址、一定进内核，DNS 与连接不会分家；redir-host 下自动不加入并提示）+ 订阅 / 手动节点的服务器 IP + 自定义规则里 IP-CIDR → DIRECT 的网段，并扣掉自定义规则里指向代理 / 拒绝的 IP-CIDR 与内网 / Fake-IP 段。大陆 IP 列表优先用本机 sing-box 反编译 geoip-cn.srs，没有时从 MetaCubeX meta-rules-dat 下载（走 GitHub 加速设置），缓存 7 天；核心启动路径上只用缓存不等网络。边界：远程 IP 规则集的内容面板看不到，指向代理的 IP 规则集与大陆段重叠的部分不会扣掉；Fake-IP 过滤名单里要走代理的域名若解析到大陆 IP 会被入口直连；放行的连接不出现在「连接」页和流量统计。TUN 模式下由内核 auto-route 接管，不生效（面板提示）
- 关闭连接时清理连接跟踪（同一张卡片，默认关）：在「连接」页关闭一条连接或全部关闭时，按五元组用 conntrack 删掉系统里的跟踪记录，卡住的 UDP 长连接重新按当前规则判定；需要 conntrack 命令（Alpine：apk add conntrack-tools，没装时面板提示）
- 链式代理：原「SOCKS5 落地」扩展为 SOCKS5 / HTTP / HTTPS 三种出口（可粘贴 socks5:// http:// https:// 链接或 地址:端口:用户:密码，HTTPS 可填 SNI、跳过证书校验），前置可选节点、地区竞技组、全局自动，现在也能选自定义策略组（成员里含链式代理的组不列出，保存时也拒绝环路）。mihomo 用 dialer-proxy、sing-box 用 detour；建好后是普通节点，可加进自定义策略组；「检测」照旧看出口 IP、归属和延迟。socks5 出口的数据和生成的配置与以前完全相同
- 主备故障转移（策略组编辑「故障转移」类型下的「主备优先」，新建时默认勾上）：成员顺序就是优先级，主用不通才切备用、主用恢复再切回。mihomo 本来就是 fallback 组，配置不变；sing-box 没有故障转移出站，以前一律降级成自动测速，勾了「主备优先」的组改为 selector（默认选第一个），由面板按组的测速间隔经 clash_api 依次探测成员、切到第一个通的（不重启内核、不打断已有连接）；没勾的旧组行为不变。新接口 GET / POST /api/failover 查看 / 立即检查
- 订阅分享（订阅页底部，可展开 / 收起）：选节点（手动节点或订阅里的节点，按名字引用，订阅更新后自动跟上）、填标题和可选的访问域名 / IP、http / https 前缀，生成 /share/<32 位随机令牌> 链接：默认返回 base64 分享链接（ss / vmess / vless 含 REALITY / trojan / hysteria2 含端口跳跃 / hysteria / tuic / anytls / socks），Clash / mihomo / Stash 客户端或 ?format=clash 返回 Clash 配置。每个分享可复制、显示二维码（浏览器本地生成，不连任何外部服务）、启用 / 停用、换新链接（旧链接立即失效）、编辑、删除。链接凭令牌访问，不需要面板密码、不检查 Host 白名单；和面板一样默认只允许局域网访问
- 界面多语言（设置 → 外观 → 界面语言）：简体中文 / 繁體中文 / English，按浏览器保存。English 覆盖导航、顶栏、常用按钮和各页面的主要标题与选项，没有翻译到的文字（含后端返回的提示）保持简体；繁體按台湾用词（設定、網路、預設…）+ 逐字简→繁转换，覆盖全部界面文字
- Debian / Ubuntu（systemd）安装（实验性，尚未在真机上充分测试）：install.sh 识别系统，Debian / Ubuntu 用 apt 装依赖（含 conntrack），服务交给 systemd（shunt.service 面板、shunt-core.service 核心，启动前生成配置、起来后挂透明代理规则、停止前先撤规则，与 Alpine 的 init.d 同一套流程），并装 rc-service / rc-update 兼容层，面板里的启动 / 停止 / 重启、看门狗、在线更新照常可用。内核模块写进 /etc/modules-load.d/shunt.conf；系统防火墙（ufw / firewalld）需要自己放行。「系统优化」只支持 Alpine，在 Debian / Ubuntu 上提示不改动。Alpine 和 Docker 的安装流程不变
- 测试：新增 tests/test_v920.py（链式代理、故障转移、切换不断连、入口旁路 / conntrack、订阅分享链接往返与令牌接口、二维码、多语言、systemd 安装），tools/corecheck.py 增加链式代理（socks5 / http / https，前置节点 / 组）、主备故障转移、切换不断连（开 / 关）四个场景，用真实 mihomo / sing-box 校验；tools/build.py 生成 server.py 时检查各模块有没有新的重名顶层名字（server.py 把所有模块的名字摊平到一个命名空间，重名会互相覆盖：开发中 entry.py 的 DEFAULT 盖掉过 base.DEFAULT，selftest 报错），tests/test_build_names.py 回归
- 没做：Android / macOS / Windows 客户端、OpenWrt LuCI 页面

## v9.1.17 正式版：其余页面延伸「科技控制台」+ 前端修复（只改前端，接口和后端行为不变；与 v9.1.17 预览版相同）
- 修复：地址栏改 hash / 打开书签切到订阅、规则、连接、日志、节点页时页面往下跳、顶部被顶栏挡住（元素 id 与页面地址同名）
- 修复：连接时长超过 1 小时显示成「1500m」；连接 / 规则搜索会匹配字段名（搜「upload」「proxy」命中全部）；勾选「暂停」后搜索无效
- 修复：订阅过期不到 24 小时显示「剩 0 天」；统计「近 30 天」会混进 30 天以前的数据、柱子不按日期排
- 连接页：汇总条（连接 / 设备 / 合计速率 / TCP·UDP）、表头点击排序、TCP / UDP 标签、有流量的速率高亮、数字右对齐
- 统计页：今日 / 本月合计带上下行占比、近 30 天日均与峰值日；每日流量图加刻度网格、日均线、悬停读数；明细加占比条
- 测速页：最近 12 次趋势线与 最低 / 平均 / 最高，记录表下载比例条；日志页显示各级别行数；规则页显示条数与匹配数
- 订阅流量显示已用百分比；WARP 优选结果按好坏着色；空状态说明原因；补充 aria-label 与图表文字摘要，深浅色主题通用

## v9.1.17 预览版：其余页面延伸「科技控制台」+ 前端修复（只改前端，接口和后端行为不变）
- 修复：在地址栏改 hash、打开书签链接切到 #subs / #rules / #conns / #logs / #groups 时页面往下跳 270–310px、顶部卡片被顶栏挡住。原因：订阅表、规则表、连接表、日志文件、节点分组的元素 id 与页面地址同名，浏览器按锚点滚动到那个元素。现在这些元素改名（sub-list / rule-list / conn-list / log-file / node-groups），并加测试保证任何元素 id 都不与页面地址重名
- 修复：连接页时长超过 1 小时显示成「90m」「1500m」，现在显示 12m 05s、3h 12m、2d 4h，悬停可看开始时间
- 修复：连接页、规则页搜索拿整条数据的 JSON 去匹配，搜「upload」「metadata」「proxy」「payload」等字段名会命中全部条目；现在只匹配看得到的值（主机、IP、端口、设备名、网络、规则、链路 / 类型、内容、策略）
- 修复：连接页勾选「暂停」后搜索不起作用（表格只在下一次拉取时重画），没暂停时也要等最多 2 秒；现在输入即刷新
- 修复：订阅过期不到 24 小时显示红色「剩 0 天」而不是「已过期」（Math.ceil 得到 -0）；今天内到期显示「今天到期」
- 修复：统计页「近 30 天」直接取记录的最后 30 条按序号排开：路由器关机过的日子不占位、还会混进 30 天以前的数据；现在按日历取最近 30 天，没记录的日子留空
- 连接页：顶部汇总条（活动连接、设备、↓ / ↑ 合计速率、TCP / UDP）；表头可点击排序（主机、设备、网络、规则、链路、速度、下载、时长，键盘可用，aria-sort 标明方向），默认最新连接在前；网络显示为 TCP / UDP 标签；有流量的速率高亮；数字右对齐等宽；没有连接 / 没有匹配分别给出说明；超过 300 条时提示只显示前 300 条
- 统计页：概要改为 今日合计 / 本月合计（带上下行占比条和 ↑ / ↓ 明细）、近 30 天日均（只算有记录的天）、峰值日（及是日均的几倍）；每日流量图加 1 / 2 / 5 取整的纵轴刻度与网格、虚线日均线、「今天」标记，悬停 / 点按显示当天下载 / 上传 / 合计；明细表加「占比」列和比例条（按本表各行合计，两表各自合计 100%），数字右对齐；手机上明细只留合计和占比
- 测速页：两张卡片下方加最近 12 次成功测速的趋势线和 最低 / 平均 / 最高；测速记录的下载列加比例条，延迟按快慢着色，数字右对齐
- 日志页：工具栏下方显示缓冲区里 错误 / 警告 / 信息 / 调试 的行数（合并的重复行按次数计），关键字过滤时显示匹配行数
- 规则页：「当前生效规则」标题旁显示共 N 条 / 匹配 M 条，超过 500 条提示只显示前 500 条；空列表说明原因
- 订阅页：流量列加已用百分比；WARP 优选结果的延迟、丢包按好坏着色并右对齐，没有结果时给出说明
- 无障碍：搜索框、日志级别、端点数输入框加 aria-label，操作列加屏幕阅读器可读的表头，统计图表加文字摘要；新样式只用主题变量，深色 / 浅色 / 玻璃 / 彩色主题通用，不使用 backdrop-filter

## v9.1.16 正式版：修复手机上设置页溢出成两倍宽 + 「科技控制台」外观（只改前端，接口和后端行为不变；与 v9.1.16 预览版相同）
- 修复：设置页在内容区宽 721–940px 时整页变成两倍宽、被浏览器缩小（手机 Chrome「桌面版网站」最明显：顶栏只占半屏、右栏被切掉、字很小）；现在由设置页内容区自身宽度决定是否分两栏
- 防溢出兜底：主内容区横向裁切、长串可断行；顶栏在中等宽度下搜索框 / 启停按钮只留图标；手机处于「桌面版网站」模式时页面顶部给一次可关闭的提示
- 手机设置页：说明文字不再被挤成一字一列，放不下的控件换到下一行；字号放大
- 默认深色改为近黑海军蓝底 + 淡点阵与微弱光晕，卡片 1px 渐变描边，青—蓝—紫强调渐变；默认浅色同步调整
- 概览：渐变发光流量曲线（最新点脉冲、起步只铺开已有时长）、速率大数字；「当前出口」延迟环（负载均衡显示 LB、Smart 显示 AI）+ 「局域网设备 → 分流组 → 节点 → 出口」链路图；活动连接、今日拦截加环形指示
- 节点延迟改为 4 格信号；设置页卡片加分组图标、分组列表样式；表格表头吸顶；日志页深色终端样式；拓扑在用连线青色流光；行内删除等小按钮改为红色描边
- 动效在系统开启「减少动态效果」时全部关闭；玻璃 / 彩色主题、背景图、经典布局照常可用

## v9.1.16 预览版：修复手机上设置页溢出成两倍宽 + 「科技控制台」外观（只改前端，接口和后端行为不变）
- 修复：设置页在内容区宽 721–940px 时整页变成两倍宽、被浏览器缩小（手机 Chrome 开了「桌面版网站」按 980px 排版时最明显：顶栏只占半屏、设置分两栏且右栏「绕过设备 / 设备备注 / 订阅与分组 / 网络诊断」被切掉、字很小；平板和宽屏侧边栏占去 232px 后的 1024–1215px 也会出现）。原因：设置页用 CSS 多栏 columns:2 460px，内容区不到 936px 时只排得下 1 栏，但视口 ≥721px 时又对「绕过设备」卡片强制 break-before:column，浏览器只好在右侧再生出一整栏、溢出视口。现在由设置页内容区自身宽度（容器查询）决定：≥940px 才分两栏并换栏，否则单栏
- 防溢出兜底：主内容区横向裁切、长串（MAC / IPv6 / 无空格的主机名）可断行；顶栏在 721–1180px 搜索框只留图标、≤900px 启停按钮只留图标（以前 980px 下顶栏右侧按钮伸出视口）；手机浏览器处于「桌面版网站」模式时，页面顶部给一次可关闭的提示
- 手机设置页：说明文字至少留 180px，放不下的分段按钮 / 下拉 / 输入框换到下一行靠右，不再把说明挤成一字一列；字号放大到 15 / 13px；单栏时最宽 900px
- 默认深色改为近黑海军蓝底 + 淡点阵与微弱青紫光晕（一个固定的纯 CSS 层，不模糊）；卡片 1px 渐变描边，悬停 / 聚焦时轻微内发光；青—蓝—紫强调渐变只用在 logo、当前导航、主按钮、开关、图表描边和环形指示；运行状态点带光晕；默认浅色同步调整（白卡片、细描边、同一套强调色）
- 概览：实时流量改为渐变发光曲线 + 渐隐填充 + 网格，最新点有脉冲光点；刚打开页面时横轴只铺开已有的时长（至少 10 秒），曲线从左边开始长，满 5 分钟后滚动；上传 / 下载速率放大为主数字，单位小号显示，数值变化时补间
- 概览「当前出口」：出口延迟环（越快越满、按延迟着色；负载均衡显示 LB、Smart 智能竞技显示 AI）+ 「局域网设备 → 分流组 → 节点 → 出口」链路图，有连接时一道光沿链路流过；「活动连接」「今日拦截广告」加环形指示（连接数相对近期峰值、拦截占全部请求的比例）；地区延迟热力格在深色下带微光
- 节点卡片 / 列表的延迟色条改为 4 格信号（<150 ms 满格、<300 三格、<800 两格，超时打叉）；选中节点发光描边
- 卡片标题前加一道强调渐变短竖线；设置页每张卡片标题前加分组图标，选项行按系统设置的分组列表样式排版
- 连接 / 统计表格：表头在表格滚动区内吸顶，行悬停高亮；日志页改为深色终端样式（等宽字体、级别着色、行悬停）；拓扑页正在使用的连线改为青色霓虹流光；行内「删除」等小按钮改为红色描边、悬停才填充
- 切页淡入上滑、数字补间、链路流光、脉冲光点在系统开启「减少动态效果」时全部关闭；新增样式不使用 backdrop-filter，玻璃 / 彩色主题和背景图照常可用，经典布局同样适用

## v9.1.15 正式版：界面现代化「安静控制台」（只改前端，接口和后端行为不变；与 v9.1.15 预览版相同）
- 默认外观改为实色卡片 + 1px 边框 + 轻阴影，去掉背景光斑；原毛玻璃外观保留为「玻璃深色 / 玻璃浅色」主题，彩色主题照旧，设了背景图时卡片自动半透明
- 圆角、间距、字号统一为 CSS 变量；英文和数字用内嵌的 Inter 子集字体（打包在 index.html 里，离线可用，不增加部署文件）
- 宽屏改为固定左侧边栏（代理 / 分流 / 监控 / 系统 分组，含概览），手机底部新增常用页面栏；经典布局不变
- 顶栏精简为核心状态、启停 / 重启、页名、搜索、主题和「有更新」提示；速率、累计流量、内存、广告拦截、版本号移到概览
- 新增命令面板（Ctrl+K / ⌘K，或按 /）：跳转页面、搜索并切换节点、切换策略组、重载配置、启停核心、切换模式 / 深浅色
- 概览重排：近 5 分钟实时流量图、「当前出口」卡片、「地区延迟」热力格、系统信息条
- 节点页卡片 / 紧凑列表两种显示、延迟色条、大组按地区分段；拓扑连线流动光点（尊重「减少动态效果」）；深色下网站图标垫浅色底
- 提示条右下角叠放并按结果着色，顶部细进度条、按钮转圈、骨架屏和空状态引导

## v9.1.15 预览版：界面现代化「安静控制台」（只改前端，接口和后端行为不变）
- 默认外观改为实色卡片 + 1px 边框 + 轻阴影，去掉背景彩色光斑，卡片不再做毛玻璃（只有顶栏、弹层模糊）；原来的毛玻璃外观保留为「玻璃深色 / 玻璃浅色」主题，彩色主题照旧；设了背景图时卡片自动恢复半透明 + 模糊
- 圆角统一为 3 档（6 / 8 / 12px），间距、字号改为 CSS 变量；英文和数字用内嵌的 Inter 子集（woff2 约 17 KB，直接打包在 index.html 里，离线可用，不增加部署文件），中文仍是系统字体
- 宽屏（≥1024px）的抽屉布局改为固定左侧边栏，页面按「代理 / 分流 / 监控 / 系统」分组，概览也列在里面；手机底部新增常用页面栏（概览、节点、策略组、连接、更多）；经典布局不变
- 顶栏精简：只留核心状态、启停 / 重启、当前页名、搜索、主题；上传 / 下载速率、累计流量、内存、广告拦截、版本号移到概览；面板或内核有更新时顶栏显示「有更新」按钮
- 命令面板（Ctrl+K / ⌘K，或按 /）：跳转页面、搜索节点并切换、切换策略组选中、重载配置、启停核心、切换模式 / 深浅色等，键盘上下选择、回车执行；结果按「主出口 / 页面 / 操作 / 节点 / 策略组」分组显示，「🚀 节点选择」的选项排在最前
- 概览重排：最上面是近 5 分钟实时流量面积图（浏览器本地缓存每秒数据）和「当前出口」卡片（出口节点、延迟、链路、出口 IP、带宽择优结果）；新增「地区延迟」热力格（各地区竞技组成员延迟，点一行跳到该地区节点）；统计卡改为一张系统信息条
- 节点页：卡片 / 紧凑列表两种显示（按设备记住）；每个节点加延迟色条；成员 ≥10 个节点的组按地区分段；没有节点时显示「添加订阅」按钮
- 深色主题下网站延迟卡片的图标垫浅色底（GitHub 等深色图标以前几乎看不见）
- 拓扑页：有连接的连线上显示流动光点，当前链路的箭头在有流量时流动；系统开启「减少动态效果」时不动
- 提示条改到右下角叠放（手机在底部栏上方），按成功 / 失败加色条，进行中的提示带转圈；写操作和测速超过 0.35 秒时顶部显示细进度条，测速等按钮显示转圈；节点、拓扑、节点选择首次加载显示骨架屏；订阅列表为空时显示「添加订阅」引导

## v9.1.13 正式版：带宽择优、真实路由验证、面板账号登录、WARP、负载均衡不断连（汇总 9.1.2–9.1.13 预览版）
- 🚀 带宽择优（默认关闭）：另起测试实例定期实测各节点下载带宽，按延迟修正后的带宽打分，自动选中最佳节点；节点页顶部带宽卡片可立即测试、查看前几名、指定参与的节点；节点名与内核一致，指定节点全部测到，测速地址限流（429）时本轮提前结束
- 真实路由验证：规则测试里对目标真实发一次请求，对照代理与直连的耗时和 HTTP 状态，显示命中规则、策略链、出口节点、出口 IP 与 DNS 解析
- 面板账号登录：订阅页可用 Xboard / V2Board 账号登录直接拉订阅，更新时用保存的 token 刷新地址，登录过期保留旧节点并提示（不存密码）
- WARP 标签页：一键注册免费 Cloudflare WARP 或导入 WireGuard 配置、本地优选端点 IP，WARP 节点可进节点选择 / 手动选择 / 各分流组；SOCKS5 落地默认以 WARP 为前置
- TUN / QUIC：TUN MTU 可设（默认 9000）；QUIC 屏蔽默认开启，只拦走代理的 UDP 443（带非中国保护，放在分流规则之前才真正生效），直连不受影响；TProxy / TUN 可开 MSS 钳制
- 拓扑页「🔗 当前链路」只从规则真正引用的策略组出发，不再为闲置组各出一张卡片；只被闲置组选中的负载均衡组不算在用
- 负载均衡不再因测速频繁重载断连（成员按固定延迟快照筛选，只留快节点）；主出口不再被内核缓存自动指回负载均衡组；代理 DNS 不再经负载均衡组（修复全局变慢）
- 订阅 / 手动节点 / 落地链接不再被 \u2028 等特殊换行符截断；订阅默认每天 04:00 自动更新，失败保留旧订阅并重试
- 重载后保留在其他面板选的节点，主出口选择记到 mainsel.json；全节点测速改为逐个、最多 8 并发
- 广告拦截内置视频白名单，大列表（anti-AD / AdGuard / HaGeZi Multi）添加前提示
- 内核校验升级到 mihomo v1.19.34（另测 sing-box 1.14.4）
- 发布前全功能检查修复：V2Board 面板账号登录总是「登录失败」（V2Board 登录响应没有 status 字段、auth_data 不能再加 Bearer 前缀），登录过期（403）现在提示重新登录，密码错误等显示面板给的原因；广告拦截列表后台更新时保存设置偶发「内部错误」（两处同时写 allow.txt）；带宽择优不再把订阅排除 / 删除掉的节点记成「与核心名字对不上」；未配置 Telegram 时点「测试」回 400 并提示先填写（以前回 500）；拓扑页多个分流组之后的链路完全相同时合成一张「当前链路」卡片，卡上列出这些组名

## v9.1.13 预览版：带宽择优测全指定节点 + 拓扑页「当前链路」只显示规则真正用到的策略组
- 拓扑页「🔗 当前链路」卡片不再为闲置的组各出一张：以前把 GLOBAL 里的每个非负载均衡组都当顶层组，而 mihomo / sing-box 都会把所有策略组放进 GLOBAL，没在用的地区竞技、🖐️ 手动选择、🚀 带宽择优等也各显示一条链路。现在顶层组只取分流规则真正引用到的策略组（按规则顺序，含 MATCH / route.final 兜底），再沿当前选中展开；被规则引用的组共用同一条链路时照旧合成一张卡片
- 判断「负载均衡组在用」也改用同一批顶层组：只被闲置组选中的负载均衡组（例如没有规则指向的流媒体组 → ⚖️ X哈希）不再算在用；规则直接指向负载均衡组时算在用
- 两种内核都按实际生效的规则算：mihomo / Smart 读核心 /rules（MATCH 之后的规则不算），全局模式只看 GLOBAL 当前选中的组、直连模式不出链路卡片；sing-box 读 /rules 里 route(出站) 的规则，clash_mode 规则只在对应模式生效（全局模式那条之后的规则不算），final 兜底取 clash API GLOBAL 的当前项。规则 5 秒内复用，核心偶尔没应答时沿用上次结果
- 带宽择优「指定节点」时只测一个节点的修复（mihomo）：以前指定节点后逐个用 /proxies/<节点>/delay 测延迟，mihomo 对订阅节点一律返回 404，结果只剩手动节点、显示「已测 1/1」。现在与不指定时一样整组测 🖐️ 手动选择，再按指定的节点过滤（sing-box 照旧逐个测）
- 带宽择优节点名与核心一致：mihomo 下从订阅缓存解析节点时按 mihomo 的规则命名——分享链接重名依次加「-01」「-02」（解析失败的链接也占号）、名字不去首尾空格、「+」不当空格、没有名字的节点名为空、ssr 取 remarks；Clash YAML 同名只认第一个。缓存里算出的名字在核心里找不到、或延迟正常却取不到节点配置时，在诊断日志里记一行（以前静默跳过）。sing-box 下按去重后的名字（「名 (2)」）取节点，不再跳过或测成另一个订阅的同名节点
- 带宽择优测试实例：sing-box 下去掉订阅 JSON 节点的 detour（测试实例里没有对应出站，启动即失败），WireGuard / WARP 写进 endpoints；mihomo 下节点在测试实例里统一改名（核心里的名字可能为空或带空格）。实例日志写到测试目录的 core.log，实例退出立即返回（不再等满 10 秒），失败原因带内核最后一条 FATAL / ERROR
- 带宽择优遇到测速地址返回 HTTP 429 时本轮提前结束，提示「测速地址限流（429），请稍后再测」，不再对后续节点逐个失败；已测出的节点照常选优

## v9.1.12 预览版：负载均衡不断连、链接不再截断、保留其他面板的选择
- 负载均衡不再因测速频繁重载断连：负载均衡组按延迟筛成员改用固定的延迟快照（只在真正重载核心时刷新），测速结果一变不再让成员跟着变、触发看门狗 / 规则更新的定期重载；sing-box 新旧配置只差负载均衡成员时不再重载（魔改内核重载会断开全部连接）
- 订阅 / 节点链接不再被特殊换行符截断：订阅、手动导入节点、落地批量添加按普通换行拆行，只认 \r\n、\n、\r；节点名（链接 # 后）里的 \u2028、\x85、\x0b、\x1c–\x1e 等字符不再把一条链接拆成两半（后半截报「不支持的链接类型」、节点名被截断）
- 重载后不再覆盖在其他面板选择的节点：「🚀 节点选择」等主出口的选择记录只在核心把选择回落到默认第一项（重新生成配置 / 核心缓存丢失）时补回，在 Yacd / metacubexd 等其他面板或 App 里改过的选择保留
- 内核校验升级到 mihomo v1.19.34（CI 用真实内核校验生成的配置）

## v9.1.11 预览版：拓扑页只显示实时在用 + 当前链路卡片 + 指定节点区可折叠
- 拓扑页只显示实时在用的负载均衡组：轮询、哈希等组没被使用时不再列出。在用判定两条，满足其一即显示：(1) 该组当前有活动连接；(2) 从顶层策略组（🚀 节点选择、🐟 漏网之鱼、📹 YouTube 等）出发，沿当前选中一路走下去能到达该组（嵌套组也跟进去，防环、限深 10 层）。
- 拓扑页新增「🔗 当前链路」卡片：不用负载均衡时（带宽择优 / 手动选择 / 自动测速）显示顶层组沿当前选中走到节点的完整链路，含末端节点延迟、连接数与实时速度；多组走同一条链路时合成一条，卡片头注明共用这条链路的组；走到负载均衡组的链路不重复出卡片，由负载均衡组卡片覆盖。
- 拓扑页前端：新出现的在用组自动展开；手动收起的组不再自动展开；组变闲置后自动从列表消失；TPO 为空时也继续刷新，否则空态下新组变在用时页面不刷新；空态分两种——根本没有负载均衡组时保留原提示，有组但都不在用时提示当前没有正在使用的负载均衡组 / 活动链路。
- 节点页带宽卡片的「指定节点」区可折叠：收起时只显示一行摘要（已指定 N 个节点 / 未指定全部参与），搜索框、chips、选择列表和保存按钮都收起来；默认已选 >10 收起、否则展开；手动切换后记到 localStorage，下次打开按记录来。

## v9.1.10 预览版：带宽择优测试实例修复（sing-box 1.14）+ QA 修复
- 带宽择优测试实例在 sing-box 下全节点失败的根因：测试配置的 DNS 用的是 legacy 格式 {"tag","address"}，sing-box 1.12 弃用、1.14 已移除，配置加载即 FATAL，实例根本起不来。已改为新格式 {"type":"udp","server":"223.5.5.5"}（与面板线上配置同一写法；不写 detour 就是直连，detour 指 direct 出站在 1.14 反而启动即报错）。真机重测后应能正常测出带宽。
- 可诊断性：测试失败分阶段记录——核心程序不存在 / 实例 10 秒内未起 / 下载抛错 / 下载 0 字节，分别记诊断日志；最近一次单节点失败原因（节点名 + 原因）进 GET /api/bwtest 的 last_error，节点页带宽卡片里直接显示，不用翻诊断页。
- QUIC 屏蔽修正：以前规则放在 MATCH 之前，YouTube / Google 等域名规则已先命中，QUIC 根本拦不到。现改为带 NOT-CN 保护的规则，移到分流规则之前（直连规则之后）：非 CN 的 UDP 443 都拦，CN 域名 / IP 仍直连。mihomo 与 sing-box 两边都生效（sing-box 翻译为带 invert 的逻辑规则）。
- 真实路由验证：规则页加一行提示，「直连」对照是面板本机直接请求，TUN 模式下可能仍进 TUN、耗时仅供参考。

## v9.1.9 预览版：带宽择优指定节点 + 节点页带宽卡片
- 带宽择优指定节点：节点页的带宽择优卡片里可以指定参与择优的节点（搜索 + 勾选，不选 = 全部节点参与）；指定后每轮只测这些节点，「🚀 带宽择优」组成员也只含这些节点（mihomo 与 sing-box 都是），改名/删除/已不在订阅里的自动过滤掉；改指定节点后自动重载核心（改开关/周期/上限不重载）
- 带宽择优卡片从测速页移到节点页顶部：状态、最佳节点、前几名结果、立即测试、指定节点都在一处，与节点页原来的「测带宽」按钮合并；测速页不再有这张卡片，设置页只留定时任务（开关、周期、每轮上限）

## v9.1.8 预览版：带宽择优 / 真实路由验证 / 面板账号登录 / TUN-QUIC
- 带宽择优：定期实测各节点下载带宽（另起测试实例，不影响线上核心），按「延迟修正后的带宽」打分，把最高分节点设为「🚀 带宽择优」组的选中；节点页显示带宽，测速页显示测试状态，设置页可开关、改周期与每轮上限（默认关闭、2 小时、10 个）
- 真实路由验证：规则测试新增「真实路由验证」，对目标真实发一次请求，对照代理与直连的耗时和 HTTP 状态，并显示命中规则、策略链、出口节点、出口 IP 与 DNS 解析
- 面板账号登录：订阅页可用 Xboard / V2Board 面板账号登录，直接拉取订阅地址添加为订阅；更新时自动用保存的 token 刷新地址，登录过期保留旧节点并提示重新登录（密码不存储）
- TUN / QUIC：TUN MTU 可设（默认 9000，1280–9000）；QUIC 屏蔽默认开启，只拦走代理的 UDP 443，直连不受影响；MSS 钳制开关（TProxy / TUN 时把转发 TCP 的 MSS 钳到路径 MTU）

## v9.1.7 预览版：修复
- 修改历史不再记录内部迁移标记 sched_rev（升级后修改历史里多出一条无意义的改动）

## v9.1.6 预览版：订阅默认每天 04:00 自动更新
- 定时更新订阅默认每天 04:00（设备本地时区）：新装、以及从没设过时间的设备自动开启；设过时间的保留。之后在面板「定时任务」里改时间或清空关闭，不会再被改回
- 定时更新订阅失败时旧订阅保留不动，10 分钟后重试，最多 3 次
- 更新订阅后重新生成配置时，按更新前的选择恢复各选择组（不会把竞技又重置成轮询）
- 修正 v9.1.5：默认代理 DNS 写的是「#🚀 节点选择」，节点选择里有负载均衡组时这类 DNS 也改走 DNS 出口（竞技 / 自动）

## v9.1.5 预览版：DNS 不再经负载均衡组、测速限并发、主出口选择持久化
- 修复全局变慢：代理 DNS（如 1.1.1.1）以前经「🚀 节点选择」发出，它指向「⚖️ 日本轮询」时 DNS 会轮到死节点，每次查询卡 5–15 秒。现在代理 DNS 固定走「🚀 节点选择」里第一个不是负载均衡组的成员（竞技 / 自动）；DNS 服务器写了 #负载均衡组 的也改走它（sing-box 与 mihomo 同步）
- 重载 / 重启后的全节点测速不再几秒内对约 100 个节点同时发请求：改为逐个测，全局最多 8 个并发
- 面板里切换的「🚀 节点选择」等主出口选择记到 mainsel.json，重新生成配置、核心缓存丢失后自动补回

## v9.1.4 预览版：大广告列表误拦视频、内置视频白名单
- 修复：开了 HaGeZi Multi 等大列表后部分视频站打不开（如 jable）——HaGeZi Multi 整域名拦了视频 CDN mushroomtrack.com。新增内置视频白名单（mushroomtrack.com、googlevideo.com、ytimg.com、nflxvideo.net、bilivideo.com/.cn、hdslb.com、ttvnw.net、douyinvod.com、vimeocdn.com），与自定义白名单同级、始终放行
- anti-AD、AdGuard DNS filter、HaGeZi Multi 标为大列表（各约 10–19 万条）：预设按钮带 ⚠，添加前确认可能多占内存、误拦视频 / 接口域名。三者默认都不启用（与以前相同）
- 实测：三个列表合计约 47 万条域名，均已是纯域名后缀规则（没有正则 / 元素隐藏规则）；逐条匹配开销可忽略（200 次请求 1651 ms 对比 1650 ms），JSON 源与编译成 srs 的内存只差约 4 MB。变慢 / 打不开的原因是误拦，不是匹配开销

## v9.1.3 预览版：主出口不再被自动指向负载均衡、负载均衡只用快节点
- 修复：「🚀 节点选择」「🐟 漏网之鱼」等主出口可能自己变成「⚖️ 轮询 / 哈希」——核心缓存（sing-box cache.db / mihomo store-selected）按组名记选择，旧版删掉的「⚖️ X轮询」恢复同名组后内核自动还原多年前的旧选择。现在重载 / 重启后，主出口指向负载均衡组且不是在面板里选的，自动改回竞技组；在面板里亲手选的保留
- 主出口选负载均衡时弹出确认，概览「当前」后显示提示（单线程下载只走其中一个节点，日常建议竞技组）
- 负载均衡组只用快节点：sing-box 魔改内核与 mihomo 的负载均衡只跳过测速失败的节点，慢节点照样分到连接。生成配置时按面板最近的测速结果，只留延迟 ≤ 最低 + 150 ms（或竞技容差，取大）的手动节点（mihomo 订阅节点仍由内核健康检查剔除失效者），超时 / 没测过的去掉，至少留最快 2 个；健康检查（测速地址、间隔）照常
- 修复：/etc/sing-box、/etc/mihomo 残留 config.json.newN / config.yaml.newN —— 重载中途面板进程被杀（在线更新、重启）时临时文件没删；现在每次重载前清理 2 分钟前的残留
- TUN 显式写 mtu 9000（sing-box 官方默认）：避免个别内核 / 旧配置用 1280 时经 TUN 的 UDP、QUIC 被切小包；TCP 走 auto_redirect 不受影响。竞技组容差为 0 时仍自动按 50 ms 生成、切换不打断已有连接（之前已有，未改）。
- v9.1.1 正式版已包含其它功能；预览通道继续保留 WARP 标签页

## v9.1.2 预览版：WARP 标签页（Cloudflare WARP WireGuard + 本地优选 IP）
- v9.1.1 正式版已包含预览版其它功能（概览当前负载均衡小拓扑、sing-box 测速修复、哈希组提示）；预览通道继续保留 WARP 标签页：一键注册免费 WARP 账号或导入 WireGuard 配置、修改配置、本地优选端点 IP，WARP 节点直接进「🚀 节点选择」/「🖐️ 手动选择」/ 各分流组；SOCKS5 落地在 WARP 页、默认以 WARP 为前置

## v9.1.1 概览负载均衡小拓扑、sing-box 测速修复
- 概览：新增「🕸️ 当前负载均衡」小拓扑（🚀 节点选择当前走的轮询 / 哈希组 → 成员节点，连线粗细 = 连接数，显示每个节点连接数与下载速度，最多 8 个，其余点进拓扑页；只在概览可见时每 2 秒刷新）；IP 信息加「出口节点」；版面压紧：顶部四个小卡数值与说明同一行、实时流量图变矮、看门狗默认显示 3 条
- 修复：sing-box 内核下测速间隔设到 30 分钟以上时启动即退出（interval 不能大于 idle_timeout，sing-box check 查不出）；自动测速 / 负载均衡组现在自动把 idle_timeout 放大到与间隔相同
- 修复：sing-box 节点延迟比 mihomo 高 2–4 倍的问题。原因是 sing-box 默认用新连接测速，TCP、代理握手、TLS 全算进延迟；mihomo 开了 unified-delay，只计一次往返。现在内核支持时（reF1nd / MiChongs 魔改版）自动开启 urltest_unified_delay，测速数值与 mihomo 一致，竞技组也按真实延迟挑节点。官方内核不支持，保持原样。网速本身沙箱同节点实测两内核持平，无可靠差距
- 界面：「哈希」组的策略说明加提示：不同主域名（如 google.com 与 gstatic.com）可能分到不同节点，登录敏感的服务建议用竞技组

## v9.1.0 地区「⚖️ 轮询」组转正、新增「拓扑」页
- 新增：地区「⚖️ 轮询」组（多线程下载叠加带宽）：节点 ≥2 个的地区各生成一个 ⚖️ 日本轮询 / ⚖️ 美国轮询 / ⚖️ 香港轮询…（load-balance round-robin，每条新连接换该地区下一个节点，不健康节点自动跳过），和「哈希」组一样放进「🚀 节点选择」和各分流组候选，不会自动改现有选择。mihomo、mihomo Smart、sing-box 魔改版（reF1nd / MiChongs，loadbalance round-robin）都生效；官方 sing-box 不支持负载均衡，并入同地区「竞技」，「策略组」页有提示。只对 IDM / aria2 / Steam / 测速这类多连接下载有叠加效果，登录类网站、银行、游戏、视频别用；「策略组 → 地区分组」可单独关闭。v6.7.1 起「⚖️ X轮询 → ⚖️ X哈希」的旧迁移已去掉，恢复的组不会被当成旧组改掉
- 新增：「拓扑」标签页（落地之后、设置之前）：每个负载均衡组（⚖️ X轮询 / ⚖️ X哈希 / 自定义负载均衡组）为中心连向成员节点，显示各节点在线状态、延迟、当前连接数、实时上下行速度（按连接 chains 汇总），连线越粗连接越多，正在使用的节点高亮，健康检查失败被剔除的节点灰显；点组名展开 / 收起，可按名称 / 连接数 / 延迟排列；节点 ≤10 个环形排列、更多时左右分列，手机为列表。只在本页打开且页面可见时每 2 秒请求一次 /api/lbtopo（复用 /proxies 与 2 秒连接快照，不额外请求内核），前端纯 SVG 无新依赖
- 版本号规则调整：末位到 9、中位到 10 后进位

## v8.10.34 修复与精简：日志票据并发、内核预发布提示、补 LICENSE
- 修复：设备名反查线程清理过期条目时，请求线程同时写入会抛「dictionary changed size during iteration」让线程退出，之后设备名一直不更新；日志流票据同理（偶发 500）
- 内核：正在用 sing-box 预发布版（alpha / beta / rc）时，版本表显示「建议正式版」提示（1.15.0-alpha.13 等预发布内核可能卡死）
- 许可：补上 GPL-3.0 LICENSE 文件（源码头一直声明 GPL-3.0-or-later），README 注明

## v8.10.32 落地默认前置修复
- 落地：新落地的默认前置只在旧数据里的 WARP 节点仍存在时才用它，否则直连（以前 data.json 残留 warp 键而节点已删时会默认指向不存在的节点）
- 补测：DNS 填不带方括号的 IPv6 地址自动补方括号（mihomo 内核 -t 校验通过）

## v8.10.31 预览版功能转正：🛡️ Google 专用组、SOCKS5 落地、DNS 查询结果统计、解锁检测 Google 定位、性能精简与多项修复
- 性能精简（功能与生成配置不变，全部夹具生成的 mihomo / sing-box 配置逐字一致）：server.py 启动引导不再导入 importlib.abc（连带的 importlib.resources / pathlib / inspect / typing 等约 20 个模块不再加载），内嵌源码改为出错要显示堆栈时才拆行登记到 linecache，模块加载完即释放顶层字节码；tarfile（备份 / 恢复）、concurrent.futures（落地检测 / 节点补测）改为用到时才导入。实测面板常驻内存 约 25.9 MB → 21.6 MB；新增 tests/test_lean_boot.py
- 手机端（≤720px）：概览「平均解析耗时」标签在 390px 宽被挤成一列竖字，改为标签不换行、副标题换下一行并省略；设置 → 核心的内核版本表不再横向滑动，名称 / 版本列可换行，「回滚 / 更新 / 下载」按钮另起一行完整显示；桌面不变
- 审查修复：mihomo 内核没编译 gVisor（`mihomo -v` 的 Use tags 里没有 with_gvisor）时，TUN 协议栈「默认 / gvisor / mixed」自动改用 system，以前原样写 mixed / gvisor，TUN 起不来、局域网断网；设置页和概览显示实际生效的协议栈并注明「无 gVisor」，TUN 启动失败时的协议栈建议也按当前 mihomo 内核判断（以前总是建议换 gvisor）
- 概览「域名过滤」：桌面宽度下「平均解析耗时」标签被右侧副标题挤成一列竖字，改为标签不换行、副标题放不下时换到下一行并省略（悬停看全文）；手机端不变
- 设置 → 核心：内核版本表在桌面卡片较窄时「回滚 / 更新 / 下载」按钮被裁到可视区外，改为名称、版本列可换行，操作列始终完整显示；手机端不变
- 规则：去掉排在 geolocation-!cn 之后的多余「DOMAIN-SUFFIX,dangbei.com,DIRECT」（当贝本身在 geosite-cn 里，这条从不单独生效）
- 新增「🛡️ Google 专用」策略组：🔍 Google / 📹 YouTube 的第一个选项（升级后自动切过去一次，失败 10 分钟后重试，之后不改用户自己的选择），Gemini / AI Studio / NotebookLM 等网页及其后端接口（geminiweb-pa.clients6.google.com、alkalimakersuite-pa、notebooklm.googleapis.com 等）改走 🔍 Google。组内按节点名排除 中国 / CN / 中转 / 回国 / 国内 等（不误伤「美国 CN2 GIA」和中国香港 / 台湾 / 澳门节点），默认 🛡️ Google 日本 → 🛡️ Google 美国 → 🛡️ Google 自动，也可手动选具体节点
- 审查修复：sing-box 关闭嗅探（redir-host）时 TUN 收到的 53 端口 DNS 不被劫持、绕过面板 DNS（广告拦截 / 分流 DNS 失效），改按目标端口 53 劫持，与 mihomo 的 dns-hijack 一致
- sing-box：手动节点 / 订阅里的 WireGuard 节点以前直接跳过，现在转换成 endpoints
- 新增「SOCKS5 落地」（顶栏「测速」和「设置」之间的「落地」页）：想要指定国家的出口 IP 时添加 SOCKS5 落地，可批量粘贴 socks5://用户:密码@地址:端口#名称 或 地址:端口:用户:密码；每个落地可选前置节点（默认直连，也可选手动节点、地区竞技组），mihomo 用 dialer-proxy、sing-box 用 detour 链式代理。落地节点自动加入「🚀 节点选择」「🖐️ 手动选择」和各分流组（不进自动测速组），订阅更新不受影响；「检测」显示落地的出口 IP、国家和延迟。前置节点被删除时自动改为直连
- 概览底部改为两栏：左边「故障自动直连（看门狗）」，长日志自动换行，默认只列最近 5 条（可展开全部）；右边新增「DNS 查询结果」环形图，统计最近 100 条查询里缓存命中 / 上游应答 / 查无此名（及查询失败）的数量和占比（sing-box 内核，按 debug 日志统计）。手机竖屏两张卡片上下排列
- 解锁检测新增「Google 定位」：显示 Google 判定的地区（YouTube Premium 页的地区，被跳到 google.cn 也算中国），以及「🔍 Google」组当前实际用的节点，被判为中国时直接标红
- 预览版里的 WARP 标签页（Cloudflare WARP 注册 / 导入 / 本地优选 IP）暂不进正式版，仍只在预览通道提供

## v8.10.30 面板在线更新新增「预览版」通道
- 设置 → 面板更新：新增更新通道下拉框「正式版 / 预览版」，选择保存在 data.json（update_channel，默认正式版）。预览版取公开仓库同名分支加 `-preview`（shunt-preview），装的是最新测试提交，版本号形如 `v<版本>-preview.<N>+<提交短哈希>`；面板版本标签旁显示「预览通道」，检查更新时显示远端通道、版本和提交
- 从预览切回正式版：选「正式版」后点「立即更新」，按文件逐字节比对，正式版的文件会全部装回（版本号比预览低也照样更新）；预览分支暂时没有版本时提示切回正式版
- 发布：`sh tools/publish.sh <分支> --preview` 发布预览版（只改 server.py 里的版本号，不触发 Docker / 离线包）；正式发布时若预览分支存在，同步指到正式版，预览通道的设备不会停在旧预览上

## v8.10.29 sing-box 内核不再 24 小时每 2 秒抓取全量连接列表
- 性能：sing-box 的实时流量流（/traffic）不带累计上传 / 下载量，以前后台每 2 秒全量抓一次 /connections（几百个连接时每次几百 KB JSON，在路由器上要解析几十毫秒），没人打开面板也一直在抓。现在累计值只在面板请求实时数据时从连接快照取（与流量统计共用 2 秒快照），面板关着时后台只剩流量统计每 5 秒一次。mihomo 的流本身带累计值，不受影响

## v8.10.28 自动选择频繁换节点导致断流
- 策略组：「自动选择」/ 地区自动优选（url-test）的全局容差旧默认是 0：mihomo 每 60 秒测一次，只要别的节点快 1 ms 就切换，延迟正常抖动下几乎每轮都换节点，新连接的出口 IP 来回变，网站掉登录、视频卡顿、游戏 / 推送等长连接反复重连。现在默认容差 50 ms；全局容差还是 0 的旧设置按 50 ms 生成（sing-box 的 urltest 容差 0 本来就按 50 ms 处理，两个内核一致）；单个策略组明确填了 0 的照旧
- 已排查、未发现问题：看门狗（确认无响应才重启，重载 / 内核更新 / 全节点测速期间暂停）；订阅定时更新走 provider 接口不整体重载；sing-box 配置无变化时不重启；TProxy 规则原子替换不留空窗；Fake-IP 映射持久化；连接跟踪超时（已建立 2 小时、UDP 60 / 180 秒）

## v8.10.27 修复装了旁路由后局域网共享（SMB / NAS）、打印机等按主机名打不开
- DNS：局域网主机名（`.lan`、`.local`、`.localdomain`、`.home`、`.home.arpa`、`.internal`、`.intranet`、`.router`）以前按 geosite:private 交给公共 DoH（doh.pub 等）解析，公共 DNS 根本不认识这些名字，一律解析失败；Fake-IP 过滤又只有「*.lan」一层，`nas.home.arpa`、`a.b.lan` 这类名字拿到 198.18.x 假地址被送进核心，`\\NAS`、`http://nas.lan:5000`、打印机都打不开。现在这些后缀始终不走 Fake-IP（不需要用户改过滤名单），并交给主路由（本机默认网关，只认内网 IPv4）的 DNS 解析；内网 IP 的反向解析（10.x / 172.16–31.x / 192.168.x / 169.254.x 的 PTR）也交给主路由，资源管理器、NAS 客户端显示主机名不再卡顿。mihomo / mihomo Smart / sing-box 一致
- 用户自定义的 DNS 策略里已有这些后缀时以用户的为准；data.json 的 `dns.lan` 可指定其他内网 DNS，写 `off` 关闭
- 透明代理本身（TProxy）对内网目标一直是直连放行（10/8、172.16/12、192.168/16、169.254/16、组播、广播），按 IP 访问不受影响，本次未改

## v8.10.26 被拒绝回滚还原列表顺序、正则规则值里带逗号、恢复设置后立即清规则集缓存、单独 \r 换行的规则集
- 重载：被核心拒绝回滚时，这次只调整了顺序的列表（规则、规则集等）顺序也退回改之前的：之后没人再调整过顺序时按改之前的顺序排，别人期间新加的项跟在它在当前列表里前面那一项后面（加在末尾的仍在末尾）；之后别人又调整过顺序的保留别人的顺序。列表里有重复的文本项（同一条规则写了两遍）时按「值 + 第几次出现」逐项退回，以前整个列表不退回、这次多加的重复项留在设置里；名字重复的规则集 / 订阅等仍不逐项合并（保留当前）
- 规则：DOMAIN-REGEX、URL-REGEX、PROCESS-PATH 等规则的值本身带逗号（如 `DOMAIN-REGEX,^a{1,3} #b$,DIRECT`）时，值里逗号后面的「 #」「 !」不再被当成行内注释截掉。以前按第二个逗号算值的结尾，正则被截成「^a{1」、策略丢失。现在只有跟在策略（去掉 no-resolve / src 后的最后一项）后面的才算注释：策略要像个策略名（不含正则符号；保存规则时按现有策略名判断），否则整条原样保留；规则集文件里不带策略的这类条目也原样保留
- 规则集：恢复设置、恢复配置快照、恢复版本备份里删掉的规则集，重载成功后立即删掉缓存文件（mihomo 缓存和 sing-box 文件），以前要等下次重载的迁移清理；按重载完成时的 data.json 判断，期间另一次保存又加回的同名规则集的文件保留。同名换了地址 / 类型 / 格式的规则集同样不再沿用旧缓存（以前只有「设置」页保存会删），用 sing-box 时立即按新地址下载
- 规则集：「设置」页删掉规则集时，缓存改为重载成功之后再删。以前在重载之前删，被核心拒绝回滚后规则集回来了、缓存却没了要重新下载，sing-box 正在用的规则集文件也被提前删掉
- 规则集 / 广告拦截：文本规则集和过滤列表统一按 \r\n、\n、单独的 \r 换行，去掉开头的 BOM 和每行首尾的控制字符 / 零宽空格。以前单独 \r 换行（老 Mac 格式）的 YAML 规则集前面有注释时「payload:」认不出、整份按文本解析；带 BOM 的文件第一条规则失效；\x0c、\u2028 等字符又会把一条规则从中间断开。转换成 sing-box 规则集时，中间夹着控制字符的域名 / IP 条目跳过（永远匹配不到）
- 规则集：缓存迁移判断「几个规则集共用同一个旧文件名」时，同时算上 data.json 里的规则集。以前调用方的数据较旧时（定时任务、下载线程），另一次保存刚加的同旧名规则集不算在内，旧缓存被当成某一个规则集的沿用；旧文件名恰好是某个当前规则集的新文件名时也不再去动它

## v8.10.25 规则集缓存清理按实际名字判断、删除规则集清缓存、被拒绝回滚细到逐项
- 规则集：清理无主缓存改为按当前规则集的实际名字算出应有的文件名（新：名字_哈希；旧：名字），两者都不是的就删掉。以前按「是否以 _ + 8 位十六进制结尾」猜新旧格式，旧文件名本身恰好这样结尾的（如规则集「x_deadbeef」删掉后留下的 x_deadbeef.yaml）永远删不掉。刚写好（5 分钟内）、看起来像新文件名的先保留，可能是另一次保存刚加的规则集、核心正在下载；geosite / geoip / 广告拦截文件和临时文件不动
- 规则集：面板启动时、开始处理请求之前先做一次缓存迁移 / 清理。以前要等第一次写配置：升级后到那之前新建一个名字恰好等于无主旧文件名的规则集（删掉的「A.B」留下 A_B.yaml，再新建「A_B」），会把别人的旧列表当成自己的缓存沿用。启动之后才新建的规则集一律不沿用旧文件名的缓存
- 规则集：在设置里整个删掉的规则集，mihomo 缓存和 sing-box 文件（新旧文件名）立即删掉；旧文件名同时是剩下的某个规则集的旧名时留给迁移处理。以前删除后的缓存一直留在硬盘上
- 重载：被 mihomo 拒绝 / sing-box 起不来 / 生成配置出错回滚时，按「改之前 / 这次生成配置用的 / 当前」三方比较，只退回这次改过、而且之后没被别人再改的部分：设置逐项，规则集、订阅、自定义分组按名字，规则等文本列表按条目（这次删掉的按原位置放回）。v8.10.24 只细到顶层设置项，两次保存改了同一项（如两个页面都改了规则）时，另一次保存的改动仍被一起退回。局限：只调整了顺序的列表不还原顺序；同一个值两边都改了的保留后来的（由那次保存自己的重载校验）。生成配置抛异常时的回滚以前整份退回，现在同样只退回这次的修改

## v8.10.24 正则 / 路径规则里的 #、规则集缓存迁移竞争、并发保存时的重载与回滚
- 规则：DOMAIN-REGEX、PROCESS-PATH、PROCESS-NAME、URL-REGEX、USER-AGENT 等值本身是正则 / 路径 / 文本的规则，值里的「 #」「 !」不再被当成行内注释截掉（如 `DOMAIN-REGEX,^a #b$,DIRECT`、`PROCESS-PATH,/opt/my !app/bin,DIRECT`），以前正则被截断改了意思、或策略丢失被换成节点选择；只去掉值后面（策略 / 参数之后）的注释。规则集文件（classical）里的这类条目同样保留；逻辑规则的匹配部分里也不再找注释。策略名带「 #」的规则（v8.10.23）照旧保留
- 规则集：旧版文件名的缓存改名沿用时绝不覆盖已存在的新文件。以前检查「新文件不存在」和改名之间，sing-box / mihomo 刚按新文件名下载好的新内容会被旧缓存盖掉；现在用硬链接原子创建（不支持硬链接时独占新建再复制），新文件已在就删掉旧的。迁移加锁，保存、热重载、下载同时触发时不再交错
- 规则集：sing-box 下载的 .srs 规则集改用唯一临时文件再改名，两次下载同一个规则集（保存时补下载与定时更新）不再互相截断
- 规则集：没有任何当前规则集认领的旧版文件名缓存（如规则集「A.B」已删除后留下的 A_B.yaml）在迁移时删掉，以后新建名为「A_B」的规则集不会把别人的旧列表当成自己的缓存沿用
- 中文域名：首尾带空格的域名（「 中国.cn」）先去掉空白再转 punycode，以前得到永远命中不了的乱码
- 定时任务：广告规则重试计数改用自己的变量，不再复用定时循环的计数
- 重载：几次保存同时触发核心重载时整体串行：以前一次重载被 mihomo 拒绝 / sing-box 起不来后的回滚，可能夹在另一次重载替换配置和热重载之间，后者实际生效的是回滚出的旧配置。被拒绝回滚时只退回这次改过的设置项，期间别的保存（如另一页面的设置）不再被一起抹掉

## v8.10.23 重启后地区分组误删、策略名带 # 的规则、定时任务漏跑
- 地区分组：mihomo 刚重启、订阅（proxy-provider）还没从缓存 / 网络加载完时，核心报的节点是空列表，以前被当成「订阅没节点」，刷新地区分组时把各地区组（连同组里的选择）删掉，等订阅加载完才又加回来。现在没加载完的订阅沿用上次的节点名单（没有名单的按「未知」处理，保留常用地区），核心还没应用配置时也不再把缓存的名单清空；新加 / 换链接的订阅要等核心真正加载完再刷新地区分组
- 规则：策略名本身带「 #」「 !」（如节点「香港 #1」）的自定义规则不再被当成行内注释截掉。v8.10.22 起这样的规则保存时报「策略不存在」，已保存的被换成节点选择
- 规则集：用 mihomo 时同名替换规则集（换地址 / 类型 / 格式），旧版文件名的 sing-box 规则集文件一并删掉，以前会被改名沿用，切换到 sing-box 后仍按旧地址的列表分流
- 规则集：面板升级后核心没重启、直接重载配置时，旧版文件名的规则集缓存同样先改名沿用，以前 mihomo 找不到缓存要全部重新下载，下载不到时对应分流规则失效
- 定时任务：同一时刻到点的几个任务里有一个出错（抛异常）时，其余任务不再被跳过（以前已记成今天执行过，当天就漏跑了）；背景图更新出错也不再影响定时任务

## v8.10.22 规则 / 广告拦截解析修复、切换内核旧核心残留
- 规则集：名字只差符号的规则集（如「国外.规则」和「国外_规则」）以前共用同一个缓存文件，后下载的覆盖先下载的，两条规则按同一份列表分流。缓存文件名改为「名字 + 短哈希」，互不影响；升级后旧缓存只属于一个规则集的直接改名沿用（不用重新下载），几个规则集共用过的旧缓存删掉、各自重新下载
- 广告拦截：支持 `$important`：带 `$important` 的拦截规则不再被订阅列表里的 `@@` 例外放行（`@@…$important` 例外和自定义白名单仍可放行）；只在规则层生效，限定「只拦国内直连 / 只拦国外代理」的列表里的 `$important` 按普通拦截处理
- 广告拦截：支持 `$badfilter`：取消同一列表里对应的那条规则（`||a.com^$badfilter` 取消 `||a.com^`）
- 中文域名：自定义规则（DOMAIN / DOMAIN-SUFFIX / DOMAIN-WILDCARD，含逻辑规则里的子规则）、广告拦截列表和黑白名单、sing-box 转换的规则集里的中文域名自动转成 punycode（如「中国.cn」→ xn--fiqs8s.cn），以前原样写进配置永远命中不了
- 行内注释：规则后面跟的注释（`DOMAIN,a.com,DIRECT # 说明`、`||a.com^ ! 说明`）去掉后保留规则。以前广告拦截列表里这样的行整行跳过，自定义规则的策略被当成「DIRECT # 说明」换成了节点选择
- 接口：`/api/core/configs/geo`（重新下载 GEO 并重载）两个内核都只认 POST，其他方法直接返回 405、不再转给 mihomo；`/api/logs` 只认 GET
- 内核切换：切换后旧内核进程没被停掉时（OpenRC 状态被 zap 过，按新程序路径匹配不上旧核心），旧核心继续占着端口、新核心起不来，面板却因旧核心照样应答显示切换成功。现在 init.d 停止前按 pid 文件里的实际程序匹配，面板切换后发现旧内核还在也会结束它并重新启动
- 残留核心检测：正在启动（exec 尚未完成、命令行还是空的）的进程不再被误当成残留核心（以前刚启动的 `mihomo -t` 校验这一刻会被算进去）

## v8.10.21 Google Play 下载卡 99% 修复
- 分流：国行手机 Google Play 下载卡在 99% 修复。国行机的 Play 下载入口是 services.googleapis.cn，以前按国内域名直连，被指到 Google 国内 CDN（*.xn--ngstr-lra8j.com）后最后校验卡住；现在 googleapis.cn 与 xn--ngstr-lra8j.com 走「🔍 Google」。更新后在手机上清一下 Play 商店缓存再下载

## v8.10.20 Cloudflare 1.1.1.1 走节点
- 分流：1.1.1.1 / 1.0.0.1（Cloudflare DNS）固定走「🚀 节点选择」。国内直连常被运营商干扰打不开，以前「🐟 漏网之鱼」设成直连时会跟着直连

## v8.10.19 全面检查修复（DNS / 分流 / 广告拦截 / 订阅 / 面板 / 内核）
- DNS：sing-box 在 DNS 层不再把「只拦国内直连 / 只拦国外代理」的列表和分范围黑名单拦成 NXDOMAIN（以前范围失效）
- DNS：hosts 同一域名写多条（如 IPv4 + IPv6）时 sing-box 下全部保留，不再只剩最后一条
- DNS：端口不合法的 DNS 地址（如 1.1.1.1:99999、udp://1.1.1.1:abc）保存时直接提示，不再等生成配置失败
- 规则集：同名替换（换地址 / 类型 / 格式）后立即重新下载，不再沿用旧缓存最长 24 小时
- 规则：PUT /api/rules 的 rules 不是文本列表时返回 400（以前传成文本时逐字符拆成规则）
- 广告拦截：上一轮超时的下载迟到后不再删掉本轮临时文件（以前新列表换不上、meta 却记成已更新）
- 订阅：订阅 YAML 的锚点定义在 proxies 之外（如 x-common: &c）时节点不再全部丢失
- 内核：后台预下载与手动更新 / 切换同一内核不再共用临时文件互相写坏
- 内核切换接口参数传成列表 / 对象时返回 400（以前 500）

## v8.10.18 断流修复
- 断流修复：定时更新广告规则、GEO / 规则集时，生成的 sing-box 配置往往一个字节都没变，以前照样发 SIGHUP 重载，sing-box 关掉旧实例重建，所有正在进行的连接（视频、下载、游戏、SSH）一起断开。现在配置没变、且运行中的进程加载的就是这份配置时不再重载：规则集文件由 sing-box 1.10+ 自动重新加载，连接不断。设置页「重载核心」按钮照旧强制重载
- 断流修复：保存设置 / 看门狗恢复时执行的 tproxy.sh apply 以前先删掉 fwmark 策略路由再重新加上（开了 IPv6 时中间还有 sysctl、modprobe），这段空窗里打了标记的包被直接转发出去，代理中的连接收到 RST 断开。现在已有的策略路由保留，只补缺和去重；nft 表本来就在一个事务里整体替换

## v8.10.17 概览两栏布局
- 概览：宽屏改成两栏，「IP 信息 | 实时流量」「域名过滤 | 节点选择」左右并排，看门狗放到最下面占一整行；手机（宽度 ≤ 720px）仍是一栏，顺序不变

## v8.10.16 接口错误码修复
- 删除备份：文件名不合法返回 400、备份不存在返回 404（以前一律 500「服务器内部错误」）
- 节点健康：取消隐藏不存在的节点返回 404；刷新地区组时核心未运行返回 502（以前 500）

## v8.10.15 全面检查修复
- 连接页 / 节点页：核心没运行时提示「核心未运行或无法连接」（以前固定写 mihomo，用 sing-box 时容易误解）

## v8.10.14 内核占用硬盘过大修复
- 内核缓存：后台每 12 小时只更新已下载过（用过）的版本，不再把 4 个 sing-box 版本和 mihomo Smart 全部下载一遍；没用过的版本切换到它时再下载
- 内核缓存：预下载不再先把正在用的 sing-box 再复制一份进缓存
- 设置 → 内核：显示缓存的其他版本、旧版本备份（.bak）、未使用的 Smart 各占多少空间，新增「清理旧内核」：只保留正在用的内核（之后切换要重新下载，也不能再一键回滚）

## v8.10.13 概览站点延迟虚高修复
- 概览「网站延迟」：建连和 TLS 握手仍并发进行，计时的第二次请求改为逐个进行。以前 6 个站点同时计时，其他连接的握手占满路由器 CPU，把计时请求拖慢（实测百度 32 ms 显示成 128 ms、淘宝 8 ms 显示成 134 ms）

## v8.10.12 DNS 探测健壮性修复
- DNS 检测：「客户端查询测试」和诊断页「DNS 服务」只认 ID 匹配的应答，迟到 / 串号的 UDP 报文不再被当成本次结果
- DNS 检测：截断或格式错误的 DNS 应答给出「DNS 应答格式错误」提示，以前抛出 IndexError
- HTTPS 自签证书：没有默认路由时取局域网 IP 不再泄漏 socket

## v8.10.11 DNS / 分流 / 规则 / 直连修复
- DNS：Tailscale 等 100.64.0.0/10（CGNAT）地址的 DNS 不再被 respect-rules 当成国外 DNS 经节点发出（以前对应域名全部解析失败）；写错的 `[::1` 这类地址不再让配置生成报错
- DNS：sing-box 下裸 IPv6 DNS 地址（如 `2001:4860:4860::8888`）不再让整份配置生成失败（500）
- 分流：自定义规则里的 `MATCH` 现在真正兜底并停止后面的规则（以前 `MATCH,DIRECT` 等于没写，`MATCH,REJECT` 变成直连）
- 分流：订阅 A 的节点 detour 到订阅 B、B 又 detour 回 A 的环会被跳过并提示，以前整环写进配置 sing-box 起不来
- 规则：classical 规则集里带零宽断言 `(?!…)` 或写错的 DOMAIN-REGEX 跳过并在兼容提示里列出，以前 sing-box 加载规则集失败、内核起不来
- 直连：sing-box「全局代理」模式下，局域网 / 保留地址、NTP（UDP 123）以及 TUN 模式的绕过设备仍然直连（以前全部走节点，跨网段访问局域网会断）
- 直连：看门狗切直连时一并清掉核心崩溃留下的 TUN 策略路由（以前说是局域网直连实际照样断网）；关闭看门狗时若核心正常则自动恢复透明代理（以前一直停在直连）
- 直连：绕过地址拒收 `fe80::1%eth0` 这种带网卡名的写法（以前写进 nftables 后整份透明代理规则加载失败）
- `tproxy.sh stop` 不带参数时退出码恢复为 0

## v8.10.10 DNS 与分流规则修复
- sing-box 下 `DOMAIN-WILDCARD` 的 `*` 与 mihomo 一致可以跨多级：`*.google.com` 现在也命中 `a.b.google.com`（以前只匹配一级子域）；`?` 仍匹配一个字符
- sing-box 下引用 ipcidr / classical 规则集的规则（自定义 `RULE-SET,xxx,策略` 和规则集订阅，含逻辑规则里的子规则）没写 no-resolve 时先解析域名再匹配，规则集里的 IP 条目对域名访问也能命中（以前只有 IP-CIDR / GEOIP 会解析）
- 支持规则的 `src` 参数：`IP-CIDR,192.168.1.0/24,策略,src`、`GEOIP,…,src`、`RULE-SET,…,src` 在 sing-box 下按来源地址（设备）匹配，以前被当成目标地址，按设备分流的规则不生效
- 策略名带括号（如节点「HK(IPLC)」）的逻辑规则在 sing-box 下不再被当成「不支持」跳过
- 规则引用的节点 / 策略组已删除、且名字以「)」结尾（如「Gone(X)」）时，同样自动改用节点选择；以前原样写进配置，mihomo 整份配置加载失败。逻辑规则没写策略的也补上节点选择
- 逻辑规则（AND / OR / NOT）末尾多写的 `,no-resolve` 自动去掉：mihomo 会把它当成策略名导致配置加载失败（no-resolve 要写在子规则里）
- sing-box 支持「respect-rules」：开启时没写 #策略组 的代理 DNS（及国外的 DNS 策略上游）经节点选择发出，以前直接从 WAN 明文发出（可能泄露 / 被干扰），防泄露检测却显示正常；国内 / 内网 DNS 照旧直连，节点域名解析不受影响
- sing-box fake-ip 模式下，自定义 DNS 策略和广告白名单里的域名也返回 fake-ip（与 mihomo 一致，只有 Fake-IP 过滤名单和 hosts 拿真实 IP）；以前直接返回真实 IP，不能嗅探的连接按域名分流失效、白名单里的国外域名还可能拿到被污染的结果
- sing-box 转换 classical 规则集：逻辑规则（AND / OR / NOT）、`GEOIP,private` 现在会转换；GEOSITE / GEOIP 等 sing-box 规则集文件里不能引用的条目跳过后在「兼容提示」里列出（以前静默丢掉）
- `DOMAIN-REGEX` 等正则规则的值里带逗号（如 `^a{1,3}\.com$`）时不再被截断（以前 sing-box 下变成 `^a{1`，永远不命中）；sing-box 支持 `PROCESS-PATH-REGEX`

## v8.10.9 发布地址改为公开仓库 Skycnhe/Shunt-release
- 一键安装、面板在线更新、离线安装包、文档站都改从公开仓库 [Skycnhe/Shunt-release](https://github.com/Skycnhe/Shunt-release)（分支 shunt）获取。升级到这一版后，以后的在线更新自动从新地址下载，不需要任何操作
- 新的一键安装：`wget -qO- https://raw.githubusercontent.com/Skycnhe/Shunt-release/shunt/install.sh | sh`（国内在前面加 `https://ghfast.top/`，后面加 `-s -- --cn`）
- 已经设置过「GitHub 加速地址」的照常生效；环境变量 PANEL_RAW 仍可覆盖更新来源

## v8.10.8 「隐藏超时」也隐藏没有延迟（--）的节点
- sing-box 内核测速失败时不留记录，超时的节点显示的是「--」而不是「超时」，以前开了「隐藏超时」这些节点照样显示。现在组里已经有节点测出延迟时，没有延迟记录的节点也一并隐藏（节点页和概览都生效），按钮上的数量也算上它们
- 整组都还没测过速（刚启动 / 刚重载）时不隐藏，免得节点全部消失；当前选中的节点照常显示

## v8.10.7 「隐藏超时」显示隐藏了多少个节点
- 节点页「隐藏超时」按钮的文字改为表示当前状态：开启后高亮并显示「已隐藏 N 个超时」，再点一次恢复显示。以前开启后按钮变成「显示超时」，看起来像点了没生效
- 未开启时按钮上也显示可隐藏的超时节点数，例如「隐藏超时（12）」；同一节点出现在多个组里只算一次，当前选中的节点照常显示、不计入

## v8.10.6 修复重启卡死 + 广告拦截分国内直连 / 国外代理

### 修复：点「重启」后整个面板卡死
- 重启核心期间，面板的状态接口不再调用 `rc-service 核心 status`。OpenRC 在服务正在停止 / 启动时会让 status 等它做完，以前状态接口跟着卡住（最长 60 秒），前端每次刷新都在等，表现为点「重启」后整个面板卡死、要等很久才恢复
- 这期间改为按核心进程判断运行状态，结果不缓存；空闲时 status 也加了 5 秒超时，核心版本查询超时从 10 秒降到 3 秒

### 新增：广告拦截分国内直连 / 国外代理
- 每个订阅列表新增「范围」：全部 / 国内直连 / 国外代理。国内直连只拦 geosite:cn 的国内域名，走代理的海外流量不受影响；国外代理反过来只拦 geosite:cn 以外的域名
- 自定义黑名单拆成三栏：全部流量、只拦国内直连、只拦国外代理；白名单对所有范围优先
- 限定范围的列表和黑名单只在规则层拦截，不进 DNS 层（mihomo 的 nameserver-policy 表达不了「同时属于两类」，两个核心统一处理）；「检测域名」结果里会标出列表的范围

## v8.10.5 NTP 始终直连：电视 / 盒子对不上时间、Google Play 下载到 99% 卡住
- NTP 对时（UDP 123）不再走节点，始终直连。以前 time.android.com 等对时服务器是 Google 的 IP，会被分到 Google 组走节点；节点不支持 UDP 时，电视 / 盒子一直对不上时间（停在几个月前），HTTPS 证书校验、Google Play 安装前的验证随之失败，表现为 Play 商店下载到 99% 卡住、SmartTube 等报「Unable to resolve host」
- mihomo 与 sing-box 下都生效（sing-box 翻译为 network udp + port 123 → DIRECT）

## v8.10.4 GitHub API 限流时照样能查内核版本
- 「内核」卡片和「已下载的内核」不再因为「api.github.com: HTTP Error 403: rate limit exceeded」查不到 sing-box reF1nd / reF1nd 预览版 / MiChongs / 官方预览版的最新版本、下载失败：GitHub API 未登录每个 IP 每小时只有 60 次，机场共享出口经常被别人用完。现在 API 限流或连不上时改读 GitHub 发布页的订阅源（releases.atom，不占 API 次数）取版本号
- 版本列表 5 分钟内重复查询直接用上次的结果，「全部检查」不再一次连查 6 次 API；下载时的 SHA256 校验值直接从版本列表里取，省掉每个文件一次 API 请求
- 限流后 15 分钟内所有 GitHub API 请求（含面板更新）都先退避，提示改为「GitHub API 暂时限流，约 N 分钟后恢复」，不再显示一长串原始错误
- 新增可选的 GitHub Token（设置 → 备份与更新 → 面板更新）：填一个不勾任何权限的 Personal access token，额度提高到每小时 5000 次。只发给 api.github.com，不会发给加速镜像，也不写进备份文件；也可用环境变量 SHUNT_GH_TOKEN

## v8.10.3 订阅凭据解析、hy2 端口跳跃、按钮防连点
- 订阅里没加引号的密码 / UUID 等不再被改写：password: 12.50 以前变成 12.5、0123 变成 83（八进制）或 123、true 变成 True、1:20 变成 80（六十进制），节点连不上。现在 password、uuid、auth、auth-str、psk、private-key、public-key、short-id、obfs-password、token、username 这些字段按原文保留；装没装 PyYAML 都一样
- hy2 / hysteria2 链接支持端口跳跃：mport=20000-30000（也认 20000:30000、多段逗号分隔）和 hop_interval / hopInterval，sing-box 下生成 server_ports 与 hop_interval，主端口不变；Clash 订阅里的 ports 写成「20000:30000」时以前会生成错误的端口范围，现在也能正确转换
- 规则：DOMAIN-WILDCARD 支持 ?（匹配一个字符，如 img?.example.com），以前在 sing-box 下永远匹配不到
- 概览「出口 IP」：几个页面同时打开时不再一个接一个排队等查询（以前最后一个要等几分钟）；同一时间只查一次，其他请求先显示上次的结果
- 界面：删除自定义规则、规则集前先确认；切换代理模式、保存 DNS / 定时任务 / 面板密码、发送 Telegram 测试、广告拦截域名检测在请求完成前按钮不可再点，避免重复提交；站点延迟定时检测和手动点击不再同时进行；内核后台下载进度连续 10 次拉取失败时停止轮询并提示原因
- 删除节点接口校验参数，传错格式时返回明确的错误，不再报内部错误

## v8.10.2 全面体检：按钮、分流规则、稳定性
- 重启内核不再丢上次的崩溃原因：启动前把上次日志末尾存到 /var/log/mihomo.log.prev，「日志」页在新日志不足时一并显示上次运行的最后几行；上次运行里的 panic / fatal 记进「诊断」
- 看门狗：内核起来几十秒又崩时不再无限重启、刷屏推送；要连续正常 5 分钟才清零，第 3 次崩溃起切直连并每 5 分钟重试
- 数据文件：多线程同时写不再互相截断，data.json 写入前 fsync，解析失败时先备份成 data.json.corrupt 再处理，订阅和节点不会被默认值冲掉
- 健康检查、内核预下载不会同时跑两次；流量统计按设备 / 节点每天最多 1000 条，其余并入「其他」；日志流、测速不再挂住或泄漏连接
- 节点链接：trojan / anytls 密码里带冒号能正确解析；hy2 链接没写端口时默认 443；带 TLS 的 SOCKS5 节点单独报错跳过，不再让整份配置校验失败
- DNS：#DIRECT / #REJECT 等写法不再让 sing-box 启动报错；hosts 规则最先生效（和 mihomo 一致）；用户自己的 ad- 开头规则集不再被当成广告拦截
- 规则：AND / OR / NOT 里的 IP 规则会先解析域名；规则集里 +.a.com、*.a.com 能命中，单个 IP 自动补 /32 / /128；节点里已有 direct 时不再重复补出站；规则集不能再用内置保留名
- 界面：所有请求加超时，断网或面板重启时按钮不会一直卡在「测速中…」，并提示原因；同名订阅 / 规则集、清空全部规则、删除背景图前先确认；保存规则时连改不会互相覆盖；健康检查、内核进度轮询不再重复；备份、测速、DNS 健康配置等失败时显示具体原因

## v8.10.1 去掉重复的「内核更新」卡片
- 去掉单独的「内核更新」卡片（和「已下载的内核」列表重复）：检查更新、下载最新、重新安装、回滚都在「内核」卡片里完成；正在使用的内核点它那一行的「更新 / 回滚」，进度显示在同一张卡片里。顶栏「内核」版本点击后跳到「检查更新」
- 「全部更新」不再在后台改动正在使用的 sing-box 版本的缓存，列表里正在使用的那一行显示实际运行的版本

## v8.10.0 多内核缓存：切换内核不用重新下载
- 「内核切换」可以直接选 6 个内核：mihomo、mihomo Smart、sing-box 官方版、sing-box reF1nd（正式版）、sing-box reF1nd 预览版、sing-box MiChongs（reF1nd 只发 amd64 / arm64，其他架构只显示官方版和 MiChongs）
- 每个内核单独存一份（sing-box 存在 /usr/local/lib/shunt-cores，可用环境变量 SB_CACHE 改），切换时直接用已下载的程序；缓存里没有的才下载。原来在用的 sing-box 也会存进缓存，切走再切回来不用下载
- 自动下载全部内核：面板启动约 3 分钟后检查一次，之后每 12 小时检查一次，只有上游发了新版本才重新下载；下载失败保留旧程序。可在「内核切换」里关掉；剩余空间不足 150 MB 时跳过
- 正在运行的内核不会在后台被替换，仍用「内核更新」手动更新；用「内核更新」更新 sing-box 后，新程序同时存进对应版本的缓存
- 新增「已下载的内核」列表：显示每个内核已下载的版本和上游最新版本，可手动「检查更新」、单个「下载最新 / 重新下载」或「全部更新」
- 切换失败（配置校验不过、30 秒内没响应）时把 sing-box 程序也换回原来的版本，并按原版本重新生成配置（官方版 ↔ 魔改版的负载均衡组）

## v8.9.9 内核更新下载失败提示修正
- 内核更新下载失败时不再误报「下载的 sing-box 无法运行（架构不匹配或文件损坏）」：以前连不上 GitHub（如 SSL UNEXPECTED_EOF_WHILE_READING）也这么提示。现在分三种说：没下载下来（检查网络和代理节点）、GitHub 上没有这个文件（HTTP 404，发布者撤下或还在上传）、下载到了但跑不起来
- 下载失败时列出每种方式（加速地址 / 代理 / 直连）各自的错误，以前只显示最后一次直连的错误
- 魔改版上游暂时一个 Release 都没有时（如 reF1nd 撤下重发），提示「目前没有可用的 Release」，不再是笼统的「获取版本号失败」

## v8.9.8 诊断改进
- 诊断「面板内部错误」不再记 GitHub API 限流（HTTP 403 rate limit exceeded）：未登录每个出口 IP 每小时只有 60 次，家宽 CGNAT / 共享出口容易被用完，这不是面板故障，更新照样进行（只是不走加速镜像）。限流后 15 分钟内不再请求 GitHub API
- 诊断「核心」检查：一次 /version 超时会复查一次再下结论；并区分「进程在运行但控制器无响应（内核卡死 / 内存不足）」和「核心进程未运行（崩溃 / 被系统杀掉）」，给出对应的处理建议
- 诊断列表排版：名称列不再被长详情挤成一字一行

## v8.9.7 DNS 在线泄露检测报错修复
- 在线泄露检测报「在线检测失败：'str' object has no attribute 'get'」：bash.ws 没收到任何解析请求时返回 {"error": ...}，以前当列表处理就报错。现在显示「bash.ws 没有记录到解析请求」
- 根本原因：sing-box 内核的 Clash API 没有 /dns/query，测试域名根本没被解析。sing-box 内核下改为直接向 DNS 端口 1053 发 TXT 查询（A / AAAA 在 fake-ip 模式下只返回假地址、不查上游），在线检测恢复正常；mihomo 内核不变

## v8.9.6 sing-box 内核下 HY2 / TUIC 节点大量超时
- 机场的 Clash 订阅常给所有节点都带 `client-fingerprint`（uTLS 指纹）：mihomo 对 hy2 / tuic / hysteria 这类 QUIC 协议直接忽略，sing-box 生成配置时却照写 `tls.utls`，而 sing-box 的 QUIC 不支持 uTLS，每次连接都报 `unsupported usage for uTLS`，延迟测试全部显示超时。现在 QUIC 协议的节点不再写 uTLS（vless / trojan 等 TCP 协议照旧）
- hy2 端口跳跃：订阅里的 `hop-interval` 转成 sing-box 的 `hop_interval`（以前丢掉，固定用 sing-box 默认 30 秒）

## v8.9.5 PC 端下拉列表看不清
- 桌面浏览器（Windows / Linux 的 Chrome、Edge、Firefox）打开原生下拉列表（策略组选节点、内核更新的版本等）时，选项是系统白底配面板的浅色文字，几乎看不清：现在选项用主题的不透明底色和文字色，当前项高亮为主题色，所有主题（含浅色和各配色皮肤）都适配
- 页面声明 `color-scheme`，下拉框、滚动条等原生控件跟随深 / 浅主题；鼠标设备上滚动条改为跟随主题的细滚动条

## v8.9.4 Docker 适配 NAS / Debian / Ubuntu 宿主机
- 宿主机 FORWARD 被 Docker 改成 DROP 时（局域网经旁路由转发的流量被丢，TUN 模式整个局域网断网），入口脚本自动在 `DOCKER-USER` 链放行局域网网卡，`docker stop` 时撤掉；iptables-nft（Debian 11+ / Ubuntu 20.04+）和 iptables-legacy（群晖、老系统）都处理，镜像新增 iptables-legacy。宿主机已有同样规则时不动；`SHUNT_FORWARD_FIX=0` 关闭，`SHUNT_LAN_IF` 指定网卡（默认取默认路由所在网卡）
- TProxy 用不了时（群晖等老内核没有 nf_tables / nft_tproxy，会报 `cache initialization failed`），启动日志打出宿主机内核版本并建议改用 TUN；全新安装直接默认 TUN 模式
- 检测到宿主机开着 ufw / firewalld 时，按局域网网段给出放行命令（默认拒绝入站，局域网连不上面板、DNS 和透明代理）
- 文档：docs/docker.md 新增「NAS / Debian / Ubuntu」一节：环境变量表，群晖（tun.ko、开机任务）、威联通（8080 被占用）、飞牛 / Unraid / OMV、Debian / Ubuntu 的要点

## v8.9.3 分支改名：Hk001 → shunt
- 仓库分支 `Hk001` 改名为 `shunt`（sing-box 专用版 `HK003` 改名为 `shunt-singbox`）：安装 / 离线安装命令、面板在线更新源、CI 都改用新分支
- 已安装的设备照常在线更新：旧分支 `Hk001` 保留并同步到这一版，更新后自动改从 `shunt` 获取；Docker 标签 `hk001` 继续可用

## v8.9.2 顶栏内核版本不再被截断
- 手机等窄屏上，魔改版 sing-box 的长版本号（如 1.15.0-alpha.13-xiaobaf14g.5）会把顶栏「内核」挤出屏幕：现在去掉 `sing-box ` 前缀，仍放不下时显示省略号，鼠标悬停 / 长按可看完整版本
- README 精简并更新截图；Docker 完整说明移到 [docs/docker.md](docs/docker.md)

## v8.9.1 面板端口可改（Docker 与实机）
- Docker：8080 被占用时加环境变量 `PANEL_PORT=8081`（docker run `-e PANEL_PORT=8081`，compose 写在 environment 里）。容器是 host 网络，`-p` / `ports` 端口映射本来就不起作用；以前 -e PANEL_PORT 也到不了面板（OpenRC 启动服务时清掉了容器环境变量），镜像自带的健康检查写死 8080。现在入口脚本把端口写进 /etc/conf.d/shunt，健康检查和启动日志里的面板地址都用实际端口；也可以直接挂载 /etc/conf.d/shunt
- 实机：在 /etc/conf.d/shunt 写一行 `PANEL_PORT=8081`，再 `rc-service shunt restart`；init.d/shunt 会把它传给面板（以前要写 `export` 才生效），安装完成提示显示实际端口
- PANEL_PORT 不是 1-65535 的整数时改用 8080（以前 int() 直接抛异常，面板起不来）；和核心端口 7890 / 7893 / 1053 / 9090 重复时 Docker 启动日志给出提醒
- 文档：README、Docker Hub 说明补充改端口的方法

## v8.9.0 可选面板密码、真实内核校验进 CI、接口与测试按模块拆分
- 安全：新增可选的面板密码，默认不开启、行为与以前完全一样。设置后所有 /api 请求都要登录（浏览器用 30 天的 HttpOnly 会话 Cookie，脚本加请求头 `X-Shunt-Auth: 密码` 或 `Authorization: Bearer 密码`），面板显示登录框；同一来源连续输错 5 次锁 60 秒。设置方式：设置 → 通知与安全 → 面板密码，或 `python3 /opt/mihomo-panel/server.py --password <新密码>`（`--password off` 关闭，忘记密码时也用它；Docker 里用 `docker exec shunt python3 /opt/mihomo-panel/server.py --password <新密码>`）。只保存 PBKDF2 哈希，备份导出 / 快照恢复不带出、不覆盖；局域网 / Host / X-Shunt 头检查照旧
- 安全：开了 `--allow-public on` 或 `--allow-host` 却没设密码时，面板启动时记一条警告，面板顶部一直显示红色提醒
- CI：新增「真实内核校验」：下载固定版本的 mihomo / sing-box（`tools/corecheck.sh`，本地同样可跑），在 selftest.sh 的全部场景之外再用裸 IPv6 DNS、AND / OR / NOT 逻辑规则（含 IN-TYPE）、带端口的 classical 规则集、fake-ip 开 / 关、广告拦截等场景生成配置，用 `mihomo -t` 和 `sing-box check` 校验，classical 规则集转换结果再用 `sing-box rule-set compile` 校验
- CI：单元测试附覆盖率报告（只报告，不设门槛）；推送到 Hk001 且版本号变化时自动开一个「同步 Hk001 vX.Y.Z 到 HK003」的 issue，正文为本版更新记录
- 代码：shunt/webapi.py（约 2000 行）按接口分组拆成 webapi_base / webapi_nodes / webapi_subs / webapi_rules / webapi_sys，请求处理逻辑不变；server.py 仍是单文件
- 测试：tests/test_v*.py 按模块整理为 test_dns / test_rules / test_adblock / test_groups / test_subs / test_webapi / test_network / test_core / test_singbox / test_frontend / test_deploy / test_restore 等，用例一个不少；`test_version.py` 检查版本号；顺带修好一个单独运行会失败的订阅节点接口用例

## v8.8.0 全面修复：DNS、规则、广告统计、规则测试、按钮
- DNS：不带方括号的 IPv6 DNS 地址（2400:3200::1、udp://2400:3200::1、带 #策略组 的也一样）自动补上方括号；以前原样写进配置，mihomo 解析不出端口拒绝启动，sing-box 生成配置直接报错，保存 DNS 后两个内核都起不来
- 规则（sing-box）：逻辑规则里有「永不命中」的子条件（如 TProxy 模式下的 IN-TYPE,TUN）时按真值化简：OR 保留其余条件、NOT 取反为永远命中；以前整条规则被丢掉
- 规则（sing-box）：classical 规则集里的 DST-PORT / 进程名 / 来源 IP 等条件各自成条，不再和域名 / IP 合并成一条（sing-box 里这些字段是「且」，以前变成「a.com 且 443 端口」才命中）；规则集里的 GEOSITE / GEOIP 引用跳过，不再写出 sing-box 加载不了的规则集文件
- 广告 / DNS 统计：sing-box 的「平均解析耗时」探测改查 TXT 记录；fake-ip 模式下 A 记录由 Fake-IP 立即返回，以前恒显示 1~2 ms，还每分钟往 Fake-IP 映射表塞随机域名
- 规则测试：mixed 端口连不上时也会停掉日志订阅线程（以前每测一次泄漏一个挂着的日志连接）；GEOIP,private 已按解析出的 IP 判断，不再列入「无法确定」；端口范围写错（443-abc）不再报内部错误
- 性能 / 稳定：局域网设备反向解析遇到非法主机名（UnicodeError）不再让解析线程退出，之后设备名照常解析
- 按钮：订阅「更新」请求的订阅已被删除时返回「订阅不存在」，name 类型不对返回 400，不再报一串核心错误 / 500

## v8.7.9 清理与小修
- 域名过滤：支持 AdGuard DNS 的精确规则 |a.com^ 与 @@|a.com^（只匹配 a.com 本身，不含子域），以前整行被当成无法识别跳过；解析器版本 +1，已下载的列表会尽快按新规则重新转换。用户自定义白名单里的 @@|a.com^ 仍按含子域处理
- 内核切换 / 内核更新页不再每次打开都执行 sing-box version（当前版与 .bak 各一次，最长 15 秒），改为按文件变更缓存，执行失败不缓存

## v8.7.8 代码审查修复
- 安全：所有 /api 的 GET 请求也要求 X-Shunt 头（favicon、日志流除外），局域网里的网页不能再用 <img> 跨站触发测速（每次下载 50 MB）、批量延迟 / 解锁 / DNS 泄露检测
- sing-box 能力检测（gVisor、自有协议栈、魔改版）执行 version 失败时不再缓存结果，60 秒后重试；以前一次超时就可能把 gVisor 误判为有，1.15 内核写入 mixed 启动失败，TUN 模式下局域网断网
- TUN 启动失败的提示和诊断建议按内核实际情况给出协议栈：没编译 gVisor 时建议「默认」或 system，不再一律建议 gvisor
- 广告列表整体超时后，迟到的下载不会再覆盖列表文件（先写临时文件，确认未超时再换上）；已删除列表的旧记录会清掉，停用列表不再导致每次重启全部重下
- 接口参数类型校验：/api/adblock/update 的 ids、/api/proxymode 的 tun、/api/devices 的 devices 类型不对时返回 400，不再 500
- data.json 被改成数组 / 字符串时按空数据处理，面板不再所有接口 500
- 旧版 Python（3.12 / 3.11.4 之前）恢复备份不再报 filter 参数错误
- 日志流连接在任何情况下都会关闭 socket；读核心 PID 文件后关闭文件
- 概览「平均解析耗时」无数据时不再误显示「sing-box 内核不支持」

## v8.7.7 域名过滤预设加入 Adblock Plus 的 EasyList
- 「域名过滤」预设新增 EasyList（国外 · 网页）和 EasyList China（国内 · 网页），即 Adblock Plus 默认订阅的两份列表
- 只取其中 ||domain^ 整域名规则（拦截）与 @@||domain^（放行），转换成 sing-box / mihomo 规则集；元素隐藏（##）和按路径拦截需要 HTTPS 解密，代理层不处理，跳过的条数会显示在列表信息里
- 已在用的列表不受影响，需要时在预设里勾选添加

## v8.7.6 TUN 协议栈新增「默认」：sing-box 1.15+ 用自有协议栈
- sing-box 1.15 起 sing-tun 改用自有 TCP/IP 协议栈，官方说性能、能耗、内存都明显好于 system / gVisor；`stack` 参数已废弃（1.17 移除），不写才会用上新栈
- 1.15+ 官方构建默认不再编译 gVisor，reF1nd 和 MiChongs 的 1.15 预览版也一样，所以 v8.7.5 里 reF1nd 预览版选 mixed 也显示 system（以前说 reF1nd 带 gVisor 只对 1.14 正式版成立）
- 「设置 → 代理方式 → TUN 选项 → 协议栈」新增「默认」并设为新装默认值：sing-box 配置里不写 stack；旧版 sing-box 由内核自选，mihomo 按 mixed
- 选 mixed / gvisor 但内核没有 gVisor 时：1.15+ 自动改用自有协议栈（以前改用 system），旧内核仍改用 system
- 协议栈下方显示实际生效的栈（如「实际生效：sing-tun 自有栈」）；1.15+ 选 system 时提示 stack 已废弃；概览同步显示

## v8.7.5 TUN 显示实际生效的协议栈
- 魔改版 MiChongs 内核没有编译 gVisor，选 mixed / gvisor 时面板会自动改用 system；以前界面上仍显示 mixed，容易误以为两个内核跑的是同一种 TUN 模式
- 「设置 → 代理方式 → TUN 选项」在协议栈下方提示「当前内核没有编译 gVisor，实际生效：system」
- 概览的代理方式也显示实际协议栈，如「system（无 gVisor） · Meta」
- 对比不同内核的延迟和节点速度时，建议把协议栈设成相同（如都用 system）再测

## v8.7.4 内核选择新增「魔改版 reF1nd 预览版」，加回「魔改版 MiChongs 预览版」
- 「内核更新」多了一项「魔改版 reF1nd 预览版（多节点聚合）」：安装 reF1nd 最新的 alpha 预发布版（如 1.15.0-alpha.13-reF1nd），「魔改版 reF1nd 正式版」仍装最新正式版（如 1.14.3-reF1nd）
- 版本标签细分为「魔改版 reF1nd 正式版 / 预览版」；装的是预览版时，打开设置会自动选中这一项
- 加回「魔改版 MiChongs 预览版（多节点聚合）」：任何架构都安装 MiChongs 最新发布版（如 1.15.0-alpha.13-xiaobaf14g.1）；装的是 MiChongs 时打开设置会自动选中这一项
- reF1nd 没提供的架构（armv7 等）选 reF1nd 两项也会退回 MiChongs 最新发布版

## v8.7.3 内核版本标记清楚：官方稳定版 / 官方预览版 / 魔改版 reF1nd / 魔改版 MiChongs
- 「内核更新」下拉框改为「官方稳定版」「官方预览版 Alpha」「魔改版 reF1nd 正式版（多节点聚合）」；以前魔改版还写着 MiChongs，看起来像没有 reF1nd 可选
- 检查更新的结果、可回滚的旧版本、「内核」页的当前版本，都按版本号标出是哪个版本（1.14.3-reF1nd → 魔改版 reF1nd，-xiaobaf14g → 魔改版 MiChongs，1.12.10 → 官方稳定版，-alpha.N → 官方预览版）

## v8.7.2 魔改版 sing-box 改装 reF1nd 正式版
- 「内核更新 → 魔改版」以前装 MiChongs/sing-box：只发 alpha 预发布版（10 月 17–26 日就发了 5 个），也没编译 gVisor
- 现在 amd64 / arm64 装 reF1nd/sing-box-releases 的最新正式版（目前 v1.14.3-reF1nd）：有 loadbalance 负载均衡组（轮询 / 一致性哈希），编译了 gVisor，Alpine 上用 -musl 包（不行再试 -purego、-glibc）
- reF1nd 不提供的架构（armv7、mips 等）继续装 MiChongs 的最新预发布版
- 内核状态按版本号显示是哪家魔改版（reF1nd / MiChongs）
- 下载地址可用 SB_FORK_REPO / SB_FORK_API（reF1nd）、SB_FORK2_REPO / SB_FORK2_API（MiChongs）环境变量改

## v8.7.1 国内测速改为 12 条连接、多源同时下载
- 国内测速以前 4 条连接只连一个源，腾讯 CDN 对单条连接限速（约 25M），结果总卡在 100M 左右，宽带再快也测不出来
- 现在国内 12 条连接，同时分摊到所有能连上的下载源（腾讯、360、腾讯 IPv6），下载源显示为「dldir1.qq.com + down.360safe.com」；国外仍是 4 条连接经代理下载 Cloudflare
- 测速卡片显示本次用了几条连接

## v8.7.0 新增「测速」页：国内 / 国外分开测网速
- 导航「设置」前新增**测速**页（地址 `#speed`），国内、国外两张卡片分开测，一眼看出是宽带慢还是代理慢：
  - **国内测速**：不走代理，直连下载腾讯（微信安装包）/ 360 的国内 CDN，延迟测百度
  - **国外测速**：经 mixed 端口按当前规则走代理，下载 Cloudflare 测速文件（备用 CacheFly），延迟测 Google
- 每项 4 条连接并发下载 10 秒（单连接测不满百兆以上宽带），显示平均速度、每秒峰值、延迟、下载量和下载源；进行中实时刷新速度和进度条
- 「全部测速」先测国内再测国外（同时测会互相抢带宽）；同一时间只跑一项
- 最近 30 次结果保存为测速记录（`speed_hist.json`）
- 设置 → 系统优化里的「下载测速」保留不变
- 新增测试 `tests/test_v8700.py`，版本号断言移到新文件；旧测试的导航页列表加上「测速」

## v8.6.2 修复魔改版 sing-box 在 TUN 模式下起不来
- 魔改版（MiChongs）sing-box 编译时没带 gVisor（`version` 的 Tags 里没有 `with_gvisor`），TUN 协议栈选 gvisor 或 mixed（默认，UDP 走 gVisor）时启动即报「gVisor is not included in this build」退出；`sing-box check` 不创建协议栈，校验照样通过，于是更新到魔改版后 30 秒内未响应、自动恢复原版本
- 现在生成 sing-box 配置时检测内核有没有 gVisor：没有就把 TUN 协议栈自动改用 system，并给出提示；设置里保存的协议栈不变，换回官方版后照旧使用 gvisor / mixed
- 读不到 Tags（未安装、旧版本）时按有 gVisor 处理；mihomo / Smart 不受影响
- 新增测试 `tests/test_v8620.py`，版本号断言移到新文件

## v8.6.1 内核启动失败时保留报错日志
- 更新 / 切换 / 回滚内核后新核心 30 秒内没起来时，以前自动恢复原版本只提示「30 秒内未响应」：恢复时会重启核心，而核心启动前会清空 /var/log/mihomo.log，新核心的报错跟着被冲掉，看不出为什么起不来
- 现在恢复之前先取核心日志：报错行（FATAL / ERROR / panic）直接写进失败提示，同时记入面板日志 / 诊断（「核心启动失败」），日志末尾 60 行另存到 /var/log/shunt-core-fail.log，下次失败时覆盖
- 涉及 sing-box 更新（含魔改版）、mihomo / Smart 内核更新与回滚、切换内核
- selftest.sh：魔改版 sing-box 下允许 loadbalance 与地区哈希组（以前用魔改内核跑自测全部误报失败）
- 新增测试 `tests/test_v8610.py`，版本号断言移到新文件

## v8.6.0 负载均衡组可选轮询
- 自定义「负载均衡」策略组新增**策略**选项：
  - **一致性哈希**（默认）：同一目标域名固定走同一个节点，登录 / 流媒体等会话稳定
  - **轮询**：每条新连接依次换下一个节点，同一域名的多条连接（多线程下载等）会同时分到多个节点；出口 IP 会变化，对 IP 敏感的网站建议用一致性哈希
- 魔改版 sing-box 内核与 mihomo 内核都按所选策略生成；官方 sing-box 下仍降级为自动测速
- 地区 `⚖️ X哈希` 组保持一致性哈希；已有组不变
- 新增测试 `tests/test_v8600.py`

## v8.5.0 新增魔改版 sing-box 内核 + 多节点聚合
- 「设置 → 核心 → 内核更新」选 sing-box 时多了一个版本：**魔改版（MiChongs · 多节点聚合）**，来自 [MiChongs/sing-box](https://github.com/MiChongs/sing-box)（基于 reF1nd），总是安装最新发布的版本（目前 1.15.0-alpha.12-xiaobaf14g.8）；同样校验 GitHub 的 SHA256、先检查能否运行和读取当前配置，失败自动换回旧版本，可随时回滚或切回官方版
- **多节点聚合**：以前用 sing-box 内核时负载均衡组会降级成自动测速；魔改版内核有 `loadbalance` 出站组，面板检测到魔改版后（按版本号后缀识别）：
  - 地区 `⚖️ 日本哈希` 等组按 loadbalance 运行（一致性哈希），连接分摊到该地区全部节点，自动跳过不健康的节点
  - 自定义「负载均衡」组也真正聚合多个节点
  - 故障转移组仍按自动测速运行；mihomo / Smart 内核不受影响
- 官方版 ↔ 魔改版切换 / 回滚时自动按新内核重新生成配置，换回官方版时聚合组自动并入同地区「竞技」，不会因为 `unknown outbound type: loadbalance` 起不来
- 新增测试 `tests/test_v8500.py`，版本号断言移到新文件

## v8.4.22 修复广告拦截页一直显示「正在更新…」
- 广告列表其实已经更新完、规则已生效，但页面还停在「● 正在更新…」，按钮也一直灰着：更新期间页面每 2.5 秒查一次状态，只要有一次请求失败（核心重载时的短暂断连、手机切到后台导致请求中断等），轮询就停了；而每 30 秒的定时刷新又恰好在「正在更新」时跳过，于是页面永远卡住，只能手动刷新
- 现在请求失败时只要还在更新就 5 秒后继续查；页面从后台切回前台时立即刷新一次状态；30 秒定时刷新不再因「正在更新」跳过
- 新增测试 `tests/test_v8422.py`，版本号断言移到新文件

## v8.4.21 修复 CI 检查：清理测试里没用到的 import
- `test_v8419.py / test_v8420.py` 里有没用到的 import（json、tests.helper.server），pyflakes 检查报错导致 CI 不通过；已删除，功能无变化
- 版本号断言改为 8.4.21

## v8.4.20 广告列表下载：GitHub 加速、真实失败原因、失败自动补下
- 广告列表（raw.githubusercontent.com 上的秋风、blackmatrix7、HaGeZi、Smart-TV 等）下载以前只试「经代理 → 直连」，没用「GitHub 加速」设置；全部失败时只显示最后一条原因：国内直连 raw.githubusercontent.com 常被 DNS 污染成 0.0.0.0，于是显示「目标地址非公网，已拦截（SSRF 防护）」，真正的代理失败原因被盖掉
- 现在依次尝试：GitHub 加速（设置了时）→ 经代理 → 直连，失败时把每条路的原因都列出来；直连被污染改称「DNS 解析到非公网地址（可能被污染）」；核心没在运行时不再白试代理
- 定时更新广告列表前先等核心起来（开机 / 升级后核心还没就绪时，国外列表只能直连）；有列表下载失败时 10 分钟后自动补下，最多 3 次，不用再等一整天
- 新增测试 `tests/test_v8420.py`；`tests/test_v8419.py` 的版本断言移到新文件

## v8.4.19 修复开启广告拦截后打不开百度百科等网站
- 修复广告列表里的元素隐藏 / 脚本注入规则被当成整站拦截：「AdGuard 中文」等 uBlock 格式列表里有 `baike.baidu.com##.pinzhuanWrap` 这类只隐藏页面元素的规则，解析时按 `#` 截断成 `baike.baidu.com`，结果整个百度百科（还有 mbd.baidu.com 等）被 REJECT，sing-box 和 mihomo 都受影响。现在 `##`、`#@#`、`#?#`、`#$#`、`#%#` 规则一律跳过
- 已下载的广告列表会在升级后由定时任务尽快重新下载转换（列表记录解析器版本，旧版本转换的视为过期）；关闭了自动更新的，在「广告拦截」里点一次「更新」即可
- 新增测试 `tests/test_v8419.py`；`tests/test_v8418.py` 的版本断言移到新文件

## v8.4.18 启动提速：内嵌模块字节码缓存
- server.py 内嵌的约 50 万字节模块源码以前每次启动都要重新编译（exec 字符串没有 .pyc）：启动面板、核心启动前的 `--gen`、每条命令行都要付这笔开销。现在第一次编译后把字节码压缩存到安装目录的 `__pycache__/server-embedded.<解释器>.bin`（约 400KB），之后直接加载；实测导入时间约减半（0.21 秒 → 0.09 秒，路由器上节省更明显）
- 缓存按解释器版本 + 内嵌源码校验和失效：在线更新、回滚、手动替换 server.py 后自动重新编译；缓存损坏、目录只读时照旧现编译，不影响功能；设置环境变量 `PANEL_NO_CODE_CACHE=1` 可关闭
- 异常堆栈仍显示 `shunt/xxx.py` 的文件名和出错行
- 测试：`tests/test_fd_limit.py` 读文件改用 with，不再报 ResourceWarning
- 用真实内核验证：mihomo v1.19.15 `-t`、sing-box 1.14.4 `check` 均通过（ss / vmess / vless reality / trojan / hysteria2 / tuic 节点）
- 新增测试 `tests/test_v8418.py`；`tests/test_v8417.py` 的版本断言移到新文件

## v8.4.17 接口入参校验：规则测试 / 订阅 / 节点等不再 500「内部错误」
- 规则测试：目标只填了协议头（如 `http://`、`https:///path`）时，前端判断非空放行，后端清洗后为空抛 ValueError，接口回 500「内部错误」。现在回 400「请输入域名或 IP」（与广告拦截查询的处理一致）
- `/api/subs`、`/api/nodes`、`/api/dnsquery`、`/api/backup/delete`：字段传了数字、列表等非字符串时直接调用 `.strip()` / `.splitlines()` 抛 AttributeError，回 500「内部错误」。现在统一按字符串处理，给出正常的错误提示；`/api/backup/restore`、`/api/health/unhide`、`/api/adblock/check` 一并加固
- 新增测试 `tests/test_v8417.py`；`tests/test_v8416.py` 的版本断言移到新文件

## v8.4.16 Docker 镜像（amd64 / arm64），推送到 Docker Hub 和 GHCR
- 新增 Docker 镜像：`skycn2022/shunt`（Docker Hub）、`ghcr.io/skycnhe/shunt`（GHCR），`linux/amd64` + `linux/arm64`，标签 `latest`、`hk001`、`v<面板版本>`。基于 Alpine 3.24，内置面板、mihomo / mihomo Smart / sing-box 三个内核、geo 数据、LightGBM 模型和 sing-box 默认规则集，内容由离线安装包脚本 `.github/offline/build.sh` 准备（同一套下载和三内核自测，自测不过不出镜像）
- 运行方式：`network_mode: host` + `NET_ADMIN`（建议加 `NET_RAW`）+ `/dev/net/tun`，数据卷 `/data`（面板设置、mihomo / sing-box 配置与数据都在里面，`/etc/mihomo-panel`、`/etc/mihomo`、`/etc/sing-box` 是指向它的软链接）。宿主机要加载 `nft_tproxy` / `tun` 模块并开启 `ip_forward`；Docker 把 FORWARD 默认策略改成 DROP 时要放行局域网网卡转发。README 新增「Docker」一节，含 docker run / docker-compose 示例和宿主机准备
- 容器里用 OpenRC 的 `rc-service` 管面板（shunt）和核心（shunt-core），和实机共用同一份 init.d 脚本：面板的启动 / 停止 / 重启、看门狗、在线更新和切 HTTPS 后重启面板都照常工作。入口脚本（tini 下运行）负责准备数据卷（geo 数据、规则集没有才复制）、每次启动重建 OpenRC 状态、清理上次被强杀留下的 nftables 表和策略路由、核心在面板里被手动停止过就不自动启动、面板意外退出时拉起；`docker stop` 时先删透明代理规则（局域网立即直连）再停面板和核心。镜像升级时和 install.sh 一样先记下各策略组的选择；启动时检查 TProxy（探测语句与 tproxy.sh 实际下发的一致）、TUN 设备和宿主机 ip_forward，缺什么在 `docker logs` 里提示
- GitHub Actions 新工作流 `Docker image`：面板版本变化、Docker 相关文件变化或手动触发时，在 amd64 / arm64 原生 runner 上分别构建，并用 host 网络实际起容器测试（面板可访问、核心运行、TProxy 规则挂上、面板重启核心、面板自重启、`docker stop` 后规则撤干净、再次启动），通过后合并多架构清单推送到 GHCR；仓库 Secrets 里有 `DOCKERHUB_TOKEN`（用户名 `DOCKERHUB_USERNAME`，默认 skycn2022）时再复制到 Docker Hub，没有就跳过
- install.sh：安装结束时的 TProxy 探测语句缺少 `meta nfproto ipv4`，nft 在 inet 表里会拒绝这种写法，所以即使内核支持 TProxy 也提示「TProxy 不可用」（实际透明代理照常工作，tproxy.sh 的写法一直是对的）。现在与 tproxy.sh 写法一致（GitHub runner 上实测：旧写法被拒绝、新写法通过）
- `.github/offline/build.sh` 新增 `NO_APK=1`（不下载 apk 离线源）、`NO_TAR=1`（自测后不打 tar 包）供镜像构建用，离线安装包打包不受影响；顺带修正离线包 `offline/VERSION` 的面板版本写成两行（server.py 里内嵌的 base.py 也有一行 `PANEL_VERSION`）
- 面板代码没有改动；Dockerfile、入口脚本不在在线更新清单里，不会下载到设备
- 新增测试 `tests/test_v8416.py`（Dockerfile / 入口脚本 / 工作流 / README 之间的约定）；`tests/test_v8415.py` 的版本断言移到新文件

## v8.4.15 直连规则检查：几种写法静默不生效、sing-box 新加的 GEO 规则 / 规则集保存后不生效
- 自定义规则（两种内核）：以下写法以前保存成功、却从不命中，现在保存时和生成配置时自动改正（已保存的旧规则生成配置时也会改正）
  - `DOMAIN-SUFFIX` 的值带前导 `.`、`+.`、`*.`（如 `DOMAIN-SUFFIX,.example.com,DIRECT`）：mihomo 按字面匹配，域名自身和子域都匹配不到（用真实 mihomo v1.19.33 验证）；sing-box 以前只去掉了 `.`，`+.` / `*.` 同样失效 → 去掉前缀（后缀规则本来就包含域名自身及所有子域）
  - `DOMAIN` 的值以 `+.` 或 `.` 开头：永远匹配不到 → 改成 `DOMAIN-SUFFIX`
  - `IP-CIDR` / `IP-CIDR6` / `SRC-IP-CIDR` 只写了单个 IP（没有 `/32`）：mihomo 整份配置校验失败（`payloadRule error`），保存被撤销；sing-box 下能保存，但之后切到 mihomo 会失败 → 自动补 `/32`（IPv6 补 `/128`）
- sing-box：新加的 `GEOSITE` / `GEOIP` 自定义规则、规则集订阅（如「Apple 直连」「微软 直连」快捷按钮）、引用 geosite 的 DNS 策略，保存后提示「已生效」，但对应的 .srs / 规则集文件只有切换内核、定时 GEO 更新或手动「更新」时才下载，文件不存在时规则被整条跳过，要等到下一次 GEO 更新才真正生效。现在每次保存设置重载前，先把本地还没有的规则集文件下载好（最多等 45 秒；已有的文件不重下，所以平时保存不变慢）；下载失败照旧跳过并在警告里提示，10 分钟内保存时不再重试
- sing-box：写在逻辑规则里的 GEOSITE / GEOIP（如 `AND,((GEOSITE,steam),(NETWORK,TCP)),DIRECT`）不在下载清单里，连 GEO 更新也不会下载，这条规则永远被跳过 → 下载清单也扫描逻辑规则，与生成配置时引用的规则集一致
- 透明代理（TProxy + IPv6 + Fake-IP）：Fake-IP 的 IPv6 假地址段（sing-box `fc00::/18`、mihomo `fdfe:dcba:9876::/64`）都落在保留地址 `fc00::/7` 里，nftables 先把它们当保留地址放行、不交给核心，客户端用 AAAA 假地址发起的连接全部不通（只能等回退 IPv4，打开变慢）。现在这两段在保留地址判断之前交给核心
- 检查确认没有问题的环节：直连规则排在广告拦截之后、规则集 / 内置 GEOSITE / GEOIP 分流之前；sing-box 的类型映射（DOMAIN / SUFFIX / KEYWORD / WILDCARD / IP-CIDR / 端口 / 进程 / 逻辑规则）与 mihomo 一致（真实 sing-box 1.14.3 跑过匹配），`sing-box check` / `mihomo -t` 通过；Fake-IP 下直连域名拿到假 IP 后由核心还原域名、用直连 DNS 解析，不需要额外排除；修改规则走热重载，不受 v8.4.11 启动预生成配置（/run/shunt-core.prep）影响
- 与 Hk002 v10.3.11 相同的修复
- 新增测试 `tests/test_v8415.py`（设置 `SHUNT_TEST_MIHOMO` / `SHUNT_TEST_SINGBOX` 时用真实内核校验）；`tests/test_v8414.py` 的版本断言移到新文件

## v8.4.14 修复订阅「更新」显示成功、节点却还是旧的
- sing-box：订阅用第一个 UA（clash.meta）下载到的内容解析不出节点时（机场按 UA 返回网页 / 提示页、格式变了等），以前不再试第二个 UA（v2rayN），而是直接读 mihomo 以前下载的 `/etc/mihomo/providers/<订阅名>.yaml` 当结果，并照常提示「已更新：N 个节点」。这份文件往往是切换到 sing-box 之前留下的，订阅明明换了节点，每次「更新」都显示成功、节点一直是旧的
  - 现在先把每个 UA 都试完（每个 UA 仍是先代理后直连），第一个解析出节点的结果才写入缓存
  - 全部 UA 都解析不出节点时：面板还没有这个订阅的缓存、或 mihomo 的缓存比面板缓存新（刚从 mihomo 切过来）才用 mihomo 缓存兜底，提示里写明「订阅这次没有解析出节点……暂用 mihomo 之前下载的缓存」；否则报「更新失败……（已保留上次的节点）」，不再把旧节点当成这次的结果报成功。原文仍留在 `/etc/shunt/sub-debug.txt`（600 权限）方便排查
- sing-box：订阅更新后策略组名单（策略下拉框里的地区组等）不刷新（同步 Hk002 v10.3.1 的修复）：更新订阅时把订阅节点名单缓存清空、生成配置时直接写缓存，名单版本号一直不变，/api/state 按旧缓存返回，直到下次改设置。现在只让缓存过期、保留旧名单比较，名单变了版本号才会前进
- mihomo / Smart：订阅由 mihomo 自己下载。mihomo 默认开启 ETag：机场或 CDN 回复 304 未修改（或返回的内容与本地缓存一模一样）时，mihomo 只刷新「更新时间」、继续用本地 `providers/<订阅名>.yaml`，更新接口照样返回成功，面板以前只报「已更新」。现在手动更新会对比更新前后的节点名单，完全一样时提示「节点与更新前完全相同：mihomo 拿到的订阅内容没有变化，或机场回复了 304 未修改」，并显示节点数；sing-box 下节点与上次相同也会注明。手动更新与定时更新共用 `schedule.mh_update_subs`
- 排查确认没有问题的环节：订阅节点名单的文件签名缓存（v8.4.10）按 纳秒修改时间 + 大小 + inode，缓存文件每次原子替换，同样大小、同一秒内更新也会失效；/api 应答都是 `Cache-Control: no-store`，前端每次重新请求；sing-box 更新后会比较全部出站并重载
- 与 Hk002 v10.3.10 相同的修复
- 新增测试 `tests/test_v8414.py`（本地订阅服务器 A/B → B/C、同样大小同一秒内，走 /api/subs/update 检查订阅节点、/api/core/providers/proxies、生成的 sing-box 配置；mihomo 用模拟控制器，含 ETag 304；设置 `SHUNT_TEST_MIHOMO=<mihomo 路径>` 时用真实 mihomo 再跑一遍）；`tests/test_v8413.py` 的版本断言移到新文件，`tests/test_v842.py` 的手动更新用例改为 mock `schedule.core`

## v8.4.13 经典布局还原成旧版样子：顶部紧凑统计条 + 横向标签栏
- 设置 → 外观 →「界面布局」选「经典」时，顶栏按 v7.6.x（2026-10-12 前后）的样子还原：一行紧凑的统计小块（上传、下载、累计上传、累计下载、内存，以及后来加的广告拦截、面板 / 内核版本），小标签 + 粗数值、按内容宽度排开；下面一条圆角半透明的横向标签栏，当前页浅色胶囊高亮，背景图透出来
- 经典布局在手机上也用顶部横向标签栏，去掉了底部导航栏和「更多」弹层；标签项与菜单一致：概览、节点、策略组、订阅、规则、DNS、广告拦截、连接、统计、日志、设置（旧版的「检测」页在 v7.7.1 已并入 设置 → 网络，不再单独成页）
- 统计块和标签放不下时自动换行，不横向滚动、不截断、不撑宽页面；「桌面版网站」模式下经典布局的统计条和标签栏也按旧版尺寸显示
- 抽屉布局不变（统计卡网格 + 左侧抽屉）；#hash 直达、返回键、重启 / 停止即时状态等后来的改进两种布局照旧共用
- 与 Hk002 v10.3.9 相同的改动
- 新增测试 `tests/test_v8413.py`、`tests/v8413_frontend.js`；`tests/test_v8412.py` 的版本断言移到新文件，底部栏 /「更多」的用例改为经典布局顶部标签栏

## v8.4.12 界面布局可选：经典横向标签栏 / 抽屉菜单
- 设置 → 外观 新增「界面布局」：「经典（横向标签栏）」/「抽屉菜单（新）」，默认抽屉菜单（与 v8.4.9 起相同）。点选后立即生效，不用刷新页面
- 选择只保存在当前浏览器（与主题一样），手机和电脑可以分别用不同布局；同一浏览器开着的其他面板标签页会跟着切换
- 经典布局还原 v8.4.9 以前的导航：顶栏下方横向标签栏，含「概览」，当前页高亮；手机（≤720 像素）上导航在页面底部（概览、节点、连接、日志 +「更多」），「更多」弹出其余页面，正在看的页面不在底部栏时「更多」显示它的名字。底部栏按钮放大到 52 像素高、图标 22 像素；「更多」弹层支持 Esc 关闭与键盘操作。经典布局下点左上角 Shunt 图标回到概览
- 两种布局共用 v8.4.9 之后的改进：顶栏统计卡网格不截断、顶栏大按钮、地址栏 `#nodes` 等直达、返回键逐页后退、重启 / 停止按钮的即时状态、手机页面不被撑宽；切页仍是同一个函数，各页的加载与刷新不受布局影响
- 切换布局时自动关闭打开着的抽屉或「更多」弹层，焦点不会留在被隐藏的菜单里；深色 / 浅色主题都已适配
- 与 Hk002 v10.3.8 相同的改动
- 新增测试 `tests/test_v8412.py`、`tests/v8412_frontend.js`

## v8.4.11 顶栏「重启」「停止」「启动」提速，停止时更快恢复直连
- 重启 / 启动核心更快：以前每次启动核心，init.d 先起一个 Python 生成配置（`--gen`），固定等 1 秒，再起一个 Python 读透明代理参数（`--tpenv`）后挂 nftables 规则；每起一次 Python 都要重新编译、导入整个面板（沙箱实测约 0.24 秒，路由器上约 0.5～1 秒）。现在：
  - 从面板（顶栏按钮、看门狗、定时重启、切换 / 更新内核）启动或重启时，配置直接在面板进程里生成（与 `--gen` 同一个函数、同一份设置），透明代理参数写到 `/run/shunt-core.prep`，init.d 见到 2 分钟内的这个文件就不再起 Python；开机或在 SSH 里 `rc-service shunt-core restart` 照旧 `--gen`，`--gen` 也顺带写这个文件，省掉第二次 Python
  - 去掉固定的 `sleep 1`：改为每 0.1 秒检查核心是否已监听 DNS（1053）与 TProxy（7893）端口，监听好立即挂规则（最多等 10 秒）。核心 0.3 秒就绪不必再白等；加载大规则集超过 1 秒时，也不会像以前那样先挂规则、把流量导向还没监听的端口
  - 核心刚启动就退出（配置错误等）时不再挂透明代理规则：局域网保持直连，不会被导向不存在的端口而断网；面板照常报「核心没有运行起来」并给出日志
  - 面板确认启动结果改为每 0.1 秒查一次（以前 0.2 秒）；前端每 0.2 秒查一次结果（以前 0.4 秒），完成后立即按结果刷新顶栏的运行状态与按钮，不等下一轮状态轮询
  - 沙箱模拟（真实 Python 与 tproxy.sh、模拟核心 0.3 秒就绪、每条 nft / ip 命令 10 毫秒）：mihomo 重启约 1.8 → 0.8 秒、启动约 1.6 → 0.6 秒；路由器上 Python 更慢，省得更多。sing-box 重启时间主要取决于它自身的退出与加载（正常退出写 Fake-IP 缓存），这部分没有缩短
- 停止核心时更快恢复直连：以前先停核心、等它退出后才撤透明代理规则，sing-box 正常退出时要写 Fake-IP 缓存（最长可等 15 秒），这段时间局域网流量仍被导向正在退出的核心。现在停止前先删掉 nftables 表，流量立即走直连，核心退出后再完整撤一次规则（幂等）
- 停止后清理残留规则：核心 15 秒没有正常退出被强制结束（KILL）时，来不及撤掉 TUN 模式的策略路由（指向 2022 路由表，strict_route 还有 unreachable 规则）和 auto-redirect 的 nftables 表，局域网和本机都会断网。现在停止后检查一遍，只有在一个核心进程都没有时才清理这些残留（核心正常退出时没有残留，只多查 3 条命令）
- 按钮：点「重启」「停止」「启动」后，按钮立即显示「重启中…」「停止中…」「启动中…」，顶栏状态同步显示；进行中三个按钮都禁用（防连点，后端也有锁，多标签页 / 看门狗同时操作会跟着等待），期间实时数据流报告核心暂时不在也不会把按钮切来切去
- 「重启」仍是完整重启（停止再启动核心进程，现有连接会断开），没有改成热重载：手动重启通常就是为了让核心彻底重来（内存、连接、卡死）；保存设置、更新订阅等场景本来就走热重载（mihomo `PUT /configs`、sing-box 重载）
- 与 Hk002 v10.3.7 相同的改动
- 新增测试 `tests/test_v8411.py`、`tests/v8411_frontend.js`

## v8.4.10 sing-box 内核下「全部测速」等只测到部分节点的问题补齐；面板接口提速、减少路由器负载
- 节点测速（sing-box 内核）：节点页「全部测速」、策略组「测速」、概览「测速」、订阅「测速」（healthcheck）和保存设置 / 重载核心后的自动补测，以前在失效节点较多时只测到一部分节点：sing-box 的整组测速同时只测 10 个、整组共用 5 秒超时、只列测通的节点，没轮到测的可用节点延迟一直显示旧值或「--」。现在与 v8.4.8 的健康检查、定时测速一样，结果里缺席的节点逐个再测一次（最多约 1 分钟），测完再刷新列表；订阅「测速」改为只测这个订阅自己的节点（以前测整个「手动选择」组）。mihomo 内核会测完整组，行为不变
- 逐个测速改为全局限流：所有地方合计同时最多 16 个单节点测速（以前每处各 32 个，「全部测速」两个组 + 重载后补测叠加时上百个并发，路由器 CPU 被打满），同一节点同时只测一次；每次补测都有总时间上限，到点没测完的节点本次不下结论
- 节点列表接口（/api/px）瘦身：每个节点只返回最近一条测速记录（界面只用这一条；mihomo 每个测速地址保留 10 条）。实测 500 个节点、两个测速地址时应答从约 1.2 MB 降到约 0.35 MB（压缩后 34 KB → 12 KB），生成耗时降约 20%
- sing-box 内核：打开节点 / 概览页时不再向核心重复要两次完整节点列表；订阅节点名单和订阅更新时间按缓存文件修改时间缓存，不再每次都把全部订阅缓存（常有几百 KB 到数 MB）重新读取解析。实测 3 个订阅共 500 个节点时 /api/px 耗时减半（约 54 → 26 毫秒，路由器上差距按比例更大）
- 连接页改为每 2 秒刷新一次连接列表（表格本来就是 2 秒重画一次，后端连接快照也是 2 秒）：面板整理、压缩连接列表的开销减半；以前每秒拉一次时有一半拿到同一份快照，单条连接的速率会一会 0、一会翻倍
- 与 Hk002 v10.3.6 相同的改动
- 新增测试 `tests/test_v8410.py`

## v8.4.9 导航改为左侧抽屉菜单；顶栏统计卡不再截断；修复手机页面被撑宽
- 导航：去掉顶部的横向标签栏（手机上的底部导航栏一并去掉），所有屏幕宽度统一改为左侧抽屉菜单。点左上角 Shunt 图标（含文字）从左侧滑出菜单，列出 节点、策略组、订阅、规则、DNS、广告拦截、连接、统计、日志、设置，当前页高亮；点遮罩、按 Esc 或选中一页后自动关闭。「概览」作为主页：点菜单顶部的 Shunt 图标回到主页；在其他页面时顶栏 Shunt 旁显示当前页名
- 菜单项 48 像素高、17 号字，便于手指点按；支持键盘操作（Tab / 方向键 / Esc，打开时焦点落在当前页、关闭后回到菜单按钮）；深色 / 浅色主题和背景图下都清晰可读
- 地址栏同步当前页（如 `#nodes`、`#settings`），可直接收藏或分享某一页；手机返回键回到上一页；`#overview`、`#home` 和不认识的地址打开主页
- 顶栏统计卡（上传 / 下载 / 累计上传 / 累计下载 / 内存 / 广告拦截 / 面板 / 内核）改为整齐的网格：宽屏一行 8 张，≤1100 像素两行各 4 张；数值放不下时换行显示，不再被截断或需要左右滑动。手机上 8 张卡全部显示（以前只显示 4 张）
- 修复手机上整页被撑宽、浏览器把页面整体缩小的问题：概览「被拦截域名排行」里很长的域名、统计页「明细」两张表的最小宽度（300 像素）都会超出手机屏幕
- 平板、手机横屏等触屏宽屏下，顶栏图标、「运行中」状态、「重启」「停止」「代理」按钮和统计卡再放大一档（按钮 48 像素高）
- 如果手机上看到的是电脑版布局、所有东西都很小（顶栏有横排的统计卡、按钮带文字），是 Chrome 开了「桌面版网站」：这个模式下浏览器忽略网页的手机适配设置，按约 980 像素宽排版，网页本身无法改回。面板会认出这种情况，把顶栏和菜单放大，并在菜单底部提示：点浏览器右上角 ⋮ 取消勾选「桌面版网站」即可使用手机布局
- 新增测试 `tests/test_v849.py`、`tests/v849_frontend.js`

## v8.4.8 修复 sing-box 内核下节点健康检查 / 定时测速误判节点失效；手机端顶栏按钮放大
- 节点健康检查（sing-box 内核）：订阅里失效节点较多时，可用节点会被记成「测速失败」，连续几天后被标黄 / 标红甚至自动隐藏。原因与 v8.4.7 修的告警误报相同：sing-box 的整组测速同时只测 10 个节点、整组共用 5 秒超时，结果里只列测通的节点，没轮到测的可用节点也不在结果里，以前一律按失败记录。现在 sing-box 下结果里缺席的节点会逐个再测一次（并发测速，最多约 4 分钟），确认超时 / 出错才记失败；核心没有应答（重载 / 重启中）或没测完的节点本次不记录，也不会清掉它原来的记录。mihomo 内核会测完整组，行为不变
- 定时自动测速（sing-box 内核）：同样只测到一部分节点，「N 个节点可达」偏少、没轮到的节点延迟不刷新；现在缺席的节点逐个补测（最多约 1 分钟）
- 手机端顶栏：Shunt 图标加大到 38 像素并显示「Shunt」字样；「运行中」状态、「重启」「停止」按钮和「代理 / 直连」标签统一 40 像素高、15 号字，图标同步放大，方便点按。顶栏分两行：第一行图标、主题和 GitHub 按钮，第二行核心控制条铺满；很窄的屏幕（≤350 像素）按钮只显示图标，不会溢出。平板、手机横屏等触屏宽屏下「代理」标签也与按钮同高；电脑浏览器的顶栏不变
- 如果手机上看到的顶栏和电脑上一样（有「Shunt」字样、按钮带文字但整体很小），多半是 Chrome 开了「桌面版网站」，在菜单里取消勾选即可使用手机布局

## v8.4.7 修复 sing-box 内核下误报「所有节点均测速超时」
- Telegram 通知（sing-box 内核）：订阅里失效节点较多时，可能误发「⚠️ 节点选择中的所有节点均测速超时」（随后又发「节点已恢复」），其实还有可用节点。原因是 sing-box 的整组测速同时只测 10 个节点、整组共用 5 秒超时：排在前面的失效节点占满名额等到超时，后面的可用节点根本没轮到测，sing-box 照样返回「没有可用节点」（mihomo 全部超时才返回 504，不受影响）。现在整组测速显示没有可用节点时，先逐个节点复核（并发测速，最多约 90 秒），确认全部超时 / 失败才告警；复核期间核心没有应答（重载 / 重启中）或节点太多没测完时本轮不下结论，不会误报
- 已用真实 sing-box 1.14.3 验证：全部节点超时时 sing-box 返回 200 和空结果 `{}`（不是 504），仍能正确告警；单节点超时 504、测速出错 503、组不存在 404

## v8.4.6 修复若干 bug（背景图只显示一部分、恢复设置后订阅不换、下载不完整等）
- 背景图：路由器下载图片链接（含每日壁纸）时连接中途断开，以前也当成功保存，只存下半张图，页面上只显示上半截；现在会报「下载不完整」并保留原来的图。已经出现这个问题的，请重新设置一次背景图
- 背景图：上传图片与每日自动更新同时发生时，可能存下两张图拼在一起的坏文件，现已避免
- 背景图：链接 / 每日壁纸这类没有经过压缩的大图（4K 以上），显示前在本机缩小到最长边 2560 像素，避免 iPhone Safari 等浏览器因图片过大加模糊后只画出一部分；背景层高度按地址栏收起后的屏幕高度计算，手机上滚动时底部不再露出一截
- 恢复设置、配置快照、版本备份恢复出的订阅换了链接时立即使用新链接。以前只有在订阅页编辑才会清掉旧缓存：mihomo 要等满一个订阅更新间隔（默认 24 小时）才下载新链接；sing-box 内核则会立即重新下载链接 / 筛选 / 排除有变化的订阅
- 版本备份恢复与面板在线更新、内核更新互斥（会提示稍后再试）。以前同时进行时可能留下新旧混合的程序文件
- mihomo / Smart 内核：编辑订阅的筛选 / 排除规则后，如果只剩下已「从订阅删除」的节点，会提示先恢复节点或调整规则。以前能保存，订阅一个节点都没有，mihomo 加载这个订阅失败、之后每次更新也失败
- sing-box 内核：订阅、规则集、广告拦截列表下载到一半断开时，以前按半截内容解析，节点 / 规则悄悄变少；现在当作下载失败，沿用上一次的结果
- sing-box 内核（设备没有安装 PyYAML 时）：订阅里用 YAML 锚点（`- &a {…}`、`<<: *a`）写的节点以前会被整条丢掉且没有提示，现在能正常读取；仍无法识别的条目会计入「无法识别已跳过」
- 接口请求体不是 JSON 对象（如 `[1]`）、定时测速间隔不是数字、广告拦截列表格式不对时返回「参数无效」（400），以前返回「内部错误」（500）；广告拦截黑 / 白名单误传成一段文字时以前会被拆成单个字符保存
- 新增测试 `tests/test_v846.py`

## v8.4.5 修复若干 bug（前端、备份恢复、通知、内核更新等）
- mihomo / Smart 内核：修改订阅链接（换机场、重置 token）后立即使用新链接的节点。以前 mihomo 只要本地还有旧链接下载的缓存就先用它，要等满一个订阅更新间隔（默认 24 小时）才去下载新链接；删除订阅后再用同名添加也一样
- 编辑订阅后订阅留在原来的位置。以前会被挪到列表末尾：sing-box 内核下不同订阅里的同名节点会互换「(2)」后缀，已选的节点、自定义组成员悄悄变成另一个订阅的节点；mihomo 下节点排列顺序也跟着变
- 「版本备份」恢复后面板自动重启并刷新页面。以前恢复后既不重启也不提示（判断了后端从不返回的字段），页面已换成备份里的版本、后台却还是当前版本的程序，前后端不配套；恢复失败时也只显示「恢复失败」，现在显示具体原因
- 核心被手动停止时，更新 / 回滚内核（mihomo、Smart、sing-box）只替换程序，不再顺手把核心启动起来（与定时重启、保存设置的做法一致）
- Telegram 通知：核心正在重载 / 重启、测速请求没有应答时，不再误发「所有节点均测速超时」（随后又发「节点已恢复」）
- 广告拦截：上一次修改（开关列表、删除、添加）还在应用时再改会提示稍候。以前连续点两个列表的开关，第二次提交的是旧列表，会把第一次的修改改回去
- 概览「节点选择」快速切换改为按节点名切换：从节点页切回概览的瞬间点击，可能切到别的节点
- 内核更新完成后的版本复查按所选内核查询：以前更新没在使用的内核（如运行 mihomo 时更新 Smart）后，显示的是正在运行的内核的版本
- sing-box 内核：定时 / 手动「更新 GEO」时规则集已下载但重载核心失败，记录里写明是重载失败（以前仍显示「GEO / 规则集已更新」）
- 新增测试 `tests/test_v845.py`

## v8.4.4 分流 / 断流检查修复
- mihomo / Smart 内核：嗅探跳过米家云（`Mijia Cloud`）和 Apple 推送（`+.push.apple.com`）。以前米家设备连云端时被按假 SNI 改写目标，频繁离线；iPhone 推送长连接被改写后断开重连，消息延迟
- 自定义策略组（自动测速）的容差留空时跟随全局容差。以前留空存成 0，在策略组设置里把全局容差改大后，自定义组仍按 0 ms 每次测速都可能换节点，出口 IP 来回变，部分网站掉登录、视频 / 游戏卡顿；已保存的组下次编辑保存时生效
- 订阅节点变化后核对策略组时也比较组引用的订阅（use）和排除正则，变化时会重载（以前只比成员列表，可能漏重载）
- 新增测试 `tests/test_v844.py`

## v8.4.3 修复自定义规则不写目标策略时无法使用
- 自定义规则只写「类型,值」（如 `DOMAIN-SUFFIX,mytvsuper.com`、`IP-CIDR,1.2.3.4/32,no-resolve`）时自动补上目标策略「🚀 节点选择」。以前会把值当成策略名：规则页保存提示「策略不存在」；通过备份恢复或手改 data.json 写入的则被换成 `DOMAIN-SUFFIX,🚀 节点选择`，域名丢失、规则失效。mihomo / sing-box 都生效
- 规则页批量编辑处注明不写目标策略时的默认值
- 新增测试 `tests/test_v843.py`

## v8.4.2 修复若干 bug（深度审查）
- sing-box 内核：机场给节点换了密码 / 服务器 / 端口但节点名没变时，订阅更新（手动点「更新」或自动更新）后配置不再重载，核心一直用旧参数连接、节点全部不通。现在比较全部节点参数，有变化就重载
- 看门狗因核心无响应已关闭透明代理、让局域网临时直连时，保存绕过设备 / IPv6 / DNS 防绕过、恢复设置或配置快照不再把透明代理规则重新挂上（以前会让局域网断网，直到看门狗下一次重试，最长约 5 分钟）；核心恢复后由看门狗按当时的设置重新开启
- sing-box 内核：`/api/core/configs/geo` 只接受 POST（与 mihomo 一致）。以前 GET 也会执行，而 GET 请求不校验 X-Shunt 头，局域网里打开的恶意网页就能让面板强制重新下载全部规则集并重载核心
- 名称里带 `/` 的订阅：「更新」和定时更新订阅以前总是失败（mihomo 内核下请求路径被截断）；带 `/` 的策略组在面板升级后恢复选择、广告规则集刷新同样修复
- sing-box 内核：订阅里某个节点的参数格式不对（如 ws 的 headers、grpc-opts、插件参数写成了文本或列表）时跳过这个节点，不再让整份配置生成失败（以前订阅更新、改任何设置都报错，开机也生成不了新配置）
- 规则页删除自定义规则 / 规则集改为按内容（名称）删除：以前按列表序号，页面每 15 秒在后台刷新数据而列表不重画，在别的窗口改过规则后会删掉另一条
- 切换 TUN 失败自动恢复原代理方式时，data.json 改为在全局锁内写入，不再与同时进行的保存互相覆盖
- 新增测试 `tests/test_v842.py`

## v8.4.1 修复 v8.4.0 订阅节点勾选 / 删除相关问题
- 「从订阅删除」不能再把一个订阅的节点全部删掉（会提示至少保留一个，不要这个订阅可直接在「订阅」页删除）：mihomo / Smart 内核下订阅过滤后一个节点都不剩会加载失败，之后每次更新都失败、机场新增的节点也进不来，还会反复重新下载订阅
- 订阅页「已删 N」里点「恢复」改为按节点名恢复：以前按列表序号，页面每 15 秒自动刷新状态后（例如在另一个窗口恢复过节点）可能恢复成别的节点
- 策略组编辑框的「订阅节点」改为按节点名勾选：编辑框开着时切换页面、在节点页删过节点后回来，点节点可能勾成别的节点；回到策略组页时「已失效」标记也会同步刷新
- 策略组编辑框里某个订阅的「取消全部」现在连同已失效的勾选一起去掉
- 节点页「订阅节点管理」打开期间切到策略组页再回来，列表不再错位（以前可能显示「节点未加载」或删到看不见的已勾选节点）
- 「恢复设置」的备份文件里只有订阅、没有自定义策略组时，订阅被自动改名后，现有策略组里勾选的该订阅节点也跟着改指新名字（以前会变成「已失效」）
- 新增测试 `tests/test_v841.py`

## v8.4.0 自定义策略组可勾选订阅节点、订阅节点可单独删除
- 自定义策略组（手动选择 / 自动测速 / 故障转移 / 负载均衡）的编辑框新增「订阅节点」：按订阅分组列出全部订阅节点，可搜索、多选、整组全选，和策略组、手动节点、筛选正则混用；负载均衡 / 故障转移等只用勾选的节点，不必再写正则
- mihomo / Smart 内核用「只引用涉及的订阅 + 精确匹配节点名」实现，节点名里的 `[ ] ( ) | . +`、空格等特殊字符都能正确匹配；同时填了筛选正则时两者取并集，正则原来的效果不变
- sing-box 内核直接列出对应的节点，名字与生成的配置一致（订阅间重名自动改名的节点也能对上）
- 勾选的节点在订阅里已经没有了（机场下线、被删除、订阅被删）时自动跳过，不会让配置加载失败；策略组页对应的节点标「已失效」
- 节点页新增「订阅节点管理」：勾选一个或多个订阅节点「从订阅删除」，删除前确认，节点被自定义策略组勾选时会提醒；订阅更新后这些节点也不会再出现
- 订阅页显示每个订阅「已删 N」，可查看已删除的节点，单个恢复或全部恢复
- 已删除节点名单随订阅保存：编辑订阅、更新订阅、备份 / 恢复都保留；恢复时订阅被自动改名的，名单和策略组里勾选的节点一起跟过去
- 删除 / 恢复后与其他订阅修改一样自动重载核心（核心已手动停止时只保存配置，不会把它拉起来）
- 新增测试 `tests/test_v840.py`

## v8.3.11 第三轮审查修复（15 项）
- 修复节点名 / 订阅名 / 规则集名等带单引号时可在面板里执行脚本的问题（XSS）：机场订阅里构造的节点名在点「取消隐藏」「更新」「编辑」「删除」「测速」等按钮时不再被当成代码执行；广告列表、连接、统计、配置快照、版本备份页的按钮同样改为安全转义
- 生成配置改为先生成、写临时文件再替换：生成出错（坏数据、回滚时旧数据也生成不了）或写到一半断电时，原来的 mihomo / sing-box 配置保持完整，不再变成空文件
- 开机或重启核心时生成配置失败不再阻止核心启动，沿用上一次的配置照常运行，并在启动日志里提示
- sing-box 订阅（未装 py3-yaml 时）：节点名里带 `[` / `{` 不再吞掉后面所有节点；多行流式写法的大订阅解析由十几秒降到瞬间完成
- sing-box 订阅：纯数字节点名（如 `name: 2024`）、JSON 订阅里混有非对象的 outbounds 不再让整个订阅更新失败
- 内核更新失败自动回滚时先复制到临时文件再替换，不再因新核心进程仍在运行（Text file busy）导致回滚失败
- 面板在线更新替换文件中途失败（磁盘满、只读等）时，自动把已替换的文件恢复成原版、删掉新增的文件，不再留下新旧混合的版本
- 绕过列表里的网段有重叠或重复（如同时有 `192.168.1.0/24` 和 `192.168.1.5`）、MAC 重复、本机 IPv6 网段互相包含时，先合并再交给 nftables，不再整份透明代理规则加载失败（待真机确认）
- 看门狗：探测核心期间开始了热重载、内核更新或用户点了「停止」时不再判定为卡死，不再发 SIGQUIT 结束核心（保住 Fake-IP 缓存）并重启；重启和保存现场改为先拿服务锁，面板 / 定时任务正在启停核心时跳过这一轮
- 新增或修改订阅时，名称与已有订阅只差符号（如「机场 A」和「机场_A」，会共用同一个节点缓存文件）直接提示改名
- 已有 10 个版本备份时恢复最旧的一个，不再在「先备份当前版本」时把它删掉
- 关闭「系统优化 → 文件句柄」后，面板重启不再从旧的 `/etc/conf.d/mihomo` 把设置搬回来；说明里注明未开启时启动脚本也会按本机硬上限给核心兜底
- 多个 sing-box 订阅同时卡住时整体最多等 180 秒，不再逐个累加；仍未完成的记为「下载超时」
- 修复看门狗记录计数偶发报错导致页面刷新失败（/api/state 返回 500）
- 透明代理停止时删净重复添加的策略路由（`ip rule`），不再残留规则把带标记的流量导向空路由表
- 新增测试 `tests/test_v8311.py`

## v8.3.10 恢复与切换可靠性改进（同步 Hk002 v10.2.8）
- sing-box JSON 订阅里节点的 `detour`（前置代理）按去重改名后的节点名自动对应；指向不存在节点或成环的会跳过该节点并记录日志，不再让整份配置校验失败
- 版本备份恢复时先校验备份里的设置（与「恢复设置」相同），无效则什么都不改；恢复后自动重载核心，不必再手动重启（手动停止的核心保持停止）
- 恢复设置 / 版本备份时，订阅名与其他订阅只差符号的自动改名（如「机场_A」→「机场_A_2」），并在提示里列出
- 切换到 sing-box 失败回滚时，同时恢复「阻止客户端绕过 DNS」原来的开关状态
- 规则集与广告列表下载改为并发、整体限时，多个源卡住时不再逐个累加等待
- 实时日志改为每 250ms 合并刷新一次，调试日志很多时页面更流畅
- 新增测试 `tests/test_v8310.py`

## v8.3.9 看门狗重启 / 直连次数记录（同步 Hk002）
- 看门狗事件记录落盘（面板重启后不丢），最多保留 20 条，满 20 条后自动删除最旧的
- 看门狗卡片显示记录里的自动重启 / 切换直连 / 恢复次数

## v8.3.8 修复热重载期间看门狗误重启 sing-box（同步 Hk002）
- 修复更新广告规则 / 订阅 / 改设置后 sing-box 被看门狗误重启（「控制接口无响应（进程仍在）」）：sing-box 收到 SIGHUP 后要先 check 新配置，小路由上要好几秒，这期间应答控制接口的还是旧实例；面板以前 6 秒没看到「sing-box started」就当重载成功，并把看门狗暂停缩短到 5 秒，随后旧实例关闭、新实例启动期间控制接口不通，看门狗便判定故障重启核心。现在只认「sing-box started」，最多等 60 秒（日志被清时 40 秒兜底），看门狗暂停覆盖整个重载过程
- 看门狗判定「控制接口无响应（进程仍在）」时，重启前把核心日志末尾和 Go 协程栈（SIGQUIT）保存到 `/var/log/shunt-core-hang.log`，事件里会注明；以后再出现可直接看核心卡在哪
- 设备实测：上一版文件句柄上限已生效（524288），出事时只用了 17 个，排除了句柄用尽

## v8.3.7 修复核心控制接口无响应被反复重启（同步 Hk002）
- 修复 sing-box / mihomo「控制接口无响应（进程仍在）」反复被看门狗重启：v7.7.6 核心服务改名为 shunt-core 后，OpenRC 只读 `/etc/conf.d/shunt-core`，「系统优化 → 文件句柄」写在旧 `/etc/conf.d/mihomo` 里的 `rc_ulimit` 不再生效，核心停在默认 1024 个文件句柄；TUN / TProxy 下连接一多（含大量超时连接）句柄用完，控制接口 accept 失败
- 面板启动时自动把旧 `conf.d/mihomo` 里的 `rc_ulimit` 搬到 `conf.d/shunt-core`；「系统优化」以后写入核心服务自己的 conf.d
- `init.d/shunt-core` 兜底：没配置 `rc_ulimit` 时按本机硬上限提高文件句柄（最多 1048576，LXC 容器不会因超上限起不来）
- 看门狗判定「控制接口无响应」时在事件里写上核心文件句柄用量（如「文件句柄 1021/1024」），便于确认原因
- 新增测试 `tests/test_fd_limit.py`

## v8.3.6 国内外分流增强（同步自 Hk002）
- 新增内置国内直连名单 `cn-apps`（191 个域名后缀，含子域名）：社交（微信/QQ、微博、小红书、知乎、钉钉、飞书等）、视频（B站、爱奇艺、优酷、芒果、腾讯视频、斗鱼、虎牙、音乐等）、短视频（抖音/头条/火山引擎、快手、视频号）、头部网站（百度、淘宝、京东、拼多多、美团、12306、高德、滴滴、手机厂商云服务等）、支付银行（支付宝、微信支付、银联/云闪付、主要银行）。名单在 `shunt/base.py` 的 `CN_APPS`
- 修复 sing-box 下部分国内 App 走代理：如抖音 API 域名 snssdk.com 不在 geosite-cn 里，经代理 DNS 解析拿到海外 IP，GEOIP,CN 不命中，落进「漏网之鱼」
- 规则顺序：局域网 → cn-apps 直连 → AI / 流媒体 / Google / Telegram → geolocation-!cn → geosite-cn → GEOIP,CN → 漏网之鱼；自定义规则、规则集仍排在前面
- cn-apps 域名与 geosite:cn 一样走直连 DNS（mihomo nameserver-policy、sing-box DNS 规则）
- sing-box：规则匹配前解析域名时带国内网段 ECS（223.5.5.0/24），名单外的国内域名也能拿到国内 IP 命中 GEOIP,CN；查询仍经节点发出，不泄露国外域名
- 新增测试 `tests/test_cn_apps.py`

## v8.3.5 安全、稳定性与性能修复（同步自 Hk002）
- 修复站点图标接口的 XSS 漏洞：`/api/favicon` 不再接受 SVG，只返回 PNG / ICO / JPEG / GIF / WebP 位图（按文件头识别），响应加 `nosniff` 和禁止脚本的 CSP；只为「延迟站点」列表里的站点取图标，旧版缓存的 SVG 图标自动丢弃
- 修复看门狗直连兜底：核心重启 2 次失败进入直连后，每 5 分钟重试拉起核心时即使没拉起来，也会撤掉被启动脚本重新挂上的透明代理规则，局域网保持直连，不再断网
- 修复节点健康检查从不记录失败：测速失败（结果里缺席）的节点记为失败，全部超时时整组记失败，「警告 / 异常 / 自动隐藏」恢复生效；只在节点被删除后才清掉它的记录
- 修复面板在线更新时自动备份失败会报「log_err() missing 1 required positional argument」并中止更新，现在只记日志、继续更新
- 面板改用 HTTP/1.1 长连接：每秒的实时数据轮询复用同一条连接，开启 HTTPS 时不再每次握手，路由器 CPU 占用更低；空闲连接 30 秒后自动关闭
- 修复保存设置或恢复备份时一条坏数据就让面板一直打不开：`/api/settings`、`/api/restore` 先校验数据格式，坏条目直接拒绝不写入；`/api/state` 单项出错不再整页报错
- 修复重载核心失败时回滚不完整：mihomo 热重载失败、生成配置出错时都恢复到上一份可用配置
- 修复订阅更新后新出现的地区组不在下拉框里，要等保存一次别的设置才刷新
- 修复定时任务被长任务卡过那一分钟就整天漏跑：到点或已过点且当天没跑过就补跑，面板重启后不会重复执行
- 修复节点健康检查和其他保存同时写 data.json 互相覆盖
- 修复面板更新和内核更新可能同时进行；节点测速并发时 `/api/px` 偶尔报错
- `load()` 不再每次完整复制配置，热路径更快
- 概览页只拉连接数和设备数，不再每 3 秒拉完整连接列表；设备列表和站点测速只在用到的页面轮询；连接页不再无限积累已关闭连接的记录
- 修复手动停止核心后，保存任何设置都会把核心重新拉起来：现在只写入配置，提示「下次启动时生效」，也不会挂上透明代理规则让局域网断网
- 修复节点测速计数在并发时可能漂移，导致看门狗永久暂停：改为加锁登记，单次登记超过 5 分钟自动失效
- sing-box 热重载以日志为准确认新配置真正生效（出现「sing-box started」且控制端口应答）；新配置被拒或进程退出时判为失败并回滚，不再过早报成功；确认后缩短看门狗暂停时间
- 「查询域名是否被拦截」输入无效域名时提示原因，不再报「内部错误」
- 备份文件（含订阅、节点密码、TG Token）改为仅 root 可读（600），旧备份自动收紧
- `/api/state` 不再明文返回订阅链接和 Telegram Token，与 `/api/config` 一致打码；编辑订阅、保存 Telegram 设置时不改动这两项会沿用原值
- 安装脚本下载 GEO 文件和 mihomo 中途失败时不再留下残缺文件（先写临时文件，成功后再替换）
- 配置校验（最长 90 秒）不再占用全局锁，期间修改设备备注、定时任务等不再卡住
- `tproxy.sh apply` 只启动一次 Python，应用透明代理规则更快
- 广告列表查询的缓存空闲 5 分钟后自动释放，不再常驻几十 MB 内存
- 新增测试 `tests/test_v1011.py`、`tests/test_v1012.py`、`tests/test_v1013.py`

## v8.3.4 停止按钮停不掉核心
- 修复：点「停止」后核心仍在运行、顶栏一直显示「运行中」。原因是有核心进程不在 OpenRC 的 pid 文件里（服务被 zap 过、旧服务名 mihomo 留下的、SSH 里手动运行的），`rc-service stop` 管不到它，它占着 9090 / 7890 端口；以前面板只看 pid 文件就报「已停止」
  - 停止：pid 文件里的进程退出后，再按可执行文件（mihomo / mihomo-smart / sing-box，含内核更新后 `(deleted)` 的旧进程）扫描 `/proc`，残留核心先 TERM、15 秒后 KILL，全部退出才算停止成功；`-t` / `check` / `version` 等校验进程不受影响
  - 启动 / 重启：服务没在跑却有残留核心进程时先结束它，避免新核心抢不到端口立即退出
  - `rc_run` 自动 zap 前先结束核心进程：zap 只清 OpenRC 状态不碰进程，以前会凭空制造孤儿核心
- 新增测试：残留进程识别、停止结束孤儿、启动前清理

## v8.3.3 启停修复
- 修复：手动「停止」核心后，面板一重启（在线更新、切换 HTTPS、`rc-service shunt restart`）看门狗就把核心又拉起来——「手动停止」标志以前只存在内存里，现在落盘到数据目录 `core_stopped`；核心再次运行（开机自启、SSH 手动启动）时自动清除
- 修复：服务命令超时只杀掉了外层 shell，`rc-service` 本身仍卡在 stopping，下一次操作报 already stopping。现在 `rc-service` 放在独立进程组里，超时整组结束并 zap 复位
- 修复：面板按钮、看门狗、定时重启、切换 / 更新内核可能同时跑两个 `rc-service`（互相打断，停止后又被重启）。新增全局服务锁 `sysopt.SVC_OP`，所有启停重启串行执行；看门狗拿到锁后若发现用户已点「停止」就放弃重启
- 修复：用户手动停止核心后，定时任务「重启核心」不再替用户把核心拉起来（跳过并记录）
- 启动 / 重启超时给出明确提示；前端轮询时间覆盖后端最长耗时（约 4 分钟），另一个标签页正在操作时（409）跟随等待结果而不是直接报错
- 新增单元测试 `tests/test_svc.py`（模拟 OpenRC：管道继承、超时、并发、标志落盘）

## v8.2.2
- 修复回归：sing-box Fake-IP `inet4_range` 从 `198.18.0.0/16` 改回 `198.18.0.0/15`
  - v7.5.9 把范围从 /15 缩小到 /16，导致老版本分配的 198.19.x.x 映射在升级后变孤儿（sing-box 不认识 → `missing fakeip record`），YouTube 等 App 连接失败
  - /15 是 /16 的超集（含 198.18.x.x 和 198.19.x.x），无兼容问题；mihomo 的 `198.18.0.1/16` 未变所以一直正常

## v8.2.1
- 修复 pyflakes F841：`shunt/health.py` 未使用的 `today` 变量（CI check 失败）
## v8.2 sing-box DNS 防绕过增强
- **新增**：切换到 sing-box 内核时自动开启「阻止客户端绕过 DNS」（劫持 53 端口、拒绝 853/DoH），并在切换消息中提示；mihomo 切回不受影响
  - 背景：sing-box 1.13+ 移除了 `sniff_override_destination`，设备 DNS 绕过面板时拿到污染 IP 必死；mihomo 的 sniffer 默认改写目标地址所以不受影响
- **新增**：诊断页（`/api/diag`）加「DNS 绕过检测」：分析连接记录，找出"嗅探到域名但目标 IP 是公网真实 IP（非 Fake-IP）"的设备，提示「该设备 DNS 未经过面板」
  - 仅在 sing-box + Fake-IP 模式下运行；mihomo 不受影响故不检测

## v8.1 节点自动健康检查
- **新增**：每天定时（默认 03:00，可改）自动测全部节点延迟，连续失败的节点自动标红/隐藏
- 失败计数按天去重（同一天多次失败只计 1 天）；连续 3 天失败标红（🟡/🔴），7 天失败自动隐藏
- 节点页：状态图标 + 筛选器（全部/只看正常/只看失效/含已隐藏），已隐藏节点可手动「取消隐藏」
- 设置 → 定时任务：开关、执行时间、标红/隐藏天数可调，「立即检查」按钮手动触发
- 默认关闭，用户手动开启；测速时看门狗暂停故障判定，不误重启

## v7.11.1 代码审计修复
- `/api/backup/list` 纳入敏感 GET 保护（要求 `X-Shunt` 请求头）
- 备份恢复：解压前拒绝 tar 内 symlink/hardlink，`extractall` 加 `filter="data"`
- 备份恢复：临时目录改用 `tempfile.mkdtemp()` 唯一目录，避免并发冲突
- `import shutil` 移到 `backup.py` 顶部；备份文件名正则改为非贪婪匹配
- 内核版本检测的 shell 路径改用 `shlex.quote()` 包裹（`core_update.py`/`sb_config.py`/`sb_switch.py`）

## v7.11.0 当贝域名直连
- 当贝（dangbei.com）加入直连规则：`DOMAIN-SUFFIX,dangbei.com,DIRECT`（mihomo）/ `domain_suffix`（sing-box），覆盖所有子域名

## v7.10.0 版本备份/恢复
- **新增**：设置 → 备份与更新 →「版本备份」卡片。备份打包 `server.py`、`index.html`、`data.json`、`CHANGELOG.md` 为 `shunt-backup-v{版本}-{时间}.tar.gz`，存于数据目录 `backups/`
- **更新自动备份**：面板在线更新前自动备份当前版本（带版本号），失败不阻断更新
- **一键回滚**：备份列表按时间倒序，点「恢复」先自动备份当前版本再覆盖，恢复后重启面板生效；只保留最近 10 个，自动清理最旧
- **手动备份**：「立即备份」按钮随时打一个版本备份

## v7.9.9 移除 WARP 功能
- **移除**：应用户要求彻底移除 Cloudflare WARP 功能——删除 `shunt/warp.py`、`web/js/27-warp.js`、WARP 标签页（含导航入口）、全部 `/api/warp/*` 接口（status/setup/connect/disconnect/mutex/config/preferred/apply_ip/custom_ips）、WARP↔内核互斥逻辑；其他功能不变

## v7.8.0 代理出口归属地补全
- 原因：归属地以前只直连 ip-api.com 查一次。路由器本机 DNS 指向内核时 ip-api.com 可能被解析成 Fake-IP 直连不通，或撞上 ip-api 免费版每分钟 45 次的限额，代理出口就只有 IP 没有归属地（本地公网的归属地来自 myip.ipip.net，所以不受影响）
- 现在依次尝试：ip-api.com 直连 → 经内核 mixed 端口 → 备用 ipwho.is；都失败才留空并记入错误日志
- 归属地缺一边时结果只缓存 2 分钟，之后自动补查

## v7.7.9 重启后概览「IP 信息」不再一直显示「-」
- 原因：面板重启、内核重启或路由器开机的头几十秒，内核和网络还没就绪，IP 查询失败；以前连失败的空结果也缓存 10 分钟，概览页又只在打开时查一次，于是本地公网和代理出口都一直是「-」
- 现在只有两边都查到才缓存；有一边没查到就按 5、10、20、40、60 秒退避自动重查，期间显示「查询中…」。内核重启（面板重启按钮、定时重启、切换内核）后立刻作废旧结果重新查
- 代理出口只经内核 mixed 端口查询，内核没就绪时直接跳过、不白等超时；本地公网查不到时绕过内核直连 1.1.1.1（字面 IP，不依赖本机 DNS）。两边并行查询，不再串行累加超时
- mihomo、mihomo Smart、sing-box 三种内核实测通过

## v7.7.8 广告拦截排行不再出现 198.18.x.x
- 原因：sing-box 透明代理收到的连接目标是 Fake-IP（如 198.18.0.11），内核会按 Fake-IP 映射还原出域名再命中广告规则并拒绝，但统计只记了入站时的 IP；QUIC、非 TLS 等嗅探不到域名的连接，排行里就只剩 IP。拦截本身是对的，只是名字记错了
- 现在读取 sing-box 的「found fakeip domain」日志，按映射还原的域名计入排行
- 实在反查不到域名的 Fake-IP（三内核都适用）只计入今日拦截总数，不进排行；旧版本已记下的 Fake-IP 条目也不再显示
- 想让广告域名连 Fake-IP 都不分配，可在「广告拦截」里打开「DNS 层拦截」（直接返回 NXDOMAIN）

## v7.7.7 顶栏加「广告拦截」
- 顶部统计条「内存」和「面板」之间新增「广告拦截」卡片，显示今天拦截的广告请求数，与概览「今日拦截广告」同一口径，本地时间 0 点清零；mihomo、mihomo Smart、sing-box 都有数据，广告拦截没开时显示「-」，点击跳到广告拦截页
- 数据随 15 秒心跳（/api/ping 新增 ad_today）刷新，不额外请求；手机竖屏顶栏空间不够，和内存、累计流量一样不显示
- 桌面顶栏：统计条单独占第二行并铺满，卡片等宽伸展，右侧不再留空，主题 / GitHub 按钮也不会被挤到下一行
- 设备没设时区（Alpine 默认 UTC）时，面板按北京时间计算「今天」和定时任务时刻；设备自己设了时区则以设备为准

## v7.7.6 服务改名为 shunt
- 面板服务 mihomo-panel → **shunt**，内核服务 mihomo → **shunt-core**：`rc-service shunt restart` 重启面板，`rc-service shunt-core restart` 重启内核
- 在线更新到这一版后自动迁移：面板启动约 20 秒后换好开机启动项、停旧服务起新服务（内核会断开几秒），成功后删掉旧的 /etc/init.d/mihomo、mihomo-panel；新服务起不来就恢复旧服务。内核原本是手动停止的，迁移后保持停止
- 重新运行 install.sh 覆盖安装时，也会先停掉并删除旧服务
- 目录和日志路径不变（/opt/mihomo-panel、/etc/mihomo-panel、/var/log/mihomo*.log）

## v7.7.5 看门狗不再误伤正在重启的内核
- 面板自己重启或重载内核时（保存设置、切换或更新内核、定时重启，以及看门狗自己的重启），看门狗会暂停判定，等启动加载完再查。以前 sing-box 启动慢一点就会被当成「无响应」再重启一次，连续重启好几次，Fake-IP 映射也跟着丢
- 看门狗记录重启原因：区分「进程已退出」和「控制接口无响应（进程仍在）」，并附上内核日志里最后一条错误
- 日志页：30 秒内的「missing fakeip record」合并成一行并计数，附上原因说明
- 网络诊断：直连 / 代理耗时标注为「完整请求（DNS + TCP + TLS + 首包）」，和概览的复用连接延迟区分开
- 手机竖屏顶栏：上传、下载后面显示面板和内核版本，点击可跳到对应的更新卡片
- 出口 IP / 归属地查询失败、订阅里单条节点解析失败，改为记入诊断错误（以前静默忽略）

## v7.7.4 设置分组调整：去掉「系统」
- 「内核更新」从「系统」移到「核心」，放在「内核」切换卡片下面
- 「系统优化」（含下载测速）从「系统」移到「网络」左栏，解锁检测下面
- 「系统」分组没有内容了，已去掉；之前停在「系统」的会自动打开「网络」
- 点顶栏内核版本卡片会自动切到「核心」分组并定位到内核更新

## v7.7.3 概览 IP 卡片去掉说明文字
- 删除「隐藏后 IP 和归属地都显示假地址，方便截图（仅前端替换）」这行提示，隐藏功能不变

## v7.7.2 日志页：内核重启时不再刷屏报错
- 内核重启 / 停止期间，日志页原来每 3 秒追加一条「无法连接 mihomo 日志流：Connection refused」；现在只显示一行「XX 内核未运行或正在重启，等待恢复…」并累计重试次数
- 提示里显示实际内核名（sing-box 不再写成 mihomo）

## v7.7.1 「检测」移到 设置 → 网络
- 去掉顶部「检测」标签页；「流媒体 / AI 解锁检测」放到 设置 → 网络 左栏，「网络诊断」放到右栏末尾
- 检测 / 诊断完成后两栏重新底部对齐

## v7.7.0 设置双栏底部对齐、连接表每条一行
- 设置页（桌面）：两栏高度不同时，较短一栏的最后一张卡片自动拉长，两栏底部对齐；切换分组、窗口变化、展开选项后重新对齐
- 连接页（桌面）：主机、规则、链路改为单行省略（悬停看全文），每条连接只占一行高，表格不再横向溢出
- 手机竖屏（≤720px）不变

## v7.6.9 修复开 Fake-IP 时在线更新被「SSRF 防护」误拦
- 路由器本机 DNS 走 Fake-IP 时，raw.githubusercontent.com 等会解析成 198.18.x.x，被当成内网地址拦截，导致「下载 update-files.txt 失败」
- SSRF 校验放行 Fake-IP 网段（198.18.0.0/15 等；这些连接由内核按真实域名转发），字面写内网 IP 仍然拦截
- 下载失败时列出每条线路（镜像 / 代理 / 直连）各自的失败原因

## v7.6.8 订阅列表不再被长链接撑大
- 订阅名称、链接、过滤规则改为单行省略，鼠标悬停看完整内容；过滤列不再被挤成一字一行

## v7.6.7 第六个默认测试站点改为「淘宝」
- 默认测试站点「哔哩哔哩」换成「淘宝」（https://www.taobao.com）
- 已安装的：站点列表仍是默认的（原五个，或 v7.6.6 的五个 + 哔哩哔哩）自动改成淘宝；自己改过的不动

## v7.6.6 默认测试站点加「哔哩哔哩」
- 概览站点延迟新增国内站点「哔哩哔哩」（https://www.bilibili.com），六张卡片正好排满两行
- 已安装的：测试站点仍是原来默认五个的自动补上；自己改过站点列表的不动，可在 设置 → 测试站点 里手动添加

## v7.6.5 顶栏启停按钮放大
- 「运行中」后面不再显示内核名和版本（右侧已有内核版本卡片），鼠标悬停「运行中」仍可看到
- 桌面端（>720px）重启 / 停止 / 启动按钮加高加宽（高 40px、字号 15.5px、图标 17px），「运行中」字号加大

## v7.6.4 被拦截域名排行铺满整行
- 概览「域名过滤」：平均解析耗时 / 连接请求 / 已拦截三张卡片固定一行三等分，「被拦截域名排行」单独占满下一整行，不再只占三分之一、右边空一大块（桌面端 >720px；手机竖屏不变）

## v7.6.3 顶栏显示面板 / 内核版本和更新提示
- 顶栏「内存」后面新增两个小卡片：面板版本（如 v7.6.3）、当前内核版本（如 1.14.3）；有新版本时卡片加黄框并标「有更新」，鼠标悬停显示「当前 → 最新」
- 点卡片直接跳到 设置 → 对应的更新区并自动检查
- 检查要访问 GitHub API（未登录每小时限 60 次），结果在浏览器里缓存 6 小时；面板或内核版本一变就重新检查，设置页手动检查后顶栏同步刷新
- mihomo Smart 和 alpha 版内核按预览通道比较，其余按稳定版
- 手机竖屏（≤720px）顶栏不变，不显示这两个卡片

## v7.6.2 隐藏 IP 时归属地也换成假的
- 之前「隐藏 IP」只把 IP 打成 125.83.*.*，归属地仍显示真实的「中国 重庆 电信」，截图照样暴露位置
- 现在隐藏后本地公网显示一个假的国内 IP 和假的省市运营商（如「中国 四川 成都 移动」），代理出口显示假 IP、只留国家；鼠标悬停也不再露出真实 IP
- 同一浏览器每次显示同一个假地址，刷新不会变；只在前端替换，后端数据不变

## v7.6.1 直连延迟与百度卡片统一口径
- 问题：sing-box 下节点页「🏠 直连 → DIRECT」显示 139 ms，而概览「百度」卡片是 31 ms。两者测法不同：百度卡片经 mixed 端口复用连接，只计一次往返；直连由 sing-box 核心测，sing-box 没有 unified-delay，每次都含 TCP 握手，测的还是另一个地址（connect.rom.miui.com）
- 现在直连延迟与百度卡片完全同一口径：经 mixed 端口连 https://www.baidu.com（规则 / 直连模式下按 geosite:cn 走 DIRECT），复用连接只计第二次请求。实测 mihomo、sing-box 下直连与百度卡片数值一致
- 全局模式下 mixed 端口会走代理，此时才改由核心测 DIRECT（mihomo 有 unified-delay；sing-box 测两次取小，会比百度卡片偏高）；核心不可用时 curl 绑定物理网卡直连测

## v7.6.0 看门狗不再因一次超时就重启核心
- 根因：看门狗每 30 秒查一次核心 /version，只要一次 5 秒内没响应就立即重启。小路由上 sing-box 加载大规则集（广告规则 50 万条）、重载配置或 GC 时会短暂卡几秒，就被误判"无响应"重启；重启若被强制结束，sing-box 的 Fake-IP 映射全部丢失，局域网设备拿着旧的 198.18.x 连不上，日志大量「missing fakeip record」、活动连接为 0
- 现在一次超时后隔 3 秒再复查两次，都失败才判定无响应（实测核心冻结 7 秒不再重启，冻结 30 秒仍会正常重启）
- 核心服务停止时先发 TERM 等 15 秒再 KILL（init.d/mihomo 的 retry），sing-box 正常退出才会把 Fake-IP 映射写入 cache.db
- 直连延迟口径复核：概览卡片（直连与代理都经 mixed 端口复用连接只计一次往返）、节点页直连（v7.5.8 起由核心测 DIRECT）与代理节点同一口径；截图里百度 31 ms 远低于代理，国内直连本身正常

## v7.5.9 sing-box Fake-IP 失效修复 + 直连测速冷启动
- 修复 sing-box 日志大量「missing fakeip record」、部分网站打不开：sing-box 的 Fake-IP 应答 TTL 默认 600 秒，而映射表只在正常退出时写入 cache.db（实测 kill -9 / 断电 / 内存不足被杀后映射全部丢失，重新从 198.18.0.2 分配）。客户端拿着缓存的 198.18.x 继续连 10 分钟，全部失败。现在 Fake-IP 应答 TTL 改为 1 秒（与 mihomo 一致），映射丢失或切换内核后客户端几秒内就会重新解析
- sing-box Fake-IP 网段改为 198.18.0.0/16，与 mihomo 的 198.18.0.1/16 一致（升级后 sing-box 的 Fake-IP 映射会重建一次）。cache_file（store_fakeip）原本就已开启，正常重启 / 重载配置时映射保留，已实测
- 直连延迟：sing-box 没有 unified-delay，第一次测速把 DNS 和建连也算进去（实测 1015 ms，第二次 24 ms）。现在由核心连测两次取小值，mihomo / Smart / sing-box 口径一致
- 新增单元测试：归属地去重（重庆 重庆、重庆市 重庆、北京 北京市、不重复的不变）、直连测速走核心 DIRECT + 国内 204 地址及核心不可用时的回退、sing-box Fake-IP TTL / 网段 / 持久化配置

## v7.5.8 直连延迟口径修正 + 归属地去重
- 根因：节点延迟由核心测（unified-delay，只计一次往返），而 v7.5.7 的直连延迟用 curl 测 https://www.baidu.com 的总耗时，包含 DNS、TCP、TLS 握手和整页下载，相当于 4～5 次往返，所以直连看起来和日本节点差不多。国内直连本身并不慢
- 直连延迟改为让核心测 DIRECT 出站（与节点同一口径），测速地址换成国内 204 地址 http://connect.rom.miui.com/generate_204；核心不可用时 curl 绑定物理网卡、复用连接只取第二次请求的耗时
- 已检查国内 DNS（geosite:cn、private 走直连 DoH，直连连接用 direct-nameserver）、规则顺序（私有网段最先直连）和 TProxy 层，都不会拖慢国内直连，未改动
- IP 信息归属地去掉相邻重复地名：「中国 重庆 重庆 电信」显示为「中国 重庆 电信」，「北京市 北京」这类也只显示一次

## v7.5.7 直连延迟改测国内
- 节点选择里的"直连"延迟原来测的是谷歌（跟代理节点同一个地址），误导人以为国内直连也 137ms
- 现在直连单独测百度（国内地址），显示的是真实的国内直连延迟；代理节点继续测谷歌
- 新增 `/api/direct_delay` 接口

## v7.5.6 广告拦截记录只保留 2 天
- 广告拦截按天统计的历史从保留 14 天改为 2 天，2 天前的数据自动清理

## v7.5.5 本地 IP 改经代理取国内服务（利用中国网站直连规则）
- 1.1.1.1 在国内被墙，直连 bypass 此路不通。现优先经代理端口取 myip.ipip.net：若代理按规则直连中国网站，即可拿到真实公网 IP（响应自带中文归属地，无需再查 geo）

## v7.5.4 本地 IP 改用 1.1.1.1 trace（绕过 fake-ip DNS 污染）
- 发现 sing-box 的 fake-ip DNS 把 api.ipify.org 解析到 198.18.x.x，导致直连取 IP 也走代理。现优先用 https://1.1.1.1/cdn-cgi/trace（固定 IP 无需 DNS），绑定物理网卡绕过 TUN

## v7.5.3 修复 TUN 接管默认路由时找不到物理网卡
- v7.5.2 只从默认路由找物理网卡，但 TUN 模式下默认路由本身就指向 tun0，导致回退到走代理。现 TUN 接管时退化为枚举第一个 UP 的物理网卡（排除 lo/tun/docker/bridge/veth）

## v7.5.2 修复本地 IP 显示为代理 IP
- TUN 模式会拦截本机全部流量，直连取 IP 的请求也被 sing-box 接管，导致"本地公网 IP"显示成代理出口 IP。现在直连探测改用 `curl --interface` 绑定物理网卡绕过 TUN；取不到网卡或 curl 失败时回退普通直连

## v7.5.1 修复 v7.5.0 打包遗漏
- 修复 `shunt/ipinfo.py` 未加入 `MODULES` 列表导致 `server.py` 缺少该模块、`/api/ipinfo` 报 500 的问题

## v7.5.0 概览页 IP 信息
- 概览页新增"IP 信息"卡片：本地公网 IP + 归属地、代理出口 IP + 归属地（走核心 mixed 端口探测）
- IP 一键隐藏/显示（前端脱敏，localStorage 记住选择），归属地始终显示
- 后端 `/api/ipinfo` 10 分钟缓存；归属地 via ip-api（中文）；失败时显示 '-' 不报错

## v7.4.7 看门狗误判修复
- 修复看门狗在全节点测速期间误判核心"无响应"：90+ 节点并发测速会把小路由打满，`/version` 5 秒超时触发重启，越帮越忙。现在 `core()` 检测到 `/group/*/delay`（全节点测速）时自动置位，测速结束清除；看门狗在测速进行中暂停故障判定
- 看门狗通知文案不再写死"mihomo 核心"，改用实际运行的核心名（如 sing-box 用户会收到"sing-box 核心无响应"）

## v7.4.6 架构重构：消除循环导入、双内核去重
- 消除 `_link()` 延迟绑定：22 个模块的大循环拆成无环导入。新建 `corehttp.py`（核心 HTTP 交互）、`ruleutil.py`（规则工具）两个叶子模块；`config_view`→webapi、`validate_groups`→webapi、`gh_api`→core_update、`sb_provider_nodes` 相关→groups；常量（`LGBM_URL`、`UPD_STATE` 等）下沉到 base。仅剩 core↔latency 一处有意的最小延迟绑定（真互递归）
- 双内核翻译层去重：抽出 `geo_srs_entry`、`tun_params` 等共享函数，`_mh_domain`/`_rs_tag` 下沉到 ruleutil，删掉重复实现
- 行为零变化：重构前后 mihomo / sing-box 生成的配置逐字节一致，30 个测试全过

## v7.4.5
- 修复 v7.4.3 的 bug：`core.py` 的 `_link()` 里 `sb_rule_need` 漏加 `global` 声明，sing-box 用户改配置触发 `reload_core` 时会 NameError（被异常捕获不会崩，但广告规则集预同步失效）

## v7.4.4 修复 SSRF 误伤
- 修复 v7.4.2 引入的回归：`dl_check` 用本机 DNS 校验所有下载，但在国内等 DNS 受干扰的环境会误伤合法下载（如面板在线更新拉取 raw.githubusercontent.com）。现在经 mihomo 代理下载时跳过本地 DNS 校验（由代理自己解析），字面内网 IP 无论走不走代理都拦截

## v7.4.3 性能与安全收尾
- /api/state 瘦身：服务状态缓存 10 秒，策略组名单按配置版本缓存不再完整 build_config；前端 15 秒轮询改为轻量心跳 /api/ping（配置版本变化才拉全量）
- /connections 三路（统计、连接页、live 流）复用 2 秒共享快照，不再各自全量抓取解析
- sing-box 规则集需求表走轻量 sb_rule_need（与完整构建逐项一致），规则集下载改并发
- update() 的 history 快照移出全局锁（另用专用锁保证原子）；站点测速 double-checked locking 不再全程持锁
- 安全：500 错误对外固定"内部错误"（堆栈只写服务端日志），诊断页输出脱敏；全站 X-Frame-Options: SAMEORIGIN，HTTPS 下加 HSTS；自签证书加 SAN（shunt.lan + 本机局域网 IP），TLS 最低 1.2
- favicon 下载加 SSRF 公网检查；远端文件名/环境变量拼 shell 改用 shlex.quote；config_view(masked) 递归掩盖节点密码/uuid 等
- RDNS / 图标失败记录加过期清理或数量上限；广告统计日志解析加子串预过滤
- host_ok 收紧：空 Host 拒绝，单标签主机名只放行 localhost

## v7.4.2 安全与性能修复
- 敏感文件落盘权限收紧：`write_json()` 默认 600；旧版留下的 644 敏感文件（history.json、sub-debug.txt、订阅缓存）启动时自动收紧到 600
- SSRF 防护：订阅、规则列表、规则集、内核/面板更新、背景图下载前校验目标为公网地址；跟随重定向前同样校验
- 机密接口鉴权：`/api/backup`、`/api/config`、`/api/history` 的 GET 请求同样要求 `X-Shunt` 请求头，局域网零凭证无法拖库
- 订阅更新改并发：每个订阅一个线程，整体耗时取决于最慢的一个
- `data.load()` 加缓存：按文件修改时间 + 大小缓存，API 和后台循环不再反复读解析 data.json

## v7.4.1
- 修复：sing-box 内核下广告拦截页所有列表都显示「未加载」、已加载规则数为 0。拦截本身一直正常（命中数照常增加），只是 sing-box 的 clash_api 不提供规则集信息；现在按已转换好的规则集文件统计条目数

## v7.4.0 代码整理
- 删除面板密码的残留：登录 / 改密 / 退出接口、会话与 PBKDF2、登录防爆破，以及前端隐藏的登录框和改密弹窗（v6.8.2 起面板已没有密码）。旧版 data.json 里的密码字段、sessions.json 自动清理
- HTTP 接口改为路由表：每个接口一个 `@api_route` 方法，原来 500 多行的 api() 只剩前缀 / 条件路由
- 大函数拆分：mihomo 配置（规则、DNS、hosts、TUN）、sing-box 配置（节点、策略组、入站、规则集、规则集定义、规则修剪）、节点链接解析（每种协议一个函数）
- 吞掉的异常收紧：套接字关闭、反查主机名等只捕获对应异常；后台循环和文件写入失败记入日志和诊断页（新模块 errlog）
- 前端源码拆到 web/（模板 + style.css + 26 个按页面分的 js），构建合并成单文件 index.html，部署不变
- install.sh 在线安装按 update-files.txt 下载，能访问 GitHub API 时锁定到具体提交并逐个校验 Git blob SHA1，校验失败中止安装
- 新增 19 个单元测试（tests/），CI 运行单元测试和 pyflakes；离线包构建在 shunt/、web/ 改动时也会触发
- 行为不变：33 个场景在三种内核下生成的配置与 v7.3.0 逐字节一致，节点链接解析结果一致

## v7.3.0 后端改为模块化的 Python 包
- v7.2.0 的 src/ 片段（共用一个命名空间）改成真正独立的模块：shunt/ 包，39 个模块各有自己的命名空间和显式导入，pyflakes 检查无未定义名字，见 shunt/README.md
- 部署方式不变：server.py 由 tools/build.py 生成，内嵌全部模块源码，设备上仍是单文件；旧版面板在线更新、install.sh、离线包、`import server` 的脚本都照常工作
- 异常堆栈显示 shunt/xxx.py 的文件名、行号和源码行，排错更直观
- 行为与 v7.2.0 一致：33 个自测场景在 mihomo / Smart / sing-box 三种内核下生成的配置逐字节相同，57 个只读接口返回一致
- CI 增加 pyflakes 检查

## v7.2.0 拆分源码
- server.py（约 7400 行）按功能拆成 src/ 下 39 个源码片段（数据、链接解析、策略组、mihomo 配置、sing-box 七个部分、更新、系统优化、广告拦截、诊断、访问控制、HTTP 接口等），见 src/README.md
- 设备上仍然只部署合并后的单文件 server.py（`python3 tools/build.py` 生成），旧版面板在线更新、install.sh、离线包都不受影响；合并结果与拆分前逐行一致，只多了片段标记注释
- 在线更新改为按仓库里的 update-files.txt 清单下载（清单本身也要通过 GitHub 校验，路径做安全检查），以后增减部署文件不用再改更新程序；图标文件也纳入在线更新
- 回滚改为恢复 .backup 里的全部文件
- 新增 CI（.github/workflows/check.yml）：server.py 必须与 src/ 一致，外加 Python / 面板脚本 / shell 语法、部署清单、导入并生成配置的检查

## v7.1.0 安全加固与稳定性
**安全**
- 防跨站请求（CSRF）：以前局域网里任何设备打开恶意网页，那个网页就能在后台调用面板接口（换订阅、恢复备份等）。现在改动类请求必须带面板自己的请求头，并校验 Origin，跨站请求一律拒绝
- 防 DNS 重绑定：只接受 IP、本机名和 .lan / .local / .home / .internal / .home.arpa / .ts.net 等局域网域名访问。用 DDNS 或反向代理域名时执行 `python3 /opt/mihomo-panel/server.py --allow-host 域名`
- 默认只允许局域网地址（私有网段、100.64.0.0/10、链路本地）访问面板，避免公网 IPv4 / 端口映射把无密码的面板暴露出去。确需外网访问：`--allow-public on`
- 在线更新校验：面板文件按 GitHub 给出的 git 校验值逐个比对（下载按提交号锁定版本）；mihomo、mihomo Smart、sing-box、LightGBM 模型按 GitHub Release 的 SHA256 校验。加速镜像下载到被篡改的文件会被拒绝；拿不到 GitHub 校验值时不再使用加速镜像，只走代理或直连

**稳定性**
- 面板在线更新后若新版启动失败，90 秒内自动恢复旧版本并在「诊断」里提示
- 接口内部错误和后台任务异常会记到 /var/log/mihomo-panel.log（带调用栈），并在「诊断」里显示最近的错误，不再静默吞掉
- 离线包发布前自动用三个内核跑完 selftest.sh 的全部场景，任何一项失败就不发布

**安装**
- install.sh 检测 LXC / Docker 容器，实际探测 TProxy（nftables tproxy）和 TUN 能否使用；PVE LXC 缺什么就给出宿主机上要加的配置
- 去掉了安装完成时显示的「初始密码」（面板从 v6.8.2 起已不需要密码）

## v7.0.1 LXC 容器里的系统优化
- 自动识别 LXC / Docker 容器。容器没有自己的内核，net.core.*、fs.file-max 等全局参数、/sys 下的网卡和 CPU 设置、系统时间都由宿主机决定，以前开启后会报错或一直显示「未完全生效」
- 现在每个参数先检测能不能改：能改的照常应用，只读的跳过并注明「由宿主机决定」；全部只读的项（多核分流、CPU 性能模式、时间同步，以及宿主机没加载 tcp_bbr 时的 BBR）显示不支持和原因，不能再勾选
- 容器里不再执行 modprobe；BBR 只要宿主机加载了 tcp_bbr 就能在容器内开启
- 文件句柄上限按本机实际硬上限设置。以前写死 1048576，在硬上限更低的容器里会让核心启动失败；面板启动时会自动把旧配置改小

## v7.0.0 三内核实测修复
- 已在 Alpine 3.24 (aarch64) 上用离线包实测 mihomo、mihomo Smart、sing-box：订阅、手动节点、测速、策略组、规则、DNS、广告拦截、TProxy / TUN、内核切换、定时任务、备份恢复、重启后自动恢复均正常
- 内核缺少 nftables / TProxy 模块时，透明代理规则加载失败会让 OpenRC 把核心标为启动失败，但进程还在后台运行，之后再也启动不了（"already running"）。现在规则失败只给出警告，核心照常运行，可改用 TUN
- sing-box + TUN：内核不支持 nftables 时 auto_redirect 会让 sing-box 直接退出，局域网断网。现在检测到不支持就不启用 auto_redirect
- sing-box 改配置后启动失败（能通过 sing-box check 但运行时报错）会撤销本次修改并恢复，不再停在核心未运行的状态；提示里带上 sing-box 的报错
- TUN 启动失败时自动恢复原来的代理方式，避免局域网断网；TUN 网卡检测改为确认是真正的 TUN 网卡，网卡名与 eth0 等已有网卡重名时不再误报成功
- selftest.sh（`install.sh --selftest`）跟上新的策略组名称（X竞技 / ⚖️ X哈希、只支持一致性哈希、≥2 个节点才生成哈希组），66 项全部通过

## v6.9.9 sing-box 累计流量与解析耗时
- sing-box 的 /traffic 不带累计值，改为从 /connections 读取累计上传/下载，顶栏和概览恢复显示
- sing-box 下「平均解析耗时」改为直接向 dns-in(1053) 发送 UDP 查询测速（国内、国外随机子域名各一次），不再显示「不支持」

## v6.9.8 顶栏字体加大加粗
- Logo、运行状态、内核版本、上传/下载/累计/内存数值和标签页文字全部加大加粗，标签与数值颜色更深，手机端同步放大

## v6.9.7 sing-box 下广告拦截生效并计数
- 在 sing-box 下修改广告设置（开关、黑白名单、新增列表）时，之前不会把列表转换成 sing-box 规则集，对应的拦截规则会被跳过；现在每次重载前都会先转换
- 拦截统计改为读取 sing-box 的 debug 日志：按连接记下目标域名，命中广告规则集的连接拒绝和 DNS 拦截都计入，概览「域名过滤」、广告页命中数、今日前五在 sing-box 下也能正常显示
- 已用 sing-box 1.14.3 实测：广告域名的连接被拒绝，DNS 查询返回 NXDOMAIN，白名单优先放行

## v6.9.6 mihomo 订阅自动转换给 sing-box 用
- 切到 sing-box 时，面板把 mihomo（Clash）订阅自动转换成 sing-box 节点；6.9.5 遇到带锚点（&/<<）、缩进不规整、多行规则的完整 mihomo 配置时读不到 proxies，把 DNS 里的 `tls://` 当成节点链接报错
- 现在只截取 `proxies` / `proxy-providers` 两段解析，整段失败时逐个节点解析、坏的跳过；设备装了 py3-yaml 时优先用完整解析器
- 明文链接只识别行首的 `协议://`，不再把 YAML 里的地址当节点
- 解析失败时把订阅原文保存到 `/etc/mihomo-panel/sub-debug.txt` 方便排查

## v6.9.5 sing-box 兼容 mihomo 的订阅
- 「聚合」类订阅（mihomo 配置里用 `proxy-providers` 引用其他订阅）：mihomo 会自己去拉，sing-box 不会，之前面板把里面的订阅地址当成节点链接，报“不支持的链接类型”。现在面板会逐个下载 proxy-providers 并展开成节点，同时保留配置里直接写的 proxies
- 分享链接新增支持 `anytls://`、`hysteria://`（v1）、`socks://` / `socks5://`
- 下载解析失败时，用 mihomo 已缓存的同名订阅文件兜底
- 报错会写明是哪种链接不支持（如 `ssr://`）

## v6.9.4 修复切换 sing-box 内核失败
- sing-box 1.14 起普通 linux 包依赖 glibc，Alpine（musl）上无法运行，导致提示“架构不匹配或文件损坏”
- 现在在 Alpine 上优先下载 `-musl` 版，失败依次尝试普通版、`-glibc` 版；校验下载完整性，失败时列出每个包的具体原因
- 修复 6.9.2 引入的流量统计保存报错（每分钟保存失败、停止服务时报错），流量统计恢复正常保存

## v6.9.3 修复 6.9.2 面板打不开
- 6.9.2 改解析耗时时误删了广告统计的日志订阅函数，面板服务启动即报错退出；已恢复，功能与 6.9.2 相同

## v6.9.2 解析耗时不再「数据不足」
- 原来按小时取平均，要跨两个小时才有曲线；现在改为 5 分钟一段（24 小时 288 段），平均值按 24 小时内全部采样计算
- 面板启动后先每 10 秒连测 3 次，之后每分钟一次；有效段不足 2 个时用最近的原始采样画曲线，只有 1 次时画平线，打开概览十几秒就有数据
- 每次同时测国内（直连 DNS）和国外（代理 DNS）随机子域名，取平均；卡片右上角显示采样次数和最新一次耗时
- 采样随统计文件保存，重启面板不丢；sing-box 内核下显示「sing-box 内核不支持」

## v6.9.1 概览：站点延迟卡片 + 域名过滤
- 站点延迟移到概览最上方，每个站点一张卡片：站点图标、最近 30 次延迟柱状图（绿 / 黄 / 红分级，超时为红色满柱）、当前延迟；点卡片立即重测
  - 图标由路由器经代理下载站点 favicon（子域名没有时用主域名的，再不行用 Google 图标服务），缓存 7 天；都失败显示站点名首字
  - 延迟历史保存在面板服务里，多个浏览器同时打开时 20 秒内共用一次检测结果
- 广告拦截卡片改为「域名过滤」，按最近 24 个小时段统计：
  - 平均解析耗时：每分钟经核心解析器查一次随机子域名（国内走直连 DNS、国外走代理 DNS，避开缓存），sing-box 内核下不统计
  - 连接请求：核心日志里每小时的连接数
  - 已拦截：每小时被广告规则拒绝的连接数及占比
  - 被拦截域名排行：今日前 5
- 手机上站点卡片和域名过滤都是两列

## v6.9.0 概览页重新布局
- 移除概览的「设备排行」（按设备的流量仍可在 统计 页查看）
- 站点延迟改为柱状图：柱子越高越慢，绿 / 黄 / 红按延迟分级，超时显示红色斜纹满柱；悬停显示站点和具体数值
- 新增「🛡️ 广告拦截」卡片：今日 / 近 7 天拦截次数、已加载规则数、近 14 天每日拦截柱状图、今日拦截最多的 5 个域名；卡片上可直接开关广告拦截，「管理」跳到广告拦截页
- 「流媒体 / AI 解锁检测」和「网络诊断」移到新的「检测」页（手机在「更多」里）

## v6.8.2 去除面板密码
- 打开面板直接进入，不再需要登录，也不再弹出「修改默认密码」
- 设置 → 面板安全只保留 HTTPS；修改密码、退出登录相关按钮已移除
- 注意：局域网内能打开面板地址的设备都能管理，请勿把面板端口暴露到公网

## v6.8.1 LightGBM 开关
- 策略组页的 LightGBM 开关点了立即保存并应用，不用再点「保存并应用」
- 保存后服务端没有记住（服务端仍是旧版本）时明确提示，不再悄悄弹回关闭

## v6.8.0 新增 mihomo Smart 内核
- 设置 → 核心 → 内核：新增「mihomo Smart」（vernesong/mihomo，只有预览版），切换时没装会自动下载到 `/usr/local/bin/mihomo-smart`，与原版 mihomo 并存
- 策略随内核走，共用同一份设置、按内核生成配置：
  - mihomo：地区「竞技」组和「⚡ 全局自动选择」是 url-test
  - mihomo Smart：这些组自动改为 `type: smart`（按延迟 / 丢包 / 速度综合打分），切回 mihomo 自动恢复 url-test
  - sing-box：保持原样
  - 「⚖️ 哈希」组、自定义策略组、规则、DNS 三个内核都不变
- LightGBM 模型：策略组 → 地区分组里的开关，默认关；开启后下载 `Model.bin`（约 9 MB）到 `/etc/mihomo`，配置写入 `lgbm-auto-update`，每 72 小时经 GitHub 加速地址更新；也可点「更新模型」手动更新
- 内核更新：可选 mihomo Smart，支持检查、更新、回滚
- 节点页：Smart 组显示「智能竞技」，延迟取组内最低值，仍可点节点临时固定
- init.d/mihomo：按 `/etc/mihomo-panel/core` 为 `smart` 时启动 mihomo-smart

## v6.7.3 地区「自动优选」改为「竞技」
- 「🚀 节点选择」里的「🇯🇵 日本自动优选」等改名为「🇯🇵 日本竞技」：每 60 秒测速一次，容差 0，谁延迟最低就用谁
- 默认测速间隔 300 秒 → 60 秒、容差 50 ms → 0 ms；升级时仍是旧默认值的自动改过来，自己改过的保留（策略组 → 测速间隔 / 容差，⚡ 全局自动选择同样适用）
- 升级后自动迁移：节点选择里选中的、自定义策略组成员、规则和 DNS 里引用的「XX自动优选」都改指「XX竞技」

## v6.7.2 站点延迟更准确
- 概览 → 站点延迟：原来每次新建连接，把 DNS、TCP、TLS 握手都算进去，数值是实际体验的几倍。现在先建好连接，再在同一连接上请求一次，只计这一次的往返（与核心 unified-delay 测法一致，也接近浏览器复用连接时的实际速度）；服务器不支持复用连接时仍按完整耗时计算

## v6.7.1 负载均衡只保留一致性哈希
- 每个地区只生成一个负载均衡组「⚖️ <地区>哈希」（一致性哈希：同一目标域名固定走同一节点，会话稳定），去掉「轮询」「粘性」两组
- 自定义负载均衡组去掉策略选择，统一使用一致性哈希
- 升级后自动迁移：「🚀 节点选择」里选中的、自定义策略组成员和规则里引用的「⚖️ <地区>轮询 / 粘性」都改指「⚖️ <地区>哈希」；自定义负载均衡组的轮询 / 粘性会话改为一致性哈希

## v6.7.0 广告拦截内置分类规则
- 广告拦截 → 过滤列表新增「内置规则」，按国内 / 国外分类，点一下即可添加：
  - 国内 · 视频 / App：秋风广告规则（App 开屏、视频贴片、广告 SDK）、小米电视广告
  - 国内 · 网页：anti-AD、AdGuard 中文
  - 国内 · 隐私：blackmatrix7 隐私追踪
  - 国外 · 视频 / 电视：Smart-TV（电视界面广告与数据回传）
  - 国外 · 网页：AdGuard DNS filter、HaGeZi Multi
  - 国外 · 隐私：EasyPrivacy、Frogeye 一方追踪
- 列表格式新增支持 Clash 规则（DOMAIN、DOMAIN-SUFFIX，含 YAML payload 写法）；DOMAIN-KEYWORD、IP 类条目跳过
- 修复 v6.6.9 迁移：旧的「⚖️ <地区>负载均衡」原本用一致性哈希，却被迁移成「轮询」，同一网站频繁换出口 IP，导致需要登录或风控严格的网站（ChatGPT、银行、Cloudflare 验证）打不开；现在按原来保存的策略迁移（默认「⚖️ <地区>哈希」），行为与升级前一致。已经升级到 v6.6.9 的，请在「🚀 节点选择」或相关规则里手动改选「哈希」
- 说明：YouTube、爱奇艺等视频网站的片头广告和正片走同一域名，域名拦截无法去除，这类广告不在覆盖范围内

## v6.6.9 地区负载均衡三种策略、GitHub 地址
- 节点 ≥2 个的地区，原来的「⚖️ 日本负载均衡」拆成三个组：「⚖️ 日本轮询」「⚖️ 日本哈希」（一致性哈希）「⚖️ 日本粘性」（粘性会话），都出现在「🚀 节点选择」里，可以随时切换
- 轮询会把同一网站的不同连接分散到不同节点，带宽叠加效果最好，设为推荐；新建的自定义负载均衡组也默认用轮询
- 升级后自动迁移：原来选中的「⚖️ <地区>负载均衡」，以及自定义策略组、规则里对它的引用，都改成指向「⚖️ <地区>轮询」
- sing-box 内核：三个组都并入同地区的「自动优选」
- 策略组页去掉全局「负载均衡策略」选项（地区组已经各有固定策略，自定义组仍然可以单独选）
- 顶栏右侧新增 GitHub 图标，在新标签页打开 https://github.com/Skycnhe/Shunt，桌面和手机都显示；设置 → 面板更新里也显示完整仓库地址

## v6.6.8 代码清理
- 删除前端已不调用的旧接口 /api/tproxy、/api/memory
- /api/state（每 15 秒轮询）去掉前端不读取的字段，减少计算和传输量
- 删除未使用的函数与变量

## v6.6.7 背景图链接
- 外观 → 使用图片链接：改由路由器下载图片并保存，所有设备共用，不再受图床防盗链影响；路由器下载失败时退回由当前浏览器直接加载
- 新增「每天自动更新」：路由器每天重新下载一次链接，适合必应每日壁纸（如 https://bing.img.run/1920x1080.php）
- 面板页面不再向外部站点发送来源（Referer）
- 修复：sing-box 订阅经代理下载失败后，「直连重试」实际仍走代理

## v6.6.6 稳定性修复
- 修复：反查设备名时临时改动全局连接超时，可能导致同时进行的订阅下载、核心更新只有 2 秒超时而失败
- 面板 HTTP 连接加 30 秒读取/握手超时，卡住不发数据的连接不再永久占用线程（日志流不受影响）
- 登录失败记录定期清理，避免无限增长
- 策略组等页面的空表格提示自动换行，桌面端不再出现横向滚动条

## v6.6.5 桌面布局调整
- 桌面网页端两栏重新排布，避免一栏很长、另一栏留空：概览「网络诊断」、策略组「已识别的地区」、广告拦截「自定义规则」挪到右栏；设置 → 网络改为左「代理方式」、右三张卡片
- DNS 页：「DNS 设置」改为通栏，各 DNS 列表分两列排列；其余卡片两两并排
- 节点页：搜索框并入工具栏；广告拦截「立即更新全部」移到标题旁
- 手机端样式不变

## v6.6.4 网页版按钮放大
- 网页版（桌面浏览器，宽度 > 720px）按钮、标签页、分段切换、输入框整体放大，点击区域更大；手机端界面不变

## v6.6.3
- 项目更名为 Shunt，仓库改为 `Skycnhe/Shunt`：安装命令、面板在线更新地址、说明同步修改；备份文件名改为 `shunt-backup-日期.json`
- 服务名和目录仍为 `mihomo-panel`，旧版直接覆盖或在线更新即可

## v6.6.2
- 说明精简，加入面板截图；详细说明移到本文件
- 节点页：浏览器里保存的展开状态损坏时不再报错

## v6.6.1 修复
- mihomo「全局」模式实际走直连：内置 GLOBAL 组默认选第一项 DIRECT。现在切到全局、以及核心重载 / 重启后，GLOBAL 未选代理时自动指向「🚀 节点选择」（sing-box 不受影响）

## v6.6 新增：主题与背景图
- 设置 → 外观：10 套主题（默认深色 / 浅色，赛博朋克、极光、深海、落日、黑客帝国、黑金、樱花、薄荷），每台设备单独记住
- 自定义背景图：上传（浏览器内压缩到最长边 2560px）或使用图片链接，可调模糊和遮罩；上传的图片存于 `/etc/mihomo-panel/bg.img`，所有设备共用

## v6.5 新增：节点延迟稳定显示 + 隐藏超时节点
- 面板缓存每个节点最近一次测速结果（`/etc/mihomo-panel/delays.json`），核心重载 / 重启 / 切换内核后记录清空时用缓存补上，不再忽有忽无
- 合并订阅节点与配置节点的测速记录，取所有测速地址中最新的一条
- 策略组延迟改为显示当前实际使用节点的延迟
- 核心重载或重启后自动在后台补测一遍全部节点（用「🖐️ 手动选择」，不影响 📌 固定）
- 节点页新增「隐藏超时」开关（会记住），概览的节点选择同步生效；未测速和当前选中的节点照常显示

## v6.4 新增：mihomo / sing-box 双内核

「设置 → 核心 → 内核」一键切换。订阅、节点、规则、规则集、DNS、广告拦截、绕过设备、设备备注等设置两个内核共用，切换时按各自格式生成**独立的配置文件**：mihomo 用 `/etc/mihomo/config.yaml`，sing-box 用 `/etc/sing-box/config.json`。

- 切换流程：设备上没有 sing-box 时先下载最新正式版 → 下载订阅、GEO / 规则集 → 生成配置并用 `sing-box check` 校验 → 重启核心；30 秒内没响应自动切回原内核
- 面板其余功能不变：节点切换与测速、连接、流量、日志、规则测试、诊断、看门狗、定时任务都通过 sing-box 的 Clash API 工作
- sing-box 下改配置用 SIGHUP 热重载，透明代理规则不受影响
- 「设置 → 系统 → 内核更新」可分别更新 / 回滚 mihomo 与 sing-box

sing-box 与 mihomo 的差异（面板已自动处理）：

| 项目 | sing-box 下的处理 |
|---|---|
| 负载均衡 / 故障转移组 | sing-box 没有：地区「⚖️ 负载均衡」并入同地区「自动优选」，引用它的规则 / DNS 自动改指向；自定义的这两类组按自动测速（urltest）运行 |
| 订阅 | sing-box 不能自己拉取：面板下载并解析（Clash YAML / sing-box JSON / Base64 / 分享链接），按「订阅自动更新间隔」刷新；ssr、snell、wireguard 节点跳过 |
| GEO / 规则集 | 改用 MetaCubeX meta-rules-dat 的 `.srs`，由面板下载到 `/etc/sing-box/rules/`；yaml / text 规则集自动转换；mihomo 专用 `.mrs`（MetaCubeX 的除外）无法使用 |
| DNS | 每组 DNS 只用第一个服务器；hosts 只支持精确域名 → IP |
| URLTest 组 | 不能手动固定节点 |

## v6.3 新增

- **安全**：密码改为 PBKDF2 哈希保存（旧版明文密码首次启动自动转换）；登录改用随机会话令牌，30 天无访问自动失效；可「退出登录 / 退出所有设备」，改密码后其他设备自动下线；仍在使用默认密码 admin 时登录后强制修改；实时日志改用 60 秒一次性票据，令牌不再出现在 URL 里
- **性能**：页面切到后台时停止所有轮询，切回来立即刷新；请求失败按 2、4、8…最多 30 秒退避；连接列表改走精简接口 `/api/conns` 并 gzip 压缩（500 条连接约 480KB → 21KB），概览页改为每 3 秒；`index.html` gzip + ETag（约 160KB → 58KB，未变化时只回 304）
- **布局**：节点页默认只展开「🚀 节点选择」「🖐️ 手动选择」，分流组只在顶部「策略选择」下拉里出现，新增节点搜索和地区筛选；设置页分为 网络 / 核心 / 系统 / 通知与安全 / 备份与更新 五个子页；手机端底部导航（概览、节点、连接、日志、更多），连接页改成卡片列表；概览页重新排版，手机上「节点选择」提到最前
- 支持「添加到主屏幕」（PWA manifest）

## v6 新增
- 🚀 **节点选择自适应**：只包含「<地区>自动优选」（url-test，顺序 日本 / 新加坡 / 香港 / 美国 / 其他）、「⚖️ <地区>负载均衡」（每个有节点的地区都生成，顺序 香港 / 日本 / 新加坡 / 美国 / 其他）、「🖐️ 手动选择」（全部节点）、「⚡ 全局自动选择」「🏠 直连」。没有节点的地区不生成；完全没有节点时只剩 🏠 直连。自定义策略组不再加入节点选择，只作为分流组候选
- 🔁 **旧版名称自动迁移**：如「🇺🇸 美国」→「🇺🇸 美国自动优选」、「🇺🇸 美国均衡」→「⚖️ 美国负载均衡」、「♻️ 自动选择」→「⚡ 全局自动选择」，规则、规则集、自定义组、DNS 引用和当前选中的节点都会保留
- 🌐 **DNS 页（新）**：直连 DNS、代理 DNS、默认 DNS、节点域名解析 DNS、Fake-IP 过滤 均可逐条添加 / 删除 / 拖动排序（添加时校验格式）；新增 hosts 静态解析、nameserver-policy 分流规则编辑；清空 DNS 缓存、DNS 查询（显示该域名会走哪个上游）
- 🔒 **防 DNS 泄露**：一键「应用防泄露设置」、「DNS 泄露检测」（约 14 项配置检查 + Fake-IP 探测 + 经代理调用 bash.ws 实测出口 DNS），可选「阻止客户端绕过 DNS」
- 🕘 **配置历史**：自动保留最近 10 个版本，可一键恢复；概览新增节点快速切换卡片
- 🐞 规则测试改为经 mihomo 解析域名，不再走路由器系统 DNS

## DNS 防泄露说明
- 布局：`nameserver` = 代理 DNS（经 🚀 节点选择发出），`nameserver-policy` 把 `geosite:cn,private` 交给直连 DNS；开启 `respect-rules`，节点域名用 `proxy-server-nameserver`（国内 DoH）解析，直连流量用 `direct-nameserver`；不使用 `fallback`，`prefer-h3: false`，`use-system-hosts: false`，DNS 的 IPv6 跟随 IPv6 开关；默认 fake-ip
- 「阻止客户端绕过 DNS」：拒绝局域网设备访问 853（DoT）以及常见公共 DoH 的 IP / 域名（只匹配 TProxy / TUN 入站，不影响 mihomo 自身查询），并让 `tproxy.sh` 把发往任意服务器的 53 端口请求都重定向到 mihomo
- 旁路由**自身**的 `/etc/resolv.conf` 不会被强制改走 mihomo，泄露检测里会列出它；如需本机也防泄露，可改为 `nameserver 127.0.0.1` 并让 53 指向 mihomo（或把上游换成你信任的 DNS）。面板在代理不可用时的直连兜底请求仍使用系统 DNS
- 浏览器自带的「安全 DNS（DoH）」会绕过旁路由，建议关闭或开启上面的阻止选项

## v5 新增
- 🧭 **策略组页（新）**
  - **地区负载均衡**：同一地区有 2 个及以上节点时自动生成「🇺🇸 美国均衡」「🇯🇵 日本均衡」等 `load-balance` 组，策略可选 一致性哈希（默认）/ 轮询 / 粘性会话；原有地区组（url-test 自动测速）保留
  - **地区主分组类型可选**：自动测速 / 手动 / 故障转移 / 负载均衡；不是自动测速时另生成「🇯🇵 日本自动」url-test 组；可设测速间隔、容差、测速地址、懒惰测速
  - **地区识别扩展**：新增韩国、英国、德国、法国、荷兰、加拿大、澳大利亚、俄罗斯、印度、土耳其、马来西亚、泰国、越南、菲律宾、阿根廷、巴西，以及「🌐 其他」；**只为确实有节点的地区生成分组**（订阅节点从核心读取并缓存）。英文缩写不再误匹配（如 `US` 不再匹配 Russia / Plus / Australia）
  - **自定义策略组**：名称、图标、类型（手动 / 自动测速 / 故障转移 / 负载均衡 + 策略）、成员（节点 / 分组 / DIRECT / REJECT，可排序）、按正则筛选全部节点（可含订阅节点，实时预览匹配数）、是否加入「节点选择」与分流组候选；可在自定义规则、规则集、代理 DNS（`#组名`）中引用。拒绝重名、与节点 / 内置组同名、成员不存在、循环引用；改名自动同步规则 / 规则集 / DNS / 其他组里的引用，删除时引用改为「🚀 节点选择」
  - （v6 起节点选择结构见上；）地区组、均衡组、自定义组会加入 YouTube / Google / Telegram / AI / Netflix / 漏网之鱼 的候选
- 🛰 **节点页重做**
  - 顶部「策略选择」：每个手动选择组一个下拉框，直接切换走哪个节点 / 分组
  - 每个策略组是**可折叠卡片**：标题显示类型、当前选择链路（如 `→ 🇺🇸 美国 → US 03`）、负载均衡策略、节点数 / 分组数、组延迟、健康圆点和单组测速；节点多于 12 个的组默认收起，展开状态记在浏览器里，支持全部展开 / 全部收起
  - 自动测速 / 故障转移组可点选节点**临时固定**，点 📌 取消固定恢复自动
- ➕ 其他：
  - 🔍 **域名嗅探开关**（设置 → 核心服务）
  - 📄 **查看 / 下载生成的 config.yaml**（控制器密钥自动隐藏，可搜索）
  - ⬆️ **面板在线更新**：从 `Skycnhe/Shunt`（Hk001）下载最新文件，先经 mihomo 代理、失败直连，可填 GitHub 加速地址（如 `https://ghfast.top/`）；更新前校验 Python / Shell 语法并备份，可一键回滚
  - 📶 订阅列表显示流量进度条与剩余天数；订阅更新后自动重新识别地区分组（另外每 10 分钟检查一次）
  - 节点选择在核心重启后保持（`profile.store-selected`，已验证）
  - `mihomo -t` 报正则错误（panic）时也能显示具体原因

## v4 新增
- 🎛 **顶栏常驻**：核心运行状态 + 启动 / 停止（二次确认）/ 重启按钮；上传 / 下载速率、累计上传 / 下载、内存占用（读取核心 `/traffic`、`/memory` 流）始终可见
- 🔀 **代理方式三选一：TProxy / TUN / 关闭**。TUN 使用 mihomo 内置 `tun`（协议栈 system / gvisor / mixed 可选，auto-route、auto-redirect、auto-detect-interface，DNS 劫持 any:53，strict-route 默认关闭，网卡名可改）；两种模式互斥，看门狗与 `tproxy.sh` 都按当前模式处理
- 🛡 **广告拦截**（AdGuard Home 风格）：订阅 AdGuard DNS filter、anti-AD 或任意列表（ABP `||domain^`、`@@||domain^`、hosts、纯域名），自定义黑 / 白名单、自动更新、总开关、可选 DNS 层拦截，统计每个列表的规则数与今日拦截、拦截排行，并提供「检测域名」
- 🌐 **DNS 设置**：直连 DNS / 代理 DNS（`#策略组` 经节点发出）/ 默认 DNS、nameserver-policy 分流、fake-ip / redir-host、Fake-IP 过滤、缓存算法 ARC / LRU，以及经 mihomo 的「DNS 查询」工具
- 🧹 **日志自动清理**：日志上限 1 / 2 / 5 / 10 / 20 MB（默认 5），超限自动截断保留最后 200 行，显示当前大小，可立即清理
- 💎 **苹果风毛玻璃主题**：彩色柔和背景 + 半透明模糊卡片、iOS 分段控件与开关、SF 字体，深色 / 浅色均适配，手机自适应
- ➕ 另外新增：
  - 🏷 **设备名称**：连接 / 统计 / 概览里显示设备名（备注 → DHCP 租约 → /etc/hosts → 反向解析），可直接点 ✎ 设置备注
  - ⏰ **定时任务**：每天定时更新订阅、重启核心、更新 GEO；节点定时自动测速，节点页可按延迟排序、一键全部测速
  - 🩺 **一键网络诊断**：核心、配置校验、IP 转发、TProxy 规则 / TUN 网卡与模块、DNS 端口与国内外解析、直连与代理出站、磁盘空间，逐项给出修复建议


# 详细说明

## 代理方式 / DNS / 广告拦截说明

- **代理方式**在“设置”里切换：TProxy（nftables，默认）、TUN（mihomo 虚拟网卡，stack 可选 system / gvisor / mixed）、关闭。切换前先用 `mihomo -t` 校验，失败自动回滚。
- **TUN 模式**：auto-route、auto-detect-interface、DNS 劫持始终开启；auto-redirect 默认开启，内核不支持时面板会自动关闭它并重试一次。TUN 下设备绕过只支持按 IP（转为 `SRC-IP-CIDR,…,DIRECT`），按 MAC 绕过仅 TProxy 可用。`install.sh` 会加载 `tun` / `nft_tproxy` 模块并写入 `/etc/modules`，持久化 `net.ipv4.ip_forward=1`。
- **DNS**：直连 DNS 用于国内域名（`geosite:cn`），代理 DNS 用于其余全部域名（可写成 `https://1.1.1.1/dns-query#🚀 节点选择` 指定走哪个策略组）；可切换 fake-ip / redir-host、编辑 fake-ip 过滤列表，“DNS 查询”工具可直接测解析结果。
- **广告拦截**：兼容 AdGuard / ABP（`||domain^`、`@@||domain^`）、hosts 和纯域名格式的规则列表，自动转换为 mihomo 规则集并放在所有规则之前；白名单优先于拦截。AdGuard DNS filter + anti-AD 全开约 27 万条，核心内存多约 50MB。可选 DNS 级拦截（返回 NXDOMAIN），此方式的拦截不计入“今日拦截”统计。
- **日志**：超过设定上限（默认 5MB）自动保留最后 200 行，也可在“日志”页手动清理。

## 策略组说明
- **负载均衡策略**：一致性哈希——同一目标域名固定走同一节点，兼顾分流与登录状态（推荐）；轮询——每个新连接换一个节点，多线程下载叠加带宽最明显，但有的网站会因 IP 变化要求重新验证；粘性会话——同一设备访问同一网站 10 分钟内固定节点。负载均衡只会使用健康检查通过的节点。
- **地区识别**基于节点名称（中文、英文、城市名、国旗 emoji、ISO 缩写）。订阅刚添加还没下载时，先生成 5 个常用地区，下载完成后自动按实际节点重新生成。
- **自定义组引用内置分流组**：开启“加入节点选择”的自定义组会出现在「🚀 节点选择」等组的候选里，因此它不能再引用这些组（会循环）；需要“跟随节点选择”这类组时关闭该开关即可。
- 地区组消失（例如订阅里没有某地区的节点了）时，引用它的规则自动改走「🚀 节点选择」，自定义组里跳过该成员，配置不会因此失效。

## 客户端设置
把需要代理的设备（或主路由 DHCP 下发）的 **网关** 和 **DNS** 都设为旁路由的 IP。

## 内置分流
（TUN 模式绕过设备）→ 广告拦截（白名单优先）→ 自定义规则 → 规则集 → 局域网直连 → AI 服务 → Netflix → YouTube → Google → Telegram → 境外走「🚀 节点选择」→ 国内直连 → 「🐟 漏网之鱼」。

## 文件位置
| 路径 | 说明 |
|---|---|
| `/etc/mihomo/config.yaml` | 面板自动生成的 mihomo 配置（勿手改，会被覆盖） |
| `/etc/sing-box/config.json` | 面板自动生成的 sing-box 配置（使用 sing-box 内核时） |
| `/etc/sing-box/rules/` | sing-box 用的 GEO / 规则集 / 广告规则文件 |
| `/etc/mihomo-panel/core` | 当前内核（mihomo / singbox），开机由 `/etc/init.d/mihomo` 读取 |
| `/etc/mihomo-panel/sb_subs/` | sing-box 模式下面板下载解析的订阅节点缓存 |
| `/etc/mihomo-panel/data.json` | 面板数据：密码、订阅、手动节点、自定义规则、通知设置 |
| `/etc/mihomo-panel/stats.json` | 流量统计（保留 60 天） |
| `/etc/mihomo-panel/provider_nodes.json` | 订阅节点名缓存（核心未运行时用于生成地区分组） |
| `/opt/mihomo-panel/.backup/` | 面板在线更新前的备份（用于回滚） |
| `/etc/mihomo-panel/adblock_stats.json` | 广告拦截统计（保留 14 天） |
| `/etc/mihomo/adblock/` | 转换后的广告拦截规则文件与 meta.json |
| `/etc/mihomo-panel/cert.pem` `key.pem` | HTTPS 自签名证书（开启 HTTPS 时生成） |
| `/opt/mihomo-panel/` | 面板程序 |
| `/var/log/mihomo.log` | 核心日志 |

## 系统优化（v6.2）
面板「设置 → 系统优化」可一键开启：BBR + fq、网络缓冲区（按内存计算，照顾 Hysteria2 / TUIC）、TCP 连接优化、连接跟踪表、mihomo 文件句柄上限、多核网络分流 RPS、CPU 性能模式、chrony 时间同步。
参数写入 `/etc/sysctl.d/98-shunt-optimize.conf` 与 `/etc/local.d/shunt-optimize.start`，关闭或「全部恢复」会还原为原值；同页可做直连 / 经代理下载测速对比效果。

## 注意事项
- 流量统计每 5 秒采样一次连接：总量来自核心计数器（准确），设备 / 节点明细按连接增量累计，存活不足 5 秒的短连接或连接最后几秒的流量可能不计入明细。
- 解锁检测走 mixed 端口（7890）并按当前规则分流，结果反映各服务实际使用的节点；地区识别为尽力而为，各网站页面改版后可能需要更新。
- 规则测试会通过 7890 对目标的 443 端口发起一次真实连接；核心不可用时回退为静态推断（GEOSITE / GEOIP / RULE-SET 无法静态判断，会列出供参考）。
- Telegram 通知优先经代理发送，核心故障时改为直连，国内网络直连 Telegram 可能失败。
- 看门狗只在核心“意外”停止时介入；在面板里手动“停止”核心不会被自动拉起。TUN 模式下核心退出后 TUN 路由随之消失，看门狗再撤掉 DNS 重定向保证局域网能上网。
- 日志清理是原地截断：OpenRC 以追加模式写日志，截断后继续写到新末尾。
- 设备名称的反向解析在后台进行，结果缓存 30 分钟；只对私有地址做反向解析。
- 面板在线更新只替换面板文件（server.py、index.html、tproxy.sh、selftest.sh、init.d 脚本），不动 mihomo 核心和 data.json；更新后面板自动重启。
- 自定义策略组的正则同时用于面板（Python）和 mihomo（regexp2）；保存时两边都会校验，个别仅一方支持的语法会被 `mihomo -t` 拒绝并自动撤销。
- 定时任务按旁路由本机时区执行（Alpine 默认 UTC，可 `setup-timezone -z Asia/Shanghai`）。

