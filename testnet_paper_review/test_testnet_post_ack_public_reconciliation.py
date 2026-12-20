"""No-network post-ACK public /info snapshot and protection tests."""
from copy import deepcopy
from dataclasses import replace
import ast
from pathlib import Path
import unittest

from testnet_paper_review.testnet_post_ack_public_reconciliation import (
    review_public_post_ack_once as production_review, PostAckPublicHold
)
from testnet_paper_review.test_offline_bracket_reconciliation import proof as legacy_proof
from testnet_paper_review.test_offline_signer_boundary import valid
from testnet_paper_review.offline_client_order_bundle import build_offline_client_order_bundle
from unittest.mock import Mock


def proof():
    case=legacy_proof()
    bundle=build_offline_client_order_bundle(**valid())
    assert case["plan"]==valid()["plan"]
    for row,source in zip(case["open_orders"],bundle.orders[1:]):
        row["limitPx"]=source["limit_px"]
    for row,source in zip(case["frontend_open_orders"],bundle.orders[1:]):
        row.update(limitPx=source["limit_px"],cloid=source["cloid"])
    entry=case["response"]["response"]["data"]["statuses"][0]["filled"]
    entry.update(avgPx=case["positions"][0]["position"]["entryPx"],cloid=bundle.orders[0]["cloid"])
    case["bundle"]=bundle
    return case


def status_records(case):
    return {row["cloid"]:{"status":"order","order":{"status":"open","order":deepcopy(row)}}
            for row in case["frontend_open_orders"]}


def review_public_post_ack_once(**kw):
    # All public reads and status lookups are fixtures. Never use live HTTP.
    case=proof()
    kw.setdefault("bundle",case["bundle"])
    kw.setdefault("status_reader",status_records(case).__getitem__)
    return production_review(**kw)



class FakeReads:
    def __init__(self, fixture, *, mutate=None, fail_at=None):
        self.fixture=fixture
        self.mutate=mutate
        self.fail_at=fail_at
        self.calls=[]
    def __call__(self, kind):
        self.calls.append(kind)
        count=len(self.calls)
        if count==self.fail_at:
            raise TimeoutError("synthetic public info timeout")
        if kind=="clearinghouseState":
            value={"assetPositions":deepcopy(self.fixture["positions"])}
        elif kind=="openOrders":
            value=deepcopy(self.fixture["open_orders"])
        elif kind=="frontendOpenOrders":
            value=deepcopy(self.fixture["frontend_open_orders"])
        else:
            raise AssertionError("unexpected public read")
        if self.mutate is not None and count>3:
            value=self.mutate(kind,value)
        return value


def run(*, changes=None, mutate=None, clock=None, reader=None):
    case=proof()
    if changes:case.update(changes)
    reads=reader or FakeReads(case,mutate=mutate)
    result=review_public_post_ack_once(
        plan=case["plan"],response=case["response"],
        reader=reads,clock=clock or (lambda:case["now_s"])
    )
    return result,reads


class TestPostAckPublicReconciliation(unittest.TestCase):
    def test_complete_position_and_both_exits_still_review_only(self):
        result,reader=run()
        self.assertFalse(result.may_send)
        self.assertFalse(result.guarantees_stop_execution)
        self.assertEqual(result.position_count,1)
        self.assertEqual(result.open_protection_count,2)
        self.assertEqual([result.entry_oid,result.take_profit_oid,result.stop_loss_oid],
                         [101,102,103])
        self.assertEqual(reader.calls,[
            "clearinghouseState","openOrders","frontendOpenOrders"]*2)

    def test_mark_dependent_valuation_changes_do_not_invalidate_protection(self):
        case=proof()
        case["positions"][0]["position"].update(
            unrealizedPnl="0.01",positionValue="19.75",returnOnEquity="0.0005")
        def move_mark(kind,value):
            if kind=="clearinghouseState":
                value["assetPositions"][0]["position"].update(
                    unrealizedPnl="0.02",positionValue="19.76",returnOnEquity="0.001")
            return value
        result,_=run(reader=FakeReads(case,mutate=move_mark))
        self.assertFalse(result.may_send)
        self.assertEqual(result.open_protection_count,2)

    def test_exposure_margin_or_entry_changes_still_hold(self):
        for fields in ({"szi":"0.01"},{"szi":"-0.30"},
                       {"leverage":{"type":"cross","value":1}},
                       {"leverage":{"type":"isolated","value":2}},
                       {"entryPx":"66.41"},{"marginUsed":"99"}):
            def mutate(kind,value):
                if kind=="clearinghouseState":
                    value["assetPositions"][0]["position"].update(fields)
                return value
            with self.subTest(fields=fields),self.assertRaises(PostAckPublicHold):
                run(mutate=mutate)

    def test_invalid_first_snapshot_cannot_be_hidden_by_valid_second(self):
        case=proof()
        case["positions"][0]["position"]["szi"]="0.01"
        def restore(kind,value):
            if kind=="clearinghouseState":
                value["assetPositions"]=proof()["positions"]
            return value
        with self.assertRaises(PostAckPublicHold):
            run(reader=FakeReads(case,mutate=restore))

    def test_missing_or_changed_stop_between_snapshots_fails_closed(self):
        def drop_stop(kind,value):
            return value[:-1] if kind in ("openOrders","frontendOpenOrders") else value
        with self.assertRaises(PostAckPublicHold):
            run(mutate=drop_stop)

    def test_missing_stop_in_both_snapshots_fails_closed(self):
        for key in ("open_orders","frontend_open_orders"):
            case=proof()
            case[key].pop()
            with self.subTest(key=key),self.assertRaises(PostAckPublicHold):
                review_public_post_ack_once(plan=case["plan"],response=case["response"],
                    reader=FakeReads(case),clock=lambda:case["now_s"])

    def test_account_changes_or_foreign_positions_hold(self):
        def unexpected_position(kind,value):
            if kind=="clearinghouseState":
                value["assetPositions"].append({"position":{"coin":"ETH","szi":"1"}})
            return value
        with self.assertRaises(PostAckPublicHold):
            run(mutate=unexpected_position)
        case=proof()
        case["positions"].append({"position":{"coin":"ETH","szi":"1"}})
        with self.assertRaises(PostAckPublicHold):
            review_public_post_ack_once(plan=case["plan"],response=case["response"],
                reader=FakeReads(case),clock=lambda:case["now_s"])

    def test_timeout_in_each_public_read_is_hold(self):
        case=proof()
        for count in range(1,7):
            with self.subTest(count=count),self.assertRaises(PostAckPublicHold):
                review_public_post_ack_once(plan=case["plan"],response=case["response"],
                    reader=FakeReads(case,fail_at=count),clock=lambda:case["now_s"])

    def test_bad_fill_ack_and_network_and_clock_hold(self):
        case=proof()
        for response in ({},{"status":"error"},None):
            with self.subTest(response=response),self.assertRaises(PostAckPublicHold):
                review_public_post_ack_once(plan=case["plan"],response=response,
                    reader=FakeReads(case),clock=lambda:case["now_s"])
        with self.assertRaises(PostAckPublicHold):
            review_public_post_ack_once(plan=case["plan"],response=case["response"],
                network="hyperliquid-mainnet",reader=FakeReads(case),clock=lambda:case["now_s"])
        ticks=iter((case["now_s"]-11,case["now_s"]))
        with self.assertRaises(PostAckPublicHold):
            review_public_post_ack_once(plan=case["plan"],response=case["response"],
                reader=FakeReads(case),clock=lambda:next(ticks))

    def test_actual_literal_child_ack_resolves_by_exact_client_ids(self):
        case=proof()
        case["response"]["response"]["data"]["statuses"][1:]=["waitingForTrigger","waitingForTrigger"]
        reads=FakeReads(case)
        lookup=Mock(side_effect=status_records(case).__getitem__)
        result=production_review(plan=case["plan"],bundle=case["bundle"],response=case["response"],
                                 reader=reads,status_reader=lookup,clock=lambda:case["now_s"])
        self.assertEqual((result.entry_oid,result.take_profit_oid,result.stop_loss_oid),(101,102,103))
        self.assertEqual([call.args[0] for call in lookup.call_args_list],
                         [o["cloid"] for o in case["bundle"].orders[1:]])
        self.assertFalse(result.may_send)

    def test_actual_literal_ack_missing_cancelled_or_wrong_status_holds(self):
        case=proof()
        case["response"]["response"]["data"]["statuses"][1:]=["waitingForTrigger","waitingForTrigger"]
        for mutation in ("missing","cancelled","wrong_oid","wrong_cloid","wrong_limit","timeout"):
            records=status_records(case)
            cloid=case["bundle"].orders[2]["cloid"]
            if mutation=="missing":records[cloid]={"status":"unknownOid"}
            elif mutation=="cancelled":records[cloid]["order"]["status"]="reduceOnlyCanceled"
            elif mutation=="wrong_oid":records[cloid]["order"]["order"]["oid"]=102
            elif mutation=="wrong_cloid":records[cloid]["order"]["order"]["cloid"]="0x"+"0"*32
            elif mutation=="wrong_limit":records[cloid]["order"]["order"]["limitPx"]="1"
            def lookup(c):
                if mutation=="timeout" and c==cloid:raise TimeoutError("fixture")
                return records[c]
            with self.subTest(mutation=mutation),self.assertRaises(PostAckPublicHold):
                production_review(plan=case["plan"],bundle=case["bundle"],response=case["response"],
                    reader=FakeReads(case),status_reader=lookup,clock=lambda:case["now_s"])

    def test_missing_bundle_or_status_reader_cannot_fallback(self):
        case=proof()
        for bundle,reader in ((None,Mock()),(case["bundle"],None)):
            account_reads=Mock()
            with self.assertRaises(PostAckPublicHold):
                production_review(plan=case["plan"],bundle=bundle,response=case["response"],
                    reader=account_reads,status_reader=reader,clock=lambda:case["now_s"])
            account_reads.assert_not_called()

    def test_wrong_limit_and_entry_price_hold(self):
        case=proof()
        for field in ("entryPx","limitPx"):
            changed=proof()
            if field=="entryPx":changed["positions"][0]["position"]["entryPx"]="66.41"
            else:changed["frontend_open_orders"][1]["limitPx"]="1"
            with self.subTest(field=field),self.assertRaises(PostAckPublicHold):
                run(reader=FakeReads(changed))

    def test_does_not_import_signers_or_exchange_or_sender(self):
        import testnet_paper_review.testnet_post_ack_public_reconciliation as mod
        tree=ast.parse(Path(mod.__file__).read_text())
        imports={n.module for n in ast.walk(tree)
                 if isinstance(n,ast.ImportFrom) and n.module}
        self.assertFalse(any(x.startswith((
            "hyperliquid.exchange","eth_account","testnet_paper_review.isolated_testnet_sender"
        )) for x in imports))
        methods={n.name for n in ast.walk(tree) if isinstance(n,ast.FunctionDef)}
        self.assertFalse({"send_once","submit_order","market_open","market_close","sign"} & methods)


if __name__=="__main__":
    unittest.main()
