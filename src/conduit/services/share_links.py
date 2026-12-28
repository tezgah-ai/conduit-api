import secrets

from sqlalchemy.orm import Session

from conduit.core.errors import ApiError
from conduit.models.article import Article
from conduit.repositories import share_links

# 192 bit rastgelelik; URL'de 32 karakter olur.
TOKEN_BYTES = 24


def get_token(session: Session, article: Article) -> str | None:
    return share_links.get_token(session, article.id)


def create(session: Session, article: Article) -> str:
    """Taslağın linkinin token'ı; link varsa aynısı döner. Yayımlanmış makalede 422."""
    if not article.draft:
        raise ApiError(422, {"draft": ["is invalid"]})
    # Commit nesneyi eskitir; `id` döngüden önce okunur.
    article_id = article.id
    while True:
        token = share_links.add(session, article_id, secrets.token_urlsafe(TOKEN_BYTES))
        if token is not None:
            return token


def revoke(session: Session, article: Article) -> None:
    """Tekrarlanabilir."""
    share_links.remove(session, article.id)


def get_shared(session: Session, token: str) -> Article:
    """Linki `token` olan makale, taslak olsa da; link ya da makale yoksa 404."""
    # NUL karakteri veritabanına sorulamaz; böyle bir token zaten yoktur.
    article = None if "\x00" in token else share_links.find_article(session, token)
    if article is None:
        raise ApiError(404, {"shareLink": ["not found"]})
    return article
