from fastapi import APIRouter, FastAPI

from conduit.api import health, version

API_PREFIX = "/api"

app = FastAPI(title="Conduit API")


def mount(router: APIRouter, prefix: str) -> None:
    """Router route'larını doğrudan app'e prefix'li ve düz (flat) olarak ekler."""
    for route in router.routes:
        app.add_api_route(
            prefix + route.path,
            route.endpoint,
            methods=sorted(route.methods),
            name=route.name,
            response_model=route.response_model,
            status_code=route.status_code,
            tags=route.tags,
        )


mount(health.router, API_PREFIX)
mount(version.router, API_PREFIX)
