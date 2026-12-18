import asyncio
import hmac
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from html import escape
from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.health import router as health_router
from app.config import settings
from app.request_logging import log_request, start_request_timer


@asynccontextmanager
async def lifespan(_application: FastAPI) -> AsyncIterator[None]:
    if settings.app_env == "test":
        yield
        return
    from app.tasks.send_auto_acknowledgments import run_worker

    worker = asyncio.create_task(run_worker(), name="automatic-acknowledgment-worker")
    try:
        yield
    finally:
        worker.cancel()
        with suppress(asyncio.CancelledError):
            await worker


def create_app(static_directory: Path | None = None) -> FastAPI:
    application = FastAPI(
        title="ChatPilot AI Agent", version="0.1.0", lifespan=lifespan
    )
    application.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.app_base_url],
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "Idempotency-Key",
            "X-CSRF-Token",
            "X-Request-ID",
        ],
    )

    @application.middleware("http")
    async def request_context(request: Request, call_next):  # type: ignore[no-untyped-def]
        started_at = start_request_timer()
        supplied_id = request.headers.get("X-Request-ID", "")
        request_id = (
            supplied_id[:64]
            if supplied_id.isascii() and supplied_id.replace("-", "").replace("_", "").isalnum()
            else str(uuid4())
        )
        request.state.request_id = request_id
        unsafe_method = request.method in {"POST", "PATCH", "DELETE", "PUT"}
        exempt_path = request.url.path in {
            "/api/auth/login",
            "/api/auth/signup",
            "/api/auth/password-reset/request",
            "/api/auth/password-reset/complete",
            "/api/webhooks/stripe",
            "/api/webhooks/resend",
            "/api/shopify/webhooks/app/uninstalled",
            "/api/shopify/webhooks/privacy",
        }
        if unsafe_method and not exempt_path and request.cookies.get("chatpilot_session"):
            csrf_cookie = request.cookies.get("chatpilot_csrf", "")
            csrf_header = request.headers.get("X-CSRF-Token", "")
            if (
                not csrf_cookie
                or not csrf_header
                or not hmac.compare_digest(csrf_cookie, csrf_header)
            ):
                response = JSONResponse(
                    status_code=403,
                    content={
                        "error": {"code": "csrf_failed", "message": "Request verification failed."}
                    },
                    headers={"X-Request-ID": request_id},
                )
                log_request(
                    request_id, request.method, request.url.path, response.status_code, started_at
                )
                return response
        try:
            response = await call_next(request)
        except Exception:
            if settings.app_env == "test":
                raise
            response = JSONResponse(
                status_code=500,
                content={
                    "error": {"code": "internal_error", "message": "An unexpected error occurred."}
                },
            )
        response.headers["X-Request-ID"] = request_id
        log_request(request_id, request.method, request.url.path, response.status_code, started_at)
        return response

    @application.exception_handler(HTTPException)
    async def http_error_handler(request: Request, exc: HTTPException) -> JSONResponse:
        del request
        detail = (
            exc.detail
            if isinstance(exc.detail, dict)
            else {"code": "request_error", "message": str(exc.detail)}
        )
        return JSONResponse(
            status_code=exc.status_code, content={"error": detail}, headers=exc.headers
        )

    @application.exception_handler(RequestValidationError)
    async def validation_error_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        del request
        details = [{"location": error["loc"], "type": error["type"]} for error in exc.errors()]
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "validation_error",
                    "message": "Input validation failed.",
                    "details": details,
                }
            },
        )

    application.include_router(health_router)
    from app.api.auth import mobile_router as mobile_auth_router
    from app.api.auth import router as auth_router
    from app.api.billing import router as billing_router
    from app.api.channel_accounts import router as channel_accounts_router
    from app.api.channel_oauth import router as channel_oauth_router
    from app.api.conversations import router as conversations_router
    from app.api.email_channels import router as email_channels_router
    from app.api.faqs import router as faqs_router
    from app.api.messages import router as messages_router
    from app.api.meta_webhook import router as meta_webhook_router
    from app.api.platform import router as platform_router
    from app.api.resend_webhook import router as resend_webhook_router
    from app.api.shopify import router as shopify_router
    from app.api.usage import router as usage_router
    from app.api.workspace import router as workspace_router

    application.include_router(auth_router)
    application.include_router(mobile_auth_router)
    application.include_router(billing_router)
    application.include_router(channel_accounts_router)
    application.include_router(channel_oauth_router)
    application.include_router(faqs_router)
    application.include_router(conversations_router)
    application.include_router(workspace_router)
    application.include_router(messages_router)
    application.include_router(meta_webhook_router)
    application.include_router(email_channels_router)
    application.include_router(resend_webhook_router)
    application.include_router(usage_router)
    application.include_router(platform_router)
    application.include_router(shopify_router)

    static_root = static_directory or Path(__file__).resolve().parent / "static"
    public_root = Path(__file__).resolve().parents[2] / "frontend" / "public"

    def serve_public_page(filename: str, title: str) -> FileResponse:
        for directory in (static_root, public_root):
            page = directory / filename
            if page.is_file():
                return FileResponse(page, media_type="text/html")
        raise HTTPException(status_code=404, detail=f"{title} not found")

    @application.get("/privacy", include_in_schema=False)
    def serve_privacy_policy() -> FileResponse:
        return serve_public_page("privacy.html", "Privacy policy")

    @application.get("/data-deletion", include_in_schema=False)
    def serve_data_deletion_instructions() -> FileResponse:
        return serve_public_page("data-deletion.html", "Data deletion instructions")

    @application.get("/terms", include_in_schema=False)
    def serve_terms() -> FileResponse:
        return serve_public_page("terms.html", "Terms of service")

    @application.get("/support", include_in_schema=False)
    def serve_support() -> FileResponse:
        return serve_public_page("support.html", "Support page")

    if (static_root / "index.html").is_file():
        application.mount("/assets", StaticFiles(directory=static_root / "assets"), name="assets")

        def render_frontend() -> HTMLResponse:
            html = (static_root / "index.html").read_text(encoding="utf-8")
            app_key = escape(settings.shopify_client_id or "", quote=True)
            html = html.replace("__SHOPIFY_API_KEY__", app_key)
            return HTMLResponse(html, headers={"Cache-Control": "no-store"})

        @application.get("/", include_in_schema=False)
        def serve_frontend_root() -> HTMLResponse:
            return render_frontend()

        @application.get("/{frontend_path:path}", include_in_schema=False)
        def serve_frontend(frontend_path: str) -> HTMLResponse:
            if frontend_path.startswith("api/") or frontend_path in {"health", "ready"}:
                raise HTTPException(status_code=404, detail="Not found")
            return render_frontend()

    return application


app = create_app()
