from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from conduit.repositories import health


def is_healthy(session: Session) -> bool:
    try:
        health.ping(session)
    except SQLAlchemyError:
        return False
    return True
