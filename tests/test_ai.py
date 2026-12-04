import json
import pytest
from io import BytesIO
from unittest.mock import Mock

from repair.ai import RepairExtractor
from repair.feishu import send_private_reply
from repair.store import Store


def test_model_request_extracts_and_validates_fields(monkeypatch):
    def respond(request, timeout):
        payload = json.loads(request.data)
        assert request.get_method() == "POST"
        assert request.get_header("Authorization") == "Bearer test-key"
        assert payload["model"] == "test-model"
        assert payload["messages"][-1] == {"role": "user", "content": "三楼投影仪没信号"}
        assert timeout == 15
        content = 'json-marker\n{"location":" 三楼 ","description":"投影仪没信号"}\n'
        content = chr(96) * 3 + content + chr(96) * 3
        return BytesIO(json.dumps({"choices": [{"message": {"content": content}}]}).encode())

    monkeypatch.setattr("repair.ai.urlopen", respond)
    extractor = RepairExtractor("https://example.test/v1/chat/completions", "test-key", "test-model")
    assert extractor.extract("三楼投影仪没信号") == {"location": "三楼", "description": "投影仪没信号"}


@pytest.mark.parametrize(("defaults", "questions"), [
    ({"description": "投影仪没信号"}, ["故障发生在哪里？"]),
    ({"location": "三楼"}, ["设备或设施出了什么问题？"]),
    ({}, ["故障发生在哪里？", "设备或设施出了什么问题？"]),
    ({"location": "三楼", "description": "投影仪没信号"}, []),
])
def test_ai_draft_prefills_editable_card_without_creating_ticket(tmp_path, defaults, questions):
    store = Store(tmp_path / "repair.db", [])
    messenger = Mock()
    extractor = Mock()
    extractor.extract.return_value = defaults
    send_private_reply(store, messenger, "ou_employee", "om_source", "投影仪没信号", extractor)
    target_type, actor, kind, card, uuid = messenger.send.call_args.args
    assert (target_type, actor, kind) == ("open_id", "ou_employee", "interactive")
    assert card["header"]["title"]["content"] == ("补充报修信息" if questions else "核对报修信息")
    assert [element["text"]["content"] for element in card["elements"][:-1]] == (
        ["\n".join(questions)] if questions else []
    )
    location, description, submit = card["elements"][-1]["elements"]
    assert location.get("default_value") == defaults.get("location")
    assert description.get("default_value") == defaults.get("description")
    assert submit["value"] == {"op": "create", "reporter": "ou_employee"}
    assert store.recent_for_reporter("ou_employee") == []


def test_failed_model_returns_manual_form_and_commands_skip_model(tmp_path):
    store = Store(tmp_path / "repair.db", [])
    messenger = Mock()
    extractor = Mock()
    extractor.extract.side_effect = TimeoutError
    send_private_reply(store, messenger, "ou_employee", "om_ai", "投影仪没信号", extractor)
    card = messenger.send.call_args.args[3]
    assert card["header"]["title"]["content"] == "提交报修"
    send_private_reply(store, messenger, "ou_employee", "om_manual", "报修", extractor)
    send_private_reply(store, messenger, "ou_employee", "om_query", "我的工单", extractor)
    extractor.extract.assert_called_once_with("投影仪没信号")
