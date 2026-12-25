from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from conduit.core.database import get_session
from conduit.services import articles

router = APIRouter()


# Oturum istemez; `Authorization` header'ı okunmaz.
@router.get("/tags")
def list_tags(session: Annotated[Session, Depends(get_session)]) -> dict[str, list[str]]:
    return {"tags": articles.tags(session)}
