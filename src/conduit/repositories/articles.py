from datetime import UTC, datetime

from sqlalchemy import ColumnElement, ScalarSelect, func, or_, select, tuple_, update
from sqlalchemy.orm import InstrumentedAttribute, Session, joinedload, selectinload

from conduit.models.article import Article, ArticleSlug
from conduit.models.favorite import Favorite
from conduit.models.follow import Follow
from conduit.models.pin import Pin
from conduit.models.read_later import ReadLater
from conduit.models.user import User
from conduit.repositories import notifications


def publish_due(session: Session) -> None:
    """Yayın zamanı gelen taslakları yayımlar; `created_at` ve `updated_at` yayın zamanı olur.

    Yalnızca bu çağrının yayımladığı makaleler takipçilere bildirilir; yayımlanan varsa commit eder.
    Arka plan işi yoktur: makaleleri ya da bildirimleri okuyan ve takibi değiştiren işlemlerden önce çağrılır.
    """
    query = (
        update(Article)
        .where(Article.draft.is_(True), Article.publish_at <= datetime.now(UTC))
        # Sağ taraftaki `publish_at` satırın güncellemeden önceki değeridir.
        .values(draft=False, created_at=Article.publish_at, updated_at=Article.publish_at, publish_at=None)
    )
    published = list(session.scalars(query.returning(Article.id)))
    if published:
        notifications.add_for_followers(session, published)
        session.commit()


def get_by_slug(session: Session, slug: str) -> Article | None:
    """Güncel ya da eski `slug`'ı bu olan makale."""
    publish_due(session)
    query = select(Article).join(Article.slugs).where(ArticleSlug.slug == slug)
    return session.scalars(query).one_or_none()


def slug_owner(session: Session, slug: str) -> int | None:
    """`slug`'ı güncel ya da eski olarak tutan makalenin id'si.

    Commit etmez: güncellemedeki satır kilidi korunur.
    """
    return session.scalars(select(ArticleSlug.article_id).where(ArticleSlug.slug == slug)).one_or_none()


def lock(session: Session, article_id: int) -> Article | None:
    """Makaleyi transaction sonuna kadar kilitler ve güncel haliyle yeniden okur; silinmişse `None`."""
    query = (
        select(Article)
        .where(Article.id == article_id)
        .options(selectinload(Article.slugs))
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return session.scalars(query).one_or_none()


def _contains_word(word: str) -> ColumnElement[bool]:
    """`word` başlık, açıklama, gövde ya da etiketlerden birinde büyük/küçük harfe bakılmadan geçiyor mu?

    `autoescape`, kelimedeki `LIKE` özel karakterlerini düz metin yapar.
    """
    # Her etikete ayrı bakılır; kelime iki etikete yayılarak eşleşmez.
    tag = func.unnest(Article.tag_list).column_valued("tag")
    return or_(
        Article.title.icontains(word, autoescape=True),
        Article.description.icontains(word, autoescape=True),
        Article.body.icontains(word, autoescape=True),
        select(tag).where(tag.icontains(word, autoescape=True)).exists(),
    )


def find(
    session: Session,
    tag: str | None,
    author: str | None,
    favorited: str | None,
    words: list[str],
    by_favorites: bool,
    pinned_first: bool,
    limit: int,
    offset: int,
) -> tuple[list[Article], int]:
    """Süzgece uyan yayımlanmış makalelerin istenen dilimi ve süzgece uyan toplam sayı.

    Sıra en yeniden eskiyedir; `by_favorites` ise önce favori sayısı çok olan gelir.
    `pinned_first` ise sabit makale bu sıranın önüne geçer.
    """
    conditions = [Article.draft.is_(False)]
    if tag is not None:
        conditions.append(Article.tag_list.contains([tag]))
    if author is not None:
        conditions.append(Article.author.has(User.username == author))
    if favorited is not None:
        by_user = select(Favorite.article_id).join(User, User.id == Favorite.user_id).where(User.username == favorited)
        conditions.append(Article.id.in_(by_user))
    conditions.extend(_contains_word(word) for word in words)
    return _page(session, conditions, limit, offset, by_favorites=by_favorites, pinned_first=pinned_first)


def find_by_followed(session: Session, follower_id: int, limit: int, offset: int) -> tuple[list[Article], int]:
    """`follower_id` kullanıcısının takip ettiği yazarların yayımlanmış makaleleri; dilim ve toplam `find` gibidir."""
    followed = select(Follow.followed_id).where(Follow.follower_id == follower_id)
    return _page(session, [Article.draft.is_(False), Article.author_id.in_(followed)], limit, offset)


def find_drafts(session: Session, author_id: int, limit: int, offset: int) -> tuple[list[Article], int]:
    """`author_id` kullanıcısının taslakları, son güncellenen önce; dilim ve toplam `find` gibidir."""
    conditions = [Article.draft.is_(True), Article.author_id == author_id]
    return _page(session, conditions, limit, offset, newest_by=Article.updated_at)


def find_read_later(session: Session, user_id: int, limit: int, offset: int) -> tuple[list[Article], int]:
    """`user_id` kullanıcısının okuma listesi, son kaydedilen önce; dilim ve toplam `find` gibidir."""
    own = ReadLater.user_id == user_id
    conditions = [Article.draft.is_(False), Article.id.in_(select(ReadLater.article_id).where(own))]
    saved_at = select(ReadLater.created_at).where(own, ReadLater.article_id == Article.id).scalar_subquery()
    return _page(session, conditions, limit, offset, newest_by=saved_at)


def find_next(session: Session, current: Article, excluded_ids: set[int], viewer_id: int | None) -> Article | None:
    """`current`dan sonra okunacak yayımlanmış makale; aday yoksa `None`.

    Ortak etiketli ve `current`dan eski adayların en yenisi, yoksa bütün adayların en yenisi.
    `excluded_ids` makaleleri ve `viewer_id` kullanıcısının makaleleri aday değildir.
    """
    conditions = [Article.draft.is_(False), Article.id.not_in(excluded_ids)]
    if viewer_id is not None:
        conditions.append(Article.author_id != viewer_id)
    older_with_tag = [
        Article.tag_list.overlap(current.tag_list),
        tuple_(Article.created_at, Article.id) < (current.created_at, current.id),
    ]
    # Yazar aynı ifadede okunur; araya giren bir silme makaleyi yazarsız bırakamaz.
    query = (
        select(Article)
        .where(*conditions)
        .options(joinedload(Article.author))
        .order_by(Article.created_at.desc(), Article.id.desc())
        .limit(1)
    )
    found = session.scalars(query.where(*older_with_tag)).one_or_none()
    return found or session.scalars(query).one_or_none()


def _page(
    session: Session,
    conditions: list[ColumnElement[bool]],
    limit: int,
    offset: int,
    newest_by: InstrumentedAttribute[datetime] | ScalarSelect[datetime] = Article.created_at,
    by_favorites: bool = False,
    pinned_first: bool = False,
) -> tuple[list[Article], int]:
    publish_due(session)
    total =session.scalars(select(func.count()).select_from(Article).where(*conditions)).one()
    order = [newest_by.desc(), Article.id.desc()]
    if by_favorites:
        # Favorisi olmayan makalede sayım 0 döner.
        favorites_count = select(func.count()).select_from(Favorite).where(Favorite.article_id == Article.id)
        order.insert(0, favorites_count.scalar_subquery().desc())
    if pinned_first:
        order.insert(0, select(Pin.article_id).where(Pin.article_id == Article.id).exists().desc())
    query = (
        select(Article)
        .where(*conditions)
        .options(selectinload(Article.author))
        # Zamanı aynı olanlarda `id` sırayı sabit tutar; yoksa sayfalar arasında makale tekrar edebilir.
        .order_by(*order)
        .limit(limit)
        .offset(offset)
    )
    return list(session.scalars(query)), total


def tags_by_usage(session: Session) -> dict[str, int]:
    """Yayımlanmış makalelerin etiketleri ve her etiketi kullanan makale sayısı.

    Anahtarların sırası sayıya göre çoktan aza, eşitlikte alfabetiktir.
    """
    publish_due(session)
    # Makalenin dizisinde etiket tekrar etmez; satır sayısı makale sayısıdır.
    used = select(func.unnest(Article.tag_list).label("tag")).where(Article.draft.is_(False)).subquery()
    query = select(used.c.tag, func.count()).group_by(used.c.tag).order_by(func.count().desc(), used.c.tag)
    return {tag: count for tag, count in session.execute(query)}


def add(session: Session, article: Article) -> None:
    """Yayımlanmış makale takipçilere aynı transaction'da bildirilir; taslak bildirilmez.

    Commit sonrası nesne yeniden okunmaz: okuma başarısız olursa istek baştan çalışıp ikinci kez yazardı.
    """
    session.add(article)
    session.flush()
    if not article.draft:
        notifications.add_for_followers(session, [article.id])
    session.expire_on_commit = False
    session.commit()


def publish(session: Session, article: Article) -> None:
    """Taslaktan yayıma geçen makaleyi ve takipçi bildirimlerini birlikte kalıcı yapar."""
    session.flush()
    notifications.add_for_followers(session, [article.id])
    session.commit()


def save(session: Session) -> None:
    """Session'daki makale değişikliklerini kalıcı yapar."""
    session.commit()


def delete(session: Session, article: Article) -> None:
    session.delete(article)
    session.commit()
