from contextlib import asynccontextmanager
from os import getenv
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, ValidationError

from backend.photos import PhotoTooLarge, prepare_photo
from backend.retrieval import ClipRetriever, RetrievalUnavailable, VisualQuery, VisualStatus
from backend.tutorial import Identifier, Intent, Tutorial, demo_tutorial


@asynccontextmanager
async def lifespan(application: FastAPI):
    index_path = getenv("JIEZHEZUO_VISUAL_INDEX")
    if index_path:
        from backend.dinov2 import load_dinov2_retriever

        application.state.clip_retriever = load_dinov2_retriever(
            Path(index_path), demo_tutorial, getenv("JIEZHEZUO_VISUAL_DEVICE", "auto")
        )
    try:
        yield
    finally:
        if index_path:
            del application.state.clip_retriever


app = FastAPI(title="接着做", version="0.1.0", lifespan=lifespan)
MAX_PHOTO_BYTES = 10 * 1024 * 1024
MAX_CANDIDATES = 3


class ClipCandidate(BaseModel):
    step_id: str
    part_id: str
    clip_id: str
    action_name: str
    preview_url: str | None
    start_ms: int
    end_ms: int
    score: float | None


class PhotoSelection(BaseModel):
    width: int
    height: int
    point: tuple[int, int]
    crop_box: tuple[int, int, int, int]


class ClipQueryResponse(BaseModel):
    request_id: UUID
    tutorial_id: str
    video_version: str
    retrieval_mode: Literal["fixture", "visual"]
    status: Literal["matched", "ambiguous", "need_retake", "completed"]
    selection: PhotoSelection
    candidates: list[ClipCandidate]


@app.get("/api/v1/tutorials/{tutorial_id}", summary="读取教程资料包")
def get_tutorial(tutorial_id: Identifier, video_version: Identifier) -> Tutorial:
    if (tutorial_id, video_version) != (demo_tutorial.tutorial_id, demo_tutorial.video_version):
        raise HTTPException(status_code=404, detail="找不到该教程或视频版本")
    return demo_tutorial


def get_clip_retriever(request: Request) -> ClipRetriever | None:
    return getattr(request.app.state, "clip_retriever", None)


@app.post(
    "/api/v1/clip-queries",
    summary="处理照片点位并返回视频候选",
    responses={
        502: {"description": "检索结果无效或与当前教程不一致"},
        503: {"description": "视觉检索暂不可用"},
    },
)
def query_clips(
    photo: Annotated[UploadFile, File()],
    x: Annotated[float, Form(ge=0, le=1)],
    y: Annotated[float, Form(ge=0, le=1)],
    tutorial_id: Annotated[Identifier, Form()],
    video_version: Annotated[Identifier, Form()],
    intent: Annotated[Intent | None, Form()] = None,
    confirmed_step_id: Annotated[Identifier | None, Form()] = None,
    retriever: Annotated[ClipRetriever | None, Depends(get_clip_retriever)] = None,
) -> ClipQueryResponse:
    tutorial = get_tutorial(tutorial_id, video_version)
    steps = {step.step_id: step for step in tutorial.steps}
    if confirmed_step_id is not None and confirmed_step_id not in steps:
        raise HTTPException(status_code=422, detail="已确认的步骤不属于当前教程")
    if not photo.size:
        raise HTTPException(status_code=422, detail="照片不能为空")
    if photo.size > MAX_PHOTO_BYTES:
        raise HTTPException(status_code=413, detail="照片大小超过 10 MiB")
    try:
        prepared = prepare_photo(photo.file, x, y)
    except (PhotoTooLarge, Image.DecompressionBombError) as exc:
        raise HTTPException(status_code=413, detail="照片像素超过 3000 万") from exc
    except UnidentifiedImageError as exc:
        raise HTTPException(status_code=415, detail="照片需为有效的 JPEG、PNG 或 WebP") from exc
    except (OSError, ValueError, SyntaxError) as exc:
        raise HTTPException(status_code=422, detail="照片无法解码，请重新选择") from exc

    completed_steps: set[str] = set()
    assembly_completed = False
    if intent == "assemble" and confirmed_step_id is not None:
        assembly_steps = [step.step_id for step in tutorial.steps if step.intent == "assemble"]
        if confirmed_step_id in assembly_steps:
            confirmed_index = assembly_steps.index(confirmed_step_id)
            completed_steps = set(assembly_steps[:confirmed_index + 1])
            assembly_completed = confirmed_index == len(assembly_steps) - 1

    eligible_clips = {
        clip.clip_id: clip
        for clip in tutorial.clips
        if clip.step_id not in completed_steps
        and (intent is None or steps[clip.step_id].intent == intent)
    }
    scores: dict[str, float | None] = {}
    status: VisualStatus | Literal["completed"]
    if assembly_completed:
        status = "completed"
    elif retriever is None:
        scores = dict.fromkeys(eligible_clips)
        status = "ambiguous" if scores else "need_retake"
    elif not eligible_clips:
        status = "need_retake"
    else:
        query = VisualQuery(
            tutorial_id=tutorial_id,
            video_version=video_version,
            photo=prepared,
            intent=intent,
            confirmed_step_id=confirmed_step_id,
            eligible_clip_ids=tuple(eligible_clips),
        )
        try:
            result = retriever(query)
        except RetrievalUnavailable as exc:
            raise HTTPException(status_code=503, detail="视觉检索暂不可用，请稍后重试") from exc
        except ValidationError as exc:
            raise HTTPException(status_code=502, detail="视觉检索返回了无效结果") from exc
        if (result.tutorial_id, result.video_version) != (tutorial_id, video_version):
            raise HTTPException(status_code=502, detail="视觉索引与当前教程或视频版本不一致")
        for match in sorted(result.matches, key=lambda match: match.score, reverse=True):
            if match.clip_id not in eligible_clips:
                raise HTTPException(status_code=502, detail="视觉检索返回了不适用于当前查询的片段")
            scores.setdefault(match.clip_id, match.score)
        status = result.status

    candidates = []
    for clip_id, score in list(scores.items())[:MAX_CANDIDATES]:
        clip = eligible_clips[clip_id]
        step = steps[clip.step_id]
        candidates.append(
            ClipCandidate(
                step_id=step.step_id,
                part_id=step.part_id,
                clip_id=clip.clip_id,
                action_name=step.name,
                preview_url=clip.preview_url,
                start_ms=clip.start_ms,
                end_ms=clip.end_ms,
                score=score,
            )
        )

    return ClipQueryResponse(
        request_id=uuid4(),
        tutorial_id=tutorial_id,
        video_version=video_version,
        retrieval_mode="fixture" if retriever is None else "visual",
        status=status,
        selection=PhotoSelection(
            width=prepared.image.width,
            height=prepared.image.height,
            point=prepared.point,
            crop_box=prepared.crop_box,
        ),
        candidates=candidates,
    )
