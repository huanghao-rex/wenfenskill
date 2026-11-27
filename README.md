# wenfenskill

面向中国中学生与高考考生（语文、数学、英语、政治、历史、地理、生物、化学、物理九科）的本地候选 Skill 仓库（`v0.1`），吸收 `longmenskill` 的纯 Markdown 候选包架构与分级证据纪律，以及问分递归诊断原型机制。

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

## 离线校验

```bash
python3 scripts/check_project.py
```

## 当前状态与边界声明

- 当前仅完成本地仓库建仓与离线结构门禁（`STRUCTURE_PASS`），**尚未运行外部模型行为评测、宿主安装验证或真实考生提分研究**。
- 离线结构检查通过不等于实际行为合格，更不证明对真实考生具有提分效果。
- 评测题集与评分标准物理隔离于 `evals/` 目录，不进入 `skills/wenfenskill/` 分发包。
