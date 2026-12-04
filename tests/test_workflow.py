from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from repair.feishu import callback, deliver_one, send_private_reply
from repair.store import Store, WorkflowError


class FakeMessenger:
    def __init__(self):
        self.sent = []
        self.patched = []
        self.fail = False

    def send(self, target_type, target, kind, content, uuid):
        self.sent.append((target_type, target, kind, content, uuid))
        if self.fail:
            raise RuntimeError("network failure")
        return "group-message" if target_type == "chat_id" else "private-message"

    def patch(self, message_id, content):
        self.patched.append((message_id, content))


@pytest.fixture
def workflow(tmp_path):
    return Store(tmp_path / "tickets.db", {"ops-a", "ops-b"}), FakeMessenger()


def drain(store, messenger):
    while deliver_one(store, messenger, "ops-group", "app"):
        pass


def event(actor, message, value, fields):
    return SimpleNamespace(operator=SimpleNamespace(open_id=actor),
                           context=SimpleNamespace(open_message_id=message),
                           action=SimpleNamespace(value=value, form_value=fields))


def test_full_flow(workflow):
    store, transport = workflow
    report = event("employee", "report-card", {"op": "create", "reporter": "employee"},
                   {"location": "三楼会议室", "description": "投影仪无信号"})
    assert callback(store, report) == "报修已提交 · BX-0001"
    assert callback(store, report) == "报修已提交 · BX-0001"
    drain(store, transport)
    assert [message[1] for message in transport.sent] == ["employee", "ops-group"]
    assert "待认领" in str(transport.sent[1][3])
    callback(store, event("ops-a", "group-message", {"op": "claim", "ticket": 1}, {}))
    drain(store, transport)
    assert "处理中" in str(transport.patched[-1][1])
    assert "ops-a" in str(transport.patched[-1][1])
    callback(store, event("ops-a", "group-message", {"op": "complete", "ticket": 1},
                          {"result": "更换连接线"}))
    drain(store, transport)
    assert "待验收" in str(transport.patched[-1][1])
    assert transport.sent[-1][1] == "employee"
    first_card = transport.sent[-1][3]
    assert "更换连接线" in first_card["elements"][0]["text"]["content"]
    accept, reopen = [action["value"] for action in first_card["elements"][1]["actions"]]
    with pytest.raises(WorkflowError, match="报修人"):
        callback(store, event("ops-a", "private-message", reopen, {}))
    assert "重新打开" in callback(store, event("employee", "private-message", reopen, {}))
    drain(store, transport)
    assert "待认领" in str(transport.patched[-1][1])
    store.change(1, "ops-b", "group-message")
    store.change(1, "ops-b", "group-message", "更换投影仪")
    drain(store, transport)
    with pytest.raises(WorkflowError, match="待验收"):
        callback(store, event("employee", "private-message", accept, {}))
    current = transport.sent[-1][3]["elements"][1]["actions"][0]["value"]
    assert current["review"] != accept["review"]
    assert callback(store, event("employee", "private-message", current, {})) == "已确认解决"
    with pytest.raises(WorkflowError, match="待验收"):
        callback(store, event("employee", "private-message", current, {}))
    drain(store, transport)
    assert "已完成" in str(transport.patched[-1][1])
    with store.connection() as db:
        ticket = db.execute("SELECT * FROM tickets").fetchone()
        assert ticket["created_at"] <= ticket["claimed_at"] <= ticket["completed_at"]
        assert ticket["status"] == "done"


def test_concurrent_claim_and_permissions(workflow):
    store, transport = workflow
    ticket = store.create("form", "employee", "三楼", "无信号")
    drain(store, transport)
    with pytest.raises(WorkflowError, match="指定运维"):
        store.change(ticket, "employee", "group-message")
    with pytest.raises(WorkflowError, match="卡片不可用"):
        store.change(ticket, "ops-a", "wrong-message")

    def claim(actor):
        try:
            store.change(ticket, actor, "group-message")
        except WorkflowError:
            return None
        return actor

    with ThreadPoolExecutor(2) as pool:
        winners = [actor for actor in pool.map(claim, ("ops-a", "ops-b")) if actor]
    assert len(winners) == 1
    other = ({"ops-a", "ops-b"} - set(winners)).pop()
    with pytest.raises(WorkflowError, match="当前处理人"):
        store.change(ticket, other, "group-message", "修复")
    with pytest.raises(WorkflowError, match="处理结果"):
        store.change(ticket, winners[0], "group-message", " ")


def test_retry_is_persisted_and_uses_same_send_uuid(workflow):
    store, transport = workflow
    store.create("form", "employee", "三楼", "无信号")
    transport.fail = True
    assert deliver_one(store, transport, "ops-group", "app")
    restarted = Store(store.path, store.operators)
    with restarted.connection() as db:
        receipt = db.execute("SELECT * FROM deliveries WHERE kind='receipt'").fetchone()
        assert receipt["attempts"] == 1
        assert receipt["last_error"] == "network failure"
        db.execute("UPDATE deliveries SET retry_at=0 WHERE id=?", (receipt["id"],))
    transport.fail = False
    drain(restarted, transport)
    assert transport.sent[0][-1] == transport.sent[1][-1]
    assert restarted.next_delivery() is None


def test_rejects_missing_fields_and_wrong_reporter(workflow):
    store, transport = workflow
    with pytest.raises(WorkflowError, match="地点"):
        store.create("form", "employee", " ", "无信号")
    with pytest.raises(WorkflowError, match="不可用"):
        callback(store, event("other", "form", {"op": "create", "reporter": "employee"}, {}))
    assert not deliver_one(store, transport, "ops-group", "app")


def test_my_tickets_show_only_reporters_latest_five_with_current_status(workflow):
    store, transport = workflow
    for index in range(1, 7):
        latest = store.create(f"form-{index}", "employee", f"地点{index}", "无信号")
    store.create("other-form", "other", "其他人的地点", "网络断开")
    drain(store, transport)
    store.change(latest, "ops-a", "group-message")
    send_private_reply(store, transport, "employee", "query-1", "我的工单")
    receiver_type, receiver, kind, content, uuid = transport.sent[-1]
    assert (receiver_type, receiver, kind) == ("open_id", "employee", "text")
    assert content["text"].splitlines()[1:] == [
        "BX-0006 · 地点6 · 处理中",
        "BX-0005 · 地点5 · 待认领",
        "BX-0004 · 地点4 · 待认领",
        "BX-0003 · 地点3 · 待认领",
        "BX-0002 · 地点2 · 待认领",
    ]
    store.change(latest, "ops-a", "group-message", "已修复")
    send_private_reply(store, transport, "employee", "query-2", "我的工单")
    assert "BX-0006 · 地点6 · 待验收" in transport.sent[-1][3]["text"]
    send_private_reply(store, transport, "other", "query-3", "我的工单")
    assert transport.sent[-1][3]["text"].splitlines()[1:] == ["BX-0007 · 其他人的地点 · 待认领"]


def test_private_commands_show_empty_state_and_keep_report_form(workflow):
    store, transport = workflow
    send_private_reply(store, transport, "employee", "query", "我的工单")
    assert "还没有工单" in transport.sent[-1][3]["text"]
    send_private_reply(store, transport, "employee", "report", "报修")
    assert transport.sent[-1][2] == "interactive"
