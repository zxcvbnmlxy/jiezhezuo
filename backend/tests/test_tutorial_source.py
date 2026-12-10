import json
import tempfile
import unittest
from pathlib import Path

from backend.tutorial import demo_tutorial, load_tutorial_source, read_tutorial_manifest


class TutorialSourceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.manifest_dir = self.root / "kit"
        self.manifest_dir.mkdir()
        self.manifest_path = self.manifest_dir / "tutorial.json"

    def write_manifest(self, **fields):
        data = demo_tutorial.model_dump()
        data.update(tutorial_id="workshop-assembly", video_version="v2")
        data.update(fields)
        self.manifest_path.write_text(json.dumps(data), encoding="utf-8-sig")

    def test_local_source_keeps_video_file_out_of_public_tutorial(self):
        movie = self.manifest_dir / "assembly.mp4"
        movie.write_bytes(b"test file")
        self.write_manifest(video_file="assembly.mp4")

        source = load_tutorial_source(self.manifest_path)

        self.assertEqual(source.video_file, movie.resolve())
        self.assertEqual((source.tutorial.tutorial_id, source.tutorial.video_version), ("workshop-assembly", "v2"))
        self.assertIsNone(source.tutorial.video_url)
        self.assertNotIn("video_file", source.tutorial.model_dump())

    def test_remote_video_url_stays_available(self):
        self.write_manifest(video_url="https://example.com/assembly.mp4")

        source = load_tutorial_source(self.manifest_path)

        self.assertIsNone(source.video_file)
        self.assertEqual(source.tutorial.video_url, "https://example.com/assembly.mp4")

    def test_local_file_cannot_escape_bundle_directory(self):
        (self.root / "outside.mp4").write_bytes(b"test file")
        self.write_manifest(video_file="../outside.mp4")

        with self.assertRaisesRegex(ValueError, "资料包目录内"):
            load_tutorial_source(self.manifest_path)

    def test_index_author_can_read_manifest_without_copy_of_video(self):
        self.write_manifest(video_file="not-copied.mp4")

        manifest = read_tutorial_manifest(self.manifest_path)

        self.assertEqual(manifest.video_version, "v2")
        with self.assertRaisesRegex(ValueError, "已有的视频文件"):
            load_tutorial_source(self.manifest_path)

    def test_manifest_rejects_two_video_sources(self):
        self.write_manifest(video_file="assembly.mp4", video_url="https://example.com/assembly.mp4")

        with self.assertRaisesRegex(ValueError, "只能配置"):
            load_tutorial_source(self.manifest_path)
