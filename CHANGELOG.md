# 更新记录与详细说明

## v9.4.19 实验（shunt-honk 分支）：广告拦截改小体积高效规则，只用订阅小列表
data.json 格式不变。用户选最优方案：去掉让 honk 常驻多占约 500 MB、热重载峰值翻倍的 geosite 大集。
- `geosite:category-ads-all` 彻底移除：DNS 与路由都不再生成，开关开着也不会再加载大集
- 场景「广告域名拦截」改回内联订阅小列表（DNS reject + 路由 block，白名单/黑名单/$important 优先级与视频 CDN 放行不变，googlevideo 仍无条件走 YouTube 组）；默认开，没保存过场景开关的设备更新后生效，已手动关掉的保持关、到规则页打开即可
- 单个列表超过 2 万条自动跳过并在生成警告里点名（anti-AD / HaGeZi / AdGuard DNS 这类大集不再内联）；秋风、Frogeye 等小列表照常。列表文件仍在磁盘，跳过不删
- 恢复广告列表后台自动更新：场景开着且有启用列表时按 adblock.interval（默认每天）下载，更新后热重载生效，不用手动点
- 测试：tests/test_honk_config.py 广告用例改 v9.4.19（小列表内联、大列表跳过、关场景不生成）；真 honk-core v0.1.0-beta.7 校验含小列表内联的生成配置通过

