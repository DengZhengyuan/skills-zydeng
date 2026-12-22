import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import ai_log
from test_ai_log import event


class CompactedTests(unittest.TestCase):
    def test_optional_details_and_event_title(self):
        with tempfile.TemporaryDirectory() as directory:
            payload = event(event_title='核对实验参数', details=[])
            result = ai_log.append(directory, payload)
            text = Path(result['log_path']).read_text()
            self.assertIn('｜核对实验参数', text)
            self.assertNotIn('### 补充记录', text)
            self.assertEqual(next(ai_log.record_sources(text))['thread_title'], '复杂科研任务')
            payload = event(2)
            del payload['details']
            self.assertTrue(ai_log.append(directory, payload)['verified'])

    def test_merged_identity_retry_and_project_conflict(self):
        with tempfile.TemporaryDirectory() as directory:
            first = event(checkpoint='start')
            a = ai_log.append(directory, first)
            b = ai_log.append(directory, event())
            path = Path(a['log_path'])
            text = path.read_text()
            matches = list(ai_log.START.finditer(text))
            first_meta, final_meta = [json.loads(m[1]) for m in matches]
            first_end = text.index('<!-- /purple-ai-log: '+a['entry_id']+' -->') + len('<!-- /purple-ai-log: '+a['entry_id']+' -->')
            text = text[:matches[0].start()] + text[first_end:]
            final_meta['source_events'] = [first_meta, dict(final_meta)]
            text = ai_log.START.sub(lambda match: '<!-- purple-ai-log: '+json.dumps(final_meta)+' -->', text)
            path.write_text(text)
            self.assertEqual({m['id'] for m in ai_log.record_sources(text)}, {a['entry_id'], b['entry_id']})
            self.assertEqual(ai_log.append(directory, first)['status'], 'already_recorded')
            self.assertEqual(path.read_text(), text)
            first['source']['project_id'] = 'other'
            self.assertEqual(ai_log.append(directory, first)['status'], 'project_conflict')
            path.write_text(text.replace('<!-- /purple-ai-log:', '<!-- broken:'))
            with self.assertRaises(ValueError):
                ai_log.append(directory, event())

    def test_reject_cross_day_alias(self):
        with tempfile.TemporaryDirectory() as directory:
            result = ai_log.append(directory, event())
            text = Path(result['log_path']).read_text()
            meta = next(ai_log.record_sources(text))
            source = dict(meta, id='previous', event_time='2026-10-06T10:00:00+08:00')
            meta['source_events'] = [source]
            text = ai_log.START.sub(lambda match: '<!-- purple-ai-log: '+json.dumps(meta)+' -->', text)
            with self.assertRaises(ValueError):
                list(ai_log.record_sources(text))
