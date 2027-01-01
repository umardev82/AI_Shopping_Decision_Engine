"""Virtual try-on: photo checks, private storage, signed links and provider adapters."""
import asyncio
import base64
import io
import uuid
from pathlib import Path
from typing import Protocol

import httpx
from itsdangerous import BadSignature, URLSafeTimedSerializer
from PIL import Image, ImageDraw, ImageOps

from app.core.config import get_settings
from app.core.errors import AppError, ProviderError

MAX_UPLOAD = 7 * 1024 * 1024  # provider limit per image
LINK_SECONDS = 300
FORMATS = {"JPEG", "PNG", "WEBP"}
Image.MAX_IMAGE_PIXELS = 40_000_000


def clean_photo(data: bytes) -> bytes:
    """Decode and re-encode. This proves the file is an image and drops EXIF, GPS and any appended payload."""
    if len(data) > MAX_UPLOAD:
        raise AppError("invalid_input", "The photo is over 7 MB.", 413)
    try:
        im = Image.open(io.BytesIO(data))
        if im.format not in FORMATS:
            raise AppError("invalid_input", "Please upload a JPG, PNG or WebP photo.", 415)
        im.load()
    except AppError:
        raise
    except Exception as e:  # Pillow raises many types on hostile input
        raise AppError("invalid_input", "This file is not a readable photo.", 415) from e
    im = ImageOps.exif_transpose(im).convert("RGB")
    if min(im.size) < 256:
        raise AppError("invalid_input", "The photo is too small. Use at least 256 pixels on each side.")
    im.thumbnail((1600, 1600))
    out = io.BytesIO()
    im.save(out, "JPEG", quality=90)
    return out.getvalue()


def save_private(data: bytes) -> str:
    d = get_settings().private_storage_dir
    d.mkdir(parents=True, exist_ok=True)
    name = f"{uuid.uuid4().hex}.jpg"
    (d / name).write_bytes(data)
    return name


def private_path(name: str) -> Path:
    return get_settings().private_storage_dir / Path(name).name


def delete_private(name: str | None) -> None:
    if name:
        private_path(name).unlink(missing_ok=True)


def _signer():
    return URLSafeTimedSerializer(get_settings().secret_key, salt="tryon-link")


def sign_link(job_id, kind: str) -> str:
    return f"/api/try-on/{job_id}/image?token={_signer().dumps([str(job_id), kind])}"


def verify_link(token: str, job_id) -> str:
    try:
        jid, kind = _signer().loads(token, max_age=LINK_SECONDS)
    except (BadSignature, ValueError) as e:
        raise AppError("forbidden", "This link has expired.", 403) from e
    if jid != str(job_id) or kind not in ("input", "output"):
        raise AppError("forbidden", "This link is not valid.", 403)
    return kind


class TryonProvider(Protocol):
    name: str
    is_mock: bool

    async def render(self, person: bytes, product: bytes | None, category: str, color: str | None) -> bytes: ...


RGB = {"navy": (34, 49, 95), "black": (29, 30, 34), "white": (239, 239, 235), "offwhite": (232, 224, 203), "maroon": (123, 33, 49),
       "pink": (229, 139, 178), "green": (20, 119, 90), "blue": (110, 170, 215), "yellow": (201, 154, 31), "beige": (216, 199, 168),
       "red": (190, 50, 50), "grey": (139, 144, 154), "brown": (110, 69, 39)}


class MockTryon:
    """Draws a flat garment shape on the photo. It shows the flow, not a real try-on, and says so on the image."""
    name, is_mock = "mock", True

    async def render(self, person, product, category, color):
        return await asyncio.to_thread(self._draw, person, category, color)

    def _draw(self, person: bytes, category: str, color: str | None) -> bytes:
        im = Image.open(io.BytesIO(person)).convert("RGBA")
        w, h = im.size
        layer = Image.new("RGBA", im.size)
        d = ImageDraw.Draw(layer)
        top, bot = (.52, .95) if category == "trousers" else (.27, .85 if category in ("kurta", "womens_suit", "dress") else .62)
        pts = [(.36, top), (.64, top), (.8, top + .16), (.72, top + .2), (.68, top + .14), (.7, bot), (.3, bot), (.32, top + .14), (.28, top + .2), (.2, top + .16)]
        if category == "trousers":
            pts = [(.35, top), (.65, top), (.68, bot), (.53, bot), (.5, top + .14), (.47, bot), (.32, bot)]
        d.polygon([(x * w, y * h) for x, y in pts], fill=(*RGB.get(color or "", (120, 120, 130)), 215))
        bar = max(28, h // 18)
        d.rectangle([0, h - bar, w, h], fill=(10, 12, 20, 215))
        d.text((10, h - bar + bar // 4), "DEMO DRAWING - NOT AN AI RESULT", fill="white", font_size=max(12, bar // 2))
        out = io.BytesIO()
        Image.alpha_composite(im, layer).convert("RGB").save(out, "JPEG", quality=88)
        return out.getvalue()


class GoogleTryon:
    name, is_mock = "google/virtual-try-on-001", False

    def __init__(self, project: str, region: str):
        self.url = (f"https://{region}-aiplatform.googleapis.com/v1/projects/{project}/locations/{region}"
                    "/publishers/google/models/virtual-try-on-001:predict")

    def _token(self) -> str:
        import google.auth
        from google.auth.transport.requests import Request
        creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
        creds.refresh(Request())
        return creds.token

    async def render(self, person, product, category, color):
        if not product:
            raise ProviderError("extraction_failed", "no product image")

        def enc(b: bytes) -> dict:
            return {"image": {"bytesBase64Encoded": base64.b64encode(b).decode()}}
        try:
            token = await asyncio.to_thread(self._token)
        except Exception as e:
            raise ProviderError("provider_auth_failed", "google") from e
        body = {"instances": [{"personImage": enc(person), "productImages": [enc(product)]}], "parameters": {"sampleCount": 1}}
        try:
            async with httpx.AsyncClient(timeout=90) as c:
                r = await c.post(self.url, json=body, headers={"Authorization": f"Bearer {token}"})
        except httpx.TimeoutException as e:
            raise ProviderError("provider_timeout", "google") from e
        except httpx.HTTPError as e:
            raise ProviderError("connection_failed", "google") from e
        if r.status_code != 200:
            raise ProviderError("provider_error", f"google {r.status_code}")
        preds = r.json().get("predictions") or []
        if not preds or not preds[0].get("bytesBase64Encoded"):
            raise ProviderError("no_output", "google returned no image")
        return base64.b64decode(preds[0]["bytesBase64Encoded"])


def get_tryon_provider() -> TryonProvider:
    s = get_settings()
    return GoogleTryon(s.google_cloud_project, s.google_cloud_region) if s.tryon_provider == "google" else MockTryon()
