"""Tests for grounded.py. Run from the repo root with:  python3 -m unittest -v"""
import io
import json
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import grounded

ROOT = Path(__file__).resolve().parent.parent
CASES = sorted((ROOT / "cases").glob("*.json"))
POLICY = (ROOT / "cases" / "refund_policy.txt").read_text(encoding="utf-8")


def verdict(answer: str) -> str:
    """Verdict for a one-claim answer against the refund policy."""
    report = grounded.check(POLICY, answer)
    assert len(report["claims"]) == 1, report["claims"]
    return report["claims"][0]["verdict"]


class TestExampleCases(unittest.TestCase):
    """Each JSON file in cases/ carries the verdicts I expect, written before running it."""

    def test_cases_exist(self):
        self.assertGreaterEqual(len(CASES), 3)

    def test_every_case_matches_its_expected_verdicts(self):
        for path in CASES:
            case = json.loads(path.read_text(encoding="utf-8"))
            expected = case["expected"]
            report = grounded.run_case(path)
            with self.subTest(case=path.stem):
                self.assertEqual([c["verdict"] for c in report["claims"]], expected["claims"])
                self.assertEqual(report["overall"], expected["overall"])
                if "skipped" in expected:
                    self.assertEqual(report["skipped"], expected["skipped"])
                if "required" in expected:
                    self.assertEqual([r["status"] for r in report["required"]], expected["required"])


class TestRules(unittest.TestCase):
    """One small test per rule, so a failure points at the rule that broke."""

    def test_wording_changes_still_supported(self):
        self.assertEqual(verdict("Returned items need to be unused."), grounded.SUPPORTED)

    def test_wrong_number_is_contradicted(self):
        self.assertEqual(verdict("Report damaged items within 72 hours."), grounded.CONTRADICTED)

    def test_wrong_number_in_neighbouring_sentence_is_contradicted(self):
        # The 30 days lives one sentence away from "unused ... original packaging".
        claim = "Unused items in their original packaging can be returned within 60 days."
        self.assertEqual(verdict(claim), grounded.CONTRADICTED)

    def test_claim_spanning_two_sentences_is_supported(self):
        claim = "Unused items in their original packaging can be returned within 30 days."
        self.assertEqual(verdict(claim), grounded.SUPPORTED)

    def test_flipped_negation_is_contradicted(self):
        self.assertEqual(verdict("Gift cards are refundable."), grounded.CONTRADICTED)
        self.assertEqual(verdict("Final-sale items can't be refunded."), grounded.SUPPORTED)

    def test_number_words_are_numbers(self):
        self.assertEqual(verdict("Refunds take five to seven business days."), grounded.SUPPORTED)

    def test_invented_number_is_unsupported(self):
        self.assertEqual(verdict("You'll get a 10% discount on your next order."), grounded.UNSUPPORTED)

    def test_unrelated_neighbours_do_not_pool_words(self):
        # Regression: "open" (Orders page sentence) + "item" (exchanges sentence)
        # used to add up to a partial match for an invented claim.
        claim = "You can also return opened items if you include the receipt."
        self.assertEqual(verdict(claim), grounded.UNSUPPORTED)

    def test_pleasantries_and_questions_are_not_claims(self):
        report = grounded.check(POLICY, "Thanks for reaching out! Is there anything else I can help with?")
        self.assertEqual(report["claims"], [])
        self.assertEqual(report["overall"], "no_claims")

    def test_clauses_are_judged_separately(self):
        report = grounded.check(POLICY, "Items can be returned within 30 days, and shipping is always free.")
        self.assertEqual([c["verdict"] for c in report["claims"]],
                         [grounded.SUPPORTED, grounded.UNSUPPORTED])

    def test_cli_runs_on_a_case(self):
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(grounded.main(["--case", str(CASES[0]), "--json"]), 0)
        self.assertEqual(json.loads(out.getvalue())["overall"], "supported")


class TestKnownLimits(unittest.TestCase):
    """Cases the checker gets wrong today. expectedFailure keeps them visible:
    if one starts passing, unittest reports an 'unexpected success'."""

    @unittest.expectedFailure
    def test_who_does_what(self):
        # The policy says the CUSTOMER pays return shipping. Every content word
        # matches, so word overlap calls this supported. It is a contradiction.
        self.assertNotEqual(verdict("We'll pay for the return shipping."), grounded.SUPPORTED)

    @unittest.expectedFailure
    def test_paraphrase_with_no_shared_words(self):
        # True to the policy, but shares no content words with it, so it reads as made up.
        claim = "You can send things back within a month and get your money back."
        self.assertEqual(verdict(claim), grounded.SUPPORTED)

    @unittest.expectedFailure
    def test_true_negative_restatement(self):
        # "Can't return after 30 days" is the same rule as "can return within 30 days",
        # but the negation check only sees "not" on one side and cries contradiction.
        self.assertNotEqual(verdict("You can't return items after 30 days."), grounded.CONTRADICTED)


if __name__ == "__main__":
    unittest.main()
