# 译听 · 斗鱼直播中文字幕

在 Edge 观看斗鱼外语直播时，自动把主播说的话识别成文字并译成简体中文，以悬浮字幕显示在播放器内。

**完全本地识别**（Whisper + CUDA），只有识别出的文本会发给翻译接口，音频不出本机。

## 特性

- **多语种自动识别**：英语、日语、韩语，无需手动选语种
- **待命零 GPU**：不点开启就不占显存；点开才加载模型
- **自动释放**：停止或关闭页面 30 秒后释放显存，回到待命
- **低延迟字幕**：短窗切片 + 静音检测，边说边出
- **全屏兼容**：普通 / 网页全屏 / 系统全屏，字幕不遮控制栏
- **可拖拽可持久化**：位置、字号、底色透明度、双语/仅中文模式自动保存
- **隐私默认**：本地服务只监听 `127.0.0.1`，API Key 只存油猴本地存储

## 安装

1. 安装 **Python 3.12 x64**（含 Windows Python Launcher），终端确认 `py -3.12 -V`
2. Edge 安装 [Tampermonkey](https://microsoftedge.microsoft.com/addons/detail/iikmkjmpaadaobahmlepeloendndfphd)，开启「允许用户脚本」
3. 双击最新版本里的 `asr/start.cmd`，首次会自动建虚拟环境、装依赖、下载模型（约 8 GB 空间）；等窗口出现 `READY cuda` 或 `READY cpu`
4. 把 `douyu-live-subtitle.user.js` 全部内容贴进 Tampermonkey 新建脚本并保存
5. 打开直播间，点播放器下方「设置」→ 填自己的 DeepSeek API Key →「测试连通性」→ 关闭设置 → 点「开启译听」

浏览器访问 `http://127.0.0.1:18766/health` 可看服务状态。

## 硬件基线

实测环境：Windows 11（26100）+ Ryzen 9 7940H + **RTX 4060 Laptop 8GB**，Edge + Tampermonkey 5.5.1。

有 CUDA 显卡时用 GPU 推理；没有则自动降级 CPU（速度较慢但可跑）。

## 版本

| 版本 | 状态 | 说明 |
|---|---|---|
| v0-probe | 归档 | 音频捕获通道 / 通信 / 三态全屏探针数据 |
| v1 | ✅ 可用 | 首版 |
| **v2** | ✅ **推荐** | 按需启停、显存自动释放、CSRF 防护 |

请使用 **v2**。

## 已知限制

- 非母语者口音较重的英语识别率偏低（当前模型 `whisper-small`）
- 多人抢话、重叠说话时容易漏句
- 需要自备 DeepSeek API Key（翻译走 DeepSeek）
- 仅支持斗鱼，其他平台需自行适配选择器

## 许可

[MIT](LICENSE)
