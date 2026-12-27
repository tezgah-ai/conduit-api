from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Response, status
from sqlalchemy.orm import Session

from conduit.core.database import get_session
from conduit.services import password_resets

router = APIRouter()


# Gövde `Any` alınır: alan doğrulaması ve `errors` gövdesi service katmanındadır.
@router.post("/users/password-reset", status_code=status.HTTP_204_NO_CONTENT)
def request_password_reset(
    session: Annotated[Session, Depends(get_session)], body: Annotated[Any, Body()] = None
) -> Response:
    password_resets.request_reset(session, body)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put("/users/password-reset", status_code=status.HTTP_204_NO_CONTENT)
def reset_password(
    session: Annotated[Session, Depends(get_session)], body: Annotated[Any, Body()] = None
) -> Response:
    password_resets.reset_password(session, body)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
