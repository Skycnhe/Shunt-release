# 更新记录与详细说明

## v11.7.11 正式版：规则集「一键添加」预设（Perfect-Rules 8 个），生成配置时规则去重、同地址规则集合并，规则页提示冲突；classical 规则集里的 GEOSITE 不再被跳过
本版只移植预览版 11.7.11 的这一项功能（与预览版行为相同），不包含其他预览专属改动；data.json 格式不变。
- 新功能（规则 → 规则集订阅）：新增「一键添加预设」列表，可多选后一次添加 n0de-sudo/Perfect-Rules 的 8 个规则集（classical / yaml，jsDelivr 地址，每天更新）：ads → REJECT、ai → 🤖 AI 服务、youtube → 📹 YouTube、google → 🔍 Google、crypto / disney / software → 🚀 节点选择、apple → DIRECT（国内有 CDN，App Store / iCloud / 系统更新直连更快；Apple TV+ 等境外服务需要时改成节点选择）。每个预设附说明；已有同名或同地址的规则集不重复添加（原有的快速添加按钮同样按地址去重）。规则集列表的「策略」改成下拉框，添加后可直接改目标
- 说明：规则集排在内置分流之前。ai / youtube / google 与内置 GEOSITE category-ai-!cn / youtube / google 是同一分类，默认目标与内置相同，结果一致；改了目标后规则集旁会提示「与内置 XX 分流重叠，规则集优先」。ai 预设是 category-ai-!cn，DeepSeek / 豆包 / Kimi 等国内 AI 不在内，照常直连。software 预设按进程名匹配，只对面板本机的程序生效，旁路由下局域网设备的程序匹配不到
- 改动：打开「Gemini 跟随 Google」且有规则集覆盖 Gemini 域名（AI / Google 分类）、目标又不是 🔍 Google 时，Gemini 的 17 条域名规则提到规则集前面，Gemini 照旧走 🔍 Google（否则 ai 预设会把 Gemini 拉到 🤖 AI 服务）。没有这类规则集时规则顺序与以前完全相同
- 新功能（规则去重）：生成配置时，自定义规则、规则集、按设备分流、内置规则里匹配部分完全相同（同类型同值、同 no-resolve / src 参数）的规则只保留第一条——后面那条本来就不会命中，去掉不改变任何连接的命中结果（如按设备分流时前面多出的局域网直连与内置那份、TUN 绕过设备与同一设备的分流规则）；策略为 PASS 的规则不算遮挡。同一地址（且类型、格式相同）的规则集只保留第一个，自定义规则里引用后者的 RULE-SET 改指前者；被 DNS 策略引用的不合并
- 新功能（冲突提示）：自定义规则下方列出同一域名 / IP / 分类被多条规则指向不同策略的情况（哪条先生效、哪些不再命中）和重复规则，规则集旁提示与内置分流 / 前面规则的重叠；只提示，不改你的选择。范围：DOMAIN / DOMAIN-SUFFIX / IP-CIDR / GEOSITE / GEOIP 同类型同值，规则集按预设内容、MetaCubeX geosite 地址的文件名和转换时记下的 GEOSITE 分类比对；不下载、不展开远程规则集做全量交叉比对，DOMAIN 与 DOMAIN-SUFFIX 之间的包含关系、逻辑规则也不比对。接口 GET /api/rules/check（Python 与 Go 后端都有）
- 修复：classical 规则集里的 GEOSITE,分类（Perfect-Rules 的 ads / ai / youtube / google / apple / disney / crypto 都是这种写法）以前被跳过，只有 GEOSITE 的规则集转换时报「没有解析出任何规则」、整个规则集无效。现在转换时记下分类（rs-<名>.json.geo），引用这个规则集的路由规则 / DNS 规则同时引用 geosite-分类.srs（同一条规则里是「或」，命中范围与 mihomo 相同），首次下载时同一轮补下对应的 .srs；GEOIP 仍跳过并提示
- 修复：PROCESS-NAME-WILDCARD 以前不支持被跳过，现在转成匹配进程路径最后一段的 process_path_regex（* 任意串、? 单个字符）
- 测试：新增 tests/test_v11711.py、internal/ruledup/ruledup_test.go、internal/singbox/fix_v11711_test.go、internal/mihomo/fix_v11711_test.go 与 parity 夹具 presets_v11711（8 个预设 + 同地址重复 + 重复 / 冲突规则 + 按设备分流 + DNS rule-set 策略，带转换好的规则集文件）；去重前后命中结果用随机规则表逐个比对；版本断言移入新测试。tools/parity.py 两个后端一致，tools/corecheck.py 用 arm64 sing-box 1.14.6、1.14.6-reF1nd、1.15.0-alpha.15、1.15.0-alpha.15-reF1nd 校验通过

