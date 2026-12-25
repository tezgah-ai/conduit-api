import re
import tomllib
from importlib.metadata import version as installed_version
from pathlib import Path

PYPROJECT = Path(__file__).resolve().parents[1] / "pyproject.toml"
# add-auth öncesindeki runtime dependency'leri.
BEFORE_AUTH = {"alembic", "fastapi", "psycopg", "sqlalchemy", "uvicorn"}


def test_auth_dependencies_are_declared_and_installed(record_property):
    record_property("wi", "add-auth#1.1")
    declared = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]["dependencies"]
    names = {re.split(r"[\s\[<>=!~;@]", item, maxsplit=1)[0].lower() for item in declared}
    added = names - BEFORE_AUTH
    # Paket seçimi serbesttir; en azından password hashing ve JWT için yeni girdi beklenir.
    assert len(added) >= 2, f"yeni runtime dependency'leri: {sorted(added)}"
    for name in added:
        assert installed_version(name)
