# AI 报修与工单流转

飞书企业自建应用 MVP。员工私聊机器人发送「报修」，填写地点和故障描述。机器人返回工单编号并通知运维群。运维认领并提交处理结果后，机器人私发验收卡片。报修人可点击「确认解决」将工单归为已完成，或点击「重新打开」让原工单回到运维群的待认领状态。

员工私聊发送「我的工单」，可以查看本人最近 5 张工单的编号、地点和当前状态。

- [MVP 产品设计](<MVP 产品设计.md>)
- [MVP 技术方案](<MVP 技术方案.md>)
- [浏览器交互 Demo](demo/index.html)

## 配置飞书应用

1. 创建企业自建应用并启用机器人。开通「获取用户发给机器人的单聊消息」和「以应用的身份发消息」权限。
2. 将应用发布给测试人员，并把机器人加入测试运维群。
3. 分别启用事件和回调的长连接模式，订阅 `im.message.receive_v1` 与 `card.action.trigger`。如果开发者后台要求先建立连接，先启动下方服务，再保存订阅并发布配置。
4. 准备应用 ID、应用密钥、运维群 `chat_id` 和运维人员在此应用下的 `open_id`。

参考 [飞书事件订阅](https://open.feishu.cn/document/ukTMukTMukTM/uYDNxYjL2QTM24iN0EjN/event-subscription-configure-) 和 [飞书卡片交互](https://open.feishu.cn/document/feishu-cards/configuring-card-interactions)。

## 本地启动

使用 Python 3.10 或以上版本。在 PowerShell 中运行以下命令，将占位符替换为实际值。凭证通过环境变量传入。

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
$env:FEISHU_APP_ID = 'cli_...'
$env:FEISHU_APP_SECRET = '应用密钥'
$env:FEISHU_OPS_CHAT_ID = 'oc_...'
$env:FEISHU_OPERATOR_OPEN_IDS = 'ou_运维一,ou_运维二'
.venv\Scripts\python -m repair
```

默认数据库是 `data/repair.sqlite3`。部署到常驻机器时，可通过 `REPAIR_DATABASE` 指向持久化目录并只运行一个进程。工单和待发消息一起写入数据库，失败消息会记录在 `deliveries` 表并自动重试。长时间未处理的工单需留意飞书卡片的交互和更新有效期。

## 群主维护运维名单

在飞书后台开通接收群聊中 @ 机器人消息和查看群信息的权限，再发布应用。沿用 `im.message.receive_v1` 订阅。在配置的运维群里，群主可以发送 `@机器人 添加运维 @同事` 或 `@机器人 移除运维 @同事`，两个 @ 都使用飞书的成员选择。

名单变更保存在 SQLite 中并立即生效。已有的 `FEISHU_OPERATOR_OPEN_IDS` 仍可作为初始名单，群主的操作优先。首次部署可以省略此变量，直接由群主添加。被移除的人员仍可完成已认领的工单。

## 启用 AI 报修


使用支持 OpenAI Chat Completions 格式的模型服务。在启动机器人的同一个 PowerShell 窗口运行以下配置。接口地址使用服务商提供的完整 HTTPS 地址，模型名填写该服务商提供的模型 ID。

```powershell
$env:REPAIR_AI_URL = 'https://你的模型服务地址/v1/chat/completions'
$env:REPAIR_AI_MODEL = '你的模型ID'
$aiSecret = Read-Host '请输入模型 API Key' -AsSecureString
$env:REPAIR_AI_API_KEY = [System.Net.NetworkCredential]::new('', $aiSecret).Password
```

重新运行 `python -m repair` 后，私聊机器人发送「三楼会议室投影仪没信号」。机器人将这类私聊文本发送给所配置的模型服务，拿到提取结果后回传可编辑的确认卡片。只发送消息正文的前 2000 个字符，报修人 ID、群 ID 和数据库内容不随请求发送。确认提交才建单。模型请求失败时返回手填表单。

原文缺少地点或故障描述时，机器人会在卡片上询问缺失的信息，并保留已提取的内容。员工直接在同一张卡片里补齐后提交。

直接发送「报修」仍可打开手填表单，「我的工单」仍可查进度。这两个指令不会调用模型。清除上述三个环境变量并重启即可关闭 AI 入口。

## 验证

```powershell
.venv\Scripts\python -m pytest -q
node --test demo/tickets.test.js
```

飞书联调时，用一个员工账号和两个运维账号跑通报修、运维认领、处理完成和结果通知。验证两位运维同时认领时只有一位成功，另一位无法提交处理结果。
