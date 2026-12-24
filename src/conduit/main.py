from fastapi import FastAPI

from conduit.api import health, version

app = FastAPI(title="Conduit API")
app.include_router(health.router, prefix="/api")
app.include_router(version.router, prefix="/api")
