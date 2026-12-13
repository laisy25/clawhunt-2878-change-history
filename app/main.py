"""应用入口：统一信封、请求 id 中间件、健康检查与 CRM 路由。"""
from __future__ import annotations

import json
import uuid

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.context import normalize_request_id, request_id_ctx
from app.core.envelope import AppError, ok
from app.core.settings import app_env
from crm.companies.api import router as companies_router

app = FastAPI(title="CRM 变更历史服务", version="0.1.0")


def _jsonable_errors(errors: list[dict]) -> list[dict]:
    """把 pydantic 的 errors() 转成可 JSON 序列化的结构。

    pydantic v2 会把校验器里抛出的原始异常放进 ctx["error"]，直接塞进 JSONResponse
    会让响应序列化失败（变成纯文本 500）。这里统一 default=str 兜住。
    """
    return json.loads(json.dumps(errors, default=str, ensure_ascii=False))


@app.middleware("http")
async def request_id_middleware(request: Request, call_next):
    request_id = normalize_request_id(request.headers.get("X-Request-Id")) or uuid.uuid4().hex
    request.state.request_id = request_id
    token = request_id_ctx.set(request_id)
    try:
        response = await call_next(request)
    finally:
        request_id_ctx.reset(token)
    response.headers["X-Request-Id"] = request_id
    return response


@app.exception_handler(AppError)
async def app_error_handler(_: Request, exc: AppError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content=exc.to_body())


@app.exception_handler(RequestValidationError)
async def validation_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content={
            "success": False,
            "data": None,
            "error": {"code": "VALIDATION_ERROR", "message": "参数校验失败", "details": _jsonable_errors(exc.errors())},
        },
    )


@app.exception_handler(StarletteHTTPException)
async def http_error_handler(_: Request, exc: StarletteHTTPException) -> JSONResponse:
    code = {404: "NOT_FOUND", 403: "FORBIDDEN", 401: "UNAUTHENTICATED", 409: "INVALID_STATE"}.get(
        exc.status_code, "HTTP_ERROR"
    )
    return JSONResponse(
        status_code=exc.status_code,
        content={"success": False, "data": None, "error": {"code": code, "message": str(exc.detail)}},
    )


@app.exception_handler(Exception)
async def unhandled_error_handler(_: Request, exc: Exception) -> JSONResponse:
    """兜底：未预期异常也必须回统一信封，不能漏出纯文本 500。"""
    return JSONResponse(
        status_code=500,
        content={
            "success": False,
            "data": None,
            "error": {"code": "INTERNAL_ERROR", "message": "服务内部错误"},
        },
    )


@app.get("/health")
def health() -> dict:
    return ok({"status": "ok", "env": app_env()})


@app.get("/api/_ping")
def ping() -> dict:
    return ok({"pong": True})


app.include_router(companies_router)
