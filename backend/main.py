from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel

from backend.photos import PhotoTooLarge, prepare_photo
from backend.tutorial import Identifier, Intent, Tutorial, demo_tutorial


app = FastAPI(title="接着做", version="0.1.0")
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
    retrieval_mode: Literal["fixture"]
    status: Literal["matched", "ambiguous", "need_retake"]
    selection: PhotoSelection
    candidates: list[ClipCandidate]


@app.get("/api/v1/tutorials/{tutorial_id}", summary="读取教程资料包")
def get_tutorial(tutorial_id: Identifier, video_version: Identifier) -> Tutorial:
    if (tutorial_id, video_version) != (demo_tutorial.tutorial_id, demo_tutorial.video_version):
        raise HTTPException(status_code=404, detail="找不到该教程或视频版本")
    return demo_tutorial


@app.post("/api/v1/clip-queries", summary="处理照片点位并返回联调候选")
def query_clips(
    photo: Annotated[UploadFile, File()],
    x: Annotated[float, Form(ge=0, le=1)],
    y: Annotated[float, Form(ge=0, le=1)],
    tutorial_id: Annotated[Identifier, Form()],
    video_version: Annotated[Identifier, Form()],
    intent: Annotated[Intent | None, Form()] = None,
    confirmed_step_id: Annotated[Identifier | None, Form()] = None,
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

    # 按资料包步骤顺序优先展示尚未完成的装配动作。
    ordered_clips = tutorial.clips
    if intent == "assemble" and confirmed_step_id is not None and steps[confirmed_step_id].intent == intent:
        step_order = {step.step_id: index for index, step in enumerate(tutorial.steps)}
        confirmed_index = step_order[confirmed_step_id]
        ordered_clips = sorted(
            tutorial.clips, key=lambda clip: step_order[clip.step_id] <= confirmed_index
        )

    # 联调数据只体现步骤和操作目标，真实相似度由视觉索引提供。
    candidates = []
    for clip in ordered_clips:
        step = steps[clip.step_id]
        if intent is not None and step.intent != intent:
            continue
        candidates.append(
            ClipCandidate(
                step_id=step.step_id,
                part_id=step.part_id,
                clip_id=clip.clip_id,
                action_name=step.name,
                preview_url=clip.preview_url,
                start_ms=clip.start_ms,
                end_ms=clip.end_ms,
                score=None,
            )
        )
        if len(candidates) == MAX_CANDIDATES:
            break

    return ClipQueryResponse(
        request_id=uuid4(),
        tutorial_id=tutorial_id,
        video_version=video_version,
        retrieval_mode="fixture",
        status="ambiguous" if candidates else "need_retake",
        selection=PhotoSelection(
            width=prepared.image.width,
            height=prepared.image.height,
            point=prepared.point,
            crop_box=prepared.crop_box,
        ),
        candidates=candidates,
    )
