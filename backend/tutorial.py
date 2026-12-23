from dataclasses import dataclass
from mimetypes import guess_type
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import BaseModel, Field, StringConstraints, model_validator


Identifier = Annotated[str, StringConstraints(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=80)]
Intent = Literal["assemble", "inspect", "disassemble"]
PartText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class Part(BaseModel):
    part_id: Identifier
    name: str
    manufacturer_code: PartText | None = None
    specification: PartText | None = None
    variant_group: PartText | None = None

    @model_validator(mode="after")
    def validate_variant(self) -> Self:
        if self.variant_group and not (self.manufacturer_code and self.specification):
            raise ValueError("同形零件须填写厂家编号和规格")
        return self


def check_part_catalog(parts: list[Part]) -> None:
    codes = [p.manufacturer_code for p in parts if p.manufacturer_code]
    if len(codes) != len(set(codes)):
        raise ValueError("一套教程中同一厂家编号只能对应一个零件")
    groups: dict[str, list[Part]] = {}
    by_name: dict[str, list[Part]] = {}
    for part in parts:
        by_name.setdefault(part.name, []).append(part)
        if part.variant_group:
            groups.setdefault(part.variant_group, []).append(part)
    for name, items in by_name.items():
        if len(items) > 1 and any(p.manufacturer_code for p in items) and any(not p.variant_group for p in items):
            raise ValueError(f"同名零件「{name}」请逐个填写厂家编号、规格和同形组")
    for group, members in groups.items():
        if len(members) < 2:
            raise ValueError(f"同形组「{group}」至少需要两种规格")
        if len({p.specification for p in members}) != len(members):
            raise ValueError(f"同形组「{group}」的规格说明须有区别，请补充尺寸或用途")


class Step(BaseModel):
    step_id: Identifier
    part_id: Identifier
    name: str
    intent: Intent


class Clip(BaseModel):
    clip_id: Identifier
    step_id: Identifier
    start_ms: int = Field(ge=0)
    end_ms: int = Field(gt=0)
    preview_url: str | None = None

    @model_validator(mode="after")
    def validate_interval(self) -> Self:
        if self.end_ms <= self.start_ms:
            raise ValueError("片段结束时间必须晚于开始时间")
        return self


class Tutorial(BaseModel):
    tutorial_id: Identifier
    component_id: Identifier
    video_version: Identifier
    video_url: str | None
    parts: list[Part] = Field(min_length=1)
    steps: list[Step] = Field(min_length=1)
    clips: list[Clip] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_references(self) -> Self:
        check_part_catalog(self.parts)
        part_ids = {part.part_id for part in self.parts}
        step_ids = {step.step_id for step in self.steps}
        clip_ids = {clip.clip_id for clip in self.clips}
        if (len(part_ids), len(step_ids), len(clip_ids)) != (
            len(self.parts), len(self.steps), len(self.clips)
        ):
            raise ValueError("资料包中的零件、步骤和片段 ID 必须分别唯一")
        if any(step.part_id not in part_ids for step in self.steps):
            raise ValueError("步骤引用了不存在的零件")
        if any(clip.step_id not in step_ids for clip in self.clips):
            raise ValueError("片段引用了不存在的步骤")
        return self


demo_tutorial = Tutorial.model_validate_json(
    Path(__file__).with_name("demo_tutorial.json").read_text(encoding="utf-8")
)


class TutorialManifest(Tutorial):
    video_url: str | None = None
    video_file: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def validate_video_source(self) -> Self:
        if self.video_file is not None and self.video_url is not None:
            raise ValueError("同一教程版本只能配置 video_file 或 video_url 其中之一")
        return self


@dataclass(frozen=True)
class TutorialSource:
    tutorial: Tutorial
    video_file: Path | None = None


demo_source = TutorialSource(demo_tutorial)


def read_tutorial_manifest(path: Path) -> TutorialManifest:
    return TutorialManifest.model_validate_json(path.read_text(encoding="utf-8-sig"))


def load_tutorial_source(path: Path) -> TutorialSource:
    manifest = read_tutorial_manifest(path)
    tutorial = Tutorial.model_validate(manifest.model_dump(exclude={"video_file"}))
    if manifest.video_file is None:
        return TutorialSource(tutorial)

    directory = path.resolve().parent
    relative_video = Path(manifest.video_file)
    video = (directory / relative_video).resolve()
    if relative_video.is_absolute() or not video.is_relative_to(directory) or not video.is_file():
        raise ValueError("video_file 须指向资料包目录内已有的视频文件")
    media_type, encoding = guess_type(video.name)
    if encoding is not None or media_type is None or not media_type.startswith("video/"):
        raise ValueError("video_file 须使用可识别的视频扩展名")
    return TutorialSource(tutorial, video)
