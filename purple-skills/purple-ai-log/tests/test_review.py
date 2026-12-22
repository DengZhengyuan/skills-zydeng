import sys
from pathlib import Path
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ai_log as log
import review


class ReviewTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.projects = [dict(projectId='g-p-a', projectKind='chatgpt', label='研究'),
                         dict(projectId='local-b', projectKind='local', label='研究'),
                         dict(projectId='g-p-c', projectKind='chatgpt', label='家庭与个人')]
        log.save_json(self.root / '_state/projects.json', self.projects)
        self.time = '2026-01-02T16:00:00Z'
        self.event = dict(source=dict(kind='chatgpt', host_id=None, thread_id='a', turn_id='t1',
                                      thread_title='论文讨论', is_work=False, project_id='g-p-a',
                                      completed_at=self.time, reviewed=True),
                          checkpoint='result', event_time=self.time, overview='讨论机理，实验待验证。')
        self.t = dict(kind='chatgpt', id='a', isWork=False, projectId='g-p-a',
                      createdAt='2026-01-01', updatedAt=self.time)
        self.scan = dict(start='2026-01-03', end='2026-01-04', projects=self.projects,
                         complete_sources=list(review.SOURCES), threads=[self.t])

    def test_chat_without_work_flag_and_boundaries(self):
        result = log.append(self.root, self.event)
        s = Path(result['log_path']).read_text()
        self.assertIn('2026-01-03 00:00:00', s)
        self.assertIn('https://chatgpt.com/c/a', s)
        self.assertIn('来源：ChatGPT', s)
        self.assertNotIn('codex://', s)
        self.assertEqual('already_recorded', log.append(self.root, self.event)['status'])
        self.assertIn(result['entry_id'], review.review(self.root, self.scan)['candidates']['a'])

    def test_multiple_distinct_pushes_in_one_turn(self):
        self.event['checkpoint'] = 'progress:message_m1'
        self.assertEqual('written', log.append(self.root, self.event)['status'])
        self.assertEqual('already_recorded', log.append(self.root, self.event)['status'])
        self.event['checkpoint'] = 'progress:message_m2'
        self.assertEqual('written', log.append(self.root, self.event)['status'])
        self.event['checkpoint'] = 'progress:incomplete'
        with self.assertRaises(ValueError):
            log.append(self.root, self.event)

    def test_new_turn_in_existing_thread(self):
        log.append(self.root, self.event)
        self.event['source'].update(turn_id='t2', is_work=True)
        self.assertEqual('written', log.append(self.root, self.event)['status'])
        self.assertEqual(2, len(review.review(self.root, self.scan)['candidates']['a']))

    def test_unassigned_and_same_name(self):
        local = dict(self.event, source=dict(kind='codex', host_id='local', thread_id='b',
                     turn_id='t1', thread_title='研究', project_id='local-b'))
        a = log.append(self.root, local)
        b = log.append(self.root, self.event)
        self.assertNotEqual(a['log_path'], b['log_path'])
        self.event['source'].update(project_id=None, turn_id='t2')
        self.assertEqual('无项目 ChatGPT 工作', log.append(self.root, self.event)['source_project_name'])

    def test_reject_unverified_or_private_chat(self):
        for changes in (dict(host_id='local'), dict(reviewed=False), dict(completed_at='2025-01-01'),
                        dict(thread_id='../a'), dict(thread_url='https://chatgpt.com/c/other'),
                        dict(project_id='g-p-c'), dict(project_id='g-p-unknown'), dict(project_id='local-b')):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                log.append(self.root, dict(self.event, source=dict(self.event['source'], **changes)))
        self.assertFalse(list(self.root.glob('*.md')))

    def test_exclusions_and_read_only(self):
        self.scan['threads'] = [dict(self.t, id='b', projectId='g-p-c'),
                                dict(self.t, id='c', kind='codex', hostId='local',
                                     cwd=str(log.DEFAULT_ROOT.parent / 'nested')),
                                dict(self.t, id='d', exclude=True)]
        before = list(self.root.rglob('*'))
        self.assertEqual({}, review.review(self.root, self.scan)['candidates'])
        self.assertEqual(before, list(self.root.rglob('*')))

    def test_gaps_never_look_complete(self):
        self.scan['complete_sources'].remove('chatgpt_archived')
        check = review.review(self.root, self.scan, True)
        self.assertEqual('partial', check['status'])
        self.assertEqual(['a'], check['retry'])
        self.assertEqual(['chatgpt_archived'], check['missing_sources'])

    def test_receipt_must_match_thread_and_window(self):
        self.t.update(outcome='written', entry_ids=['incorrect'])
        with self.assertRaises(ValueError):
            review.review(self.root, self.scan, True)
        self.t.update(entry_ids=[log.append(self.root, self.event)['entry_id']])
        self.assertEqual('reviewed', review.review(self.root, self.scan, True)['status'])
        self.t.update(id='other')
        with self.assertRaises(ValueError):
            review.review(self.root, self.scan, True)
        self.t.update(id='a', updatedAt='2026-01-03T01:00:00+08:00')
        self.scan['start'] = '2026-01-03T00:00:01+08:00'
        with self.assertRaises(ValueError):
            review.review(self.root, self.scan, True)
