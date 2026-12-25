"""`{"errors": {"<alan>": ["<mesaj>"]}}` gövdeli hata cevapları."""
from fastapi import Request
from fastapi.responses import JSONResponse


class ApiError(Exception):
    def __init__(self, status_code: int, errors: dict[str, list[str]]) -> None:
        super().__init__(status_code, errors)
        self.status_code = status_code
        self.errors = errors


def api_error_handler(_: Request, error: ApiError) -> JSONResponse:
    return JSONResponse({"errors": error.errors}, status_code=error.status_code)
