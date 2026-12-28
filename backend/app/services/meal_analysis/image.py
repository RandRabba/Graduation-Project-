"""In-memory meal photo preparation (Meal Analysis, Phase 2). Adapted from Mama (lib/claude_service.py).

    with prepared_image(raw_bytes, max_edge=..., max_upload_bytes=..., max_pixels=...) as image:
        ... image.data / image.media_type ...
    # afterwards the JPEG buffer is wiped and every Pillow image is closed

PRIVACY: the photo only ever exists in memory. Nothing here writes a file, uses a temporary file, caches, hashes or
logs the image. The prepared copy is held in a ``bytearray`` that is overwritten with zeros when the ``with`` block
ends (also on errors). Re-encoding as JPEG removes EXIF metadata such as GPS position and camera details before the
image is sent to Claude. (The caller's own ``bytes`` object is immutable and cannot be wiped here; the caller only
has to drop its reference.)
"""
from __future__ import annotations

import io
from contextlib import contextmanager
from dataclasses import dataclass, field

from PIL import Image, ImageOps, UnidentifiedImageError

# The API accepts images up to 5 MB (base64); keep the JPEG below 3.75 MB so its base64 form stays under that.
MAX_SENT_BYTES = 3_750_000
ACCEPTED_FORMATS = frozenset({"JPEG", "PNG", "WEBP"})
JPEG_QUALITY = 90


class ImageProcessingError(ValueError):
    """The upload is not a usable meal photo. ``message`` is safe to show to the user (it never contains image data)."""

    def __init__(self, message: str, *, too_large: bool = False):
        super().__init__(message)
        self.message = message
        self.too_large = too_large


@dataclass
class PreparedImage:
    """The re-encoded JPEG sent to Claude. Valid only inside ``prepared_image``; never stored."""
    _buffer: bytearray = field(repr=False)
    media_type: str
    original_size: tuple[int, int]
    sent_size: tuple[int, int]
    original_format: str
    resized: bool

    @property
    def data(self) -> bytes:
        if not self._buffer:
            raise ImageProcessingError("the prepared image has already been released")
        return bytes(self._buffer)

    @property
    def released(self) -> bool:
        return not self._buffer

    def release(self) -> None:
        for i in range(len(self._buffer)):
            self._buffer[i] = 0
        self._buffer.clear()

    def describe(self) -> dict:
        """Technical facts only (sizes, format) - no content, no hash."""
        return {"original_size": list(self.original_size), "sent_size": list(self.sent_size),
                "original_format": self.original_format, "resized": self.resized}

    def __repr__(self) -> str:       # never shows bytes
        return f"PreparedImage({self.media_type}, {self.sent_size[0]}x{self.sent_size[1]})"


def _prepare(raw, max_edge: int, max_upload_bytes: int, max_pixels: int, opened: list) -> PreparedImage:
    if not isinstance(raw, (bytes, bytearray, memoryview)):
        raise ImageProcessingError("The upload is not image data.")
    if not raw:
        raise ImageProcessingError("The image is empty.")
    if len(raw) > max_upload_bytes:
        raise ImageProcessingError("The image file is too large.", too_large=True)
    source = io.BytesIO(raw)
    try:
        try:
            img = Image.open(source)
            opened.append(img)
            if img.format not in ACCEPTED_FORMATS:
                raise ImageProcessingError("Unsupported image format. Use JPEG, PNG or WebP.")
            w, h = img.size
            if w <= 0 or h <= 0 or w * h > max_pixels:
                raise ImageProcessingError("The image dimensions are too large.", too_large=True)
            img.load()
        except ImageProcessingError:
            raise
        except (UnidentifiedImageError, OSError, ValueError, SyntaxError, Image.DecompressionBombError,
                Image.DecompressionBombWarning):
            raise ImageProcessingError("The file is not a readable image.") from None
        original_format, original_size = img.format, img.size

        work = ImageOps.exif_transpose(img)
        if work is not img:
            opened.append(work)
        if work.mode in ("RGBA", "LA") or (work.mode == "P" and "transparency" in work.info):
            rgba = work.convert("RGBA")
            opened.append(rgba)
            flat = Image.new("RGB", rgba.size, (255, 255, 255))
            opened.append(flat)
            flat.paste(rgba, mask=rgba.getchannel("A"))
            work = flat
        elif work.mode != "RGB":
            work = work.convert("RGB")
            opened.append(work)
        resized = max(work.size) > max_edge
        if resized:
            work = work.copy()
            opened.append(work)
            work.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)

        quality = JPEG_QUALITY
        while True:
            out = io.BytesIO()
            work.save(out, format="JPEG", quality=quality, optimize=True)   # no exif= -> metadata dropped
            buffer = bytearray(out.getbuffer())
            out.close()
            if len(buffer) <= MAX_SENT_BYTES or quality <= 50:
                break
            buffer[:] = b"\0" * len(buffer)
            quality -= 10
        if len(buffer) > MAX_SENT_BYTES:
            buffer[:] = b"\0" * len(buffer)
            raise ImageProcessingError("The image is too large even after compression.", too_large=True)
        return PreparedImage(buffer, "image/jpeg", original_size, work.size, original_format, resized)
    finally:
        source.close()


@contextmanager
def prepared_image(raw, *, max_edge: int, max_upload_bytes: int, max_pixels: int):
    """Decode, apply EXIF orientation, limit the long edge and re-encode as JPEG - in memory only.
    Raises ImageProcessingError for anything that is not a usable JPEG/PNG/WebP photo."""
    opened: list = []
    image = None
    try:
        image = _prepare(raw, max_edge, max_upload_bytes, max_pixels, opened)
        yield image
    finally:
        if image is not None:
            image.release()
        for img in opened:
            try:
                img.close()
            except Exception:       # closing must never hide the original error
                pass
        opened.clear()
