"""API error answers: a short machine-readable `detail` code (never internals or user input) and the status code.

Every route module maps its domain exceptions here instead of writing its own handlers.
"""

from collections.abc import Callable

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse


def error(detail: str, status: int, **extra: str) -> JSONResponse:
    return JSONResponse({"detail": detail, **extra}, status_code=status)


def map_errors(app: FastAPI, table: dict[type[Exception], tuple[str | Callable[[Exception], str], int]]) -> None:
    """Registers one handler per exception type: exception -> (detail code or function of the exception, status)."""
    for exc_type, (detail, status) in table.items():
        async def handle(_: Request, exc: Exception, detail=detail, status=status) -> JSONResponse:
            return error(detail(exc) if callable(detail) else detail, status)

        app.add_exception_handler(exc_type, handle)
