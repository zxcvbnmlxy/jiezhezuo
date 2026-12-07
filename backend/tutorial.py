from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import BaseModel, Field, StringConstraints, model_validator


Identifier = Annotated[str, StringConstraints(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=80)]
Intent = Literal["assemble", "inspect", "disassemble"]


class Part(BaseModel):
    part_id: Identifier
    name: str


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
