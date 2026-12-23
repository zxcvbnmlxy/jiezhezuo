import unittest
from io import BytesIO
from pathlib import Path

from fastapi import UploadFile
from PIL import Image

from backend.dinov2 import rank_for_progress
from backend.import_video import catalog, read_marks
from backend.main import query_clips
from backend.retrieval import VisualResult
from backend.tutorial import Clip, Part, Step, Tutorial, TutorialSource, check_part_catalog


DEMO = Path(__file__).resolve().parents[2] / "demo"


class PartCatalogTests(unittest.TestCase):
    def test_same_name_different_codes_and_repeated_steps(self):
        first, second, shell = read_marks(DEMO / "variant-steps.csv")
        first.manufacturer_code = "001-a/A"
        second.manufacturer_code = "001-A/A"
        parts = catalog([first, second, shell, first.model_copy(update={"action": "检查短轴"})])
        self.assertEqual([p.manufacturer_code for p in parts.values()], ["001-a/A", "001-A/A", "示例-C03"])
        self.assertNotEqual(parts[first.part_key].part_id, parts[second.part_key].part_id)
        self.assertTrue(all(p.manufacturer_code is None for p in catalog(read_marks(DEMO / "steps.csv")).values()))

    def test_conflicting_specs_and_incomplete_variants_fail_before_import(self):
        a, b, _ = read_marks(DEMO / "variant-steps.csv")
        for change, message in [
            ({"manufacturer_code": a.manufacturer_code}, "不一致"),
            ({"manufacturer_code": None}, "须填写"),
            ({"specification": None}, "须填写"),
            ({"specification": a.specification}, "须有区别"),
            ({"variant_group": None}, "同名零件"),
            ({"variant_group": "另一个组"}, "至少需要"),
        ]:
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, message):
                catalog([a, b.model_copy(update=change)])

    def test_duplicate_manufacturer_code_in_manifest(self):
        with self.assertRaisesRegex(ValueError, "只能对应一个零件"):
            check_part_catalog([Part(part_id=key, name=key, manufacturer_code="007") for key in ("a", "b")])


class PartChoiceTests(unittest.TestCase):
    def setUp(self):
        parts = [
            Part(part_id=f"p-{n}", name="轴", manufacturer_code=f"00{n}/a",
                 specification=f"总长 {n}0 mm", variant_group="内轴")
            for n in range(1, 5)
        ]
        parts.append(Part(part_id="p-5", name="外壳", manufacturer_code="F-05"))
        self.source = TutorialSource(Tutorial(
            tutorial_id="kit", component_id="kit", video_version="v1", video_url=None, parts=parts,
            steps=[Step(step_id=f"s-{n}", name="安装", intent="assemble", part_id=part.part_id)
                   for n, part in enumerate(parts, 1)],
            clips=[Clip(clip_id=f"c-{n}", step_id=f"s-{n}", start_ms=100*n, end_ms=100*n+90)
                   for n in range(1, 6)],
        ))

    def query(self, scores, confirmed=None):
        def retrieve(query):
            status, matches, review = rank_for_progress(
                scores, set(query.eligible_clip_ids), set(query.reviewable_clip_ids), query.variant_groups,
            )
            return VisualResult(tutorial_id="kit", video_version="v1", status=status,
                                matches=matches, review_clip=review)

        with BytesIO() as photo:
            Image.new("RGB", (16, 12)).save(photo, format="PNG")
            uploaded = UploadFile(photo, size=photo.tell())
            photo.seek(0)
            return query_clips(uploaded, .5, .5, "kit", "v1", "assemble", confirmed, retrieve, self.source)

    def test_high_score_for_one_size_never_picks_it_or_limits_siblings_to_top_three(self):
        response = self.query([("c-4", 1.0)])
        self.assertEqual(response.status, "choose_part")
        self.assertEqual(response.candidates, [])
        self.assertIsNone(response.review_clip)
        self.assertEqual([p.part.manufacturer_code for p in response.part_choices],
                         ["001/a", "002/a", "003/a", "004/a"])
        for choice in response.part_choices:
            self.assertEqual([c.part_id for c in choice.clips], [choice.part.part_id])
            self.assertIsNone(choice.clips[0].score)

    def test_progress_does_not_determine_size_or_allow_reconfirming(self):
        for done in range(1, 5):
            with self.subTest(done=done):
                response = self.query([("c-1", .97), ("c-2", .97)], f"s-{done}")
                self.assertEqual(response.status, "choose_part")
                self.assertEqual([p.clips[0].review_only for p in response.part_choices],
                                 [n <= done for n in range(1, 5)])

    def test_low_score_and_completed_queries_do_not_offer_choices(self):
        self.assertEqual(self.query([("c-3", .1)]).status, "need_retake")
        self.assertEqual(self.query([("c-3", 1)], "s-5").status, "completed")

    def test_tie_with_unrelated_shape_requires_retake_instead_of_narrowing_to_sizes(self):
        for confirmed in (None, "s-1", "s-2"):
            response = self.query([("c-1", .97), ("c-2", .97), ("c-5", .96)], confirmed)
            self.assertEqual(response.status, "need_retake")
            self.assertFalse(response.part_choices)
            self.assertFalse(response.candidates)

    def test_single_spec_shows_original_code_and_grouped_runners_cannot_bypass_choice(self):
        response = self.query([("c-5", 1.0), ("c-1", .5)])
        self.assertEqual(response.status, "matched")
        self.assertEqual([c.manufacturer_code for c in response.candidates], ["F-05"])
        self.assertFalse(response.part_choices)
