# 更新记录与详细说明

## v11.7.24 正式版：Google 专用组不再和竞技组重复测速
data.json 格式不变，组名不变（已有的选择照常有效）。
- 改进（🛡️ Google 专用）：某个地区里没有一个节点带中国 / 中转字样时，🛡️ Google 日本 / 美国和日本 / 美国竞技成员完全一样，🛡️ Google 自动和 ⚡ 全局自动选择也一样，以前两组各自测速、各自切换（切换记录里一次出现两条）。现在这种情况下 Google 组只是指向对应竞技组的选择组，同一批节点只测一遍；有中转节点的地区照旧单独测速并排除它们。Python 与 Go 后端同步
- 测试：新增 tests/test_gguard_dedup.py、internal/gguard TestGroupsAlias

