# 更新记录与详细说明

## v11.7.14 正式版：TUIC v4 节点不再让整份 sing-box 配置失效；SOCKS5 用户名、trojan REALITY 导入修复；Go 后端不再丢掉带「;」的 ss 链接
本版只移植预览版 11.7.13 的这四处修复（与预览版行为相同），不包含其他预览专属改动；data.json 格式不变。
- 修复：订阅或手动节点里有 TUIC v4 节点（只有 token、没有 uuid，或 uuid 不是标准 UUID）时，以前照样写成 tuic 出站，`sing-box check` 报「invalid uuid」，整份 sing-box 配置用不了（订阅更新、改任何设置都失败）。现在这类节点跳过：手动节点在兼容提示里列出「节点「…」：sing-box 只支持 TUIC v5…已跳过」，订阅节点计入「不支持的协议已跳过」。标准 36 位 / 32 位十六进制、带 {} 或 urn:uuid: 前缀的 uuid 照常可用
- 修复：导入 `socks5://user@host:1080` 这类只带用户名的 SOCKS5 链接时，用户名能当 Base64 解码（user、abcd 等长度是 4 的倍数的名字）就被解成乱码，节点认证失败。现在只有解出来确实是「用户名:密码」才按 Base64 处理（v2rayN 的 `socks://base64(user:pass)@…` 照常识别）
- 修复：导入 `trojan://…?security=reality&pbk=…&sid=…`（trojan + REALITY）以前丢掉 REALITY 参数，按普通 TLS 连接，节点不通。现在与 vless 一样读出 public-key / short-id（没写 fp 时按 chrome）
- 修复（Go 后端）：分享链接的查询参数里有没转义的「;」（SIP002 常见写法 `ss://…?plugin=obfs-local;obfs=http;obfs-host=…`）或非法的「%」时，Go 后端整条链接报「invalid semicolon separator in query」丢掉节点（手动导入与 Base64 订阅都一样），Python 后端正常。现在 Go 后端按 Python 的方式解析查询串（只按「&」分隔、「%」宽松解码）；节点名 / 密码里有一个非法「%」（如 `#香港%20100%`）时也不再整串不解码；Base64 解出的无效 UTF-8 字节与 Python 一样丢弃
- 测试：新增 tests/test_v11714.py、internal/links/fix_v11714_test.go、internal/singbox/fix_v11714_test.go 与 parity 夹具 links_v11714，版本断言移入新测试；tools/parity.py 两个后端一致，tools/corecheck.py 用 arm64 sing-box 1.14.6、1.14.6-reF1nd、1.15.0-alpha.15、1.15.0-alpha.15-reF1nd 校验通过

