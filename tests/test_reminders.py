"""Reminders before calendar events: who is told, when, once, and again when the event moves."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete, select

from core.db import system_session
from modules.datalab.models import CalendarEvent, Dataset
from modules.markets import reminders
from modules.markets.models import AlertRule

NOW = datetime.now(UTC).replace(second=0, microsecond=0)
CODES = ("bls-calendar", "fed-calendar", "ecb-calendar", "us-treasury-auctions")


@pytest.fixture(autouse=True)
def _fresh(empty_dataset):
    def clear() -> None:
        for code in CODES:
            empty_dataset(code)
        with system_session() as session:
            session.execute(delete(AlertRule).where(AlertRule.condition == "event"))

    clear()
    yield
    clear()


def put(code: str, key: str, title: str, at: datetime, *, kind: str = "release", **meta) -> None:
    """Store an event, or move the one with this key."""
    meta = {"region": "US", "major": True, "period": "", **meta}
    with system_session() as session:
        dataset = session.scalar(select(Dataset.id).where(Dataset.code == code))
        event = session.scalar(
            select(CalendarEvent).where(CalendarEvent.dataset_id == dataset, CalendarEvent.key == key)
        )
        if event is None:
            session.add(CalendarEvent(dataset_id=dataset, key=key, kind=kind, title=title, scheduled_at=at, meta=meta))
        else:
            event.scheduled_at = at


def cpi(at: datetime, period: str = "May 2031") -> None:
    put("bls-calendar", f"us-cpi:{period}", "U.S. consumer prices (CPI)", at, period=period)


def fed(at: datetime) -> None:
    put("fed-calendar", f"fomc:{at:%Y-%m-%d}", "Fed interest rate decision", at, kind="policy")


def tick(minutes: float = 0) -> int:
    with system_session() as session:
        return reminders.remind(session, NOW + timedelta(minutes=minutes))


def follow(account, topic: str, minutes: int = 60, **more) -> str:
    response = account.post("/markets/alerts/events", {"topic": topic, "minutes": minutes, **more})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def told(account) -> list[tuple[str, str]]:
    items = account.get("/markets/notifications").json()["items"]
    return [(i["title"], i["body"]) for i in reversed(items)]


@pytest.fixture
def account(make_account):
    return make_account("pro")


def test_a_reminder_comes_once_at_its_time(account, make_account):
    other = make_account("pro")
    at = NOW + timedelta(hours=3)
    cpi(at)
    follow(account, "us-cpi", 60, timezone="Europe/Warsaw", note="Check the curve.")
    assert tick() == 0 and tick(119) == 0
    assert tick(120) == 1
    assert tick(120.5) == 0 and tick(179) == 0 and tick(181) == 0
    local = at.astimezone(reminders.ZoneInfo("Europe/Warsaw"))
    when = f"{local:%A} {local.day} {local:%B}, {local:%H:%M} (Europe/Warsaw)"
    assert told(account) == [("In 1 hour: U.S. consumer prices (CPI)", f"{when}. May 2031. Check the curve.")]
    assert told(other) == []
    (rule,) = account.get("/markets/alerts").json()["items"]
    assert (rule["kind"], rule["threshold"], rule["topic"]["name"]) == ("event", 60, "U.S. consumer prices (CPI)")
    assert rule["last_triggered_at"] is not None


def test_an_event_that_moves_is_told_again(account):
    cpi(NOW + timedelta(minutes=50))
    follow(account, "us-cpi", 60)
    assert tick() == 1
    cpi(NOW + timedelta(minutes=58))
    assert tick(1) == 1 and tick(2) == 0
    cpi(NOW + timedelta(days=2))  # beyond the notice: told when it comes near
    assert tick(3) == 0
    assert tick(2 * 1440 - 60) == 1
    assert [title for title, _ in told(account)] == [
        "In 50 minutes: U.S. consumer prices (CPI)",
        "New time, in 57 minutes: U.S. consumer prices (CPI)",
        "New time, in 1 hour: U.S. consumer prices (CPI)",
    ]


def test_another_notice_tells_again(account):
    cpi(NOW + timedelta(minutes=100))
    rule = follow(account, "us-cpi", 120)
    assert tick() == 1 and tick(45) == 0
    assert account.patch(f"/markets/alerts/{rule}", json={"threshold": 60}).status_code == 200
    assert tick(46) == 1 and tick(47) == 0


def test_the_wider_of_two_rules_tells_and_one_moment_is_one_message(account):
    at = NOW + timedelta(minutes=30)
    cpi(at)
    put("bls-calendar", "us-jobs:May 2031", "U.S. jobs report", at, period="May 2031")
    put("bls-calendar", "us-ppi:May 2031", "U.S. producer prices (PPI)", at, major=False)
    fed(NOW + timedelta(minutes=45))
    put("ecb-calendar", "ecb:x", "ECB interest rate decision", NOW + timedelta(minutes=50), kind="policy", region="EA")
    follow(account, "us-cpi")
    follow(account, "major:US")
    assert tick() == 2
    (first, body), (second, _) = sorted(told(account))  # sent together, so they have no order of their own
    assert first == "In 30 minutes: U.S. consumer prices (CPI), and 1 more"
    assert body.endswith("(UTC): U.S. consumer prices (CPI), May 2031; U.S. jobs report, May 2031.")
    assert second == "In 45 minutes: Fed interest rate decision"
    follow(account, "major", 120)  # another notice is another reminder
    assert tick(1) == 3


def test_auctions_by_security(account):
    def auction(key: str, security: str, name: str, **meta) -> None:
        at = NOW + timedelta(hours=20)
        put("us-treasury-auctions", key, f"{name} auction", at, kind="auction", security=security, **meta)

    auction("A:1", "note-10y", "10-Year Note", offering=39e9, usual_time=True)
    auction("B:1", "note-3y", "3-Year Note", offering=None)
    follow(account, "note-10y", 1440)
    assert tick() == 1
    ((title, body),) = told(account)
    assert title == "In 20 hours: 10-Year Note auction"
    assert ", about " in body and body.endswith("39.00B USD.")


def test_paused_and_deleted_reminders_stay_silent(account):
    cpi(NOW + timedelta(minutes=30))
    rule = follow(account, "us-cpi")
    assert account.patch(f"/markets/alerts/{rule}", {"active": False}).status_code == 200
    assert tick() == 0
    account.patch(f"/markets/alerts/{rule}", {"active": True})
    assert tick(1) == 1
    assert account.patch(f"/markets/alerts/{rule}", {"threshold": 1}).status_code == 422
    assert account.delete(f"/markets/alerts/{rule}").status_code == 204
    cpi(NOW + timedelta(minutes=40))
    assert tick(2) == 0


def test_topics_and_what_cannot_be_followed(account, make_account):
    cpi(NOW - timedelta(days=30), "April 2031")
    fed(NOW + timedelta(days=5))
    put(
        "fed-calendar",
        "fed-chair:x",
        "Fed Chair: Economic Outlook",
        NOW + timedelta(days=2),
        kind="policy",
        major=False,
    )
    found = {t["key"]: t for t in account.get("/markets/calendar/topics").json()["items"]}
    assert found["us-cpi"]["next"] is None  # no date yet, still to be followed
    assert found["fed-chair"]["name"] == "Appearance of the Fed Chair"
    assert found["major"]["next"] == found["major:US"]["next"] == found["fomc"]["next"]
    assert found["major:EA"]["next"] is None
    agenda = account.get("/markets/calendar?days_back=0&days_ahead=30&kind=policy").json()["items"]
    assert [i["topic"] for i in agenda] == ["fed-chair", "fomc"]

    def status(who=account, **body) -> int:
        return who.post("/markets/alerts/events", {"topic": "fomc", "minutes": 60} | body).status_code

    assert status(topic="moon") == 422
    assert status(minutes=4) == 422 and status(minutes=7 * 1440 + 1) == 422
    assert status(timezone="Mars/Olympus") == 422 and status(timezone="../../etc/passwd") == 422
    assert status(timezone="Europe") == 422
    assert status() == 201 and status() == 409 and status(minutes=15) == 201
    assert status(make_account("community")) == 403


@pytest.mark.parametrize(
    ("minutes", "text"),
    [(0.2, "in 1 minute"), (15, "in 15 minutes"), (59.5, "in 1 hour"), (1440, "in 24 hours"), (4320, "in 3 days")],
)
def test_waiting_time_in_words(minutes, text):
    assert reminders._wait(timedelta(minutes=minutes)) == text
