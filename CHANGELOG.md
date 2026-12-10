# 更新记录与详细说明

## v11.7.36 正式版：「广告拦截」和规则集 ads 同时开着时提示重复
data.json 格式不变。
- 新增提示：「广告拦截」页打开、同时规则集里还有拦广告的规则集（目标是 REJECT、内容含 GEOSITE category-ads*，如预设 ads）时，两边都在拦广告。广告拦截页顶部显示「规则集里的 X 也在拦广告，和这里重复」，规则页该规则集下也给出同样提示，建议删掉规则集、只用带白名单的「广告拦截」页（规则集排在内置分流之前，白名单管不到它）。/api/adblock 新增 dup_rs（Python 与 Go 后端同步）
- 测试：tests/test_ad_dup.py 与 internal/ruledup/ad_dup_test.go

