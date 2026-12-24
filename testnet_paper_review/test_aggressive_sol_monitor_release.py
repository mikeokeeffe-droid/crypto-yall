"""Offline release bootstrap checks; no credentials, network or live units."""
import hashlib
import os
from pathlib import Path
import tempfile
import stat
import struct
from types import SimpleNamespace
from unittest.mock import patch
import unittest

from testnet_paper_review.deployment import aggressive_sol_monitor_bootstrap as b


class ReleaseTests(unittest.TestCase):
    def tree(self,tmp):
        root=Path(tmp);(root/"testnet_paper_review").mkdir()
        (root/"testnet_paper_review"/"example.py").write_text("pass\n")
        (root/"signal_utils.py").write_text("a=1\n")
        return root

    def test_exact_manifest_and_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=self.tree(tmp)
            rows=[]
            for rel in ("signal_utils.py","testnet_paper_review/example.py"):
                rows.append(hashlib.sha256((root/rel).read_bytes()).hexdigest()+"  ./"+rel+"\n")
            self.assertEqual(b.measure(root,owner=os.getuid()),hashlib.sha256("".join(rows).encode()).hexdigest())
            before=b.measure(root,owner=os.getuid())
            (root/"signal_utils.py").write_text("a=2\n")
            self.assertNotEqual(before,b.measure(root,owner=os.getuid()))

    def test_manifest_rejects_writable_or_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=self.tree(tmp);p=root/"signal_utils.py"
            p.chmod(0o666)
            with self.assertRaises(ValueError):b.measure(root,owner=os.getuid())
            p.unlink();p.symlink_to(root/"testnet_paper_review"/"example.py")
            with self.assertRaises(ValueError):b.measure(root,owner=os.getuid())

    def test_exact_systemd_acl(self):
        uid=1000
        s=SimpleNamespace(st_mode=stat.S_IFREG|0o440,st_uid=0,st_gid=0,st_nlink=1,st_size=584)
        acl=[(1,4,0xffffffff),(2,4,uid),(4,0,0xffffffff),(16,4,0xffffffff),(32,0,0xffffffff)]
        raw=struct.pack("<I",2)+b"".join(struct.pack("<HHI",*entry) for entry in acl)
        with patch.object(b.os,"fstatvfs",return_value=SimpleNamespace(f_flag=os.ST_RDONLY)),patch.object(b.os,"getxattr",return_value=raw):
            b._credential_access(3,s,uid)
        for edited in ([*acl[:2],(4,4,0xffffffff),*acl[3:]],
                       [acl[0],(2,4,1001),*acl[2:]],
                       [*acl,(2,4,1001)]):
            invalid=struct.pack("<I",2)+b"".join(struct.pack("<HHI",*entry) for entry in edited)
            with patch.object(b.os,"fstatvfs",return_value=SimpleNamespace(f_flag=os.ST_RDONLY)),patch.object(b.os,"getxattr",return_value=invalid):
                with self.assertRaises(ValueError):b._credential_access(3,s,uid)

    def test_readonly_mount_required(self):
        s=SimpleNamespace(st_mode=stat.S_IFREG|0o400,st_uid=1000,st_gid=1000,st_nlink=1,st_size=584)
        with patch.object(b.os,"fstatvfs",return_value=SimpleNamespace(f_flag=0)):
            with self.assertRaises(ValueError):b._credential_access(3,s,1000)
        with patch.object(b.os,"fstatvfs",return_value=SimpleNamespace(f_flag=os.ST_RDONLY)):
            b._credential_access(3,s,1000)

    def test_assignment_requires_distinct_bound_check_and_state(self):
        url="https://hc-ping.com/11111111-2222-3333-4444-555555555555"
        ids={"journal_identity":[1,2],"monitor_identity":[1,3],"database_identity":[1,4]}
        a={"scope":b.SCOPE,"monitor_only":True,"manifest_sha256":"a"*64,"release_commit":"d"*40,
           "legacy_sha256":"b"*64,"v2_sha256":"c"*64,"daily_sha256":"e"*64,"handoff_sha256":"f"*64,"check_sha256":hashlib.sha256(url.encode()).hexdigest(),**ids}
        b.validate_assignment(a,url,manifest="a"*64,identities=ids)
        b.validate_assignment(a|{"recovery_sha256":"9"*64},url,manifest="a"*64,identities=ids)
        with self.assertRaises(ValueError):
            b.validate_assignment(a|{"recovery_sha256":"unapproved"},url,manifest="a"*64,identities=ids)
        for changes in ({"monitor_only":False},{"legacy_sha256":a["check_sha256"]},{"daily_sha256":a["check_sha256"]},
                        {"journal_identity":[1,9]},{"manifest_sha256":"f"*64},{"release_commit":"wrong"}):
            with self.assertRaises(ValueError):
                b.validate_assignment(a|changes,url,manifest="a"*64,identities=ids)

if __name__=="__main__":unittest.main()
