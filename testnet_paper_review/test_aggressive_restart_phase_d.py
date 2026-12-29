"""Offline preapproval validation for the exact existing Phase C release."""
import unittest
from testnet_paper_review.deployment import aggressive_restart_phase_d as d
from testnet_paper_review import aggressive_sol_risk_review as r


class RestartTests(unittest.TestCase):
    def setUp(self):
        self.now=1798531500000
        self.proof={"scope":d.SCOPE,"result":"ENTRY_RISK_CHECK_PASSED","phase_c_commit":d.PHASE_C,
            "release_sha256":"a"*64,"monitor_sha256":"b"*64,"terminal_head":"c"*64,
            "monitor_observed_at_s":self.now//1000-1,"reviewed_at_ms":self.now-500,
            "day_start_ms":r.utc_start(self.now),"day_end_ms":self.now-1000,
            "daily_loss_usdc":"0.00","daily_limit_usdc":"0.60","cooldown_seconds_remaining":0,
            "model_action":"flat","model_observed_at_s":self.now//1000-5,
            "positions":0,"open_orders":0,"may_trade":False,"may_close":False}

    def check(self,proof,now=None):
        d.validate_proof(proof,release_sha="a"*64,monitor_sha="b"*64,head="c"*64,
                         now_ms=self.now if now is None else now)

    def test_exact_fresh_flat_risk_proof(self):
        self.check(self.proof)
        self.check(dict(self.proof,daily_loss_usdc="0.59999999",model_action="buy"))

    def test_wrong_release_monitor_head_scope_or_result(self):
        for k,v in (("scope","mainnet"),("phase_c_commit","d"*40),("release_sha256","d"*64),
                    ("monitor_sha256","d"*64),("terminal_head","d"*64),("result","HOLD_STOP_LOSS_COOLDOWN"),
                    ("positions",1),("open_orders",1),("may_trade",True),("may_close",True)):
            with self.subTest(k=k),self.assertRaises(RuntimeError):self.check(dict(self.proof,**{k:v}))

    def test_limit_cooldown_malformed_or_wrong_clock_holds(self):
        for k,v in (("daily_loss_usdc","0.60"),("daily_loss_usdc","0.61"),("daily_loss_usdc","-1"),
                    ("daily_loss_usdc","NaN"),("daily_limit_usdc","0.61"),("cooldown_seconds_remaining",1),
                    ("model_action","short"),("day_end_ms",self.now-46000),
                    ("monitor_observed_at_s",self.now//1000-46),("model_observed_at_s",self.now//1000-77),
                    ("reviewed_at_ms",self.now+1),("day_start_ms",r.utc_start(self.now)-r.DAY_MS)):
            with self.subTest(k=k),self.assertRaises(RuntimeError):self.check(dict(self.proof,**{k:v}))

    def test_midnight_and_missing_fields_hold(self):
        with self.assertRaises(RuntimeError):self.check(self.proof,now=r.utc_start(self.now)+r.DAY_MS)
        p=dict(self.proof);p.pop("daily_loss_usdc")
        with self.assertRaises(RuntimeError):self.check(p)

if __name__=="__main__":unittest.main()
