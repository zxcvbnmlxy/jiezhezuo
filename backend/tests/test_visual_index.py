import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

from backend.build_visual_index import ReferenceFrame, ReferenceManifest, build_index
from backend.dinov2 import (
    FEATURE_SIZE,
    MODEL_ID,
    MODEL_REVISION,
    PREPROCESSING_VERSION,
    Dinov2Encoder,
    Dinov2Retriever,
    IndexedFrame,
    VisualIndex,
    select_matches,
)
from backend.photos import PreparedPhoto
from backend.retrieval import VisualQuery
from backend.tutorial import demo_tutorial


class VisualRankingTests(unittest.TestCase):
    def test_references_for_same_clip_do_not_create_artificial_tie(self):
        status, matches = select_matches([
            ("clip-first", 0.80), ("clip-first", 0.94), ("clip-first", 0.93), ("clip-second", 0.73),
        ])

        self.assertEqual(status, "matched")
        self.assertEqual([(match.clip_id, match.score) for match in matches], [
            ("clip-first", 0.94), ("clip-second", 0.73),
        ])

    def test_close_scores_for_different_clips_are_ambiguous(self):
        status, matches = select_matches([("clip-first", 0.83), ("clip-second", 0.81)])

        self.assertEqual(status, "ambiguous")
        self.assertEqual(len(matches), 2)

    def test_low_scores_ask_user_to_retake_photo(self):
        self.assertEqual(select_matches([("clip-first", 0.4)]), ("need_retake", []))


class VisualIndexValidationTests(unittest.TestCase):
    def setUp(self):
        vector = [1.0] + [0.0] * (FEATURE_SIZE - 1)
        frame = IndexedFrame(clip_id=demo_tutorial.clips[0].clip_id, whole=vector, crop=vector)
        self.index = VisualIndex(
            format_version=1,
            tutorial_id=demo_tutorial.tutorial_id,
            video_version=demo_tutorial.video_version,
            index_version="test-v1",
            model_id=MODEL_ID,
            model_revision=MODEL_REVISION,
            preprocessing_version=PREPROCESSING_VERSION,
            frames=[frame],
        )

    def test_index_metadata_must_match_runtime(self):
        self.index.validate_for(demo_tutorial)
        invalid = (
            ("video_version", "v2", "视频版本"),
            ("model_revision", "old-revision", "模型权重"),
            ("preprocessing_version", "old-preprocessing", "预处理版本"),
        )
        for field, value, message in invalid:
            with self.subTest(field=field):
                with self.assertRaisesRegex(ValueError, message):
                    self.index.model_copy(update={field: value}).validate_for(demo_tutorial)

    def test_uniform_selected_area_requests_retake_without_running_dinov2(self):
        with Image.new("RGB", (8, 8), "red") as image:
            image.putpixel((7, 7), (0, 0, 0))
            box = (0, 0, 3, 3)
            query = VisualQuery(
                tutorial_id=self.index.tutorial_id,
                video_version=self.index.video_version,
                photo=PreparedPhoto(image, image.crop(box), (1, 1), box),
                intent="assemble",
                confirmed_step_id=None,
                eligible_clip_ids=(self.index.frames[0].clip_id,),
            )
            encoder = Mock(spec=Dinov2Encoder)
            with patch.object(Dinov2Retriever, "_load_vectors"):
                retriever = Dinov2Retriever(self.index, encoder)

            result = retriever(query)

        self.assertEqual(result.status, "need_retake")
        self.assertEqual(result.matches, [])
        encoder.encode.assert_not_called()

    def test_manifest_checks_source_paths_before_loading_model(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "other.png").write_bytes(b"")
            references = root / "references"
            references.mkdir()
            manifest_file = references / "manifest.json"
            frame = ReferenceFrame(clip_id=demo_tutorial.clips[0].clip_id, image="../other.png", x=0.5, y=0.5)
            manifest = ReferenceManifest(
                tutorial_id=demo_tutorial.tutorial_id,
                video_version=demo_tutorial.video_version,
                index_version="test-v1",
                references=[frame],
            )
            manifest_file.write_text(manifest.model_dump_json(), encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "清单目录"):
                build_index(manifest_file, references / "index.json", "cpu")
