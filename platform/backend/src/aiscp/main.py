"""FastAPI application factory.

Run with::

    uvicorn aiscp.main:create_app --factory --host 127.0.0.1 --port 8000 --no-access-log

There is deliberately no module-level ``app``: importing this module must not require
configuration.
"""

from fastapi import FastAPI

from aiscp.core.config import Settings, get_settings
from aiscp.core.errors import install_exception_handlers
from aiscp.core.logging import configure_logging
from aiscp.core.middleware import RequestContextMiddleware, TrustedHostProblemMiddleware

API_TITLE = "AI Security Control Plane API"
API_VERSION = "0.1.0"


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the API. Raises ConfigError (fail fast) when configuration is invalid."""
    if settings is None:
        settings = get_settings()
    configure_logging(settings)

    docs_enabled = settings.env != "production"
    app = FastAPI(
        title=API_TITLE,
        version=API_VERSION,
        docs_url="/docs" if docs_enabled else None,
        redoc_url="/redoc" if docs_enabled else None,
        openapi_url="/openapi.json" if docs_enabled else None,
    )
    app.state.settings = settings
    install_exception_handlers(app)

    # Starlette's add_middleware prepends: the LAST middleware added is the OUTERMOST.
    app.add_middleware(TrustedHostProblemMiddleware, allowed_hosts=settings.allowed_hosts)
    # --- inner middleware (add before RequestContextMiddleware) ---
    app.add_middleware(RequestContextMiddleware)

    # --- routers ---
    # (later plans add app.include_router(...) here)

    return app
