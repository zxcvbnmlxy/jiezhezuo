"""Prepare a seekable Android copy and extract frames on its exact time grid."""
from pathlib import Path
import subprocess

FPS = 25
FRAME_MS = 1000 // FPS


def _ffmpeg(source: Path, *options: str, timeout: int) -> str:
    try:
        from imageio_ffmpeg import get_ffmpeg_exe
    except ImportError as exc:
        raise RuntimeError("请安装 backend/requirements-vision.txt 中的 imageio-ffmpeg") from exc
    if not source.is_file():
        raise ValueError(f"找不到视频 {source}")
    try:
        result = subprocess.run(
            [
                get_ffmpeg_exe(), "-nostdin", "-hide_banner", "-loglevel", "error",
                "-xerror", "-n", "-protocol_whitelist", "file", "-threads", "2",
                "-format_whitelist", "mov,matroska,webm", "-i", str(source.resolve()), *options,
            ],
            capture_output=True, timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError(f"视频处理超时，请检查文件或缩短片段 {source.name}") from exc
    if result.returncode:
        error = result.stderr.decode("utf-8", errors="replace").strip()[:400]
        raise ValueError(f"无法读取或转换视频 {source.name}，请检查格式及完整性。{error}")
    return result.stdout.decode("utf-8", errors="replace")


def normalize_video(source: Path, output: Path) -> int:
    """Return the video track length in milliseconds. Audio and encoder lag must not set it."""
    if source.suffix.lower() not in {".mp4", ".m4v", ".mov", ".mkv", ".webm"}:
        raise ValueError("只接受本地 MP4、M4V、MOV、MKV 或 WebM 视频")
    progress = _ffmpeg(
        source, "-map", "0:V:0", "-map", "0:a:0?",
        "-vf", f"fps={FPS},scale=w='min(1280,iw)':h='min(1280,ih)':"
        "force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1",
        "-c:v", "libx264", "-threads", "2", "-preset", "veryfast", "-crf", "18",
        "-pix_fmt", "yuv420p", "-g", str(FPS), "-c:a", "aac", "-ac", "2",
        "-map_metadata", "-1", "-map_chapters", "-1", "-movflags", "+faststart",
        "-progress", "pipe:1", str(output.resolve()), timeout=900,
    )
    fields = dict(line.split("=", 1) for line in progress.splitlines() if "=" in line)
    frames = int(fields.get("frame", "0"))
    if fields.get("progress") != "end" or frames < 1 or not output.is_file():
        raise ValueError("视频没有完整解码的画面")
    return frames * FRAME_MS


def extract_frame(video: Path, frame_ms: int, output: Path) -> None:
    if frame_ms < 0 or frame_ms % FRAME_MS:
        raise ValueError("抽帧时间须落在转换后的视频帧上")
    # Input seeking decodes from the previous keyframe, not the start of the whole tutorial.
    from imageio_ffmpeg import get_ffmpeg_exe

    try:
        result = subprocess.run(
            [
                get_ffmpeg_exe(), "-nostdin", "-loglevel", "error", "-xerror", "-n",
                "-ss", f"{frame_ms / 1000:.3f}", "-threads", "2", "-i", str(video.resolve()),
                "-map", "0:v:0", "-frames:v", "1", "-update", "1", str(output.resolve()),
            ],
            capture_output=True, timeout=30,
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError(f"抽取 {frame_ms} ms 画面超时") from exc
    if result.returncode or not output.is_file() or output.stat().st_size == 0:
        raise ValueError(f"无法抽取 {frame_ms} ms 的画面，请检查参考时间")
