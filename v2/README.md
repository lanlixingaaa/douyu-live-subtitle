# 译听 · 斗鱼直播中文字幕（v2 · 按需加载模型 / 自动释放显存）

Windows 11 x64 / Edge + Tampermonkey。播放器音频在本机识别英语、日语、韩语，油猴将识别出的外语短句发给 DeepSeek 译为简体中文。默认关闭，每次打开房间后手动开启。无需共享屏幕或安装虚拟声卡。

**v2 相比 v1 的核心变化**：本地服务改为**轻量控制端**，平时待命**零 GPU 占用**；只有点击「开启译听」才按需拉起独立 CUDA 推理子进程；点击「停止」或关闭所有译听标签页后，经 **30 秒空闲宽限**自动销毁子进程、归还显存；之后无须重启终端即可二次唤醒。v1 的识别/翻译/UI 全部保留，不倒退。

## 首次安装

1. 安装 **Python 3.12 x64**（含 Windows Python Launcher），终端确认 `py -3.12 -V`。电脑需有 Windows 自带 `curl.exe`、VC++ 2015–2022 x64 运行库。建议更新 NVIDIA 驱动并预留约 8 GB 空间。模型和运行库首次联网下载，未打包进交付目录。
2. 双击 `asr\start.cmd`。首次会创建独立环境、安装依赖、下载并校验 Whisper Small 多语模型。**等到出现 `IDLE zero-GPU control http://127.0.0.1:18766/health`** 并保持窗口运行。此时打开 <http://127.0.0.1:18766/health>，应看到 `"state": "idle"`、`"workerAlive": false`，且 `nvidia-smi` 无本项目进程——这就是「待命零显存」。运行目录默认 `F:\Workbench\opencode\douyu-live-subtitle\runtime`，后续直接双击复用。只在本机 IPv4 回环监听。
3. 在 Edge 安装并启用 Tampermonkey，扩展详情开启「允许用户脚本」。新建脚本，用 `douyu-live-subtitle.user.js` 的**全部内容**替换模板，保存。已参与 v1 联调的用户请停用旧脚本再启用 v2，避免同时运行两份。
4. 打开或刷新 <https://www.douyu.com/6657>，让视频正常播放、打开音量。播放器下方点「设置」→「测试本地 ASR 状态」，应显示「待命 · 零显存」或「就绪 · CUDA/CPU」。输入自己的 API Key，点「测试 DeepSeek 连通性」（会实际请求一句翻译，消耗额度）。
5. 关闭设置，点「开启译听」。面板会依次显示 **模型加载中… → 就绪 · CUDA**（此刻才占用显存）。未配置密钥时只显示识别原文，不请求翻译。点「停止」后面板进入「宽限待释放 · Ns」，30 秒后回到「已释放 · 零显存」。

## 按需启停与显存释放（v2 验证要点）

| 动作 | `/health` 状态变化 | `nvidia-smi` 显存 |
|---|---|---|
| 启动服务后（未点开启） | `idle`（`workerAlive:false`） | 无本项目占用（基线） |
| 点击「开启译听」 | `loading` → `ready`（`device:cuda`） | 上升约 0.7 GB |
| 点击「停止」 | `releasing`（`graceRemainingSec` 倒数 30s）→ `released` | 30s 后归零 |
| 直接关标签页 | 心跳超时 15s → `releasing` → `released` | 约 45s 内归零 |
| 多标签（开 2 关 1） | 仍 `ready`，`activeCount:1`，不释放 | 保持占用 |
| 释放后再次开启 | `loading` → `ready`（无须重启终端） | 再次上升 |

- 每打开一个译听标签页会注册一个独立 `clientId`，每 5 秒心跳保活，超过 15 秒无心跳自动剔除。只要还有任一活跃标签页（`activeCount>=1`）就绝不释放模型；全部关闭后才进入 30 秒宽限倒计时，宽限内再次开启立即复用。
- 本地服务不响应 CORS 预检（`OPTIONS` 一律 403），所有变更/转写接口强制要求自定义头 `X-Douyu-Subtitle: 1` 且 `Origin`（若存在）必须为 `https://www.douyu.com`，否则 403，防止任意网页误唤醒 GPU。

## 使用与数据

- 「双语 / 中文」显示当前模式，点击切换。拖动左侧点阵手柄，双击复位；字号、底色透明度、位置、模式自动保存。字幕文字可穿透点击；页面全屏和系统全屏请用播放器自带按钮。
- 本地地址默认 `http://127.0.0.1:18766`，翻译 Base URL 默认 `https://api.deepseek.com`，模型默认 `deepseek-v4-flash`。只填基础路径，脚本追加 `/chat/completions`。`@connect *` 用于用户自选域名，更换域名需清除或重填密钥。
- 密钥只存个人油猴存储（`GM_setValue`），服务不接收翻译配置，不保存音频/原文/译文。**请勿把密钥写进脚本、命令或报告。**
- 点「停止」释放采集流、取消请求并清屏，同时注销本地会话。关闭标签页会尽力同步注销，服务端心跳超时兜底。停用油猴脚本并刷新即可恢复无字幕页面。

## 服务及复测

以下在 `asr` 目录用 **cmd.exe** 执行。只在端口冲突时改端口，并同步修改面板本地地址：

```bat
start.cmd --port 18768
```

没有可用 CUDA 时会自动回退到 CPU。首次安装前可用 `set "DY_CPU=1"` 跳过 GPU 包；已安装时可用 `start.cmd --cpu`。

`requirements.txt` 固定 Python 核心及传递依赖。启动脚本另装 `nvidia-cublas-cu12==12.6.4.1`、`nvidia-cudnn-cu12==9.5.1.17` 到隔离目录。`prepare.py` 从 ModelScope 下载四个模型文件并逐个校验 SHA-256。

**生命周期与显存自测**（离线，不依赖斗鱼开播，会真实拉起 CUDA 子进程并走完五态与显存归零）：

```bat
F:\Workbench\opencode\douyu-live-subtitle\runtime\env\Scripts\python.exe -B selftest.py --port 18777
```

退出码 0 表示全部 19 项通过；原始结果写 `evidence/lifecycle.jsonl`。

**三语识别准确性复测**（需网络，从 ModelScope 拉取公开英/日/韩/中样本，经会话闭环送入本地服务，不请求翻译）：

```bat
F:\Workbench\opencode\douyu-live-subtitle\runtime\env\Scripts\python.exe -B check.py --port 18766
```

退出码 0 表示 6 段外语切片均命中对应语种，中文/静音/白噪声/合成和弦均无输出。

接口契约：`GET /health` 返回五态机读字段 `state / ready / workerAlive / workerPid / device / activeCount / graceRemainingSec / lastReleasedAt`；`POST /session/start`、`/session/heartbeat`、`/session/stop` 收 `application/json` 的 `{"clientId": "..."}`；`POST /transcribe` 收 `application/octet-stream`（16 kHz 单声道有符号 PCM16 小端，8000–96000 字节）。以上四类 POST 均需带 `X-Douyu-Subtitle: 1` 头。

## 排障

| 现象 | 操作 |
|---|---|
| 安装时找不到 Python、DLL 或网络超时 | 检查 `py -3.12 -V`、VC++ x64 和磁盘空间。可先在 cmd 执行 `set "PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple"` 再启动。下载校验失败请重试，勿跳过校验。 |
| 一直 `idle` 或点开启后停在「模型加载中」 | 确认健康页 `state` 与 `device`；若 `error` 看服务窗口 stderr。无 CUDA 时自动 `device:"cpu"`。 |
| 停止后显存未归零 | 服务端 30s 宽限期满才释放；检查 `GET /health` 是否已 `released`，再查 `nvidia-smi`。极端情况下子进程会被 `taskkill /T` 整树强杀。 |
| 本地未连接 | 检查窗口是否仍在、地址端口是否对应。请允许油猴访问回环地址。 |
| 无控制条或等待音轨 | 确认脚本已启用、允许用户脚本、处于真实直播房间；关闭登录浮层，点击播放、取消静音，再关开译听。 |
| 401 / 402 / 429 / 超时 | 依次检查密钥、余额、限流、网络和模型。429 后暂停 5 秒，鉴权/余额错误暂停 60 秒。 |
