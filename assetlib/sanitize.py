"""Safe handling of merchant-uploaded pictures.

SVG: parsed and rebuilt from an allow-list of drawing elements and attributes, so
scripts, event handlers, external references, <foreignObject>, entities and
CSS url() are dropped. Raster images are re-encoded (which strips anything
hidden in the file) and shrunk to at most MAX_SIDE pixels.
"""
from __future__ import annotations

import io
import re
import xml.etree.ElementTree as ET

MAX_BYTES = 2 * 1024 * 1024
MAX_SIDE = 1024
SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"

ALLOWED_TAGS = {
    "svg", "g", "path", "rect", "circle", "ellipse", "line", "polyline", "polygon", "text", "tspan", "title", "desc",
    "defs", "lineargradient", "radialgradient", "stop", "clippath", "mask", "use", "symbol",
}
ALLOWED_ATTRS = {
    "viewbox", "width", "height", "x", "y", "x1", "x2", "y1", "y2", "cx", "cy", "r", "rx", "ry", "d", "points",
    "fill", "fill-opacity", "fill-rule", "stroke", "stroke-width", "stroke-linecap", "stroke-linejoin",
    "stroke-dasharray", "stroke-opacity", "stroke-miterlimit", "opacity", "transform", "id", "class",
    "offset", "stop-color", "stop-opacity", "gradientunits", "gradienttransform", "clip-path", "clip-rule", "mask",
    "font-family", "font-size", "font-weight", "text-anchor", "dominant-baseline", "preserveaspectratio",
    "href", "role", "aria-label", "xmlns", "version", "fx", "fy", "spreadmethod", "patternunits", "letter-spacing",
}
_BAD_VALUE = re.compile(r"javascript:|data:(?!image/(png|jpeg|webp);base64,)|expression\(|@import", re.I)
_URL_REF = re.compile(r"url\(\s*['\"]?\s*(?!#)", re.I)


class UnsafeUpload(ValueError):
    pass


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def clean_svg(data: bytes) -> bytes:
    if len(data) > MAX_BYTES:
        raise UnsafeUpload("Picture is larger than 2 MB.")
    text = data.decode("utf-8", errors="strict") if isinstance(data, bytes) else data
    if re.search(r"<!DOCTYPE|<!ENTITY", text, re.I):
        raise UnsafeUpload("SVG files with DOCTYPE or ENTITY declarations are not accepted.")
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise UnsafeUpload("This is not a valid SVG file.") from exc
    if _local(root.tag) != "svg":
        raise UnsafeUpload("This is not an SVG file.")

    def rebuild(el):
        name = _local(el.tag)
        if name not in ALLOWED_TAGS:
            return None
        out = ET.Element(f"{{{SVG_NS}}}{name}")
        for k, v in el.attrib.items():
            key = _local(k)
            if key not in ALLOWED_ATTRS or key.startswith("on"):
                continue
            if _BAD_VALUE.search(v) or _URL_REF.search(v):
                continue
            if key == "href" and not v.startswith("#"):
                continue
            out.set(f"{{{XLINK_NS}}}href" if key == "href" and k.startswith("{" + XLINK_NS) else key, v)
        out.text = el.text if name in ("text", "tspan", "title", "desc") else None
        for child in el:
            c = rebuild(child)
            if c is not None:
                c.tail = None
                out.append(c)
        return out

    ET.register_namespace("", SVG_NS)
    ET.register_namespace("xlink", XLINK_NS)
    cleaned = rebuild(root)
    return ET.tostring(cleaned, encoding="utf-8")


def clean_raster(data: bytes) -> tuple[bytes, str]:
    """Return (webp bytes, 'webp'). Raises UnsafeUpload if it is not a readable picture."""
    if len(data) > 8 * MAX_BYTES:
        raise UnsafeUpload("Picture is larger than 16 MB.")
    from PIL import Image, ImageOps, UnidentifiedImageError

    try:
        img = Image.open(io.BytesIO(data))
        img.verify()
        img = Image.open(io.BytesIO(data))
        img = ImageOps.exif_transpose(img)
    except (UnidentifiedImageError, OSError, SyntaxError) as exc:
        raise UnsafeUpload("This file is not a picture we can read.") from exc
    if img.width * img.height > 50_000_000:
        raise UnsafeUpload("Picture dimensions are too large.")
    img.thumbnail((MAX_SIDE, MAX_SIDE))
    if img.mode not in ("RGB", "RGBA"):
        img = img.convert("RGBA" if "A" in img.getbands() else "RGB")
    buf = io.BytesIO()
    img.save(buf, "WEBP", quality=82, method=4)
    return buf.getvalue(), "webp"
