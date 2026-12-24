# 接着做 · Android 调试版

首版使用原生 Java 界面，支持 Android 9 及以上。电脑运行模型，手机通过 USB 连接本机接口，或连接团队部署的 HTTPS 服务。调试包需要配套服务才能检索，使用合成素材验证流程。

## 在当前电脑试用

1. 用 VS Code 打开仓库根目录。在「运行和调试」选择「接着做 · Android + DINOv2 联调」并启动。已启动时无需重复启动。等待终端显示服务已监听 8002。
2. 打开手机开发者选项中的 USB 调试，连接电脑并在手机上授权。已经有调试 APK 时，在 VS Code 运行任务「接着做 · 安装调试 APK 并连接本机服务」。任务会在唯一已授权的设备安装本仓库的 APK 并启动应用。多台设备时从根目录执行 `python android/run_device.py --serial 设备序列号`。
3. 右上角显示「AI 已连接」后，点合成示例图中的内轴或外壳并查找。内轴应排在 0.5 至 2.5 秒，外壳应排在 3.5 至 5.5 秒。点中间空白区域应提示补拍。点「已做到这步」会跳过这一步和之前的装配步骤，保存进度时按教程和视频版本区分。
4. 拔线或重启设备后如连接失败，重新执行 `adb reverse tcp:8002 tcp:8002` 并点右上角重连。USB 默认地址为 `http://127.0.0.1:8002`。右上角也可改为自己的 HTTPS 服务根地址。只连接可信服务，点查找时会提交压缩后的照片和所选点位。

### 试用包装编号识别

准备好下方的 Android 构建环境和 [视觉虚拟环境](../backend/README.md)，并构建 0.4.0 调试包。默认的两步教程没有同形组。体验包装编号时，在 VS Code 中运行「接着做 · 同形零件与包装编号」，等服务监听 8014 后执行任务「接着做 · 安装并连接包装编号演示」。也可以从仓库根目录分别在两个终端运行以下命令。

```powershell
.\.codex-build\vision-venv\Scripts\python.exe -m backend.run_demo --variants --port 8014
python android/run_device.py --port 8014
```

首次启动会根据 [示例表](../demo/variant-steps.csv) 和视频构建资料包，输入未变时复用缓存。此示例与手动导入的教程分开存储。多设备可在安装命令后追加 `--serial 设备序列号`。设备端仍用 USB 默认地址。改回普通演示时启动原来的 8002 服务，再执行不带 `--port` 的安装命令。

1. 点左侧内轴，查找装配片段。出现 20 mm 和 30 mm 两个选项后，点「拍包装」「选标签图」或「手输编号」。
2. 将完整编号单独放在一行，例如 `示例-002/B`，或使用 `厂家编号：示例-002/B`。标签照片由手机端的 [ML Kit 中文文字识别](https://developers.google.com/ml-kit/vision/text-recognition/v2/android) 处理，应用不会把它发给教程服务。查找装配片段时仍会上传原装配照片和点位。
3. 唯一命中当前组时，匹配项会标绿。编号的前导零、大小写和符号都要一致。若匹配到多个编号、别组编号或没有匹配项，请重拍、手输或按实测尺寸选择。
4. 核实包装和实物后点「选这件」。选错可以重选，点「确认完成」才会保存进度。已完成的步骤只可回看。

## 在另一台电脑构建

需要 JDK 17 或 21、Android SDK Platform 35、Build Tools 35.0.0 和 Platform Tools。将 `JAVA_HOME`、`ANDROID_HOME` 指向对应目录。首次运行 Gradle Wrapper 需要下载依赖。以下命令从仓库根目录执行。

```powershell
.\android\gradlew.bat -p android :app:assembleDebug :app:testDebugUnitTest
```

仅给 ARM64 手机构建时，可运行 `.\android\gradlew.bat -p android :app:assembleDebug -Parm64Only=true`。专用包在 `android/app/build/arm64/outputs/apk/debug/app-debug.apk`，用 `adb install -r` 安装后手动执行 `adb reverse tcp:8002 tcp:8014` 连接规格演示。VS Code 安装任务及 `run_device.py` 默认使用通用包。

输出位于 `android/app/build/outputs/apk/debug/app-debug.apk`。Linux 和 macOS 使用 `./android/gradlew -p android :app:assembleDebug :app:testDebugUnitTest`。也可在 Android Studio 打开 `android/`。当前为调试签名，发布包和签名密钥单独管理。

按 [服务端说明](../backend/README.md) 初始化 `.codex-build/vision-venv` 并安装视觉依赖。从仓库根目录启动合成演示，首次使用会下载模型权重。

```powershell
.\.codex-build\vision-venv\Scripts\python.exe -m backend.run_demo
```

脚本从 [示例教程](../demo/tutorial.json) 和 [参考帧](../demo/references.json) 重建两条索引，服务仅监听电脑回环地址。示例图片和视频只验证两个点的检索、回看和进度变化，不能用于推算实物准确率。

## 换成实物教程

按 [视频导入说明](../docs/装配视频导入与验收.md) 准备视频和标注表，生成新版本的资料包。用视觉虚拟环境运行 `python -m backend.run_demo --bundle 资料包版本目录`，省略 `--bundle` 时会载入内置合成样例。

0.2.0 版支持回看已确认的步骤。先确认「安装内轴」，再点选同一位置查找，界面应显示「回看这一步」。播放并退出后，已确认的进度保持不变。此时点外壳，仍能确认下一步。

应用通过 `GET /api/v1/session` 自动发现本次教程。更换后点右上角重连，选择实拍图或拍照。仅使用返回的 `video_url` 回看原片。移动端当前只查询装配动作。对未配置视觉索引的服务会明确显示「模拟模式」。
