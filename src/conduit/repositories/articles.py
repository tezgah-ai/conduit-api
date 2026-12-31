from datetime import UTC, datetime, timedelta, timezone

from sqlalchemy import ColumnElement, Row, ScalarSelect, any_, case, delete, func, null, or_, select, tuple_, update
from sqlalchemy.orm import InstrumentedAttribute, Session, joinedload, selectinload

from conduit.models.article import KEPT_FOR, Article, ArticleSlug
from conduit.models.author_mute import AuthorMute
from conduit.models.block import Block
from conduit.models.comment import Comment
from conduit.models.favorite import Favorite
from conduit.models.follow import Follow
from conduit.models.follow_group import FollowGroupMember
from conduit.models.pin import Pin
from conduit.models.read import ArticleRead
from conduit.models.read_later import ReadLater
from conduit.models.reading_list import ReadingListItem
from conduit.models.saved_search import SavedSearch
from conduit.models.series_follow import SeriesFollow
from conduit.models.tag_follow import TagFollow
from conduit.models.tag_mute import TagMute
from conduit.models.user import User
from conduit.repositories import notifications

# Yazı yılı Türkiye saatine göredir: yaz saati uygulanmaz, fark sabit UTC+3'tür.
TURKEY_OFFSET = timedelta(hours=3)
# `str.split()`in ayırdığı boşluk karakterleri: kayıtlı aramanın metni veritabanında da aynı kelimelere bölünür.
WHITESPACE = "[\t\n\u000b\f\r\u001c-\u001f \u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+"


def purge_expired(session: Session) -> None:
    """Saklama süresi dolan silinmiş makaleleri kalıcı olarak siler; silinen varsa commit eder.

    Bağlı kayıtları ve `slug`'ları veritabanı siler (`ON DELETE CASCADE`).
    """
    query = delete(Article).where(Article.deleted_at <= datetime.now(UTC) - KEPT_FOR)
    if session.scalars(query.returning(Article.id)).all():
        session.commit()


def publish_due(session: Session) -> None:
    """Yayın zamanı gelen taslakları yayımlar; `created_at` ve `updated_at` yayın zamanı olur.

    Yalnızca bu çağrının yayımladığı makaleler takipçilere bildirilir; yayımlanan varsa commit eder.
    Arka plan işi yoktur: makaleleri ya da bildirimleri okuyan ve takibi değiştiren işlemlerden önce çağrılır.
    Saklama süresi dolan silinmiş makaleler de burada kalıcı olarak silinir. Silinmiş taslak yayımlanmaz.
    """
    purge_expired(session)
    query = (
        update(Article)
        .where(Article.draft.is_(True), Article.publish_at <= datetime.now(UTC), Article.deleted_at.is_(None))
        # Sağ taraftaki `publish_at` satırın güncellemeden önceki değeridir.
        .values(draft=False, created_at=Article.publish_at, updated_at=Article.publish_at, publish_at=None)
    )
    published = list(session.scalars(query.returning(Article.id)))
    if published:
        _notify_published(session, published)
        session.commit()


def get_by_slug(session: Session, slug: str) -> Article | None:
    """Güncel ya da eski `slug`'ı bu olan silinmemiş makale."""
    publish_due(session)
    query = select(Article).join(Article.slugs).where(ArticleSlug.slug == slug, Article.deleted_at.is_(None))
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
        .where(Article.id == article_id, Article.deleted_at.is_(None))
        .options(selectinload(Article.slugs))
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return session.scalars(query).one_or_none()


def lock_for_pick(session: Session, article_id: int) -> bool:
    """Makalenin yorum seçme istekleri sıraya girer; makale silinmişse `False`.

    Makaleye yorum gibi kayıtların bağlanmasını (`FOR KEY SHARE`) bekletmez.
    """
    query = (
        select(Article.id)
        .where(Article.id == article_id, Article.deleted_at.is_(None))
        .with_for_update(key_share=True)
    )
    return session.scalars(query).one_or_none() is not None


def lock_reference(session: Session, article_id: int) -> bool:
    """Makaleyi transaction sonuna kadar kalıcı silinemez yapar; makale silinmişse `False`."""
    query = (
        select(Article.id)
        .where(Article.id == article_id, Article.deleted_at.is_(None))
        .with_for_update(read=True, key_share=True)
    )
    return session.scalars(query).one_or_none() is not None


def _contains_word(word: str | ColumnElement[str]) -> ColumnElement[bool]:
    """`word` başlık, açıklama, gövde ya da etiketlerden birinde büyük/küçük harfe bakılmadan geçiyor mu?

    `word` düz metin ya da sorgudaki bir sütundur; ikisinde de `LIKE` özel karakterleri düz metindir.
    """

    def contains(text: ColumnElement[str]) -> ColumnElement[bool]:
        if isinstance(word, str):
            return text.icontains(word, autoescape=True)
        # `autoescape` yalnızca düz metinde çalışır; `strpos` özel karakter tanımaz.
        return func.strpos(func.lower(text), func.lower(word)) > 0

    # Her etikete ayrı bakılır; kelime iki etikete yayılarak eşleşmez.
    tag = func.unnest(Article.tag_list).column_valued("tag")
    return or_(
        contains(Article.title),
        contains(Article.description),
        contains(Article.body),
        select(tag).where(contains(tag)).exists(),
    )


def _has_matching_search() -> ColumnElement[bool]:
    """`User` kullanıcısının `Article` makalesine uyan, bildirimi açık bir kayıtlı araması var mı?

    Makale aramasındaki gibi metnin her kelimesi geçmelidir; `period` ve `sort` yeni makaleyi elemez.
    """
    word = func.regexp_split_to_table(SavedSearch.q, WHITESPACE).column_valued("word")
    missing = select(word).where(word != "", ~_contains_word(word)).correlate(Article, SavedSearch).exists()
    return (
        select(SavedSearch.id)
        .where(SavedSearch.user_id == User.id, SavedSearch.notify.is_(True), ~missing)
        .correlate(Article, User)
        .exists()
    )


def _notify_published(session: Session, article_ids: list[int]) -> None:
    """Yeni yayımlanan makalelerin bildirimleri; commit etmez."""
    notifications.add_for_followers(session, article_ids)
    notifications.add_for_searches(session, article_ids, _has_matching_search())


def _has_muted_tag(user_id: int) -> ColumnElement[bool]:
    """Makale `user_id` kullanıcısının susturduğu etiketlerden birini taşıyor mu?"""
    return select(TagMute.tag).where(TagMute.user_id == user_id, TagMute.tag == any_(Article.tag_list)).exists()


def _by_muted_author(user_id: int) -> ColumnElement[bool]:
    """Makalenin yazarını `user_id` kullanıcısı sessize almış mı?"""
    own = AuthorMute.muter_id == user_id
    return select(AuthorMute.muted_id).where(own, AuthorMute.muted_id == Article.author_id).exists()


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
    since: datetime | None = None,
    hide_muted_of: int | None = None,
    year: int | None = None,
) -> tuple[list[Article], int]:
    """Süzgece uyan yayımlanmış makalelerin istenen dilimi ve süzgece uyan toplam sayı.

    Sıra en yeniden eskiyedir; `by_favorites` ise önce favori sayısı çok olan gelir.
    `pinned_first` ise sabit makale bu sıranın önüne geçer.
    `since` verilirse yalnızca `created_at` değeri o andan eski olmayanlar listelenir ve sayılır.
    `year` verilirse yalnızca `created_at` değeri Türkiye saatine göre o yılda olanlar listelenir ve sayılır.
    `hide_muted_of` verilirse o kullanıcının susturduğu etiketleri taşıyan ve sessize aldığı yazarların makaleleri
    çıkar; kendi makaleleri kalır.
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
    if since is not None:
        conditions.append(Article.created_at >= since)
    if year is not None:
        turkey = timezone(TURKEY_OFFSET)
        conditions.append(Article.created_at >= datetime(year, 1, 1, tzinfo=turkey))
        conditions.append(Article.created_at < datetime(year + 1, 1, 1, tzinfo=turkey))
    if hide_muted_of is not None:
        conditions.append(or_(Article.author_id == hide_muted_of, ~_has_muted_tag(hide_muted_of)))
        conditions.append(~_by_muted_author(hide_muted_of))
    return _page(session, conditions, limit, offset, by_favorites=by_favorites, pinned_first=pinned_first)


def find_by_followed(session: Session, follower_id: int, limit: int, offset: int) -> tuple[list[Article], int]:
    """`follower_id` kullanıcısının takip ettiği yazarların ya da etiketlerin yayımlanmış makaleleri.

    Kendi makaleleri, engellediği kullanıcıların, sessize aldığı yazarların ve susturduğu etiketlerin makaleleri dahil
    değildir.
    Dilim ve toplam `find` gibidir.
    """
    followed = select(Follow.followed_id).where(Follow.follower_id == follower_id)
    blocked = select(Block.blocked_id).where(Block.blocker_id == follower_id)
    # `EXISTS`: birden çok takibe uyan makale bir kez döner ve bir kez sayılır.
    has_followed_tag = (
        select(TagFollow.tag)
        .where(TagFollow.follower_id == follower_id, TagFollow.tag == any_(Article.tag_list))
        .exists()
    )
    conditions = [
        Article.draft.is_(False),
        or_(Article.author_id.in_(followed), has_followed_tag),
        Article.author_id != follower_id,
        Article.author_id.not_in(blocked),
        ~_has_muted_tag(follower_id),
        ~_by_muted_author(follower_id),
    ]
    return _page(session, conditions, limit, offset)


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


def find_in_reading_list(session: Session, list_id: int, limit: int, offset: int) -> tuple[list[Article], int]:
    """`list_id` listesindeki yazılar, son eklenen önce; dilim ve toplam `find` gibidir."""
    own = ReadingListItem.list_id == list_id
    conditions = [Article.draft.is_(False), Article.id.in_(select(ReadingListItem.article_id).where(own))]
    added_at = select(ReadingListItem.created_at).where(own, ReadingListItem.article_id == Article.id)
    return _page(session, conditions, limit, offset, newest_by=added_at.scalar_subquery())


def find_in_follow_group(
    session: Session, follower_id: int, group_id: int, limit: int, offset: int
) -> tuple[list[Article], int]:
    """`follower_id` kullanıcısının `group_id` grubundaki yazarların yayımlanmış makaleleri, en yeni önce.

    Kişisel akışta gizlenen sessize alınmış yazarların ve susturulan etiketlerin makaleleri burada da yoktur.
    Dilim ve toplam `find` gibidir.
    """
    members = select(FollowGroupMember.followed_id).where(FollowGroupMember.group_id == group_id)
    conditions = [
        Article.draft.is_(False),
        Article.author_id.in_(members),
        ~_has_muted_tag(follower_id),
        ~_by_muted_author(follower_id),
    ]
    return _page(session, conditions, limit, offset)


def find_next(session: Session, current: Article, excluded_ids: set[int], viewer_id: int | None) -> Article | None:
    """`current`dan sonra okunacak yayımlanmış makale; aday yoksa `None`.

    Ortak etiketli ve `current`dan eski adayların en yenisi, yoksa bütün adayların en yenisi.
    `excluded_ids` makaleleri ve `viewer_id` kullanıcısının makaleleri aday değildir.
    """
    conditions = [Article.draft.is_(False), Article.deleted_at.is_(None), Article.id.not_in(excluded_ids)]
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


def find_random(session: Session, viewer_id: int | None) -> Article | None:
    """Yayımlanmış, silinmemiş makalelerden eşit olasılıkla seçilen biri; aday yoksa `None`.

    `viewer_id` verilirse o kullanıcının kendi ve okuduğu makaleleri, engellediği kullanıcıların ve
    sessize aldığı yazarların makaleleri ile susturduğu etiketleri taşıyan makaleler aday değildir.
    """
    publish_due(session)
    conditions = [Article.draft.is_(False), Article.deleted_at.is_(None)]
    if viewer_id is not None:
        read = select(ArticleRead.article_id).where(ArticleRead.user_id == viewer_id)
        blocked = select(Block.blocked_id).where(Block.blocker_id == viewer_id)
        conditions += [
            Article.author_id != viewer_id,
            Article.id.not_in(read),
            Article.author_id.not_in(blocked),
            ~_has_muted_tag(viewer_id),
            ~_by_muted_author(viewer_id),
        ]
    # Yazar aynı ifadede okunur; araya giren bir silme makaleyi yazarsız bırakamaz.
    query = select(Article).where(*conditions).options(joinedload(Article.author)).order_by(func.random()).limit(1)
    return session.scalars(query).one_or_none()


def find_for_sitemap(session: Session, limit: int) -> list[Row[tuple[str, datetime]]]:
    """Yayımlanmış, silinmemiş makalelerin `(slug, updated_at)` satırları, yeni yayımlanan önce; en çok `limit` satır."""
    publish_due(session)
    query = (
        select(Article.slug, Article.updated_at)
        .where(Article.draft.is_(False), Article.deleted_at.is_(None))
        .order_by(Article.created_at.desc(), Article.id.desc())
        .limit(limit)
    )
    return list(session.execute(query))


def find_discussed(
    session: Session, since: datetime, viewer_id: int | None, limit: int
) -> list[Row[tuple[Article, int]]]:
    """`since` anından bu yana en çok yorum alan yayımlanmış, silinmemiş makalelerin `(makale, sayı)` satırları.

    Gizli yorum sayılmaz; sayılacak yorumu olmayan makale listede yoktur. Sıra sayıya göre çoktan aza, eşitlikte
    yeni yayımlanan öncedir. `viewer_id` verilirse o kullanıcının engellediği ve sessize aldığı yazarların
    makaleleri ile susturduğu etiketleri taşıyan başkasına ait makaleler sınırdan önce çıkar.
    """
    publish_due(session)
    counted = (
        select(Comment.article_id, func.count().label("comments_count"))
        .where(Comment.created_at >= since, Comment.hidden.is_(False))
        .group_by(Comment.article_id)
        .subquery()
    )
    conditions = [Article.draft.is_(False), Article.deleted_at.is_(None)]
    if viewer_id is not None:
        blocked = select(Block.blocked_id).where(Block.blocker_id == viewer_id)
        conditions += [
            Article.author_id.not_in(blocked),
            ~_by_muted_author(viewer_id),
            or_(Article.author_id == viewer_id, ~_has_muted_tag(viewer_id)),
        ]
    # Sayı ve yazar aynı ifadede okunur; araya giren bir silme listeyi yarım bırakamaz.
    query = (
        select(Article, counted.c.comments_count)
        .join(counted, counted.c.article_id == Article.id)
        .where(*conditions)
        .options(joinedload(Article.author))
        .order_by(counted.c.comments_count.desc(), Article.created_at.desc(), Article.id.desc())
        .limit(limit)
    )
    return list(session.execute(query))


def find_series(session: Session, author_id: int, series_key: str) -> list[tuple[str, str]]:
    """Serinin yayımlanmış makalelerinin `(slug, title)` değerleri, eskiden yeniye.

    Zamanı gelen taslakları yayımlamaz; makaleyi `get_by_slug` ile okuduktan sonra çağrılır.
    """
    query = (
        select(Article.slug, Article.title)
        .where(
            Article.author_id == author_id,
            Article.series_key == series_key,
            Article.draft.is_(False),
            Article.deleted_at.is_(None),
        )
        .order_by(Article.created_at, Article.id)
    )
    return [(slug, title) for slug, title in session.execute(query)]


def find_series_names(session: Session, author_id: int) -> list[tuple[str, str]]:
    """Taslaklar dahil yazarın serideki makalelerinin `(series_key, series)` değerleri, yeniden eskiye."""
    publish_due(session)
    query = (
        select(Article.series_key, Article.series)
        .where(Article.author_id == author_id, Article.series_key.is_not(None), Article.deleted_at.is_(None))
        .order_by(Article.created_at.desc(), Article.id.desc())
    )
    return [(key, name) for key, name in session.execute(query)]


def find_stats(session: Session, author_id: int) -> list[Row[tuple[str, str, int, int, int, int | None]]]:
    """Yazarın yayımlanmış makalelerinin `slug`, `title`, okunma, favori, gizlenmemiş yorum ve seri takipçisi sayıları.

    Seri takipçisi sayısı serisiz makalede `None` olur.

    En çok okunan önce, eşitlikte yeni yayımlanan önce. Tek ifadedir: sayılar için makale başına ayrı sorgu
    atılmaz ve araya giren bir silme listeyi yarım bırakamaz.
    """
    publish_due(session)

    def count_of(model: type[ArticleRead | Favorite | Comment], *conditions: ColumnElement[bool]) -> ScalarSelect[int]:
        query = select(func.count()).select_from(model).where(model.article_id == Article.id, *conditions)
        return query.scalar_subquery()

    read_count = count_of(ArticleRead).label("read_count")
    series_followers = (
        select(func.count())
        .select_from(SeriesFollow)
        .where(SeriesFollow.author_id == Article.author_id, SeriesFollow.series_key == Article.series_key)
        .scalar_subquery()
    )
    query = (
        select(
            Article.slug,
            Article.title,
            read_count,
            count_of(Favorite).label("favorites_count"),
            count_of(Comment, Comment.hidden.is_(False)).label("comments_count"),
            case((Article.series_key.is_not(None), series_followers)).label("series_followers_count"),
        )
        .where(Article.author_id == author_id, Article.draft.is_(False), Article.deleted_at.is_(None))
        .order_by(read_count.desc(), Article.created_at.desc(), Article.id.desc())
    )
    return list(session.execute(query))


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
    conditions = [*conditions, Article.deleted_at.is_(None)]
    total = session.scalars(select(func.count()).select_from(Article).where(*conditions)).one()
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
    visible = [Article.draft.is_(False), Article.deleted_at.is_(None)]
    used = select(func.unnest(Article.tag_list).label("tag")).where(*visible).subquery()
    query = select(used.c.tag, func.count()).group_by(used.c.tag).order_by(func.count().desc(), used.c.tag)
    return {tag: count for tag, count in session.execute(query)}


def find_top_authors_by_tag(
    session: Session, tag: str, viewer_id: int | None, limit: int
) -> list[Row[tuple[str, str | None, int]]]:
    """`tag` etiketli yayımlanmış makalesi en çok olan yazarların `(username, image, sayı)` satırları.

    Sıra sayıya göre çoktan aza, eşitlikte username'e göredir. `viewer_id` kullanıcısının engelledikleri
    sınırdan önce çıkar. Sayı ve yazar tek ifadede okunur; araya giren bir hesap silme listeyi yarım bırakamaz.
    """
    publish_due(session)
    conditions = [Article.tag_list.contains([tag]), Article.draft.is_(False), Article.deleted_at.is_(None)]
    if viewer_id is not None:
        conditions.append(Article.author_id.not_in(select(Block.blocked_id).where(Block.blocker_id == viewer_id)))
    query = (
        select(User.username, User.image, func.count())
        .select_from(Article)
        .join(User, User.id == Article.author_id)
        .where(*conditions)
        .group_by(User.id)
        .order_by(func.count().desc(), User.username)
        .limit(limit)
    )
    return list(session.execute(query))


def count_by_year(session: Session, author_id: int) -> list[tuple[int, int]]:
    """Yazarın yayımlanmış makalelerinin `(yıl, sayı)` değerleri, en yeni yıl önce; yıl Türkiye saatine göredir."""
    publish_due(session)
    year = func.extract("year", func.timezone(TURKEY_OFFSET, Article.created_at))
    visible = [Article.author_id == author_id, Article.draft.is_(False), Article.deleted_at.is_(None)]
    written = select(year.label("year")).where(*visible).subquery()
    query = select(written.c.year, func.count()).group_by(written.c.year).order_by(written.c.year.desc())
    return [(int(value), count) for value, count in session.execute(query)]


def add(session: Session, article: Article) -> None:
    """Yayımlanmış makalenin bildirimleri aynı transaction'da yazılır; taslak bildirilmez.

    Commit sonrası nesne yeniden okunmaz: okuma başarısız olursa istek baştan çalışıp ikinci kez yazardı.
    """
    session.add(article)
    session.flush()
    if not article.draft:
        _notify_published(session, [article.id])
    session.expire_on_commit = False
    session.commit()


def publish(session: Session, article: Article) -> None:
    """Taslaktan yayıma geçen makaleyi ve yayım bildirimlerini birlikte kalıcı yapar."""
    session.flush()
    _notify_published(session, [article.id])
    session.commit()


def save(session: Session) -> None:
    """Session'daki makale değişikliklerini kalıcı yapar."""
    session.commit()


def mark_deleted(session: Session, article_id: int) -> bool:
    """Makaleyi silinmiş yapar; satır ve bağlı kayıtlar kalır. Makale zaten silinmişse `False`."""
    query = (
        update(Article)
        .where(Article.id == article_id, Article.deleted_at.is_(None))
        .values(deleted_at=datetime.now(UTC))
    )
    marked = session.execute(query.returning(Article.id)).first() is not None
    session.commit()
    return marked


def find_deleted(session: Session, author_id: int) -> list[Article]:
    """`author_id` kullanıcısının silinmiş makaleleri, son silinen önce."""
    publish_due(session)
    query = (
        select(Article)
        .where(Article.author_id == author_id, Article.deleted_at.is_not(None))
        .order_by(Article.deleted_at.desc(), Article.id.desc())
    )
    return list(session.scalars(query))


def _own_deleted(author_id: int, slug: str) -> list[ColumnElement[bool]]:
    """`slug`'ı bu olan, `author_id` kullanıcısının silinmiş makalesinin koşulları."""
    with_slug = select(ArticleSlug.article_id).where(ArticleSlug.slug == slug)
    return [Article.id.in_(with_slug), Article.author_id == author_id, Article.deleted_at.is_not(None)]


def restore(session: Session, author_id: int, slug: str) -> Article | None:
    """Silinmiş makaleyi geri getirir; yazarın böyle bir silinmiş makalesi yoksa `None`.

    Yayın zamanı silinmişken geçen taslağın zamanlaması silinir. Tek ifadedir: aynı anda gelen geri getirme
    ve kalıcı silmeden yalnızca biri satırı bulur.
    """
    publish_due(session)
    due = Article.publish_at <= datetime.now(UTC)
    query = (
        update(Article)
        .where(*_own_deleted(author_id, slug))
        .values(deleted_at=None, publish_at=case((due, null()), else_=Article.publish_at))
    )
    article_id = session.scalars(query.returning(Article.id)).one_or_none()
    if article_id is None:
        return None
    session.commit()
    # Makale bu arada (hesap silmeyle) gitmiş olabilir. Yazar aynı ifadede okunur; araya giren bir silme
    # makaleyi yazarsız bırakamaz.
    return session.get(Article, article_id, options=[joinedload(Article.author)], populate_existing=True)


def purge(session: Session, author_id: int, slug: str) -> bool:
    """Silinmiş makaleyi kalıcı olarak siler; yazarın böyle bir silinmiş makalesi yoksa `False`."""
    publish_due(session)
    query = delete(Article).where(*_own_deleted(author_id, slug))
    purged = session.execute(query.returning(Article.id)).first() is not None
    session.commit()
    return purged
