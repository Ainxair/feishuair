import json
from types import SimpleNamespace
from unittest.mock import Mock

from lark_oapi.event.callback.model.p2_card_action_trigger import P2CardActionTrigger

from repair.feishu import Messenger, callback, report_card
from repair.store import Store


def test_feishu_sdk_decodes_card_form(tmp_path):
    store = Store(tmp_path / "repair.db", [])
    payload = P2CardActionTrigger({"event": {
        "operator": {"open_id": "ou_employee"},
        "context": {"open_message_id": "om_form"},
        "action": {
            "value": {"op": "create", "reporter": "ou_employee"},
            "form_value": {"location": "三楼", "description": "投影仪无信号"},
        },
    }})
    assert callback(store, payload.event) == "报修已提交 · BX-0001"


def test_messenger_builds_real_sdk_requests():
    response = Mock()
    response.success.return_value = True
    response.data.message_id = "om_card"
    message = SimpleNamespace(create=Mock(return_value=response), patch=Mock(return_value=response))
    client = SimpleNamespace(im=SimpleNamespace(v1=SimpleNamespace(message=message)))
    messenger = Messenger(client)
    content = report_card("ou_employee")
    assert messenger.send("open_id", "ou_employee", "interactive", content, "unique") == "om_card"
    request = message.create.call_args.args[0]
    assert request.request_body.uuid == "unique"
    assert json.loads(request.request_body.content) == content
    messenger.patch("om_card", content)
    request = message.patch.call_args.args[0]
    assert request.paths["message_id"] == "om_card"
    assert json.loads(request.request_body.content) == content
