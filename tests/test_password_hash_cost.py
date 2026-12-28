"""Ucuz parola hash'i yalnızca açıkça istenince kullanılır; varsayılan ayar argon2-cffi'nin güvenli ayarıdır."""
import os
import subprocess
import sys

import pytest
from argon2 import DEFAULT_MEMORY_COST, extract_parameters


@pytest.mark.parametrize("value,cheap", [(None, False), ("0", False), ("1", True)])
def test_cheap_hash_must_be_asked_for(value, cheap):
    env = {k: v for k, v in os.environ.items() if k != "PASSWORD_HASH_FAST"} | ({"PASSWORD_HASH_FAST": value} if value else {})
    out = subprocess.run([sys.executable, "-c", "from conduit.core.security import hash_password; print(hash_password('x'))"], env=env, capture_output=True, text=True, check=True)
    assert (extract_parameters(out.stdout.strip()).memory_cost == DEFAULT_MEMORY_COST) is not cheap
