from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Text
from sqlalchemy.orm import Mapped, mapped_column

from conduit.models import Base


class PasswordResetToken(Base):
    """Şifre yenileme bağlantısındaki token'ın kaydı; token'ın kendisi saklanmaz."""

    __tablename__ = "password_reset_tokens"

    token_hash: Mapped[str] = mapped_column(Text, primary_key=True)
    # Hesap silinince kaydı veritabanı siler.
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
