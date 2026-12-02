"""Offline contract checks for a manual, no-secret Testnet diagnostic workflow."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github/workflows/hyperliquid-testnet-public-account-status.yml"


class ManualTestnetStatusWorkflowTests(unittest.TestCase):
    def test_dispatch_only_read_only(self):
        raw = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("workflow_dispatch: {}", raw)
        for trigger in ("  schedule:", "  push:", "  pull_request:"):
            self.assertNotIn(trigger, raw)
        self.assertIn("  contents: read", raw)
        self.assertIn("persist-credentials: false", raw)
        self.assertIn("testnet_daily_readonly_preflight import review_once", raw)
        self.assertIn('result["decision"].status != "HOLD"', raw)
        self.assertIn("NO ORDERS", raw)

    def test_no_credentials_or_trade_calls(self):
        raw = WORKFLOW.read_text(encoding="utf-8")
        forbidden = (
            "secrets." , "HL_PRIVATE_KEY", "HL_TESTNET_PRIVATE_KEY",
            "HL_ACCOUNT_ADDRESS", "market_open(", "market_close(",
            "execute_trade(", "bulk_orders(", "Exchange(",
            "hyperliquid_executor", "execute-trades.yml",
            "https://api.hyperliquid.xyz", "/exchange",
        )
        for item in forbidden:
            with self.subTest(item=item):
                self.assertNotIn(item, raw)

    def test_pr_only_testnet_account_audit_uses_isolated_mock_tests(self):
        raw = (ROOT / ".github/workflows/testnet-account-snapshot-audit.yml").read_text(encoding="utf-8")
        self.assertIn("  pull_request:", raw)
        self.assertIn("  contents: read", raw)
        self.assertIn("persist-credentials: false", raw)
        self.assertIn("sudo -n unshare --net", raw)
        self.assertIn('--setuid "$(id -u)" --setgid "$(id -g)"', raw)
        self.assertIn("python3 -B -m unittest", raw)
        self.assertIn("HOLD: offline fixtures only", raw)
        for module in ("test_testnet_daily_readonly_preflight", "test_testnet_spot_funds_probe",
                       "test_testnet_public_agent_review", "test_testnet_public_sol_market",
                       "test_testnet_server_deployment_check"):
            self.assertIn("testnet_paper_review."+module, raw)
        for live_call in ("review_once(", "fetch_spot(", "read_account_mode(",
                          "review_public_agents(", "--read-only-check", "fetch_public_info("):
            self.assertNotIn(live_call, raw)
        for forbidden in (
            "workflow_dispatch:", "  schedule:", "  push:",
            "secrets.", "HL_PRIVATE_KEY", "HL_ACCOUNT_ADDRESS",
            "market_open(", "market_close(", "bulk_orders(",
            "Exchange(", "execute_trade(", "/exchange",
            "https://api.hyperliquid.xyz",
        ):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, raw)

    def test_no_trading_authorization(self):
        raw = WORKFLOW.read_text(encoding="utf-8")
        for item in ("may_send", "may_sign", "permits_submission"):
            self.assertNotIn(item, raw)
        self.assertIn("HOLD: read-only status does not grant", raw)


if __name__ == "__main__":
    unittest.main()
