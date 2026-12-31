from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Header, Response, status
from sqlalchemy.orm import Session

from conduit.api.formats import timestamp
from conduit.core.database import get_session
from conduit.core.retry import RetryOnDeletedRoute
from conduit.services import article_reminders, articles, users

router = APIRouter(route_class=RetryOnDeletedRoute)


def reminder(remind_at: datetime, slug: str, title: str) -> dict[str, Any]:
    return {"remindAt": timestamp(remind_at), "article": {"slug": slug, "title": title}}


@router.get("/user/reminders")
def list_reminders(
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    # Metin olarak alınır: hatalı değer `{"errors": ...}` biçiminde 422 döner.
    limit: str | None = None,
    offset: str | None = None,
) -> dict[str, Any]:
    # Kimlik kontrolü parametre doğrulamasından önce yapılır.
    user = users.authenticate(session, authorization)
    found, total = article_reminders.page(session, user, limit, offset)
    return {"reminders": [reminder(*row) for row in found], "remindersCount": total}


@router.get("/articles/{slug}/reminder")
def get_reminder(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, Any]:
    user = users.authenticate(session, authorization)
    article = articles.get_published(session, slug)
    remind_at = article_reminders.get(session, user, article)
    return {"reminder": None if remind_at is None else reminder(remind_at, article.slug, article.title)}


@router.put("/articles/{slug}/reminder")
def set_reminder(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    body: Annotated[Any, Body()] = None,
) -> dict[str, Any]:
    # Sıra: kimlik, yayımlanmış makale, gövde.
    user = users.authenticate(session, authorization)
    article = articles.get_published(session, slug)
    # Kayıttan önce okunur: commit sonrası nesne yeniden okunmaz.
    current_slug, title = article.slug, article.title
    remind_at = article_reminders.save(session, user, article, body)
    return {"reminder": reminder(remind_at, current_slug, title)}


@router.delete("/articles/{slug}/reminder", status_code=status.HTTP_204_NO_CONTENT)
def delete_reminder(
    slug: str,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> Response:
    user = users.authenticate(session, authorization)
    article_reminders.remove(session, user, articles.get_published(session, slug))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
