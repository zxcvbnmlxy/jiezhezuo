import argparse
from pathlib import Path
from tempfile import NamedTemporaryFile

from pydantic import BaseModel, Field

from backend.dinov2 import (
    MODEL_ID,
    MODEL_REVISION,
    PREPROCESSING_VERSION,
    Dinov2Encoder,
    IndexedFrame,
    VisualIndex,
    tutorial_fingerprint,
    video_fingerprint,
)
from backend.photos import prepare_photo
from backend.tutorial import Identifier, Tutorial, demo_tutorial, read_tutorial_manifest


class ReferenceFrame(BaseModel):
    clip_id: Identifier
    image: str
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)


class ReferenceManifest(BaseModel):
    tutorial_id: Identifier
    video_version: Identifier
    index_version: Identifier
    references: list[ReferenceFrame] = Field(min_length=1)


def build_index(
    manifest_path: Path,
    destination: Path,
    device: str,
    *,
    tutorial: Tutorial = demo_tutorial,
    video_file: Path | None = None,
) -> VisualIndex:
    manifest = ReferenceManifest.model_validate_json(manifest_path.read_text(encoding="utf-8-sig"))
    if (manifest.tutorial_id, manifest.video_version) != (tutorial.tutorial_id, tutorial.video_version):
        raise ValueError("参考帧清单与当前教程或视频版本不一致")
    clip_ids = {clip.clip_id for clip in tutorial.clips}
    manifest_directory = manifest_path.resolve().parent
    output_path = destination.resolve()
    sources = []
    if output_path == manifest_path.resolve():
        raise ValueError("索引文件和参考帧清单须使用不同路径")
    if video_file is not None and output_path == video_file.resolve():
        raise ValueError("索引文件和视频须使用不同路径")
    for reference in manifest.references:
        source = (manifest_directory / reference.image).resolve()
        if not source.is_relative_to(manifest_directory) or not source.is_file():
            raise ValueError(f"找不到清单目录中的参考帧：{reference.image}")
        if source == output_path:
            raise ValueError("索引文件和参考帧须使用不同路径")
        if reference.clip_id not in clip_ids:
            raise ValueError(f"参考帧引用了不存在的片段：{reference.clip_id}")
        sources.append(source)

    encoder = Dinov2Encoder(device, allow_download=True)
    frames = []
    for reference, source in zip(manifest.references, sources, strict=True):
        with source.open("rb") as image_file:
            photo = prepare_photo(image_file, reference.x, reference.y)
        whole, crop = encoder.encode(photo).tolist()
        frames.append(IndexedFrame(clip_id=reference.clip_id, whole=whole, crop=crop))
    index = VisualIndex(
        format_version=1,
        tutorial_id=manifest.tutorial_id,
        video_version=manifest.video_version,
        index_version=manifest.index_version,
        model_id=MODEL_ID,
        model_revision=MODEL_REVISION,
        preprocessing_version=PREPROCESSING_VERSION,
        frames=frames,
        tutorial_sha256=tutorial_fingerprint(tutorial),
        video_sha256=video_fingerprint(video_file) if video_file is not None else None,
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=output_path.parent, delete=False) as file:
        temporary_path = Path(file.name)
    try:
        temporary_path.write_text(index.model_dump_json(), encoding="utf-8")
        temporary_path.replace(output_path)
    finally:
        temporary_path.unlink(missing_ok=True)
    return index


def main() -> None:
    parser = argparse.ArgumentParser(description="用 DINOv2 为已标注参考帧生成片段索引")
    parser.add_argument("manifest", type=Path, help="参考帧清单 JSON")
    parser.add_argument("output", type=Path, help="生成的索引 JSON")
    parser.add_argument("--device", choices=("auto", "cpu", "cuda"), default="auto")
    parser.add_argument("--tutorial-manifest", type=Path, help="与参考帧清单对应的教程资料包 JSON")
    args = parser.parse_args()
    tutorial = demo_tutorial
    video = None
    if args.tutorial_manifest is not None:
        if args.output.resolve() == args.tutorial_manifest.resolve():
            parser.error("索引文件和教程资料包须使用不同路径")
        manifest = read_tutorial_manifest(args.tutorial_manifest)
        if manifest.video_file:
            folder = args.tutorial_manifest.resolve().parent
            relative = Path(manifest.video_file)
            path = (folder / relative).resolve()
            if relative.is_absolute() or not path.is_relative_to(folder):
                parser.error("video_file 必须在资料包目录内")
            if path == args.output.resolve():
                parser.error("索引文件和视频须使用不同路径")
            # An annotator may only have the reference images and a copy of the manifest.
            if path.is_file():
                video = path
        tutorial = Tutorial.model_validate(manifest.model_dump(exclude={"video_file"}))
    index = build_index(args.manifest, args.output, args.device, tutorial=tutorial, video_file=video)
    print(f"已写入 {args.output}，索引 {index.index_version}，参考帧 {len(index.frames)} 张")


if __name__ == "__main__":
    main()
