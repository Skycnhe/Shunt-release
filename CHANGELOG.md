# 更新记录与详细说明

## v9.2.49 实验（shunt-honk 分支）：面板更新加 GH 加速代理选项，可选加速或者直连
data.json 新增 gh_mode（默认 auto），旧数据自动补默认值。
- 新增（下载方式三档）：「设置 → 备份与更新 → 面板更新」加「下载方式」选择：自动（加速优先，失败切直连）/ GH 加速（只走加速镜像）/ 直连（不走镜像），保存到 data.json；自定义加速前缀保留，排在内置镜像前面
- 面板在线更新、honk-core 下载/更新、GEO 数据、GitHub 广告列表都按所选方式下载；GitHub API 与 Token 无论哪档都只直连，永不发给镜像
- install.sh 支持 GH_MODE=auto|proxy|direct（默认 auto），README 说明；安装脚本里 GitHub API 改为只直连

