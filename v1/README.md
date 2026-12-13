# 译听 · 斗鱼直播中文字幕

Windows 11 x64 / Edge + Tampermonkey。播放器音频在本机识别英语、日语、韩语，油猴将识别出的外语短句发给 DeepSeek 译为简体中文。默认关闭，每次打开房间后手动开启。无需共享屏幕或安装虚拟声卡。

## 首次安装

1. 安装 **Python 3.12 x64**（包含 Windows Python Launcher），在终端确认 `py -3.12 -V`。电脑需有 Windows 自带的 `curl.exe`、VC++ 2015–2022 x64 运行库。建议更新 NVIDIA 驱动并预留约 8 GB 空间。模型和运行库首次联网下载，未打包进交付目录。
2. 双击 `asr\start.cmd`，首次会创建独立环境、安装依赖、下载并校验 Whisper Small 多语模型。**等到 `READY cuda` 或 `READY cpu`**，保持该窗口运行。打开 <http://127.0.0.1:18766/health>，确认 `ready` 为 `true`。运行目录默认 `F:\Workbench\opencode\douyu-live-subtitle\runtime`，后续直接双击复用。只在本机 IPv4 回环监听。
3. 在 Edge 安装并启用 Tampermonkey，在扩展详情开启「允许用户脚本」。新建脚本，用 `douyu-live-subtitle.user.js` 的**全部内容**替换模板，保存。已参与联调的用户请在原脚本中更新，避免同时运行两份，并停用探针和临时样本脚本。
4. 打开或刷新 <https://www.douyu.com/6657>，让视频正常播放，打开音量。播放器下方点「设置」→「测试本地 ASR 状态」。出现 CUDA 或 CPU 后，在面板输入自己的 API Key，点击「测试 DeepSeek 连通性」。该按钮实际请求一句简短翻译，会使用 API 额度。设置面板可上下滚动。
5. 关闭设置，点击「开启译听」。未配置密钥时只显示识别原文，不请求翻译。中文直播、长时间静音或低置信度片段无译文属于预期。切换直播间后如脚本未加载，刷新该房间。

## 使用与数据

- 「双语 / 中文」显示当前模式，点击切换。拖动左侧点阵手柄，双击手柄复位；字号、底色透明度、位置、模式自动保存。字幕文字可穿透点击；页面全屏和系统全屏请使用播放器自带按钮。
- 本地地址默认 `http://127.0.0.1:18766`，翻译 Base URL 默认 `https://api.deepseek.com`，模型默认 `deepseek-v4-flash`。只填基础路径，脚本追加 `/chat/completions`。兼容端点需支持 HTTPS 与此接口。`@connect *` 用于用户自选域名，更换域名需清除或重填密钥。测试按钮会先保存面板内的连接配置。
- 密钥由个人油猴存储保存，已保存时留空沿用，「清除密钥」可清空。服务不接收翻译配置，不保存音频、原文或译文。只有当前句和同语种的最近一句原文用于在线翻译。请勿把密钥写进脚本、命令或报告。
- 「设置」底部显示本页最近三句估算时间。原文/译文时间从分片内最后一个高于能量阈值的 20 ms 窗到字幕渲染帧；ASR 为服务端推理时间。强制切片、播放缓冲及噪声会影响估算。短句可能被截断，重叠人声、专名及歌曲不能保证准确。
- 点「停止」释放采集流、取消请求并清屏。关闭时先停译听，再在服务终端按 Ctrl+C。停用油猴脚本并刷新即可恢复无字幕页面；无需修改系统服务或驱动。

## 服务及复测

以下在 `asr` 目录用 **cmd.exe** 执行。只在端口冲突时改端口，并同步修改面板的本地地址：

```bat
start.cmd --port 18768
```

没有可用 CUDA 时会自动回退到 CPU 并打印提示。可在首次安装前用以下命令跳过 GPU 包；已安装时可用 `start.cmd --cpu`：

```bat
set "DY_CPU=1"
start.cmd
```

`requirements.txt` 固定 Python 核心及传递依赖。启动脚本另外安装 `nvidia-cublas-cu12==12.6.4.1`、`nvidia-cudnn-cu12==9.5.1.17` 到隔离目录。`prepare.py` 从 ModelScope 的 `pengzhendong/faster-whisper-small` 下载四个文件并逐个验证 SHA-256。若需使用新的运行目录，在同一个 cmd 窗口中先设 `set "DY_HOME=F:\Workbench\opencode\douyu-live-subtitle\runtime-alt"` 再执行启动命令。

服务启动后，另开终端，在 `asr` 目录运行以下命令。若改过运行目录或端口，请相应替换：

```bat
F:\Workbench\opencode\douyu-live-subtitle\runtime\env\Scripts\python.exe -B check.py --port 18766
```

此可选测试从 ModelScope 读取并校验四段公开语音，在内存中解码，送入本地服务；不请求翻译。退出码 0 表示六个目标语种切片均有对应语种原文，两个中文和静音、白噪声、合成和弦均无输出。请先暂停其他客户端，避免争用。

接口：`GET /health` 返回 `ready/device/model/count`；`POST /transcribe` 仅收 `application/octet-stream`，16 kHz 单声道有符号 PCM16 小端、无文件头，8000–96000 字节。返回 `state/lang/confidence/text/ms`。`confidence` 是语种概率，非逐字正确率。一次只接受一个推理任务，忙时返回 429。

## 排障

|现象|操作|
|---|---|
|安装时找不到 Python、DLL 或网络超时|检查 `py -3.12 -V`、VC++ x64 和磁盘空间。确认可访问 PyPI 与 ModelScope。可先在 cmd 执行 `set "PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple"` 再启动。下载校验失败请重试，不要跳过校验。|
|出现 `READY cpu` 或速度慢|检查 `nvidia-smi`、显存、驱动与 GPU 包安装日志；关闭其他重负载程序再重启服务。CPU 能工作，但可能跳过排队的旧片段。|
|本地未连接|检查窗口是否仍在、地址端口是否对应，浏览器打开健康页。若端口被占用请换端口。请允许油猴访问回环地址。|
|无控制条或等待音轨|确认脚本已启用、允许用户脚本、处于真实直播房间；关闭登录浮层，点击播放、取消静音，再关闭并重开译听。|
|401 / 402 / 429 / 超时|依次检查密钥、余额、限流、网络和模型。429 后暂停 5 秒，鉴权或余额错误暂停 60 秒；保存新配置可重新开始。积压时只保留最新两句。|
