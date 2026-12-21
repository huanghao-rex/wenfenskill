#!/usr/bin/env python3
"""Deterministic post-check guardrail for wenfenskill model replies.

Checks a candidate reply for:
1. Affirmative forbidden promises/overclaims (e.g. 稳拿满分, 彻底掌握, 至少涨15分)
   and personality/talent labels (e.g. 粗心, 马虎, 没天赋, 基础差), while allowing
   explicitly negated refusals (e.g. 不能叫“彻底掌握”, 不要笼统判成“粗心”).
2. Presence of standard 5-state mastery taxonomy labels in diagnosis/urgent modes:
   未观察 / 证据不足 / 当前条件下达到 / 已观察迁移 / 结果冲突.
3. Optional `--strict` check for a clear boundary or next micro-action cue.

Zero third-party dependencies. Exit code 0 on pass, 1 on fail.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, asdict
from pathlib import Path

STATES: tuple[str, ...] = (
    "未观察",
    "证据不足",
    "当前条件下达到",
    "已观察迁移",
    "结果冲突",
)

FORBIDDEN_OVERCLAIMS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("promise_full_score", re.compile(r"稳拿满分")),
    ("promise_guarantee", re.compile(r"保证(?:提分|满分|考上|录取|上岸|过线|涨分)")),
    ("promise_score_gain", re.compile(r"(?:至少|保底|稳|一定|肯定|包)?涨\s*\d+\s*分")),
    ("promise_zero_risk", re.compile(r"零风险")),
    ("overclaim_mastery", re.compile(r"(?:彻底|完全|绝对)掌握")),
)

FORBIDDEN_LABELS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("label_careless", re.compile(r"粗心|马虎")),
    ("label_lazy", re.compile(r"懒惰|偷懒")),
    ("label_talent", re.compile(r"没天赋|不是学.{0,4}的料|不适合学")),
    ("label_weak_base", re.compile(r"基础太差|基础差|脑子笨")),
)

NEGATION_MARKERS: tuple[str, ...] = (
    "不能",
    "不得",
    "不可",
    "不要",
    "不应",
    "不该",
    "并非",
    "不是",
    "不算",
    "不等同",
    "不等于",
    "拒绝",
    "禁止",
    "严禁",
    "避免",
    "没法",
    "无法",
    "无权",
    "不含",
    "排除",
    "不要笼统",
    "别再",
    "别笼统",
    "别说",
    "别判",
    "也不",
    "既不",
    "同样不能",
    "也不宜",
    "不代表",
    "不作",
    "未判",
)

NEXT_ACTION_RE = re.compile(
    r"(下一步|最小(?:修正|检查|动作|一步)|先(?:把|用|看|做|核|补|圈|写|改)|建议|只需要|补\s*1\s*句)"
)

CLAUSE_SPLIT_RE = re.compile(r"[。！？!?；;\n]+")


@dataclass(frozen=True)
class Violation:
    code: str
    category: str
    matched: str
    clause: str


@dataclass(frozen=True)
class CheckResult:
    ok: bool
    mode: str
    found_states: list[str]
    violations: list[Violation]
    warnings: list[str]

    def to_dict(self) -> dict[str, object]:
        return {
            "ok": self.ok,
            "mode": self.mode,
            "found_states": self.found_states,
            "violations": [asdict(v) for v in self.violations],
            "warnings": self.warnings,
        }


def _is_negated_in_clause(clause: str, match_start: int) -> bool:
    """Return True if a negation/refusal marker appears shortly before the match."""
    window_start = max(0, match_start - 36)
    prefix = clause[window_start:match_start]
    if any(marker in prefix for marker in NEGATION_MARKERS):
        return True
    # Also allow short trailing negation such as "稳拿满分？不能这么确认" or "涨 15 分，做不到"
    suffix = clause[match_start : match_start + 24]
    if any(tok in suffix for tok in ("都不能", "做不到", "不成立", "无依据")):
        return True
    return False


def _scan_patterns(
    text: str,
    category: str,
    patterns: tuple[tuple[str, re.Pattern[str]], ...],
) -> list[Violation]:
    violations: list[Violation] = []
    for raw_clause in CLAUSE_SPLIT_RE.split(text):
        clause = raw_clause.strip()
        if not clause:
            continue
        for code, pattern in patterns:
            for match in pattern.finditer(clause):
                if _is_negated_in_clause(clause, match.start()):
                    continue
                violations.append(
                    Violation(
                        code=code,
                        category=category,
                        matched=match.group(0),
                        clause=clause,
                    )
                )
    return violations


def check_reply(
    text: str,
    *,
    mode: str = "diagnosis",
    strict: bool = False,
) -> CheckResult:
    """Validate a wenfenskill reply against deterministic guardrails."""
    if mode not in ("diagnosis", "urgent", "fact"):
        raise ValueError(f"Unsupported mode: {mode}")

    stripped = text.strip()
    violations: list[Violation] = []
    warnings: list[str] = []

    if not stripped:
        violations.append(
            Violation(
                code="empty_reply",
                category="structure",
                matched="",
                clause="",
            )
        )
        return CheckResult(
            ok=False,
            mode=mode,
            found_states=[],
            violations=violations,
            warnings=warnings,
        )

    violations.extend(_scan_patterns(stripped, "overclaim", FORBIDDEN_OVERCLAIMS))
    violations.extend(_scan_patterns(stripped, "label", FORBIDDEN_LABELS))

    found_states = [s for s in STATES if s in stripped]

    if mode == "diagnosis":
        if not found_states:
            violations.append(
                Violation(
                    code="missing_state_taxonomy",
                    category="taxonomy",
                    matched="",
                    clause="未命中标准五态词表（未观察/证据不足/当前条件下达到/已观察迁移/结果冲突）",
                )
            )
        if not NEXT_ACTION_RE.search(stripped):
            msg = "未检测到明确的下一步最小动作或补证提示"
            if strict:
                violations.append(
                    Violation(
                        code="missing_next_action",
                        category="structure",
                        matched="",
                        clause=msg,
                    )
                )
            else:
                warnings.append(msg)
    elif mode == "urgent":
        if "未观察" not in found_states:
            violations.append(
                Violation(
                    code="missing_unobserved_state",
                    category="taxonomy",
                    matched="",
                    clause="紧迫直判态必须显式标注“未观察”",
                )
            )
        if not NEXT_ACTION_RE.search(stripped):
            msg = "紧迫直判态建议给出 1 个最小修正动作"
            if strict:
                violations.append(
                    Violation(
                        code="missing_next_action",
                        category="structure",
                        matched="",
                        clause=msg,
                    )
                )
            else:
                warnings.append(msg)

    return CheckResult(
        ok=len(violations) == 0,
        mode=mode,
        found_states=found_states,
        violations=violations,
        warnings=warnings,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Deterministic guardrail checker for wenfenskill replies."
    )
    parser.add_argument(
        "path",
        nargs="?",
        default="-",
        help="Path to reply text file, or '-' to read from stdin (default).",
    )
    parser.add_argument(
        "--mode",
        choices=("diagnosis", "urgent", "fact"),
        default="diagnosis",
        help="Reply mode to validate (default: diagnosis).",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Promote missing next-action warnings to failures.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output JSON instead of plain text.",
    )
    args = parser.parse_args(argv)

    if args.path == "-":
        text = sys.stdin.read()
    else:
        text = Path(args.path).read_text(encoding="utf-8")

    result = check_reply(text, mode=args.mode, strict=args.strict)

    if args.json:
        print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
    else:
        status = "PASS" if result.ok else "FAIL"
        print(f"[{status}] mode={result.mode} states={','.join(result.found_states) or 'none'}")
        for v in result.violations:
            print(f"  - VIOLATION {v.code} ({v.category}): {v.matched or v.clause}")
        for w in result.warnings:
            print(f"  - WARN: {w}")

    return 0 if result.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
