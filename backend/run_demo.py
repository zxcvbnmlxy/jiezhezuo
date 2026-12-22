"""Build the two-clip development index and serve it over USB loopback."""
import os
from pathlib import Path


def main():
    import uvicorn

    root = Path(__file__).resolve().parents[1]
    demo = root / "demo"
    build = root / ".codex-build"
    os.environ.setdefault("HF_HOME", str(build / "huggingface"))
    os.environ.setdefault("OMP_NUM_THREADS", "4")
    os.environ["JIEZHEZUO_VISUAL_DEVICE"] = "cpu"
    manifest = demo / "tutorial.json"
    index = build / "demo-index.json"
    os.environ["JIEZHEZUO_TUTORIAL_MANIFEST"] = str(manifest)
    os.environ["JIEZHEZUO_VISUAL_INDEX"] = str(index)

    from backend.build_visual_index import build_index
    from backend.tutorial import load_tutorial_source

    # Rebuild both reference frames so a changed demo never reuses a stale index.
    source = load_tutorial_source(manifest)
    build_index(demo / "references.json", index, "cpu", tutorial=source.tutorial)
    uvicorn.run("backend.main:app", host="127.0.0.1", port=8002)


if __name__ == "__main__":
    main()
