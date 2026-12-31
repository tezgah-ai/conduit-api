"""Soru tablosunun (`Question` modeli), `users.accepts_questions` sütununun ve bildirim bağlantısının migration'ı."""
import os
import secrets
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import create_engine, delete, func, make_url, select, text
from sqlalchemy.orm import Session

from conduit.core.config import database_url

ROOT = Path(__file__).resolve().parents[1]
# Yazara sorulardan önceki son revision.
BEFORE_QUESTIONS = "0053"


@pytest.fixture
def scratch() -> Iterator[str]:
    """Boş, geçici bir schema'ya bağlanan veritabanı adresi."""
    schema = f"question_migration_{secrets.token_hex(4)}"
    admin = create_engine(database_url())
    with admin.begin() as conn:
        conn.execute(text(f"CREATE SCHEMA {schema}"))
    url = make_url(database_url()).update_query_dict({"options": f"-csearch_path={schema}"})
    try:
        yield url.render_as_string(hide_password=False)
    finally:
        with admin.begin() as conn:
            conn.execute(text(f"DROP SCHEMA {schema} CASCADE"))
        admin.dispose()


def _upgrade(url: str, revision: str) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", revision],
        cwd=ROOT,
        env={**os.environ, "DATABASE_URL": url},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


def test_migration_adds_questions_and_lets_existing_users_accept_them(scratch, record_property):
    record_property("wi", "add-author-questions#1.1")
    _upgrade(scratch, BEFORE_QUESTIONS)
    engine = create_engine(scratch)
    try:
        with engine.begin() as conn:
            insert = text(
                "INSERT INTO users (username, email, password_hash) "
                "VALUES (:name, :email, 'x') RETURNING id"
            )
            asker_id, author_id = (
                conn.execute(insert, {"name": name, "email": f"{name}@jake.jake"}).scalar_one()
                for name in ("asker", "author")
            )

        _upgrade(scratch, "head")

        from conduit.models.notification import Notification
        from conduit.models.question import Question

        with engine.connect() as conn:
            accepts = conn.execute(text("SELECT accepts_questions FROM users")).scalars().all()
        assert accepts == [True, True]

        count_notifications = select(func.count()).select_from(Notification)
        with Session(engine) as session:
            assert session.scalar(select(func.count()).select_from(Question)) == 0
            question = Question(asker_id=asker_id, author_id=author_id, body="soru")
            session.add(question)
            session.commit()
            assert question.answer is None
            assert question.answered_at is None
            assert question.created_at is not None
            session.add(
                Notification(recipient_id=author_id, actor_id=asker_id, type="question", question_id=question.id)
            )
            session.commit()
            assert session.scalar(count_notifications) == 1

            # Soru silinince bildirimini veritabanı siler.
            session.execute(delete(Question).where(Question.id == question.id))
            session.commit()
            assert session.scalar(count_notifications) == 0
    finally:
        engine.dispose()
