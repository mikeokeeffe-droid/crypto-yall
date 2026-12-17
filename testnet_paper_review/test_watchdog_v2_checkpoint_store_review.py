"""Offline checkpoint store tests using private disposable files only."""
from dataclasses import asdict, replace
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from testnet_paper_review import watchdog_v2_checkpoint_store_review as store
from testnet_paper_review.watchdog_v2_checkpoint_review import Checkpoint

class StoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, self.fd)
        self.state = self.root / store.STATE
        self.lock = self.root / store.LOCK
        self.ready = Checkpoint("a"*64, 0, "READY", "b"*64)
        self.pending = replace(self.ready, phase="PENDING")
        self.next = replace(self.ready, sequence=1, ledger_sha256="c"*64)
        self.state.write_text(json.dumps(asdict(self.ready)))
        self.lock.touch()
        self.state.chmod(0o600)
        self.lock.chmod(0o600)

    def open(self):
        return store._lock_directory(self.fd, os.getuid())

    def test_durable_transitions_and_reload(self):
        with self.open() as s:
            s.advance(self.ready, self.pending)
        with self.open() as s:
            self.assertEqual(s.load(), self.pending)
            s.advance(self.pending, self.next)
        with self.open() as s:
            self.assertEqual(s.load(), self.next)
        self.assertEqual(self.state.stat().st_mode & 0o777, 0o600)

    def test_competing_lock_is_rejected(self):
        with self.open():
            with self.assertRaises(store.StoreHold):
                with self.open():
                    pass

    def test_missing_state_never_created(self):
        self.state.unlink()
        with self.assertRaises(store.StoreHold):
            with self.open():
                pass
        self.assertFalse(self.state.exists())

    def test_missing_lock_never_created(self):
        self.lock.unlink()
        with self.assertRaises(store.StoreHold):
            with self.open():
                pass
        self.assertFalse(self.lock.exists())

    def test_wrong_mode_and_links_rejected(self):
        self.state.chmod(0o644)
        with self.assertRaises(store.StoreHold):
            with self.open():
                pass
        self.state.chmod(0o600)
        other = self.root / "alias"
        os.link(self.state, other)
        with self.assertRaises(store.StoreHold):
            with self.open():
                pass
        self.state.unlink()
        self.state.symlink_to(other)
        with self.assertRaises(store.StoreHold):
            with self.open():
                pass

    def test_stale_reset_or_foreign_transition_rejected(self):
        with self.open() as s:
            s.advance(self.ready, self.pending)
            for before, after in (
                (self.ready, self.pending), (self.pending, self.ready),
                (self.pending, replace(self.next, binding_id="d"*64)),
                (self.pending, replace(self.next, sequence=2)),
            ):
                with self.assertRaises(store.StoreHold):
                    s.advance(before, after)
            self.assertEqual(s.load(), self.pending)

    def test_duplicate_json_fields_rejected(self):
        self.state.write_text(json.dumps(asdict(self.ready))[:-1] +
                              ', "sequence": 0}')
        with self.assertRaises(store.StoreHold):
            with self.open():
                pass

    def test_fsync_failure_poisons_session(self):
        with self.open() as s:
            with patch.object(store.os, "fsync", side_effect=OSError):
                with self.assertRaises(store.StoreHold):
                    s.advance(self.ready, self.pending)
            with self.assertRaises(store.StoreHold):
                s.load()
        with self.open() as s:
            self.assertEqual(s.load(), self.ready)

    def test_session_closed_and_root_entry_held(self):
        with self.open() as s:
            pass
        with self.assertRaises(store.StoreHold):
            s.load()
        with self.assertRaises(store.StoreHold):
            with store._root_store():
                pass
        self.assertEqual(store.main(), 2)

if __name__ == "__main__":
    unittest.main()
