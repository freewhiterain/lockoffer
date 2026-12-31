from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp

from app import abuse
from app.api.v1.router import api_v1_router
from app.core.config import get_settings
from app.core.http_metrics import HttpMetricsMiddleware
from app.core.job_recovery import lifespan as job_lifespan
from app.core.responses import APIError, error_response, success_response
from app.providers.llm import live_grading_client
from app.services.interview_engine.prepared_audio import prepared_dictations, prepared_readers

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with job_lifespan(app), live_grading_client(settings) as client:
        app.state.live_grading = client
        try:
            yield
        finally:
            app.state.live_grading = None
            await prepared_readers.close()
            await prepared_dictations.close()


class ObservedAPI(FastAPI):
    def build_middleware_stack(self) -> ASGIApp:
        # Capture the final 500 response generated outside normal user middleware, too.
        return HttpMetricsMiddleware(super().build_middleware_stack())


app = ObservedAPI(title="LockOffer API", version="0.1.0", lifespan=lifespan)
app.include_router(api_v1_router, prefix="/api/v1")
app.include_router(abuse.router)
app.add_middleware(abuse.Ingress)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
    allow_headers=[
        "Authorization",
        "Content-Type",
        "X-Request-ID",
        "X-Human-Token",
        "X-Email-Code",
    ],
    expose_headers=["Content-Disposition", "X-Resume-Pages", "X-Request-ID", "Server-Timing"],
)


@app.get("/api/v1/health")
async def health(request: Request) -> dict[str, object]:
    return success_response({"status": "healthy"}, request_id=request.state.request_id)


def _http_error_code(status_code: int) -> int:
    return {
        401: 40101,
        403: 40301,
        404: 40401,
        409: 40901,
    }.get(status_code, 40001 if status_code < 500 else 50001)


@app.exception_handler(APIError)
async def handle_api_error(request: Request, exc: APIError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content=error_response(
            exc.code,
            exc.message,
            data=exc.data,
            request_id=request.state.request_id,
        ),
    )


@app.exception_handler(RequestValidationError)
async def handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    del exc
    return JSONResponse(
        status_code=400,
        content=error_response(
            40001,
            "请求参数无效",
            request_id=request.state.request_id,
        ),
    )


@app.exception_handler(StarletteHTTPException)
async def handle_http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    messages = {
        401: "需要登录或登录状态已失效",
        403: "无权访问该资源",
        404: "请求的资源不存在",
        405: "不支持的请求方法",
    }
    return JSONResponse(
        status_code=exc.status_code,
        content=error_response(
            _http_error_code(exc.status_code),
            messages.get(exc.status_code, "请求失败"),
            request_id=request.state.request_id,
        ),
        headers=getattr(exc, "headers", None),
    )


@app.exception_handler(Exception)
async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    del exc
    return JSONResponse(
        status_code=500,
        content=error_response(
            50001,
            "服务暂时不可用",
            request_id=request.state.request_id,
        ),
    )
