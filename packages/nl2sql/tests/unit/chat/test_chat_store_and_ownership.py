import pytest

from nl2sql.chat import ConversationStore
from nl2sql.ownership import owned_by
from nl2sql.storage.sqlite import SqliteState


def test_only_the_same_tenant_and_user_owns():
    owner = ("acme", "ana")
    assert owned_by(owner, "acme", "ana")
    assert not owned_by(owner, "acme", "bob")
    assert not owned_by(owner, "globex", "ana")


def test_a_locked_conversation_cannot_be_locked_again():
    state = SqliteState(":memory:")
    state.migrate()
    store = ConversationStore(state)
    with store.locked("c1", 30):
        with pytest.raises(RuntimeError), store.locked("c1", 30):
            pass
        with store.locked("c2", 30):
            pass
    state.close()
