"""JWT üretme ve doğrulama.

Beklenen arayüz (`conduit.core.security`):
- `create_token(user_id: int, now: datetime | None = None) -> str`: `now` token'ın üretildiği andır (timezone'lu UTC).
- `decode_token(token: str) -> int | None`: geçerli token'ın kullanıcı id'si; geçersiz ya da süresi dolmuşsa `None`.
"""
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
CREATE = "from conduit.core.security import create_token; print(create_token(42))"
DECODE = "import sys; from conduit.core.security import decode_token; print(decode_token(sys.argv[1]))"


def _run(code: str, secret: str | None, *args: str) -> str:
    """Kodu yeni bir Python process'inde, verilen `JWT_SECRET` ile (None: tanımsız) çalıştırır."""
    env = {key: value for key, value in os.environ.items() if key != "JWT_SECRET"}
    env["PYTHONPATH"] = str(SRC)
    if secret is not None:
        env["JWT_SECRET"] = secret
    result = subprocess.run([sys.executable, "-c", code, *args], env=env, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip().splitlines()[-1]


def test_token_round_trips_user_id(record_property):
    record_property("wi", "add-auth#1.3")
    from conduit.core.security import create_token, decode_token

    token = create_token(42)

    assert len(token.split(".")) == 3
    assert decode_token(token) == 42


def test_token_is_valid_for_seven_days(record_property):
    record_property("wi", "add-auth#1.3")
    from conduit.core.security import create_token, decode_token

    now = datetime.now(UTC)
    almost_expired = create_token(42, now=now - timedelta(days=7) + timedelta(minutes=5))
    expired = create_token(42, now=now - timedelta(days=7) - timedelta(minutes=5))

    assert decode_token(almost_expired) == 42
    assert decode_token(expired) is None


def test_malformed_or_tampered_token_is_rejected(record_property):
    record_property("wi", "add-auth#1.3")
    from conduit.core.security import create_token, decode_token

    header, _, signature = create_token(42).split(".")
    other_payload = create_token(43).split(".")[1]

    assert decode_token("abc.def.ghi") is None
    assert decode_token("not-a-token") is None
    assert decode_token(f"{header}.{other_payload}.{signature}") is None


def test_secret_is_read_from_environment(record_property):
    record_property("wi", "add-auth#1.3")
    secret = "first-secret-0123456789-0123456789-abcdef"
    token = _run(CREATE, secret)

    assert _run(DECODE, secret, token) == "42"
    assert _run(DECODE, "second-secret-0123456789-0123456789-abcdef", token) == "None"


def test_secret_is_random_per_process_when_not_configured(record_property):
    record_property("wi", "add-auth#1.3")
    token = _run(CREATE, None)

    assert _run(DECODE, None, token) == "None"
