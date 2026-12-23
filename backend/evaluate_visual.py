"""Compare scene-only vs. point-aware retrieval with the same photos and index."""
import argparse
import json
import os
from pathlib import Path

from pydantic import BaseModel, Field

from backend.dinov2 import load_dinov2_retriever, select_matches
from backend.photos import prepare_photo
from backend.tutorial import Identifier, Intent, load_tutorial_source


class Case(BaseModel):
    image: str
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    expected: Identifier


class TestSet(BaseModel):
    tutorial_id: Identifier
    video_version: Identifier
    batch: str = Field(min_length=1)
    intent: Intent = "assemble"
    cases: list[Case] = Field(min_length=1)


def evaluate(bundle: Path, path: Path) -> dict:
    source = load_tutorial_source(bundle / "tutorial.json")
    tutorial = source.tutorial
    data = TestSet.model_validate_json(path.read_text(encoding="utf-8-sig"))
    if (data.tutorial_id, data.video_version) != (tutorial.tutorial_id, tutorial.video_version):
        raise ValueError("测试集与教程版本不一致")
    folder = path.resolve().parent
    clip_intents = {step.step_id: step.intent for step in tutorial.steps}
    eligible = {clip.clip_id for clip in tutorial.clips if clip_intents[clip.step_id] == data.intent}
    images = []
    for case in data.cases:
        image = (folder / case.image).resolve()
        if not image.is_relative_to(folder) or not image.is_file():
            raise ValueError(f"找不到测试目录里的照片 {case.image}")
        if case.expected not in eligible:
            raise ValueError(f"预期片段不属于当前操作范围 {case.expected}")
        images.append(image)

    model = load_dinov2_retriever(bundle / "index.json", tutorial, "cpu", video_file=source.video_file)
    rows = []
    for case, image in zip(data.cases, images, strict=True):
        with image.open("rb") as stream:
            photo = prepare_photo(stream, case.x, case.y)
        row = case.model_dump()
        scene, fused = model.feature_scores(photo)
        for mode, scores in (("scene", scene), ("point", fused)):
            ranked = [(key, value) for key, value in zip(model.ids, scores.tolist(), strict=True)
                      if key in eligible]
            if mode == "point" and all(low == high for low, high in photo.crop.getextrema()):
                ranked = []
            status, matches = select_matches(ranked)
            row[mode] = {"status": status, "top3": [m.clip_id for m in matches[:3]]}
        rows.append(row)

    summary = {}
    for mode in ("scene", "point"):
        summary[mode] = {
            "top1": sum(row[mode]["top3"][:1] == [row["expected"]] for row in rows),
            "top3": sum(row["expected"] in row[mode]["top3"] for row in rows),
            "ambiguous": sum(row[mode]["status"] == "ambiguous" for row in rows),
            "need_retake": sum(row[mode]["status"] == "need_retake" for row in rows),
            "wrong_matched": sum(row[mode]["status"] == "matched"
                                 and row[mode]["top3"][0] != row["expected"] for row in rows),
        }
    return {"batch": data.batch, "tutorial_id": tutorial.tutorial_id, "video_version": tutorial.video_version,
            "intent": data.intent, "points": len(rows), "photos": len(set(images)),
            "summary": summary, "results": rows}


def main():
    parser = argparse.ArgumentParser(description="对照同一批照片，仅整图与点选加整图的检索结果")
    parser.add_argument("bundle", type=Path)
    parser.add_argument("cases", type=Path)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    os.environ.setdefault("HF_HOME", str(Path(".codex-build/huggingface").resolve()))
    os.environ.setdefault("OMP_NUM_THREADS", "4")
    try:
        report = evaluate(args.bundle, args.cases)
        if args.report:
            with args.report.open("x", encoding="utf-8") as file:
                json.dump(report, file, indent=2, ensure_ascii=False)
        print(json.dumps(report["summary"], ensure_ascii=False))
        print(f"{report['batch']}，共 {report['photos']} 张照片，{report['points']} 个点位")
    except (ValueError, OSError, RuntimeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
