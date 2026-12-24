"""Serve the development example or a prebuilt tutorial over USB loopback."""
import argparse
import hashlib
import os
from pathlib import Path


def variant_demo(root: Path) -> Path:
    """Build the bundled example separately from user-imported tutorials and progress."""
    from backend.import_video import ImportSpec, import_video

    video = root / "demo" / "sample.mp4"
    table = root / "demo" / "variant-steps.csv"
    digest = hashlib.sha256(video.read_bytes() + b"\0" + table.read_bytes()).hexdigest()
    spec = ImportSpec(tutorial_id="demo-shaft-options", video_version="v" + digest[:10])
    output = root / ".codex-build" / "demos"
    bundle = output / spec.tutorial_id / spec.video_version
    if not bundle.exists():
        import_video(video, table, output, spec)
    return bundle


def main():
    import uvicorn

    parser = argparse.ArgumentParser(description="启动 Android 教程联调服务")
    source_group = parser.add_mutually_exclusive_group()
    source_group.add_argument("--bundle", type=Path, help="导入工具生成的版本目录")
    source_group.add_argument("--variants", action="store_true", help="演示同形零件和包装编号核对")
    parser.add_argument("--port", type=int, default=8002)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    build = root / ".codex-build"
    os.environ.setdefault("HF_HOME", str(build / "huggingface"))
    os.environ.setdefault("OMP_NUM_THREADS", "4")
    os.environ["JIEZHEZUO_VISUAL_DEVICE"] = "cpu"
    bundle = variant_demo(root) if args.variants else args.bundle
    demo = bundle.resolve() if bundle else root / "demo"
    manifest = demo / "tutorial.json"
    index = demo / "index.json" if bundle else build / "demo-index.json"
    os.environ["JIEZHEZUO_TUTORIAL_MANIFEST"] = str(manifest)
    os.environ["JIEZHEZUO_VISUAL_INDEX"] = str(index)

    from backend.build_visual_index import build_index
    from backend.tutorial import load_tutorial_source

    if bundle:
        if not manifest.is_file() or not index.is_file():
            parser.error("请选择含 tutorial.json 和 index.json 的资料包版本目录")
    else:
        source = load_tutorial_source(manifest)
        build_index(demo / "references.json", index, "cpu",
                    tutorial=source.tutorial, video_file=source.video_file)
    uvicorn.run("backend.main:app", host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
