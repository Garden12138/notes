"""Qwen Image Studio: LAN gateway for sd-server, with 768 and experimental 1024.

Supported routes:
    GET  /                       browser UI
    GET  /health                 sd-server readiness and allowed sizes
    GET  /v1/models              sd-server model listing
    POST /v1/images/generations  text-to-image
    POST /v1/images/edits        one reference-image edit
    POST /v1/images/masked-edits mask-assisted edit

Run with exactly one Uvicorn worker. The process-local FIFO-like semaphore is
not a distributed queue, and requests sent directly to sd-server bypass it.
"""

import asyncio
import json
import logging
import os
from contextlib import asynccontextmanager
from io import BytesIO
from pathlib import Path

import httpx
import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from PIL import Image, ImageOps, UnidentifiedImageError
from pydantic import BaseModel, Field


LOGGER = logging.getLogger("qwen_image_gateway")
BACKEND_URL = os.getenv("SD_SERVER_URL", "http://127.0.0.1:1234").rstrip("/")
WEB_FILE = Path("/mnt/data/ai-inference/web/index.html")
HOST = os.getenv("STUDIO_HOST", "0.0.0.0")
PORT = int(os.getenv("STUDIO_PORT", "8000"))
ENABLE_1024 = os.getenv("ENABLE_1024", "1").strip().lower() in ("1", "true", "yes")
DEFAULT_SIZE = "768x768"
ALLOWED_SIZES = frozenset({DEFAULT_SIZE, "1024x1024"} if ENABLE_1024 else {DEFAULT_SIZE})

MAX_WAITING = 2
QUEUE_WAIT_TIMEOUT = 300
GENERATION_TIMEOUT = 600
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_SOURCE_PIXELS = 40_000_000
MAX_SOURCE_SIDE = 1024
SUPPORTED_INPUT_FORMATS = frozenset({"PNG", "JPEG", "WEBP"})

# Single generation at a time. Keep Uvicorn --workers=1.
_generation_lock = asyncio.Lock()
_admission_lock = asyncio.Lock()
_admitted = 0

SAMPLE_PARAMS = {
    "sample_method": "euler",
    "sample_steps": 8,
    "custom_sigmas": [
        1.0, 0.978453, 0.95418, 0.926626, 0.89508,
        0.845148, 0.704534, 0.414568, 0.0,
    ],
    "guidance": {"txt_cfg": 1.0, "distilled_guidance": 3.5},
}

app = FastAPI(title="Qwen Image Studio", version="3.2.0")


class GenerationRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=4000)
    size: str = DEFAULT_SIZE
    n: int = 1
    output_format: str = "png"


def validate_request(size: str, n: int, output_format: str) -> None:
    if size not in ALLOWED_SIZES:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported size {size!r}; allowed: {', '.join(sorted(ALLOWED_SIZES))}.",
        )
    if n != 1:
        raise HTTPException(status_code=400, detail="Only n=1 is supported.")
    if output_format.lower() != "png":
        raise HTTPException(status_code=400, detail="Only PNG output is supported.")


def encode_prompt(prompt: str, mode: str) -> str:
    prompt = prompt.strip()
    if not prompt:
        raise HTTPException(status_code=400, detail="Prompt cannot be empty.")
    if len(prompt) > 4000:
        raise HTTPException(status_code=400, detail="Prompt is longer than 4000 characters.")
    if "<sd_cpp_extra_args" in prompt.lower() or "</sd_cpp_extra_args" in prompt.lower():
        raise HTTPException(status_code=400, detail="Prompt includes a reserved parameter tag.")
    extra_args = {"sample_params": SAMPLE_PARAMS}
    if mode in ("edit", "masked-edit"):
        extra_args["ref_image_args"] = "preset=qwen"
    if mode == "masked-edit":
        extra_args["image_preprocess"] = [
            "target=mask,filter=nearest-exact",
            "target=ref,index=0,mode=none",
        ]
    return f"{prompt} <sd_cpp_extra_args>{json.dumps(extra_args, separators=(',', ':'))}</sd_cpp_extra_args>"


@asynccontextmanager
async def generation_slot():
    """Bounded admission; hold GPU slot for the entire HTTP backend call."""
    global _admitted
    async with _admission_lock:
        if _admitted >= MAX_WAITING + 1:
            raise HTTPException(status_code=429, detail="Generation queue is full.")
        _admitted += 1

    acquired = False
    try:
        try:
            await asyncio.wait_for(_generation_lock.acquire(), timeout=QUEUE_WAIT_TIMEOUT)
            acquired = True
        except asyncio.TimeoutError as exc:
            raise HTTPException(status_code=504, detail="Queue wait timed out.") from exc
        yield
    finally:
        if acquired:
            _generation_lock.release()
        async with _admission_lock:
            _admitted -= 1


async def backend_post(path: str, *, payload=None, form_data=None, files=None) -> dict:
    timeout = httpx.Timeout(GENERATION_TIMEOUT, connect=5.0)
    try:
        async with httpx.AsyncClient(timeout=timeout, trust_env=False) as client:
            if payload is not None:
                response = await client.post(BACKEND_URL + path, json=payload)
            else:
                response = await client.post(
                    BACKEND_URL + path, data=form_data, files=files,
                )
    except httpx.TimeoutException as exc:
        raise HTTPException(status_code=504, detail="Model request timed out.") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"Cannot reach sd-server: {exc}") from exc

    if response.status_code >= 400:
        LOGGER.warning("sd-server returned HTTP %s", response.status_code)
        raise HTTPException(
            status_code=502,
            detail=f"sd-server returned HTTP {response.status_code}: {response.text[:800]}",
        )
    try:
        body = response.json()
    except ValueError as exc:
        raise HTTPException(status_code=502, detail="sd-server returned invalid JSON.") from exc
    if not isinstance(body, dict) or not body.get("data") or not body["data"][0].get("b64_json"):
        raise HTTPException(status_code=502, detail="sd-server did not return an image.")
    return body


async def read_upload(upload: UploadFile) -> bytes:
    try:
        raw = await upload.read(MAX_UPLOAD_BYTES + 1)
    finally:
        await upload.close()
    if not raw:
        raise HTTPException(status_code=400, detail="Uploaded image is empty.")
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Uploaded image exceeds 20 MiB.")
    return raw


def decode_image(raw: bytes, *, mask: bool = False) -> Image.Image:
    try:
        with Image.open(BytesIO(raw)) as source:
            if source.format not in SUPPORTED_INPUT_FORMATS:
                raise HTTPException(status_code=415, detail="Use PNG, JPEG, or WebP images.")
            if source.width * source.height > MAX_SOURCE_PIXELS:
                raise HTTPException(status_code=413, detail="Image resolution is too large.")
            image = ImageOps.exif_transpose(source)
            if mask:
                # The browser sends black (keep) and white (edit) as RGB PNG.
                # If an RGBA mask is supplied, its alpha is used.
                return image.getchannel("A") if "A" in image.getbands() else image.convert("L")
            has_alpha = "A" in image.getbands() or "transparency" in image.info
            return image.convert("RGBA" if has_alpha else "RGB")
    except HTTPException:
        raise
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="Invalid image file.") from exc


def fit_source(image: Image.Image, *, nearest: bool = False) -> Image.Image:
    if max(image.size) <= MAX_SOURCE_SIDE:
        return image
    ratio = MAX_SOURCE_SIDE / max(image.size)
    target = tuple(max(1, round(v * ratio)) for v in image.size)
    resampling = Image.Resampling.NEAREST if nearest else Image.Resampling.LANCZOS
    return image.resize(target, resampling)


def as_png(image: Image.Image) -> bytes:
    stream = BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def normalize_reference(raw: bytes) -> bytes:
    return as_png(fit_source(decode_image(raw)))


def normalize_reference_mask(image_raw: bytes, mask_raw: bytes) -> tuple[bytes, bytes]:
    """Resize reference and mask once to *identical* coordinates.

    Browser masks are created on a canvas with its longest side <= 1024.
    Resize directly to the exact output reference size to avoid two-pass
    rounding shifts, which matter around hair strands and small details.
    """
    image = decode_image(image_raw)
    mask = decode_image(mask_raw, mask=True)
    target = tuple(image.size)
    if max(image.size) > MAX_SOURCE_SIDE:
        ratio = MAX_SOURCE_SIDE / max(image.size)
        target = tuple(max(1, round(v * ratio)) for v in image.size)
        image = image.resize(target, Image.Resampling.LANCZOS)
    if mask.size != target:
        mask = mask.resize(target, Image.Resampling.NEAREST)
    mask = mask.convert("L").point(lambda value: 255 if value >= 32 else 0)
    if not mask.getbbox():
        raise HTTPException(status_code=400, detail="Mask is empty; paint an edit region first.")
    return as_png(image), as_png(mask)


@app.get("/", include_in_schema=False)
async def web_ui():
    if not WEB_FILE.is_file():
        raise HTTPException(status_code=500, detail="Web UI is missing.")
    return FileResponse(WEB_FILE, headers={"Cache-Control": "no-store"})


@app.get("/health")
async def health():
    try:
        async with httpx.AsyncClient(timeout=5.0, trust_env=False) as client:
            response = await client.get(f"{BACKEND_URL}/v1/models")
            response.raise_for_status()
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=503, detail=f"sd-server unavailable: {exc}") from exc
    return {
        "status": "ok",
        "backend": BACKEND_URL,
        "allowed_sizes": sorted(ALLOWED_SIZES),
        "default_size": DEFAULT_SIZE,
        "max_concurrent_generations": 1,
        "max_waiting_requests": MAX_WAITING,
        "experimental_1024": ENABLE_1024,
    }


@app.get("/v1/models")
async def models():
    try:
        async with httpx.AsyncClient(timeout=10.0, trust_env=False) as client:
            response = await client.get(f"{BACKEND_URL}/v1/models")
            response.raise_for_status()
            return JSONResponse(content=response.json())
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(status_code=503, detail=f"sd-server unavailable: {exc}") from exc


@app.post("/v1/images/generations")
async def generate(request: GenerationRequest):
    validate_request(request.size, request.n, request.output_format)
    payload = {
        "prompt": encode_prompt(request.prompt, mode="generate"),
        "n": 1,
        "size": request.size,
        "output_format": "png",
    }
    async with generation_slot():
        return JSONResponse(content=await backend_post("/v1/images/generations", payload=payload))


@app.post("/v1/images/edits")
async def edit(
    prompt: str = Form(...),
    image: UploadFile = File(...),
    size: str = Form(DEFAULT_SIZE),
    n: int = Form(1),
    output_format: str = Form("png"),
):
    validate_request(size, n, output_format)
    image_png = normalize_reference(await read_upload(image))
    form_data = {
        "prompt": encode_prompt(prompt, mode="edit"),
        "size": size,
        "n": "1",
        "output_format": "png",
    }
    files = [("image[]", ("reference.png", image_png, "image/png"))]
    async with generation_slot():
        return JSONResponse(content=await backend_post(
            "/v1/images/edits", form_data=form_data, files=files,
        ))


@app.post("/v1/images/masked-edits")
async def masked_edit(
    prompt: str = Form(...),
    image: UploadFile = File(...),
    mask: UploadFile = File(...),
    size: str = Form(DEFAULT_SIZE),
    n: int = Form(1),
    output_format: str = Form("png"),
):
    validate_request(size, n, output_format)
    image_png, mask_png = normalize_reference_mask(
        await read_upload(image), await read_upload(mask),
    )
    form_data = {
        "prompt": encode_prompt(prompt, mode="masked-edit"),
        "size": size,
        "n": "1",
        "output_format": "png",
    }
    files = [
        ("image[]", ("reference.png", image_png, "image/png")),
        ("mask", ("mask.png", mask_png, "image/png")),
    ]
    async with generation_slot():
        return JSONResponse(content=await backend_post(
            "/v1/images/edits", form_data=form_data, files=files,
        ))


if __name__ == "__main__":
    # Must be a single worker: queue/lock are process-local.
    uvicorn.run(app, host=HOST, port=PORT, log_level="info", workers=1)
