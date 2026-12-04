# 更新记录与详细说明

## v11.7.18 正式版：规则冲突提示正确处理 PASS
本版只移植预览版 11.7.17 的这一处修复（与预览版行为相同），不包含其他预览专属改动；data.json 格式不变。
- 修复（规则冲突提示，Python 与 Go 两个后端）：同一域名 / IP 的几条规则里第一条目标是 PASS 时，冲突提示把 PASS 当成「生效的那条」，说后面真正生效的规则「不生效」。PASS 命中后会继续往下匹配（生成配置时的去重本来就这样处理），现在冲突提示同样跳过 PASS，以它后面第一条非 PASS 规则为生效的那条；没有 PASS 的规则提示不变
- 核实：负载均衡（魔改内核 reF1nd 1.14.6 / 1.15.0-alpha.15 的 loadbalance 接受 consistent-hashing / round-robin，非法策略名 check 报错；面板只生成前两种）、负载均衡成员快照（只差成员不重载）、广告拦截白名单、规则去重 / 同地址规则集合并、Go 面板在线更新（公库 bin/SHA256SUMS 与 -bin 分支各架构 gz 及解压后的二进制全部一致）复核正常；parity 与 corecheck 在 4 个 sing-box 内核上通过
- 测试：新增 tests/test_v11718.py 与 internal/ruledup/fix_v11718_test.go（PASS 不当生效规则、只有 PASS 加一条时不提示、PASS 在后时照常列出、与去重一致、非 PASS 不变），版本断言移入新测试

