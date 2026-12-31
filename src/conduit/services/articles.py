import re
import secrets
import unicodedata
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Row
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from conduit.core.errors import ApiError
from conduit.models.article import Article
from conduit.models.article_version import ArticleVersion
from conduit.models.user import User
from conduit.repositories import article_versions, articles, pins
from conduit.services.series import series_key
from conduit.services.validation import validate_article_create, validate_article_update, validate_pagination, validate_search

# `GET /api/articles/feed` ve `GET /api/articles/drafts` adresleriyle çakışan değerler.
RESERVED_SLUGS = {"feed", "drafts"}
# Slug unique index'te tutulur; çok uzun başlık index sınırını aşmamalıdır.
MAX_SLUG_LENGTH = 100
FALLBACK_SLUG = "article"
# Değiştiğinde önceki hâli sürüm olarak saklanan alanlar.
VERSIONED_FIELDS = ("title", "description", "body", "tag_list")
# `article_versions.id` kolonunun (PostgreSQL integer) alabileceği en büyük değer.
MAX_VERSION_ID = 2**31 - 1
# `period` parametresinin tanınan değerleri ve kapsadıkları gün sayısı.
PERIOD_DAYS = {"week": 7, "month": 30, "year": 365}
# `year` parametresinin kabul edilen biçimi (dört ASCII rakam) ve aralığı.
YEAR_PATTERN = re.compile(r"[0-9]{4}")
YEARS = range(1900, 3000)
# Etiket sayfasında gösterilen en çok yazar sayısı.
TOP_AUTHORS_LIMIT = 5
# "Bu hafta konuşulanlar": yorumların sayıldığı süre ve listelenen en çok yazı sayısı.
DISCUSSED_WINDOW = timedelta(days=7)
DISCUSSED_LIMIT = 5


def _parse_year(value: str | None) -> int | None:
    """`year` parametresinin süzülecek yılı; geçersiz değer yok sayılır (`None`)."""
    if value is None or YEAR_PATTERN.fullmatch(value) is None:
        return None
    year = int(value)
    return year if year in YEARS else None


def _slugify(title: str) -> str:
    """Başlığın URL'e uygun hali; okunabilir karakter kalmazsa `FALLBACK_SLUG`."""
    # `ı` NFKD ile ayrışmaz; ayrıca çevrilir.
    decomposed = unicodedata.normalize("NFKD", title.lower().replace("ı", "i"))
    ascii_title = decomposed.encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_title).strip("-")
    return slug[:MAX_SLUG_LENGTH].rstrip("-") or FALLBACK_SLUG


def _slug_taken(session: Session, slug: str, article_id: int | None) -> bool:
    """`slug` başka bir makalenin güncel ya da eski `slug`'ı mı; `article_id` makalesininkiler sayılmaz."""
    return articles.slug_owner(session, slug) not in (None, article_id)


def _unique_slug(session: Session, title: str, article_id: int | None = None) -> str:
    base = _slugify(title)
    slug = base
    while slug in RESERVED_SLUGS or _slug_taken(session, slug, article_id):
        slug = f"{base}-{secrets.token_hex(4)}"
    return slug


def _own_slug(article: Article, title: str) -> str | None:
    """Makalenin `title`a ait kendi adresi: eksiz metin, yoksa alfabetik olarak ilk ekli eski adres."""
    base = _slugify(title)
    own = {known.slug for known in article.slugs}
    if base in own:
        return base
    suffixed = re.compile(rf"{re.escape(base)}-[0-9a-f]{{8}}")
    return min((slug for slug in own if slug != article.slug and suffixed.fullmatch(slug)), default=None)


def _key_of(series: str | None) -> str | None:
    return None if series is None else series_key(series)


def create(session: Session, author: User, body: Any) -> Article:
    fields = validate_article_create(body)
    # Süresi dolan silinmiş makalenin `slug`'ı serbesttir.
    articles.purge_expired(session)
    while True:
        slug = _unique_slug(session, fields["title"])
        article = Article(
            slug=slug,
            title=fields["title"],
            description=fields["description"],
            body=fields["body"],
            tag_list=fields["tagList"],
            sources=fields.get("sources", []),
            content_warning=fields.get("contentWarning"),
            draft=fields["draft"],
            publish_at=fields.get("publishAt"),
            author=author,
            series=fields.get("series"),
            series_key=_key_of(fields.get("series")),
        )
        try:
            articles.add(session, article)
        except IntegrityError:
            session.rollback()
            # Aynı anda gelen başka bir istek slug'ı aldıysa yeni slug ile tekrar denenir.
            if not _slug_taken(session, slug, None):
                raise
        else:
            return article


def _not_found() -> ApiError:
    return ApiError(404, {"article": ["not found"]})


def get(session: Session, slug: str, viewer: User | None = None) -> Article:
    """`viewer`ın görebildiği makale; taslak, yazarı dışındakiler için yoktur (404).

    `slug` makalenin güncel ya da eski `slug`'ı olabilir.
    """
    # NUL karakteri veritabanına sorulamaz; böyle bir slug zaten yoktur.
    article = None if "\x00" in slug else articles.get_by_slug(session, slug)
    if article is None or (article.draft and (viewer is None or viewer.id != article.author_id)):
        raise _not_found()
    return article


def get_published(session: Session, slug: str) -> Article:
    """Favori ve yorum alabilen makale; taslak, yazarı için de yoktur (404)."""
    return get(session, slug)


def for_sitemap(session: Session, limit: int) -> list[Row[tuple[str, datetime]]]:
    """Site haritasına giren makalelerin `(slug, updated_at)` satırları, yeni yayımlanan önce."""
    return articles.find_for_sitemap(session, limit)


def get_next(session: Session, slug: str, previous: str | None, viewer: User | None) -> Article | None:
    """`slug` makalesinden sonra okunacak makale; aday yoksa `None`. `slug` yayımlanmış değilse 404.

    `previous` okuyucunun geldiği makalenin güncel ya da eski `slug`'ıdır; tanınmıyorsa yok sayılır.
    """
    current = get_published(session, slug)
    excluded = {current.id}
    # NUL karakteri veritabanına sorulamaz; böyle bir slug zaten yoktur.
    if previous and "\x00" not in previous:
        previous_id = articles.slug_owner(session, previous)
        if previous_id is not None:
            excluded.add(previous_id)
    return articles.find_next(session, current, excluded, None if viewer is None else viewer.id)


def get_random(session: Session, viewer: User | None) -> Article | None:
    """`viewer`a rastgele seçilen yayımlanmış makale; aday yoksa `None`."""
    # `id` sorgudan önce okunur: zamanı gelen yazıların commit'i nesneyi bayatlatır.
    viewer_id = None if viewer is None else viewer.id
    return articles.find_random(session, viewer_id)


def discussed(session: Session, viewer: User | None) -> list[Row[tuple[Article, int]]]:
    """Son günlerde en çok yorum alan makaleler ve yorum sayıları; `viewer`ın elediği yazılar listede yoktur."""
    # `id` sorgudan önce okunur: zamanı gelen yazıların commit'i nesneyi bayatlatır.
    viewer_id = None if viewer is None else viewer.id
    since = datetime.now(UTC) - DISCUSSED_WINDOW
    return articles.find_discussed(session, since, viewer_id, DISCUSSED_LIMIT)


def series_of(session: Session, slug: str) -> tuple[str, list[tuple[str, str]]] | None:
    """`slug` makalesinin seri adı ve serinin yayımlanmış yazılarının `(slug, title)` değerleri, eskiden yeniye.

    Serisiz makalede `None`; `slug` yayımlanmış değilse 404.
    """
    article = get_published(session, slug)
    if article.series_key is None:
        return None
    return article.series, articles.find_series(session, article.author_id, article.series_key)


def series_names(session: Session, author: User) -> list[str]:
    """`author`ın seri adları; her seri bir kez, en yeni yazısındaki yazımıyla, en yeni yazısı olan önce."""
    names: dict[str, str] = {}
    for key, name in articles.find_series_names(session, author.id):
        names.setdefault(key, name)
    return list(names.values())


def stats(session: Session, author: User) -> list[Row[tuple[str, str, int, int, int, int | None]]]:
    """`author`ın yayımlanmış yazılarının sayıları; sıra `repositories.articles.find_stats` sırasıdır."""
    return articles.find_stats(session, author.id)


def search(
    session: Session,
    tag: str | None,
    author: str | None,
    favorited: str | None,
    sort: str | None,
    limit: str | None,
    offset: str | None,
    q: str | None = None,
    pinned_first: str | None = None,
    viewer: User | None = None,
    hide_muted: str | None = None,
    period: str | None = None,
    year: str | None = None,
) -> tuple[list[Article], int]:
    """Listenin istenen sayfası ve süzgece uyan toplam makale sayısı.

    `q` boşluklardan kelimelere ayrılır; her kelime makalede aranır.
    `pinned_first` yalnızca `true` olup `author` da verildiğinde yazarın sabit makalesini öne alır.
    `hide_muted` yalnızca `true` olup `viewer` varken onun susturduğu etiketleri ve sessize aldığı yazarları uygular.
    `period` `week`, `month` ya da `year` ise yalnızca son 7, 30 ya da 365 günün makaleleri listelenir.
    `year` yalnızca `author` da verildiğinde ve geçerliyse o yılın makalelerini listeler.
    """
    page_limit, page_offset = validate_pagination(limit, offset)
    text = validate_search(q)
    # NUL karakteri veritabanına sorulamaz; böyle bir etiket, kullanıcı ya da metin zaten yoktur.
    if any(value is not None and "\x00" in value for value in (tag, author, favorited, text)):
        return [], 0
    words = [] if text is None else text.split()
    by_favorites = sort == "favorites"
    on_top = author is not None and pinned_first == "true"
    hide_muted_of = viewer.id if viewer is not None and hide_muted == "true" else None
    days = PERIOD_DAYS.get(period)
    since = None if days is None else datetime.now(UTC) - timedelta(days=days)
    in_year = None if author is None else _parse_year(year)
    return articles.find(
        session,
        tag,
        author,
        favorited,
        words,
        by_favorites,
        on_top,
        page_limit,
        page_offset,
        since,
        hide_muted_of,
        in_year,
    )


def years(session: Session, author: User) -> list[tuple[int, int]]:
    """`author`ın yayımlanmış makalesi olan yıllar ve her yılın makale sayısı, en yeni yıl önce."""
    return articles.count_by_year(session, author.id)


def feed(session: Session, user: User, limit: str | None, offset: str | None) -> tuple[list[Article], int]:
    """`user`ın kişisel akışının istenen sayfası ve akıştaki toplam makale sayısı."""
    page_limit, page_offset = validate_pagination(limit, offset)
    return articles.find_by_followed(session, user.id, page_limit, page_offset)


def drafts(session: Session, author: User, limit: str | None, offset: str | None) -> tuple[list[Article], int]:
    """`author`ın taslaklarının istenen sayfası ve toplam taslak sayısı."""
    page_limit, page_offset = validate_pagination(limit, offset)
    return articles.find_drafts(session, author.id, page_limit, page_offset)


def read_later(session: Session, user: User, limit: str | None, offset: str | None) -> tuple[list[Article], int]:
    """`user`ın okuma listesinin istenen sayfası ve listedeki toplam makale sayısı."""
    page_limit, page_offset = validate_pagination(limit, offset)
    return articles.find_read_later(session, user.id, page_limit, page_offset)


def tags(session: Session) -> dict[str, int]:
    return articles.tags_by_usage(session)


def top_authors(session: Session, tag: str, viewer: User | None) -> list[Row[tuple[str, str | None, int]]]:
    """Etikette en çok yazan yazarlar; `viewer` kullanıcısının engelledikleri listede yoktur."""
    # NUL karakteri veritabanına sorulamaz; böyle bir etiket zaten yoktur.
    if "\x00" in tag:
        return []
    # `id` sorgudan önce okunur: zamanı gelen yazıların commit'i nesneyi bayatlatır.
    viewer_id = None if viewer is None else viewer.id
    return articles.find_top_authors_by_tag(session, tag, viewer_id, TOP_AUTHORS_LIMIT)


def get_own(session: Session, user: User, slug: str) -> Article:
    """Kullanıcının değiştirebileceği makale: yoksa ya da başkasının taslağıysa 404, yazarı başkasıysa 403."""
    article = get(session, slug, user)
    require_author(user, article)
    return article


def require_author(user: User, article: Article) -> None:
    """`user` makalenin yazarı değilse 403 üretir."""
    if article.author_id != user.id:
        raise ApiError(403, {"article": ["forbidden"]})


def set_comments_closed(session: Session, user: User, article: Article, closed: bool) -> None:
    """Yalnızca makalenin yazarı değiştirebilir (403); `updated_at` aynı kalır."""
    require_author(user, article)
    article.comments_closed = closed
    articles.save(session)


def pin(session: Session, user: User, article: Article) -> None:
    """Yalnızca makalenin yazarı sabitleyebilir (403); yazarın önceki sabit makalesinin yerini alır."""
    require_author(user, article)
    pins.replace(session, user.id, article.id)


def unpin(session: Session, user: User, article: Article) -> None:
    """Yalnızca makalenin yazarı kaldırabilir (403); makale sabit değilse bir şey değişmez."""
    require_author(user, article)
    pins.remove(session, user.id, article.id)


def pinned_ids(session: Session, article_ids: Iterable[int]) -> set[int]:
    """`article_ids` içinden yazarının sabitlediği makaleler."""
    ids = set(article_ids)
    if not ids:
        return set()
    return pins.pinned_among(session, ids)


def update(session: Session, article: Article, body: Any) -> Article:
    """Yalnızca gönderilen alanları değiştirir; başlıktan üretilen slug metni değişirse `slug` yenilenir.

    Eski `slug` makaleyi açmaya devam eder. Başlık, açıklama, metin ya da etiketler değişiyorsa önceki hâl
    sürüm olarak saklanır.

    `publishAt` taslağı zamanlar, `None` zamanlamayı iptal eder. Yayımlamada zamanlama silinir ve `created_at`
    yayım anı olur.
    """

    def changes(current: Article) -> dict[str, Any]:
        fields = validate_article_update(body, published=not current.draft)
        if "tagList" in fields:
            fields["tag_list"] = fields.pop("tagList")
        if "contentWarning" in fields:
            fields["content_warning"] = fields.pop("contentWarning")
        if "publishAt" in fields:
            fields["publish_at"] = fields.pop("publishAt")
        if "series" in fields:
            fields["series_key"] = _key_of(fields["series"])
        return fields

    return _change(session, article.id, changes)


def _change(session: Session, article_id: int, changes: Callable[[Article], dict[str, Any]]) -> Article:
    """`changes`in kilitli makale için döndürdüğü alanları yazar; boşsa makale değişmez."""
    # Döngüden önce: commit eder, aşağıdaki satır kilidini bırakırdı.
    articles.purge_expired(session)
    while True:
        # Aynı makaleyi aynı anda değiştiren istekler sıraya girer; karşılaştırma güncel başlıkla yapılır.
        article = articles.lock(session, article_id)
        if article is None:
            raise _not_found()
        fields = changes(article)
        if not fields:
            return article
        publishing = article.draft and fields.get("draft") is False
        slug = None
        if "title" in fields and _slugify(fields["title"]) != _slugify(article.title):
            title = fields["title"]
            slug = fields["slug"] = _own_slug(article, title) or _unique_slug(session, title, article_id)
        # Alanlar yazılmadan önce alınır. Geri alınan denemede sürüm de geri alınır.
        if any(name in fields and fields[name] != getattr(article, name) for name in VERSIONED_FIELDS):
            previous = {name: getattr(article, name) for name in VERSIONED_FIELDS}
            article_versions.add(
                session, ArticleVersion(article_id=article_id, saved_at=article.updated_at, **previous)
            )
        for field, value in fields.items():
            setattr(article, field, value)
        article.updated_at = datetime.now(UTC)
        if publishing:
            article.created_at = article.updated_at
            article.publish_at = None
        try:
            if publishing:
                articles.publish(session, article)
            else:
                articles.save(session)
        except IntegrityError:
            session.rollback()
            # Aynı anda gelen başka bir istek slug'ı aldıysa yeni slug ile tekrar denenir.
            if slug is None or not _slug_taken(session, slug, article_id):
                raise
        else:
            return article


def versions(session: Session, article: Article) -> list[ArticleVersion]:
    """Makalenin eski sürümleri, en yeni önce. Yazarlık `get_own` ile önceden denetlenir."""
    return article_versions.find(session, article.id)


def version(session: Session, article: Article, version_id: str) -> ArticleVersion:
    """Makalenin `version_id` sürümü; sayı olmayan ya da bu makaleye ait olmayan `id` için 404."""
    found = None
    # Çok uzun string `int()` sınırını aşar; önce uzunluğa bakılır.
    if version_id.isascii() and version_id.isdigit() and len(version_id) <= len(str(MAX_VERSION_ID)):
        number = int(version_id)
        if number <= MAX_VERSION_ID:
            found = article_versions.get(session, article.id, number)
    if found is None:
        raise ApiError(404, {"version": ["not found"]})
    return found


def restore_version(session: Session, article: Article, version_id: str) -> Article:
    """Makaleyi eski sürümündeki hâline döndürür; güncelleme gibi şimdiki hâl saklanır ve `slug` yenilenir.

    Makale zaten o hâldeyse hiçbir şey değişmez.
    """
    old = version(session, article, version_id)
    # Döngüdeki commit'lerden önce okunur.
    content = {name: getattr(old, name) for name in VERSIONED_FIELDS}

    def changes(current: Article) -> dict[str, Any]:
        same = all(getattr(current, name) == value for name, value in content.items())
        return {} if same else dict(content)

    return _change(session, article.id, changes)


def delete(session: Session, article: Article) -> None:
    """Makaleyi silinen yazılara taşır."""
    if not articles.mark_deleted(session, article.id):
        # Aynı anda gelen başka bir istek makaleyi sildi.
        raise _not_found()


def deleted(session: Session, author: User) -> list[Article]:
    """`author`ın silinen yazıları, son silinen önce."""
    return articles.find_deleted(session, author.id)


def restore(session: Session, author: User, slug: str) -> Article:
    """`author`ın silinen yazısını geri getirir; yoksa 404."""
    # NUL karakteri veritabanına sorulamaz; böyle bir slug zaten yoktur.
    article = None if "\x00" in slug else articles.restore(session, author.id, slug)
    if article is None:
        raise _not_found()
    return article


def purge(session: Session, author: User, slug: str) -> None:
    """`author`ın silinen yazısını kalıcı olarak siler; yoksa 404."""
    if "\x00" in slug or not articles.purge(session, author.id, slug):
        raise _not_found()
