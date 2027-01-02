"""What a reminder or a question about the calendar can name: one release, one decision, the auctions of one security,
or every major event."""

from datetime import timedelta
from typing import Any

from sqlalchemy.orm import Session

from core.types import Scope, utcnow
from modules.datalab import access

BROAD = {
    "major": "Any major event",
    "major:US": "Any major U.S. event",
    "major:EA": "Any major euro area event",
}
# Topics whose events have titles of their own.
NAMES = {"fed-chair": "Appearance of the Fed Chair", "cmb": "Cash management bill auction"}
# The rarest event, the 30-year TIPS auction, comes twice a year and is announced a week ahead.
SEEN_DAYS = 400


def follows(topic: str, *, event_topic: str | None, major: bool, region: str | None) -> bool:
    if topic in BROAD:
        return major and topic in ("major", f"major:{region}")
    return topic == event_topic


def topics(session: Session, scope: Scope) -> list[dict[str, Any]]:
    """Every topic with its next event, the soonest first. One without a date yet has ``next`` empty."""
    now = utcnow()
    span = timedelta(days=SEEN_DAYS)
    found: dict[str, dict[str, Any]] = {}
    broad = {key: {"key": key, "name": name, "kind": None, "region": None} for key, name in BROAD.items()}
    for row in broad.values():
        row |= {"major": True, "next": None}
    for event in access.event_topics(session, scope, start=now - span, end=now + span):
        ahead = event.at if event.at > now else None
        row = found.setdefault(event.topic, {"key": event.topic, "next": None})
        # Oldest first, so the name and the kind are those of the latest event.
        row |= {
            "name": NAMES.get(event.topic, event.title),
            "kind": event.kind,
            "region": event.region,
            "major": event.major,
            "next": row["next"] or ahead,
        }
        for key, wide in broad.items():
            if follows(key, event_topic=event.topic, major=event.major, region=event.region):
                wide["next"] = wide["next"] or ahead
    listed = sorted(found.values(), key=lambda row: (row["next"] is None, row["next"] or now, row["name"]))
    return [*broad.values(), *listed]
