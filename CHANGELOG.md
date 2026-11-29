# 更新记录与详细说明

## v11.7.12 正式版：修复规则集更新后「规则数」一直显示 0
- 修复：规则 → 规则集订阅列表的「规则数」以前一直显示 0（面板给前端的规则集信息里写死 0，规则集更新、下载成功后也不变）。现在按转换后的规则集文件统计条目数；.srs 规则集（二进制，数不出来）、还没下载或文件读不出时显示「-」。同地址合并掉的规则集按保留的那个显示规则数与更新时间（Python 与 Go 后端相同）
- 界面：classical 规则集里有 GEOSITE 分类的（如 Perfect-Rules 的 ads / ai / youtube / google / apple / disney / crypto），规则数旁提示「含 geosite 分类」（鼠标悬停显示分类）：这部分规则在对应的 geosite-*.srs 里，不计入条目数，只有 GEOSITE 的规则集条目数为 0 属正常
- 测试：新增 tests/test_v11712.py 与 internal/singbox/fix_v11712_test.go（未下载为空、下载后按文件计数、.srs 与损坏文件为空、同地址合并按保留的统计、geo 提示），版本断言移入新测试；tools/parity.py 两个后端一致，tools/corecheck.py 用 arm64 sing-box 1.14.6、1.14.6-reF1nd、1.15.0-alpha.15、1.15.0-alpha.15-reF1nd 校验通过

