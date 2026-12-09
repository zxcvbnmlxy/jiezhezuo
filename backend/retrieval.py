from dataclasses import dataclass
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


VisualStatus = Literal["matched", "ambiguous", "need_retake"]


class VisualMatch(BaseModel):
    clip_id: Identifier
    score: FiniteFloat


class VisualResult(BaseModel):
    tutorial_id: Identifier
    video_version: Identifier
    status: VisualStatus
    matches: list[VisualMatch]

    @model_validator(mode="after")
    def validate_matches(self) -> Self:
        if bool(self.matches) == (self.status == "need_retake"):
            raise ValueError("补拍状态应无候选，匹配或歧义状态应有候选")
        return self


class RetrievalUnavailable(RuntimeError):
    """The visual index or inference service is temporarily unavailable."""


class ClipRetriever(Protocol):
    def __call__(self, query: VisualQuery) -> VisualResult: ...
