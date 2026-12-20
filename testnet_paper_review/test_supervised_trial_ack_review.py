"""Offline regression fixtures for the observed Testnet ACK and orderStatus shapes."""
import copy
import json
import unittest
from unittest.mock import Mock, patch

from testnet_paper_review import supervised_sol_testnet_trial as trial
from testnet_paper_review import supervised_trial_ack_review as review


class AckReviewTests(unittest.TestCase):
    def setUp(self):
        self.plan=trial.build_plan(mid="59.8",decimals=2,asset=0,manifest="a"*64,now=100,request_id="b"*32)
        self.bundle=trial._bundle(self.plan)
        self.response={"status":"ok","response":{"type":"order","data":{"statuses":[
            {"filled":{"oid":101,"totalSz":"0.33","avgPx":"59.77","cloid":self.bundle.orders[0]["cloid"]}},
            "waitingForTrigger","waitingForTrigger"]}}}

    def record(self,idx=1,status="open"):
        source=self.bundle.orders[idx]
        return {"status":"order","order":{"status":status,"statusTimestamp":200000,
            "order":{"coin":"SOL","side":"A","oid":101+idx,"cloid":source["cloid"],
            "timestamp":100000,"sz":source["sz"],"origSz":source["sz"],"limitPx":source["limit_px"],
            "triggerPx":source["order_type"]["trigger"]["triggerPx"],"isTrigger":True,
            "reduceOnly":True,"isPositionTpsl":False,"children":[],"tif":None,
            "orderType":"Take Profit Market" if idx==1 else "Stop Market"}}}

    def test_literal_waiting_for_trigger_is_ack_not_live_proof(self):
        ack=review.decode_trial_ack(self.response,self.bundle)
        self.assertEqual(ack.entry_oid,101)
        self.assertEqual(ack.child_ack_oids,(None,None))
        self.assertTrue(ack.full_entry_fill)
        self.assertFalse(ack.live_protection_verified)

    def test_resting_ack_and_hybrid(self):
        for children,expected in (([{"resting":{"oid":102}},{"resting":{"oid":103}}],(102,103)),
                                  (["waitingForTrigger",{"resting":{"oid":103}}],(None,103))):
            self.response["response"]["data"]["statuses"][1:]=children
            ack=review.decode_trial_ack(self.response,self.bundle)
            self.assertEqual(ack.child_ack_oids,expected)
            self.assertFalse(ack.live_protection_verified)

    def test_partial_wrong_or_unbounded_entry_rejected(self):
        for key,value in (("totalSz","0.1"),("avgPx","600"),("avgPx","0"),("cloid","0x"+"0"*32),("oid",True)):
            response=copy.deepcopy(self.response)
            response["response"]["data"]["statuses"][0]["filled"][key]=value
            with self.subTest(key=key),self.assertRaises(review.AckHold):
                review.decode_trial_ack(response,self.bundle)

    def test_invalid_children_or_missing_statuses_rejected(self):
        for children in (["waitingForFill","waitingForTrigger"],["waitingForTrigger",{"error":"rejected"}],
                         [{"resting":{"oid":101}},"waitingForTrigger"],
                         [{"resting":{"oid":102}},{"resting":{"oid":102}}],
                         ["waitingForTrigger"],[{"waitingForTrigger":{}},"waitingForTrigger"]):
            response=copy.deepcopy(self.response)
            response["response"]["data"]["statuses"][1:]=children
            with self.subTest(children=children),self.assertRaises(review.AckHold):
                review.decode_trial_ack(response,self.bundle)

    def test_exact_live_children_resolved_and_cancelled_not_live(self):
        for idx in (1,2):
            self.assertEqual(review.resolve_live_child(self.bundle.orders[idx],None,self.record(idx)),101+idx)
            # Actual historical lookups returned reduceOnlyCanceled after
            # manual close: this is registration evidence, NEVER live proof.
            for status in ("reduceOnlyCanceled","filled","canceled","triggered","rejected"):
                with self.subTest(idx=idx,status=status),self.assertRaises(review.AckHold):
                    review.resolve_live_child(self.bundle.orders[idx],None,self.record(idx,status))

    def test_mismatching_live_child_rejected(self):
        for key,value in (("cloid","0x"+"0"*32),("coin","BTC"),("side","B"),
                          ("reduceOnly",False),("isTrigger",False),("orderType","Stop Market"),
                          ("origSz","0.01"),("sz","0.01"),("limitPx","1"),("triggerPx","1"),("oid",0)):
            record=self.record();record["order"]["order"][key]=value
            with self.subTest(key=key),self.assertRaises(review.AckHold):
                review.resolve_live_child(self.bundle.orders[1],None,record)
        with self.assertRaises(review.AckHold):
            review.resolve_live_child(self.bundle.orders[1],999,self.record())
        with self.assertRaises(review.AckHold):
            review.resolve_live_child(self.bundle.orders[1],None,{"status":"unknownOid"})

    def test_status_query_is_fixed_public_testnet_only(self):
        cloid=self.bundle.orders[1]["cloid"];expected=self.record()
        conn=Mock();conn.getresponse.return_value.status=200
        conn.getresponse.return_value.read.return_value=json.dumps(expected).encode()
        with patch.object(review.http.client,"HTTPSConnection",return_value=conn) as factory:
            self.assertEqual(review.fetch_order_status(cloid),expected)
            self.assertEqual(factory.call_args.args,("api.hyperliquid-testnet.xyz",443))
            self.assertEqual(conn.request.call_args.args,("POST","/info"))
            self.assertEqual(json.loads(conn.request.call_args.kwargs["body"]),
                {"type":"orderStatus","user":review.TESTNET_ACCOUNT,"oid":cloid})
            conn.close.assert_called_once()
            with self.assertRaises(review.AckHold):review.fetch_order_status("invalid")
            self.assertEqual(conn.request.call_count,1)

    def test_error_and_oversized_status_do_not_establish_protection(self):
        conn=Mock();conn.getresponse.return_value.status=500
        with patch.object(review.http.client,"HTTPSConnection",return_value=conn):
            with self.assertRaises(review.AckHold):review.fetch_order_status(self.bundle.orders[1]["cloid"])
            conn.getresponse.return_value.status=200
            conn.getresponse.return_value.read.return_value=b"x"*(review.MAX_BYTES+1)
            with self.assertRaises(review.AckHold):review.fetch_order_status(self.bundle.orders[1]["cloid"])
            self.assertEqual(conn.request.call_count,2)


if __name__=="__main__":
    unittest.main()
