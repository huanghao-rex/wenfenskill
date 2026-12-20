#!/usr/bin/env python3
"""Build and verify deterministic 7-file distribution archive and manifest for wenfenskill."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Callable

from check_project import (  # type: ignore
    FROZEN_PACKAGE_FILES,
    PKG_ROOT,
    REPO_ROOT,
    check_s1,
    check_s2,
    check_s3,
    check_s4,
    check_s5,
    extract_frontmatter,
    parse_simple_yaml,
)

ARTIFACTS_DIR = REPO_ROOT / "artifacts"
FIXED_ZIP_DT = (2026, 11, 27, 0, 0, 0)
TESTED_CANDIDATE_VERSION = "0.1.0"
TESTED_CANDIDATE_SHA256 = "2d7dabf42bc98117b40f45fe449882e3273ddb5708c570dfb589dbdd7be9cb73"
TESTED_BASE_COMMIT = "8f2e55a"
SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+$")


def read_package_snapshot() -> dict[str, bytes]:
    """Read all frozen package files once into an immutable in-memory mapping."""
    snapshot: dict[str, bytes] = {}
    for rel in FROZEN_PACKAGE_FILES:
        snapshot[rel] = (PKG_ROOT / rel).read_bytes()
    return snapshot


def compute_snapshot_sha256(snapshot: dict[str, bytes]) -> str:
    """Compute canonical package SHA256 from an in-memory snapshot."""
    h = hashlib.sha256()
    for rel in FROZEN_PACKAGE_FILES:
        h.update(rel.encode("utf-8"))
        h.update(b"\x00")
        h.update(snapshot[rel])
        h.update(b"\x00")
    return h.hexdigest()


def read_package_version(snapshot: dict[str, bytes] | None = None) -> str:
    if snapshot is not None:
        text = snapshot["SKILL.md"].decode("utf-8")
    else:
        text = (PKG_ROOT / "SKILL.md").read_text(encoding="utf-8")
    fm_raw, fm_err = extract_frontmatter(text)
    if fm_err or fm_raw is None:
        raise RuntimeError(f"SKILL.md missing YAML frontmatter ({fm_err})")
    fm, errs = parse_simple_yaml(fm_raw, "SKILL.md frontmatter")
    if errs:
        raise RuntimeError(f"SKILL.md frontmatter parse error: {errs}")
    meta = fm.get("metadata")
    ver = meta.get("version") if isinstance(meta, dict) else None
    if not isinstance(ver, str) or not SEMVER_RE.fullmatch(ver):
        raise RuntimeError(f"SKILL.md metadata.version must be strict SemVer X.Y.Z, got {ver!r}")
    return ver


def verify_structure_gate(snapshot: dict[str, bytes] | None = None) -> str:
    errors: list[str] = []
    for fn in (check_s1, check_s2, check_s3, check_s4, check_s5):
        errors.extend(fn())
    if errors:
        raise RuntimeError(f"Structure gate failed: {errors}")
    snap = snapshot if snapshot is not None else read_package_snapshot()
    return compute_snapshot_sha256(snap)


def verify_metadata_only_promotion(
    current_version: str,
    snapshot: dict[str, bytes] | None = None,
) -> dict:
    snap = snapshot if snapshot is not None else read_package_snapshot()
    skill_text = snap["SKILL.md"].decode("utf-8")
    ver_pat = re.compile(
        rf'^([ \t]+version:[ \t]*)(?:"{re.escape(current_version)}"|\'{re.escape(current_version)}\'|{re.escape(current_version)})([ \t]*\r?\n)',
        re.MULTILINE,
    )
    matches = list(ver_pat.finditer(skill_text))
    if len(matches) != 1:
        raise RuntimeError(
            f"Expected 1 occurrence of version line for {current_version}, found {len(matches)}"
        )
    reverted_text = ver_pat.sub(
        rf'\1"{TESTED_CANDIDATE_VERSION}"\2', skill_text, count=1
    )
    reverted_skill = reverted_text.encode("utf-8")

    reverted_snap = dict(snap)
    reverted_snap["SKILL.md"] = reverted_skill
    reverted_sha = compute_snapshot_sha256(reverted_snap)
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


def build_archive_bytes(
    snapshot: dict[str, bytes] | None = None,
) -> tuple[bytes, list[dict]]:
    snap = snapshot if snapshot is not None else read_package_snapshot()
    buf = io.BytesIO()
    file_entries: list[dict] = []
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for rel in FROZEN_PACKAGE_FILES:
            data = snap[rel]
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
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as fh:
            tmp_path = Path(fh.name)
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
        tmp_path = None
    finally:
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass


def commit_artifacts_atomic(
    zip_path: Path,
    zip_bytes: bytes,
    manifest_path: Path,
    manifest_bytes: bytes,
    verify_fn: Callable[[], bool],
) -> None:
    """Commit zip and manifest as a pair, rolling back on write or verification failure."""
    prev_zip = zip_path.read_bytes() if zip_path.exists() else None
    prev_manifest = manifest_path.read_bytes() if manifest_path.exists() else None
    try:
        write_atomic(zip_path, zip_bytes)
        write_atomic(manifest_path, manifest_bytes)
        if not verify_fn():
            raise RuntimeError("Post-write artifact verification failed")
    except Exception:
        if prev_zip is not None:
            write_atomic(zip_path, prev_zip)
        else:
            zip_path.unlink(missing_ok=True)
        if prev_manifest is not None:
            write_atomic(manifest_path, prev_manifest)
        else:
            manifest_path.unlink(missing_ok=True)
        raise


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

    # Validate structure first, then capture a single immutable snapshot for SHA/version/promotion/zip.
    verify_structure_gate()
    snapshot = read_package_snapshot()
    pkg_sha = compute_snapshot_sha256(snapshot)
    version = read_package_version(snapshot=snapshot)
    promo = verify_metadata_only_promotion(version, snapshot=snapshot)
    zip_bytes, file_entries = build_archive_bytes(snapshot=snapshot)

    if args.verify:
        report = verify_existing(version, pkg_sha, zip_bytes, file_entries, promo)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["verdict"] == "PACKAGE_VERIFY_PASS" else 1

    manifest = build_manifest(version, pkg_sha, zip_bytes, file_entries, promo)
    manifest_bytes = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    zip_path = ARTIFACTS_DIR / f"wenfenskill-{version}.zip"
    manifest_path = ARTIFACTS_DIR / f"wenfenskill-{version}.manifest.json"
    result_holder: dict = {}

    def _verify_after_write() -> bool:
        rep = verify_existing(version, pkg_sha, zip_bytes, file_entries, promo)
        result_holder["report"] = rep
        return rep["verdict"] == "PACKAGE_VERIFY_PASS"

    commit_artifacts_atomic(zip_path, zip_bytes, manifest_path, manifest_bytes, _verify_after_write)
    report = result_holder["report"]
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["verdict"] == "PACKAGE_VERIFY_PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
