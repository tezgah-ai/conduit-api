from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Bütün modellerin ortak tabanı. Yeni model modülleri burada import edilir; Alembic onları buradan görür."""


# Model modülleri `Base`'i kullandığı için import'lar sınıf tanımından sonra gelir.
<<<<<<< HEAD
from conduit.models import announcement, article,article_highlight, article_note, article_reaction, article_recommendation, article_version, author_mute, block, comment, comment_like, comment_report, favorite, follow, list_share_link, notification, password_reset, pin, poll, question, read, read_later, reading_history, reading_list, reading_progress, saved_search, series_follow, share_link, tag_follow, tag_mute, typo_suggestion, user  # noqa: E402, F401
=======
from conduit.models import announcement, article,article_highlight, article_note, article_reaction, article_recommendation, article_version, author_mute, block, comment, comment_like, comment_report, favorite, follow, follow_group,list_share_link, notification, password_reset, pin, poll, read, read_later, reading_history, reading_list, reading_progress, saved_search, series_follow, share_link, tag_follow, tag_mute, typo_suggestion, user  # noqa: E402, F401
>>>>>>> origin/main
