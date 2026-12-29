"""Yazar ve etiket RSS 2.0 adresleri."""
import html
import re
import xml.etree.ElementTree as ET
from datetime import UTC
from email.utils import format_datetime
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

# `tag` convertor'ını kaydeder; bu modül `tags`'ten önce import edilebilir.
import conduit.api.tags  # noqa: F401
from conduit.core.config import web_url
from conduit.core.database import get_session
from conduit.core.retry import RetryOnDeletedRoute
from conduit.models.article import Article
from conduit.services import articles, users

ITEM_LIMIT = "20"
DC_NAMESPACE = "http://purl.org/dc/elements/1.1/"
# XML 1.0'ın `Char` kümesi dışında kalan karakterler.
_FORBIDDEN = re.compile("[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")

ET.register_namespace("dc", DC_NAMESPACE)

router = APIRouter(route_class=RetryOnDeletedRoute)


def _clean(text: str) -> str:
    return _FORBIDDEN.sub("", text)


def _add(parent: ET.Element, name: str, text: str) -> ET.Element:
    element = ET.SubElement(parent, name)
    element.text = _clean(text)
    return element


def _page_url(page: str, name: str) -> str:
    return f"{web_url()}/{page}/{quote(name, safe='')}"


def _feed(title: str, link: str, description: str, found: list[Article]) -> Response:
    root = ET.Element("rss", version="2.0")
    channel = ET.SubElement(root, "channel")
    _add(channel, "title", title)
    _add(channel, "link", link)
    _add(channel, "description", description)
    for article in found:
        # Yazar ayrı sorguda okunur; arada hesabı silinen yazarın makalesi de silinmiştir.
        if article.author is None:
            continue
        item = ET.SubElement(channel, "item")
        _add(item, "title", article.title)
        _add(item, "link", _page_url("article", article.slug))
        # `slug` başlıkla değişir; kimlik makalenin id'sinden türer.
        _add(item, "guid", f"urn:conduit:article:{article.id}").set("isPermaLink", "false")
        _add(item, "pubDate", format_datetime(article.created_at.astimezone(UTC), usegmt=True))
        # RSS okuyucusu `description`ı HTML sayar; XML escape'i ayrıca yapılır.
        _add(item, "description", html.escape(article.description))
        _add(item, f"{{{DC_NAMESPACE}}}creator", article.author.username)
    body = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    # Ham `\r`yi XML okuyucusu `\n` yapar; karakter referansı olduğu gibi korunur.
    return Response(body.replace(b"\r", b"&#13;"), media_type="application/rss+xml; charset=utf-8")


# İki adres de oturum istemez; `Authorization` header'ı okunmaz.
# Kullanıcı adı da etiket gibi `/` ve satır sonu dahil her karakteri içerebilir.
@router.get("/rss/authors/{username:tag}")
def author_feed(username: str, session: Annotated[Session, Depends(get_session)]) -> Response:
    users.get_by_username(session, username)
    found, _ = articles.search(session, None, username, None, None, ITEM_LIMIT, None)
    return _feed(
        f"Conduit: {username}",
        _page_url("profile", username),
        f"{username} adlı yazarın son yazıları",
        found,
    )


@router.get("/rss/tags/{tag:tag}")
def tag_feed(tag: str, session: Annotated[Session, Depends(get_session)]) -> Response:
    found, _ = articles.search(session, tag, None, None, None, ITEM_LIMIT, None)
    return _feed(f"Conduit: {tag}", _page_url("tag", tag), f"{tag} etiketli son yazılar", found)
