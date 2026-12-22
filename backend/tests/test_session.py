import unittest
from pathlib import Path

from starlette.requests import Request

from backend.main import app, get_session
from backend.tutorial import demo_source, load_tutorial_source


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.request = Request({
            "type": "http", "scheme": "http", "server": ("localhost", 8002),
            "path": "/api/v1/session", "headers": [], "router": app.router,
        })

    def test_fixture_never_advertises_visual_retrieval(self):
        session = get_session(self.request, demo_source, None)
        self.assertEqual(session.retrieval_mode, "fixture")
        self.assertEqual(session.tutorial, demo_source.tutorial)

    def test_discovery_returns_versioned_video_and_no_local_paths(self):
        source = load_tutorial_source(Path(__file__).resolve().parents[2] / "demo/tutorial.json")
        session = get_session(self.request, source, lambda query: None)
        self.assertEqual(session.retrieval_mode, "visual")
        self.assertEqual(session.tutorial.tutorial_id, "workshop-assembly")
        self.assertEqual(session.tutorial.video_version, "v2")
        self.assertEqual(
            session.tutorial.video_url, "/api/v1/tutorials/workshop-assembly/video?video_version=v2"
        )
        self.assertNotIn("video_file", session.tutorial.model_dump())
        self.assertNotIn(str(source.video_file), session.model_dump_json())
