# 接着做后端联调

项目首版的用户端是可安装的 Android APK。Android 客户端调用本目录的 FastAPI 服务查询视频片段，`/docs` 供开发人员上传样例照片、验证接口和查看返回字段。

在仓库根目录使用 Python 3.12 或 3.13 启动。

在 VS Code 的「运行和调试」选择「接着做 · 启动联调后端」，按 `F5`。集成终端会显示服务日志。初次运行时先按下方命令创建虚拟环境并安装依赖。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload --reload-dir backend
```

Linux 和 Codespaces 使用 `.venv/bin/python` 执行相同的模块命令。服务启动后，可在 [接口调试页](http://127.0.0.1:8000/docs) 上传照片。

Android 真机联调时，可用 USB 连接已开启调试的设备，在开发电脑执行 `adb reverse tcp:8000 tcp:8000`，然后将调试版 App 的接口地址设为 `http://127.0.0.1:8000`。这会把手机上的 8000 端口转发到开发电脑。正式环境使用团队部署的服务地址。[Android 官方说明](https://developer.android.com/develop/ui/views/layout/webapps/access-local-server#set-up-reverse-port-forwarding-with-adb)

## 资料包及编号

`GET /api/v1/tutorials/demo-assembly?video_version=v1` 返回组件、零件、步骤和片段。项目用 `tutorial_id` 区分教程，`video_version` 对应这一份视频的剪辑版本。每个片段引用一个步骤，每个步骤引用一个零件。一个零件可以对应安装、检查或拆卸的不同步骤。

[样件资料包](demo_tutorial.json) 中，`part-inner-shaft` 是内轴，安装对应 `step-03`，检查缺口和拆出内轴各有独立步骤。视频时间为联调样例，`video_url` 和 `preview_url` 暂用 `null`。

### 使用组员提供的资料包

仅有原视频和动作时间时，可以直接使用 [视频导入与对照测试工具](../docs/装配视频导入与验收.md)。已有 JSON 清单的团队可以继续按下方方式接入。

复制样件资料包的结构到素材目录，用实际的 `tutorial_id`、`video_version`、零件、步骤和片段时间替换样例。设置 `JIEZHEZUO_TUTORIAL_MANIFEST` 指向这份 JSON，再启动后端。一个后端进程使用一份资料包，未配置时使用内置样件。Android 的教程请求和照片查询都要传当前资料包的教程及视频版本。

使用部署后可访问的原片时，将地址填写在 `video_url`。使用本机原片时，填写 `video_file`，例如 `media/assembly.mp4`，将文件放在资料包目录内。后端会在教程响应中提供带版本参数的 `video_url`。Android 将这种相对地址与 API 所在主机拼接，可通过 HTTP `Range` 按字节读取原片并定位，访问其他版本返回 `404`。视频和标注更新时一起更新 `video_version` 并重建索引。[Starlette 文件响应](https://starlette.dev/responses/#fileresponse)

## Android 联调

`GET /api/v1/session` 返回 `tutorial` 和 `retrieval_mode`。前者使用下发给客户端的教程结构，包含可访问的版本化视频地址，后者在加载检索器后为 `visual`，无检索器时为 `fixture`。服务切换资料包后，客户端重新读取当前会话再查询。使用 [Android 联调说明](../android/README.md) 启动打包的双片段示例。

## 点选查询

`POST /api/v1/clip-queries` 接收 `multipart/form-data`。

- `photo` 是 JPEG、PNG 或 WebP，文件最多 10 MiB，解码尺寸不超过 3000 万像素。
- `x` 和 `y` 是纠正朝向后照片上的归一化点位，范围均为 `0–1`。手机应按照片实际显示区域换算坐标。后端按 EXIF 统一朝向，把点位换算成像素坐标，再裁出边长为短边 35% 的正方形。
- `tutorial_id` 和 `video_version` 使用当前资料包中的值。内置样件使用 `demo-assembly` 和 `v1`。
- `intent` 可选，支持 `assemble`（装配）、`inspect`（检查）和 `disassemble`（拆卸）。`confirmed_step_id` 可选，传当前教程中最近确认完成的步骤。

```powershell
curl.exe -X POST http://127.0.0.1:8000/api/v1/clip-queries -F "photo=@photo.jpg" -F "x=0.75" -F "y=0.5" -F "tutorial_id=demo-assembly" -F "video_version=v1" -F "intent=inspect"
```

响应中的 `selection` 包含校正后的宽高、零起点的像素点位和裁剪边界。裁剪边界的右边及下边为不含边界的终点。Android 可用这些数据核对显示点位与后端裁剪是否一致。

`retrieval_mode` 当前为 `fixture`，`score` 为 `null`。例如选择检查会返回「检查内轴缺口」。选择装配并确认完成 `step-03` 后，候选为「装合外壳」。资料包中的装配步骤按操作顺序排列，查询会排除已确认完成的步骤。确认最后一步 `step-10` 后返回 `status=completed` 和空候选列表，Android 可切到完成提示。检查、拆卸仍可按各自的目标查询。

样例候选的状态为 `ambiguous`。视觉检索接入时可直接使用 `backend.photos.prepare_photo` 返回的校正整图和局部裁剪。

上面的检查请求采用一张校正后为 640 × 480 的照片时，响应如下。

```json
{
  "request_id": "8fdda396-ca50-48d8-9ec8-4f09cb0d90a9",
  "tutorial_id": "demo-assembly",
  "video_version": "v1",
  "retrieval_mode": "fixture",
  "status": "ambiguous",
  "selection": {"width": 640, "height": 480, "point": [480, 240], "crop_box": [396, 156, 564, 324]},
  "candidates": [
    {
      "step_id": "step-inspect-inner-shaft",
      "part_id": "part-inner-shaft",
      "clip_id": "clip-inspect-inner-shaft",
      "action_name": "检查内轴缺口",
      "preview_url": null,
      "start_ms": 100000,
      "end_ms": 106000,
      "score": null
    }
  ]
}
```

未知教程版本返回 `404`，不可识别的照片格式返回 `415`，超出图片尺寸或文件大小返回 `413`，无效点位或步骤 ID 返回 `422`。

## 视觉检索接入约定

视觉模块加载匹配的索引后，在服务启动前将一个同步可调用对象注册为 `app.state.clip_retriever`。该对象接收 [`VisualQuery`](retrieval.py)，其中 `photo.image` 和 `photo.crop` 分别是已校正的 RGB 整图和局部图，`photo.point` 为整图上的像素点位。检索范围由 `tutorial_id`、`video_version`、`intent`、`confirmed_step_id` 和 `eligible_clip_ids` 给出，检索只在允许的片段 ID 内排名。

视觉模块返回 `VisualResult`。其中 `tutorial_id` 和 `video_version` 填实际使用的索引对应的教程与视频版本，`matches` 每项包含 `clip_id` 和有限数值 `score`，分数越高越相关。`matched` 和 `ambiguous` 至少返回一项，`need_retake` 和 `review` 的新步骤列表为空。

装配中途，`reviewable_clip_ids` 是已确认的片段，和用于继续装配的 `eligible_clip_ids` 分开比较。若已确认片段明确胜出，接口返回 `status=review`、`candidates=[]` 和独立的 `review_clip`。Android 0.2.0 可播放它，但不会据此修改进度。新旧步骤太相似时提示补拍。最后一步已经确认后仍返回 `completed`。

后端按分数排序，同一个 `clip_id` 保留最高分，最多返回三项。零件、步骤和片段起止时间来自对应版本的教程资料包。配置检索模块后，Android 响应中的 `retrieval_mode` 为 `visual`。最后一步已确认时直接返回 `completed`。

索引版本不符、片段不在允许范围内或结果结构无效时返回 `502`。索引或推理服务暂不可用时，视觉模块抛出 `RetrievalUnavailable`，后端返回 `503`，客户端可以保留照片和点位后重试。默认的 VS Code 启动配置使用 `fixture` 模式，真实索引由视觉模块接入时加载。

## 在本机运行 DINOv2

在同一个终端里生成索引和启动服务。以下命令用独立虚拟环境跑 CPU 版。使用 GPU 时，先按 PyTorch 官方安装页安装对应版本的 CUDA 版 PyTorch，再将 `--device` 和 `JIEZHEZUO_VISUAL_DEVICE` 设为 `cuda`。[PyTorch 安装页](https://pytorch.org/get-started/locally/)

```powershell
python -m venv .codex-build/vision-venv
$vision_py = '.\.codex-build\vision-venv\Scripts\python.exe'
& $vision_py -m pip install --index-url https://download.pytorch.org/whl/cpu torch==2.10.0
& $vision_py -m pip install -r backend/requirements.txt -r backend/requirements-vision.txt
$env:HF_HOME = Join-Path (Get-Location).Path '.codex-build/huggingface'
& $vision_py -m backend.build_visual_index .codex-build/references/manifest.json .codex-build/references/index.json --device cpu
$env:JIEZHEZUO_VISUAL_INDEX = (Resolve-Path .codex-build/references/index.json).Path
$env:JIEZHEZUO_VISUAL_DEVICE = 'cpu'
& $vision_py -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

参考帧清单中的 `image` 使用相对于清单目录的路径，`x` 与 `y` 指照片方向校正后的目标零件点位。相同片段可在清单中出现多次。为外部资料包建索引时，给 `backend.build_visual_index` 增加 `--tutorial-manifest` 并传入该教程 JSON。参考帧清单的教程、视频版本和片段编号必须与这份资料包一致。

```json
{
  "tutorial_id": "demo-assembly",
  "video_version": "v1",
  "index_version": "demo-v1",
  "references": [
    {"clip_id": "clip-install-inner-shaft", "image": "shaft.jpg", "x": 0.25, "y": 0.5},
    {"clip_id": "clip-fit-outer-shell", "image": "shell.jpg", "x": 0.75, "y": 0.5}
  ]
}
```

首次建索引会下载指定版本的 [DINOv2 Small 权重](https://huggingface.co/facebook/dinov2-small)。服务启动时读取同一个本地缓存和索引，启动失败会在终端指出原因。索引记录教程版本、模型修订和预处理版本。相关配置改变后重新生成索引。已经确认完成的装配查询会直接返回 `completed`。其余请求中，若所选操作范围没有索引参考帧，服务返回 `503`。

局部图为纯色时直接返回 `need_retake`。其余查询在一个批次中提取整图和局部图的 384 维特征，与预计算的参考帧特征比较。基线采用 65% 局部和 35% 整图余弦相似度，先按片段去重，再比较首条分数和前两条的分差。`0.55` 和 `0.06` 是目前的临时阈值，需要用真实样件的数据校准。

### 同形零件的规格确认

资料包可声明 [厂家编号、规格和同形组](../docs/装配视频导入与验收.md)。视觉检索命中同形组后，接口返回 `status=choose_part`、空 `candidates` 和按清单顺序排列的 `part_choices`。每项的 `part` 含厂家编号和规格，`clips` 只含这件零件在当前操作下的片段。已完成的片段标记为 `review_only=true`，没有可用片段的选项不可选。组内不展示分数，也不受普通候选三条上限影响。DINOv2 对不同组或组内与组外零件给出接近的最高分时，请求重拍。

## 运行后端测试

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s backend/tests
```
