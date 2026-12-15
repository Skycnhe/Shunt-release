# 更新记录与详细说明

## v9.2.45 实验（shunt-honk 分支）：新增 honk 核心后端（eBPF 透明代理）
data.json 新增 honk 字段（分流策略预设开关），其余格式不变。本条目只在 shunt-honk 实验分支，不进正式版。
- 新增第四个内核 honk（daeuniverse/honk honk-core，musl 静态版 Alpine / Debian 通用，x86_64 / aarch64）：设置 → 核心 → 内核切换里选择，切换时自动下载 honk-core 与 geosite/geoip 数据、生成并校验 config.dae、失败自动切回原内核；要求宿主机内核 6.12+、BTF、bpffs，PVE LXC 需特权容器
- 分流：订阅由面板下载解析（ssr / snell 跳过），策略组映射为 proxy / auto（urltest 自动最低延迟）/ manual / 地区组 / 自定义组，自定义规则与广告拦截（category-ads-all + 黑白名单）直接映射，DNS 国内直连 / 国外经代理分流
- HonkLoom 分流策略预设：ai_service（AI 服务）、streaming（流媒体）组与私有直连 / 广告拒绝 / QUIC 阻断 / Steam 直连 / 国内直连场景开关，在内核卡片里可开关
- 系统体检（内核 / BTF / bpffs / NFQUEUE / IP 转发 / 冲突代理）、配置快照（保留 15 份可恢复）、应用新配置后 60 秒断网自动回滚
- 不支持：链式代理、节点聚合、7890 mixed 代理口、FakeIP、自定义屏蔽清单订阅、规则集 RULE-SET（honk 模式下忽略并在兼容提示里明说）
- 安装：README-HONK.md 有一键安装命令与 PVE 宿主机 / LXC 特权准备命令
