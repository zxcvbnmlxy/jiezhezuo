"""Create a complete versioned tutorial from a local recording and a short action table."""
import argparse
import csv
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from backend.build_visual_index import ReferenceFrame, ReferenceManifest, build_index
from backend.photos import prepare_photo
from backend.tutorial import (
    Clip, Identifier, Intent, Part, PartText, Step, TutorialManifest, check_part_catalog, load_tutorial_source,
)
from backend.video_frames import FRAME_MS, extract_frame, normalize_video

COLUMNS = ["part", "action", "start_ms", "end_ms", "at_ms", "x", "y"]
PART_COLUMNS = ["manufacturer_code", "specification", "variant_group"]


class ImportSpec(BaseModel):
    tutorial_id: Identifier
    video_version: Identifier
    intent: Intent = "assemble"


class Mark(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    part: str = Field(min_length=1)
    action: str = Field(min_length=1)
    start_ms: int = Field(ge=0)
    end_ms: int = Field(gt=0)
    at_ms: int = Field(ge=0)
    x: float | None = Field(default=None, ge=0, le=1)
    y: float | None = Field(default=None, ge=0, le=1)
    manufacturer_code: PartText | None = None
    specification: PartText | None = None
    variant_group: PartText | None = None

    @property
    def part_key(self) -> tuple[str, str]:
        if self.manufacturer_code:
            return ("code", self.manufacturer_code)
        return ("name", self.part)

    def align(self) -> int:
        if not self.start_ms <= self.at_ms < self.end_ms:
            raise ValueError("请保证开始时间 ≤ 取帧时间 < 结束时间，单位为毫秒")
        if (self.x is None) != (self.y is None):
            raise ValueError("x 和 y 应一起填写或一起留空")
        first = (self.start_ms + FRAME_MS - 1) // FRAME_MS
        frame_ms = max(first, self.at_ms // FRAME_MS) * FRAME_MS
        if frame_ms >= self.end_ms:
            raise ValueError("此区间没有完整的取帧时间点，请延长片段")
        return frame_ms


def read_marks(path: Path) -> list[Mark]:
    marks = []
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        headers = reader.fieldnames or []
        if (not set(COLUMNS[:5]).issubset(headers) or set(headers) - set(COLUMNS + PART_COLUMNS)
                or len(set(headers)) != len(headers) or ("x" in headers) != ("y" in headers)):
            raise ValueError("请核对 CSV 表头 " + ",".join(COLUMNS + PART_COLUMNS))
        for row in reader:
            try:
                if None in row:
                    raise ValueError("列数过多，含英文逗号的文字须用双引号括起来")
                for key in ("x", "y", *PART_COLUMNS):
                    row[key] = (row.get(key) or "").strip() or None
                mark = Mark.model_validate(row)
                mark.at_ms = mark.align()
                if marks and mark.start_ms < marks[-1].start_ms:
                    raise ValueError("请按开始时间排列，顺序会影响手机端的进度")
            except ValidationError as exc:
                fields = ", ".join(str(e["loc"][0]) for e in exc.errors())
                raise ValueError(f"CSV 第 {reader.line_num} 行 {fields} 不合法，请核对名称、毫秒数和 0 到 1 的坐标") from exc
            except ValueError as exc:
                raise ValueError(f"CSV 第 {reader.line_num} 行 {exc}") from exc
            marks.append(mark)
    if not marks:
        raise ValueError("至少填写一个动作")
    return marks


def catalog(marks: list[Mark]) -> dict[tuple[str, str], Part]:
    parts: dict[tuple[str, str], Part] = {}
    for mark in marks:
        previous = parts.get(mark.part_key)
        part = Part(
            part_id=previous.part_id if previous else f"part-{len(parts)+1:02}",
            name=mark.part, manufacturer_code=mark.manufacturer_code,
            specification=mark.specification, variant_group=mark.variant_group,
        )
        if previous is not None:
            if previous != part:
                raise ValueError(f"「{mark.part_key[1]}」的名称、编号、规格或同形组不一致")
            continue
        parts[mark.part_key] = part
    check_part_catalog(list(parts.values()))
    return parts


def _prepare_table(root: Path, spec: ImportSpec, marks: list[Mark], duration: int,
                   parts: dict[tuple[str, str], Part]) -> None:
    for mark in marks:
        if mark.end_ms > duration:
            raise ValueError(f"「{mark.action}」结束时间 {mark.end_ms} ms 超过视频时长 {duration} ms")

    actions: dict[tuple[str, str, int, int], Clip] = {}
    steps = []
    references = []
    for i, mark in enumerate(marks, 1):
        part = parts[mark.part_key]
        key = (part.part_id, mark.action, mark.start_ms, mark.end_ms)
        if key not in actions:
            number = len(actions) + 1
            step = Step(step_id=f"step-{number:02}", name=mark.action,
                        part_id=part.part_id, intent=spec.intent)
            steps.append(step)
            actions[key] = Clip(clip_id=f"clip-{number:02}", step_id=step.step_id,
                                start_ms=mark.start_ms, end_ms=mark.end_ms)
        image = root / f"frame-{i:03}.png"
        extract_frame(root / "video.mp4", mark.at_ms, image)
        if mark.x is None:
            from backend.pick_part import pick_part

            label = " · ".join(value for value in (mark.action, part.manufacturer_code, part.specification) if value)
            mark.x, mark.y = pick_part(image, label, mark.at_ms)
        reference = ReferenceFrame(clip_id=actions[key].clip_id, image=image.name, x=mark.x, y=mark.y)
        with image.open("rb") as stream:
            crop = prepare_photo(stream, reference.x, reference.y).crop
        if all(low == high for low, high in crop.getextrema()):
            raise ValueError(f"「{mark.action}」{mark.at_ms} ms 选区为纯色，请重新点选或换一帧")
        references.append(reference)

    tutorial = TutorialManifest(
        tutorial_id=spec.tutorial_id, component_id=spec.tutorial_id, video_version=spec.video_version,
        parts=list(parts.values()), steps=steps, clips=list(actions.values()), video_file="video.mp4",
    )
    manifest = ReferenceManifest(
        tutorial_id=spec.tutorial_id, video_version=spec.video_version,
        index_version=spec.video_version, references=references,
    )
    for name, model in [("tutorial.json", tutorial), ("references.json", manifest)]:
        (root / name).write_text(model.model_dump_json(indent=2), encoding="utf-8")
    with (root / "steps.csv").open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=COLUMNS + PART_COLUMNS)
        writer.writeheader()
        writer.writerows(mark.model_dump() for mark in marks)


def import_video(
    video: Path, table: Path, output_root: Path, spec: ImportSpec, device: str = "cpu",
) -> Path:
    marks = read_marks(table)
    parts = catalog(marks)
    parent = output_root / spec.tutorial_id
    destination = parent / spec.video_version
    if destination.exists():
        raise ValueError(f"已有同版本资料包 {destination}，请更换版本号")
    parent.mkdir(parents=True, exist_ok=True)
    # Only publish a complete package. Failed transcodes and canceled selections stay private.
    with TemporaryDirectory(dir=parent, prefix=".import-") as temp:
        root = Path(temp) / "bundle"
        root.mkdir()
        duration = normalize_video(video, root / "video.mp4")
        _prepare_table(root, spec, marks, duration, parts)
        source = load_tutorial_source(root / "tutorial.json")
        index = build_index(root / "references.json", root / "index.json", device,
                            tutorial=source.tutorial, video_file=source.video_file)
        index.validate_for(source.tutorial)
        index.validate_video(source.video_file)
        if {f.clip_id for f in index.frames} != {clip.clip_id for clip in source.tutorial.clips}:
            raise ValueError("存在没有参考帧的动作，未生成资料包")
        root.rename(destination)
    return destination


def main():
    parser = argparse.ArgumentParser(description="从装配视频和 CSV 一次生成 Android 教程、参考帧和 AI 索引")
    parser.add_argument("video", type=Path)
    parser.add_argument("table", type=Path)
    parser.add_argument("--id", required=True, help="英文小写字母、数字和连字符，如 desk-kit")
    parser.add_argument("--version", required=True, help="版本号，如 v1")
    parser.add_argument("--intent", choices=("assemble", "inspect", "disassemble"), default="assemble")
    parser.add_argument("--output", type=Path, default=Path(".codex-build/tutorials"))
    parser.add_argument("--device", choices=("auto", "cpu", "cuda"), default="cpu")
    args = parser.parse_args()
    os.environ.setdefault("HF_HOME", str(Path(".codex-build/huggingface").resolve()))
    os.environ.setdefault("OMP_NUM_THREADS", "4")
    try:
        spec = ImportSpec(tutorial_id=args.id, video_version=args.version, intent=args.intent)
        target = import_video(args.video, args.table, args.output, spec, args.device)
    except (OSError, ValueError, RuntimeError, csv.Error) as exc:
        parser.error(str(exc))
    print(f"资料包已生成 {target}")
    if spec.intent == "assemble":
        print(f'启动联调服务：python -m backend.run_demo --bundle "{target}"')
    else:
        print("当前 Android 版仅支持装配查询，此资料包可通过后端对应的 intent 测试。")


if __name__ == "__main__":
    main()
