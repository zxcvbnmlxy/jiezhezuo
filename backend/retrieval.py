from dataclasses import dataclass, field
from typing import Literal, Protocol, Self

from pydantic import BaseModel, FiniteFloat, model_validator

from backend.photos import PreparedPhoto
from backend.tutorial import Identifier, Intent


@dataclass(frozen=True)
class VisualQuery:
    tutorial_id: str
    video_version: str
    photo: PreparedPhoto
    intent: Intent | None
    confirmed_step_id: str | None
    eligible_clip_ids: tuple[str, ...]
    reviewable_clip_ids: tuple[str, ...] = ()
    variant_groups: dict[str, str] = field(default_factory=dict)


VisualStatus = Literal["matched", "ambiguous", "need_retake", "review"]


class VisualMatch(BaseModel):
    clip_id: Identifier
    score: FiniteFloat


class VisualResult(BaseModel):
    tutorial_id: Identifier
    video_version: Identifier
    status: VisualStatus
    matches: list[VisualMatch]
    review_clip: VisualMatch | None = None

    @model_validator(mode="after")
    def validate_matches(self) -> Self:
        if bool(self.matches) != (self.status in {"matched", "ambiguous"}):
            raise ValueError("只有匹配和歧义状态应有新步骤候选")
        if (self.status == "review") != (self.review_clip is not None):
            raise ValueError("回看状态须单独提供已确认的片段")
        return self


class RetrievalUnavailable(RuntimeError):
    """The visual index or inference service is temporarily unavailable."""


class ClipRetriever(Protocol):
    def __call__(self, query: VisualQuery) -> VisualResult: ...
