import errno
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
import evidence
from evidence import snapshot, check, validate, safe_path

class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name).resolve(); (self.root/'src').mkdir()
        self.file=self.root/'src/a.py'; self.file.write_text('x = 1\n    y = 2\n')
        self.manifest=snapshot(self.root,['src'])
        self.item={'id':'R1','file':'src/a.py','line':2,'snippet':'y = 2','severity':'high','claim':'example','evidence':'example scenario','evidence_level':'E1','artifacts':[]}
    def result(self,items):
        return {'snapshot_id':self.manifest['snapshot_id'],'verdict':'request_changes','findings':items,'limitations':[]}
    def test_valid(self): self.assertTrue(validate(self.root,self.manifest,self.result([self.item]))['ok'])
    def test_wrong_line(self): self.item['line']=1; self.assertFalse(validate(self.root,self.manifest,self.result([self.item]))['ok'])
    def test_substring(self): self.item['snippet']='y ='; self.assertFalse(validate(self.root,self.manifest,self.result([self.item]))['ok'])
    def test_traversal(self): self.item['file']='../a.py'; self.assertFalse(validate(self.root,self.manifest,self.result([self.item]))['ok'])
    def test_changed_source(self):
        self.file.write_text('new'); self.assertRaises(ValueError,check,self.root,self.manifest)
    def test_added_file(self):
        (self.root/'src/b.py').write_text('new'); self.assertRaises(ValueError,check,self.root,self.manifest)
    def test_deleted_file(self):
        self.file.unlink(); self.assertRaises(ValueError,check,self.root,self.manifest)
    def test_symlink(self):
        try:
            (self.root/'link').symlink_to(self.file)
        except OSError as exc:
            if getattr(exc, 'winerror', None) != 1314 and exc.errno not in (errno.EPERM, errno.ENOSYS):
                raise  # only a missing symlink privilege/capability is a skip; other errors fail
            self.skipTest(f'symlink creation not permitted here: {exc}')
        self.assertRaises(ValueError,safe_path,self.root,'link')
    def test_excluded_dirs_any_case(self):
        for name in ('.GIT/config', 'src/Node_Modules/x.js', '.ENV.local'):
            self.assertRaises(ValueError,safe_path,self.root,name)
    def test_symlink_rejected_without_privilege(self):
        real = Path.is_symlink
        with mock.patch.object(Path, 'is_symlink', lambda p: p.name == 'a.py' or real(p)):
            self.assertRaises(ValueError,safe_path,self.root,'src/a.py')
    @unittest.skipUnless(sys.platform == 'win32', 'junctions are Windows-only')
    def test_junction_into_excluded_dir_rejected(self):
        (self.root/'.git').mkdir(); (self.root/'.git/config').write_text('x')
        alias = self.root/'src/alias'
        r = subprocess.run(['cmd','/c','mklink','/J',str(alias),str(self.root/'.git')],capture_output=True)
        if r.returncode: self.skipTest('junction creation failed')
        self.addCleanup(os.rmdir, alias)
        self.assertRaises(ValueError,safe_path,self.root,'src/alias/config')
        self.assertRaises(ValueError,snapshot,self.root,['src'])
    def test_junction_detected_by_reparse_tag(self):
        real = os.lstat
        class Fake:
            def __init__(self, st): self.st = st; self.st_reparse_tag = evidence.IO_REPARSE_TAG_MOUNT_POINT
            def __getattr__(self, n): return getattr(self.st, n)
        with mock.patch.object(evidence.os, 'lstat', lambda p, *a, **k: Fake(real(p)) if Path(p).name == 'src' else real(p)):
            self.assertRaises(ValueError,safe_path,self.root,'src/a.py')
    def test_duplicate_id(self): self.assertFalse(validate(self.root,self.manifest,self.result([self.item,self.item]))['ok'])
    def test_high_evidence_needs_refs(self): self.item['evidence_level']='E5'; self.assertFalse(validate(self.root,self.manifest,self.result([self.item]))['ok'])
    def test_approve_not_with_findings(self):
        d=self.result([self.item]); d['verdict']='approve'; self.assertRaises(ValueError,validate,self.root,self.manifest,d)
    def test_wrong_snapshot(self):
        d=self.result([self.item]); d['snapshot_id']='bad'; self.assertRaises(ValueError,validate,self.root,self.manifest,d)
    def test_invalid_type(self): self.item['line']=True; self.assertFalse(validate(self.root,self.manifest,self.result([self.item]))['ok'])
    def test_secrets_excluded(self): self.assertRaises(ValueError,safe_path,self.root,'.env.local')
    def test_inconclusive(self):
        d={'snapshot_id':self.manifest['snapshot_id'],'verdict':'inconclusive','findings':[],'limitations':['No runtime']}; self.assertTrue(validate(self.root,self.manifest,d)['ok'])

if __name__=='__main__': unittest.main()
