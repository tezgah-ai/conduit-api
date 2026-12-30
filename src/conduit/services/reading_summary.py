"""Haftalık okuma özeti: hafta Türkiye saatiyle Pazartesi 00:00'da başlar."""
from collections import Counter
from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from sqlalchemy.orm import Session

from conduit.models.user import User
from conduit.repositories import reading_history
from conduit.repositories.articles import TURKEY_OFFSET

WEEK_COUNT = 8
TOP_COUNT = 3


def weekly(session: Session, user: User, now: datetime) -> list[dict[str, Any]]:
    """`now`ın haftası başta olmak üzere son sekiz haftanın özeti."""
    turkey = timezone(TURKEY_OFFSET)
    today = now.astimezone(turkey).date()
    current = today - timedelta(days=today.weekday())
    starts = [current - timedelta(weeks=ago) for ago in range(WEEK_COUNT)]
    reads: dict[date, int] = dict.fromkeys(starts, 0)
    tags: dict[date, Counter[str]] = {start: Counter() for start in starts}
    authors: dict[date, Counter[str]] = {start: Counter() for start in starts}

    since = datetime.combine(starts[-1], time(), turkey)
    for read_at, tag_list, username in reading_history.find_since(session, user.id, since):
        day = read_at.astimezone(turkey).date()
        start = day - timedelta(days=day.weekday())
        # `now`dan sonraki bir haftaya düşen kayıt özette yer almaz.
        if start not in reads:
            continue
        reads[start] += 1
        tags[start].update(tag_list)
        authors[start][username] += 1

    return [
        {
            "start": start.isoformat(),
            "end": (start + timedelta(days=6)).isoformat(),
            "articlesCount": reads[start],
            "tags": [{"name": name, "count": count} for name, count in _top(tags[start])],
            "authors": [{"username": name, "count": count} for name, count in _top(authors[start])],
        }
        for start in starts
    ]


def _top(counts: Counter[str]) -> list[tuple[str, int]]:
    """Sayısı en büyük üç ad; eşitlikte ad artan."""
    return sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:TOP_COUNT]
