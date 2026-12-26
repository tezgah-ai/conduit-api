"""Aynı anda gelen bir istek yüzünden başarısız olan isteği yeniden çalıştıran route sınıfı."""
from collections.abc import Callable, Coroutine
from typing import Any

from fastapi import Request, Response
from fastapi.routing import APIRoute
from psycopg.errors import DeadlockDetected, ForeignKeyViolation
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm.exc import ObjectDeletedError, StaleDataError


class RetryOnDeletedRoute(APIRoute):
    """Silinen satıra yazan ya da onu yeniden okuyan istek bir kez baştan çalışır.

    İkinci çalışma silmeyi görür ve silmeden sonra gelen bir isteğin cevabını verir (401 ya da 404).
    Deadlock yüzünden iptal edilen transaction hiçbir şey yazmamıştır; o istek de bir kez baştan çalışır.
    Kayıt oluşturan istekler commit sonrası nesneyi yeniden okumaz; yoksa yazma iki kez yapılabilirdi.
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
            except OperationalError as error:
                if not isinstance(error.orig, DeadlockDetected):
                    raise
            return await handle(request)

        return handle_with_retry
