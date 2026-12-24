from importlib.metadata import version as installed_version

from fastapi import APIRouter

router = APIRouter()


@router.get("/version")
def read_version() -> dict[str, str]:
    return {"version": installed_version("conduit-api")}
