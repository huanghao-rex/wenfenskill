# wenfenskill 仓库指南

## 宪法与治理基线

- 本仓库涉及面向中国中学生与高考考生的 AI 教育产品设计与候选 Skill 构建，必须遵循根本宪法：`/Users/huanghao/governance/constitutions/REX-PRODUCER-001.md`（v1.0，加载核验标记 `REXPRODUCER-R1-21SEP2026`）。
- 独立验证遵循 `/Users/huanghao/governance/policies/GOV-AI-001-independent-verification.md`；Skill 文件写入与版本一致性遵循 `/Users/huanghao/governance/policies/GOV-AI-003-skill-file-write-protocol.md`。

## 目录边界与铁律

- `skills/wenfenskill/` 为纯 Markdown 候选分发包，严格限定固定 7 文件（`SKILL.md`、`agents/openai.yaml` 及 `references/` 下 5 份参考协议），零 Python/脚本依赖、零软链接、零绝对私有路径（`/Users/` 或 `/home/`）、零评测题或评分泄露。
- `docs/` 保存设计基线与验收契约；`evals/` 保存公开与合成题集及独立评分标准（物理隔离于候选包外）；`scripts/` 保存离线确定性结构校验工具。
- 修改使用明确路径暂存（不使用 `git add .`），不触碰相邻仓库或全局配置目录。
- 不得以离线结构检查通过（`STRUCTURE_PASS`）替代实际行为评测、宿主安装验证或真实考生提分效果证明。

## 开发检查

- `python3 scripts/check_project.py`：离线结构、7 文件配额、YAML/Markdown 语法、双向引用闭环、私有路径隔离与 `evals/` 契约检查。
- `python3 -m unittest tests.test_validators_and_packaging`：校验器与打包流程单元测试。
- `python3 scripts/package_skill.py --verify`：验证打包产物完整性与结构一致性。
