"""Members' pictures: any photo becomes a small square JPEG, shown as a circle where their initial would be."""

import io

from PIL import Image, ImageOps

SIDE = 256                       # plenty for the largest circle, even on a sharp phone screen
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_PIXELS = 25_000_000          # what's decoded at once; the Pi has little memory
FORMATS = ("JPEG", "PNG", "WEBP")
ACCEPT = "image/jpeg,image/png,image/webp"   # for file inputs; iPhones convert their HEIC photos to match


class AvatarError(ValueError):
    """The message is shown to whoever picked the picture."""


def make_avatar(stream) -> bytes:
    """Read an uploaded picture, turn it upright, and crop the middle to a square."""
    data = stream.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise AvatarError(f"That picture is too large. The limit is {MAX_UPLOAD_BYTES // 1024 // 1024} MB.")
    try:
        with Image.open(io.BytesIO(data), formats=FORMATS) as img:
            img.draft("RGB", (SIDE * 2, SIDE * 2))   # JPEGs: decode a smaller version straight away
            if img.width * img.height > MAX_PIXELS:
                raise AvatarError("That picture has too many pixels. Try a smaller one.")
            img = ImageOps.exif_transpose(img).convert("RGBA")
            img = ImageOps.fit(img, (SIDE, SIDE), Image.LANCZOS)
            flat = Image.new("RGB", img.size, "white")   # see-through parts
            flat.paste(img, mask=img.getchannel("A"))
            out = io.BytesIO()
            flat.save(out, "JPEG", quality=85, optimize=True)
            return out.getvalue()
    except AvatarError:
        raise
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise AvatarError("Couldn't read that picture. Use a JPEG, PNG or WebP.")
