"""Yazar ve etiket RSS 2.0 ve JSON Feed 1.1 adresleri; takip listesinin OPML 2.0 çıktısı."""
import html
import re
import xml.etree.ElementTree as ET
from datetime import UTC
from email.utils import format_datetime
from typing import Annotated, NamedTuple
from urllib.parse import quote

from fastapi import APIRouter, Depends, Response
from fastapi.responses import JSONResponse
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
JSON_FEED_VERSION = "https://jsonfeed.org/version/1.1"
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


def _guid(article: Article) -> str:
    # `slug` başlıkla değişir; kimlik makalenin id'sinden türer.
    return f"urn:conduit:article:{article.id}"


def _summary(article: Article) -> str:
    """Öğenin açıklaması; içerik uyarısı varsa önünde uyarı yazar."""
    if article.content_warning is None:
        return article.description
    return f"İçerik uyarısı: {article.content_warning} — {article.description}"


class _Source(NamedTuple):
    """Bir yazarın ya da etiketin iki biçimde de aynı olan feed bilgileri."""

    title: str
    link: str
    description: str
    found: list[Article]


# Kullanıcı adı da etiket gibi `/` ve satır sonu dahil her karakteri içerebilir.
def _author_source(session: Session, username: str) -> _Source:
    users.get_by_username(session, username)
    found, _ = articles.search(session, None, username, None, None, ITEM_LIMIT, None)
    return _Source(
        f"Conduit: {username}",
        _page_url("profile", username),
        f"{username} adlı yazarın son yazıları",
        found,
    )


def _tag_source(session: Session, tag: str) -> _Source:
    found, _ = articles.search(session, tag, None, None, None, ITEM_LIMIT, None)
    return _Source(f"Conduit: {tag}", _page_url("tag", tag), f"{tag} etiketli son yazılar", found)


def _rss(source: _Source) -> Response:
    title, link, description, found = source
    root = ET.Element("rss", version="2.0")
    channel = ET.SubElement(root, "channel")
    _add(channel, "title", title)
    _add(channel, "link", link)
    # Öğe açıklaması gibi HTML sayılır; tırnaklar yazıldığı gibi kalır.
    _add(channel, "description", html.escape(description, quote=False))
    for article in found:
        # Yazar ayrı sorguda okunur; arada hesabı silinen yazarın makalesi de silinmiştir.
        if article.author is None:
            continue
        item = ET.SubElement(channel, "item")
        _add(item, "title", article.title)
        _add(item, "link", _page_url("article", article.slug))
        _add(item, "guid", _guid(article)).set("isPermaLink", "false")
        _add(item, "pubDate", format_datetime(article.created_at.astimezone(UTC), usegmt=True))
        # RSS okuyucusu `description`ı HTML sayar; XML escape'i ayrıca yapılır.
        _add(item, "description", html.escape(_summary(article)))
        _add(item, f"{{{DC_NAMESPACE}}}creator", article.author.username)
    body = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    # Ham `\r`yi XML okuyucusu `\n` yapar; karakter referansı olduğu gibi korunur.
    return Response(body.replace(b"\r", b"&#13;"), media_type="application/rss+xml; charset=utf-8")


def _json_feed(source: _Source, kind: str, name: str) -> Response:
    items = [
        {
            "id": _guid(article),
            "url": _page_url("article", article.slug),
            # Düz metin alanları yazıldığı gibi verilir; HTML escape edilmez.
            "title": article.title,
            "content_text": _summary(article),
            "date_published": article.created_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "authors": [{"name": article.author.username}],
        }
        for article in source.found
        # RSS'teki gibi: arada hesabı silinen yazarın makalesi atlanır.
        if article.author is not None
    ]
    feed = {
        "version": JSON_FEED_VERSION,
        # RSS `channel` değerleriyle aynı olmaları için aynı temizlikten geçer.
        "title": _clean(source.title),
        "home_page_url": source.link,
        "feed_url": _page_url(f"api/json-feed/{kind}", name),
        "description": _clean(source.description),
        "items": items,
    }
    return JSONResponse(feed, media_type="application/feed+json; charset=utf-8")


def opml(usernames: list[str]) -> Response:
    """Her yazar için RSS adresini taşıyan bir `outline` içeren OPML 2.0 belgesi."""
    root = ET.Element("opml", version="2.0")
    _add(ET.SubElement(root, "head"), "title", "Conduit: takip ettiklerim")
    body = ET.SubElement(root, "body")
    for username in usernames:
        ET.SubElement(
            body,
            "outline",
            type="rss",
            text=_clean(username),
            # Adresler gerçek username'i kodlar; temizlenmiş adla yazar bulunamaz.
            xmlUrl=_page_url("api/rss/authors", username),
            htmlUrl=_page_url("profile", username),
        )
    content = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    return Response(content, media_type="text/x-opml; charset=utf-8")


# Feed adreslerinin hiçbiri oturum istemez; `Authorization` header'ı okunmaz.
@router.get("/rss/authors/{username:tag}")
def author_feed(username: str, session: Annotated[Session, Depends(get_session)]) -> Response:
    return _rss(_author_source(session, username))


@router.get("/rss/tags/{tag:tag}")
def tag_feed(tag: str, session: Annotated[Session, Depends(get_session)]) -> Response:
    return _rss(_tag_source(session, tag))


@router.get("/json-feed/authors/{username:tag}")
def author_json_feed(username: str, session: Annotated[Session, Depends(get_session)]) -> Response:
    return _json_feed(_author_source(session, username), "authors", username)


@router.get("/json-feed/tags/{tag:tag}")
def tag_json_feed(tag: str, session: Annotated[Session, Depends(get_session)]) -> Response:
    return _json_feed(_tag_source(session, tag), "tags", tag)
