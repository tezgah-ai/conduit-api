from dataclasses import asdict
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Header, Query, Response, status
from sqlalchemy.orm import Session

from conduit.api.formats import author_profile, timestamp
from conduit.api.reading_lists import list_summary
from conduit.core.clock import get_now
from conduit.core.database import get_session
from conduit.core.retry import RetryOnDeletedRoute
from conduit.models.article import KEPT_FOR, Article
from conduit.models.article_highlight import ArticleHighlight
from conduit.models.article_version import ArticleVersion
from conduit.models.user import User
from conduit.services import (
    article_highlights,
    article_notes,
    articles,
    favorites,
    follow_groups,
    follows,
    list_share_links,
    read_later,
    reading_lists,
    reading_progress,
    reads,
    series_follows,
    users,
)

router = APIRouter(route_class=RetryOnDeletedRoute)


def _article_summary(
    article: Article,
    following: bool = False,
    favorited: bool = False,
    favorites_count: int = 0,
    pinned: bool = False,
    saved: bool = False,
    progress: int = 0,
) -> dict[str, Any]:
    """Makalenin `body` dışındaki alanları (listedeki biçim)."""
    return {
        "slug": article.slug,
        "title": article.title,
        "description": article.description,
        "tagList": article.tag_list,
        "series": article.series,
        "contentWarning": article.content_warning,
        "draft": article.draft,
        "commentsClosed": article.comments_closed,
        "publishAt": None if article.publish_at is None else timestamp(article.publish_at),
        "createdAt": timestamp(article.created_at),
        "updatedAt": timestamp(article.updated_at),
        "favorited": favorited,
        "favoritesCount": favorites_count,
        "pinned": pinned,
        "readLater": saved,
        "readingProgress": progress,
        "author": author_profile(article.author, following),
    }


def _article_response(session: Session, article: Article, viewer: User | None) -> dict[str, dict[str, Any]]:
    """Tek makale cevabı; `viewer` isteği yapan kullanıcıdır, oturum yoksa `None`."""
    summary = _article_summary(
        article,
        following=follows.is_following(session, viewer, article.author),
        favorited=article.id in favorites.favorited_ids(session, viewer, [article.id]),
        favorites_count=favorites.counts(session, [article.id]).get(article.id, 0),
        pinned=article.id in articles.pinned_ids(session, [article.id]),
        saved=article.id in read_later.saved_ids(session, viewer, [article.id]),
        progress=reading_progress.progress_by_article(session, viewer, [article.id]).get(article.id, 0),
    )
    # `id` yalnızca tek makale cevabındadır; yayımlama ve başlık değişikliğinde sabit kalır.
    return {"article": {"id": article.id, **summary, "body": article.body, "sources": article.sources}}


# Oturum istemez; geçerli token `author.following` ve `favorited` değerlerini ve `hideMuted` süzgecini belirler.
@router.get("/articles")
def list_articles(
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    tag: str | None = None,
    author: str | None = None,
    favorited: str | None = None,
    q: str | None = None,
    # Yalnızca `favorites` değeri sırayı değiştirir; diğer değerler yok sayılır.
    sort: str | None = None,
    # Yalnızca `week`, `month`, `year` değerleri süzer; diğer değerler yok sayılır.
    period: str | None = None,
    # Yalnızca `author` ile birlikte geçerli bir yıl süzer; diğer değerler yok sayılır.
    year: str | None = None,
    # Metin olarak alınır: hatalı değer `{"errors": ...}` biçiminde 422 döner.
    limit: str | None = None,
    offset: str | None = None,
    # Yalnızca `true` değeri, `author` ile birlikte sırayı değiştirir.
    pinned_first: Annotated[str | None, Query(alias="pinnedFirst")] = None,
    # Yalnızca `true` değeri, geçerli token ile susturulan etiketleri ve sessize alınan yazarları çıkarır.
    hide_muted: Annotated[str | None, Query(alias="hideMuted")] = None,
) -> dict[str, Any]:
    viewer = users.identify(session, authorization)
    found, total = articles.search(
        session, tag, author, favorited, sort, limit, offset, q, pinned_first, viewer, hide_muted, period, year
    )
    return _article_list_response(session, found, total, viewer)


# `/articles/{slug}`den önce tanımlanır; yoksa `drafts` slug sayılır.
@router.get("/articles/drafts")
def list_drafts(
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    limit: str | None = None,
    offset: str | None = None,
) -> dict[str, Any]:
    # Kimlik kontrolü parametre doğrulamasından önce yapılır.
    user = users.authenticate(session, authorization)
    found, total = articles.drafts(session, user, limit, offset)
    return _article_list_response(session, found, total, user)


# `/articles/{slug}`den önce tanımlanır; yoksa `feed` slug sayılır.
@router.get("/articles/feed")
def feed_articles(
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    limit: str | None = None,
    offset: str | None = None,
) -> dict[str, Any]:
    # Kimlik kontrolü parametre doğrulamasından önce yapılır.
    user = users.authenticate(session, authorization)
    found, total = articles.feed(session, user, limit, offset)
    return _article_list_response(session, found, total, user)


@router.get("/user/read-later")
def list_read_later(
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    limit: str | None = None,
    offset: str | None = None,
) -> dict[str, Any]:
    # Kimlik kontrolü parametre doğrulamasından önce yapılır.
    user = users.authenticate(session, authorization)
    found, total = articles.read_later(session, user, limit, offset)
    return _article_list_response(session, found, total, user)


# Yalnızca isteği yapanın notları.
@router.get("/user/notes")
def list_notes(
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    q: str | None = None,
    limit: str | None = None,
    offset: str | None = None,
) -> dict[str, Any]:
    # Kimlik kontrolü parametre doğrulamasından önce yapılır.
    user = users.authenticate(session, authorization)
    found, total = article_notes.find_own(session, user, q, limit, offset)
    notes = [
        {
            "body": row.body,
            "updatedAt": timestamp(row.updated_at),
            "article": {"slug": row.slug, "title": row.title, "author": {"username": row.username}},
        }
        for row in found
    ]
    return {"notes": notes, "notesCount": total}


# Yalnızca isteği yapanın sakladığı cümleler.
@router.get("/user/sentences")
def list_sentences(
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    q: str | None = None,
    limit: str | None = None,
    offset: str | None = None,
) -> dict[str, Any]:
    # Kimlik kontrolü parametre doğrulamasından önce yapılır.
    user = users.authenticate(session, authorization)
    found, total = article_highlights.find_page(session, user, q, limit, offset)
    sentences = [
        {
            "text": row.text,
            "savedAt": timestamp(row.created_at),
            "article": {"slug": row.slug, "title": row.title, "author": {"username": row.username}},
        }
        for row in found
    ]
    return {"sentences": sentences, "sentencesCount": total}


@router.get("/user/lists/{list_id}/articles")
def list_reading_list_articles(
    list_id: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    limit: str | None = None,
    offset: str | None = None,
) -> dict[str, Any]:
    # Sıra: kimlik, liste sahipliği, parametreler.
    user = users.authenticate(session, authorization)
    found, page, total = reading_lists.find_articles(session, user, list_id, limit, offset)
    return {"list": list_summary(found), **_article_list_response(session, page, total, user)}


@router.get("/user/groups/{group_id}/articles")
def list_follow_group_articles(
    group_id: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    limit: str | None = None,
    offset: str | None = None,
) -> dict[str, Any]:
    # Sıra: kimlik, grup sahipliği, parametreler.
    user = users.authenticate(session, authorization)
    found, page, total = follow_groups.find_articles(session, user, group_id, limit, offset)
    return {"group": asdict(found), **_article_list_response(session, page, total, user)}


# Oturum istemez; `Authorization` header'ı okunmaz. Makaleler oturumsuz makale listesi biçimindedir.
@router.get("/shared-lists/{token}")
def read_shared_list(
    token: str,
    response: Response,
    session: Annotated[Session, Depends(get_session)],
    limit: str | None = None,
    offset: str | None = None,
) -> dict[str, Any]:
    found, page, total = list_share_links.find_shared(session, token, limit, offset)
    # İptal edilebilen link: cevap dizine eklenmez ve saklanmaz.
    response.headers["X-Robots-Tag"] = "noindex"
    response.headers["Cache-Control"] = "no-store"
    return {
        "list": {"name": found.name, "owner": {"username": found.username, "image": found.image}},
        **_article_list_response(session, page, total, None),
    }


# Yalnızca isteği yapanın seri adları; sayfalanmaz.
@router.get("/user/series")
def list_series_names(
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, list[str]]:
    user = users.authenticate(session, authorization)
    return {"series": articles.series_names(session, user)}


# Yalnızca isteği yapanın yayımlanmış yazıları; sayfalanmaz.
@router.get("/user/article-stats")
def list_article_stats(
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, Any]:
    user = users.authenticate(session, authorization)
    found = [
        {
            "slug": row.slug,
            "title": row.title,
            "readCount": row.read_count,
            "favoritesCount": row.favorites_count,
            "commentsCount": row.comments_count,
            "seriesFollowersCount": row.series_followers_count,
        }
        for row in articles.stats(session, user)
    ]
    return {"articles": found, "articlesCount": len(found)}


def _deleted_article(article: Article) -> dict[str, Any]:
    return {
        "slug": article.slug,
        "title": article.title,
        "draft": article.draft,
        "deletedAt": timestamp(article.deleted_at),
        "purgeAt": timestamp(article.deleted_at + KEPT_FOR),
    }


# Sayfalanmaz: silinen yazıların hepsi döner.
@router.get("/user/deleted-articles")
def list_deleted_articles(
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, Any]:
    user = users.authenticate(session, authorization)
    found = articles.deleted(session, user)
    return {"articles": [_deleted_article(article) for article in found], "articlesCount": len(found)}


@router.post("/user/deleted-articles/{slug}/restore")
def restore_article(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, dict[str, Any]]:
    user = users.authenticate(session, authorization)
    return _article_response(session, articles.restore(session, user, slug), user)


@router.delete("/user/deleted-articles/{slug}", status_code=status.HTTP_204_NO_CONTENT)
def purge_article(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> Response:
    user = users.authenticate(session, authorization)
    articles.purge(session, user, slug)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _article_list_response(session: Session, found: list[Article], total: int, viewer: User | None) -> dict[str, Any]:
    """Makale listesi cevabı; `viewer` isteği yapan kullanıcıdır, oturum yoksa `None`."""
    # Takip, favori sayısı, favori durumu, sabitlenme, okuma listesi ve ilerleme: her biri bütün liste için tek sorgu.
    followed = follows.following_ids(session, viewer, (article.author_id for article in found))
    ids = [article.id for article in found]
    counts = favorites.counts(session, ids)
    marked = favorites.favorited_ids(session, viewer, ids)
    pinned = articles.pinned_ids(session, ids)
    saved = read_later.saved_ids(session, viewer, ids)
    progress = reading_progress.progress_by_article(session, viewer, ids)
    summaries = [
        _article_summary(
            article,
            following=article.author_id in followed,
            favorited=article.id in marked,
            favorites_count=counts.get(article.id, 0),
            pinned=article.id in pinned,
            saved=article.id in saved,
            progress=progress.get(article.id, 0),
        )
        for article in found
    ]
    return {"articles": summaries, "articlesCount": total}


@router.post("/articles", status_code=status.HTTP_201_CREATED)
def create_article(
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    body: Annotated[Any, Body()] = None,
) -> dict[str, dict[str, Any]]:
    # Kimlik kontrolü alan doğrulamasından önce yapılır.
    user = users.authenticate(session, authorization)
    return _article_response(session, articles.create(session, user, body), user)


# Oturum istemez; geçerli token yalnızca `author.following` ve `favorited` değerlerini belirler.
@router.get("/articles/{slug}")
def read_article(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, dict[str, Any]]:
    viewer = users.identify(session, authorization)
    return _article_response(session, articles.get(session, slug, viewer), viewer)


@router.post("/articles/{slug}/reads", status_code=status.HTTP_204_NO_CONTENT)
def record_read(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    body: Annotated[Any, Body()] = None,
    # `None` yalnızca imza içindir: değeri dependency verir.
    now: Annotated[datetime, Depends(get_now)] = None,
) -> Response:
    # Sıra: yayımlanmış makale, kimlik, `readerId`. Oturum istemez; geçersiz token yok sayılır.
    article = articles.get_published(session, slug)
    reads.record(session, article, users.identify(session, authorization), body, now)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# Oturum istemez; geçerli token sahibinin kendi makaleleri önerilmez.
@router.get("/articles/{slug}/next")
def read_next_article(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    previous: str | None = None,
) -> dict[str, dict[str, Any] | None]:
    viewer = users.identify(session, authorization)
    found = articles.get_next(session, slug, previous, viewer)
    if found is None:
        return {"article": None}
    # Liste öğesi biçiminde, `body` olmadan.
    return {"article": _article_list_response(session, [found], 1, viewer)["articles"][0]}


# Oturum istemez; geçersiz token yok sayılır. `/articles/` altında değildir: `random` slug'lı makaleyle çakışmaz.
@router.get("/random-article")
def read_random_article(
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, dict[str, Any] | None]:
    viewer = users.identify(session, authorization)
    found = articles.get_random(session, viewer)
    if found is None:
        return {"article": None}
    # Liste öğesi biçiminde, `body` olmadan.
    return {"article": _article_list_response(session, [found], 1, viewer)["articles"][0]}


# Oturum istemez; geçersiz token yok sayılır. `/articles/` altında değildir: slug'lı makaleyle çakışmaz.
@router.get("/discussed-articles")
def list_discussed_articles(
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, list[dict[str, Any]]]:
    viewer = users.identify(session, authorization)
    found = articles.discussed(session, viewer)
    # Liste öğesi biçiminde, `body` olmadan.
    listed = _article_list_response(session, [article for article, _ in found], len(found), viewer)["articles"]
    return {"articles": [{**item, "commentsCount": count} for item, (_, count) in zip(listed, found)]}


# Oturum istemez.
@router.get("/articles/{slug}/series")
def read_series(slug: str, session: Annotated[Session, Depends(get_session)]) -> dict[str, dict[str, Any] | None]:
    found = articles.series_of(session, slug)
    if found is None:
        return {"series": None}
    name, parts = found
    return {"series": {"name": name, "articles": [{"slug": part, "title": title} for part, title in parts]}}


def _series_follow_response(following: bool) -> dict[str, dict[str, bool]]:
    return {"series": {"following": following}}


# Sıra: kimlik, yayımlanmış makale, seri.
@router.get("/articles/{slug}/series/follow")
def read_series_follow(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, dict[str, bool]]:
    user = users.authenticate(session, authorization)
    return _series_follow_response(series_follows.is_following(session, user, slug))


@router.post("/articles/{slug}/series/follow")
def follow_series(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, dict[str, bool]]:
    user = users.authenticate(session, authorization)
    return _series_follow_response(series_follows.follow(session, user, slug))


@router.delete("/articles/{slug}/series/follow")
def unfollow_series(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, dict[str, bool]]:
    user = users.authenticate(session, authorization)
    series_follows.unfollow(session, user, slug)
    return _series_follow_response(False)


@router.get("/articles/{slug}/reads")
def count_reads(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, int]:
    # Sıra: kimlik, yayımlanmış makale, yazarlık.
    user = users.authenticate(session, authorization)
    article = articles.get_published(session, slug)
    articles.require_author(user, article)
    return {"readCount": reads.count(session, article)}


@router.put("/articles/{slug}/progress", status_code=status.HTTP_204_NO_CONTENT)
def record_progress(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    body: Annotated[Any, Body()] = None,
) -> Response:
    # Sıra: kimlik, yayımlanmış makale, `progress`.
    user = users.authenticate(session, authorization)
    reading_progress.record(session, user, articles.get_published(session, slug), body)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _note_response(text: str | None) -> dict[str, dict[str, str] | None]:
    return {"note": None if text is None else {"body": text}}


# Not adreslerinde sıra: kimlik, yayımlanmış makale, metin. Not yalnızca sahibine döner.
@router.get("/articles/{slug}/note")
def get_note(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, dict[str, str] | None]:
    user = users.authenticate(session, authorization)
    return _note_response(article_notes.get(session, user, articles.get_published(session, slug)))


@router.put("/articles/{slug}/note")
def save_note(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    body: Annotated[Any, Body()] = None,
) -> dict[str, dict[str, str] | None]:
    user = users.authenticate(session, authorization)
    article = articles.get_published(session, slug)
    return _note_response(article_notes.save(session, user, article, body))


@router.delete("/articles/{slug}/note", status_code=status.HTTP_204_NO_CONTENT)
def delete_note(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> Response:
    user = users.authenticate(session, authorization)
    article_notes.delete(session, user, articles.get_published(session, slug))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _highlight(highlight: ArticleHighlight) -> dict[str, Any]:
    return {"id": highlight.id, "text": highlight.text, "occurrence": highlight.occurrence}


# Saklanan cümle adreslerinde sıra: kimlik, yayımlanmış makale, alanlar. Cümleler yalnızca sahibine döner.
@router.get("/articles/{slug}/highlights")
def list_highlights(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, list[dict[str, Any]]]:
    user = users.authenticate(session, authorization)
    found = article_highlights.find_own(session, user, articles.get_published(session, slug))
    return {"highlights": [_highlight(highlight) for highlight in found]}


@router.post("/articles/{slug}/highlights", status_code=status.HTTP_201_CREATED)
def save_highlight(
    slug: str,
    response: Response,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    body: Annotated[Any, Body()] = None,
) -> dict[str, dict[str, Any]]:
    user = users.authenticate(session, authorization)
    article = articles.get_published(session, slug)
    highlight, created = article_highlights.save(session, user, article, body)
    # Zaten saklanmış cümle yeni kayıt değildir.
    if not created:
        response.status_code = status.HTTP_200_OK
    return {"highlight": _highlight(highlight)}


@router.delete("/articles/{slug}/highlights/{highlight_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_highlight(
    slug: str,
    highlight_id: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> Response:
    user = users.authenticate(session, authorization)
    article_highlights.delete(session, user, articles.get_published(session, slug), highlight_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put("/articles/{slug}")
def update_article(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    body: Annotated[Any, Body()] = None,
) -> dict[str, dict[str, Any]]:
    # Sıra: kimlik, varlık, yazarlık, alanlar.
    user = users.authenticate(session, authorization)
    article = articles.get_own(session, user, slug)
    return _article_response(session, articles.update(session, article, body), user)


def _version_item(version: ArticleVersion) -> dict[str, Any]:
    return {"id": version.id, "savedAt": timestamp(version.saved_at), "title": version.title}


# Sürüm adreslerinde sıra: kimlik, varlık, yazarlık, sürüm. Liste sayfalanmaz.
@router.get("/articles/{slug}/versions")
def list_versions(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, Any]:
    user = users.authenticate(session, authorization)
    found = articles.versions(session, articles.get_own(session, user, slug))
    return {"versions": [_version_item(version) for version in found], "versionsCount": len(found)}


@router.get("/articles/{slug}/versions/{version_id}")
def read_version(
    slug: str,
    version_id: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, dict[str, Any]]:
    user = users.authenticate(session, authorization)
    version = articles.version(session, articles.get_own(session, user, slug), version_id)
    content = {"description": version.description, "body": version.body, "tagList": version.tag_list}
    return {"version": {**_version_item(version), **content}}


@router.post("/articles/{slug}/versions/{version_id}/restore")
def restore_article_version(
    slug: str,
    version_id: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, dict[str, Any]]:
    user = users.authenticate(session, authorization)
    article = articles.get_own(session, user, slug)
    return _article_response(session, articles.restore_version(session, article, version_id), user)


@router.post("/articles/{slug}/favorite")
def favorite_article(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, dict[str, Any]]:
    # Sıra: kimlik, varlık.
    user = users.authenticate(session, authorization)
    article = articles.get_published(session, slug)
    favorites.favorite(session, user, article)
    return _article_response(session, article, user)


@router.delete("/articles/{slug}/favorite")
def unfavorite_article(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, dict[str, Any]]:
    user = users.authenticate(session, authorization)
    article = articles.get_published(session, slug)
    favorites.unfavorite(session, user, article)
    return _article_response(session, article, user)


def _set_comments_closed(
    session: Session, authorization: str | None, slug: str, closed: bool
) -> dict[str, dict[str, Any]]:
    # Sıra: kimlik, yayımlanmış makale, yazarlık.
    user = users.authenticate(session, authorization)
    article = articles.get_published(session, slug)
    articles.set_comments_closed(session, user, article, closed)
    return _article_response(session, article, user)


@router.post("/articles/{slug}/comment-lock")
def close_comments(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, dict[str, Any]]:
    return _set_comments_closed(session, authorization, slug, True)


@router.delete("/articles/{slug}/comment-lock")
def open_comments(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, dict[str, Any]]:
    return _set_comments_closed(session, authorization, slug, False)


def _set_pinned(session: Session, authorization: str | None, slug: str, pinned: bool) -> dict[str, dict[str, Any]]:
    # Sıra: kimlik, yayımlanmış makale, yazarlık.
    user = users.authenticate(session, authorization)
    article = articles.get_published(session, slug)
    change = articles.pin if pinned else articles.unpin
    change(session, user, article)
    return _article_response(session, article, user)


@router.post("/articles/{slug}/pin")
def pin_article(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, dict[str, Any]]:
    return _set_pinned(session, authorization, slug, True)


@router.delete("/articles/{slug}/pin")
def unpin_article(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, dict[str, Any]]:
    return _set_pinned(session, authorization, slug, False)


@router.post("/articles/{slug}/read-later")
def save_for_later(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, dict[str, Any]]:
    # Sıra: kimlik, yayımlanmış makale.
    user = users.authenticate(session, authorization)
    article = articles.get_published(session, slug)
    read_later.save(session, user, article)
    return _article_response(session, article, user)


@router.delete("/articles/{slug}/read-later")
def remove_from_read_later(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, dict[str, Any]]:
    user = users.authenticate(session, authorization)
    article = articles.get_published(session, slug)
    read_later.remove(session, user, article)
    return _article_response(session, article, user)


@router.delete("/articles/{slug}", status_code=status.HTTP_204_NO_CONTENT)
def delete_article(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> Response:
    user = users.authenticate(session, authorization)
    articles.delete(session, articles.get_own(session, user, slug))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
