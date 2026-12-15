# 更新记录与详细说明

## v9.2.51 实验（shunt-honk 分支）：修复旁路由模式无法代理（lan_interface 自动探测）
data.json 可选 honk.lan_interface / wan_interface 手填覆盖，留空自动探测。
- 修复（真机根因）：config.dae 只有 wan_interface: auto、无 lan_interface 时 honk 只处理本机流量，LAN 客户端 DNS 查询直接 connection refused、旁路由无法代理。生成配置时默认自动探测默认路由网卡写入 lan_interface，单网卡旁路由 wan/lan 同为 eth0 也写
- 新增：「设置 → 核心 → honk 核心」可手填 LAN / WAN 接口覆盖（清空回自动探测）；系统体检加 lan_interface 检查项
