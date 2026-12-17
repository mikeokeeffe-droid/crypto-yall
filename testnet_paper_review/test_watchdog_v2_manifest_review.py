"""Offline filesystem fixtures; never modify the installed deployment."""
import hashlib
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from testnet_paper_review import watchdog_v2_manifest_review as manifest

class ManifestReviewTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.package=self.root/"testnet_paper_review"
        self.package.mkdir(mode=0o755)
        self.a=self.package/"A.py"
        self.b=self.package/"b.py"
        self.a.write_bytes(b"first\n")
        self.b.write_bytes(b"second\n")
        self.a.chmod(0o644)
        self.b.chmod(0o644)

    def measure(self):
        return manifest._measure(self.root,owner=os.getuid())

    def test_canonical_sorted_sha256_manifest(self):
        rows=b"".join(hashlib.sha256(p.read_bytes()).hexdigest().encode()
                      +b"  "+p.relative_to(self.root).as_posix().encode()+b"\n"
                      for p in (self.a,self.b))
        self.assertEqual(self.measure(),hashlib.sha256(rows).hexdigest())

    def test_changed_added_removed_files_change_digest(self):
        initial=self.measure()
        self.a.write_bytes(b"tampered\n")
        self.assertNotEqual(self.measure(),initial)
        self.a.write_bytes(b"first\n")
        extra=self.package/"extra.py"
        extra.write_bytes(b"extra")
        extra.chmod(0o644)
        self.assertNotEqual(self.measure(),initial)
        extra.unlink()
        self.b.unlink()
        self.assertNotEqual(self.measure(),initial)

    def test_unmeasured_import_root_entries_rejected(self):
        (self.root/"socket.py").write_text("unexpected")
        with self.assertRaises(manifest.ManifestHold):
            self.measure()

    def test_writable_file_or_directory_rejected(self):
        for path,mode in ((self.a,0o666),(self.package,0o777),(self.root,0o770)):
            previous=path.stat().st_mode & 0o777
            path.chmod(mode)
            try:
                with self.assertRaises(manifest.ManifestHold):
                    self.measure()
            finally:
                path.chmod(previous)

    def test_wrong_owner_rejected(self):
        with self.assertRaises(manifest.ManifestHold):
            manifest._measure(self.root,owner=os.getuid()+1)

    def test_symlinks_and_hardlinks_rejected(self):
        link=self.package/"link.py"
        link.symlink_to(self.a)
        with self.assertRaises(manifest.ManifestHold):
            self.measure()
        link.unlink()
        os.link(self.a,link)
        with self.assertRaises(manifest.ManifestHold):
            self.measure()
        link.unlink()
        link.symlink_to(self.root,target_is_directory=True)
        with self.assertRaises(manifest.ManifestHold):
            self.measure()

    def test_unsupported_filename_and_special_file_rejected(self):
        path=self.package/"bad name.py"
        path.touch()
        with self.assertRaises(manifest.ManifestHold):
            self.measure()
        path.unlink()
        os.mkfifo(path.with_name("fifo"))
        with self.assertRaises(manifest.ManifestHold):
            self.measure()

    def test_bounds_and_empty_deployment_rejected(self):
        for field,value in (("MAX_FILES",1),("MAX_BYTES",1)):
            with patch.object(manifest,field,value),self.assertRaises(manifest.ManifestHold):
                self.measure()
        self.a.unlink()
        self.b.unlink()
        with self.assertRaises(manifest.ManifestHold):
            self.measure()

if __name__=="__main__":
    unittest.main()
