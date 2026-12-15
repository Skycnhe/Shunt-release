# 更新记录与详细说明

## v9.2.47 实验（shunt-honk 分支）：安装自动补依赖 + GitHub 加速镜像兜底
data.json 格式不变。
- 修复 Alpine 最小容器一键安装直接中止：install.sh 的 PKGS 变量未定义，依赖一个没装就报「缺少 python3，安装中止」。现 Alpine/Debian 自动补齐全部依赖（python3、curl、wget、ca-certificates、iproute2、nftables、tar、coreutils 等），apk 失败自动换国内镜像重试，没有 curl 时下载走 wget 兜底
- GitHub 下载默认走加速镜像自动轮换（ghfast.top → gh-proxy.com → 直连，连接超时快速换源）：面板文件、honk-core、geo 数据都覆盖；下载后 SHA256/校验不一致自动换下一个源重试。可用 GH_PROXY=加速前缀 自定义（排最前）
- 面板内 honk-core 在线更新、geo 下载、面板在线更新同样加加速兜底；校验清单（SHA256SUMS/API）优先直连 GitHub，直连不通才走镜像
- README 一键安装给出加速版命令（ghfast.top / gh-proxy.com / wget 版），直连版保留

