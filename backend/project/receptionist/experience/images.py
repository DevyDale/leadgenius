"""
Images for the public page (logo, cover, catalogue photos).

* Only JPEG, PNG and WebP, checked by actually decoding the file with Pillow
  (not by name or claimed type), at most 5 MB and 40 megapixels.
* Every image is re-encoded: EXIF/GPS metadata and anything that is not image
  data (polyglot payloads, scripts appended to the file) are dropped, and it is
  scaled down to at most 2000 px on the long side. SVG is refused (it can
  carry script).
* Stored outside MEDIA_ROOT under a random name; served only by
  /api/public/images/<id>/ while what it belongs to is public
  (experience/public.py), with nosniff and a long cache.
"""
import io

from django.core.files.base import ContentFile

MAX_BYTES = 5 * 1024 * 1024
MAX_PIXELS = 40_000_000
MAX_SIDE = 2000
MAX_ITEM_IMAGES = 8
FORMATS = {'JPEG': ('image/jpeg', 'JPEG'), 'PNG': ('image/png', 'PNG'), 'WEBP': ('image/webp', 'WEBP')}


class ImageError(ValueError):
    pass


def process(content):
    """(bytes, content_type, width, height) of the cleaned image, or ImageError."""
    from PIL import Image, ImageOps, UnidentifiedImageError
    if not content:
        raise ImageError('Choose an image file.')
    if len(content) > MAX_BYTES:
        raise ImageError('Images must be 5 MB or smaller.')
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    try:
        probe = Image.open(io.BytesIO(content))
        fmt = probe.format
        probe.verify()
        image = Image.open(io.BytesIO(content))
        image.load()
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError, SyntaxError):
        raise ImageError('That file is not a JPEG, PNG or WebP image.')
    if fmt not in FORMATS:
        raise ImageError('Use a JPEG, PNG or WebP image.')
    image = ImageOps.exif_transpose(image)
    image.thumbnail((MAX_SIDE, MAX_SIDE))
    content_type, save_as = FORMATS[fmt]
    if save_as == 'JPEG' and image.mode not in ('RGB', 'L'):
        image = image.convert('RGB')
    if save_as in ('PNG', 'WEBP') and image.mode not in ('RGB', 'RGBA', 'L', 'LA', 'P'):
        image = image.convert('RGBA')
    out = io.BytesIO()
    options = {'quality': 85, 'optimize': True} if save_as in ('JPEG', 'WEBP') else {'optimize': True}
    image.save(out, save_as, **options)     # no exif= / pnginfo=: metadata is not copied
    return out.getvalue(), content_type, image.width, image.height


def store(business, role, upload, user, entry=None, alt_text=''):
    from ..models import PublicImage
    data, content_type, width, height = process(upload.read(MAX_BYTES + 1) if hasattr(upload, 'read') else upload)
    row = PublicImage(business=business, role=role, entry=entry, content_type=content_type, width=width,
                      height=height, size=len(data), alt_text=(alt_text or '')[:200], created_by=user,
                      position=(entry.images.count() if entry is not None else 0))
    row.file.save('image', ContentFile(data), save=False)
    row.save()
    return row


def delete(row):
    if row.file:
        row.file.delete(save=False)
    row.delete()
