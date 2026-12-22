"""Isolated queue, compatibility, and translation regressions."""
import json
from pathlib import Path
import shutil
import unittest
import test_lib_print as base

lp = base.lp


class Preflight(unittest.TestCase):
    setUp = base.Workflow.setUp
    tearDown = base.Workflow.tearDown
    mkbuild = base.Workflow.mkbuild
    publish = base.Workflow.publish

    def test_queue_withdrawal_prevents_publish(self):
        build = self.mkbuild()
        self.rc.write_text(self.rc.read_text().replace('精读', '暂存'))
        self.assertEqual(lp.queue(self.vault), [])
        with self.assertRaisesRegex(lp.PrintError, '未标记为精读'):
            self.publish(build)
        self.assertFalse((self.vault / lp.MANIFEST).exists())

    def test_named_build_does_not_change_selection(self):
        self.rc.write_text(self.rc.read_text().replace('精读', '暂存'))
        build = lp.build(self.vault, self.rc, self.tmp / 'explicit', allow_unselected=True)
        self.assertEqual(json.loads(Path(build['build']).read_text())['selection'], 'named')
        self.assertEqual(self.publish(build)['result'], 'published')
        self.assertIn('reading_plan: 暂存', self.rc.read_text())
        self.assertEqual(lp.queue(self.vault), [])

    def test_bad_headers_are_isolated(self):
        for name, content in [('Bad', '---\ntype: [\n---\n'), ('Empty', '---\n[]\n---\n'), ('Missing', 'text')]:
            (self.folder / f'RC - {name}.md').write_text(content)
        queue = lp.queue(self.vault)
        self.assertCountEqual([q['state'] for q in queue], ['需处理'] * 3 + ['待制作'])
        self.assertTrue(all(q.get('reason') for q in queue if q['state'] == '需处理'))

    def test_damaged_version_only_blocks_affected_record(self):
        doc = lp.doc_spec(self.vault, self.rc)
        (self.folder / 'RC - Other.md').write_text(self.rc.read_text())
        (self.folder / 'MD - Other.md').write_text(self.md.read_text())
        for record in [None, {}, {'versions': []}, {**doc, 'versions': [{'version': 1, 'pdf_path': '04 Print/a.pdf'}]}]:
            with self.subTest(record=record):
                lp.save_json(self.vault / lp.MANIFEST, {'schema_version': 1, 'documents': {doc['doc_id']:record}})
                self.assertCountEqual([q['state'] for q in lp.queue(self.vault)], ['待制作', '需处理'])

    def test_images_match_import_and_include_folded_originals(self):
        images = self.folder / 'images'
        images.mkdir()
        files = [images / name for name in ['f(1).png', 'b c.png', 'old.png', 'f#1.png']]
        for p in files:
            p.write_bytes(b'fixture')
        self.md.write_text('![](./images/f(1).png)\n\n![](<images/b c.png> "title")\n\n'
                           '<details>\n\n![](images/old.png)\n\n</details>\n\n![](images/f%231.png)\n\n'
                           '`![](images/missing.png)`\n\n~~~\n![](images/none.png)\n~~~\n')
        self.assertCountEqual(lp.image_paths(self.vault, self.md, self.md.read_text()), [p.resolve() for p in files])
        (images / 'bad.png').symlink_to(self.rc)
        for bad in ('images/../x', 'images/bad.png', '../other/x', 'https://example.com/x', 'images/missing.png'):
            with self.subTest(bad=bad), self.assertRaises(lp.PrintError):
                lp.image_paths(self.vault, self.md, f'![]({bad})')

    def test_layout_changes_are_scoped(self):
        assets = self.tmp / 'assets'
        shutil.copytree(lp.ASSETS, assets)
        path = assets / 'figure-layouts.json'
        def digest():
            return lp.template_hash(assets, 'fixture')
        initial = digest()
        config = json.loads(path.read_text())
        config['documents']['other'] = {'width': 42}
        lp.save_json(path, config)
        self.assertEqual(digest(), initial)
        config['documents']['fixture'] = {'width': 42}
        lp.save_json(path, config)
        self.assertNotEqual(digest(), initial)
        own = digest()
        (assets / 'header.tex').write_text('changed')
        self.assertNotEqual(digest(), own)

    def test_old_stamp_only_covers_original_inputs(self):
        doc = lp.doc_spec(self.vault, self.rc)
        fp = lp.fingerprint(self.vault, doc)
        pair = json.loads((lp.HERE / 'render-compat.json').read_text())
        # Model the pinned release even if the test runs after a future upgrade.
        fp.update(engine_hash=pair['current'], template_hash=pair['default'])
        old = dict(template_hash=pair['old_template'], engine_hash=pair['previous'],
                   input_hash=lp.input_hash(doc, fp['source_hashes'], pair['old_template'], pair['previous']))
        self.assertTrue(lp.matches_published(doc, fp, old))
        for changed in [dict(source_hashes={'x': 'changed'}), dict(template_hash='changed'), dict(engine_hash='changed')]:
            self.assertFalse(lp.matches_published(doc, {**fp, **changed}, old))
        self.assertFalse(lp.matches_published({**doc, 'title':'new'}, fp, old))

    def issues(self, text):
        ast = json.loads(lp.run(['pandoc', '-f', 'markdown', '-t', 'json'], text))
        return lp.translation_issues(ast['blocks'])

    def test_empty_marker_short_sentence_and_list(self):
        for text in ['Flow stops.', 'Flow stops.\n\n译文：', '- Flow stops.', '> Flow stops.', '- Flow stops.  \n  译文：']:
            with self.subTest(text=text):
                self.assertEqual(len(self.issues('# Results\n\n' + text)), 1)
        self.assertEqual(self.issues('# Results\n\n- Flow stops.  \n  译文：流动停止。'), [])

    def test_title_authors_and_references_are_not_body(self):
        text = ('# Analysis of gas-solid flow\n\nJohn Smith\n\nExample University\n\n'
                '## Flow characterization\n\nFlow stops.\n\nFig. 2.\n\n## References\n\nAn original paper.\n\n'
                '## Appendix A\n\nMotion resumes.')
        self.assertEqual([x['text'] for x in self.issues(text)], ['Flow stops.', 'Motion resumes.'])
