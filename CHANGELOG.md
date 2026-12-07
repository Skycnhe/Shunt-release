# 更新记录与详细说明

## v11.7.26 正式版：WARP 优选测完不再误报失败
data.json 格式不变。来自对面板全部功能的复查。
- 修复（WARP 端点优选）：非 TUN 模式（TProxy / 未开透明代理）下优选测完后，提示总是「优选失败：cannot access local variable 'msg'」，结果列表其实已经测出来了。原因是后台测速函数里给提示变量重新赋值，Python 把它当成了局部变量。现在提示正常显示「共测 N 个，M 个可用」；Go 后端本来就没有这个问题
- 测试：tests/test_warp.py 新增 test_scan_message_direct_mode（旧代码失败）

