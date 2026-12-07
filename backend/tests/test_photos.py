import unittest
from io import BytesIO

from PIL import Image

from backend.photos import prepare_photo


class PreparePhotoTests(unittest.TestCase):
    def test_point_uses_exif_corrected_photo(self):
        source = Image.new("RGB", (8, 12), "black")
        source.putpixel((0, 0), (255, 0, 0))
        exif = source.getexif()
        exif[274] = 6  # 90 度顺时针显示
        with BytesIO() as file:
            source.save(file, format="PNG", exif=exif)
            file.seek(0)
            prepared = prepare_photo(file, x=1, y=0)

        self.assertEqual(prepared.image.size, (12, 8))
        self.assertEqual(prepared.point, (11, 0))
        self.assertEqual(prepared.crop_box, (9, 0, 12, 3))
        self.assertEqual(prepared.crop.getpixel((2, 0)), (255, 0, 0))

    def test_corner_crop_stays_within_image(self):
        source = Image.new("RGB", (100, 60), "white")
        with BytesIO() as file:
            source.save(file, format="PNG")
            file.seek(0)
            prepared = prepare_photo(file, x=1, y=1)

        self.assertEqual(prepared.point, (99, 59))
        self.assertEqual(prepared.crop_box, (79, 39, 100, 60))
        self.assertEqual(prepared.crop.size, (21, 21))
