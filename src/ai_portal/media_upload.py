"""Server-side image inspection and site-scoped media storage. No remote URLs, no SVG/HTML."""

from __future__ import annotations

import hashlib
import struct
from pathlib import Path

MAX_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_DIMENSION = 8192
MAX_PIXELS = 40_000_000
ALLOWED_MIME = {"image/png", "image/jpeg", "image/webp"}


class MediaRejected(ValueError):
    pass


def _png_size(data: bytes) -> tuple[int, int]:
    if len(data) < 33 or data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        raise MediaRejected("invalid PNG")
    width, height = struct.unpack(">II", data[16:24])
    if b"IEND" not in data[-64:]:
        raise MediaRejected("truncated PNG")
    return width, height


def _jpeg_size(data: bytes) -> tuple[int, int]:
    if len(data) < 4 or data[:2] != b"\xff\xd8":
        raise MediaRejected("invalid JPEG")
    if b"\xff\xd9" not in data[-256:]:
        raise MediaRejected("truncated JPEG")
    offset = 2
    length = len(data)
    while offset + 4 <= length:
        if data[offset] != 0xFF:
            raise MediaRejected("invalid JPEG segment")
        while offset < length and data[offset] == 0xFF:
            offset += 1
        if offset >= length:
            break
        marker = data[offset]
        offset += 1
        if marker in {0xD8, 0xD9} or 0xD0 <= marker <= 0xD7:
            continue
        if offset + 2 > length:
            raise MediaRejected("truncated JPEG")
        segment_length = struct.unpack(">H", data[offset : offset + 2])[0]
        if segment_length < 2 or offset + segment_length > length:
            raise MediaRejected("invalid JPEG segment length")
        if marker in {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}:
            if segment_length < 7:
                raise MediaRejected("invalid JPEG frame")
            height, width = struct.unpack(">HH", data[offset + 3 : offset + 7])
            return width, height
        offset += segment_length
    raise MediaRejected("JPEG dimensions missing")


def _webp_size(data: bytes) -> tuple[int, int]:
    if len(data) < 30 or data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        raise MediaRejected("invalid WebP")
    chunk = data[12:16]
    if chunk == b"VP8X":
        width = 1 + int.from_bytes(data[24:27], "little")
        height = 1 + int.from_bytes(data[27:30], "little")
        return width, height
    if chunk == b"VP8 ":
        if data[23:26] != b"\x9d\x01\x2a":
            raise MediaRejected("invalid WebP frame")
        width = struct.unpack("<H", data[26:28])[0] & 0x3FFF
        height = struct.unpack("<H", data[28:30])[0] & 0x3FFF
        return width, height
    if chunk == b"VP8L":
        if data[20] != 0x2F:
            raise MediaRejected("invalid WebP lossless frame")
        bits = int.from_bytes(data[21:25], "little")
        width = (bits & 0x3FFF) + 1
        height = ((bits >> 14) & 0x3FFF) + 1
        return width, height
    raise MediaRejected("unsupported WebP chunk")


def inspect_image(data: bytes) -> tuple[str, str, int, int]:
    if not isinstance(data, (bytes, bytearray)) or not data:
        raise MediaRejected("empty upload")
    if len(data) > MAX_UPLOAD_BYTES:
        raise MediaRejected("file too large")
    if len(data) < 32:
        raise MediaRejected("file too small")
    if data[:3] in {b"GIF"}:
        raise MediaRejected("unsupported image format")
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        mime, ext, dims = "image/png", ".png", _png_size(bytes(data))
    elif data[:2] == b"\xff\xd8":
        mime, ext, dims = "image/jpeg", ".jpg", _jpeg_size(bytes(data))
    elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        mime, ext, dims = "image/webp", ".webp", _webp_size(bytes(data))
    else:
        raise MediaRejected("only PNG, JPEG and WebP raster images are allowed")
    width, height = dims
    if width <= 0 or height <= 0 or width > MAX_DIMENSION or height > MAX_DIMENSION:
        raise MediaRejected("image dimensions out of range")
    if width * height > MAX_PIXELS:
        raise MediaRejected("image pixel count out of range")
    return mime, ext, width, height


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def store_blob(data_dir: Path, site_id: str, asset_id: str, ext: str, data: bytes) -> str:
    if not ext.startswith(".") or "/" in ext or "\\" in ext or ".." in ext:
        raise MediaRejected("invalid extension")
    relative = Path("media") / site_id / f"{asset_id}{ext}"
    target = data_dir / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(target.suffix + ".tmp")
    temp.write_bytes(data)
    temp.replace(target)
    return relative.as_posix()


VARIANT_WIDTHS = (480, 960, 1280)


def generate_image_variants(
    data_dir: Path,
    site_id: str,
    asset_id: str,
    data: bytes,
    widths: tuple[int, ...] = VARIANT_WIDTHS,
    quality: int = 82,
) -> dict[str, dict[str, object]]:
    """Fully decode with Pillow, strip metadata by re-encoding, and write responsive WebP variants."""
    try:
        from io import BytesIO
        from PIL import Image, ImageOps
    except ImportError:
        return {}
    try:
        with Image.open(BytesIO(data)) as opened:
            opened.load()
            image = ImageOps.exif_transpose(opened)
            if image.mode in {"P", "LA"}:
                image = image.convert("RGBA")
            elif image.mode not in {"RGB", "RGBA"}:
                image = image.convert("RGB")
            original_width, original_height = image.size
            variants: dict[str, dict[str, object]] = {}
            for width in sorted(set(widths)):
                if width >= original_width:
                    continue
                height = max(1, round(original_height * width / original_width))
                resized = image.resize((width, height), Image.Resampling.LANCZOS)
                output = BytesIO()
                resized.save(output, format="WEBP", quality=quality, method=4)
                blob = output.getvalue()
                relative = Path("media") / site_id / f"{asset_id}-{width}.webp"
                target = data_dir / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                temp = target.with_suffix(target.suffix + ".tmp")
                temp.write_bytes(blob)
                temp.replace(target)
                variants[str(width)] = {
                    "path": relative.as_posix(),
                    "width": width,
                    "height": height,
                    "mime": "image/webp",
                    "size": len(blob),
                }
            return variants
    except Exception as exc:
        raise MediaRejected("image decode failed") from exc
