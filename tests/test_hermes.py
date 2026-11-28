import asyncio, pytest
from integrations.hermes import server, get_digest


def test_discovery():
    tools = asyncio.run(server.list_tools())
    assert {t.name for t in tools} == set(
        "get_agenda get_open_tasks get_case search_authorized_items capture_text create_calendar_proposal list_pending_approvals get_digest complete_task".split()
    )


def test_owner_mismatch(monkeypatch):
    monkeypatch.setenv("HERMES_ALLOWED_USER_ID", "owner")
    monkeypatch.setenv("HERMES_GATEWAY_OWNER_ID", "other")
    with pytest.raises(PermissionError):
        get_digest()
