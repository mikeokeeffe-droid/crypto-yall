"""Offline-only fill reconciliation and fixed Testnet read boundary tests."""
from dataclasses import asdict
import copy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from testnet_paper_review import supervised_sol_testnet_trial as trial
from testnet_paper_review import supervised_trial_exit_review as review


class ExitReviewTests(unittest.TestCase):
    def setUp(self):
        plan = trial.build_plan(mid="59.8",decimals=2,asset=0,manifest="a"*64, now=100,request_id="b"*32)
        self.plan = plan
        self.bundle = trial._bundle(plan)
        action = {"type":"order","grouping":"normalTpsl","orders":[
            {"a":0,"b":s["is_buy"],"p":s["limit_px"],"s":s["sz"],"r":s["reduce_only"],
             "t":s["order_type"],"c":s["cloid"]} for s in self.bundle.orders]}
        self.attempt={"scope":"SUPERVISED_TESTNET_ONLY_NO_RETRY","plan":asdict(plan),
                      "approval_sha256":trial._digest(asdict(plan)),"action":action}
        self.response={"status":"ok","response":{"type":"order","data":{"statuses":[
            {"filled":{"oid":101,"totalSz":plan.quantity,"avgPx":"59.77","cloid":self.bundle.orders[0]["cloid"]}},
            "waitingForTrigger","waitingForTrigger"]}}}
        self.flat=({"assetPositions":[],"marginSummary":{}},[],[])
        self.start=100000
        self.end=300000

    def child(self,i,state):
        s=self.bundle.orders[i]
        return {"status":"order","order":{"status":state,"statusTimestamp":200000,
            "order":{"coin":"SOL","side":"A","oid":101+i,"cloid":s["cloid"],"timestamp":120000,
                "sz":s["sz"],"origSz":s["sz"],"limitPx":s["limit_px"],
                "triggerPx":s["order_type"]["trigger"]["triggerPx"],"isTrigger":True,
                "reduceOnly":True,"orderType":"Take Profit Market" if i==1 else "Stop Market"}}}

    def fill(self,oid,tid,side,pre,size,price,when):
        return {"coin":"SOL","oid":oid,"tid":tid,"side":side,"sz":size,"px":price,
                "time":when,"startPosition":pre,"dir":"Open Long" if side=="B" else "Close Long"}

    def fixtures(self,which="tp"):
        if which=="tp":
            children=[self.child(1,"triggered"),self.child(2,"siblingFilledCanceled")]; oid=102; px="60.99"
        elif which=="sl":
            children=[self.child(1,"reduceOnlyCanceled"),self.child(2,"filled")]; oid=103; px="59.20"
        else:
            children=[self.child(1,"reduceOnlyCanceled"),self.child(2,"reduceOnlyCanceled")]; oid=104; px="59.78"
        return children,[self.fill(101,1,"B","0.0","0.33","59.77",120000),
                         self.fill(oid,2,"A","0.33","0.33",px,200000)]

    def check(self,children,fills,**kw):
        return review.reconcile(kw.get("attempt",self.attempt),self.response,children,fills,
                                kw.get("before",self.flat),kw.get("after",self.flat),
                                end_ms=kw.get("end",self.end))

    def test_both_protective_execution_paths_and_other_close(self):
        for kind, expected in (("tp","TAKE_PROFIT_FILL_VERIFIED"),("sl","STOP_LOSS_FILL_VERIFIED"),
                               ("other","OTHER_CLOSING_ORDER_VERIFIED_NOT_AUTOMATIC_EXIT")):
            with self.subTest(kind=kind):
                r=self.check(*self.fixtures(kind))
                self.assertEqual(r.result,expected)
                self.assertEqual(r.exit_quantity,"0.33")
                self.assertFalse(r.may_trade or r.may_close)
                self.assertEqual(r.status,"REVIEW_ONLY_HOLD")

    def test_triggered_without_exit_fill_is_not_execution(self):
        c,f=self.fixtures()
        with self.assertRaises(review.ExitHold):self.check(c,f[:1])

    def test_unrelated_exit_after_trigger_does_not_prove_automatic_fill(self):
        c,f=self.fixtures(); f[1]["oid"]=999
        with self.assertRaises(review.ExitHold):self.check(c,f)

    def test_split_exit_fills_reconcile_even_reverse_order(self):
        c,f=self.fixtures()
        f[1]["sz"]="0.10"
        f.append(self.fill(102,3,"A","0.23","0.23","60.99",200000))
        self.assertEqual(self.check(c,list(reversed(f))).result,"TAKE_PROFIT_FILL_VERIFIED")

    def test_split_entry_fills_reconcile_to_exact_ack(self):
        c,f=self.fixtures()
        f[0]["sz"]="0.10"
        f.append(self.fill(101,3,"B","0.10","0.23","59.77",120000))
        self.assertEqual(self.check(c,list(reversed(f))).result,"TAKE_PROFIT_FILL_VERIFIED")

    def test_partial_duplicate_foreign_wrong_direction_mixed_exit_fails(self):
        for change in ({"sz":"0.1"},{"tid":1},{"coin":"BTC"},{"startPosition":"0.1"},
                       {"dir":"Open Short"},{"side":"B"},{"time":99},{"px":"1"},{"oid":103}):
            c,f=self.fixtures();f[1].update(change)
            with self.subTest(change=change),self.assertRaises(review.ExitHold):self.check(c,f)
        c,f=self.fixtures(); f[1]["sz"]="0.1"
        f.append(self.fill(103,3,"A","0.23","0.23","59.20",200000))
        with self.assertRaises(review.ExitHold):self.check(c,f)

    def test_child_identity_shape_and_sibling_checks(self):
        for change in ({"cloid":"0x"+"0"*32},{"oid":101},{"reduceOnly":False},
                      {"origSz":"0.2"},{"triggerPx":"1"},{"limitPx":"1"},
                      {"orderType":"Stop Market"},{"timestamp":1},{"isTrigger":False}):
            c,f=self.fixtures();c[0]["order"]["order"].update(change)
            with self.subTest(change=change),self.assertRaises(review.ExitHold):self.check(c,f)
        for status in ("open","canceled","marketOrderNoLiquidityRejected","triggered"):
            c,f=self.fixtures(); c[1]["order"]["status"]=status
            with self.subTest(status=status),self.assertRaises(review.ExitHold):self.check(c,f)

    def test_account_views_must_be_flat_before_and_after(self):
        c,f=self.fixtures()
        for kwargs in ({"before":({"assetPositions":[{}]},[],[])},
                       {"after":({"assetPositions":[]},[{"oid":102}],[])},
                       {"after":({"assetPositions":[]},[{"oid":102}],[{"oid":102}])}):
            with self.subTest(kwargs=kwargs),self.assertRaises(review.ExitHold):self.check(c,f,**kwargs)

    def test_exact_attempt_and_time_window(self):
        c,f=self.fixtures()
        for field,value in (("endpoint","https://api.hyperliquid.xyz"),("quantity","0.1"),("expires",True)):
            attempt=copy.deepcopy(self.attempt);attempt["plan"][field]=value
            with self.subTest(field=field),self.assertRaises(review.ExitHold):self.check(c,f,attempt=attempt)
        attempt=copy.deepcopy(self.attempt); attempt["action"]["orders"][2]["r"]=False
        with self.assertRaises(review.ExitHold):self.check(c,f,attempt=attempt)
        with self.assertRaises(review.ExitHold):self.check(c,f,end=self.start+review.WINDOW_MS+1)

    def test_late_manual_cleanup_is_not_automatic_exit(self):
        c,f=self.fixtures("other")
        late=self.start+review.WINDOW_MS+60000
        f[1]["time"]=late
        for child in c:child["order"]["statusTimestamp"]=late
        end=late+1000
        with self.assertRaises(review.ExitHold):self.check(c,f,end=end)
        r=review.reconcile(self.attempt,self.response,c,f,self.flat,self.flat,
                           end_ms=end,cleanup_only=True)
        self.assertEqual(r.result,review.CLEANUP_RESULT)
        self.assertEqual(r.exit_quantity,"0.33")
        self.assertFalse(r.may_trade or r.may_close)
        with self.assertRaises(review.ExitHold):
            review.reconcile(self.attempt,self.response,c,f,self.flat,self.flat,
                             end_ms=self.start+review.CLEANUP_WINDOW_MS+1,cleanup_only=True)

    def test_cleanup_mode_cannot_classify_protective_fill(self):
        for kind in ("tp","sl"):
            c,f=self.fixtures(kind)
            with self.assertRaises(review.ExitHold):
                review.reconcile(self.attempt,self.response,c,f,self.flat,self.flat,
                                 end_ms=self.end,cleanup_only=True)

    def test_cleanup_transport_is_still_bounded_read_only(self):
        c,f=self.fixtures("other")
        end=self.start+review.CLEANUP_WINDOW_MS
        with patch.object(review,"fetch_public_info",side_effect=[*self.flat,*self.flat]), \
             patch.object(review,"fetch_order_status",side_effect=c), \
             patch.object(review,"fetch_fills",return_value=f) as fills:
            r=review.review_once(self.attempt,self.response,now_ms=end+1000,
                                 clock=Mock(side_effect=[0,5]),cleanup_only=True)
            self.assertEqual(r.result,review.CLEANUP_RESULT)
            fills.assert_called_once_with(self.start,end,cleanup_only=True)

    def test_bounded_fixed_public_fills_query(self):
        conn=Mock(); conn.getresponse.return_value.status=200
        c,f=self.fixtures();conn.getresponse.return_value.read.return_value=json.dumps(f).encode()
        with patch.object(review.http.client,"HTTPSConnection",return_value=conn) as create:
            self.assertEqual(review.fetch_fills(self.start,self.end),f)
            self.assertEqual(create.call_args.args,("api.hyperliquid-testnet.xyz",443))
            self.assertEqual(conn.request.call_args.args,("POST","/info"))
            self.assertEqual(json.loads(conn.request.call_args.kwargs["body"]),{
                "type":"userFillsByTime","user":review.TESTNET_ACCOUNT,"startTime":self.start,
                "endTime":self.end,"aggregateByTime":False})
            conn.close.assert_called_once()
            with self.assertRaises(review.ExitHold):review.fetch_fills(self.start,self.start)
            self.assertEqual(conn.request.call_count,1)
            conn.getresponse.return_value.read.return_value=b"x"*(review.MAX_FILL_BYTES+1)
            with self.assertRaises(review.ExitHold):review.fetch_fills(self.start,self.end)

    def test_preserved_records_read_only_and_no_symlink(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)/"prior"; root.mkdir(mode=0o700)
            for name,value in (("attempt.json",self.attempt),("response.json",self.response)):
                p=root/name; p.write_text(json.dumps(value)); p.chmod(0o600)
            with patch.object(review,"PRIOR_TRIAL",root):
                self.assertEqual(review.read_prior_trial(),(self.attempt,self.response))
                (root/"response.json").chmod(0o644)
                with self.assertRaises(review.ExitHold):review.read_prior_trial()
                (root/"response.json").unlink()
                (root/"response.json").symlink_to(root/"attempt.json")
                with self.assertRaises(OSError):review.read_prior_trial()

    def test_resting_ack_requires_exact_historical_oid(self):
        c,f=self.fixtures()
        self.response["response"]["data"]["statuses"][1:] = [{"resting":{"oid":999}},{"resting":{"oid":103}}]
        with self.assertRaises(review.ExitHold):self.check(c,f)

    def test_transport_composition_and_stale_review_hold(self):
        c,f=self.fixtures()
        with patch.object(review,"fetch_public_info",side_effect=[*self.flat,*self.flat]), \
            patch.object(review,"fetch_order_status",side_effect=c) as orders, \
            patch.object(review,"fetch_fills",return_value=f) as fills:
            r=review.review_once(self.attempt,self.response,now_ms=self.end,clock=Mock(side_effect=[0,5]))
            self.assertEqual(r.result,"TAKE_PROFIT_FILL_VERIFIED")
            fills.assert_called_once_with(self.start,self.end)
            self.assertEqual([x.args[0] for x in orders.call_args_list],[x["cloid"] for x in self.bundle.orders[1:]])
        with patch.object(review,"fetch_public_info",side_effect=[*self.flat,*self.flat]), \
            patch.object(review,"fetch_order_status",side_effect=c),patch.object(review,"fetch_fills",return_value=f):
            with self.assertRaises(review.ExitHold):
                review.review_once(self.attempt,self.response,now_ms=self.end,clock=Mock(side_effect=[0,31]))


if __name__=="__main__":
    unittest.main()
