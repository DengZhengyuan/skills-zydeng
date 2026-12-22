import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
import yaml

spec=importlib.util.spec_from_file_location('profile_validator',Path(__file__).resolve().parents[1]/'scripts/validate_entry.py')
v=importlib.util.module_from_spec(spec)
sys.modules[spec.name]=v
spec.loader.exec_module(v)

class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.src=self.root/'01 Sources'/'paper';self.src.mkdir(parents=True)
        (self.root/'02 Index'/'Doc Types').mkdir(parents=True)
        (self.root/'02 Index'/'Doc Types'/'Doc Types Index.md').write_text('')
        (self.root/'04 Print'/'未打印').mkdir(parents=True)
        (self.root/'04 Print'/'未打印'/'PRINT - Example - v01.pdf').write_bytes(b'test')
        self.rc=self.src/'RC - Example.md'
        self.meta=dict(type='reference_card',doc_type='paper',title='Example',first_author=[],corresponding_authors=[],other_authors=[],year=2026,venue='',ai_topics=[],labels=['user label'],index=['project'],created='2026-11-07',reading_plan='未筛选')
        (self.src/'MD - Example.md').write_text('# Example\n\nSource PDF: [[PDF - Example.pdf]]\n')
        (self.src/'PDF - Example.pdf').write_bytes(b'test')
        self.write()
    def write(self):
        self.rc.write_text('---\n'+yaml.safe_dump(self.meta,allow_unicode=True)+'---\n用户点评保持。\n[[MD - Example]]\n[[PDF - Example.pdf]]\n[[04 Print/未打印/PRINT - Example - v01.pdf|打印版]]\n')
    def profile(self):
        (self.root/'LIBVAULT-PROFILE.json').write_text(json.dumps({'profile':'print-reading-v1'}))
    def test_profile_accepts_new_plan_and_cross_folder_pdf_without_writes(self):
        self.profile();before=self.rc.read_bytes()
        r=v.validate(self.src);self.assertTrue(r.ok,r.errors)
        self.assertEqual(before,self.rc.read_bytes())
    def test_legacy_vault_keeps_legacy_schema(self):
        r=v.validate(self.src);self.assertFalse(r.ok)
        self.meta.pop('reading_plan');self.meta['status']='未读';self.write()
        r=v.validate(self.src);self.assertTrue(r.ok,r.errors)
    def test_profile_rejects_legacy_state_and_invalid_plan(self):
        self.profile();self.meta['status']='已读';self.write()
        self.assertFalse(v.validate(self.src).ok)
        self.meta.pop('status');self.meta['reading_plan']='已打印';self.write()
        self.assertFalse(v.validate(self.src).ok)
    def test_profile_manual_has_collections_and_no_old_state(self):
        self.profile();self.meta=dict(type='reference_card',doc_type='manual',title='Example',target_type='software',target_name='X',vendor='',version='',year=2026,created='2026-11-07',reading_plan='暂存',labels=[],index=[]);self.write()
        r=v.validate(self.src);self.assertTrue(r.ok,r.errors)
    def test_broken_central_pdf_link_is_detected(self):
        self.profile();(self.root/'04 Print'/'未打印'/'PRINT - Example - v01.pdf').unlink()
        self.assertTrue(any('broken RC body' in e for e in v.validate(self.src).errors))

if __name__=='__main__':unittest.main()
