"""Offline validation tests; synthetic identities, no actual approval or credentials."""
from copy import deepcopy
import unittest
from testnet_paper_review import watchdog_v2_commissioning_review as review

class CommissioningReviewTests(unittest.TestCase):
    def setUp(self):
        self.expected=dict(reviewed_commit="a"*40,manifest_sha256="b"*64,
                           legacy_backup_sha256="c"*64,legacy_destination_sha256="d"*64,
                           v2_destination_sha256="e"*64,now=1000)
        self.record={k:v for k,v in self.expected.items() if k!="now"}
        self.record.update(scope=review.SCOPE,operator_reference="synthetic-review",
                           issued_at=900,expires_at=1200,
                           evidence={k:"synthetic-"+k for k in review.REQUIRED_EVIDENCE},
                           authority={k:False for k in review.FORBIDDEN_AUTHORITY})

    def test_valid_record_never_authenticates_or_authorizes(self):
        result=review.validate_record(self.record,**self.expected)
        self.assertTrue(result.structurally_valid)
        self.assertTrue(result.legacy_incident_unresolved)
        for field in ("authenticated","may_monitor","may_send_heartbeat","may_trade","may_close"):
            self.assertIs(getattr(result,field),False)

    def test_scope_and_exact_schema(self):
        for key,value in (("scope","MAINNET"),("extra",True)):
            record=dict(self.record,**{key:value})
            with self.subTest(key=key),self.assertRaises(review.CommissioningHold):
                review.validate_record(record,**self.expected)
        record=dict(self.record)
        del record["operator_reference"]
        with self.assertRaises(review.CommissioningHold):
            review.validate_record(record,**self.expected)

    def test_every_identity_must_match_expected(self):
        for field in self.expected:
            if field=="now":
                continue
            record=dict(self.record,**{field:"f"*len(self.expected[field])})
            with self.subTest(field=field),self.assertRaises(review.CommissioningHold):
                review.validate_record(record,**self.expected)

    def test_invalid_fingerprints_and_same_destination(self):
        for value in ("Z"*64,"a"*63,None):
            record=dict(self.record,manifest_sha256=value)
            with self.assertRaises(review.CommissioningHold):
                review.validate_record(record,**self.expected)
        same=self.expected["legacy_destination_sha256"]
        with self.assertRaises(review.CommissioningHold):
            review.validate_record(dict(self.record,v2_destination_sha256=same),
                                   **dict(self.expected,v2_destination_sha256=same))

    def test_expired_future_overlong_and_invalid_window(self):
        for issued,expires in ((900,1000),(1001,1200),(0,1001),(True,1200),(900,"1200"),(900,900)):
            with self.subTest(issued=issued,expires=expires),self.assertRaises(review.CommissioningHold):
                review.validate_record(dict(self.record,issued_at=issued,expires_at=expires),
                                       **self.expected)

    def test_missing_or_invalid_evidence_reference(self):
        for field in review.REQUIRED_EVIDENCE:
            record=deepcopy(self.record)
            del record["evidence"][field]
            with self.subTest(field=field),self.assertRaises(review.CommissioningHold):
                review.validate_record(record,**self.expected)
        for value in (""," ","bad\nreference",None):
            record=deepcopy(self.record)
            record["evidence"]["independent_review"]=value
            with self.assertRaises(review.CommissioningHold):
                review.validate_record(record,**self.expected)

    def test_forbidden_authority_and_ambiguous_values(self):
        for field in review.FORBIDDEN_AUTHORITY:
            for value in (True,0,None):
                record=deepcopy(self.record)
                record["authority"][field]=value
                with self.subTest(field=field,value=value),self.assertRaises(review.CommissioningHold):
                    review.validate_record(record,**self.expected)
        record=deepcopy(self.record)
        record["authority"]["monitoring"]=True
        with self.assertRaises(review.CommissioningHold):
            review.validate_record(record,**self.expected)

if __name__=="__main__":
    unittest.main()
