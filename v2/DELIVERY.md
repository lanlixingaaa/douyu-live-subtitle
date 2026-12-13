# DELIVERY — `douyu-live-subtitle` v2 交付说明（X → 下一环）

- **交付方**：X（opencode，执行侧）
- **投递路径**：`F:\Workbench\artifacts\douyu-live-subtitle\v2\`
- **依据规格**：`.cherry/10-spec/douyu-live-subtitle.md`（`v3.0-v2-approved`）
- **依据裁决**：`.cherry/20-decision/2026-12-13-douyu-live-subtitle-v2定稿与放行.md`（4 条 P2 操作化细则）

## 交付物清单

| 文件 | 说明 |
|---|---|
| `asr/control.py` | 轻量控制端：五态 `/health`、`/session/{start,heartbeat,stop}`、`/transcribe`、防 CSRF（Origin + `X-Douyu-Subtitle: 1` + 禁 CORS 预检）、按需子进程 + 15s 心跳超时 + 30s 宽限释放 |
| `asr/worker.py` | 独立 CUDA/CPU 推理子进程（stdin/stdout 帧协议），沿用 v1 识别逻辑（英/日/韩自动识别 + 静音/非目标语种/低置信过滤） |
| `asr/prepare.py`、`asr/requirements.txt` | 模型下载校验 + 固定依赖（与 v1 一致） |
| `asr/start.cmd` | Windows 一键启动（零 GPU 待命） |
| `asr/check.py` | 三语识别准确性回归（ModelScope 样本，需网络） |
| `asr/selftest.py` | 五态生命周期 + CSRF + 显存归零自测（离线） |
| `douyu-live-subtitle.user.js` | v2 油猴脚本（clientId/心跳/健康轮询/自定义头 + v1 全部 UI 不倒退） |
| `README.md` | 安装启动 + 按需启停 + 显存验证步骤 |
| `SELF-TEST-REPORT.md` | 逐条对应 spec §5 验收项，含实测命令与结果、未实测项 |
| `evidence/lifecycle.jsonl`、`evidence/asr-accuracy.jsonl` | 实测证据日志 |

## 自测结论

- `selftest.py` 19/19 通过：`idle`（1614 MiB 基线）→ `loading→ready`（2357 MiB，+743）→ `releasing`（30s 倒计时）→ `released`（1586 MiB 回落基线）→ 二次唤醒 `ready`；CSRF 4 项 403；多标签开 2 关 1 不释放、心跳超时兜底释放。
- `check.py` 退出码 0：6/6 外语切片命中，中文/静音/噪声/音乐无输出。
- 凭据扫描 0 命中；`v1/` 与 `v0-probe/` 未改动（SHA-256 见报告 §5）。

## 【下一环】

- **交给**：人（H）——在 `.cherry/30-review/accept/` 对 `artifacts/douyu-live-subtitle/v2/` 判 **PASS / BLOCK**（X 不得代签；如需，由直属秘书按人口述代录并注明「结论由人给出」）。
- **要他做的具体动作**：按 `SELF-TEST-REPORT.md` 的实测命令复核，重点在 `https://www.douyu.com/6657` 实页验证三项未实测项（三态全屏/防遮挡 UI、DeepSeek 翻译端到端、`pagehide` 同步注销送达），再写结论文件 `30-review/accept/douyu-live-subtitle-v2-PASS.md` 或 `-BLOCK.md`。
- **依据**：`10-spec/douyu-live-subtitle.md` §5 验收方式 + 本报告「未实测项」。
- **写入边界**：人只写 `.cherry/30-review/accept/`；任何 Agent 不得写 `artifacts/` 或代判验收。
