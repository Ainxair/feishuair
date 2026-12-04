# AI 报修与工单流转

飞书企业自建应用 MVP。员工私聊机器人发送「报修」，填写地点和故障描述。机器人返回工单编号并通知运维群。指定运维人员认领后，在群卡片填写结果并标记完成，机器人将结果私发给报修人。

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

## 验证

```powershell
.venv\Scripts\python -m pytest -q
node --test demo/tickets.test.js
```

飞书联调时，用一个员工账号和两个运维账号跑通报修、运维认领、处理完成和结果通知。验证两位运维同时认领时只有一位成功，另一位无法提交处理结果。
