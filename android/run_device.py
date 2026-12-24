"""Install the locally built Android debug APK on one selected USB or virtual device."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
from urllib.error import URLError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
APK = ROOT / "android/app/build/outputs/apk/debug/app-debug.apk"


def resolve_adb():
    name = "adb.exe" if os.name == "nt" else "adb"
    roots = [ROOT / ".codex-build/android/sdk"]
    if os.getenv("ANDROID_HOME"):
        roots.append(Path(os.environ["ANDROID_HOME"]))
    for sdk in roots:
        executable = sdk / "platform-tools" / name
        if executable.is_file():
            return str(executable)
    if executable := shutil.which(name):
        return executable
    raise SystemExit("找不到 adb，请配置 ANDROID_HOME 或把 platform-tools 加入 PATH。")


def main():
    parser = argparse.ArgumentParser(description="将调试包安装到指定 Android 设备并连接本机服务")
    parser.add_argument("--serial", help="adb devices 中的设备序列号")
    parser.add_argument("--port", type=int, default=8002, help="电脑上的教程服务端口，设备端仍使用 8002")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("端口号须为 1 到 65535")
    if not APK.is_file():
        parser.error("请先在 android 目录执行 gradlew.bat :app:assembleDebug。")
    try:
        with urlopen(f"http://127.0.0.1:{args.port}/api/v1/session", timeout=5) as response:
            session = json.load(response)
        print("当前教程", session["tutorial"]["tutorial_id"], "检索模式", session["retrieval_mode"])
    except (URLError, OSError, ValueError, KeyError, TypeError) as exc:
        raise SystemExit("请先启动 Android 联调服务并等待模型加载完成。") from exc

    adb = resolve_adb()
    lines = subprocess.check_output([adb, "devices"], text=True).splitlines()
    devices = [line.split()[0] for line in lines if line.split()[1:2] == ["device"]]
    if not devices:
        parser.error("没有已授权的在线设备，请检查 USB 调试或先启动模拟器。")
    if not args.serial and len(devices) != 1:
        parser.error("有多台设备，请用 --serial 指定其中一台。" + " / ".join(devices))
    target = args.serial or devices[0]
    if target not in devices:
        parser.error("指定设备未连接或尚未授权。")
    command = [adb, "-s", target]
    subprocess.run(command + ["reverse", "tcp:8002", f"tcp:{args.port}"], check=True)
    subprocess.run(command + ["install", "-r", str(APK)], check=True)
    subprocess.run(command + ["shell", "am", "start", "-W", "-n", "cn.jiezhezuo.app/.MainActivity"], check=True)


if __name__ == "__main__":
    main()
