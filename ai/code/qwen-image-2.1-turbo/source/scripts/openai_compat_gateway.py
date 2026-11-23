"""OpenAI Images API-compatible adapter for Qwen Image Studio v3.2.

Runs on a separate port (default 8001); forwards to the original Studio gateway
on 127.0.0.1:8000, preserving Studio's generation queue and Web GUI.

Implements a *subset of the Images API*, NOT Chat Completions or Responses.
"""

import asyncio
import logging
import os
import secrets
import time
from io import BytesIO
from typing import Any

import httpx
import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request
from starlette.datastructures import UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from PIL import Image, ImageOps, UnidentifiedImageError
from pydantic import BaseModel, ConfigDict, Field

LOG = logging.getLogger("qwen_image_openai_compat")
STUDIO_URL = os.getenv("QWEN_STUDIO_URL", "http://127.0.0.1:8000").rstrip("/")
MODEL_ID = os.getenv("IMAGE_MODEL_ID", "qwen-image-2.1-turbo")
API_KEY = os.getenv("IMAGE_API_KEY", "")
HOST = os.getenv("OPENAI_COMPAT_HOST", "0.0.0.0")
PORT = int(os.getenv("OPENAI_COMPAT_PORT", "8001"))
DEFAULT_SIZE = "768x768"
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_PIXELS = 40_000_000
ALLOWED_IMAGE_FORMATS = {"PNG", "JPEG", "WEBP"}

app = FastAPI(title="Qwen Image Studio OpenAI Images Compatibility Adapter", version="3.3.0")


class ImageGenerationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model: str | None = None
    prompt: str = Field(min_length=1, max_length=4000)
    n: int = 1
    size: str | None = None
    output_format: str = "png"
    response_format: str | None = None
    quality: str | None = None
    background: str | None = None
    style: str | None = None
    stream: bool | None = None
    user: str | None = None
    safety_identifier: str | None = None


def openai_error(status: int, message: str, *, code: str | None = None, param: str | None = None):
    return JSONResponse(
        status_code=status,
        content={"error": {
            "message": message,
            "type": "authentication_error" if status == 401 else "invalid_request_error" if status < 500 else "api_error",
            "param": param,
            "code": code,
        }},
    )


@app.exception_handler(HTTPException)
async def http_error_handler(_request: Request, exc: HTTPException):
    message = str(exc.detail)
    code = "invalid_api_key" if exc.status_code == 401 else None
    return openai_error(exc.status_code, message, code=code)


@app.exception_handler(RequestValidationError)
async def validation_error_handler(_request: Request, exc: RequestValidationError):
    # Do not echo input payloads (which could include prompts or user identifiers).
    field_names = [str(err.get("loc", ["body"])[-1]) for err in exc.errors()]
    return openai_error(400, f"Invalid request fields: {', '.join(field_names)}")


def require_api_key(request: Request):
    # No anonymous use for the API adapter, even if old Studio Web GUI is open.
    if not API_KEY:
        raise HTTPException(503, "IMAGE_API_KEY is not configured on the adapter server.")
    value = request.headers.get("Authorization", "")
    prefix = "Bearer "
    if not value.startswith(prefix) or not secrets.compare_digest(value[len(prefix):], API_KEY):
        raise HTTPException(401, "Invalid or missing API key.")


def validate_model(model: str | None):
    if model is not None and model != MODEL_ID:
        raise HTTPException(404, f"Model {model!r} not found. Available model: {MODEL_ID}")


def normalized_size(size: str | None) -> str:
    return DEFAULT_SIZE if size in (None, "auto") else size


def validate_options(*, model: str | None, n: int, size: str | None,
                     output_format: str, response_format: str | None,
                     quality: str | None = None, background: str | None = None,
                     style: str | None = None, stream: bool | None = None,
                     input_fidelity: str | None = None) -> str:
    validate_model(model)
    if n != 1:
        raise HTTPException(400, "Only n=1 is supported by the local GPU service.")
    if output_format != "png":
        raise HTTPException(400, "Only output_format='png' is currently supported.")
    if response_format not in (None, "b64_json"):
        raise HTTPException(400, "Only response_format='b64_json' is supported, not URL output.")
    if quality not in (None, "auto"):
        raise HTTPException(400, "quality is not configurable on this Qwen-Turbo backend; omit it or use 'auto'.")
    if background not in (None, "auto"):
        raise HTTPException(400, "Transparent/background editing controls are not supported.")
    if style is not None:
        raise HTTPException(400, "style is not supported; describe your style in prompt instead.")
    if stream not in (None, False):
        raise HTTPException(400, "stream=true is not supported for images.")
    if input_fidelity is not None:
        raise HTTPException(400, "input_fidelity is not supported by this backend.")
    size = normalized_size(size)
    if size not in ("768x768", "1024x1024"):
        raise HTTPException(400, "Supported sizes are 768x768 and (when enabled) 1024x1024.")
    return size


async def forward(path: str, *, json_body: dict | None = None,
                  data: dict | None = None, files: list | None = None) -> dict:
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(650.0, connect=5.0), trust_env=False) as client:
            if json_body is not None:
                response = await client.post(STUDIO_URL + path, json=json_body)
            else:
                response = await client.post(STUDIO_URL + path, data=data, files=files)
    except httpx.TimeoutException as exc:
        LOG.warning("Studio request timed out")
        raise HTTPException(504, "Qwen Studio timed out.") from exc
    except httpx.HTTPError as exc:
        LOG.warning("Studio gateway unreachable: %s", type(exc).__name__)
        raise HTTPException(502, "Cannot connect to Qwen Studio gateway at port 8000.") from exc

    if response.status_code >= 400:
        try:
            error_body = response.json()
            detail = error_body.get("detail", error_body.get("error", "Studio request failed"))
            if isinstance(detail, dict):
                detail = detail.get("message", "Studio request failed")
        except (ValueError, AttributeError):
            detail = "Studio request failed"
        raise HTTPException(response.status_code, str(detail)[:600])
    try:
        body = response.json()
    except ValueError as exc:
        raise HTTPException(502, "Studio returned invalid JSON.") from exc
    if not isinstance(body, dict) or not isinstance(body.get("data"), list) or not body["data"]:
        raise HTTPException(502, "Studio returned no generated images.")
    if not isinstance(body["data"][0], dict) or not body["data"][0].get("b64_json"):
        raise HTTPException(502, "Studio result does not contain b64_json image data.")
    return {
        "created": body.get("created", int(time.time())),
        "data": [{"b64_json": item["b64_json"]} for item in body["data"]],
    }


async def read_upload(upload: UploadFile) -> bytes:
    try:
        raw = await upload.read(MAX_UPLOAD_BYTES + 1)
    finally:
        await upload.close()
    if not raw:
        raise HTTPException(400, "Uploaded image is empty.")
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Image exceeds 20 MiB upload limit.")
    return raw


def inspect_image(raw: bytes) -> tuple[int, int]:
    try:
        with Image.open(BytesIO(raw)) as img:
            if img.format not in ALLOWED_IMAGE_FORMATS:
                raise HTTPException(415, "Input must be PNG, JPEG, or WebP.")
            if img.width * img.height > MAX_PIXELS:
                raise HTTPException(413, "Input image dimensions exceed 40 megapixels.")
            return ImageOps.exif_transpose(img).size
    except HTTPException:
        raise
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, ValueError) as exc:
        raise HTTPException(400, "Invalid input image.") from exc


def openai_mask_to_studio_mask(raw: bytes, required_size: tuple[int, int]) -> bytes:
    """For RGBA: OpenAI transparent area => EDIT; Studio white => EDIT.

    For RGB/grayscale images, accept Studio-style white=edit masks (documented).
    Exact mask geometry is required to avoid accidental positional offsets.
    """
    try:
        with Image.open(BytesIO(raw)) as source:
            if source.format not in ALLOWED_IMAGE_FORMATS:
                raise HTTPException(415, "Mask must be PNG, JPEG, or WebP.")
            if source.width * source.height > MAX_PIXELS:
                raise HTTPException(413, "Mask exceeds 40 megapixels.")
            image = ImageOps.exif_transpose(source)
            if image.size != required_size:
                raise HTTPException(400, "Mask dimensions must exactly match input image dimensions.")
            if image.mode in ("RGBA", "LA") or "transparency" in source.info:
                alpha = image.convert("RGBA").getchannel("A")
                converted = ImageOps.invert(alpha)
            else:
                converted = image.convert("L")
            if not converted.getbbox():
                raise HTTPException(400, "Mask has no editable pixels. For RGBA masks, transparent pixels are edited.")
            stream = BytesIO()
            converted.save(stream, format="PNG")
            return stream.getvalue()
    except HTTPException:
        raise
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, ValueError) as exc:
        raise HTTPException(400, "Invalid mask image.") from exc


@app.get("/health")
async def health():
    try:
        async with httpx.AsyncClient(timeout=6.0, trust_env=False) as client:
            response = await client.get(STUDIO_URL + "/health")
            response.raise_for_status()
            body = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(503, "Studio backend is not ready.") from exc
    return {"status": "ok", "model": MODEL_ID, "backend_status": body.get("status"),
            "allowed_sizes": body.get("allowed_sizes", []), "api_type": "openai-images"}


@app.get("/v1/models", dependencies=[Depends(require_api_key)])
async def list_models():
    return {"object": "list", "data": [{"id": MODEL_ID, "object": "model", "created": 0,
                                        "owned_by": "local"}]}


@app.get("/v1/models/{model_id}", dependencies=[Depends(require_api_key)])
async def get_model(model_id: str):
    validate_model(model_id)
    return {"id": MODEL_ID, "object": "model", "created": 0, "owned_by": "local"}


@app.post("/v1/images/generations", dependencies=[Depends(require_api_key)])
async def generations(req: ImageGenerationRequest):
    size = validate_options(model=req.model, n=req.n, size=req.size,
                            output_format=req.output_format,
                            response_format=req.response_format, quality=req.quality,
                            background=req.background, style=req.style, stream=req.stream)
    return await forward("/v1/images/generations", json_body={
        "prompt": req.prompt, "size": size, "n": 1, "output_format": "png",
    })


@app.post("/v1/images/edits", dependencies=[Depends(require_api_key)])
async def edits(request: Request):
    content_type = request.headers.get("content-type", "")
    if "multipart/form-data" not in content_type.lower():
        raise HTTPException(415, "Only multipart/form-data editing requests are supported.")
    form = await request.form(max_files=4, max_fields=24)
    accepted_fields = {"prompt", "image", "image[]", "mask", "model", "n", "size",
                       "output_format", "response_format", "quality", "background",
                       "input_fidelity", "user", "safety_identifier"}
    extras = set(form.keys()) - accepted_fields
    if extras:
        raise HTTPException(400, f"Unsupported edit parameters: {', '.join(sorted(extras))}")
    prompt = form.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 4000:
        raise HTTPException(400, "prompt must be a non-empty string of at most 4000 characters.")
    images = form.getlist("image") + form.getlist("image[]")
    if len(images) != 1 or not isinstance(images[0], UploadFile):
        raise HTTPException(400, "Provide exactly one source image file in 'image'.")
    try:
        n = int(form.get("n", "1"))
    except (TypeError, ValueError) as exc:
        raise HTTPException(400, "n must be an integer.") from exc
    size = validate_options(model=form.get("model"), n=n, size=form.get("size"),
                            output_format=form.get("output_format", "png"),
                            response_format=form.get("response_format"),
                            quality=form.get("quality"), background=form.get("background"),
                            input_fidelity=form.get("input_fidelity"))
    image_raw = await read_upload(images[0])
    image_size = inspect_image(image_raw)
    mask = form.get("mask")
    if mask is not None and not isinstance(mask, UploadFile):
        raise HTTPException(400, "mask must be an uploaded image file.")
    form_data = {"prompt": prompt, "size": size, "n": "1", "output_format": "png"}
    files = [("image", ("reference.png", image_raw, "application/octet-stream"))]
    if mask is not None:
        mask_raw = await read_upload(mask)
        normalized_mask = openai_mask_to_studio_mask(mask_raw, image_size)
        files.append(("mask", ("mask.png", normalized_mask, "image/png")))
        path = "/v1/images/masked-edits"
    else:
        path = "/v1/images/edits"
    return await forward(path, data=form_data, files=files)


@app.post("/v1/chat/completions", dependencies=[Depends(require_api_key)])
async def unsupported_chat():
    raise HTTPException(501, "This is an Images API model, not a chat model. Use /v1/images/generations or /v1/images/edits.")


@app.post("/v1/responses", dependencies=[Depends(require_api_key)])
async def unsupported_responses():
    raise HTTPException(501, "The Responses API is not implemented. This adapter supports only OpenAI Images API endpoints.")


if __name__ == "__main__":
    # The actual generation lock/queue still lives in the original Studio on port 8000.
    uvicorn.run(app, host=HOST, port=PORT, workers=1, log_level="info")
