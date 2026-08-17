import base64
import binascii
import io
import logging
import asyncio
from contextlib import asynccontextmanager
from typing import Annotated, Optional

import uvicorn
from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from PIL import Image, UnidentifiedImageError
from starlette.types import ASGIApp, Receive, Scope, Send

from .config import Settings
from .engine import EngineBusyError, OCREngine
from .models import APIResponse, ErrorResponse, HealthResponse


VERSION = "1.0.0"
logger = logging.getLogger("ddddocr-fastapi")


class APIError(Exception):
    def __init__(self, status_code: int, code: str, message: str):
        self.status_code = status_code
        self.code = code
        self.message = message


class RequestSizeLimitMiddleware:
    def __init__(self, app: ASGIApp, max_bytes: int):
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {key.lower(): value for key, value in scope.get("headers", [])}
        try:
            if int(headers.get(b"content-length", b"0")) > self.max_bytes:
                await self._reject(scope, receive, send)
                return
        except ValueError:
            pass

        received = 0

        async def limited_receive():
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    raise APIError(413, "request_too_large", "Request body is too large")
            return message

        try:
            await self.app(scope, limited_receive, send)
        except APIError as exc:
            response = _error_response(exc)
            await response(scope, receive, send)

    async def _reject(self, scope: Scope, receive: Receive, send: Send) -> None:
        response = _error_response(
            APIError(413, "request_too_large", "Request body is too large")
        )
        await response(scope, receive, send)


def _error_response(exc: APIError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": {"code": exc.code, "message": exc.message}},
    )


async def _read_image(
    upload: Optional[UploadFile], encoded: Optional[str], settings: Settings
) -> bytes:
    if upload is None and not encoded:
        raise APIError(400, "image_required", "An image is required")
    if upload is not None:
        data = await upload.read(settings.max_image_bytes + 1)
    else:
        value = encoded or ""
        if value.startswith("data:"):
            if "," not in value:
                raise APIError(400, "invalid_base64", "Invalid data URI")
            value = value.split(",", 1)[1]
        try:
            data = base64.b64decode(value, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise APIError(400, "invalid_base64", "Image is not valid base64") from exc
    if not data:
        raise APIError(400, "empty_image", "Image is empty")
    if len(data) > settings.max_image_bytes:
        raise APIError(413, "image_too_large", "Image exceeds the configured limit")
    await asyncio.to_thread(_validate_image, data, settings)
    return data


def _validate_image(data: bytes, settings: Settings) -> None:
    try:
        with Image.open(io.BytesIO(data)) as image:
            width, height = image.size
            image.verify()
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise APIError(400, "invalid_image", "Image format is not supported or is corrupt") from exc
    if width <= 0 or height <= 0:
        raise APIError(400, "invalid_image", "Image dimensions are invalid")
    if width > settings.max_image_width or height > settings.max_image_height:
        raise APIError(413, "image_dimensions_too_large", "Image dimensions exceed the configured limit")
    if width * height > settings.max_image_pixels:
        raise APIError(413, "image_pixels_too_large", "Image pixel count exceeds the configured limit")


def create_app(
    settings: Optional[Settings] = None, engine: Optional[OCREngine] = None
) -> FastAPI:
    settings = settings or Settings.from_env()
    logger.setLevel(settings.log_level.upper())
    engine = engine or OCREngine(
        pool_size=settings.model_pool_size,
        queue_timeout_seconds=settings.queue_timeout_seconds,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.ocr_engine = engine
        await engine.start()
        yield
        await engine.close()

    app = FastAPI(
        title="ddddocr-fastapi",
        version=VERSION,
        lifespan=lifespan,
        docs_url="/docs",
        redoc_url=None,
    )
    app.state.ocr_engine = engine
    app.state.settings = settings
    app.add_middleware(RequestSizeLimitMiddleware, max_bytes=settings.max_request_bytes)

    @app.exception_handler(APIError)
    async def api_error_handler(_: Request, exc: APIError):
        return _error_response(exc)

    @app.exception_handler(EngineBusyError)
    async def busy_error_handler(_: Request, exc: EngineBusyError):
        return _error_response(APIError(503, "ocr_busy", str(exc)))

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(_: Request, __: RequestValidationError):
        return _error_response(APIError(422, "validation_error", "Request fields are invalid"))

    @app.exception_handler(Exception)
    async def unexpected_error_handler(_: Request, exc: Exception):
        logger.exception("Unhandled request error", exc_info=exc)
        return _error_response(APIError(500, "internal_error", "Internal server error"))

    @app.get("/health/live", response_model=HealthResponse)
    @app.get("/health", response_model=HealthResponse, include_in_schema=False)
    async def live() -> HealthResponse:
        return HealthResponse(status="ok", version=VERSION)

    @app.get("/health/ready", response_model=HealthResponse)
    async def ready() -> HealthResponse:
        is_ready = bool(engine.ready)
        if not is_ready:
            raise APIError(503, "not_ready", "OCR models are not ready")
        return HealthResponse(status="ok", version=VERSION, ready=True)

    async def classify(
        file: Annotated[Optional[UploadFile], File()] = None,
        image: Annotated[Optional[str], Form()] = None,
        probability: Annotated[bool, Form()] = False,
        charset: Annotated[Optional[str], Form()] = None,
        charsets: Annotated[Optional[str], Form()] = None,
        png_fix: Annotated[bool, Form()] = False,
    ) -> APIResponse:
        data = await _read_image(file, image, settings)
        result = await engine.classify(
            data,
            probability=probability,
            charset=charset or charsets,
            png_fix=png_fix,
        )
        if probability:
            return APIResponse(data={"probability": result})
        return APIResponse(data={"text": str(result)})

    async def slide(
        target_file: Annotated[Optional[UploadFile], File()] = None,
        background_file: Annotated[Optional[UploadFile], File()] = None,
        target: Annotated[Optional[str], Form()] = None,
        background: Annotated[Optional[str], Form()] = None,
        simple_target: Annotated[bool, Form()] = False,
    ) -> APIResponse:
        target_data = await _read_image(target_file, target, settings)
        background_data = await _read_image(
            background_file, background, settings
        )
        result = await engine.slide_match(
            target_data, background_data, simple_target=simple_target
        )
        return APIResponse(data={"match": result})

    async def detect(
        file: Annotated[Optional[UploadFile], File()] = None,
        image: Annotated[Optional[str], Form()] = None,
    ) -> APIResponse:
        data = await _read_image(file, image, settings)
        return APIResponse(data={"boxes": await engine.detect(data)})

    app.add_api_route(
        "/v1/ocr", classify, methods=["POST"], response_model=APIResponse
    )
    app.add_api_route(
        "/ocr", classify, methods=["POST"], response_model=APIResponse, include_in_schema=False
    )
    app.add_api_route(
        "/v1/slide-match", slide, methods=["POST"], response_model=APIResponse
    )
    app.add_api_route(
        "/slide_match", slide, methods=["POST"], response_model=APIResponse, include_in_schema=False
    )
    app.add_api_route(
        "/v1/detection", detect, methods=["POST"], response_model=APIResponse
    )
    app.add_api_route(
        "/detection", detect, methods=["POST"], response_model=APIResponse, include_in_schema=False
    )
    return app


app = create_app()


if __name__ == "__main__":
    runtime = Settings.from_env()
    uvicorn.run(
        "app.main:app",
        host=runtime.host,
        port=runtime.port,
        workers=runtime.workers,
        log_level=runtime.log_level,
    )
