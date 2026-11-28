class FakeMail:
    items = [
        (
            "mail-1",
            "Besprechung",
            {"confirmed": True, "start": "2026-12-04T10:00:00+01:00"},
        )
    ]


class FakeISIS:
    items = [("isis-1", "Übungsblatt 6", {"due": "2026-12-04"})]


class FakeCalendar:
    def __init__(self):
        self.events = {}

    def put(self, identity, event):
        self.events[identity] = event
        return identity
