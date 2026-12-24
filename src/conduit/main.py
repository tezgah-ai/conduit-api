from fastapi import FastAPI

from conduit.api import health

app = FastAPI(title="Conduit API")
app.include_router(health.router, prefix="/api")
