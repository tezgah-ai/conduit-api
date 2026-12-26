"""İsteğin kullandığı kayıt aynı anda silinirse isteği yeniden çalıştıran route sınıfı."""
from collections.abc import Callable, Coroutine
from typing import Any

from fastapi import Request, Response
from fastapi.routing import APIRoute
from psycopg.errors import ForeignKeyViolation
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import ObjectDeletedError, StaleDataError


class RetryOnDeletedRoute(APIRoute):
    """Silinen satıra yazan ya da onu yeniden okuyan istek bir kez baştan çalışır.

    İkinci çalışma silmeyi görür ve silmeden sonra gelen bir isteğin cevabını verir (401 ya da 404).
    """

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handle = super().get_route_handler()

        async def handle_with_retry(request: Request) -> Response:
            try:
                return await handle(request)
            except (ObjectDeletedError, StaleDataError):
                pass
            except IntegrityError as error:
                if not isinstance(error.orig, ForeignKeyViolation):
                    raise
            return await handle(request)

        return handle_with_retry
