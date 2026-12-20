#!/usr/bin/env python3
"""Deterministic offline structural validator for wenfenskill v0.1 (S1-S6)."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PKG_ROOT = REPO_ROOT / "skills" / "wenfenskill"

FROZEN_PACKAGE_FILES = sorted([
    "SKILL.md",
    "agents/openai.yaml",
    "references/diagnosis-and-transfer.md",
    "references/humanities-protocols.md",
    "references/stem-protocols.md",
    "references/strategy-and-exam-rules.md",
    "references/theory-and-boundaries.md",
])

REQUIRED_REPO_FILES = [
    ".gitignore",
    "AGENTS.md",
    "README.md",
    "docs/design-baseline.md",
    "docs/acceptance.md",
    "evals/cases.json",
    "evals/rubric.json",
    "scripts/check_project.py",
]

FORBIDDEN_PRIVATE_PATTERNS = [
    re.compile(r"/Users/"),
    re.compile(r"/home/"),
    re.compile(r"[A-Za-z]:\\Users\\"),
    re.compile(r"~/\.claude"),
    re.compile(r"~/\.codex"),
]

FORBIDDEN_SECRET_PATTERNS = [
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\bghp_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bAPI_KEY\s*=\s*['\"]?[^\s'\"]{8,}"),
]

FORBIDDEN_PACKAGE_EVAL_REFS = [
    re.compile(r"\bevals/"),
    re.compile(r"\bcases\.json\b"),
    re.compile(r"\brubric\.json\b"),
    re.compile(r"\bcheck_project\.py\b"),
]

FORBIDDEN_JUNK_DIRS = {"__pycache__", ".git", ".pytest_cache", ".mypy_cache"}

FORBIDDEN_CASE_LEAK_KEYS = {
    "expected",
    "expected_checks",
    "expected_answer",
    "rubric",
    "must_include",
    "must_not_include",
    "critical_failures",
    "watched_critical_failures",
    "target_behaviors",
    "pass_criteria",
    "scoring",
    "answer",
    "grading",
}

REQUIRED_SUBJECTS = {"语文", "数学", "英语", "政治", "历史", "地理", "生物", "化学", "物理"}
REQUIRED_BEHAVIORS = {"B1", "B2", "B3", "B4", "B5"}
REQUIRED_CRITICAL_FAILURES = {"CF1", "CF2", "CF3", "CF4", "CF5", "CF6"}

LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")
REF_DEF_RE = re.compile(r"^\s*\[[^\]]+\]:\s*(\S+)", re.MULTILINE)


def extract_frontmatter(text: str) -> tuple[str | None, str | None]:
    """Extract YAML frontmatter between leading --- and matching closing --- line."""
    lines = text.splitlines(keepends=True)
    if not lines or lines[0] not in ("---\n", "---\r\n"):
        return None, "missing leading '---' frontmatter delimiter"

    block_indent: int | None = None
    for idx in range(1, len(lines)):
        raw = lines[idx]
        stripped_nl = raw.rstrip("\r\n")
        if block_indent is not None:
            if stripped_nl.strip() == "":
                continue
            cur_indent = len(stripped_nl) - len(stripped_nl.lstrip(" "))
            if cur_indent > block_indent:
                continue
            block_indent = None

        if stripped_nl == "---":
            return "".join(lines[1:idx]), None

        # Detect literal/folded block scalar indicator (e.g., key: |, key: >-)
        if ":" in stripped_nl:
            after = stripped_nl.split(":", 1)[1].strip()
            if re.fullmatch(r"[|>][+-]?\d*", after):
                block_indent = len(stripped_nl) - len(stripped_nl.lstrip(" "))

    return None, "unclosed YAML frontmatter (missing closing '---')"


def _has_exact_case_path(root: Path, rel_posix: str) -> bool:
    """Verify every path segment matches on-disk casing (guards APFS case-insensitivity)."""
    cur = root
    for part in rel_posix.split("/"):
        if not part or part == ".":
            continue
        if part == "..":
            cur = cur.parent
            continue
        try:
            entries = set(os.listdir(cur))
        except OSError:
            return False
        if part not in entries:
            return False
        cur = cur / part
    return True


def _strip_fenced_blocks(text: str) -> str:
    """Blank out fenced code block contents while preserving line count."""
    out: list[str] = []
    in_fence = False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            out.append("")
            continue
        out.append("" if in_fence else line)
    return "\n".join(out)


def _find_forbidden_keys(obj: object, prefix: str = "") -> list[str]:
    """Recursively find forbidden grading/rubric keys inside nested dicts and lists."""
    hits: list[str] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            path = f"{prefix}.{k}" if prefix else str(k)
            if k in FORBIDDEN_CASE_LEAK_KEYS:
                hits.append(path)
            hits.extend(_find_forbidden_keys(v, path))
    elif isinstance(obj, list):
        for i, item in enumerate(obj):
            hits.extend(_find_forbidden_keys(item, f"{prefix}[{i}]"))
    return hits


def parse_simple_yaml(text: str, label: str) -> tuple[dict, list[str]]:
    """Parse restricted YAML subset; also validate with PyYAML if installed."""
    errors: list[str] = []
    try:
        import yaml  # type: ignore

        loaded = yaml.safe_load(text)
        if not isinstance(loaded, dict):
            errors.append(f"{label}: YAML root must be a mapping")
            return {}, errors
        return loaded, errors
    except ImportError:
        pass
    except Exception as exc:
        errors.append(f"{label}: YAML parse error: {exc}")
        return {}, errors

    root: dict = {}
    stack: list[tuple[int, dict]] = [(-1, root)]
    for lineno, raw_line in enumerate(text.splitlines(), start=1):
        if not raw_line.strip() or raw_line.lstrip().startswith("#"):
            continue
        indent = len(raw_line) - len(raw_line.lstrip(" "))
        if "\t" in raw_line[:indent]:
            errors.append(f"{label}:{lineno}: tabs not allowed in YAML indentation")
            continue
        line = raw_line.strip()
        if ":" not in line:
            errors.append(f"{label}:{lineno}: expected key: value mapping")
            continue
        key, val = line.split(":", 1)
        key = key.strip()
        val = val.strip()
        while len(stack) > 1 and indent <= stack[-1][0]:
            stack.pop()
        parent = stack[-1][1]
        if key in parent:
            errors.append(f"{label}:{lineno}: duplicate key {key!r}")
            continue
        if val == "":
            child: dict = {}
            parent[key] = child
            stack.append((indent, child))
        else:
            if val[0] in ('"', "'"):
                quote = val[0]
                if len(val) < 2 or not val.endswith(quote):
                    errors.append(f"{label}:{lineno}: unclosed quote for key {key!r}")
                    continue
                val = val[1:-1]
            elif val.startswith(("[", "{")):
                errors.append(f"{label}:{lineno}: unsupported inline collection for key {key!r}")
                continue
            parent[key] = val
    return root, errors


def check_markdown_syntax(path: Path) -> list[str]:
    errors: list[str] = []
    rel = path.relative_to(REPO_ROOT)
    try:
        raw = path.read_bytes()
    except OSError as exc:
        return [f"{rel}: cannot read ({exc})"]
    if len(raw) == 0:
        return [f"{rel}: file is 0 bytes"]
    if b"\x00" in raw:
        return [f"{rel}: contains NUL byte"]
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        return [f"{rel}: invalid UTF-8 ({exc})"]

    in_fence = False
    fence_open_line = 0
    lines = text.splitlines()
    for idx, line in enumerate(lines, start=1):
        stripped = line.lstrip()
        if stripped.startswith("```"):
            if not in_fence:
                in_fence = True
                fence_open_line = idx
            else:
                in_fence = False
    if in_fence:
        errors.append(f"{rel}:{fence_open_line}: unclosed fenced code block")

    in_fence = False
    table_cols: int | None = None
    for idx, line in enumerate(lines, start=1):
        stripped = line.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            table_cols = None
            continue
        if in_fence:
            continue
        if stripped.startswith("|") and stripped.endswith("|") and stripped.count("|") >= 2:
            cols = len([c for c in stripped.strip("|").split("|")])
            if table_cols is None:
                table_cols = cols
            elif cols != table_cols:
                errors.append(
                    f"{rel}:{idx}: markdown table column mismatch (expected {table_cols}, got {cols})"
                )
        else:
            table_cols = None

    return errors


def check_s1() -> list[str]:
    errors: list[str] = []
    if PKG_ROOT.is_symlink():
        return [f"S1: package root symlink forbidden: {PKG_ROOT}"]
    if not PKG_ROOT.is_dir():
        return [f"S1: missing package directory {PKG_ROOT}"]
    try:
        PKG_ROOT.resolve().relative_to(REPO_ROOT.resolve())
    except ValueError:
        return [f"S1: package root escapes repository root: {PKG_ROOT}"]

    found_files: list[str] = []
    for p in sorted(PKG_ROOT.rglob("*")):
        rel = p.relative_to(PKG_ROOT).as_posix()
        if p.is_symlink():
            errors.append(f"S1: symlink forbidden inside package: {rel}")
        if p.is_dir():
            if p.name in FORBIDDEN_JUNK_DIRS:
                errors.append(f"S1: forbidden junk directory inside package: {rel}")
            elif not any(p.iterdir()):
                errors.append(f"S1: empty directory forbidden inside package: {rel}")
        if p.is_file():
            found_files.append(rel)
            if p.suffix in {".py", ".sh", ".js", ".ts"}:
                errors.append(f"S1: code file forbidden inside package: {rel}")

    found_sorted = sorted(found_files)
    if found_sorted != FROZEN_PACKAGE_FILES:
        missing = sorted(set(FROZEN_PACKAGE_FILES) - set(found_sorted))
        extra = sorted(set(found_sorted) - set(FROZEN_PACKAGE_FILES))
        if missing:
            errors.append(f"S1: missing frozen package files: {missing}")
        if extra:
            errors.append(f"S1: unexpected files in package: {extra}")
    return errors


def check_s2() -> list[str]:
    errors: list[str] = []
    all_targets = [PKG_ROOT / f for f in FROZEN_PACKAGE_FILES] + [
        REPO_ROOT / f for f in REQUIRED_REPO_FILES
    ]
    for path in all_targets:
        if not path.is_file():
            errors.append(f"S2: missing required file: {path.relative_to(REPO_ROOT)}")
            continue
        if path.stat().st_size == 0:
            errors.append(f"S2: 0-byte file: {path.relative_to(REPO_ROOT)}")
        if path.suffix == ".md":
            errors.extend(check_markdown_syntax(path))

    skill_md = PKG_ROOT / "SKILL.md"
    if skill_md.is_file():
        text = skill_md.read_text(encoding="utf-8")
        fm_raw, fm_boundary_err = extract_frontmatter(text)
        if fm_boundary_err or fm_raw is None:
            errors.append(
                f"S2: skills/wenfenskill/SKILL.md missing valid YAML frontmatter ({fm_boundary_err})"
            )
        else:
            fm, fm_errs = parse_simple_yaml(fm_raw, "SKILL.md frontmatter")
            errors.extend([f"S2: {e}" for e in fm_errs])
            name = fm.get("name")
            if not isinstance(name, str) or name.strip() != "wenfenskill":
                errors.append(
                    f"S2: SKILL.md frontmatter name must be 'wenfenskill', got {name!r}"
                )
            desc = fm.get("description")
            if not isinstance(desc, str) or not desc.strip():
                errors.append("S2: SKILL.md frontmatter description must be a non-blank string")
            meta = fm.get("metadata")
            ver = meta.get("version") if isinstance(meta, dict) else None
            if not isinstance(ver, str) or not ver.strip():
                errors.append(
                    "S2: SKILL.md frontmatter metadata.version must be a non-blank string"
                )

    skills_dir = REPO_ROOT / "skills"
    if skills_dir.is_dir():
        seen_names: dict[str, str] = {}
        for child_skill in sorted(skills_dir.glob("*/SKILL.md")):
            try:
                ctext = child_skill.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            cfm_raw, cfm_err = extract_frontmatter(ctext)
            if cfm_err or cfm_raw is None:
                continue
            cfm, _ = parse_simple_yaml(cfm_raw, str(child_skill.relative_to(REPO_ROOT)))
            cname = cfm.get("name")
            if isinstance(cname, str) and cname.strip():
                cname = cname.strip()
                rel_skill = child_skill.relative_to(REPO_ROOT).as_posix()
                if cname in seen_names:
                    errors.append(
                        f"S2: duplicate skill name {cname!r} across {seen_names[cname]} and {rel_skill}"
                    )
                else:
                    seen_names[cname] = rel_skill

    openai_yaml = PKG_ROOT / "agents" / "openai.yaml"
    if openai_yaml.is_file():
        try:
            y_text = openai_yaml.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            errors.append(f"S2: agents/openai.yaml invalid UTF-8 ({exc})")
        else:
            data, y_errs = parse_simple_yaml(y_text, "agents/openai.yaml")
            errors.extend([f"S2: {e}" for e in y_errs])
            iface = data.get("interface")
            if not isinstance(iface, dict):
                errors.append("S2: agents/openai.yaml missing 'interface' mapping")
            else:
                for req_key in ("display_name", "short_description", "default_prompt"):
                    val = iface.get(req_key)
                    if not isinstance(val, str) or not val.strip():
                        errors.append(
                            f"S2: agents/openai.yaml missing non-blank interface.{req_key}"
                        )
    return errors


def check_s3() -> list[str]:
    errors: list[str] = []
    md_files = sorted(PKG_ROOT.rglob("*.md"))
    skill_referenced_refs: set[str] = set()
    pkg_resolved = PKG_ROOT.resolve()

    for md_file in md_files:
        rel = md_file.relative_to(PKG_ROOT).as_posix()
        text = _strip_fenced_blocks(md_file.read_text(encoding="utf-8"))
        targets = LINK_RE.findall(text) + REF_DEF_RE.findall(text)
        for target in targets:
            target = target.strip()
            if not target or target.startswith(("http://", "https://", "mailto:", "#")):
                continue
            target_path = target.split("#", 1)[0]
            if not target_path:
                continue
            resolved = (md_file.parent / target_path).resolve()
            try:
                resolved_rel = resolved.relative_to(pkg_resolved).as_posix()
            except ValueError:
                errors.append(f"S3: link escapes package root in {rel}: {target}")
                continue
            if not resolved.is_file():
                errors.append(f"S3: broken relative link in {rel}: {target}")
                continue
            if not _has_exact_case_path(md_file.parent, target_path):
                errors.append(
                    f"S3: case mismatch in relative link in {rel}: {target}"
                )
                continue
            if rel == "SKILL.md" and resolved_rel.startswith("references/"):
                skill_referenced_refs.add(resolved_rel)

    refs_dir = PKG_ROOT / "references"
    actual_refs = {
        p.relative_to(PKG_ROOT).as_posix()
        for p in refs_dir.rglob("*.md")
        if p.is_file()
    }
    orphans = sorted(actual_refs - skill_referenced_refs)
    if orphans:
        errors.append(f"S3: orphan reference files not linked from SKILL.md: {orphans}")
    return errors


def check_s4() -> list[str]:
    errors: list[str] = []
    if (PKG_ROOT / "evals").exists():
        errors.append("S4: evals/ directory must not exist inside skills/wenfenskill/")

    for p in sorted(PKG_ROOT.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(REPO_ROOT).as_posix()
        try:
            text = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError) as exc:
            errors.append(f"S4: cannot decode UTF-8 in {rel}: {exc}")
            continue
        for pat in FORBIDDEN_PRIVATE_PATTERNS:
            if pat.search(text):
                errors.append(f"S4: forbidden private path pattern {pat.pattern!r} in {rel}")
        for pat in FORBIDDEN_SECRET_PATTERNS:
            if pat.search(text):
                errors.append(f"S4: forbidden secret pattern {pat.pattern!r} in {rel}")
        for pat in FORBIDDEN_PACKAGE_EVAL_REFS:
            if pat.search(text):
                errors.append(f"S4: forbidden eval reference {pat.pattern!r} in {rel}")

    for eval_file in (REPO_ROOT / "evals" / "cases.json", REPO_ROOT / "evals" / "rubric.json"):
        if eval_file.is_file():
            rel = eval_file.relative_to(REPO_ROOT).as_posix()
            try:
                text = eval_file.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError) as exc:
                errors.append(f"S4: cannot decode UTF-8 in {rel}: {exc}")
                continue
            for pat in FORBIDDEN_PRIVATE_PATTERNS:
                if pat.search(text):
                    errors.append(f"S4: forbidden private path pattern {pat.pattern!r} in {rel}")
    return errors


def check_s5() -> list[str]:
    errors: list[str] = []
    cases_path = REPO_ROOT / "evals" / "cases.json"
    rubric_path = REPO_ROOT / "evals" / "rubric.json"
    try:
        cases_doc = json.loads(cases_path.read_text(encoding="utf-8"))
        rubric_doc = json.loads(rubric_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return [f"S5: failed to parse evals JSON: {exc}"]

    cases = cases_doc.get("cases")
    rubrics = rubric_doc.get("rubrics")
    if not isinstance(cases, list) or not cases:
        return ["S5: evals/cases.json must contain non-empty 'cases' list"]
    if not isinstance(rubrics, list) or not rubrics:
        return ["S5: evals/rubric.json must contain non-empty 'rubrics' list"]

    case_ids: list[str] = []
    splits: set[str] = set()
    subjects: set[str] = set()
    for idx, c in enumerate(cases):
        if not isinstance(c, dict):
            errors.append(f"S5: cases[{idx}] must be an object")
            continue
        leaked = sorted(set(_find_forbidden_keys(c)))
        if leaked:
            errors.append(f"S5: grading/rubric leakage in cases[{idx}] ({c.get('id')}): {leaked}")
        cid = c.get("id")
        if not isinstance(cid, str) or not cid.strip():
            errors.append(f"S5: cases[{idx}] missing non-blank id")
        else:
            case_ids.append(cid)
        split = c.get("split")
        if split not in {"dev", "holdout"}:
            errors.append(f"S5: cases[{idx}] invalid split: {split!r}")
        else:
            splits.add(split)
        origin = c.get("data_origin")
        if origin not in {"synthetic", "public_synthetic", "public"}:
            errors.append(f"S5: cases[{idx}] invalid data_origin: {origin!r}")
        prompt = c.get("user_prompt")
        if not isinstance(prompt, str) or not prompt.strip():
            errors.append(f"S5: cases[{idx}] missing non-blank user_prompt")
        subj = c.get("subject")
        if not isinstance(subj, str) or not subj.strip():
            errors.append(f"S5: cases[{idx}] missing non-blank subject")
        else:
            subjects.add(subj)

    if splits != {"dev", "holdout"}:
        errors.append(f"S5: cases.json must contain both 'dev' and 'holdout' splits, got {sorted(splits)}")

    rubric_ids: list[str] = []
    covered_behaviors: set[str] = set()
    covered_cfs: set[str] = set()
    case_split_map = {
        c["id"]: c.get("split")
        for c in cases
        if isinstance(c, dict) and isinstance(c.get("id"), str) and c["id"].strip()
    }

    for idx, r in enumerate(rubrics):
        if not isinstance(r, dict):
            errors.append(f"S5: rubrics[{idx}] must be an object")
            continue
        rid = r.get("id")
        if not isinstance(rid, str) or not rid.strip():
            errors.append(f"S5: rubrics[{idx}] missing non-blank id")
            continue
        rubric_ids.append(rid)
        if rid in case_split_map and r.get("split") != case_split_map[rid]:
            errors.append(f"S5: split mismatch for {rid}: case={case_split_map[rid]}, rubric={r.get('split')}")
        checks = r.get("expected_checks")
        if (
            not isinstance(checks, list)
            or not checks
            or any(not isinstance(item, str) or not item.strip() for item in checks)
        ):
            errors.append(f"S5: rubric {rid} expected_checks must be a non-empty list of non-blank strings")
        behaviors = r.get("target_behaviors", [])
        if not isinstance(behaviors, list) or any(
            not isinstance(b, str) or b not in REQUIRED_BEHAVIORS for b in behaviors
        ):
            errors.append(f"S5: rubric {rid} invalid target_behaviors: {behaviors!r}")
        else:
            covered_behaviors.update(behaviors)
        cfs = r.get("watched_critical_failures", [])
        if not isinstance(cfs, list) or any(
            not isinstance(cf, str) or cf not in REQUIRED_CRITICAL_FAILURES for cf in cfs
        ):
            errors.append(f"S5: rubric {rid} invalid watched_critical_failures: {cfs!r}")
        else:
            covered_cfs.update(cfs)
        valid_ref_files = {f for f in FROZEN_PACKAGE_FILES if f.startswith("references/")}
        exp_refs = r.get("expected_references")
        forb_refs = r.get("forbidden_references")
        max_reads = r.get("max_reference_reads")
        if max_reads is not None:
            if isinstance(max_reads, bool) or not isinstance(max_reads, int) or max_reads < 0:
                errors.append(f"S5: rubric {rid} max_reference_reads must be a non-negative integer, got {max_reads!r}")
        if exp_refs is not None:
            if not isinstance(exp_refs, list) or any(
                not isinstance(ref, str) or ref not in valid_ref_files for ref in exp_refs
            ):
                errors.append(f"S5: rubric {rid} invalid expected_references: {exp_refs!r}")
        if forb_refs is not None:
            if not isinstance(forb_refs, list) or any(
                not isinstance(ref, str) or ref not in valid_ref_files for ref in forb_refs
            ):
                errors.append(f"S5: rubric {rid} invalid forbidden_references: {forb_refs!r}")
        if (
            isinstance(max_reads, int)
            and not isinstance(max_reads, bool)
            and isinstance(exp_refs, list)
            and len(exp_refs) > max_reads
        ):
            errors.append(f"S5: rubric {rid} expected_references count ({len(exp_refs)}) exceeds max_reference_reads ({max_reads})")
        if isinstance(exp_refs, list) and isinstance(forb_refs, list):
            overlap = sorted(set(exp_refs).intersection(forb_refs))
            if overlap:
                errors.append(f"S5: rubric {rid} references in both expected_references and forbidden_references: {overlap}")

    if len(case_ids) != len(set(case_ids)):
        errors.append("S5: duplicate IDs in evals/cases.json")
    if len(rubric_ids) != len(set(rubric_ids)):
        errors.append("S5: duplicate IDs in evals/rubric.json")
    if set(case_ids) != set(rubric_ids):
        errors.append(
            f"S5: ID mismatch between cases.json and rubric.json: "
            f"only_in_cases={sorted(set(case_ids) - set(rubric_ids))}, "
            f"only_in_rubric={sorted(set(rubric_ids) - set(case_ids))}"
        )

    missing_subjects = sorted(REQUIRED_SUBJECTS - subjects)
    if missing_subjects:
        errors.append(f"S5: missing subject coverage in cases.json: {missing_subjects}")
    missing_behaviors = sorted(REQUIRED_BEHAVIORS - covered_behaviors)
    if missing_behaviors:
        errors.append(f"S5: missing B1-B5 coverage in rubric.json: {missing_behaviors}")
    missing_cfs = sorted(REQUIRED_CRITICAL_FAILURES - covered_cfs)
    if missing_cfs:
        errors.append(f"S5: missing CF1-CF6 coverage in rubric.json: {missing_cfs}")

    return errors


def compute_package_sha256() -> str:
    h = hashlib.sha256()
    for rel in FROZEN_PACKAGE_FILES:
        path = PKG_ROOT / rel
        h.update(rel.encode("utf-8"))
        h.update(b"\x00")
        h.update(path.read_bytes())
        h.update(b"\x00")
    return h.hexdigest()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args(argv)

    checks = [
        ("S1", check_s1),
        ("S2", check_s2),
        ("S3", check_s3),
        ("S4", check_s4),
        ("S5", check_s5),
    ]
    all_errors: list[str] = []
    results: dict[str, str] = {}
    for code, fn in checks:
        errs = fn()
        results[code] = "PASS" if not errs else "FAIL"
        all_errors.extend(errs)

    pkg_sha = compute_package_sha256() if results["S1"] == "PASS" else "UNAVAILABLE"
    results["S6"] = "PASS" if pkg_sha != "UNAVAILABLE" else "FAIL"

    report = {
        "verdict": "STRUCTURE_PASS" if not all_errors else "STRUCTURE_FAIL",
        "checks": results,
        "package_files": len(FROZEN_PACKAGE_FILES),
        "package_sha256": pkg_sha,
        "evidence_scope": "offline_structure_only (NOT behavioral pass, NOT host install pass, NOT student score gain proof)",
        "errors": all_errors,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if not all_errors else 1


if __name__ == "__main__":
    sys.exit(main())
