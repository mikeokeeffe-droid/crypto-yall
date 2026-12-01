"""Offline tests for the deliberately inactive monitoring V2 review."""
import ast
from contextlib import redirect_stderr
from dataclasses import FrozenInstanceError
from io import StringIO
from pathlib import Path
import unittest
from unittest.mock import patch

from testnet_paper_review import watchdog_v2_continuity_review as review

class V2ContinuityTests(unittest.TestCase):
    def test_receipt_is_immutable_and_grants_no_authority(self):
        result=review.review_configuration()
        self.assertEqual(result.state_directory,
                         "/home/testadmin/crypto-yall-watchdog-v2-state")
        self.assertTrue(result.legacy_incident_unresolved)
        for field in ("monitoring_authorized","may_trade","may_close",
                      "may_clear_incident","may_send_heartbeat"):
            self.assertIs(getattr(result,field),False)
        with self.assertRaises(FrozenInstanceError):
            result.monitoring_authorized=True

    def test_legacy_and_arbitrary_paths_rejected(self):
        for path in (review.LEGACY_DIRECTORY,Path("/tmp/other"),
                     str(review.STATE_DIRECTORY),None):
            with self.subTest(path=path),self.assertRaises(ValueError):
                review.review_configuration(path)

    def test_cli_always_holds_even_if_flag_changed(self):
        for hold in (True,False):
            with patch.object(review,"REVIEW_HOLD",hold):
                for args in ([],["--offline-review"]):
                    with redirect_stderr(StringIO()) as error:
                        self.assertEqual(review.main(args),2)
                    self.assertIn("legacy incident unresolved",error.getvalue())

    def test_no_operational_import_or_io_surface(self):
        tree=ast.parse(Path(review.__file__).read_text())
        imported=set()
        for node in ast.walk(tree):
            if isinstance(node,ast.Import):
                imported.update(alias.name for alias in node.names)
            elif isinstance(node,ast.ImportFrom):
                imported.add(node.module)
        self.assertEqual(imported,{"argparse","dataclasses","pathlib","sys"})
        calls={node.func.attr for node in ast.walk(tree)
               if isinstance(node,ast.Call) and isinstance(node.func,ast.Attribute)}
        self.assertLessEqual(calls,{"ArgumentParser","add_argument","parse_args"})

    def test_service_is_inert_and_legacy_state_excluded(self):
        path=Path(review.__file__).parent/"deployment/testnet-readonly-watchdog-v2.service"
        lines=[line.strip() for line in path.read_text().splitlines()
               if line.strip() and not line.lstrip().startswith("#")]
        for required in ("RefuseManualStart=yes",
                         "ConditionPathExists=/dev/null/monitoring-release-not-authorized",
                         "ExecStart=/usr/bin/false","ProtectHome=tmpfs",
                         "ProtectSystem=strict","PrivateNetwork=yes","IPAddressDeny=any",
                         "RestrictAddressFamilies=AF_UNIX",
                         "BindReadOnlyPaths=/home/testadmin/crypto-yall-testnet-state",
                         "InaccessiblePaths=/home/testadmin/crypto-yall-testnet-state/testnet-agent.key /proc",
                         "BindPaths="+str(review.STATE_DIRECTORY),
                         "ReadWritePaths="+str(review.STATE_DIRECTORY)):
            self.assertIn(required,lines)
        self.assertEqual([x for x in lines if x.startswith("Exec")],
                         ["ExecStart=/usr/bin/false"])
        for line in lines:
            self.assertNotIn(str(review.LEGACY_DIRECTORY),line)
            self.assertFalse(line.startswith(("[Install]","OnSuccess=","OnFailure=",
                                              "LoadCredential","WantedBy=","Wants=","Requires=")))

if __name__ == "__main__":
    unittest.main()
