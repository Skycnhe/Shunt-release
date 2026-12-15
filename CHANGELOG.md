# 更新记录与详细说明

## v9.2.48 实验（shunt-honk 分支）：修复订阅重复节点导致配置校验失败
data.json 格式不变。
- 修复真机添加订阅报错「nodes[N]: node ID duplicates another node」：honk 的 node ID 按 URI 内容计算（不看节点名），订阅里同端点同凭据的重复节点（同一节点列多次或不同名字）会让整份 config.dae 校验失败、订阅添加被撤销。现生成节点时按去掉名字后的 URI 内容去重（vmess 去 ps、query 排序），保留第一个，被去掉的名字在自定义组引用时自动映射到保留的节点，面板给出去掉数量提示

