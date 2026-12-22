import concurrent.futures
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import ai_log
import history


def event(n=0, **changes):
    result = {'source': {'kind': 'codex', 'host_id': 'local', 'thread_id': 'thread-' + str(n),
                         'turn_id': 'turn-' + str(n), 'thread_title': '复杂科研任务',
                         'project_id': 'research-id', 'project_name': '研究项目'},
              'checkpoint': 'result', 'event_time': '2026-10-07T10:00:00+08:00',
              'overview': '完成模型检查，保留关键工况与待解决问题。',
              'details': [{'heading': '实际工作与结果', 'text': '检查 U、压降与床层参与程度，未将低 Umf 直接视为更好的流化。'},
                          {'heading': '当前停点', 'text': '结果需要结合 FI 和细粉留存进一步判断。'}]}
    result.update(changes)
    return result


class LogTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.root = self.base / 'Purple Sys/05 AI'

    def tearDown(self):
        self.temp.cleanup()

    def logs(self):
        return list(self.root.glob('AI Log *.md'))

    def test_grouping_and_different_projects(self):
        a = ai_log.append(self.root, event(1))
        b = ai_log.append(self.root, event(2))
        c = event(3); c['source']['project_id'] = 'other-id'
        d = ai_log.append(self.root, c)
        self.assertEqual(a['log_path'], b['log_path'])
        self.assertNotEqual(a['log_path'], d['log_path'])
        self.assertEqual(len(self.logs()), 2)

    def test_exactly_once_and_human_edits(self):
        a = ai_log.append(self.root, event())
        p = Path(a['log_path'])
        p.write_text(p.read_text().replace('status: "ongoing"', 'status: "ongoing"\nhuman_property: "保留"') + '\n人工补充：这个结论需要复核。\n')
        content = p.read_text()
        changed = event(overview='不能覆写原来记录')
        b = ai_log.append(self.root, changed)
        self.assertEqual(b['status'], 'already_recorded')
        self.assertEqual(content, p.read_text())
        self.assertEqual(len(ai_log.START.findall(content)), 1)

    def test_project_rename_and_registry_recovery(self):
        a = ai_log.append(self.root, event(1))
        (self.root / '_state/project-registry.json').unlink()
        e = event(2); e['source']['project_name'] = '改名后的研究项目'
        b = ai_log.append(self.root, e)
        self.assertEqual(a['log_path'], b['log_path'])
        self.assertEqual(len(self.logs()), 1)
        self.assertIn('改名后的研究项目', Path(b['log_path']).read_text())

    def test_historical_order_and_annotations(self):
        a = ai_log.append(self.root, event(1))
        p = Path(a['log_path'])
        p.write_text(p.read_text() + '\n人工笔记，保留原位。\n')
        ai_log.append(self.root, event(2, event_time='2026-09-01T12:00:00Z'))
        metas = [json.loads(s) for s in ai_log.START.findall(p.read_text())]
        self.assertEqual(metas[0]['thread_id'], 'thread-2')
        self.assertIn('人工笔记，保留原位。', p.read_text())

    def test_path_resolution_and_unassigned(self):
        catalog = [{'projectId': 'parent', 'label': '论文', 'path': str(self.base)},
                   {'projectId': 'child', 'label': 'Paper3', 'path': str(self.base / 'paper3')},
                   {'projectId': 'g-p-test', 'label': 'ChatGPT 项目'}]
        self.assertEqual(ai_log.resolve_project({'cwd': str(self.base / 'paper3/cases')}, catalog)[1], 'child')
        self.assertEqual(ai_log.resolve_project({'cwd': '/Users/x/.codex/.chatgpt-projects/g-p-test'}, catalog)[2], 'ChatGPT 项目')
        self.assertEqual(ai_log.resolve_project({'cwd': '/elsewhere'}, catalog)[0], 'unassigned:local')
        catalog.append(dict(catalog[1], projectId='ambiguous'))
        self.assertEqual(ai_log.resolve_project({'cwd': str(self.base / 'paper3')}, catalog)[0], 'unassigned:local')

    def test_existing_purple_project_link(self):
        p = self.root.parent / '01 Project/转鼓流动性表征与图像指标.md'
        p.parent.mkdir(parents=True); p.write_text('原项目正文')
        a = ai_log.append(self.root, event(related_projects=['转鼓流动性表征与图像指标']))
        self.assertIn('[[转鼓流动性表征与图像指标]]', Path(a['log_path']).read_text())
        self.assertEqual(p.read_text(), '原项目正文')

    def test_reject_invalid_source_and_incomplete_details(self):
        for field, value in [('kind', 'chatgpt'), ('host_id', 'cloud')]:
            e = event(); e['source'][field] = value
            with self.assertRaises(ValueError): ai_log.append(self.root, e)
        with self.assertRaises(ValueError): ai_log.append(self.root, event(details=None))
        self.assertEqual(self.logs(), [])

    def test_missing_origin_cannot_default_to_local_codex(self):
        for field in ('kind', 'host_id'):
            with self.subTest(field=field):
                payload = event()
                del payload['source'][field]
                with self.assertRaisesRegex(ValueError, 'host_id'):
                    ai_log.append(self.root, payload)
        self.assertFalse(self.root.exists())
        local = event(checkpoint='progress:qa')
        local['source']['kind'] = 'work'
        self.assertTrue(ai_log.append(self.root, local)['verified'])

    def test_project_conflict_does_not_duplicate(self):
        ai_log.append(self.root, event())
        e = event(); e['source']['project_id'] = 'corrected-id'
        result = ai_log.append(self.root, e)
        self.assertEqual(result['status'], 'project_conflict')
        self.assertFalse(result['verified'])
        self.assertEqual(len(self.logs()), 1)

    def test_incomplete_existing_record_preserved(self):
        a = ai_log.append(self.root, event())
        p = Path(a['log_path'])
        p.write_text(p.read_text().replace('<!-- /purple-ai-log:', '<!-- damaged:'))
        before = p.read_bytes()
        with self.assertRaises(ValueError): ai_log.append(self.root, event())
        with self.assertRaises(ValueError): ai_log.append(self.root, event(2))
        self.assertEqual(before, p.read_bytes())

    def test_concurrent_writes_and_retries(self):
        inputs = []
        for i in range(12):
            p = self.base / ('input-' + str(i) + '.json'); p.write_text(json.dumps(event(i))); inputs.append(p)
        def run(path):
            r = subprocess.run([sys.executable, str(SCRIPTS / 'ai_log.py'), '--ai-root', str(self.root), 'append', '--input', str(path)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            return json.loads(r.stdout)
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(run, inputs + inputs[:4]))
        self.assertTrue(all(r['verified'] for r in results))
        self.assertEqual(len(self.logs()), 1)
        self.assertEqual(len(ai_log.START.findall(self.logs()[0].read_text())), 12)

    @unittest.skipIf(os.geteuid() == 0, 'Permission scenario requires a normal user')
    def test_permission_failure_reports_failure(self):
        self.root.mkdir(parents=True); self.root.chmod(0o500)
        p = self.base / 'input.json'; p.write_text(json.dumps(event()))
        try:
            r = subprocess.run([sys.executable, str(SCRIPTS / 'ai_log.py'), '--ai-root', str(self.root), 'append', '--input', str(p)], capture_output=True, text=True)
            self.assertNotEqual(r.returncode, 0)
            self.assertEqual(json.loads(r.stdout)['status'], 'failed')
            self.assertFalse(json.loads(r.stdout)['verified'])
            self.assertEqual(self.logs(), [])
        finally: self.root.chmod(0o700)


def rollout(path, thread_id, messages, **meta):
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = [{'timestamp': '2026-09-16T06:00:00Z', 'type': 'session_meta',
             'payload': dict({'id': thread_id, 'cwd': '/project', 'source': 'vscode', 'thread_source': 'user', 'timestamp': '2026-09-16T06:00:00Z'}, **meta)}]
    rows.extend(messages)
    path.write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows))
    return path.stat().st_size


def message(text, role='assistant', phase='final_answer', timestamp='2026-09-16T07:00:00Z', channel=None):
    return {'timestamp': timestamp, 'type': 'response_item', 'payload': {'type': 'message', 'role': role,
             'phase': phase, 'channel': channel, 'content': [{'type': 'output_text', 'text': text}]}}


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.base = Path(self.temp.name)
        self.home = self.base / 'codex'; self.root = self.base / 'Purple Sys/05 AI'

    def tearDown(self): self.temp.cleanup()

    def test_context_queries_one_id_without_reading_other_sessions(self):
        for n in range(4):
            rollout(self.home / ('sessions/rollout-%s.jsonl' % n), 't' + str(n),
                    [{'type': 'turn_context', 'payload': {'turn_id': 'turn-' + str(n)}}])
        target = self.home / 'sessions/rollout-2.jsonl'
        conn = sqlite3.connect(str(self.home / 'state_5.sqlite'))
        try:
            conn.execute('create table threads (id text, rollout_path text, title text, project_id text)')
            conn.execute('insert into threads values (?, ?, ?, ?)', ('t2', str(target), '当前项目', 'p2'))
            conn.commit()
        finally:
            conn.close()
        with patch.object(history, 'metadata', wraps=history.metadata) as meta, \
                patch.object(Path, 'rglob', side_effect=AssertionError('avoid scanning on a direct match')):
            record = history.context(self.home, 't2')
        meta.assert_called_once_with(target.resolve())
        self.assertEqual((record['thread_title'], record['turn_id'], record['project_id']),
                         ('当前项目', 'turn-2', 'p2'))
        self.assertFalse(self.root.exists())

    def test_context_filename_fallback_checks_identity_and_origin(self):
        target = self.home / 'archived_sessions/2026/rollout-2026-01-01-t2.jsonl'
        rollout(self.home / 'sessions/rollout-unrelated.jsonl', 'another', [])
        rollout(target, 't2', [{'type':'event_msg', 'payload':{'type':'task_started', 'turn_id':'u'}}],
                originator='codex_work_desktop')
        with patch.object(history, 'metadata', wraps=history.metadata) as meta:
            record = history.context(self.home, 't2')
        meta.assert_called_once_with(target.resolve())
        self.assertEqual((record['turn_id'], record['kind'], record['host_id']), ('u', 'work', 'local'))
        for tid, fields in [('other', {}), ('t2', {'source':'subAgent'}), ('t2', {'source':'unknown'})]:
            rollout(target, tid, [], **fields)
            with self.assertRaises(ValueError):
                history.context(self.home, 't2')
        with self.assertRaises(ValueError):
            history.context(self.home, None)

    def test_full_inventory_archive_and_missing_and_subagent(self):
        for n in range(70):
            folder = 'sessions' if n < 35 else 'archived_sessions'
            rollout(self.home / folder / ('rollout-' + str(n) + '.jsonl'), 't' + str(n), [message('公开结果')])
        rollout(self.home / 'sessions/rollout-child.jsonl', 'child', [], source='subAgent')
        db = sqlite3.connect(str(self.home / 'state_5.sqlite'))
        db.execute('create table threads (id text, rollout_path text, title text, source text, archived integer)')
        db.execute('insert into threads values (?, ?, ?, ?, ?)', ('missing', '/missing', '缺失来源', 'vscode', 1)); db.commit(); db.close()
        m = history.inventory(self.root, self.home)
        self.assertEqual(len(m['jobs']), 72)
        self.assertEqual(sum(bool(j['archived']) for j in m['jobs'].values()), 36)
        self.assertEqual(m['jobs']['child']['status'], 'skipped')
        self.assertEqual(m['jobs']['missing']['status'], 'missing')

    def test_pagination_preserves_text_and_filters_private_items(self):
        text = '科研工作：七章报告、48幅原图、Umf与FI不同排序。' * 800
        rows = [{'type': 'event_msg', 'payload': {'type': 'task_started', 'turn_id': 'real-turn'}},
                message('重写报告', role='user'), message(text), message('PRIVATE-ANALYSIS', channel='analysis'),
                {'type': 'response_item', 'payload': {'type': 'reasoning', 'text': 'PRIVATE-REASONING'}},
                {'type': 'response_item', 'payload': {'type': 'function_call', 'arguments': 'DO-NOT-EXECUTE'}},
                {'type': 'event_msg', 'payload': {'type': 'task_complete', 'turn_id': 'real-turn'}}]
        p = self.home / 'sessions/rollout-root.jsonl'; rollout(p, 'root', rows)
        before = p.read_bytes(); history.inventory(self.root, self.home)
        cursor = None; fragments = []; pages = []
        while True:
            page = history.page(self.root, 'root', cursor, max_chars=700)
            pages.append(page)
            fragments.extend(i['text'] for i in page['items'] if i.get('role') == 'assistant')
            cursor = page['next_cursor']
            if cursor is None: break
        self.assertGreater(len(pages), 20)
        self.assertEqual(''.join(fragments), text)
        self.assertNotIn('PRIVATE', json.dumps(pages))
        self.assertNotIn('DO-NOT-EXECUTE', json.dumps(pages))
        self.assertEqual(p.read_bytes(), before)
        self.assertTrue(pages[-1]['read_complete'])

    def test_inherited_history_and_cutoff(self):
        parent = self.home / 'sessions/rollout-parent.jsonl'
        cutoff = rollout(parent, 'parent', [message('旧任务背景')])
        with parent.open('a') as f: f.write(json.dumps(message('派生以后新增，不应继承')) + '\n')
        rollout(self.home / 'sessions/rollout-child.jsonl', 'child', [message('本次重构成果')],
                forked_from_id='parent', history_base={'thread_id': 'parent', 'end_byte_offset': cutoff})
        history.inventory(self.root, self.home)
        page = history.page(self.root, 'child')
        items = [i for i in page['items'] if i.get('text')]
        self.assertEqual([i['text'] for i in items], ['旧任务背景', '本次重构成果'])
        self.assertEqual([i['origin_thread_id'] for i in items], ['parent', 'child'])

    def test_missing_ancestor_fails_visibly(self):
        rollout(self.home / 'sessions/rollout-child.jsonl', 'child', [message('成果')],
                history_base={'thread_id': 'missing', 'end_byte_offset': 10})
        history.inventory(self.root, self.home)
        with self.assertRaises(FileNotFoundError): history.page(self.root, 'child')

    def test_resume_manifest_and_source_changes(self):
        p = self.home / 'archived_sessions/rollout-root.jsonl'; rollout(p, 'root', [message('成果')])
        history.inventory(self.root, self.home); history.page(self.root, 'root')
        m = ai_log.read_json(self.root / '_state/backfill.json'); m['jobs']['root'].update(status='written', entry_ids=['test-entry'])
        ai_log.save_json(self.root / '_state/backfill.json', m)
        self.assertEqual(history.inventory(self.root, self.home)['jobs']['root']['status'], 'written')
        with p.open('a') as f: f.write(json.dumps(message('新进展')) + '\n')
        self.assertEqual(history.inventory(self.root, self.home)['jobs']['root']['status'], 'pending')

    def test_corrupt_source_is_reported(self):
        p = self.home / 'sessions/rollout-root.jsonl'; rollout(p, 'root', [message('成果')])
        with p.open('a') as f: f.write('{invalid json}\n')
        history.inventory(self.root, self.home)
        page = history.page(self.root, 'root')
        self.assertTrue(page['warnings'])
        m = ai_log.read_json(self.root / '_state/backfill.json')
        self.assertTrue(m['jobs']['root']['warnings'])

    def test_external_read_proof_and_success_receipt(self):
        rollout(self.home / 'sessions/rollout-root.jsonl', 'root', [message('成果')])
        history.inventory(self.root, self.home)
        proof = self.base / 'proof.json'
        proof.write_text(json.dumps([{'thread_id': 'root', 'cursor': None, 'next_cursor': 'page2', 'has_more': True},
                                     {'thread_id': 'root', 'cursor': 'page2', 'next_cursor': None, 'has_more': False}]))
        command = [sys.executable, str(SCRIPTS / 'history.py'), '--ai-root', str(self.root)]
        r = subprocess.run(command + ['read-proof', '--thread', 'root', '--input', str(proof)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout)
        r = subprocess.run(command + ['mark', '--thread', 'root', '--status', 'written', '--entry-id', 'nonexistent'], capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        record = event(); record['source']['thread_id'] = 'root'
        entry = ai_log.append(self.root, record)
        r = subprocess.run(command + ['mark', '--thread', 'root', '--status', 'written', '--entry-id', entry['entry_id']], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertEqual(ai_log.read_json(self.root / '_state/backfill.json')['jobs']['root']['status'], 'written')

    def test_external_read_proof_rejects_page_gaps(self):
        rollout(self.home / 'sessions/rollout-root.jsonl', 'root', [message('成果')])
        history.inventory(self.root, self.home)
        proof = self.base / 'proof.json'
        proof.write_text(json.dumps([{'thread_id': 'root', 'cursor': None, 'next_cursor': 'page2', 'has_more': True},
                                     {'thread_id': 'root', 'cursor': 'wrong-page', 'next_cursor': None, 'has_more': False}]))
        r = subprocess.run([sys.executable, str(SCRIPTS / 'history.py'), '--ai-root', str(self.root), 'read-proof', '--thread', 'root', '--input', str(proof)], capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(ai_log.read_json(self.root / '_state/backfill.json')['jobs']['root'].get('read_complete', False))

    def test_success_receipt_cannot_belong_to_another_thread(self):
        rollout(self.home / 'sessions/rollout-root.jsonl', 'root', [message('成果')])
        history.inventory(self.root, self.home); history.page(self.root, 'root')
        entry = ai_log.append(self.root, event())
        r = subprocess.run([sys.executable, str(SCRIPTS / 'history.py'), '--ai-root', str(self.root),
             'mark', '--thread', 'root', '--status', 'written', '--entry-id', entry['entry_id']], capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(ai_log.read_json(self.root / '_state/backfill.json')['jobs']['root']['status'], 'pending')

    def test_skip_requires_complete_reading(self):
        rollout(self.home / 'sessions/rollout-root.jsonl', 'root', [message('成果')])
        history.inventory(self.root, self.home)
        command=[sys.executable,str(SCRIPTS/'history.py'),'--ai-root',str(self.root),'mark','--thread','root','--status','skipped','--note','无实质工作']
        r=subprocess.run(command,capture_output=True,text=True)
        self.assertNotEqual(r.returncode,0)
        history.page(self.root,'root')
        r=subprocess.run(command,capture_output=True,text=True)
        self.assertEqual(r.returncode,0,r.stdout)


if __name__ == '__main__': unittest.main()
