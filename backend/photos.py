from dataclasses import dataclass
from math import ceil
from typing import BinaryIO

from PIL import Image, ImageOps


SUPPORTED_FORMATS = ("JPEG", "PNG", "WEBP")
MAX_PHOTO_PIXELS = 30_000_000
CROP_FRACTION = 0.35


class PhotoTooLarge(ValueError):
    """The decoded photo exceeds the pixel allowance."""


@dataclass(frozen=True)
class PreparedPhoto:
    image: Image.Image
    crop: Image.Image
    point: tuple[int, int]
    crop_box: tuple[int, int, int, int]


def prepare_photo(file: BinaryIO, x: float, y: float) -> PreparedPhoto:
    if not (0 <= x <= 1 and 0 <= y <= 1):
        raise ValueError("点位必须在照片范围内")

    with Image.open(file, formats=SUPPORTED_FORMATS) as source:
        if source.width * source.height > MAX_PHOTO_PIXELS:
            raise PhotoTooLarge("照片像素超过 3000 万")
        ImageOps.exif_transpose(source, in_place=True)
        image = source.convert("RGB")

    width, height = image.size
    pixel_x = min(width - 1, int(x * width))
    pixel_y = min(height - 1, int(y * height))
    side = ceil(min(width, height) * CROP_FRACTION)
    left = min(max(0, pixel_x - side // 2), width - side)
    top = min(max(0, pixel_y - side // 2), height - side)
    crop_box = left, top, left + side, top + side
    return PreparedPhoto(image, image.crop(crop_box), (pixel_x, pixel_y), crop_box)
