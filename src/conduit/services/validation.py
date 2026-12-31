"""Request gövdesindeki `user`, `article` ve `comment` nesnelerinin ve liste parametrelerinin doğrulaması."""
import re
import unicodedata
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

from email_validator import EmailNotValidError, validate_email

from conduit.core.errors import ApiError
from conduit.models.article_reaction import REACTION_TYPES
from conduit.models.comment_report import REPORT_REASONS
from conduit.models.typo_suggestion import ANSWERS
from conduit.models.user import NOTIFICATION_TYPES
from conduit.services.profanity import contains_profanity

BLANK = "can't be blank"
INVALID = "is invalid"
PROFANITY = "contains profanity"
# Kenar boşluğu atılan alanlar ve atılmış değerin en fazla karakter sayısı.
MAX_LENGTHS = {"username": 100, "email": 254}
# Yorum metninin en fazla karakter (code point) sayısı; kenar boşluğu atılmadan sayılır.
MAX_COMMENT_LENGTH = 5000
# Kişisel not metninin en fazla karakter (code point) sayısı; kenar boşluğu atılmadan sayılır.
MAX_NOTE_LENGTH = 5000
# Yazım önerisi metinlerinin kenar boşluğu atıldıktan sonraki en fazla karakter sayısı.
MAX_SUGGESTION_LENGTH = 1000
# Saklanan cümlenin en fazla karakter (code point) sayısı; kenar boşluğu atılmadan sayılır.
MAX_HIGHLIGHT_LENGTH = 1000
# Saklanan cümlenin `occurrence` değerinin en büyüğü.
MAX_OCCURRENCE = 1_000_000
# Duyurunun kenar boşluğu atıldıktan sonraki en fazla karakter sayısı.
MAX_ANNOUNCEMENT_LENGTH = 280
# Yazara sorunun ve cevabın kenar boşluğu atıldıktan sonraki en fazla karakter sayısı.
MAX_ASKED_LENGTH = 280
MAX_ANSWER_LENGTH = 1000
# Yazı önerisi notunun kenar boşluğu atıldıktan sonraki en fazla karakter sayısı.
MAX_RECOMMENDATION_NOTE_LENGTH = 280
# PostgreSQL `integer` birincil anahtarın en büyük değeri.
MAX_ID = 2**31 - 1
# Haftalık okuma hedefinin en büyük değeri.
MAX_READING_GOAL = 100

DEFAULT_LIMIT = 20
# Oturumsuz okuyucu kimliğinin en fazla karakter sayısı.
MAX_READER_ID_LENGTH = 64
# Okuma ilerlemesi yüzdesinin en büyük değeri.
MAX_PROGRESS = 100
# Arama metninin kenar boşluğu atıldıktan sonraki en fazla karakter sayısı.
MAX_SEARCH_LENGTH = 100
# Seri adının boşlukları düzenlendikten sonraki en fazla karakter sayısı.
MAX_SERIES_LENGTH = 100
# İçerik uyarısının boşlukları düzenlendikten sonraki en fazla karakter sayısı.
MAX_CONTENT_WARNING_LENGTH = 200
# Okuma listesi adının kenar boşluğu atıldıktan sonraki en fazla karakter sayısı.
MAX_LIST_NAME_LENGTH = 50
# Yazar grubu adının kenar boşluğu atıldıktan sonraki en fazla karakter sayısı.
MAX_GROUP_NAME_LENGTH = 50
# Kayıtlı arama adının kenar boşluğu atıldıktan sonraki en fazla karakter sayısı.
MAX_SEARCH_NAME_LENGTH = 50
# Kayıtlı aramanın `period` ve `sort` değerleri (`null` dışında).
SAVED_PERIODS = ("week", "month", "year")
SAVED_SORTS = ("favorites",)
# Takip edilebilen etiketin en fazla karakter sayısı.
MAX_FOLLOWED_TAG_LENGTH = 100
# Anket sorusunun ve seçeneğinin kenar boşluğu atıldıktan sonraki en fazla karakter sayısı.
MAX_QUESTION_LENGTH = 200
MAX_OPTION_LENGTH = 100
# Anketteki en az ve en fazla seçenek sayısı.
MIN_OPTIONS = 2
MAX_OPTIONS = 5
# Makaledeki en fazla kaynak sayısı.
MAX_SOURCES = 10
# Kaynak alanlarının hata adı ve kenar boşluğu atıldıktan sonraki en fazla karakter sayısı.
SOURCE_FIELDS = {"name": ("sourceName", 200), "url": ("sourceUrl", 2000)}
# Profildeki en fazla adres sayısı.
MAX_LINKS = 5
# Profil adresi alanlarının hata adı ve kenar boşluğu atıldıktan sonraki en fazla karakter sayısı.
LINK_FIELDS = {"name": ("linkName", 50), "url": ("linkUrl", 2000)}
# PostgreSQL `LIMIT` ve `OFFSET` için en büyük değer (bigint).
MAX_BIGINT = 2**63 - 1
# ISO 8601 tarih-saat; saat dilimi (`Z` ya da `±HH:mm`) zorunludur.
DATETIME_WITH_ZONE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})", re.ASCII)


def _is_text(value: Any) -> bool:
    """Veritabanında saklanabilen bir string mi? (NUL ve eşleşmemiş surrogate saklanamaz.)"""
    if not isinstance(value, str) or "\x00" in value:
        return False
    try:
        value.encode()
    except UnicodeEncodeError:
        return False
    return True


def _is_email(value: str) -> bool:
    try:
        validate_email(value, check_deliverability=False)
    except EmailNotValidError:
        return False
    return True


def _object(body: Any, key: str) -> dict[str, Any]:
    """Gövdedeki `key` nesnesi; yoksa ya da nesne değilse boş."""
    value = body.get(key) if isinstance(body, dict) else None
    return value if isinstance(value, dict) else {}


def _stripped(field: str, value: Any) -> Any:
    """`username` ve `email` string'inin kenar boşluğu atılmış hali; öteki değerler olduğu gibi."""
    return value.strip() if field in MAX_LENGTHS and isinstance(value, str) else value


def _required_error(field: str, value: Any, limit_length: bool = True) -> str | None:
    """Zorunlu bir alanın değerindeki hata; değer geçerliyse `None`."""
    if value is None or value == "":
        return BLANK
    if not _is_text(value):
        return INVALID
    if limit_length and field in MAX_LENGTHS and len(value) > MAX_LENGTHS[field]:
        return f"is too long (maximum is {MAX_LENGTHS[field]} characters)"
    if field == "email" and not _is_email(value):
        return INVALID
    return None


def _future_datetime(value: Any) -> datetime | None:
    """Saat dilimli ve gelecekte olan tarih-saatin UTC hali, değilse `None`."""
    if not isinstance(value, str) or not DATETIME_WITH_ZONE.fullmatch(value):
        return None
    try:
        moment = datetime.fromisoformat(value).astimezone(UTC)
    # Olmayan tarih (13. ay) ya da UTC'ye çevrilince sınırı aşan yıl.
    except (ValueError, OverflowError):
        return None
    return moment if moment > datetime.now(UTC) else None


def _non_negative_integer(value: str) -> int | None:
    """Yalnızca rakamlardan oluşan değerin sayı hali, değilse `None`; çok büyük değer `MAX_BIGINT` olur."""
    if not (value.isascii() and value.isdigit()):
        return None
    digits = value.lstrip("0") or "0"
    # Çok uzun string `int()` sınırını aşar; önce uzunluğa bakılır.
    if len(digits) > len(str(MAX_BIGINT)):
        return MAX_BIGINT
    return min(int(digits), MAX_BIGINT)


def validate_pagination(limit: str | None, offset: str | None) -> tuple[int, int]:
    """`(limit, offset)`; gönderilmeyen parametre varsayılanı alır, hatalı parametre varsa 422 üretir."""
    numbers: list[int] = []
    errors: dict[str, list[str]] = {}
    for field, value, default in (("limit", limit, DEFAULT_LIMIT), ("offset", offset, 0)):
        number = default if value is None else _non_negative_integer(value)
        if number is None:
            errors[field] = [INVALID]
        else:
            numbers.append(number)
    if errors:
        raise ApiError(422, errors)
    return numbers[0], numbers[1]


def validate_search(q: str | None) -> str | None:
    """Kenar boşluğu atılmış arama metni; gönderilmemiş ya da boşsa `None`, çok uzunsa 422 üretir."""
    text = (q or "").strip()
    if len(text) > MAX_SEARCH_LENGTH:
        raise ApiError(422, {"q": [f"is too long (maximum is {MAX_SEARCH_LENGTH} characters)"]})
    return text or None


def validate_tag(tag: str) -> None:
    """Takip edilecek etiket saklanamıyorsa ya da çok uzunsa 422 üretir."""
    if not _is_text(tag):
        error = INVALID
    elif len(tag) > MAX_FOLLOWED_TAG_LENGTH:
        error = f"is too long (maximum is {MAX_FOLLOWED_TAG_LENGTH} characters)"
    else:
        return
    raise ApiError(422, {"tag": [error]})


def validate_list_name(body: Any) -> str:
    """Gövdedeki `list.name`in kenar boşluğu atılmış hali; eksik, boş, hatalı ya da çok uzunsa 422 üretir."""
    value = _object(body, "list").get("name")
    name = value.strip() if isinstance(value, str) else value
    error = _required_error("name", name)
    if error is None and len(name) > MAX_LIST_NAME_LENGTH:
        error = f"is too long (maximum is {MAX_LIST_NAME_LENGTH} characters)"
    if error:
        raise ApiError(422, {"name": [error]})
    return name


def validate_group_name(body: Any) -> str:
    """Gövdedeki `group.name`in kenar boşluğu atılmış hali; eksik, boş, hatalı ya da çok uzunsa 422 üretir."""
    name, error = _stripped_text("name", _object(body, "group").get("name"), MAX_GROUP_NAME_LENGTH)
    if error:
        raise ApiError(422, {"name": [error]})
    return name


def _stripped_text(field: str, value: Any, max_length: int) -> tuple[Any, str | None]:
    """Zorunlu bir metnin kenar boşluğu atılmış hali ve varsa hatası."""
    value = value.strip() if isinstance(value, str) else value
    error = _required_error(field, value)
    if error is None and len(value) > max_length:
        error = f"is too long (maximum is {max_length} characters)"
    return value, error


def validate_saved_search_name(body: Any) -> str:
    """Gövdedeki `savedSearch.name`in kenar boşluğu atılmış hali; hatalıysa 422 (`searchName`) üretir."""
    name, error = _stripped_text("name", _object(body, "savedSearch").get("name"), MAX_SEARCH_NAME_LENGTH)
    if error:
        raise ApiError(422, {"searchName": [error]})
    return name


def validate_saved_search_notify(body: Any) -> bool:
    """Gövdedeki `savedSearch.notify`; yoksa ya da boolean değilse 422 üretir."""
    value = _object(body, "savedSearch").get("notify")
    if not isinstance(value, bool):
        raise ApiError(422, {"notify": [INVALID]})
    return value


def validate_saved_search(body: Any) -> dict[str, str | None]:
    """Gövdedeki `savedSearch`in `name`, `q`, `period` ve `sort` değerleri; hatalı alan varsa 422 üretir.

    `name` ve `q`nun kenar boşluğu atılır; gönderilmeyen `period` ve `sort` `None` olur.
    """
    search = _object(body, "savedSearch")
    name, name_error = _stripped_text("name", search.get("name"), MAX_SEARCH_NAME_LENGTH)
    q, q_error = _stripped_text("q", search.get("q"), MAX_SEARCH_LENGTH)
    period, sort = search.get("period"), search.get("sort")
    found = {
        "searchName": name_error,
        "q": q_error,
        "period": None if period is None or period in SAVED_PERIODS else INVALID,
        "sort": None if sort is None or sort in SAVED_SORTS else INVALID,
    }
    errors = {field: [error] for field, error in found.items() if error}
    if errors:
        raise ApiError(422, errors)
    return {"name": name, "q": q, "period": period, "sort": sort}


def validate_note_body(body: Any) -> str:
    """Gövdedeki `note.body`, gönderildiği gibi; eksik, boş, hatalı ya da çok uzunsa 422 üretir."""
    value = _object(body, "note").get("body")
    if isinstance(value, str) and not value.strip():
        error = BLANK
    else:
        error = _required_error("body", value)
    if error is None and len(value) > MAX_NOTE_LENGTH:
        error = f"is too long (maximum is {MAX_NOTE_LENGTH} characters)"
    if error:
        raise ApiError(422, {"body": [error]})
    return value


def validate_announcement_body(body: Any) -> str:
    """Gövdedeki `announcement.body`nin kenar boşluğu atılmış hali; eksik, boş, hatalı ya da çok uzunsa 422 üretir."""
    value = _object(body, "announcement").get("body")
    value = value.strip() if isinstance(value, str) else value
    error = _required_error("body", value)
    if error is None and len(value) > MAX_ANNOUNCEMENT_LENGTH:
        error = f"is too long (maximum is {MAX_ANNOUNCEMENT_LENGTH} characters)"
    if error:
        raise ApiError(422, {"body": [error]})
    return value


def validate_question_author(body: Any) -> str:
    """Gövdedeki `question.author`, gönderildiği gibi; eksik, boş ya da string değilse 422 üretir."""
    value = _object(body, "question").get("author")
    error = _required_error("author", value)
    if error:
        raise ApiError(422, {"author": [error]})
    return value


def _question_text(body: Any, field: str, max_length: int) -> str:
    value, error = _stripped_text(field, _object(body, "question").get(field), max_length)
    if error:
        raise ApiError(422, {field: [error]})
    return value


def validate_question_body(body: Any) -> str:
    """Gövdedeki `question.body`nin kenar boşluğu atılmış hali; hatalıysa 422 üretir."""
    return _question_text(body, "body", MAX_ASKED_LENGTH)


def validate_question_answer(body: Any) -> str:
    """Gövdedeki `question.answer`ın kenar boşluğu atılmış hali; hatalıysa 422 üretir."""
    return _question_text(body, "answer", MAX_ANSWER_LENGTH)


def validate_highlight(body: Any) -> tuple[str, int]:
    """Gövdedeki `highlight.text` (gönderildiği gibi) ve `highlight.occurrence`; hatalıysa 422 üretir."""
    highlight = _object(body, "highlight")
    text, occurrence = highlight.get("text"), highlight.get("occurrence")
    if isinstance(text, str) and not text.strip():
        error = BLANK
    else:
        error = _required_error("text", text)
    if error is None and len(text) > MAX_HIGHLIGHT_LENGTH:
        error = f"is too long (maximum is {MAX_HIGHLIGHT_LENGTH} characters)"
    if error:
        raise ApiError(422, {"text": [error]})
    if occurrence is None:
        error = BLANK
    # `bool`, `int`in alt sınıfıdır; `true` sayı sayılmaz.
    elif type(occurrence) is not int or not 0 <= occurrence <= MAX_OCCURRENCE:
        error = INVALID
    if error:
        raise ApiError(422, {"occurrence": [error]})
    return text, occurrence


def validate_history_setting(body: Any) -> bool:
    """Gövdedeki `enabled` değeri; yoksa ya da boolean değilse 422 üretir."""
    value = body.get("enabled") if isinstance(body, dict) else None
    if value is None:
        raise ApiError(422, {"enabled": [BLANK]})
    if not isinstance(value, bool):
        raise ApiError(422, {"enabled": [INVALID]})
    return value


def validate_reading_goal(body: Any) -> int:
    """Gövdedeki `goal` değeri; yoksa ya da 1 ile 100 arasında bir tam sayı değilse 422 üretir."""
    value = body.get("goal") if isinstance(body, dict) else None
    if value is None:
        raise ApiError(422, {"goal": [BLANK]})
    # `bool`, `int`in alt sınıfıdır; `true` sayı sayılmaz.
    if type(value) is not int or not 1 <= value <= MAX_READING_GOAL:
        raise ApiError(422, {"goal": [INVALID]})
    return value


def parse_id(value: str) -> int | None:
    """Adresteki kayıt numarası; rakamlardan oluşmuyorsa ya da hiçbir kaydın olamayacağı kadar büyükse `None`."""
    number = _non_negative_integer(value)
    return None if number is None or number > MAX_ID else number


def require_user_fields(body: Any, fields: tuple[str, ...], limit_length: bool = True) -> dict[str, str]:
    """Zorunlu alanları döner; eksik ya da hatalı alan varsa 422 üretir.

    `username` ve `email` kenar boşluğu atılmış olarak, öteki alanlar gönderildiği gibi döner.
    """
    user = _object(body, "user")
    values = {field: _stripped(field, user.get(field)) for field in fields}

    errors: dict[str, list[str]] = {}
    for field in fields:
        error = _required_error(field, values[field], limit_length)
        if error:
            errors[field] = [error]
    if errors:
        raise ApiError(422, errors)
    return values


def validate_user_update(body: Any) -> dict[str, Any]:
    """Yalnızca gönderilen alanları döner; hatalı alan varsa 422 üretir.

    `bio` ve `image` için boş string ve `null` değeri `None` olur. `hideCovers`, `hide_covers`; `acceptsQuestions`,
    `accepts_questions` adıyla döner.
    `notificationPreferences` içinde gönderilen türler `notify_<tür>` adıyla döner; bilinmeyen anahtarlar atlanır.
    `links` kenar boşluğu atılmış `{name, url}` listesidir.
    """
    user = _object(body, "user")

    fields: dict[str, Any] = {}
    errors: dict[str, list[str]] = {}
    for field in ("email", "username", "password"):
        if field not in user:
            continue
        value = _stripped(field, user[field])
        error = _required_error(field, value)
        if error:
            errors[field] = [error]
        else:
            fields[field] = value
    for field in ("bio", "image"):
        if field not in user:
            continue
        value = user[field]
        if value is None or value == "":
            fields[field] = None
        elif not _is_text(value):
            errors[field] = [INVALID]
        else:
            fields[field] = value
    for field, column in (("hideCovers", "hide_covers"), ("acceptsQuestions", "accepts_questions")):
        if field not in user:
            continue
        value = user[field]
        if isinstance(value, bool):
            fields[column] = value
        else:
            errors[field] = [INVALID]
    if "notificationPreferences" in user:
        value = user["notificationPreferences"]
        sent = {k: value[k] for k in NOTIFICATION_TYPES if k in value} if isinstance(value, dict) else None
        if sent is not None and all(isinstance(enabled, bool) for enabled in sent.values()):
            fields.update({f"notify_{kind}": enabled for kind, enabled in sent.items()})
        else:
            errors["notificationPreferences"] = [INVALID]
    if "links" in user:
        links, link_errors = _web_links(user["links"], "links", LINK_FIELDS, MAX_LINKS)
        if link_errors:
            errors.update(link_errors)
        else:
            fields["links"] = links
    if errors:
        raise ApiError(422, errors)
    return fields


def _is_web_address(value: str) -> bool:
    """`http://` ya da `https://` ile başlayan, host'lu, boşluksuz ve kontrol karaktersiz adres mi."""
    if not value.lower().startswith(("http://", "https://")):
        return False
    if any(char.isspace() or unicodedata.category(char) == "Cc" for char in value):
        return False
    try:
        return bool(urlsplit(value).hostname)
    # Kapanmayan `[` gibi ayrıştırılamayan adres.
    except ValueError:
        return False


def _web_links(
    value: Any, list_key: str, fields: dict[str, tuple[str, int]], max_items: int
) -> tuple[list[dict[str, str]], dict[str, list[str]]]:
    """Kenar boşluğu atılmış `{name, url}` listesi ve hatalar; her hata alanı için ilk hata bildirilir.

    `list_key` listenin hata adı, `fields` öğe alanlarının hata adı ve uzunluk sınırıdır. Bilinmeyen anahtarlar
    atlanır. Hata varsa dönen liste kullanılmaz.
    """
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        return [], {list_key: [INVALID]}
    if len(value) > max_items:
        return [], {list_key: [f"can't have more than {max_items} items"]}
    links: list[dict[str, str]] = []
    errors: dict[str, list[str]] = {}
    for item in value:
        link: dict[str, str] = {}
        for field, (key, max_length) in fields.items():
            text = item.get(field)
            text = text.strip() if isinstance(text, str) else text
            error = _required_error(field, text)
            if error is None and len(text) > max_length:
                error = f"is too long (maximum is {max_length} characters)"
            if error is None and field == "url" and not _is_web_address(text):
                error = INVALID
            if error:
                errors.setdefault(key, [error])
            else:
                link[field] = text
        links.append(link)
    return links, errors


def _article_fields(article: dict[str, Any], required: tuple[str, ...], published: bool = False) -> dict[str, Any]:
    """`required` alanlarını ve gönderildiyse `tagList`, `draft`, `publishAt`, `series`, `contentWarning` ile
    `sources`u doğrular.

    `series` ve `contentWarning`in kenar boşluğu atılır, ardışık boşlukları teke iner; boş değer `None` olur.
    Tekrar eden etiket bir kez kalır. `published` doğruysa `draft: true` ve `null` olmayan `publishAt` hatalıdır:
    yayımlanmış makale taslağa çevrilemez ve zamanlanamaz. `publishAt`, `draft: false` ile birlikte de hatalıdır.
    """
    fields: dict[str, Any] = {}
    errors: dict[str, list[str]] = {}
    for field in required:
        error = _required_error(field, article.get(field))
        if error:
            errors[field] = [error]
        else:
            fields[field] = article[field]
    if "tagList" in article:
        tags = article["tagList"]
        if isinstance(tags, list) and all(_is_text(tag) and tag for tag in tags):
            fields["tagList"] = list(dict.fromkeys(tags))
        else:
            errors["tagList"] = [INVALID]
    if "draft" in article:
        draft = article["draft"]
        if isinstance(draft, bool) and not (published and draft):
            fields["draft"] = draft
        else:
            errors["draft"] = [INVALID]
    if "publishAt" in article:
        value = article["publishAt"]
        moment = None if published or article.get("draft") is False else _future_datetime(value)
        if value is None or moment is not None:
            fields["publishAt"] = moment
        else:
            errors["publishAt"] = [INVALID]
    if "series" in article:
        value = article["series"]
        if value is not None and not _is_text(value):
            errors["series"] = [INVALID]
        else:
            name = " ".join((value or "").split())
            if len(name) > MAX_SERIES_LENGTH:
                errors["series"] = [f"is too long (maximum is {MAX_SERIES_LENGTH} characters)"]
            else:
                fields["series"] = name or None
    if "contentWarning" in article:
        value = article["contentWarning"]
        if value is not None and not _is_text(value):
            errors["contentWarning"] = [INVALID]
        else:
            warning = " ".join((value or "").split())
            if len(warning) > MAX_CONTENT_WARNING_LENGTH:
                errors["contentWarning"] = [f"is too long (maximum is {MAX_CONTENT_WARNING_LENGTH} characters)"]
            else:
                fields["contentWarning"] = warning or None
    if "sources" in article:
        sources, source_errors = _web_links(article["sources"], "sources", SOURCE_FIELDS, MAX_SOURCES)
        if source_errors:
            errors.update(source_errors)
        else:
            fields["sources"] = sources
    if errors:
        raise ApiError(422, errors)
    return fields


ARTICLE_TEXT_FIELDS = ("title", "description", "body")


def validate_article_create(body: Any) -> dict[str, Any]:
    """`title`, `description`, `body`, `tagList` (gönderilmezse boş), `draft` ve gönderildiyse `publishAt`,
    `series`, `contentWarning` ile `sources`.

    `draft` gönderilmezse `False`; zamanlanan makale her zaman taslaktır. Hatalı alan varsa 422 üretir.
    """
    fields = _article_fields(_object(body, "article"), ARTICLE_TEXT_FIELDS)
    fields.setdefault("tagList", [])
    if fields.get("publishAt") is not None:
        fields["draft"] = True
    fields.setdefault("draft", False)
    return fields


def validate_reader_id(body: Any) -> str:
    """Gövdedeki `readerId`yi gönderildiği gibi döner; eksik, boş ya da hatalıysa 422 üretir."""
    value = body.get("readerId") if isinstance(body, dict) else None
    if value is None or (isinstance(value, str) and not value.strip()):
        error = BLANK
    elif not _is_text(value) or len(value) > MAX_READER_ID_LENGTH:
        error = INVALID
    else:
        return value
    raise ApiError(422, {"readerId": [error]})


def validate_progress(body: Any) -> int:
    """Gövdedeki `progress`; 0-100 arası tam sayı değilse 422 üretir."""
    value = body.get("progress") if isinstance(body, dict) else None
    if value is None:
        error = BLANK
    # `bool`, `int`in alt sınıfıdır; `true` sayı sayılmaz.
    elif type(value) is not int or not 0 <= value <= MAX_PROGRESS:
        error = INVALID
    else:
        return value
    raise ApiError(422, {"progress": [error]})


def validate_comment_create(body: Any) -> dict[str, str]:
    """`body`yi gönderildiği gibi döner; eksik, hatalı, çok uzun ya da küfürlüyse 422 üretir."""
    comment = _object(body, "comment")
    error = _required_error("body", comment.get("body"))
    if error is None:
        if len(comment["body"]) > MAX_COMMENT_LENGTH:
            error = f"is too long (maximum is {MAX_COMMENT_LENGTH} characters)"
        elif contains_profanity(comment["body"]):
            error = PROFANITY
    if error:
        raise ApiError(422, {"body": [error]})
    return {"body": comment["body"]}


def validate_comment_report(body: Any) -> str:
    """Gövdedeki `report.reason`; eksik, boş ya da geçerli nedenlerden biri değilse 422 üretir."""
    value = _object(body, "report").get("reason")
    if value is None or value == "":
        error = BLANK
    elif not isinstance(value, str) or value not in REPORT_REASONS:
        error = INVALID
    else:
        return value
    raise ApiError(422, {"reason": [error]})


def validate_recommendation(body: Any) -> tuple[str | None, str | None]:
    """`recommendation.recipient` ve kenar boşluğu atılmış `recommendation.note`; hatalıysa 422 üretir.

    Eksik ya da boş kalan not `None` olur. Veritabanına sorulamayan alıcı adı `None` döner: böyle bir kullanıcı
    yoktur.
    """
    recommendation = _object(body, "recommendation")
    recipient, note = recommendation.get("recipient"), recommendation.get("note")
    errors: dict[str, list[str]] = {}
    if recipient is None or recipient == "":
        errors["recipient"] = [BLANK]
    elif not isinstance(recipient, str):
        errors["recipient"] = [INVALID]
    if note is not None:
        if not _is_text(note):
            errors["note"] = [INVALID]
        else:
            note = note.strip()
            if len(note) > MAX_RECOMMENDATION_NOTE_LENGTH:
                errors["note"] = [f"is too long (maximum is {MAX_RECOMMENDATION_NOTE_LENGTH} characters)"]
    if errors:
        raise ApiError(422, errors)
    return recipient if _is_text(recipient) else None, note or None


def validate_typo_suggestion(body: Any) -> tuple[str, str]:
    """`suggestion.original` ve `suggestion.correction`ın kenar boşluğu atılmış halleri; hatalıysa 422 üretir."""
    suggestion = _object(body, "suggestion")
    values: list[str] = []
    errors: dict[str, list[str]] = {}
    for field in ("original", "correction"):
        value = suggestion.get(field)
        value = value.strip() if isinstance(value, str) else value
        error = _required_error(field, value)
        if error is None and len(value) > MAX_SUGGESTION_LENGTH:
            error = f"is too long (maximum is {MAX_SUGGESTION_LENGTH} characters)"
        if error:
            errors[field] = [error]
        else:
            values.append(value)
    if not errors and values[0] == values[1]:
        errors["correction"] = ["is the same as original"]
    if errors:
        raise ApiError(422, errors)
    return values[0], values[1]


def validate_typo_answer(body: Any) -> str:
    """Gövdedeki `suggestion.status`; eksik, boş ya da geçerli cevaplardan biri değilse 422 üretir."""
    value = _object(body, "suggestion").get("status")
    if value is None or value == "":
        error = BLANK
    elif not isinstance(value, str) or value not in ANSWERS:
        error = INVALID
    else:
        return value
    raise ApiError(422, {"status": [error]})


def validate_article_update(body: Any, published: bool = False) -> dict[str, Any]:
    """Yalnızca gönderilen alanları döner; hatalı alan varsa 422 üretir."""
    article = _object(body, "article")
    sent = tuple(field for field in ARTICLE_TEXT_FIELDS if field in article)
    return _article_fields(article, sent, published)


def _poll_text_error(value: Any, max_length: int) -> str | None:
    """Anket sorusu ya da seçeneğindeki hata; `value` kenar boşluğu atılmış değerdir."""
    error = _required_error("poll", value)
    if error is None and len(value) > max_length:
        return f"is too long (maximum is {max_length} characters)"
    return error


def _poll_options_error(options: Any) -> str | None:
    """Seçenek listesindeki ilk hata; `options` içindeki string'lerin kenar boşluğu atılmıştır."""
    if options is None:
        return BLANK
    if not isinstance(options, list):
        return INVALID
    if not MIN_OPTIONS <= len(options) <= MAX_OPTIONS:
        return f"must have {MIN_OPTIONS} to {MAX_OPTIONS} items"
    for option in options:
        error = _poll_text_error(option, MAX_OPTION_LENGTH)
        if error:
            return error
    if len({option.casefold() for option in options}) < len(options):
        return "has duplicates"
    return None


def validate_poll(body: Any) -> tuple[str, list[str]]:
    """Gövdedeki `poll.question` ve `poll.options`, kenar boşluğu atılmış olarak; hatalıysa 422 üretir."""
    poll = _object(body, "poll")
    question, options = poll.get("question"), poll.get("options")
    if isinstance(question, str):
        question = question.strip()
    if isinstance(options, list):
        options = [option.strip() if isinstance(option, str) else option for option in options]
    found = {
        "question": _poll_text_error(question, MAX_QUESTION_LENGTH),
        "options": _poll_options_error(options),
    }
    errors = {field: [error] for field, error in found.items() if error}
    if errors:
        raise ApiError(422, errors)
    return question, options


def validate_poll_vote(body: Any, option_ids: set[int]) -> int:
    """Gövdedeki `vote.optionId`; eksikse ya da `option_ids` içinde bir tam sayı değilse 422 üretir."""
    value = _object(body, "vote").get("optionId")
    if value is None:
        error = BLANK
    # `bool`, `int`in alt sınıfıdır; `true` sayı sayılmaz.
    elif type(value) is not int or value not in option_ids:
        error = INVALID
    else:
        return value
    raise ApiError(422, {"optionId": [error]})


def validate_reaction(body: Any) -> str:
    """Gövdedeki `reaction.type`; eksikse, boşsa ya da tepki türlerinden biri değilse 422 üretir."""
    value = _object(body, "reaction").get("type")
    if value is None or value == "":
        error = BLANK
    elif not isinstance(value, str) or value not in REACTION_TYPES:
        error = INVALID
    else:
        return value
    raise ApiError(422, {"type": [error]})
