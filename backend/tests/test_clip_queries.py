import unittest
from io import BytesIO

from fastapi import HTTPException, UploadFile
from PIL import Image

from backend.main import query_clips
from backend.retrieval import ClipRetriever, RetrievalUnavailable, VisualMatch, VisualQuery, VisualResult
from backend.tutorial import Intent


class ClipQueryTests(unittest.TestCase):
    def query(
        self,
        intent: Intent | None,
        confirmed_step_id: str | None,
        retriever: ClipRetriever | None = None,
    ):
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
                retriever=retriever,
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

    def test_visual_candidates_use_best_score_and_tutorial_timestamps(self):
        def retrieve(query: VisualQuery) -> VisualResult:
            self.assertEqual((query.tutorial_id, query.video_version), ("demo-assembly", "v1"))
            self.assertEqual(query.photo.image.size, (16, 12))
            self.assertEqual(query.photo.crop.size, (5, 5))
            self.assertEqual(query.photo.point, (8, 6))
            inner, outer, inspect, remove = query.eligible_clip_ids
            return VisualResult(
                tutorial_id=query.tutorial_id,
                video_version=query.video_version,
                status="matched",
                matches=[
                    VisualMatch(clip_id=inner, score=0.4),
                    VisualMatch(clip_id=inspect, score=0.6),
                    VisualMatch(clip_id=outer, score=0.9),
                    VisualMatch(clip_id=outer, score=0.5),
                    VisualMatch(clip_id=remove, score=0.2),
                ],
            )

        response = self.query(None, None, retrieve)

        self.assertEqual((response.retrieval_mode, response.status), ("visual", "matched"))
        self.assertEqual([clip.score for clip in response.candidates], [0.9, 0.6, 0.4])
        first = response.candidates[0]
        self.assertEqual(first.clip_id, "clip-fit-outer-shell")
        self.assertEqual((first.step_id, first.part_id), ("step-10", "part-outer-shell"))
        self.assertEqual((first.start_ms, first.end_ms), (90000, 98000))

    def test_visual_needs_retake_when_index_reports_no_confident_candidates(self):
        def retrieve(query: VisualQuery) -> VisualResult:
            return VisualResult(
                tutorial_id=query.tutorial_id,
                video_version=query.video_version,
                status="need_retake",
                matches=[],
            )

        response = self.query("inspect", None, retrieve)

        self.assertEqual((response.retrieval_mode, response.status), ("visual", "need_retake"))
        self.assertEqual(response.candidates, [])

    def test_visual_rejects_wrong_video_version(self):
        def retrieve(query: VisualQuery) -> VisualResult:
            return VisualResult(
                tutorial_id=query.tutorial_id,
                video_version="v2",
                status="need_retake",
                matches=[],
            )

        with self.assertRaises(HTTPException) as raised:
            self.query("inspect", None, retrieve)
        self.assertEqual(raised.exception.status_code, 502)

    def test_visual_rejects_clip_for_completed_step(self):
        def retrieve(query: VisualQuery) -> VisualResult:
            self.assertEqual(query.intent, "assemble")
            self.assertEqual(query.confirmed_step_id, "step-03")
            self.assertEqual(query.eligible_clip_ids, ("clip-fit-outer-shell",))
            return VisualResult(
                tutorial_id=query.tutorial_id,
                video_version=query.video_version,
                status="matched",
                matches=[VisualMatch(clip_id="clip-install-inner-shaft", score=0.9)],
            )

        with self.assertRaises(HTTPException) as raised:
            self.query("assemble", "step-03", retrieve)
        self.assertEqual(raised.exception.status_code, 502)

    def test_review_is_separate_from_unfinished_steps(self):
        def retrieve(query: VisualQuery) -> VisualResult:
            self.assertEqual(query.reviewable_clip_ids, ("clip-install-inner-shaft",))
            return VisualResult(
                tutorial_id=query.tutorial_id, video_version=query.video_version,
                status="review", matches=[],
                review_clip=VisualMatch(clip_id=query.reviewable_clip_ids[0], score=0.95),
            )

        response = self.query("assemble", "step-03", retrieve)
        self.assertEqual(response.status, "review")
        self.assertEqual(response.candidates, [])
        self.assertEqual(response.review_clip.step_id, "step-03")
        self.assertEqual(response.review_clip.action_name, "安装内轴")

    def test_unfinished_clip_cannot_be_returned_as_review(self):
        def retrieve(query: VisualQuery) -> VisualResult:
            return VisualResult(
                tutorial_id=query.tutorial_id, video_version=query.video_version,
                status="review", matches=[],
                review_clip=VisualMatch(clip_id=query.eligible_clip_ids[0], score=0.95),
            )

        with self.assertRaises(HTTPException) as raised:
            self.query("assemble", "step-03", retrieve)
        self.assertEqual(raised.exception.status_code, 502)

    def test_visual_rejects_non_finite_scores(self):
        def retrieve(query: VisualQuery) -> VisualResult:
            return VisualResult(
                tutorial_id=query.tutorial_id,
                video_version=query.video_version,
                status="matched",
                matches=[VisualMatch(clip_id=query.eligible_clip_ids[0], score=float("nan"))],
            )

        with self.assertRaises(HTTPException) as raised:
            self.query("inspect", None, retrieve)
        self.assertEqual(raised.exception.status_code, 502)

    def test_visual_unavailable_is_retryable(self):
        def retrieve(query: VisualQuery) -> VisualResult:
            raise RetrievalUnavailable("index is loading")

        with self.assertRaises(HTTPException) as raised:
            self.query("assemble", None, retrieve)
        self.assertEqual(raised.exception.status_code, 503)

    def test_completed_query_does_not_call_visual_retriever(self):
        def retrieve(query: VisualQuery) -> VisualResult:
            self.fail("completed query must not run retrieval")

        response = self.query("assemble", "step-10", retrieve)

        self.assertEqual(response.status, "completed")
        self.assertEqual(response.candidates, [])
