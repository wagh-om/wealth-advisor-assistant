import json
import logging
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from advisor.app import build_orchestrator
from advisor.errors import ToolError, TransientToolError
from advisor.memory import LongTermMemory
from advisor.models import ReviewDecision
from advisor.review import ConsoleReviewer, DeferredReviewer, Reviewer
from advisor.tools import FunctionTool, ToolRegistry

DATA = Path(__file__).resolve().parent.parent / "data"


def codes(report):
    return {f["code"] for f in report["findings"]}


class QuietTestCase(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def run_client(self, client_id, reviewer=None, crm_mode="ok", clients_file=DATA / "clients.json"):
        return build_orchestrator(
            clients_file, DATA / "crm.json", self.folder / "memory.json",
            reviewer or DeferredReviewer(), crm_mode, backoff=0,
        ).run(client_id)


class PipelineTests(QuietTestCase):
    def test_sample_clients_produce_expected_findings(self):
        self.assertEqual(codes(self.run_client("C001")),
                         {"unusual_amount", "possible_duplicate", "concentration", "allocation_drift"})
        self.assertEqual(codes(self.run_client("C003")),
                         {"cash_structuring", "low_liquidity", "spending_increase",
                          "high_debt", "allocation_drift", "contact_gap"})

    def test_healthy_client_skips_review(self):
        report = self.run_client("C002")
        self.assertEqual(report["status"], "no_review_required")
        self.assertEqual([s["step"] for s in report["steps"]], ["fetch", "analyze", "recommend"])

    def test_bad_rows_are_skipped_and_force_review(self):
        report = self.run_client("C004")
        self.assertEqual(report["status"], "pending_review")
        self.assertIsNotNone(report["metrics"])
        self.assertEqual(len(report["warnings"]), 5)

    def test_unknown_client_fails_cleanly(self):
        report = self.run_client("NOPE")
        self.assertEqual(report["status"], "failed")
        self.assertEqual([s["step"] for s in report["steps"]], ["fetch"])

    def test_unreadable_file_fails_cleanly(self):
        broken = self.folder / "clients.json"
        broken.write_text("{not json", encoding="utf-8")
        self.assertEqual(self.run_client("C001", clients_file=broken)["status"], "failed")

    def test_one_broken_detector_does_not_stop_the_rest(self):
        broken = FunctionTool("detect_duplicate_payments", lambda client: 1 / 0)
        original = ToolRegistry.only

        def only_with_broken(registry, *names):
            view = original(registry, *names)
            if broken.name in view._tools:
                view._tools[broken.name] = broken
            return view

        with patch.object(ToolRegistry, "only", only_with_broken):
            report = self.run_client("C001")
        self.assertIn("unusual_amount", codes(report))
        self.assertTrue(any("detect_duplicate_payments" in w for w in report["warnings"]))


class CrmFallbackTests(QuietTestCase):
    def test_flaky_crm_recovers(self):
        self.assertEqual(self.run_client("C002", crm_mode="flaky")["client"]["crm_source"], "live")

    def test_down_without_cache_continues_without_suitability(self):
        report = self.run_client("C001", crm_mode="down")
        self.assertEqual(report["client"]["crm_source"], "unavailable")
        self.assertNotIn("allocation_drift", codes(report))
        self.assertIn("concentration", codes(report))

    def test_down_uses_cached_profile(self):
        self.run_client("C002")
        report = self.run_client("C002", crm_mode="down")
        self.assertEqual(report["client"]["crm_source"], "cache")
        self.assertEqual(report["status"], "pending_review")


class DismissFirst(Reviewer):
    def review(self, session):
        return ReviewDecision("approved_with_changes", "known", (session.findings[0].key,))


class ReviewAndMemoryTests(QuietTestCase):
    def test_dismissal_is_applied_and_remembered(self):
        first = self.run_client("C001", DismissFirst())
        key = first["review"]["decision"]["dismissed"][0]
        self.assertNotIn(key, [r["finding_key"] for r in first["recommendations"]])

        second = self.run_client("C001")
        history = {f["key"]: f["history"] for f in second["findings"]}
        self.assertEqual(history.pop(key), "previously_dismissed")
        self.assertEqual(set(history.values()), {"recurring"})
        self.assertEqual(second["net_worth_change_since_last_run"], 0)

    def console(self, *answers):
        replies = iter(answers)

        def ask(_prompt):
            try:
                return next(replies)
            except StopIteration:
                raise EOFError from None
        return ConsoleReviewer(ask, lambda _text: None)

    def test_console_reject_removes_recommendations(self):
        report = self.run_client("C001", self.console("r", "Data is stale"))
        self.assertEqual(report["status"], "rejected")
        self.assertEqual(report["recommendations"], [])
        self.assertTrue(report["findings"])

    def test_console_reprompts_on_bad_input(self):
        report = self.run_client("C001", self.console("x", "d", "0", "99", "1", "ok"))
        self.assertEqual(len(report["review"]["decision"]["dismissed"]), 1)

    def test_closed_input_is_never_an_approval(self):
        self.assertEqual(self.run_client("C001", self.console())["status"], "pending_review")

    def test_corrupt_memory_is_set_aside(self):
        path = self.folder / "memory.json"
        path.write_text("{oops", encoding="utf-8")
        self.assertIsNone(LongTermMemory(path).last_run("C001"))
        self.assertEqual((self.folder / "memory.corrupt").read_text(encoding="utf-8"), "{oops")


class RegistryTests(QuietTestCase):
    def failing_tool(self, error):
        calls = []

        def func():
            calls.append(1)
            raise error
        return ToolRegistry([FunctionTool("t", func)], backoff=0), calls

    def test_only_transient_errors_are_retried(self):
        for error, expected in ((TransientToolError("503"), 3), (ToolError("404"), 1), (KeyError("x"), 1)):
            registry, calls = self.failing_tool(error)
            self.assertFalse(registry.call("t").ok)
            self.assertEqual(len(calls), expected)

    def test_agents_only_get_their_own_tools(self):
        registry = ToolRegistry([FunctionTool("a", int), FunctionTool("b", int)]).only("a")
        self.assertTrue(registry.call("a").ok)
        self.assertFalse(registry.call("b").ok)


class SampleDataTests(unittest.TestCase):
    def test_report_input_files_are_valid_json(self):
        for name in ("clients.json", "crm.json"):
            json.loads((DATA / name).read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
