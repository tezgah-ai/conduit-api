from sqlalchemy import Row, delete, func, insert, select
from sqlalchemy.orm import Session

from conduit.models.article import Article
from conduit.models.poll import Poll, PollOption, PollVote


def lock_article(session: Session, article_id: int) -> bool:
    """Makaleyi transaction sonuna kadar kilitler; silinmişse `False`.

    Aynı makalenin anketini yazan istekler (anket ve oy) sıraya girer; makalenin silinmesi de beklenir.
    Makaleye bağlanan başka kayıtların yazılmasını (`FOR KEY SHARE`) bekletmez.
    """
    query = select(Article.id).where(Article.id == article_id, Article.deleted_at.is_(None))
    return session.scalars(query.with_for_update(key_share=True)).one_or_none() is not None


def find(session: Session, article_id: int, viewer_id: int | None) -> list[Row[tuple[int, str, int, str, int, int]]]:
    """Anketin seçenek başına `(poll_id, question, option_id, text, votes, viewer_votes)` satırları, sırayla.

    Anket yoksa boş. Tek sorgudur: sayılar ile `viewer_id` kullanıcısının oyu aynı andan okunur.
    """
    query = (
        select(
            Poll.id,
            Poll.question,
            PollOption.id,
            PollOption.text,
            func.count(PollVote.user_id),
            func.count(PollVote.user_id).filter(PollVote.user_id == viewer_id),
        )
        .join(PollOption, PollOption.poll_id == Poll.id)
        .outerjoin(PollVote, PollVote.option_id == PollOption.id)
        .where(Poll.article_id == article_id)
        .group_by(Poll.id, PollOption.id)
        .order_by(PollOption.position)
    )
    return list(session.execute(query))


def has_votes(session: Session, article_id: int) -> bool:
    query = select(PollVote.user_id).join(Poll, Poll.id == PollVote.poll_id).where(Poll.article_id == article_id)
    return session.scalars(query.limit(1)).first() is not None


def add(session: Session, article_id: int, question: str, options: list[str]) -> None:
    """Commit etmez."""
    poll = Poll(article_id=article_id, question=question)
    session.add(poll)
    session.flush()
    rows = [{"poll_id": poll.id, "position": position, "text": text} for position, text in enumerate(options)]
    session.execute(insert(PollOption), rows)


def remove(session: Session, article_id: int) -> None:
    """Anketi seçenekleriyle siler; anket yoksa bir şey değişmez. Commit etmez."""
    session.execute(delete(Poll).where(Poll.article_id == article_id))


def add_vote(session: Session, poll_id: int, user_id: int, option_id: int) -> None:
    """Commit etmez."""
    session.execute(insert(PollVote).values(poll_id=poll_id, user_id=user_id, option_id=option_id))
