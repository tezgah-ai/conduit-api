from sqlalchemy import ColumnElement, Row, Select, delete, false, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from conduit.models.article import Article
from conduit.models.reading_list import ReadingList, ReadingListItem


def _summaries(*extra: ColumnElement) -> Select:
    """Listelerin `id`, `name`, `articles_count` (ve `extra`) değerlerini seçen sorgu.

    Yalnızca yayımlanmış ve silinmemiş yazılar sayılır.
    """
    count = (
        select(func.count())
        .select_from(ReadingListItem)
        .join(Article, Article.id == ReadingListItem.article_id)
        .where(ReadingListItem.list_id == ReadingList.id, Article.draft.is_(False), Article.deleted_at.is_(None))
        .scalar_subquery()
    )
    return select(ReadingList.id, ReadingList.name, count.label("articles_count"), *extra)


def _of_user(query: Select, user_id: int) -> Select:
    """Kullanıcının listeleri, ilk açılan önce."""
    return query.where(ReadingList.user_id == user_id).order_by(ReadingList.created_at, ReadingList.id)


def find(session: Session, user_id: int) -> list[Row]:
    return list(session.execute(_of_user(_summaries(), user_id)))


def find_with_article(session: Session, user_id: int, article_id: int | None) -> list[Row]:
    """`find` ve her listede `has_article`; `article_id` `None` ise hepsi `False`."""
    has_article = false()
    if article_id is not None:
        has_article = (
            select(ReadingListItem.article_id)
            .where(ReadingListItem.list_id == ReadingList.id, ReadingListItem.article_id == article_id)
            .exists()
        )
    return list(session.execute(_of_user(_summaries(has_article.label("has_article")), user_id)))


def get(session: Session, user_id: int, list_id: int) -> Row | None:
    """Kullanıcının `list_id` listesi; yoksa ya da başkasınınsa `None`."""
    query = _summaries().where(ReadingList.id == list_id, ReadingList.user_id == user_id)
    return session.execute(query).one_or_none()


def add(session: Session, user_id: int, name: str, name_key: str) -> int | None:
    """Yeni listenin `id`si; kullanıcının aynı anahtarlı listesi varsa (aynı anda açılan dahil) `None`."""
    query = insert(ReadingList).values(user_id=user_id, name=name, name_key=name_key).on_conflict_do_nothing()
    list_id = session.scalars(query.returning(ReadingList.id)).one_or_none()
    session.commit()
    return list_id


def rename(session: Session, user_id: int, list_id: int, name: str, name_key: str) -> None:
    """Liste yoksa bir şey değişmez; anahtar kullanıcının başka listesindeyse `IntegrityError`."""
    query = update(ReadingList).where(ReadingList.id == list_id, ReadingList.user_id == user_id)
    session.execute(query.values(name=name, name_key=name_key))
    session.commit()


def remove(session: Session, user_id: int, list_id: int) -> bool:
    """Listeyi siler, kayıtlarını veritabanı siler; kullanıcının böyle bir listesi yoksa `False`."""
    query = delete(ReadingList).where(ReadingList.id == list_id, ReadingList.user_id == user_id)
    removed = session.execute(query.returning(ReadingList.id)).first() is not None
    session.commit()
    return removed


def add_article(session: Session, list_id: int, article_id: int) -> None:
    """Kayıt zaten varsa (aynı anda gelen istek dahil) bir şey değişmez; ilk eklenme zamanı korunur."""
    session.execute(insert(ReadingListItem).values(list_id=list_id, article_id=article_id).on_conflict_do_nothing())
    session.commit()


def remove_article(session: Session, list_id: int, article_id: int) -> None:
    """Kayıt yoksa bir şey değişmez."""
    query = delete(ReadingListItem).where(
        ReadingListItem.list_id == list_id, ReadingListItem.article_id == article_id
    )
    session.execute(query)
    session.commit()
