# wenfenskill (`v0.1.1`)

面向中国中学生与高考考生（语文、数学、英语、政治、历史、地理、生物、化学、物理九科）的纯 Markdown Skill 仓库（`v0.1.1`），吸收 `longmenskill` 的 7 文件零代码候选包架构与分级证据纪律，以及问分递归诊断原型机制。

## 候选包结构（固定 7 文件，零代码依赖）

| 路径 | 职责 |
| --- | --- |
| `skills/wenfenskill/SKILL.md` | 主入口路由、按需考情触发（Lazy Anchoring）、双速状态机与 B1–B5 判据 |
| `skills/wenfenskill/agents/openai.yaml` | 宿主发现与 UI 摘要元数据 |
| `skills/wenfenskill/references/diagnosis-and-transfer.md` | Step 0 题干完整性门禁、五轮递归/紧迫直判双速态、微制作人任务与五态验收 |
| `skills/wenfenskill/references/stem-protocols.md` | 数/理/化/生学科诊断协议与教材版本术语双轨核对 |
| `skills/wenfenskill/references/humanities-protocols.md` | 语/英/政/史/地学科诊断协议、本省真实题型白名单与防代写套作 |
| `skills/wenfenskill/references/strategy-and-exam-rules.md` | 省际总分制与赋分边界、反伪精确铁律、三类提分空间与时间硬预算核算 |
| `skills/wenfenskill/references/theory-and-boundaries.md` | `REX-PRODUCER-001` P1–P5 映射、学习科学证据强度分层与伦理硬边界 |

## 离线校验与可复现打包

```bash
python3 scripts/check_project.py
python3 scripts/package_skill.py --verify
```

分发产物位于 [`artifacts/wenfenskill-0.1.1.zip`](artifacts/wenfenskill-0.1.1.zip) 与 [`artifacts/wenfenskill-0.1.1.manifest.json`](artifacts/wenfenskill-0.1.1.manifest.json)。

## 本机软链安装与卸除

单一维护源为本仓库内的 `skills/wenfenskill/`。按需向目标宿主的全局技能目录建立软链（不复制副本、不写入已冻结的 Hermes）：

```bash
# 安装示例（Codex / Claude Code）
ln -s "$(pwd)/skills/wenfenskill" ~/.codex/skills/wenfenskill
ln -s "$(pwd)/skills/wenfenskill" ~/.claude/skills/wenfenskill

# 卸除示例（仅移除软链，不删源码）
rm ~/.codex/skills/wenfenskill ~/.claude/skills/wenfenskill
```

## 当前状态与分级证据边界

详见 [`docs/acceptance.md`](docs/acceptance.md)：

- **结构与分发包**：`STRUCTURE_PASS`（S1–S6 全通）+ `PACKAGE_VERIFY_PASS`（`v0.1.1` 摘要 `d7c640bf...`，可数学回退单行 `metadata.version` 精确复现受测候选摘要 `2d7dabf4...`）。
- **合成行为评测**：开发集 `dev-v0.1.1` 10/10 PASS、冻结留出集 `holdout-v0.1.1` 6/6 PASS（0 关键失败，独立盲审）。
- **本机宿主实测**：Codex CLI `0.172.0` 原生调用 3/3 PASS 且隔离项目 `0→1→0` 发现/卸除回环 PASS；Claude Code `2.1.287` 空目录 `/wenfenskill` 无噪声触发 PASS；本机 5 侧全局软链单 inode 同源，Hermes 未动。
- **尚未验证（`NOT_RUN`）**：Gemini / Agents 宿主原生运行调用、对外公开发布（私有远端仓库 `huangzigen666/wenfenskill` 已建仓推送，已确立双许可协议），以及真实考生提分或长期迁移效果（**严禁将合成行为通过表述为已证明提分有效**）。
- 评测题集与评分标准物理隔离于 `evals/` 目录，原始运行日志留存于被 `.gitignore` 忽略的 `evals/runs/`，不进入 `skills/wenfenskill/` 分发包。

## 许可证（双许可）

本仓库采用双许可协议（详见 [`LICENSE`](LICENSE)）：

- **Skill 协议、文档、评测集与分发包**（`skills/`、`docs/`、`evals/`、`README.md`、`AGENTS.md`、`artifacts/`）：采用 [**CC BY-NC-SA 4.0**](LICENSE-CC-BY-NC-SA-4.0)（署名-非商业性使用-相同方式共享 4.0 国际许可协议）；商业使用须另获版权人书面授权。
- **校验与打包脚本**（`scripts/`）：采用 [**MIT License**](LICENSE-MIT)。
