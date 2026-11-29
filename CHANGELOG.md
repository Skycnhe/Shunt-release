# 更新记录与详细说明

## v9.2.8 正式版：订阅解析与分享链接修复——TUIC v4 节点不再让 sing-box 配置整份失效，SOCKS5 用户名、trojan REALITY、vmess HTTPUpgrade 分享不再出错
- 修复（sing-box）：订阅里有 TUIC v4 节点（只有 token、没有 uuid）时，以前照样写成 uuid 为空的 tuic 出站，`sing-box check` 报「invalid uuid」，整份 sing-box 配置用不了（订阅更新、改任何设置都失败）。现在这类节点（以及 uuid 不是标准 UUID 的 tuic 节点）跳过，计入「订阅中有 N 个节点的协议 sing-box 不支持…已跳过」；mihomo 不受影响
- 修复：导入 `socks5://user@host:1080` 这类只带用户名的 SOCKS5 链接时，用户名能当 Base64 解码（user、abcd 等长度是 4 的倍数的名字）就被解成乱码，节点认证失败。现在只有解出来确实是「用户名:密码」才按 Base64 处理（v2rayN 的 `socks://base64(user:pass)@…` 照常识别）
- 修复：导入 `trojan://…?security=reality&pbk=…&sid=…`（trojan + REALITY）以前丢掉 REALITY 参数，按普通 TLS 连接，节点不通。现在与 vless 一样读出 public-key / short-id（没写 fp 时按 chrome）
- 修复（订阅分享）：vmess 的 HTTPUpgrade 节点以前在 Base64 分享里写成 `net: ws`，客户端按 WebSocket 去连，连不上，现在写 `httpupgrade`；xhttp 等分享链接表达不了的传输以前一律写成 `type=tcp`，现在这类节点不进 Base64 分享（Clash 格式照常原样提供）；trojan REALITY 节点以前丢掉 pbk / sid 写成普通 TLS，现在照写 REALITY 参数；TUIC v4 节点以前写成 `tuic://:@…`，现在不进 Base64 分享
- 测试：新增 tests/test_v928.py（TUIC v4 跳过且 v5 保留、只带用户名的 SOCKS5 链接、HTTPUpgrade / xhttp / trojan REALITY / TUIC v4 分享与回读、trojan REALITY 导入），版本断言移入此文件；用 mihomo v1.19.34 `-t` 与 sing-box 1.14.6、1.15.0-alpha.15、1.15.0-alpha.15-reF1nd `check` 校验了 33 条各协议分享链接 + 18 个 Clash 订阅节点生成的配置

