from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Bütün modellerin ortak tabanı. Yeni model modülleri burada import edilir; Alembic onları buradan görür."""
