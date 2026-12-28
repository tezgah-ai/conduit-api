"""Seri takibi. Seri, yazıyla belirtilir; takip yazara ve seri anahtarına bağlanır.

Makaleyi okumak zamanı gelen taslakları yayımlar: yayın zamanı takipten önce olan makale yeni takipçiye
bildirilmez, takibi bırakmadan önce olanın bildirimi kaybolmaz.
"""
from sqlalchemy.orm import Session

from conduit.core.errors import ApiError
from conduit.models.user import User
from conduit.repositories import blocks, series_follows, users
from conduit.services import articles


def _series_of(session: Session, slug: str) -> tuple[int, str]:
    """`slug` makalesinin serisi: `(author_id, series_key)`. Makale yayımlanmış ve bir seride değilse 404."""
    article = articles.get_published(session, slug)
    if article.series_key is None:
        raise ApiError(404, {"series": ["not found"]})
    return article.author_id, article.series_key


def is_following(session: Session, user: User, slug: str) -> bool:
    author_id, key = _series_of(session, slug)
    return series_follows.is_following(session, user.id, author_id, key)


def follow(session: Session, follower: User, slug: str) -> bool:
    """Takip durumunu döner. Tekrarlanabilir; kendi serisini takip kaydedilmez.

    Yazar ya da takipçi ötekini engelliyorsa 403.
    """
    author_id, key = _series_of(session, slug)
    if follower.id == author_id:
        return False
    # Kilit engel kontrolünden önce alınır: aynı anda gelen engelleme takip kaydını kaçırmaz.
    users.lock_pair(session, follower.id, author_id)
    if blocks.exists_between(session, follower.id, author_id):
        raise ApiError(403, {"series": ["blocked"]})
    series_follows.add(session, follower.id, author_id, key)
    series_follows.save(session)
    return True


def unfollow(session: Session, follower: User, slug: str) -> None:
    """Tekrarlanabilir; takip yoksa bir şey değişmez. Eski bildirimler kalır."""
    author_id, key = _series_of(session, slug)
    series_follows.remove(session, follower.id, author_id, key)
    series_follows.save(session)
