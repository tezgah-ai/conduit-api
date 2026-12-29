"""Arama motorları için site haritası ve `robots.txt`; web sunucusu ikisini sitenin kökünden buraya yönlendirir."""
import xml.etree.ElementTree as ET
from datetime import UTC
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, Response
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session

from conduit.core.config import web_url
from conduit.core.database import get_session
from conduit.core.retry import RetryOnDeletedRoute
from conduit.services import articles

# Tek site haritası dosyasının alabileceği en çok adres sayısı.
URL_LIMIT = 50_000
NAMESPACE = "http://www.sitemaps.org/schemas/sitemap/0.9"

router = APIRouter(route_class=RetryOnDeletedRoute)


# İki adres de oturum istemez; `Authorization` header'ı okunmaz.
@router.get("/sitemap.xml")
def sitemap(session: Annotated[Session, Depends(get_session)]) -> Response:
    root = ET.Element("urlset", xmlns=NAMESPACE)
    for slug, updated_at in articles.for_sitemap(session, URL_LIMIT):
        url = ET.SubElement(root, "url")
        ET.SubElement(url, "loc").text = f"{web_url()}/article/{quote(slug, safe='')}"
        ET.SubElement(url, "lastmod").text = updated_at.astimezone(UTC).date().isoformat()
    body = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    return Response(body, media_type="application/xml")


@router.get("/robots.txt")
def robots() -> PlainTextResponse:
    # Boş `Disallow` hiçbir adresi taramaya kapatmaz.
    return PlainTextResponse(f"User-agent: *\nDisallow:\nSitemap: {web_url()}/sitemap.xml\n")
