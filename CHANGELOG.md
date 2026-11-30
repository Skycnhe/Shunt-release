# 更新记录与详细说明

## v11.7.13 正式版：规则集「更新」修复——一并重下 geosite 分类、同地址合并的规则集可更新、失败原因留在该行
本版只移植预览版 11.7.12 的规则集更新修复（规则集预设功能的修复，与预览版行为相同），不包含其他预览专属改动；data.json 格式不变。规则数显示（v11.7.12）不变。
- 修复：单个规则集点「更新」只重下那份 yaml，它引用的 geosite-*.srs 已有就不再下载——ads 这类只有一条 GEOSITE 的规则集「更新」等于没更新（规则数旁提示「含 geosite 分类」的那些）。现在一并重新下载它引用的分类（只下它引用的，首次下载不重复）；启动、保存设置时的普通同步照旧
- 修复：同地址被合并的规则集点「更新」，以前什么也没下载却提示「已更新」；现在更新保留的那个。不存在的规则集回 404、sing-box 用不了的 .mrs（非 MetaCubeX geosite 地址，没有对应 .srs）回 400 并说明原因，不再一律提示「已更新」
- 改动：「更新」按钮更新中显示「更新中…」；失败时原因除了 toast 还留在该规则集名下（「上次更新失败：…」），成功后清除
- 核实：用 arm64 sing-box 1.14.6 真实跑了 8 个预设 + 中文名规则集 + 同地址副本 + 两个 .mrs 规则集的「更新」流程：单个更新重写对应的 geosite-*.srs（同地址副本更新重写保留者的文件），外部 .mrs 回 400、不存在回 404，每次重载 `sing-box check` 通过
- 两个后端同步：Python sb_sync_assets 新增 geo_force、新增 sb_update_ruleset；Go sbSyncAssets（geoForce）、新增 SbUpdateRuleset，PUT /api/core/providers/rules/<名> 两边都改调它
- 测试：新增 tests/test_v11713.py、internal/singbox/fix_v11713_test.go，internal/webapi 的规则集 PUT 用例按新行为调整，版本断言移入新测试；tools/parity.py 两个后端一致，tools/corecheck.py 用 arm64 sing-box 1.14.6、1.14.6-reF1nd、1.15.0-alpha.15、1.15.0-alpha.15-reF1nd 校验通过

