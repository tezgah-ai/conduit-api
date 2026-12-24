# conduit-api

Conduit'in backend'i: FastAPI, SQLAlchemy ve PostgreSQL. [RealWorld](https://github.com/realworld-apps/realworld) projesinin bir uygulamasıdır ve [tezgah-ai fabrikası](https://github.com/tezgah-ai/factory-policy) tarafından geliştirilir.

Intent issue'ları, spec'ler ve acceptance test'ler burada değil, [`conduit-hub`](https://github.com/tezgah-ai/conduit-hub) reposundadır.

## Katmanlar

Her katman yalnızca altındakini import eder.

| Yol | İçerik |
| :-- | :-- |
| `src/conduit/api/` | HTTP: router'lar, request ve response schema'ları |
| `src/conduit/services/` | Kullanım senaryoları ve iş kuralları |
| `src/conduit/repositories/` | Veritabanı sorguları |
| `src/conduit/models/` | SQLAlchemy modelleri |
| `src/conduit/core/` | Konfigürasyon ve veritabanı bağlantısı; her katman kullanabilir |
| `migrations/` | Alembic migration'ları |

`src/`, `migrations/` ve dependency listeleri coder'ın, `tests/` test writer'ın, geri kalan yollar insanlarındır.

## Yerelde çalıştırma

PostgreSQL gerekir. Bağlantı adresi `DATABASE_URL`'dedir.

```bash
python -m pip install -e ".[dev]"
export DATABASE_URL=postgresql+psycopg://conduit:conduit@localhost:5432/conduit
python -m alembic upgrade head
python -m uvicorn conduit.main:app --port 8000
python -m pytest tests
```
