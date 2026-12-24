from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from conduit.core.config import app_commit
from conduit.core.database import get_session
from conduit.services.health import is_healthy

router = APIRouter()


@router.get("/health")
def read_health(session: Annotated[Session, Depends(get_session)], response: Response) -> dict[str, str]:
    healthy = is_healthy(session)
    if not healthy:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {"status": "ok" if healthy else "unavailable", "commit": app_commit()}
