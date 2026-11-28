import base64
import httpx
from sqlalchemy import select
from backend.db import Account, Cursor, Source
from integrations.mail import sync


def test_gmail_pages_history_and_expiry(sessions):
    history_expired = [False]

    def mock(r):
        path = r.url.path
        if path.endswith("/profile"):
            data = {"historyId": "10"}
        elif path.endswith("/history"):
            if history_expired[0]:
                return httpx.Response(404)
            data = {
                "historyId": "11",
                "history": [{"messagesAdded": [{"message": {"id": "2"}}]}],
            }
        elif path.endswith("/messages"):
            data = (
                {"messages": [{"id": "2"}]}
                if r.url.params.get("pageToken")
                else {"messages": [{"id": "1"}], "nextPageToken": "page2"}
            )
        else:
            data = {
                "id": path.rsplit("/", 1)[1],
                "raw": base64.urlsafe_b64encode(
                    b"From: demo@example.invalid\n\nHallo"
                ).decode(),
                "internalDate": "3000",
            }
        return httpx.Response(200, json=data)

    with httpx.Client(transport=httpx.MockTransport(mock)) as c:
        for expired in (False, False, True):
            history_expired[0] = expired
            with sessions.begin() as db:
                a = db.get(Account, "a")
                a.provider = "gmail"
                sync(db, a, c)
    with sessions() as db:
        assert len(db.scalars(select(Source)).all()) == 2
        assert db.scalars(select(Cursor)).one().payload["cursor"] == {"history": "10"}


def test_graph_rolls_back_on_throttle(sessions):
    import pytest

    def mock(r):
        if "skiptoken" in r.url.params:
            return httpx.Response(429)
        return httpx.Response(
            200,
            json={
                "value": [
                    {
                        "id": "id",
                        "body": {"content": "Hi", "contentType": "text"},
                        "receivedDateTime": "2026-11-20T10:00:00Z",
                    }
                ],
                "@odata.nextLink": "https://graph.microsoft.com/v1.0/me/mailFolders/inbox/messages/delta?skiptoken=next",
            },
        )

    with (
        httpx.Client(transport=httpx.MockTransport(mock)) as c,
        pytest.raises(httpx.HTTPStatusError),
    ):
        with sessions.begin() as db:
            a = db.get(Account, "a")
            a.provider = "graph"
            sync(db, a, c)
    with sessions() as db:
        assert not db.scalar(select(Source))
        assert not db.scalar(select(Cursor))


def test_graph_adds_sent_folder_without_restarting_inbox(sessions):
    old = "https://graph.microsoft.com/v1.0/me/mailFolders/inbox/messages/delta?old=1"
    paths = []

    def mock(request):
        paths.append(str(request.url))
        sent = "sentitems" in request.url.path
        msg = {"id": "sent", "receivedDateTime": "2026-11-27T10:00:00Z",
               "body": {"contentType": "text", "content": "Wann passt dir der Termin?"},
               "conversationId": "thread", "toRecipients": [{"emailAddress": {"address": "test@example.invalid"}}]}
        return httpx.Response(200, json={"value": [msg] if sent else [], "@odata.deltaLink": str(request.url.copy_with(query=b"next=1"))})

    from integrations.mail import graph
    from datetime import datetime, timezone
    with httpx.Client(transport=httpx.MockTransport(mock)) as client:
        stream = graph(client, {"delta": old}, datetime.now(timezone.utc))
        _, _, _, meta = next(stream)
        assert meta["direction"] == "outgoing" and meta["thread"] == "thread"
        assert meta["recipient"] == "test@example.invalid"
        import pytest
        with pytest.raises(StopIteration) as end:
            next(stream)
        assert set(end.value.value) == {"inbox", "sentitems"}
        assert paths[0] == old
