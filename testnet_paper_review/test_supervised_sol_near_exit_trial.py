"""No exchange writes: offline checks of closer virtual fixture and cleanup."""
from dataclasses import asdict, replace
from decimal import Decimal
from contextlib import nullcontext
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from testnet_paper_review import supervised_sol_near_exit_trial as near
from testnet_paper_review import supervised_sol_testnet_trial as trial
from testnet_paper_review import supervised_trial_exit_review as exits
from testnet_paper_review.test_supervised_sol_testnet_trial import wire


class NearExitTests(unittest.TestCase):
    def setUp(self):
        self.kw=dict(mid="57.3025",decimals=2,asset=0,manifest="a"*64, now=100,request_id="b"*32)
        self.plan=near.build_plan(**self.kw)
        self.original=trial.build_plan(**self.kw)
        self.saved=({"plan":asdict(self.original),"action":wire(self.original),
                     "scope":"SUPERVISED_TESTNET_ONLY_NO_RETRY",
                     "approval_sha256":trial._digest(asdict(self.original))},{})
        self.cleanup=exits.ExitReview(exits.CLEANUP_RESULT,self.original.quantity)

    def test_near_distances_keep_old_entry_quantity_and_budget(self):
        p=self.plan;o=self.original; ref=Decimal(p.reference)
        self.assertEqual((p.entry,p.quantity,p.notional),(o.entry,o.quantity,o.notional))
        self.assertLessEqual(Decimal(p.notional),20)
        self.assertLess(Decimal(o.stop),Decimal(p.stop))
        self.assertGreater(Decimal(o.take),Decimal(p.take))
        self.assertTrue(Decimal(p.stop)<ref<=Decimal(p.entry)<Decimal(p.take))
        self.assertLessEqual(abs(Decimal(p.take)/ref-1-near.TAKE_DISTANCE),Decimal("0.0001"))
        self.assertLessEqual(abs(1-Decimal(p.stop)/ref-near.STOP_DISTANCE),Decimal("0.0001"))
        self.assertEqual(p.endpoint,trial.TESTNET_ENDPOINT)
        trial._validate_wire(p,wire(p))
        with self.assertRaises(trial.TrialHold):trial._validate_plan(p,100)

    def test_cleanup_requires_exact_result_and_no_authority(self):
        with patch.object(near.automatic,"_read_this_attempt",return_value=self.saved), \
             patch.object(near.automatic,"_bounded",nullcontext), \
             patch.object(exits,"review_once",return_value=self.cleanup) as r:
            self.assertEqual(near.review_prior_cleanup(now_ms=300000),self.cleanup)
            r.assert_called_once_with(*self.saved,now_ms=300000,cleanup_only=True)
            for result in (replace(self.cleanup,may_trade=True),replace(self.cleanup,positions=1),
                           replace(self.cleanup,exit_quantity="999"),
                           replace(self.cleanup,result="STOP_LOSS_FILL_VERIFIED")):
                r.return_value=result
                with self.assertRaises(near.automatic.AutoExitHold):
                    near.review_prior_cleanup(now_ms=300000)

    def test_preview_requires_both_prior_checks_and_has_no_send(self):
        with patch.object(near.automatic,"_original_senders_held") as held, \
             patch.object(near.automatic,"_prior_verified") as prior, \
             patch.object(near,"review_prior_cleanup",return_value=self.cleanup) as cleanup, \
             patch.object(near.os.path,"lexists",return_value=False), \
             patch.object(near.automatic,"_bounded",nullcontext), \
             patch.object(near.importlib.metadata,"version",return_value=trial.SDK_VERSION_REVIEWED), \
             patch.object(trial,"_measure",return_value="a"*64), \
             patch.object(trial,"_snapshot",return_value=("57.3025",2,0)), \
             patch.object(trial,"_wire",side_effect=wire), \
             patch.object(trial,"load_local_agent") as key, patch.object(trial,"_submit") as submit:
            r=near.preview()
            self.assertFalse(r["may_trade"] or r["may_close"])
            self.assertEqual(r["status"],"REVIEW_ONLY_HOLD")
            held.assert_called_once();prior.assert_called_once();cleanup.assert_called_once()
            key.assert_not_called();submit.assert_not_called()
            cleanup.side_effect=near.automatic.AutoExitHold()
            with self.assertRaises(near.automatic.AutoExitHold):near.preview()

    def test_no_execution_mode(self):
        self.assertTrue(near.REVIEW_HOLD)
        self.assertNotIn(near.TRIAL_DIR,(trial.TRIAL_DIR,near.automatic.TRIAL_DIR))
        with patch.object(trial,"load_local_agent") as key,patch.object(trial,"_submit") as submit:
            with self.assertRaises(SystemExit) as exc:near.main(["--supervised-execute"])
            self.assertEqual(exc.exception.code,2)
            key.assert_not_called();submit.assert_not_called()


if __name__=="__main__":unittest.main()
