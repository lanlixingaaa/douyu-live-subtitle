# 斗鱼 · 译听 v3

Windows 11、Edge、Tampermonkey、Python 3.12 x64。测试使用 RTX 4060 Laptop 8 GB。量化结果和未测项见 `SELF-TEST-REPORT.md`。此目录为只读交付副本。

## 开启

1. **正式切换前，在原 v2 服务的控制台按 Ctrl+C 停止旧服务**，确认 18766 已释放。保留 v2 时可在本目录执行 `cmd /c asr\start.cmd --port 18767`，只在该端口空闲时使用。不要同时启用两份直播脚本。
2. 正式使用双击 `asr\start.cmd`。它只向 `F:\Workbench\opencode\douyu-live-subtitle\v3\runtime` 安装环境并缓存模型。首次需联网；检查依赖、CUDA 包及 5 个模型文件的 SHA256。模型约 1.62 GB，另需依赖空间。启动完成访问 `http://127.0.0.1:18766/health`，确认 `model` 为 `large-v3-turbo`。强制 CPU：PowerShell 先设 `$env:DY_CPU='1'` 再启动；CPU 仅保可用，不保证实时。
3. 用油猴安装 `douyu-live-subtitle.user.js`，打开 https://www.douyu.com/6657 ，播放并取消静音。设置中测试本地 ASR；并行安装需将本地地址改为所选端口。DeepSeek 的地址、模型按账号可用性填写，只在油猴面板输入密钥并保存。留空沿用，清除按钮删除。无配置时仅显示原文。
4. 点击开启译听；模型按需加载。双语先显原文，中文逐字补全。点击双语/中文切换，拖动手柄移位，双击复位。设置中可调字号和底色，查看最近一句三段计时，控制台调试级别仅打印计时。静音、低置信或非目标语言会跳过；连续疑似混叠时显示 `[多人重叠说话]`，不分离声源。持续背景音乐或密集单人讲话也可能误触发。
5. 关闭最后一个标签或点停止后进入约 30 秒宽限，异常断页额外等心跳失效约 15 秒。宽限内重开复用。`idle/loading/ready/releasing/released` 可查，服务启动失败另报 error。不要关闭虚拟化或结束其他应用。

音频只发往本机。翻译请求向所选 HTTPS 服务发送当前文本及短上下文，按账号计费；短窗可能提高调用次数。最多两路，最多保留四句，过期和拥堵可丢句；429 后暂停 5 秒。仅油猴存储保存密钥。禁止把密钥填进回放文件或命令。

## 复现（PowerShell，在本交付目录执行）

```powershell
$data='F:\Workbench\opencode\_scratch\douyu-live-subtitle'
$py='F:\Workbench\opencode\douyu-live-subtitle\v3\runtime\env\Scripts\python.exe'
& $py -B asr\fixtures.py
& $py -B asr\check.py --port 18767
& $py -B asr\selftest.py --port 18777 --evidence "$data\lifecycle-run.jsonl"
& $py -B asr\soak.py 18767 > "$data\soak-run.jsonl"
python -B test_edge.py
python -B test_edge.py --live
python -B replay.py v2 --port 18766
python -B replay.py v3 --port 18767
python -B metrics.py $data
python -B scan.py
```

上例假设 v2 正在 18766、v3 正在 18767；按实改端口。`selftest` 另起服务，`soak` 要求服务空闲；各项 GPU 测试应等待前一次 `/health` 已 released 再运行，以免整卡差值混入其他进程。`test_edge`、带端口的 `replay.py` 使用已安装 Playwright 的系统 Python 和本机 Edge；前者用合成流或实页几何检查，后者只跑本地 ASR。`fixtures` 下载 GMU Speech Accent Archive 的 Kaggle 镜像样本，校验 `samples.json` 并生成三条含时间轴的 JSON。音频不随包再分发。`check` 另下载 ModelScope SenseVoice 示例。`metrics` 使用最近秩 P50/P90，缺失翻译记为 None。

## 在油猴中测真实 DeepSeek

1. 执行 `python -B replay.py v2` 和 `python -B replay.py v3`，利用本目录及冻结的兄弟 v2 生成 `$data\v2-replay.user.js` 和 `$data\v3-replay.user.js`。两份均直接复用各版 Chunker、consume、翻译与渲染。回放脚本不绑定播放器。
2. 禁用直播脚本，每次仅启用一份回放版，在 6657 的设置中分别配置本地端口、相同模型和账号。两次均会产生真实 API 费用。选择「1× 回放」导入 `$data` 下的 `accent.json`、`rapid.json`、`overlap.json`，每条单独播放至自动导出，页面保持前台。将下载位置指定为 `$data` 下的独立子目录。仅使用本机生成的样本。
3. 对该目录运行 `python -B metrics.py <目录>`。按相同样本比较 total 的 P50/P90，降幅 = 1 − v3/v2。检查 `captions` 覆盖率、失败和 `events`，不得仅挑成功句。可懂率由人逐条对照原意（未译计失败）；重叠恢复看 `recoveryMT`。回放记录仅含基准音频的时间、识别及译文等信息。随后禁用回放版并恢复直播脚本。

回退：停用 v3 脚本，在 v3 终端按 Ctrl+C，恢复 v2 脚本和原服务；若已切换正式端口，面板恢复 18766。无需清理模型。
