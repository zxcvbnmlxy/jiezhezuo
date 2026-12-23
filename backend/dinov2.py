from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING, Annotated, Literal

from PIL import Image, ImageOps
from pydantic import BaseModel, Field, FiniteFloat

from backend.photos import PreparedPhoto
from backend.retrieval import RetrievalUnavailable, VisualMatch, VisualQuery, VisualResult, VisualStatus
from backend.tutorial import Identifier, Tutorial

if TYPE_CHECKING:
    from torch import Tensor


MODEL_ID = "facebook/dinov2-small"
MODEL_REVISION = "ed25f3a31f01632728cabb09d1542f84ab7b0056"
PREPROCESSING_VERSION = "exif-crop35-pad224-v1"
FEATURE_SIZE = 384
INPUT_SIZE = (224, 224)
PAD_COLOR = (124, 116, 104)
CROP_WEIGHT = 0.65
MIN_SCORE = 0.55
MIN_MARGIN = 0.06
Vector = Annotated[list[FiniteFloat], Field(min_length=FEATURE_SIZE, max_length=FEATURE_SIZE)]

logger = logging.getLogger(__name__)


class IndexedFrame(BaseModel):
    clip_id: Identifier
    whole: Vector
    crop: Vector


def tutorial_fingerprint(tutorial: Tutorial) -> str:
    # Omit absent part metadata to keep existing versioned indexes readable.
    fields = tutorial.model_dump()
    fields["parts"] = [part.model_dump(exclude_none=True) for part in tutorial.parts]
    data = json.dumps(fields, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(data.encode()).hexdigest()


def video_fingerprint(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


class VisualIndex(BaseModel):
    format_version: Literal[1]
    tutorial_id: Identifier
    video_version: Identifier
    index_version: Identifier
    model_id: str
    model_revision: str
    preprocessing_version: str
    frames: list[IndexedFrame] = Field(min_length=1)
    # Legacy indexes only carry tutorial_id and video_version.
    tutorial_sha256: str | None = None
    video_sha256: str | None = None

    def validate_for(self, tutorial: Tutorial) -> None:
        if (self.tutorial_id, self.video_version) != (tutorial.tutorial_id, tutorial.video_version):
            raise ValueError("视觉索引与教程或视频版本不一致")
        if (self.model_id, self.model_revision, self.preprocessing_version) != (
            MODEL_ID, MODEL_REVISION, PREPROCESSING_VERSION
        ):
            raise ValueError("视觉索引使用了不同的模型权重或照片预处理版本，请重建索引")
        unknown = {frame.clip_id for frame in self.frames} - {clip.clip_id for clip in tutorial.clips}
        if unknown:
            raise ValueError(f"视觉索引包含不存在的片段：{', '.join(sorted(unknown))}")
        if self.tutorial_sha256 is not None and self.tutorial_sha256 != tutorial_fingerprint(tutorial):
            raise ValueError("教程步骤或时间标注已改变，请更新版本并重建索引")

    def validate_video(self, path: Path | None) -> None:
        if self.video_sha256 is not None and (path is None or video_fingerprint(path) != self.video_sha256):
            raise ValueError("原片与建索引时的视频不一致，请更新版本并重建索引")


class Dinov2Encoder:
    def __init__(self, device: str, *, allow_download: bool = False):
        import torch
        from transformers import AutoImageProcessor, AutoModel

        if device not in {"auto", "cpu", "cuda"}:
            raise ValueError("视觉设备须为 auto、cpu 或 cuda")
        if device == "auto":
            device = "cuda" if torch.cuda.is_available() else "cpu"
        if device == "cuda" and not torch.cuda.is_available():
            raise RuntimeError("无法使用 CUDA，请检查 PyTorch 版本和 NVIDIA 驱动")

        self.torch = torch
        self.device = torch.device(device)
        options = {"revision": MODEL_REVISION, "local_files_only": not allow_download}
        self.processor = AutoImageProcessor.from_pretrained(MODEL_ID, use_fast=False, **options)
        self.model = AutoModel.from_pretrained(MODEL_ID, use_safetensors=True, **options)
        self.model = self.model.to(self.device).eval()
        self.lock = Lock()

    def encode(self, photo: PreparedPhoto) -> Tensor:
        images = [
            ImageOps.pad(image, INPUT_SIZE, method=Image.Resampling.BICUBIC, color=PAD_COLOR)
            for image in (photo.image, photo.crop)
        ]
        with self.lock, self.torch.inference_mode():
            inputs = self.processor(images=images, do_resize=False, do_center_crop=False, return_tensors="pt")
            features = self.model(**inputs.to(self.device)).last_hidden_state[:, 0].float()
            if features.shape != (2, FEATURE_SIZE) or not self.torch.isfinite(features).all():
                raise RuntimeError("DINOv2 返回了无效图像特征")
            return self.torch.nn.functional.normalize(features, dim=-1)


def select_matches(scores: list[tuple[str, float]]) -> tuple[VisualStatus, list[VisualMatch]]:
    best: dict[str, float] = {}
    for clip_id, score in scores:
        best[clip_id] = max(best.get(clip_id, -1.0), score)
    ranked = sorted(best.items(), key=lambda item: item[1], reverse=True)
    if not ranked or ranked[0][1] < MIN_SCORE:
        return "need_retake", []

    status = "matched"
    if len(ranked) > 1 and ranked[0][1] - ranked[1][1] < MIN_MARGIN:
        status = "ambiguous"
    return status, [VisualMatch(clip_id=clip_id, score=score) for clip_id, score in ranked]


def rank_for_progress(
    scores: list[tuple[str, float]], eligible: set[str], reviewable: set[str],
    variant_groups: dict[str, str] | None = None,
) -> tuple[VisualStatus, list[VisualMatch], VisualMatch | None]:
    """Compare completed steps before excluding them from forward recommendations."""
    status, upcoming = select_matches([(key, score) for key, score in scores if key in eligible])
    past_status, past = select_matches([(key, score) for key, score in scores if key in reviewable])
    if variant_groups and (past or upcoming):
        # Ask for a size only if the shape itself is sufficiently clear. This
        # includes ties across completed and upcoming steps of the same family.
        best = max(matches[0].score for matches in (past, upcoming) if matches)
        close_groups = {
            variant_groups.get(match.clip_id)
            for match in past + upcoming if best - match.score < MIN_MARGIN
        }
        if len(close_groups) > 1:
            return "need_retake", [], None
        if past and None not in close_groups and variant_groups.get(past[0].clip_id) in close_groups:
            if upcoming and variant_groups.get(upcoming[0].clip_id) in close_groups:
                return "ambiguous", upcoming, None
            return "review", [], past[0]
    if past and (not upcoming or past[0].score >= upcoming[0].score + MIN_MARGIN):
        if past_status == "matched":
            return "review", [], past[0]
        return "need_retake", [], None
    if past and upcoming and past[0].score > upcoming[0].score - MIN_MARGIN:
        return "need_retake", [], None
    return status, upcoming, None


class Dinov2Retriever:
    def __init__(self, index: VisualIndex, encoder: Dinov2Encoder):
        self.index = index
        self.encoder = encoder
        self.ids = tuple(frame.clip_id for frame in index.frames)
        self.whole = self._load_vectors([frame.whole for frame in index.frames])
        self.crop = self._load_vectors([frame.crop for frame in index.frames])

    def _load_vectors(self, vectors: list[list[float]]) -> Tensor:
        torch = self.encoder.torch
        matrix = torch.tensor(vectors, dtype=torch.float32, device=self.encoder.device)
        norms = matrix.norm(dim=1)
        if not torch.allclose(norms, torch.ones_like(norms), rtol=0, atol=0.005):
            raise ValueError("索引特征必须为单位向量，请重建索引")
        return matrix

    def feature_scores(self, photo: PreparedPhoto) -> tuple[Tensor, Tensor]:
        whole, crop = self.encoder.encode(photo)
        scene = self.whole @ whole
        fused = scene * (1 - CROP_WEIGHT) + (self.crop @ crop) * CROP_WEIGHT
        return scene.clamp(-1, 1), fused.clamp(-1, 1)

    def __call__(self, query: VisualQuery) -> VisualResult:
        eligible = set(query.eligible_clip_ids)
        reviewable = set(query.reviewable_clip_ids)
        if eligible.isdisjoint(self.ids) and reviewable.isdisjoint(self.ids):
            raise RetrievalUnavailable("当前可查询片段没有参考帧")
        if all(low == high for low, high in query.photo.crop.getextrema()):
            return VisualResult(
                tutorial_id=self.index.tutorial_id,
                video_version=self.index.video_version,
                status="need_retake",
                matches=[],
            )

        try:
            _, scores = self.feature_scores(query.photo)
            similarities = scores.tolist()
        except RuntimeError as exc:
            logger.exception("DINOv2 inference failed")
            raise RetrievalUnavailable("DINOv2 推理暂不可用") from exc

        scores_by_clip = list(zip(self.ids, similarities, strict=True))
        status, matches, review = rank_for_progress(scores_by_clip, eligible, reviewable, query.variant_groups)
        return VisualResult(
            tutorial_id=self.index.tutorial_id,
            video_version=self.index.video_version,
            status=status,
            matches=matches,
            review_clip=review,
        )


def load_dinov2_retriever(
    path: Path, tutorial: Tutorial, device: str, *, video_file: Path | None = None,
) -> Dinov2Retriever:
    index = VisualIndex.model_validate_json(path.read_text(encoding="utf-8"))
    index.validate_for(tutorial)
    index.validate_video(video_file)
    encoder = Dinov2Encoder(device)
    retriever = Dinov2Retriever(index, encoder)
    logger.info("Loaded DINOv2 index %s with %d reference frames on %s", index.index_version, len(index.frames), encoder.device)
    return retriever
