import unittest
from io import BytesIO

from fastapi import UploadFile
from PIL import Image

from backend.main import query_clips
from backend.tutorial import Intent


class ClipQueryProgressTests(unittest.TestCase):
    def query(self, intent: Intent, confirmed_step_id: str):
        with BytesIO() as photo:
            Image.new("RGB", (16, 12), "white").save(photo, format="PNG")
            uploaded = UploadFile(photo, size=photo.tell())
            photo.seek(0)
            return query_clips(
                photo=uploaded,
                x=0.5,
                y=0.5,
                tutorial_id="demo-assembly",
                video_version="v1",
                intent=intent,
                confirmed_step_id=confirmed_step_id,
            )

    def test_assembly_excludes_confirmed_steps(self):
        response = self.query("assemble", "step-03")

        self.assertEqual(response.status, "ambiguous")
        self.assertEqual([clip.step_id for clip in response.candidates], ["step-10"])

    def test_last_step_returns_completed_without_candidates(self):
        response = self.query("assemble", "step-10")

        self.assertEqual(response.status, "completed")
        self.assertEqual(response.candidates, [])

    def test_inspection_remains_available_after_assembly(self):
        response = self.query("inspect", "step-10")

        self.assertEqual(response.status, "ambiguous")
        self.assertEqual(
            [clip.clip_id for clip in response.candidates], ["clip-inspect-inner-shaft"]
        )
