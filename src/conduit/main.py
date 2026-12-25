from fastapi import FastAPI

from conduit.api import health, version

API_PREFIX = "/api"

app = FastAPI(title="Conduit API")
app.include_router(health.router, prefix=API_PREFIX)
app.include_router(version.router, prefix=API_PREFIX)
