from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from repair.feishu import manage_roster
from repair.store import Store, WorkflowError


def test_only_ops_group_owner_can_change_roster(tmp_path):
    path = tmp_path / "repair.db"
    store = Store(path, [])
    messenger = Mock()
    messenger.group_owner.return_value = "ou_owner"
    event = SimpleNamespace(
        sender=SimpleNamespace(sender_id=SimpleNamespace(open_id="ou_member")),
        message=SimpleNamespace(chat_id="oc_ops", message_id="om_add", mentions=[
            SimpleNamespace(key="@_user_1", id=SimpleNamespace(open_id="ou_bot")),
            SimpleNamespace(key="@_user_2", id=SimpleNamespace(open_id="ou_operator")),
        ]),
    )
    add = "@_user_1添加运维@_user_2"
    manage_roster(store, messenger, "oc_ops", event, add)
    assert messenger.send.call_args.args[3]["text"] == "只有运维群群主可以修改名单。"
    messenger.send.reset_mock()
    event.sender.sender_id.open_id = "ou_owner"
    manage_roster(store, messenger, "oc_other", event, add)
    messenger.send.assert_not_called()
    manage_roster(store, messenger, "oc_ops", event, add)
    messenger.send.assert_called_once()

    store = Store(path, [])
    ticket = store.create("form", "reporter", "location", "description")
    with store.connection() as db:
        db.execute("UPDATE tickets SET group_message='om_card' WHERE id=?", (ticket,))
    store.change(ticket, "ou_operator", "om_card")
    store = Store(path, ["ou_operator"])
    event.message.message_id = "om_remove"
    manage_roster(store, messenger, "oc_ops", event, "@_user_1 移除运维 @_user_2")
    event.message.message_id = "om_add"
    manage_roster(store, messenger, "oc_ops", event, add)
    with pytest.raises(WorkflowError, match="指定运维"):
        store.change(ticket, "ou_operator", "om_card")
    store.change(ticket, "ou_operator", "om_card", "fixed")
