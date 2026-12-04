import hashlib
import html
import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Thread

from .store import WorkflowError

LOG = logging.getLogger(__name__)
STATUS = {"pending": ("待认领", "orange"), "active": ("处理中", "blue"), "done": ("已完成", "green")}
STATUS["review"] = ("待验收", "orange")
ROSTER_COMMAND = re.compile(r"\s*(@_user_\d+)\s*(添加运维|移除运维)\s*(@_user_\d+)\s*")


def plain(content):
    return {"tag": "plain_text", "content": content}


def card(title, elements, color="blue"):
    return {
        "config": {"update_multi": True},
        "header": {"title": plain(title), "template": color},
        "elements": elements,
    }


def button(label, value):
    return {"tag": "button", "text": plain(label), "type": "primary", "value": value}


def form(name, fields, label, value, defaults=None):
    inputs = [
        {"tag": "input", "name": key, "label": plain(title), "placeholder": plain(hint), "max_length": limit}
        for key, title, hint, limit in fields
    ]
    for item in inputs:
        default = (defaults or {}).get(item["name"])
        if default:
            item["default_value"] = default
    submit = button(label, value)
    submit.update(name="submit", action_type="form_submit")
    return {"tag": "form", "name": name, "elements": inputs + [submit]}


def report_card(actor, defaults=None):
    fields = [
        ("location", "地点", "例如：三楼会议室", 100),
        ("description", "故障描述", "例如：投影仪显示无信号", 500),
    ]
    title = "提交报修"
    elements = []
    if defaults is not None:
        questions = [
            question for key, question in (
                ("location", "故障发生在哪里？"),
                ("description", "设备或设施出了什么问题？"),
            ) if key not in defaults
        ]
        title = "补充报修信息" if questions else "核对报修信息"
        if questions:
            elements.append({"tag": "div", "text": plain("\n".join(questions))})
    elements.append(form("report", fields, "提交报修", {"op": "create", "reporter": actor}, defaults))
    return card(title, elements)


def ticket_number(ticket_id):
    return f"BX-{ticket_id:04d}"


def group_card(ticket):
    status, color = STATUS[ticket["status"]]
    fields = f"状态：{status}\n地点：{ticket['location']}\n故障描述：{ticket['description']}"
    elements = [{"tag": "div", "text": plain(fields)}]
    if ticket["assignee"]:
        actor = html.escape(ticket["assignee"], quote=True)
        elements.append({"tag": "div", "text": {
            "tag": "lark_md", "content": f"处理人：<at id={actor}></at>"
        }})
    if ticket["status"] == "pending":
        elements.append({"tag": "action", "actions": [
            button("认领工单", {"op": "claim", "ticket": ticket["id"]})
        ]})
    if ticket["status"] == "active":
        elements.append(form("resolution", [("result", "处理结果", "填写处理措施和结果", 500)],
                             "标记完成", {"op": "complete", "ticket": ticket["id"]}))
    if ticket["result"]:
        elements.append({"tag": "div", "text": plain("处理结果：" + ticket["result"])})
    return card(ticket_number(ticket["id"]), elements, color)


def callback(store, event):
    action = event.action
    value = action.value or {}
    fields = action.form_value or {}
    actor = event.operator.open_id
    message_id = event.context.open_message_id
    operation = value.get("op")
    if operation == "create" and actor and actor == value.get("reporter"):
        ticket = store.create(message_id, actor, fields.get("location"), fields.get("description"))
        return f"报修已提交 · {ticket_number(ticket)}"
    if operation in ("accept", "reopen") and type(value.get("ticket")) is int and type(value.get("review")) is int:
        accepted = operation == "accept"
        store.review(value["ticket"], actor, value["review"], accepted)
        return "已确认解决" if accepted else "工单已重新打开，等待运维认领"
    if operation in ("claim", "complete") and isinstance(value.get("ticket"), int):
        result = fields.get("result", "") if operation == "complete" else None
        if operation == "complete" and result is None:
            result = ""
        store.change(value["ticket"], actor, message_id, result)
        return "认领成功" if operation == "claim" else "已标记完成"
    raise WorkflowError("当前操作不可用。")


class Messenger:
    def __init__(self, client):
        self.client = client

    def group_owner(self, group_id):
        from lark_oapi.api.im.v1 import GetChatRequest

        request = GetChatRequest.builder().chat_id(group_id).user_id_type("open_id").build()
        response = self.client.im.v1.chat.get(request)
        self.check(response)
        data = response.data
        return data.owner_id if data and data.owner_id_type == "open_id" else None

    @staticmethod
    def check(response):
        if not response.success():
            raise RuntimeError(f"飞书 API {response.code}: {response.msg}")

    def send(self, target_type, target, message_type, content, uuid):
        from lark_oapi.api.im.v1 import CreateMessageRequest, CreateMessageRequestBody

        body = (CreateMessageRequestBody.builder().receive_id(target).msg_type(message_type)
                .content(json.dumps(content, ensure_ascii=False)).uuid(uuid).build())
        request = CreateMessageRequest.builder().receive_id_type(target_type).request_body(body).build()
        response = self.client.im.v1.message.create(request)
        self.check(response)
        data = response.data
        if data is None or not data.message_id:
            raise RuntimeError("飞书未返回消息 ID。")
        return data.message_id

    def patch(self, message_id, content):
        from lark_oapi.api.im.v1 import PatchMessageRequest, PatchMessageRequestBody

        body = PatchMessageRequestBody.builder().content(json.dumps(content, ensure_ascii=False)).build()
        request = PatchMessageRequest.builder().message_id(message_id).request_body(body).build()
        self.check(self.client.im.v1.message.patch(request))


def deliver_one(store, messenger, group_id, app_id):
    row = store.next_delivery()
    if row is None:
        return False
    uuid = hashlib.sha256(f"{app_id}:{row['kind']}:{row['form_id']}".encode()).hexdigest()[:32]
    number = ticket_number(row["id"])
    group_message = None
    try:
        if row["kind"] == "group":
            group_message = messenger.send("chat_id", group_id, "interactive", group_card(row), uuid)
        elif row["kind"] == "refresh":
            messenger.patch(row["group_message"], group_card(row))
        elif row["kind"] == "review":
            if row["status"] == "review":
                review_id = row["delivery_id"]
                uuid = hashlib.sha256(f"{app_id}:review:{row['form_id']}:{review_id}".encode()).hexdigest()[:32]
                content = card(f"{number} 待验收", [
                    {"tag": "div", "text": plain(f"地点：{row['location']}\n处理结果：{row['result']}")},
                    {"tag": "action", "actions": [
                        button(label, {"op": op, "ticket": row["id"], "review": review_id})
                        for label, op in (("确认解决", "accept"), ("重新打开", "reopen"))
                    ]},
                ])
                messenger.send("open_id", row["reporter"], "interactive", content, uuid)
        else:
            notice = f"报修已提交，工单编号 {number}。"
            if row["kind"] == "result":
                notice = f"工单 {number} 已完成。\n地点：{row['location']}\n处理结果：{row['result']}"
            messenger.send("open_id", row["reporter"], "text", {"text": notice}, uuid)
    except Exception as error:
        LOG.warning("工单 %s 消息 %s 发送失败，将重试", number, row["kind"])
        store.retry(row, error)
    else:
        store.delivered(row, group_message)
    return True


def send_private_reply(store, messenger, actor, source_message, command, extractor=None):
    uuid = hashlib.sha256(f"reply:{source_message}".encode()).hexdigest()[:32]
    if command != "我的工单":
        defaults = None
        if command != "报修" and extractor is not None:
            try:
                defaults = extractor.extract(command)
            except Exception as error:
                LOG.warning("AI 提取失败，改用手动表单（%s）", type(error).__name__)
        messenger.send("open_id", actor, "interactive", report_card(actor, defaults), uuid)
        return
    tickets = store.recent_for_reporter(actor)
    lines = [
        f"{ticket_number(row['id'])} · {row['location']} · {STATUS[row['status']][0]}"
        for row in tickets
    ]
    text = "\n".join(["我的工单 · 最近 5 张", *lines]) if lines else "你还没有工单。发送「报修」可以提交一张。"
    messenger.send("open_id", actor, "text", {"text": text}, uuid)


def manage_roster(store, messenger, group_id, event, text):
    message = event.message
    if message.chat_id != group_id or not message.message_id:
        return
    command = ROSTER_COMMAND.fullmatch(text)
    if not command:
        return
    leading_mention, operation, target_mention = command.groups()
    mentions = {mention.key: mention.id for mention in message.mentions or []}
    target = mentions.get(target_mention)
    actor = event.sender.sender_id.open_id
    if not actor:
        return
    owner = messenger.group_owner(group_id)
    if owner is None:
        reply = "无法核实群主，请检查机器人的查看群信息权限。"
    elif owner != actor:
        reply = "只有运维群群主可以修改名单。"
    elif leading_mention not in mentions or leading_mention == target_mention or not target or not target.open_id:
        reply = "请用飞书的 @ 选择机器人和同事。"
    else:
        store.set_operator(message.message_id, target.open_id, operation == "添加运维")
        reply = f"已执行：{operation}。"
    uuid = hashlib.sha256(f"roster:{message.message_id}".encode()).hexdigest()[:32]
    messenger.send("chat_id", group_id, "text", {"text": reply}, uuid)


def run(store, app_id, secret, group_id, extractor=None):
    import lark_oapi as lark
    from lark_oapi.event.callback.model.p2_card_action_trigger import P2CardActionTriggerResponse

    messenger = Messenger(lark.Client.builder().app_id(app_id).app_secret(secret).build())
    stop = Event()

    def deliver():
        while not stop.is_set():
            try:
                if deliver_one(store, messenger, group_id, app_id):
                    continue
            except Exception:
                LOG.exception("处理待发送消息失败")
            stop.wait(1)

    def reply(actor, source_message, command):
        try:
            send_private_reply(store, messenger, actor, source_message, command, extractor)
        except Exception:
            LOG.exception("发送私聊指令回复失败")

    def receive(data):
        event = data.event
        if event.sender.sender_type != "user":
            return
        if event.message.message_type != "text" or not event.sender.sender_id.open_id:
            return
        command = json.loads(event.message.content).get("text", "").strip()
        if event.message.chat_type in ("group", "topic_group"):
            roster_replies.submit(roster_reply, event, command)
            return
        if event.message.chat_type != "p2p":
            return
        if command in ("报修", "我的工单"):
            replies.submit(reply, event.sender.sender_id.open_id, event.message.message_id, command)
        elif command and extractor is not None:
            ai_replies.submit(reply, event.sender.sender_id.open_id, event.message.message_id, command)

    def on_card(data):
        try:
            text = callback(store, data.event)
            kind = "success"
        except WorkflowError as error:
            text, kind = str(error), "warning"
        except Exception:
            LOG.exception("处理卡片回调失败")
            text, kind = "暂时无法处理，请稍后重试。", "error"
        return P2CardActionTriggerResponse({"toast": {"type": kind, "content": text}})

    def roster_reply(event, command):
        try:
            manage_roster(store, messenger, group_id, event, command)
        except Exception:
            LOG.exception("修改运维名单失败")

    with (
        ThreadPoolExecutor(max_workers=1) as replies,
        ThreadPoolExecutor(max_workers=2) as ai_replies,
        ThreadPoolExecutor(max_workers=1) as roster_replies,
    ):
        handler = (lark.EventDispatcherHandler.builder("", "")
                   .register_p2_im_message_receive_v1(receive)
                   .register_p2_card_action_trigger(on_card).build())
        worker = Thread(target=deliver, daemon=True)
        worker.start()
        try:
            lark.ws.Client(app_id, secret, event_handler=handler).start()
        finally:
            stop.set()
            worker.join()
