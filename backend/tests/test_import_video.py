import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from backend.build_visual_index import ReferenceManifest
from backend.dinov2 import FEATURE_SIZE, VisualIndex, load_dinov2_retriever, rank_for_progress
from backend.evaluate_visual import evaluate
from backend.import_video import COLUMNS, ImportSpec, import_video, read_marks
from backend.run_demo import variant_demo
from backend.tutorial import load_tutorial_source
from backend.video_frames import extract_frame, normalize_video


DEMO = Path(__file__).resolve().parents[2] / "demo"
HAS_VIDEO = importlib.util.find_spec("imageio_ffmpeg") is not None


class ImportTests(unittest.TestCase):
    def setUp(self):
        # Exercise the same-volume directory rename used to publish a bundle.
        temp = tempfile.TemporaryDirectory(dir=Path.cwd())
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.table = self.root / "步骤.csv"
        self.spec = ImportSpec(tutorial_id="kit", video_version="v1")
        self.destination = self.root / "kit" / "v1"

    def write(self, rows):
        self.table.write_text(",".join(COLUMNS) + "\n" + rows, encoding="utf-8-sig")

    def run_import(self):
        return import_video(DEMO / "sample.mp4", self.table, self.root, self.spec)

    def test_variant_demo_reuses_only_unchanged_video_and_catalog(self):
        demo = self.root / "demo"
        demo.mkdir()
        video = demo / "sample.mp4"
        table = demo / "variant-steps.csv"
        video.write_bytes(b"sample")
        table.write_bytes(b"catalog")

        def publish(_, __, output, spec):
            (output / spec.tutorial_id / spec.video_version).mkdir(parents=True)

        with patch("backend.import_video.import_video", side_effect=publish) as build:
            original = variant_demo(self.root)
            self.assertEqual(variant_demo(self.root), original)
            build.assert_called_once()
            table.write_bytes(b"updated catalog")
            changed = variant_demo(self.root)
            video.write_bytes(b"updated sample")
            self.assertEqual(len({original, changed, variant_demo(self.root)}), 3)
            self.assertTrue(original.is_dir())

    def test_boundaries_include_start_and_exclude_end(self):
        self.write("轴,插入,501,600,501,0,1\n壳,合盖,5900,6000,5999,1,0")
        self.assertEqual([m.at_ms for m in read_marks(self.table)], [520, 5960])
        self.write("轴,插入,10,40,40,0,1")
        with self.assertRaisesRegex(ValueError, "第 2 行"):
            self.run_import()

    def test_bad_table_rejected_before_encoding(self):
        rows = [
            "", "轴,装,1,2,1,0,0", "轴,装,20,100,41,-0.2,0", "轴,装,20,100,41,NaN,0",
            "轴,装,20,100,41,0.4,", "轴,装,20,100,41,1,1\n盖,合,0,100,50,1,0",
            "轴,装,20,100,19,0,1", "轴,装,20,100,50,0,1,3", " ,装,0,80,45,1,1",
        ]
        with patch("backend.import_video.normalize_video") as encode:
            for row in rows:
                with self.subTest(row=row), self.assertRaises(ValueError):
                    self.write(row)
                    self.run_import()
            encode.assert_not_called()

    def test_version_cannot_overwrite_existing_directory(self):
        self.destination.mkdir(parents=True)
        self.write("轴,装,0,1000,500,0,0")
        with self.assertRaisesRegex(ValueError, "同版本"):
            self.run_import()

    def test_evaluation_uses_declared_intent_and_matching_version(self):
        path = self.root / "cases.json"
        raw = {"batch": "offline", "tutorial_id": "workshop-assembly", "video_version": "v2",
               "cases": [{"image": "test.png", "x": .725, "y": .5, "expected": "clip-fit-outer-shell"}]}
        (self.root / "test.png").write_bytes((DEMO / "mobile/query.png").read_bytes())
        path.write_text(json.dumps(raw), encoding="utf-8")
        with patch("backend.evaluate_visual.load_dinov2_retriever") as load:
            model = load.return_value
            model.ids = ("clip-install-inner-shaft", "clip-fit-outer-shell")
            scene, point = Mock(), Mock()
            scene.tolist.return_value = [.8, .79]
            point.tolist.return_value = [.65, .96]
            model.feature_scores.return_value = (scene, point)
            result = evaluate(DEMO, path)
            self.assertEqual(result["summary"]["scene"]["top1"], 0)
            self.assertEqual(result["summary"]["scene"]["ambiguous"], 1)
            self.assertEqual(result["summary"]["point"]["top1"], 1)
            for key, value in [("intent", "disassemble"), ("video_version", "v8")]:
                path.write_text(json.dumps({**raw, key: value}), encoding="utf-8")
                with self.assertRaises(ValueError):
                    evaluate(DEMO, path)
            load.assert_called_once()

    def test_version_and_id_cannot_be_paths(self):
        for bad in ["../kit", "", "kit/v2", "a.b", "D:\\tmp"]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                ImportSpec(tutorial_id=bad, video_version="v1")

    @unittest.skipUnless(HAS_VIDEO, "requires imageio-ffmpeg")
    def test_actual_last_frame_and_out_of_range(self):
        output = self.root / "手机.mp4"
        length = normalize_video(DEMO / "sample.mp4", output)
        self.assertEqual(length, 6000)
        extract_frame(output, 5960, self.root / "last.png")
        with self.assertRaisesRegex(ValueError, "抽取"):
            extract_frame(output, 6000, self.root / "invalid.png")

    @unittest.skipUnless(HAS_VIDEO, "requires imageio-ffmpeg")
    def test_broken_movie_leaves_no_bundle(self):
        bad = self.root / "broken.mp4"
        bad.write_bytes(b"not-a-video")
        self.write("轴,装,0,1000,500,0,0")
        with self.assertRaisesRegex(ValueError, "无法读取"):
            import_video(bad, self.table, self.root, self.spec)
        self.assertEqual(list(self.destination.parent.iterdir()), [])

    @unittest.skipUnless(HAS_VIDEO, "requires imageio-ffmpeg")
    def test_excess_duration_rejected_before_model(self):
        self.write("轴,安装内轴,0,6001,500,0.25,0.5")
        with patch("backend.build_visual_index.Dinov2Encoder") as model:
            with self.assertRaisesRegex(ValueError, "安装内轴.*6001.*6000"):
                self.run_import()
            model.assert_not_called()
        self.assertFalse(self.destination.exists())

    @unittest.skipUnless(HAS_VIDEO, "requires imageio-ffmpeg")
    def test_frame_selection_cancellation_leaves_no_bundle(self):
        self.write("轴,安装内轴,0,2000,500,,")
        with patch("backend.pick_part.pick_part", side_effect=ValueError("取消")):
            with self.assertRaisesRegex(ValueError, "取消"):
                self.run_import()
        self.assertFalse(self.destination.exists())

    @unittest.skipUnless(HAS_VIDEO, "requires imageio-ffmpeg")
    def test_encoder_error_does_not_publish_partial_bundle(self):
        self.write("轴,安装内轴,0,2000,500,0.25,0.5")
        with patch("backend.build_visual_index.Dinov2Encoder", side_effect=RuntimeError("encoder")):
            with self.assertRaisesRegex(RuntimeError, "encoder"):
                self.run_import()
        self.assertFalse(self.destination.exists())

    @unittest.skipUnless(HAS_VIDEO, "requires imageio-ffmpeg")
    def test_multiple_references_one_step_and_stale_bundle_detection(self):
        self.write("轴,安装,0,2000,500,,\n轴,安装,0,2000,1400,0.26,0.5\n壳,合盖,3000,6000,4500,0.73,0.5")
        vector = [1.0] + [0.0] * (FEATURE_SIZE - 1)
        with patch("backend.build_visual_index.Dinov2Encoder") as model:
            model.return_value.encode.return_value.tolist.return_value = [vector, vector]
            with patch("backend.pick_part.pick_part", return_value=(0.25, 0.5)):
                output = self.run_import()
        source = load_tutorial_source(output / "tutorial.json")
        self.assertEqual(len(source.tutorial.steps), 2)
        frames = ReferenceManifest.model_validate_json((output / "references.json").read_bytes())
        self.assertEqual([f.clip_id for f in frames.references], ["clip-01", "clip-01", "clip-02"])
        self.assertEqual(read_marks(output / "steps.csv")[0].x, 0.25)
        index_file = output / "index.json"
        index = VisualIndex.model_validate_json(index_file.read_bytes())
        index.validate_for(source.tutorial)
        index.validate_video(source.video_file)
        source.video_file.write_bytes(b"swapped")
        with patch("backend.dinov2.Dinov2Encoder") as encoder:
            with self.assertRaisesRegex(ValueError, "视频不一致"):
                load_dinov2_retriever(index_file, source.tutorial, "cpu", video_file=source.video_file)
            source.tutorial.clips[0].end_ms -= 1
            with self.assertRaisesRegex(ValueError, "标注已改变"):
                load_dinov2_retriever(index_file, source.tutorial, "cpu", video_file=source.video_file)
            encoder.assert_not_called()


class ProgressTests(unittest.TestCase):
    def test_completed_target_is_not_replaced_by_unrelated_next_step(self):
        status, next_steps, review = rank_for_progress(
            [("old", .95), ("next", .73), ("old", .85)], {"next"}, {"old"})
        self.assertEqual((status, next_steps, review.clip_id), ("review", [], "old"))

    def test_no_review_of_action_outside_this_intent(self):
        status, next_steps, review = rank_for_progress(
            [("inspect", .98), ("old", .60), ("next", .84)], {"next"}, {"old"})
        self.assertEqual((status, next_steps[0].clip_id, review), ("matched", "next", None))

    def test_close_or_uncertain_results_do_not_override_progress(self):
        for scores in [[("old", .92), ("new", .90)], [("old", .42), ("new", .28)],
                       [("old", .90), ("older", .89), ("new", .75)]]:
            with self.subTest(scores=scores):
                self.assertEqual(rank_for_progress(scores, {"new"}, {"old", "older"}), ("need_retake", [], None))
