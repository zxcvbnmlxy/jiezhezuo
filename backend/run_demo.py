"""Serve the development example or a prebuilt tutorial over USB loopback."""
import argparse
import os
from pathlib import Path


def main():
    import uvicorn

    parser = argparse.ArgumentParser(description="启动 Android 教程联调服务")
    parser.add_argument("--bundle", type=Path, help="导入工具生成的版本目录")
    parser.add_argument("--port", type=int, default=8002)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    demo = args.bundle.resolve() if args.bundle else root / "demo"
    build = root / ".codex-build"
    os.environ.setdefault("HF_HOME", str(build / "huggingface"))
    os.environ.setdefault("OMP_NUM_THREADS", "4")
    os.environ["JIEZHEZUO_VISUAL_DEVICE"] = "cpu"
    manifest = demo / "tutorial.json"
    index = demo / "index.json" if args.bundle else build / "demo-index.json"
    os.environ["JIEZHEZUO_TUTORIAL_MANIFEST"] = str(manifest)
    os.environ["JIEZHEZUO_VISUAL_INDEX"] = str(index)

    from backend.build_visual_index import build_index
    from backend.tutorial import load_tutorial_source

    if args.bundle:
        if not manifest.is_file() or not index.is_file():
            parser.error("请选择含 tutorial.json 和 index.json 的资料包版本目录")
    else:
        source = load_tutorial_source(manifest)
        build_index(demo / "references.json", index, "cpu",
                    tutorial=source.tutorial, video_file=source.video_file)
    uvicorn.run("backend.main:app", host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
