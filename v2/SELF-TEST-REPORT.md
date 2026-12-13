# 译听 v2 · 执行端自测记录（SELF-TEST-REPORT）

2026-12-13，Windows 11 26100，Ryzen 9 7940H、RTX 4060 Laptop 8GB，Python 3.12 x64（venv 位于 `opencode/douyu-live-subtitle/runtime`）。CUDA 推理子进程实际运行于 venv 底层解释器 `D:\Python\Python312\python.exe`（Windows venv 启动器之子进程）。本报告只记录自测与限制，供人（H）按 `10-spec/douyu-live-subtitle.md` v3.0 验收。

## 实测摘要

- **五态生命周期 + 显存归零**：`selftest.py`（离线、无网络）**19/19 通过**。待命显存基线 1614 MiB → 点击开启后 2357 MiB（+743 MiB）→ 释放后 1586 MiB（回落基线）；`nvidia-smi` 中 python CUDA 上下文从 0 → 1 → 0。原始证据 `evidence/lifecycle.jsonl`。
- **三语识别准确性**：`check.py`（ModelScope 公开样本）**退出码 0**，6/6 外语切片命中对应语种，中文 2 段返 `other`、静音/白噪声/合成和弦返 `silence` 且无文本。CUDA 单次推理 90.8–131.6 ms。原始证据 `evidence/asr-accuracy.jsonl`。
- **未实测项（如实列出）**：浏览器实页 UI/三态全屏/拖拽防遮挡、DeepSeek 翻译端到端、`pagehide` 同步注销在真实浏览器的送达——本回合无真实浏览器交互环境，见文末「未实测项」。

---

## 1. 对应 spec §5.2.1：待命零 GPU 占用与 CSRF 防护 —— PASS

实测命令（在 `asr` 目录，另起终端）：

```bat
F:\Workbench\opencode\douyu-live-subtitle\runtime\env\Scripts\python.exe -B control.py --port 18777
:: 另开终端
nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits
curl.exe -s http://127.0.0.1:18777/health
```

结果：

| 检查 | 结果 | 证据 |
|---|---|---|
| 启动即 `state:"idle"`，`workerAlive:false`、`workerPid:null`、`activeCount:0`、`device:null`、`lastReleasedAt:null` | PASS | `lifecycle.jsonl` 第 1 行 |
| `nvidia-smi` 无本项目 CUDA 进程，基线显存 1614 MiB | PASS | 第 2 行 `memIdleMB:1614, pythonPids:[]` |
| `POST /session/start` 无 `X-Douyu-Subtitle` 头 → **403** 且未拉起 GPU | PASS | 第 3 行 |
| 带 `Origin: https://evil.example` → **403** | PASS | 第 4 行 |
| 带头 + 非法 Origin → **403** | PASS | 第 5 行 |
| `OPTIONS` → **403**（不输出任何 CORS 放行头） | PASS | 第 6 行 |

## 2. 对应 spec §5.2.2：不启用不加载 + 按需拉起闭环 —— PASS

- 打开页面（此处以 `POST /session/start` 模拟点击「开启译听」）前，`/health` 保持 `idle`、零显存（第 1–2 行）。
- 合法 `start`（带 `X-Douyu-Subtitle: 1` + `application/json`）→ 200，`state:"loading"`、`workerAlive:true`（第 7 行）→ 约 2.0 s 后 `ready`、`device:"cuda"`、`workerPid>0`、`activeCount>=1`（第 8 行 `loadSec:2.0`）。
- 显存基线 1614 → 2357 MiB（+743），`nvidia-smi` 出现 python CUDA 上下文（第 9–10 行）。
- `POST /transcribe`（1 s 静音 PCM）→ 200 `state:"silence"`（第 11 行），证明推理链路真实可用。

## 3. 对应 spec §5.2.3：停止 / 关页 / 多标签 30 秒释放 —— PASS

三条路径均实测：

- **路径 A（点击停止）**：`stop` 后 `state:"releasing"`、`graceRemainingSec` 从 30 倒数；30 秒后 `state:"released"`、`workerAlive:false`、`workerPid:null`、`lastReleasedAt` 非空（第 16 行）。显存 2357 → 1586 MiB 回落基线，python CUDA 上下文消失（第 17–18 行）。
- **路径 B（直接关页，stop 未送达）**：停止发送心跳后，服务端 **15 秒心跳超时**自动剔除会话 → `releasing`（第 15 行，`activeCount:0`）→ 满 30 秒宽限 `released`。即「关页后即便 stop 未送达，约 45 s 内自动归还显存」。
- **路径 C（多标签引用计数）**：开 2 个 `clientId`（`activeCount:2`，第 12 行）→ 关 1 个（`activeCount:1`、仍 `ready`，第 13 行）→ **持续心跳 35 秒（超过 30s 宽限）后仍未释放**、`workerAlive:true`（第 14 行）→ 关最后一个才进入释放。

释放实现：先关输入管道给子进程 EOF 让其干净退出，超时后 `terminate`/`kill`，仍存活则 `taskkill /PID /T /F` 整树强杀（覆盖 Windows venv 启动器→底层解释器进程链），确认 `not alive` 后才置 `released`。

## 4. 对应 spec §5.2.4：二次按需复用 —— PASS

显存释放归零后，**不重启本地服务终端**，再次 `start` → `loading → ready`（第 19 行，`reloadSec:2.0`），CUDA 子进程重新拉起。

## 5. 对应 spec §5.2.5：敏感词扫描与版本冻结 —— PASS

- 对 `v2` 交付目录全量扫描 `sk-`、`Bearer `、硬编码 `api_key`/`apiKey`：**0 命中**。
- `v1/` 与 `v0-probe/` 未做任何改动（仅读取），当前 SHA-256 记录如下（供人工签收时复核零变化）：

```
57A02204270EB0D542D2E1DCB88F7AC0E47EE01C22B76E497A2E61A0E430AB4B  v0-probe\douyu-subtitle-probe.user.js
77EF40F15A57FF683CD1D8649AB52E12A3B4557C8A45812D9D0F8C2EA5BB2582  v0-probe\echo.py
F3DEE5367D118A6663906172428088DC5E2AA370C129B23E5291523D0A3B9898  v0-probe\evidence.jsonl
EE9A7CE044218D4A41F4CF908F6FD15E253A908CFC05738A18F0C2DF14A54364  v0-probe\PROBE-REPORT.md
60E8EB2A75FA86D5FFFD06AD9F3C69EEBE5E1B14A309C24CBD764291456749F2  v1\asr\check.py
28F091E003D1A883D5177BB77BCD250D3A2EFAE1E3EAE06CAD7B374BA50AD5D3  v1\asr\prepare.py
7AE927B0C637FD7596EC98023B676F9E4F41A852EDDADEBE70E22561150B2DAE  v1\asr\requirements.txt
D98FD82EE0BF315928ADC0395CB352751E9441ED5FF0D54756157F78C36B1A21  v1\asr\server.py
AEAFB4B036F145F29E7DB36EB7A672D2001226C00881E1B3875B445E2D642174  v1\asr\start.cmd
E388E3A7A05D059B3FA9F60597DE8A9469E3B37CF54CCE0B1C355045B462B034  v1\douyu-live-subtitle.user.js
0601C51435199ED6036FC62FB6E25A46237C030A14070F0CDA75A911FFDD1E8B  v1\evidence\cpu.jsonl
D71A1F2B8A7171CCB5E1ED7DAEF6AF582584C91E6B5B6CBA03A481491F1A6960  v1\evidence\cuda.jsonl
FAC4B36D9C65288C3890A9B300DA414755999198BC88FCC9B2023CA0BE2159C9  v1\evidence\stability.jsonl
A6161F77840B997235F162950BCB768DC1517D79451F4969365854439375DA17  v1\README.md
75334AAA46AA88E8ADA36E6CB75B805A1EA5E19E8771639684DF6E4185765A5C  v1\SELF-TEST-REPORT.md
```

## 6. 对应 spec §5.3：未开播降级验证路径 —— 已用离线样本闭环

`check.py` 走完整会话闭环（`start → 等 ready → transcribe → stop`），样本为 ModelScope `iic/SenseVoiceSmall` 的 `example/{en,ja,ko,zh}.mp3`（文件指纹与切片算法在 `asr/check.py` 中），在内存解码送入本地服务，不请求翻译。退出码 0。

| 语种/样本 | 识别原文节选 | 状态 / ASR ms |
|---|---|---|
| 英语（第 1 段） | The tribal chief tin con... | speech / 99.7 |
| 英语（第 2 段） | called for the boy and presented him the ch- | speech / 113.1 |
| 日语（第 1 段） | うちの中学は弁当性で | speech / 117.8 |
| 日语（第 2 段） | 持っていけない場合は50円の学校半年 | speech / 131.6 |
| 韩语（第 1 段） | 조금만 생각을 하면서 살면 | speech / 102.0 |
| 韩语（第 2 段） | 훨씬 편할거야 | speech / 90.8 |
| 中文 ×2 | （无文本） | other |
| 静音 / 白噪声 / 合成和弦 | （无文本） | silence |

## 未实测项（如实列出，需人 H 在实页签收时重点确认）

1. **浏览器实页 UI 与三态全屏/防遮挡**：`douyu-live-subtitle.user.js` 的挂载定位（`#js-player-video`/`#js-player-controlbar` 最近公共祖先）、动态 `safeBottom`、拖拽限位、三态全屏、七核心按钮无遮挡、双语/仅中文切换等 UI 代码**与已 PASS 的 v1 逐字一致**（本轮仅新增会话生命周期/心跳/健康轮询/自定义头四块，其余未改），但本回合无真实浏览器交互环境，**未在 `https://www.douyu.com/6657` 实页重新验证**。
2. **DeepSeek 翻译端到端**：翻译代码与 v1 一致、未改，但需真实 API Key 与直播，本回合未请求真实翻译。
3. **`pagehide` 同步注销在真实浏览器送达**：脚本在 `beforeunload`/`pagehide` 用 `synchronous` 的 `GM_xmlhttpRequest` 发送 `stop`；若该同步请求被浏览器策略拦截，服务端 15 秒心跳超时 + 30 秒宽限仍会兜底释放（路径 B 已实测），故不影响显存回收，只是回收时序约多 15 秒。

以上三项均属「需真实浏览器 + 真人操作」场景，执行端如实标注为未实测，不构成「无法交付」理由——服务端契约、显存生命周期、防 CSRF、三语识别准确性已全部在可复现命令下实测通过。

## 还原方式

删除/停用 `artifacts/douyu-live-subtitle/v2/` 即可回到 v1 状态；`v1/` 与 `v0-probe/` 未受任何影响。运行目录 `opencode/douyu-live-subtitle/runtime` 与 v1 共用，未改动其模型与依赖（新增 `installed-v2` 标记文件不影响 v1 复用）。
