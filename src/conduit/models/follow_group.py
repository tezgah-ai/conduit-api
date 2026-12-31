from datetime import UTC, datetime

from sqlalchemy import DateTime, ForeignKey, ForeignKeyConstraint, Index, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from conduit.models import Base


def _now() -> datetime:
    return datetime.now(UTC)


class FollowGroup(Base):
    """`user_id` kullanıcısının takip ettiği yazarlar için adlandırılmış grubu."""

    __tablename__ = "follow_groups"
    # Kullanıcının grupları da bu index ile aranır (`user_id` ile başlar).
    __table_args__ = (UniqueConstraint("user_id", "name_key", name="uq_follow_groups_user_id_name_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(Text)
    # Adın karşılaştırma anahtarı (`services.reading_lists.name_key`).
    name_key: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class FollowGroupMember(Base):
    """`followed_id` yazarı `group_id` grubundadır; `follower_id` grubun sahibidir."""

    __tablename__ = "follow_group_members"
    __table_args__ = (
        # Takip kaydı silinince (takip bırakma, engelleme, hesap silme) üyeliği veritabanı siler.
        ForeignKeyConstraint(
            ["follower_id", "followed_id"], ["follows.follower_id", "follows.followed_id"], ondelete="CASCADE"
        ),
        # Takip silme bu sütunlarla arar; primary key index'i `group_id` ile başlar.
        Index("ix_follow_group_members_follow", "follower_id", "followed_id"),
    )

    group_id: Mapped[int] = mapped_column(ForeignKey("follow_groups.id", ondelete="CASCADE"), primary_key=True)
    followed_id: Mapped[int] = mapped_column(primary_key=True)
    follower_id: Mapped[int] = mapped_column()
