"""Offline heartbeat transport checks; all URLs synthetic and HTTPS mocked."""
import hashlib
import unittest
from unittest.mock import patch
from testnet_paper_review import watchdog_v2_heartbeat_review as hb

V2="https://hc-ping.com/11111111-1111-1111-1111-111111111111"
OLD_URL="https://hc-ping.com/22222222-2222-2222-2222-222222222222"
OLD=hashlib.sha256(OLD_URL.encode("ascii")).hexdigest()

class HeartbeatReviewTests(unittest.TestCase):
    def test_hold_blocks_transport(self):
        with patch.object(hb.http.client,"HTTPSConnection") as connect:
            with self.assertRaises(hb.HeartbeatHold):
                hb._candidate_send(V2,OLD)
            connect.assert_not_called()

    def test_cli_always_inert(self):
        with patch.object(hb,"HEARTBEAT_HOLD",False),patch.object(hb,"_candidate_send") as send:
            self.assertEqual(hb.main(),2)
            send.assert_not_called()

    def test_invalid_and_legacy_destinations_rejected(self):
        with patch.object(hb,"HEARTBEAT_HOLD",False),patch.object(hb.http.client,"HTTPSConnection") as connect:
            for v2,old in ((OLD_URL,OLD),(V2,None),(V2,OLD_URL),(V2,"0"*63),(V2,"z"*64),(V2+"/fail",OLD),(V2+"?a=1",OLD),
                           (V2.replace("hc-ping.com","example.com"),OLD),(V2+"\n",OLD)):
                with self.subTest(v2=v2),self.assertRaises(hb.HeartbeatHold):
                    hb._candidate_send(v2,old)
            connect.assert_not_called()

    def test_mocked_send_fixed_destination_and_close(self):
        with patch.object(hb,"HEARTBEAT_HOLD",False),patch.object(hb.http.client,"HTTPSConnection") as connect:
            conn=connect.return_value
            conn.getresponse.return_value.status=200
            hb._candidate_send(V2,OLD)
            connect.assert_called_once_with("hc-ping.com",timeout=10)
            conn.request.assert_called_once_with("POST",V2.removeprefix("https://hc-ping.com"),
                body="V2 monitoring only; legacy incident unresolved")
            conn.close.assert_called_once_with()

    def test_errors_never_retry_or_disclose_private_url(self):
        with patch.object(hb,"HEARTBEAT_HOLD",False),patch.object(hb.http.client,"HTTPSConnection") as connect:
            conn=connect.return_value
            conn.request.side_effect=RuntimeError(V2)
            with self.assertRaises(hb.HeartbeatHold) as error:
                hb._candidate_send(V2,OLD)
            self.assertNotIn(V2,str(error.exception))
            conn.request.assert_called_once()
            conn.close.assert_called_once()

    def test_redirect_is_not_success(self):
        with patch.object(hb,"HEARTBEAT_HOLD",False),patch.object(hb.http.client,"HTTPSConnection") as connect:
            conn=connect.return_value
            conn.getresponse.return_value.status=302
            with self.assertRaises(hb.HeartbeatHold):
                hb._candidate_send(V2,OLD)
            conn.request.assert_called_once()
            conn.close.assert_called_once()

if __name__=="__main__":
    unittest.main()
