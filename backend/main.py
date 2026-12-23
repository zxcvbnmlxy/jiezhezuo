from contextlib import asynccontextmanager
from os import getenv
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, Field, ValidationError

from backend.photos import PhotoTooLarge, prepare_photo
from backend.retrieval import ClipRetriever, RetrievalUnavailable, VisualQuery, VisualStatus
from backend.tutorial import Clip, Identifier, Intent, Part, Tutorial, TutorialSource, demo_source, load_tutorial_source


@asynccontextmanager
async def lifespan(application: FastAPI):
    manifest_path = getenv("JIEZHEZUO_TUTORIAL_MANIFEST")
    source = load_tutorial_source(Path(manifest_path)) if manifest_path else demo_source
    index_path = getenv("JIEZHEZUO_VISUAL_INDEX")
    if index_path:
        from backend.dinov2 import load_dinov2_retriever

        application.state.clip_retriever = load_dinov2_retriever(
            Path(index_path), source.tutorial, getenv("JIEZHEZUO_VISUAL_DEVICE", "auto"),
            video_file=source.video_file,
        )
    application.state.tutorial_source = source
    try:
        yield
    finally:
        del application.state.tutorial_source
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
    manufacturer_code: str | None = None
    specification: str | None = None
    review_only: bool = False


class PartChoice(BaseModel):
    part: Part
    clips: list[ClipCandidate]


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
    status: VisualStatus | Literal["completed", "choose_part"]
    selection: PhotoSelection
    candidates: list[ClipCandidate]
    review_clip: ClipCandidate | None = None
    part_choices: list[PartChoice] = Field(default_factory=list)


def get_tutorial_source(request: Request) -> TutorialSource:
    return getattr(request.app.state, "tutorial_source", demo_source)


TutorialDependency = Annotated[TutorialSource, Depends(get_tutorial_source)]


def require_tutorial(tutorial: Tutorial, tutorial_id: str, video_version: str) -> Tutorial:
    if (tutorial_id, video_version) != (tutorial.tutorial_id, tutorial.video_version):
        raise HTTPException(status_code=404, detail="找不到该教程或视频版本")
    return tutorial


class SessionInfo(BaseModel):
    tutorial: Tutorial
    retrieval_mode: Literal["fixture", "visual"]


def get_clip_retriever(request: Request) -> ClipRetriever | None:
    return getattr(request.app.state, "clip_retriever", None)


@app.get("/api/v1/session", summary="获取当前教程和检索模式")
def get_session(
    request: Request,
    source: TutorialDependency,
    retriever: Annotated[ClipRetriever | None, Depends(get_clip_retriever)],
) -> SessionInfo:
    tutorial = source.tutorial
    return SessionInfo(
        tutorial=get_tutorial(tutorial.tutorial_id, tutorial.video_version, request, source),
        retrieval_mode="visual" if retriever is not None else "fixture",
    )


@app.get("/api/v1/tutorials/{tutorial_id}", summary="读取教程资料包")
def get_tutorial(
    tutorial_id: Identifier,
    video_version: Identifier,
    request: Request,
    source: TutorialDependency = demo_source,
) -> Tutorial:
    tutorial = require_tutorial(source.tutorial, tutorial_id, video_version)
    if source.video_file is None:
        return tutorial
    video = request.url_for("get_tutorial_video", tutorial_id=tutorial_id).include_query_params(
        video_version=video_version
    )
    return tutorial.model_copy(update={"video_url": f"{video.path}?{video.query}"})


@app.head(
    "/api/v1/tutorials/{tutorial_id}/video",
    name="head_tutorial_video",
    include_in_schema=False,
)
@app.get(
    "/api/v1/tutorials/{tutorial_id}/video",
    summary="读取当前教程的原视频",
    response_class=FileResponse,
    responses={206: {"description": "视频字节范围"}, 404: {"description": "找不到这个版本的本地视频"}},
)
def get_tutorial_video(
    tutorial_id: Identifier,
    video_version: Identifier,
    source: TutorialDependency = demo_source,
) -> FileResponse:
    require_tutorial(source.tutorial, tutorial_id, video_version)
    if source.video_file is None or not source.video_file.is_file():
        raise HTTPException(status_code=404, detail="当前教程没有可读取的本地视频")
    return FileResponse(source.video_file)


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
    source: TutorialDependency = demo_source,
) -> ClipQueryResponse:
    tutorial = require_tutorial(source.tutorial, tutorial_id, video_version)
    steps = {step.step_id: step for step in tutorial.steps}
    parts = {part.part_id: part for part in tutorial.parts}
    clip_parts = {clip.clip_id: parts[steps[clip.step_id].part_id] for clip in tutorial.clips}
    groups = {key: part.variant_group for key, part in clip_parts.items() if part.variant_group}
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
    reviewable = {clip.clip_id: clip for clip in tutorial.clips if clip.step_id in completed_steps}
    review = None
    scores: dict[str, float | None] = {}
    status: VisualStatus | Literal["completed", "choose_part"]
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
            reviewable_clip_ids=tuple(reviewable),
            variant_groups=groups,
        )
        try:
            result = retriever(query)
        except RetrievalUnavailable as exc:
            raise HTTPException(status_code=503, detail="视觉检索暂不可用，请稍后重试") from exc
        except ValidationError as exc:
            raise HTTPException(status_code=502, detail="视觉检索返回了无效结果") from exc
        if (result.tutorial_id, result.video_version) != (tutorial_id, video_version):
            raise HTTPException(status_code=502, detail="视觉索引与当前教程或视频版本不一致")
        review = result.review_clip
        if review is not None and review.clip_id not in reviewable:
            raise HTTPException(status_code=502, detail="回看片段不属于已确认的步骤")
        for match in sorted(result.matches, key=lambda match: match.score, reverse=True):
            if match.clip_id not in eligible_clips:
                raise HTTPException(status_code=502, detail="视觉检索返回了不适用于当前查询的片段")
            scores.setdefault(match.clip_id, match.score)
        status = result.status

    def candidate(clip: Clip, score: float | None) -> ClipCandidate:
        step = steps[clip.step_id]
        part = parts[step.part_id]
        return ClipCandidate(
            step_id=step.step_id,
            part_id=step.part_id,
            clip_id=clip.clip_id,
            action_name=step.name,
            preview_url=clip.preview_url,
            start_ms=clip.start_ms,
            end_ms=clip.end_ms,
            score=score,
            manufacturer_code=part.manufacturer_code,
            specification=part.specification,
            review_only=clip.clip_id in reviewable,
        )

    # A photo may identify a shape, but cannot establish its dimensions. Expand the
    # leading family from the catalog, independently of scores, progress and top-k.
    choices = []
    leader = review.clip_id if review else next(iter(scores), None)
    group = groups.get(leader) if leader else None
    if group:
        status = "choose_part"
        family = {p.part_id: PartChoice(part=p, clips=[]) for p in tutorial.parts if p.variant_group == group}
        for clip in tutorial.clips:
            if groups.get(clip.clip_id) != group:
                continue
            if clip.clip_id in eligible_clips or clip.clip_id in reviewable:
                family[steps[clip.step_id].part_id].clips.append(candidate(clip, None))
        choices = list(family.values())
        review = None
    # A lower-scoring variant must never bypass confirmation via a normal card.
    candidates = [] if choices else [
        candidate(eligible_clips[key], score) for key, score in scores.items() if key not in groups
    ][:MAX_CANDIDATES]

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
        review_clip=candidate(reviewable[review.clip_id], review.score) if review else None,
        part_choices=choices,
    )
