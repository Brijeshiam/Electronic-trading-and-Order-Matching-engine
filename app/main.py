"""FastAPI application entrypoint and lifecycle wiring for PyExchange."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.routes import order_book, orders, trades
from app.core.config import DEFAULT_SYMBOLS
from app.core.exceptions import (
    IdempotencyConflictError,
    OrderNotCancellableError,
    OrderNotFoundError,
    PersistenceError,
    PyExchangeError,
    UnauthorizedOrderActionError,
    ValidationError,
)
from app.engine.matching_engine import MatchingEngine
from app.persistence.database import create_db_engine, create_session_factory
from app.persistence.unit_of_work import SqlAlchemyUnitOfWork
from app.services.market_data_service import MarketDataService
from app.services.order_service import OrderService
from app.settings import AppSettings


def _error_response(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"error": {"code": code, "message": message}},
    )


def create_app(
    settings: AppSettings | None = None,
    *,
    run_recovery: bool = True,
) -> FastAPI:
    """Create and configure the PyExchange FastAPI application.

    Important: Run with a single worker process only (``--workers 1``), because
    the matching engine holds active order-book state in process memory.
    """
    resolved_settings = settings or AppSettings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        db_engine = create_db_engine(
            resolved_settings.database_url,
            echo=resolved_settings.sql_echo,
        )
        session_factory = create_session_factory(db_engine)
        matching_engine = MatchingEngine(symbol_registry=DEFAULT_SYMBOLS)

        def uow_factory() -> SqlAlchemyUnitOfWork:
            return SqlAlchemyUnitOfWork(session_factory)

        order_service = OrderService(matching_engine, uow_factory)
        market_data_service = MarketDataService(matching_engine, uow_factory)

        app.state.settings = resolved_settings
        app.state.db_engine = db_engine
        app.state.session_factory = session_factory
        app.state.matching_engine = matching_engine
        app.state.order_service = order_service
        app.state.market_data_service = market_data_service

        if run_recovery:
            restored_count = order_service.recover_from_persistence()
            app.state.restored_active_orders = restored_count
        else:
            app.state.restored_active_orders = 0

        try:
            yield
        finally:
            db_engine.dispose()

    app = FastAPI(
        title=resolved_settings.app_name,
        version="0.1.0",
        description=(
            "Educational electronic trading exchange simulator (simulation only — "
            "not production-ready or suitable for real money)."
        ),
        lifespan=lifespan,
    )

    @app.exception_handler(ValidationError)
    async def handle_domain_validation(
        _request: Request,
        exc: ValidationError,
    ) -> JSONResponse:
        return _error_response(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            type(exc).__name__,
            str(exc),
        )

    @app.exception_handler(OrderNotFoundError)
    async def handle_not_found(_request: Request, exc: OrderNotFoundError) -> JSONResponse:
        return _error_response(status.HTTP_404_NOT_FOUND, "OrderNotFoundError", str(exc))

    @app.exception_handler(UnauthorizedOrderActionError)
    async def handle_unauthorized(
        _request: Request,
        exc: UnauthorizedOrderActionError,
    ) -> JSONResponse:
        return _error_response(
            status.HTTP_403_FORBIDDEN,
            "UnauthorizedOrderActionError",
            str(exc),
        )

    @app.exception_handler(OrderNotCancellableError)
    async def handle_not_cancellable(
        _request: Request,
        exc: OrderNotCancellableError,
    ) -> JSONResponse:
        return _error_response(
            status.HTTP_409_CONFLICT,
            "OrderNotCancellableError",
            str(exc),
        )

    @app.exception_handler(IdempotencyConflictError)
    async def handle_idempotency_conflict(
        _request: Request,
        exc: IdempotencyConflictError,
    ) -> JSONResponse:
        return _error_response(
            status.HTTP_409_CONFLICT,
            "IdempotencyConflictError",
            str(exc),
        )

    @app.exception_handler(PersistenceError)
    async def handle_persistence_error(_request: Request, exc: PersistenceError) -> JSONResponse:
        return _error_response(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "PersistenceError",
            str(exc),
        )

    @app.exception_handler(PyExchangeError)
    async def handle_exchange_error(_request: Request, exc: PyExchangeError) -> JSONResponse:
        return _error_response(
            status.HTTP_400_BAD_REQUEST,
            type(exc).__name__,
            str(exc),
        )

    @app.exception_handler(HTTPException)
    async def handle_http_exception(_request: Request, exc: HTTPException) -> JSONResponse:
        return _error_response(exc.status_code, "HTTPException", str(exc.detail))

    @app.exception_handler(RequestValidationError)
    async def handle_request_validation(
        _request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        messages = "; ".join(
            f"{'.'.join(str(part) for part in err['loc'])}: {err['msg']}" for err in exc.errors()
        )
        return _error_response(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "RequestValidationError",
            messages,
        )

    @app.get("/health", tags=["system"], summary="Application and database health check")
    def health(request: Request) -> JSONResponse:
        market_data: MarketDataService = request.app.state.market_data_service
        db_ok = market_data.check_database_health()
        payload = {
            "status": "ok" if db_ok else "degraded",
            "database": "ok" if db_ok else "unavailable",
            "simulation_only": True,
        }
        code = status.HTTP_200_OK if db_ok else status.HTTP_503_SERVICE_UNAVAILABLE
        return JSONResponse(status_code=code, content=payload)

    app.include_router(orders.router)
    app.include_router(order_book.router)
    app.include_router(trades.router)

    ui_dir = Path(__file__).resolve().parent / "ui"
    if ui_dir.is_dir():
        app.mount("/static", StaticFiles(directory=str(ui_dir)), name="static")

        @app.get("/", include_in_schema=False)
        def serve_ui() -> FileResponse:
            return FileResponse(ui_dir / "index.html")

    return app


app = create_app()
