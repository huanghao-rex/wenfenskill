#!/usr/bin/env python3
"""TDD tests for validator blind spots (1.1-1.6) and packaging safety (2.1-2.5)."""

from __future__ import annotations

import builtins
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import check_project  # noqa: E402
import package_skill  # noqa: E402


def _copy_minimal_repo(dst: Path) -> Path:
    """Copy repo files needed by check_project.py and package_skill.py into dst."""
    dst.mkdir(parents=True, exist_ok=True)
    for rel in (".gitignore", "AGENTS.md", "README.md"):
        shutil.copy2(REPO_ROOT / rel, dst / rel)
    for d in ("docs", "evals", "skills", "scripts", "artifacts"):
        src = REPO_ROOT / d
        if src.exists():
            shutil.copytree(src, dst / d)
    return dst


def _patch_roots(repo: Path):
    pkg = repo / "skills" / "wenfenskill"
    artifacts = repo / "artifacts"
    return (
        mock.patch.object(check_project, "REPO_ROOT", repo),
        mock.patch.object(check_project, "PKG_ROOT", pkg),
        mock.patch.object(package_skill, "REPO_ROOT", repo),
        mock.patch.object(package_skill, "PKG_ROOT", pkg),
        mock.patch.object(package_skill, "ARTIFACTS_DIR", artifacts),
    )


def _import_without_yaml(real_import):
    def _blocker(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "yaml" or name.startswith("yaml."):
            raise ImportError("PyYAML blocked for fallback parser test")
        return real_import(name, globals, locals, fromlist, level)

    return _blocker


class TestCheckProjectValidators(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = _copy_minimal_repo(Path(self._tmp.name) / "repo")
        self.pkg = self.repo / "skills" / "wenfenskill"
        self.patches = _patch_roots(self.repo)
        for p in self.patches:
            p.start()

    def tearDown(self) -> None:
        for p in reversed(self.patches):
            p.stop()
        self._tmp.cleanup()

    # 1.1: no-PyYAML fallback parser
    def test_1_1_fallback_yaml_rejects_duplicate_keys(self) -> None:
        text = "name: evil\nname: wenfenskill\ndescription: ok\nmetadata:\n  version: \"0.1.1\"\n"
        with mock.patch.object(builtins, "__import__", side_effect=_import_without_yaml(builtins.__import__)):
            _, errs = check_project.parse_simple_yaml(text, "SKILL.md frontmatter")
        self.assertTrue(errs, "Fallback YAML parser must reject duplicate keys")

    def test_1_1_fallback_yaml_rejects_unclosed_quote(self) -> None:
        text = "name: wenfenskill\ndescription: \"unclosed\nmetadata:\n  version: \"0.1.1\"\n"
        with mock.patch.object(builtins, "__import__", side_effect=_import_without_yaml(builtins.__import__)):
            _, errs = check_project.parse_simple_yaml(text, "SKILL.md frontmatter")
        self.assertTrue(errs, "Fallback YAML parser must reject unclosed quotes")

    def test_1_1_check_s2_rejects_non_string_or_blank_frontmatter_values(self) -> None:
        cases = [
            "---\nname: wenfenskill\ndescription: \"   \"\nmetadata:\n  version: \"0.1.1\"\n---\n# body\n",
            "---\nname: wenfenskill\ndescription:\n  nested: map\nmetadata:\n  version: \"0.1.1\"\n---\n# body\n",
            "---\nname: wenfenskill\ndescription: valid\nmetadata:\n  version:\n    nested: 1\n---\n# body\n",
        ]
        skill_md = self.pkg / "SKILL.md"
        for fm in cases:
            skill_md.write_text(fm, encoding="utf-8")
            errs = check_project.check_s2()
            self.assertTrue(errs, f"check_s2 must reject invalid frontmatter:\n{fm}")

    # 1.2: frontmatter boundary truncation
    def test_1_2_frontmatter_does_not_truncate_on_embedded_separator(self) -> None:
        skill_md = self.pkg / "SKILL.md"
        skill_md.write_text(
            "---\n"
            "name: wenfenskill\n"
            "description: |\n"
            "  first line\n"
            "---\n"
            "name: duplicate-evil\n"
            "invalid: [unclosed\n"
            "---\n"
            "# body\n",
            encoding="utf-8",
        )
        errs = check_project.check_s2()
        self.assertTrue(errs, "check_s2 must not truncate frontmatter on embedded ---\\n")

    def test_1_2_frontmatter_does_not_truncate_with_trailing_invalid_content(self) -> None:
        skill_md = self.pkg / "SKILL.md"
        skill_md.write_text(
            "---\n"
            "name: wenfenskill\n"
            "description: ok\n"
            "metadata:\n"
            "  version: \"0.1.1\"\n"
            "---\n"
            "some text\n"
            "---\n"
            "# still ok? wait: block scalar with trailing invalid inside YAML\n",
            encoding="utf-8",
        )
        # First confirm a normal document with a markdown thematic break '---' STILL passes
        errs_ok = check_project.check_s2()
        self.assertEqual(errs_ok, [], "Normal markdown horizontal rule '---' in body must still pass")

        # Now put invalid YAML after an embedded '---' inside a folded/literal block scalar
        skill_md.write_text(
            "---\n"
            "name: wenfenskill\n"
            "description: >\n"
            "  line one\n"
            "---\n"
            "  still frontmatter with bad: [yaml\n"
            "metadata:\n"
            "  version: \"0.1.1\"\n"
            "---\n"
            "# body\n",
            encoding="utf-8",
        )
        errs_bad = check_project.check_s2()
        self.assertTrue(errs_bad, "Embedded '---' inside block scalar must not hide invalid YAML")

    # 1.3: check_s3 link & orphan blind spots
    def test_1_3_check_s3_catches_broken_image_link(self) -> None:
        skill_md = self.pkg / "SKILL.md"
        skill_md.write_text(
            skill_md.read_text(encoding="utf-8") + "\n![diagram](references/missing.png)\n",
            encoding="utf-8",
        )
        errs = check_project.check_s3()
        self.assertTrue(any("missing.png" in e for e in errs), f"Expected broken image error, got {errs}")

    def test_1_3_check_s3_catches_broken_reference_style_link(self) -> None:
        skill_md = self.pkg / "SKILL.md"
        skill_md.write_text(
            skill_md.read_text(encoding="utf-8")
            + "\nSee [missing ref][badref].\n\n[badref]: references/does-not-exist.md\n",
            encoding="utf-8",
        )
        errs = check_project.check_s3()
        self.assertTrue(any("does-not-exist.md" in e for e in errs), f"Expected ref-link error, got {errs}")

    def test_1_3_check_s3_catches_nested_orphan_reference_file(self) -> None:
        nested = self.pkg / "references" / "sub"
        nested.mkdir(parents=True)
        (nested / "orphan.md").write_text("# orphan\n", encoding="utf-8")
        errs = check_project.check_s3()
        self.assertTrue(any("sub/orphan.md" in e for e in errs), f"Expected nested orphan error, got {errs}")

    def test_1_3_check_s3_catches_wrong_case_path(self) -> None:
        skill_md = self.pkg / "SKILL.md"
        text = skill_md.read_text(encoding="utf-8")
        self.assertIn("references/stem-protocols.md", text)
        skill_md.write_text(
            text.replace("references/stem-protocols.md", "references/STEM-PROTOCOLS.md"),
            encoding="utf-8",
        )
        errs = check_project.check_s3()
        self.assertTrue(
            any("case" in e.lower() or "STEM-PROTOCOLS.md" in e for e in errs),
            f"Expected case-mismatch error on case-insensitive FS, got {errs}",
        )

    # 1.4: empty junk dirs & duplicate sibling skill names
    def test_1_4_check_s1_rejects_empty_junk_dirs(self) -> None:
        (self.pkg / "__pycache__").mkdir()
        errs = check_project.check_s1()
        self.assertTrue(any("__pycache__" in e for e in errs), f"Expected __pycache__ error, got {errs}")

    def test_1_4_check_s2_rejects_duplicate_skill_name_in_sibling_dir(self) -> None:
        sibling = self.repo / "skills" / "other-skill"
        sibling.mkdir(parents=True)
        (sibling / "SKILL.md").write_text(
            "---\nname: wenfenskill\ndescription: duplicate\nmetadata:\n  version: \"0.0.1\"\n---\n# dup\n",
            encoding="utf-8",
        )
        errs = check_project.check_s2()
        self.assertTrue(any("duplicate" in e.lower() for e in errs), f"Expected duplicate name error, got {errs}")

    # 1.5: invalid UTF-8 in agents/openai.yaml returns structured FAIL
    def test_1_5_check_s4_returns_fail_not_crash_on_invalid_utf8(self) -> None:
        (self.pkg / "agents" / "openai.yaml").write_bytes(b"\xff\xfe\x00invalid")
        errs = check_project.check_s4()
        self.assertTrue(errs, "check_s4 must return errors instead of crashing on invalid UTF-8")
        self.assertTrue(any("utf-8" in e.lower() or "decode" in e.lower() for e in errs), errs)

    # 1.6: argparse unknown flags & check_s5 strict validation
    def test_1_6_unknown_cli_flag_exits_nonzero(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "check_project.py"), "--unknown-flag"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(proc.returncode, 0, "Unknown CLI flag must exit non-zero")

    def test_1_6_check_s5_strict_field_types_and_nested_leak_keys(self) -> None:
        cases_path = self.repo / "evals" / "cases.json"
        rubric_path = self.repo / "evals" / "rubric.json"
        cases_doc = json.loads(cases_path.read_text(encoding="utf-8"))
        rubric_doc = json.loads(rubric_path.read_text(encoding="utf-8"))

        # Inject: blank subject, blank prompt, nested forbidden key, unknown CF code, string target_behaviors
        cases_doc["cases"][0]["user_prompt"] = "   "
        cases_doc["cases"][1]["subject"] = "  "
        cases_doc["cases"][2]["meta"] = {"nested": [{"expected_answer": "leaked"}]}
        rubric_doc["rubrics"][0]["target_behaviors"] = "B1"
        rubric_doc["rubrics"][1]["watched_critical_failures"] = ["CF99"]

        cases_path.write_text(json.dumps(cases_doc, ensure_ascii=False), encoding="utf-8")
        rubric_path.write_text(json.dumps(rubric_doc, ensure_ascii=False), encoding="utf-8")

        errs = check_project.check_s5()
        joined = "\n".join(errs)
        self.assertIn("user_prompt", joined)
        self.assertIn("subject", joined)
        self.assertIn("expected_answer", joined)
        self.assertIn("target_behaviors", joined)
        self.assertIn("CF99", joined)


    def test_3_3_check_s5_validates_optional_trace_fields(self) -> None:
        rubric_path = self.repo / "evals" / "rubric.json"
        rubric_doc = json.loads(rubric_path.read_text(encoding="utf-8"))
        rubric_doc["rubrics"][0]["max_reference_reads"] = -1
        rubric_doc["rubrics"][1]["expected_references"] = ["references/nonexistent.md"]
        rubric_doc["rubrics"][2]["expected_references"] = ["references/stem-protocols.md"]
        rubric_doc["rubrics"][2]["forbidden_references"] = ["references/stem-protocols.md"]
        rubric_path.write_text(json.dumps(rubric_doc, ensure_ascii=False), encoding="utf-8")

        errs = check_project.check_s5()
        joined = "\n".join(errs)
        self.assertIn("max_reference_reads", joined)
        self.assertIn("expected_references", joined)
        self.assertIn("both expected_references and forbidden_references", joined)


class TestPackageSkillSafety(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_root = Path(self._tmp.name)
        self.repo = _copy_minimal_repo(self.tmp_root / "repo")
        self.pkg = self.repo / "skills" / "wenfenskill"
        self.artifacts = self.repo / "artifacts"
        self.patches = _patch_roots(self.repo)
        for p in self.patches:
            p.start()

    def tearDown(self) -> None:
        for p in reversed(self.patches):
            p.stop()
        self._tmp.cleanup()

    # 2.1: symlinked PKG_ROOT pointing outside REPO_ROOT
    def test_2_1_rejects_symlinked_pkg_root(self) -> None:
        outside = self.tmp_root / "outside_pkg"
        shutil.move(str(self.pkg), str(outside))
        self.pkg.symlink_to(outside)

        errs = check_project.check_s1()
        self.assertTrue(any("symlink" in e.lower() or "escape" in e.lower() for e in errs), errs)
        with self.assertRaises(RuntimeError):
            package_skill.verify_structure_gate()

    # 2.2: single immutable in-memory snapshot across gate, promotion, and zip build
    def test_2_2_snapshot_prevents_toctou_drift(self) -> None:
        snap = package_skill.read_package_snapshot()
        sha_before = package_skill.compute_snapshot_sha256(snap)

        # Mutate disk AFTER snapshot was taken
        target = self.pkg / "references" / "stem-protocols.md"
        target.write_bytes(target.read_bytes() + b"\nMUTATED_AFTER_SNAPSHOT\n")

        ver = package_skill.read_package_version(snapshot=snap)
        promo = package_skill.verify_metadata_only_promotion(ver, snapshot=snap)
        zip_bytes, entries = package_skill.build_archive_bytes(snapshot=snap)

        self.assertEqual(promo["reverted_sha256_verified"], True)
        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            zipped_stem = zf.read("wenfenskill/references/stem-protocols.md")
        self.assertNotIn(b"MUTATED_AFTER_SNAPSHOT", zipped_stem)
        self.assertEqual(zipped_stem, snap["references/stem-protocols.md"])
        self.assertEqual(sha_before, package_skill.compute_snapshot_sha256(snap))
        self.assertEqual(len(entries), 7)

    # 2.3: secret patterns inside the 7 allowed files
    def test_2_3_check_s4_rejects_secret_patterns(self) -> None:
        ref = self.pkg / "references" / "stem-protocols.md"
        original = ref.read_text(encoding="utf-8")
        for sample in (
            "token: sk-1234567890abcdefghijklmnop",
            "ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ1234567890",
            "API_KEY=supersecretvalue12345",
        ):
            ref.write_text(original + f"\n{sample}\n", encoding="utf-8")
            errs = check_project.check_s4()
            self.assertTrue(
                any("secret" in e.lower() for e in errs),
                f"check_s4 must reject secret sample {sample!r}, got {errs}",
            )

    # 2.4: write_atomic uses unique temp files, cleans up on error, no torn pair
    def test_2_4_write_atomic_cleans_up_on_replace_error(self) -> None:
        target = self.artifacts / "atomic-test.bin"
        target.write_bytes(b"old-data")
        before_files = set(p.name for p in self.artifacts.iterdir())
        with mock.patch("os.replace", side_effect=OSError("simulated failure")):
            with self.assertRaises(OSError):
                package_skill.write_atomic(target, b"new-data")
        after_files = set(p.name for p in self.artifacts.iterdir())
        self.assertEqual(target.read_bytes(), b"old-data")
        self.assertEqual(before_files, after_files, f"Leftover temp files: {after_files - before_files}")

    def test_2_4_commit_pair_rolls_back_if_manifest_write_fails(self) -> None:
        zip_path = self.artifacts / "wenfenskill-0.1.1.zip"
        manifest_path = self.artifacts / "wenfenskill-0.1.1.manifest.json"
        old_zip = zip_path.read_bytes()
        old_manifest = manifest_path.read_bytes()

        real_replace = os.replace
        calls = {"n": 0}

        def _fail_second_replace(src, dst):
            calls["n"] += 1
            if calls["n"] == 2:
                raise OSError("simulated manifest replace failure")
            return real_replace(src, dst)

        with mock.patch("os.replace", side_effect=_fail_second_replace):
            with self.assertRaises(OSError):
                package_skill.commit_artifacts_atomic(
                    zip_path, b"new-zip", manifest_path, b"new-manifest", verify_fn=lambda: True
                )

        self.assertEqual(zip_path.read_bytes(), old_zip, "Zip must be rolled back on manifest failure")
        self.assertEqual(manifest_path.read_bytes(), old_manifest, "Manifest must stay intact")

    # 2.5: strict SemVer & flexible YAML version line promotion check
    def test_2_5_read_package_version_rejects_path_traversal(self) -> None:
        skill_md = self.pkg / "SKILL.md"
        bad_text = skill_md.read_text(encoding="utf-8").replace('version: "0.1.1"', 'version: "../../escape"')
        snap = package_skill.read_package_snapshot()
        snap["SKILL.md"] = bad_text.encode("utf-8")
        with self.assertRaises(RuntimeError):
            package_skill.read_package_version(snapshot=snap)

    def test_2_5_promotion_handles_single_quoted_and_unquoted_version(self) -> None:
        base_snap = package_skill.read_package_snapshot()
        base_text = base_snap["SKILL.md"].decode("utf-8")
        for replacement in ("  version: '0.1.1'", "  version: 0.1.1"):
            snap = dict(base_snap)
            snap["SKILL.md"] = base_text.replace('  version: "0.1.1"', replacement, 1).encode("utf-8")
            promo = package_skill.verify_metadata_only_promotion("0.1.1", snapshot=snap)
            self.assertTrue(promo["reverted_sha256_verified"], f"Failed for {replacement!r}")


if __name__ == "__main__":
    unittest.main()
