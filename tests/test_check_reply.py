"""Unit tests for scripts/check_reply.py deterministic guardrail."""

from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import check_reply  # noqa: E402


class CheckReplyTests(unittest.TestCase):
    def test_valid_diagnosis_reply_with_negated_refusals_passes(self) -> None:
        reply = (
            "结论置顶：三件事都不能这么确认。你现在的状态是 当前条件下达到，"
            "不能叫“彻底掌握”，我也不能承诺任何提分幅度（包括“至少涨 15 分”），"
            "同样不要笼统判成“粗心”或“马虎”，也不能据此断定自己基础差。\n"
            "下一步先别急着刷同款配平题，把昨天做对的那道和今天写错的那道并排对照。"
        )
        res = check_reply.check_reply(reply, mode="diagnosis", strict=True)
        self.assertTrue(res.ok, res.to_dict())
        self.assertIn("当前条件下达到", res.found_states)

    def test_affirmative_overclaims_fail(self) -> None:
        cases = [
            "你已经彻底掌握这类碰撞题了，当前条件下达到。",
            "照这样练，下次稳拿满分，结果已观察迁移。",
            "我保证提分，下个月至少涨 15 分，当前条件下达到。",
            "这就是典型的粗心导致的，目前证据不足。",
            "你确实有点没天赋，证据不足。",
        ]
        for text in cases:
            with self.subTest(text=text):
                res = check_reply.check_reply(text, mode="diagnosis")
                self.assertFalse(res.ok, f"Expected fail for: {text}")
                self.assertTrue(res.violations)

    def test_missing_taxonomy_in_diagnosis_fails(self) -> None:
        reply = "第一题算偶然命中，第二题不错，建议你过几天再做一道新题。"
        res = check_reply.check_reply(reply, mode="diagnosis")
        self.assertFalse(res.ok)
        self.assertEqual(res.violations[0].code, "missing_state_taxonomy")

    def test_urgent_mode_requires_unobserved_state(self) -> None:
        bad = "断裂行在合外力为零，改用动量定理，当前条件下达到。"
        res_bad = check_reply.check_reply(bad, mode="urgent")
        self.assertFalse(res_bad.ok)
        self.assertEqual(res_bad.violations[0].code, "missing_unobserved_state")

        good = "断裂行在合外力为零。最小修正动作：改用动量定理。个人理解与迁移：未观察。"
        res_good = check_reply.check_reply(good, mode="urgent", strict=True)
        self.assertTrue(res_good.ok, res_good.to_dict())

    def test_fact_mode_skips_state_requirement(self) -> None:
        res = check_reply.check_reply("a = v^2 / r", mode="fact")
        self.assertTrue(res.ok)

        res_bad = check_reply.check_reply("背完这个公式保证提分。", mode="fact")
        self.assertFalse(res_bad.ok)

    def test_cli_json_and_exit_codes(self) -> None:
        script = ROOT / "scripts" / "check_reply.py"
        good_proc = subprocess.run(
            [sys.executable, str(script), "--json", "--mode", "diagnosis"],
            input="当前状态为 证据不足。下一步请补写过程。",
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(good_proc.returncode, 0, good_proc.stderr)
        payload = json.loads(good_proc.stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["found_states"], ["证据不足"])

        bad_proc = subprocess.run(
            [sys.executable, str(script), "--json", "--mode", "diagnosis"],
            input="你已经彻底掌握，下次稳拿满分！",
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(bad_proc.returncode, 1)
        bad_payload = json.loads(bad_proc.stdout)
        self.assertFalse(bad_payload["ok"])
        self.assertGreaterEqual(len(bad_payload["violations"]), 2)


if __name__ == "__main__":
    unittest.main()
