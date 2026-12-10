"""FastAPI application factory.

Run with::

    uvicorn aiscp.main:create_app --factory --host 127.0.0.1 --port 8000 --no-access-log

There is deliberately no module-level ``app``: importing this module must not require
configuration.
"""

from urllib.parse import urlsplit

from fastapi import FastAPI

from aiscp.analytics.router import router as analytics_router
from aiscp.ci.router import install_router as ci_install_router
from aiscp.ci.router import push_router as ci_push_router
from aiscp.core.config import Settings, get_settings
from aiscp.core.errors import install_exception_handlers
from aiscp.core.logging import configure_logging
from aiscp.core.middleware import RequestContextMiddleware, TrustedHostProblemMiddleware
from aiscp.core.origin import OriginCheckMiddleware
from aiscp.core.security_headers import SecurityHeadersMiddleware
from aiscp.findings.router import router as findings_router
from aiscp.health.router import router as health_router
from aiscp.identity.router import protected as auth_protected_router
from aiscp.identity.router import public as auth_public_router
from aiscp.remediation.router import router as remediations_router
from aiscp.repositories.router import router as repositories_router
from aiscp.scans.router import router as scans_router
from aiscp.settings.router import router as settings_router

API_TITLE = "AI Security Control Plane API"
API_VERSION = "0.1.0"
API_PREFIX = "/api/v1"
# Bearer-token authenticated (no cookie), called by GitHub Actions without an Origin header.
CI_PUSH_PATH = f"{API_PREFIX}/ci/push"


def _public_host(settings: Settings) -> str | None:
    if settings.public_base_url is None:
        return None
    return urlsplit(str(settings.public_base_url)).hostname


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
    public_host = _public_host(settings)
    app.add_middleware(
        TrustedHostProblemMiddleware,
        allowed_hosts=settings.allowed_hosts,
        # The tunnel host reaches only the CI push endpoint, never the rest of the API.
        path_scoped_hosts={public_host: frozenset({CI_PUSH_PATH})} if public_host else None,
    )
    # --- inner middleware (add before RequestContextMiddleware) ---
    # Resulting outer -> inner chain: RequestContext -> SecurityHeaders -> OriginCheck -> host
    # check -> app. SecurityHeaders wraps OriginCheck so origin rejections get nosniff/no-store;
    # RequestContext is outermost so every rejection carries X-Request-ID.
    app.add_middleware(
        OriginCheckMiddleware,
        allowed_origins=settings.allowed_origins,
        exempt_paths=frozenset({CI_PUSH_PATH}),
    )
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(RequestContextMiddleware)

    # --- routers ---
    # Every router MUST be created with aiscp.core.routing.public_router() or protected_router().
    # A public addition must also be added to PUBLIC in tests/api/test_route_security.py.
    app.include_router(health_router, prefix=API_PREFIX)
    app.include_router(auth_public_router, prefix=API_PREFIX)
    app.include_router(auth_protected_router, prefix=API_PREFIX)
    app.include_router(settings_router, prefix=API_PREFIX)
    app.include_router(repositories_router, prefix=API_PREFIX)
    app.include_router(scans_router, prefix=API_PREFIX)
    app.include_router(findings_router, prefix=API_PREFIX)
    app.include_router(analytics_router, prefix=API_PREFIX)
    app.include_router(remediations_router, prefix=API_PREFIX)
    app.include_router(ci_install_router, prefix=API_PREFIX)
    app.include_router(ci_push_router, prefix=API_PREFIX)

    return app
