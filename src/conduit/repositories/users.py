from sqlalchemy import Text, cast, delete, func, or_, select
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Session

from conduit.models.article import Article
from conduit.models.comment import Comment
from conduit.models.favorite import Favorite
from conduit.models.follow import Follow
from conduit.models.notification import Notification
from conduit.models.user import User


def get_by_id(session: Session, user_id: int) -> User | None:
    return session.get(User, user_id)


def exists(session: Session, user_id: int) -> bool:
    """Veritabanına sorar: session'a yüklü nesne, hesap bu arada silinmiş olsa da durur."""
    return session.scalars(select(User.id).where(User.id == user_id)).one_or_none() is not None


def get_by_username(session: Session, username: str) -> User | None:
    return session.scalars(select(User).where(User.username == username)).one_or_none()


def get_by_username_ignoring_case(session: Session, username: str) -> User | None:
    """Teklik kontrolü içindir; profil araması birebir eşleşen `get_by_username`i kullanır."""
    query = select(User).where(func.lower(User.username) == func.lower(username))
    return session.scalars(query).one_or_none()


def lock_ids_by_usernames_ignoring_case(session: Session, usernames: list[str]) -> dict[str, int]:
    """Verilen adlardan bir kullanıcıyla eşleşenler ve kullanıcının id'si; ad sayısından bağımsız tek sorgu.

    Bulunan kullanıcılar transaction sonuna kadar silinemez: aynı anda süren silme beklenir ya da bekletilir.
    """
    # Adlar tek bir dizi parametresidir: sorgunun parametre sayısı sınırı aşılmaz.
    names = func.unnest(cast(usernames, ARRAY(Text))).table_valued("name").render_derived()
    query = (
        select(names.c.name, User.id)
        .select_from(names)
        .join(User, func.lower(User.username) == func.lower(names.c.name))
        .with_for_update(read=True, key_share=True, of=User)
    )
    return {found: user_id for found, user_id in session.execute(query)}


def ids_receiving(session: Session, kind: str, user_ids: set[int]) -> set[int]:
    """`user_ids` içinden `kind` bildirim türü açık olanlar; tek sorgu."""
    query = select(User.id).where(User.id.in_(user_ids), getattr(User, f"notify_{kind}").is_(True))
    return set(session.scalars(query))


def lock_reference(session: Session, user_id: int) -> bool:
    """Kullanıcıyı transaction sonuna kadar silinemez yapar; kullanıcı silinmişse `False`."""
    query = select(User.id).where(User.id == user_id).with_for_update(read=True, key_share=True)
    return session.scalars(query).one_or_none() is not None


def lock(session: Session, user_id: int) -> bool:
    """Kullanıcıyı transaction sonuna kadar kilitler: kendi takip, susturma ve okuma istekleri sıraya girer.

    Kullanıcıya bağlanan başka kayıtların yazılmasını (`FOR KEY SHARE`) bekletmez. Kullanıcı silinmişse `False`.
    """
    query = select(User.id).where(User.id == user_id).with_for_update(key_share=True)
    return session.scalars(query).one_or_none() is not None


def lock_pair(session: Session, first_id: int, second_id: int) -> None:
    """İki kullanıcıyı transaction sonuna kadar kilitler: aynı ikilinin engelleme ve takip istekleri sıraya girer.

    Kilit sırası id sırasıdır; ters yönden gelen istekle deadlock olmaz. Bu kullanıcılara bağlanan başka
    kayıtların yazılmasını (`FOR KEY SHARE`) bekletmez.
    """
    query = select(User.id).where(User.id.in_([first_id, second_id])).order_by(User.id)
    session.execute(query.with_for_update(key_share=True))


def get_by_email(session: Session, email: str) -> User | None:
    """Harf büyüklüğüne bakmadan arar."""
    return session.scalars(select(User).where(func.lower(User.email) == func.lower(email))).one_or_none()


def add(session: Session, user: User) -> None:
    """Commit sonrası nesne yeniden okunmaz: okuma başarısız olursa istek baştan çalışıp ikinci kez yazardı."""
    session.add(user)
    session.expire_on_commit = False
    session.commit()


def save(session: Session) -> None:
    """Session'daki kullanıcı değişikliklerini kalıcı yapar."""
    session.commit()


def delete_with_content(session: Session, user_id: int) -> bool:
    """Kullanıcıyı ve ona bağlı kayıtları tek transaction'da siler; kullanıcı zaten silinmişse `False`.

    Kilitler, bu satırlara bağlanan eşzamanlı yazmaları bekler ya da bekletir; sahipsiz kayıt kalmaz.
    """
    # Sıra önemlidir: favori ve yorum yazan istek önce makaleyi, sonra bildirimin alıcısını (yazarı) kilitler.
    # Kullanıcı önce kilitlenirse iki transaction birbirini bekler (deadlock).
    session.execute(select(Article.id).where(Article.author_id == user_id).order_by(Article.id).with_for_update())
    if session.scalars(select(User.id).where(User.id == user_id).with_for_update()).one_or_none() is None:
        return False
    # Silme sırası da önemlidir: unfavorite, unfollow ve yorum silme önce asıl satırı, sonra bildirimini siler.
    # Bildirimler önce silinirse bu isteklerle de deadlock olur.
    own_articles = select(Article.id).where(Article.author_id == user_id)
    session.execute(delete(Favorite).where(or_(Favorite.user_id == user_id, Favorite.article_id.in_(own_articles))))
    session.execute(delete(Follow).where(or_(Follow.follower_id == user_id, Follow.followed_id == user_id)))
    session.execute(delete(Comment).where(or_(Comment.author_id == user_id, Comment.article_id.in_(own_articles))))
    session.execute(
        delete(Notification).where(or_(Notification.recipient_id == user_id, Notification.actor_id == user_id))
    )
    # Makalelere bağlı kalan kayıt olursa veritabanı siler (`ON DELETE CASCADE`).
    session.execute(delete(Article).where(Article.author_id == user_id))
    session.execute(delete(User).where(User.id == user_id))
    session.commit()
    return True
