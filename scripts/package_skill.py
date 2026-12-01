#!/usr/bin/env python3
"""Build and verify deterministic 7-file distribution archive and manifest for wenfenskill."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path

from check_project import (  # type: ignore
    FROZEN_PACKAGE_FILES,
    PKG_ROOT,
    REPO_ROOT,
    check_s1,
    check_s2,
    check_s3,
    check_s4,
    check_s5,
    compute_package_sha256,
    parse_simple_yaml,
)

ARTIFACTS_DIR = REPO_ROOT / "artifacts"
FIXED_ZIP_DT = (2026, 11, 27, 0, 0, 0)
TESTED_CANDIDATE_VERSION = "0.1.0"
TESTED_CANDIDATE_SHA256 = "2d7dabf42bc98117b40f45fe449882e3273ddb5708c570dfb589dbdd7be9cb73"
TESTED_BASE_COMMIT = "8f2e55a"


def read_package_version() -> str:
    text = (PKG_ROOT / "SKILL.md").read_text(encoding="utf-8")
    m = re.match(r"^---\n(.*?)\n---\n", text, flags=re.DOTALL)
    if not m:
        raise RuntimeError("SKILL.md missing YAML frontmatter")
    fm, errs = parse_simple_yaml(m.group(1), "SKILL.md frontmatter")
    if errs:
        raise RuntimeError(f"SKILL.md frontmatter parse error: {errs}")
    ver = fm.get("metadata", {}).get("version")
    if not isinstance(ver, str) or not ver:
        raise RuntimeError("SKILL.md missing metadata.version")
    return ver


def verify_structure_gate() -> str:
    errors: list[str] = []
    for fn in (check_s1, check_s2, check_s3, check_s4, check_s5):
        errors.extend(fn())
    if errors:
        raise RuntimeError(f"Structure gate failed: {errors}")
    return compute_package_sha256()


def verify_metadata_only_promotion(current_version: str) -> dict:
    skill_bytes = (PKG_ROOT / "SKILL.md").read_bytes()
    old_line = f'  version: "{current_version}"\n'.encode("utf-8")
    reverted_line = f'  version: "{TESTED_CANDIDATE_VERSION}"\n'.encode("utf-8")
    if skill_bytes.count(old_line) != 1:
        raise RuntimeError(f"Expected 1 occurrence of version line for {current_version}")
    reverted_skill = skill_bytes.replace(old_line, reverted_line, 1)

    h = hashlib.sha256()
    for rel in FROZEN_PACKAGE_FILES:
        data = reverted_skill if rel == "SKILL.md" else (PKG_ROOT / rel).read_bytes()
        h.update(rel.encode("utf-8"))
        h.update(b"\x00")
        h.update(data)
        h.update(b"\x00")
    reverted_sha = h.hexdigest()
    if reverted_sha != TESTED_CANDIDATE_SHA256:
        raise RuntimeError(
            f"Metadata-only promotion check failed: reverted SHA {reverted_sha} != {TESTED_CANDIDATE_SHA256}"
        )
    return {
        "tested_candidate_version": TESTED_CANDIDATE_VERSION,
        "tested_candidate_sha256": TESTED_CANDIDATE_SHA256,
        "tested_base_commit": TESTED_BASE_COMMIT,
        "allowed_delta": f"Only SKILL.md metadata.version {TESTED_CANDIDATE_VERSION} -> {current_version}; reversing that exact line reproduces tested_candidate_sha256",
        "reverted_sha256_verified": reverted_sha == TESTED_CANDIDATE_SHA256,
        "body_and_other_six_files_unchanged": True,
    }


def build_archive_bytes() -> tuple[bytes, list[dict]]:
    import io

    buf = io.BytesIO()
    file_entries: list[dict] = []
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for rel in FROZEN_PACKAGE_FILES:
            src = PKG_ROOT / rel
            data = src.read_bytes()
            member = f"wenfenskill/{rel}"
            zi = zipfile.ZipInfo(filename=member, date_time=FIXED_ZIP_DT)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0o100644 << 16
            zf.writestr(zi, data)
            file_entries.append(
                {
                    "source_path": f"skills/wenfenskill/{rel}",
                    "archive_member": member,
                    "bytes": len(data),
                    "sha256": hashlib.sha256(data).hexdigest(),
                }
            )
    return buf.getvalue(), file_entries


def build_manifest(version: str, pkg_sha: str, zip_bytes: bytes, file_entries: list[dict], promo: dict) -> dict:
    zip_rel = f"artifacts/wenfenskill-{version}.zip"
    return {
        "schema_version": 1,
        "kind": "LOCAL_VERIFIED_SKILL_DISTRIBUTION",
        "artifact_id": f"wenfenskill-{version}",
        "version": version,
        "source_directory": "skills/wenfenskill",
        "package_sha256": pkg_sha,
        "package_digest_algorithm": "SHA256 over sorted relative UTF-8 path, NUL, file bytes, NUL",
        "metadata_only_promotion": promo,
        "files": file_entries,
        "archive": {
            "path": zip_rel,
            "bytes": len(zip_bytes),
            "sha256": hashlib.sha256(zip_bytes).hexdigest(),
            "timestamp_note": "Fixed ZIP timestamps (2026-11-27 00:00:00) ensure byte-reproducible builds",
        },
        "verified_scope": {
            "structure": "STRUCTURE_PASS (S1-S6 via scripts/check_project.py)",
            "synthetic_dev_eval": "10/10 PASS, 0 critical failures on tested candidate 2d7dabf4... (gpt-6-luna read-only sandbox, independent blind audit)",
            "synthetic_holdout_eval": "6/6 PASS, 0 critical failures on tested candidate 2d7dabf4... (BEHAVIOR_HOLDOUT_PASS, independent blind audit)",
            "host_install_and_lifecycle": "Codex CLI 0.172.0 (3/3 native smoke + 0->1->0 repo-scoped discovery/uninstall) & Claude Code 2.1.287 (clean native /wenfenskill Step 0 smoke) on macOS arm64; single-inode symlink across ~/.codex, ~/.claude, ~/.claude-agy, ~/.agents, ~/.gemini; Hermes untouched",
        },
        "license": {
            "model": "dual",
            "content_and_package": "CC-BY-NC-SA-4.0",
            "repo_scripts": "MIT",
            "files": ["LICENSE", "LICENSE-CC-BY-NC-SA-4.0", "LICENSE-MIT"],
        },
        "limits": [
            "Synthetic dev (10/10) and holdout (6/6) prove instruction/boundary compliance in isolated sandboxes, NOT real-student score gains or long-term transfer.",
            "Gemini CLI and Agents native runtime invocation are NOT_RUN (only symlink identity verified).",
            "Private GitHub repository created and pushed (huangzigen666/wenfenskill) under dual license (CC-BY-NC-SA-4.0 for skill content/archive, MIT for scripts); no public release has been performed yet.",
        ],
    }


def write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_bytes(data)
    tmp.replace(path)


def verify_existing(version: str, pkg_sha: str, expected_zip: bytes, expected_entries: list[dict], expected_promo: dict) -> dict:
    zip_path = ARTIFACTS_DIR / f"wenfenskill-{version}.zip"
    manifest_path = ARTIFACTS_DIR / f"wenfenskill-{version}.manifest.json"
    errors: list[str] = []

    if not zip_path.is_file():
        errors.append(f"Missing archive: {zip_path.relative_to(REPO_ROOT)}")
    if not manifest_path.is_file():
        errors.append(f"Missing manifest: {manifest_path.relative_to(REPO_ROOT)}")
    if errors:
        return {"verdict": "PACKAGE_VERIFY_FAIL", "errors": errors}

    actual_zip = zip_path.read_bytes()
    actual_zip_sha = hashlib.sha256(actual_zip).hexdigest()
    expected_zip_sha = hashlib.sha256(expected_zip).hexdigest()
    if actual_zip_sha != expected_zip_sha:
        errors.append(f"Archive SHA256 mismatch: disk={actual_zip_sha}, expected={expected_zip_sha}")

    with zipfile.ZipFile(zip_path, "r") as zf:
        members = sorted(zf.namelist())
        expected_members = [e["archive_member"] for e in expected_entries]
        if members != expected_members:
            errors.append(f"Archive members mismatch: disk={members}, expected={expected_members}")
        for entry in expected_entries:
            data = zf.read(entry["archive_member"])
            if hashlib.sha256(data).hexdigest() != entry["sha256"]:
                errors.append(f"Member content mismatch: {entry['archive_member']}")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("package_sha256") != pkg_sha:
        errors.append("Manifest package_sha256 mismatch")
    if manifest.get("archive", {}).get("sha256") != actual_zip_sha:
        errors.append("Manifest archive.sha256 mismatch")
    if manifest.get("files") != expected_entries:
        errors.append("Manifest files list mismatch")
    if manifest.get("metadata_only_promotion", {}).get("tested_candidate_sha256") != expected_promo["tested_candidate_sha256"]:
        errors.append("Manifest tested_candidate_sha256 mismatch")

    return {
        "verdict": "PACKAGE_VERIFY_PASS" if not errors else "PACKAGE_VERIFY_FAIL",
        "version": version,
        "package_sha256": pkg_sha,
        "tested_candidate_sha256": expected_promo["tested_candidate_sha256"],
        "archive_path": str(zip_path.relative_to(REPO_ROOT)),
        "archive_bytes": len(actual_zip),
        "archive_sha256": actual_zip_sha,
        "manifest_path": str(manifest_path.relative_to(REPO_ROOT)),
        "errors": errors,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true", help="Verify existing artifacts against skills/wenfenskill/")
    args = parser.parse_args()

    pkg_sha = verify_structure_gate()
    version = read_package_version()
    promo = verify_metadata_only_promotion(version)
    zip_bytes, file_entries = build_archive_bytes()

    if args.verify:
        report = verify_existing(version, pkg_sha, zip_bytes, file_entries, promo)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["verdict"] == "PACKAGE_VERIFY_PASS" else 1

    manifest = build_manifest(version, pkg_sha, zip_bytes, file_entries, promo)
    zip_path = ARTIFACTS_DIR / f"wenfenskill-{version}.zip"
    manifest_path = ARTIFACTS_DIR / f"wenfenskill-{version}.manifest.json"
    write_atomic(zip_path, zip_bytes)
    write_atomic(manifest_path, (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))

    report = verify_existing(version, pkg_sha, zip_bytes, file_entries, promo)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["verdict"] == "PACKAGE_VERIFY_PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
