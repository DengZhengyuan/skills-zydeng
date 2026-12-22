#!/usr/bin/env python3
"""Read local Codex history without resuming chats or running historical commands."""
import argparse
import base64
from contextlib import closing
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import re
from ai_log import DEFAULT_ROOT, locked, now, read_json, save_json

HOME = Path('/Users/zydeng/.codex')
META_KEYS = ('id', 'session_id', 'timestamp', 'cwd', 'source', 'thread_source', 'originator',
             'forked_from_id', 'history_mode', 'history_base')
ROOT_SOURCES = ('cli', 'vscode', 'exec', 'appServer', 'unknown')


def metadata(path):
    with path.open('r', encoding='utf-8') as f:
        for _ in range(30):
            line = f.readline()
            if not line:
                break
            row = json.loads(line)
            if row.get('type') == 'session_meta':
                data = row['payload']
                return {k: data.get(k) for k in META_KEYS}
    raise ValueError('Missing session_meta')


def database_jobs(home, only_id=None):
    jobs, errors = {}, []
    for db in sorted(home.glob('state_*.sqlite')):
        try:
            with closing(sqlite3.connect(db.as_uri() + '?mode=ro', uri=True)) as conn:
                conn.execute('PRAGMA query_only=ON')
                cols = {r[1] for r in conn.execute('PRAGMA table_info(threads)')}
                wanted = [c for c in ('id', 'rollout_path', 'title', 'name', 'cwd', 'project_id', 'source',
                                     'thread_source', 'originator', 'archived', 'history_mode') if c in cols]
                query = 'SELECT ' + ','.join(wanted) + ' FROM threads'
                if only_id is not None:
                    query += ' WHERE id = ?'
                for row in conn.execute(query, (only_id,) if only_id is not None else ()):
                    j = dict(zip(wanted, row))
                    if j.get('id'):
                        jobs[j['id']] = j
        except (sqlite3.Error, OSError) as e:
            errors.append({'source': str(db), 'error': str(e)})
    return jobs, errors


def is_child(job):
    return ('subagent' in str(job.get('source')).lower() or
            job.get('thread_source') in ('subagent', 'subAgent', 'sub_agent', 'guardian_review'))


def discover(home):
    home = home.resolve()
    jobs, errors = database_jobs(home)
    files = {}
    for folder in ('sessions', 'archived_sessions'):
        for path in sorted((home / folder).rglob('rollout-*.jsonl')):
            try:
                meta = metadata(path)
                thread_id = meta.get('id') or meta.get('session_id')
                if not thread_id:
                    raise ValueError('Missing thread id')
                files.setdefault(thread_id, []).append(path)
                j = jobs.setdefault(thread_id, {'id': thread_id, 'archived': folder == 'archived_sessions'})
                for key in ('cwd', 'source', 'thread_source', 'originator', 'history_mode'):
                    if not j.get(key):
                        j[key] = meta.get(key)
            except (OSError, ValueError) as e:
                errors.append({'source': str(path), 'error': str(e)})
    for thread_id, j in jobs.items():
        candidates = files.get(thread_id, [])
        preferred = Path(j.get('rollout_path') or '/nonexistent')
        path = preferred if preferred in candidates else (max(candidates, key=lambda p: p.stat().st_mtime_ns) if candidates else None)
        if path:
            j['rollout_path'] = str(path)
            j['source_meta'] = metadata(path)
            j['fingerprint'] = str(path.stat().st_size) + ':' + str(path.stat().st_mtime_ns)
        else:
            j['rollout_path'] = None
            j['fingerprint'] = None
        source = j.get('source') or 'unknown'
        if is_child(j):
            j.update(status='skipped', note='子代理记录由主对话成果承接，不单独补录')
        elif source not in ROOT_SOURCES:
            j.update(status='failed', note='无法识别来源类型，未把它当作已读完的主对话')
        elif not path:
            j.update(status='missing', note='历史元数据存在，但本机未找到对应记录文件')
        else:
            j.update(status='pending', note='')
        j['title'] = j.get('name') or j.get('title') or '本机任务 ' + thread_id[:12]
    return jobs, errors


def inventory(root, home):
    jobs, errors = discover(home)
    with locked(root) as root:
        old = read_json(root / '_state/backfill.json', {}).get('jobs', {})
        for key, j in jobs.items():
            if key in old and old[key].get('fingerprint') == j.get('fingerprint'):
                for field in ('status', 'note', 'cursor', 'read_complete', 'entry_ids', 'warnings', 'external_read_proof', 'recovered_warnings'):
                    if field in old[key]:
                        j[field] = old[key][field]
        result = {'version': 1, 'snapshot_at': now(), 'codex_home': str(home.resolve()),
                  'jobs': jobs, 'inventory_errors': errors}
        save_json(root / '_state/backfill.json', result)
    return result


def frames_for(thread_id, jobs, chain=None, limit=None):
    chain = set() if chain is None else set(chain)
    if thread_id in chain:
        raise ValueError('Cycle in inherited history')
    chain.add(thread_id)
    job = jobs.get(thread_id)
    if not job or not job.get('rollout_path'):
        raise FileNotFoundError('Missing inherited history: ' + thread_id)
    path = Path(job['rollout_path'])
    meta = job.get('source_meta') or metadata(path)
    result = []
    base = meta.get('history_base')
    if isinstance(base, dict) and base.get('thread_id'):
        if base.get('end_byte_offset') is None:
            raise ValueError('Inherited history has no precise byte boundary; use read_thread pagination and an external read proof')
        result.extend(frames_for(base['thread_id'], jobs, chain, base.get('end_byte_offset')))
    size = path.stat().st_size
    result.append({'path': str(path), 'thread_id': thread_id, 'end': min(size, limit) if limit is not None else size,
                   'legacy_parent': meta.get('forked_from_id') if not base else None,
                   'created_at': meta.get('timestamp')})
    return result


def encode(value):
    return base64.urlsafe_b64encode(json.dumps(value, separators=(',', ':')).encode()).decode()


def decode(value):
    return json.loads(base64.urlsafe_b64decode(value.encode()))


def public_item(row, state, offset):
    payload = row.get('payload', {})
    kind = row.get('type')
    if kind == 'turn_context' and payload.get('turn_id'):
        state['turn_id'] = payload['turn_id']
    if kind == 'event_msg' and payload.get('type') == 'task_started':
        state['turn_id'] = payload.get('turn_id') or 'legacy:' + str(offset)
    if kind == 'event_msg' and payload.get('type') in ('task_complete', 'turn_aborted'):
        return {'type': payload['type'], 'turn_id': payload.get('turn_id') or state.get('turn_id'), 'timestamp': row.get('timestamp')}
    if kind != 'response_item' or payload.get('type') != 'message':
        return None
    role = payload.get('role')
    if role not in ('user', 'assistant') or payload.get('channel') == 'analysis':
        return None
    phase = payload.get('phase')
    if role == 'assistant' and phase not in (None, 'commentary', 'final_answer', 'final'):
        return None
    content = payload.get('content', [])
    text = '\n'.join(c.get('text', '') for c in content if c.get('type') in ('input_text', 'output_text', 'text'))
    if not text.strip():
        return None
    if role == 'user' and (text.lstrip().startswith('<environment_context>') or text.lstrip().startswith('# AGENTS.md instructions')):
        return None
    if not state.get('turn_id'):
        state['turn_id'] = 'legacy:' + str(offset)
    return {'type': 'message', 'role': role, 'phase': phase, 'turn_id': state['turn_id'],
            'timestamp': row.get('timestamp'), 'text': text}


def page(root, thread_id, cursor=None, max_chars=18000):
    if max_chars < 128:
        raise ValueError('max_chars must be at least 128')
    with locked(root) as root:
        path = root / '_state/backfill.json'
        manifest = read_json(path)
        if not manifest or thread_id not in manifest['jobs']:
            raise ValueError('Run inventory before reading history')
        job = manifest['jobs'][thread_id]
        if job['status'] == 'skipped':
            raise ValueError(job['note'])
        state = decode(cursor) if cursor else {'thread_id': thread_id, 'frames': frames_for(thread_id, manifest['jobs']),
                                               'frame': 0, 'offset': 0, 'part': 0, 'turn_id': None}
        if state.get('thread_id') != thread_id:
            raise ValueError('Cursor belongs to another thread')
        allowed = {j['rollout_path'] for j in manifest['jobs'].values() if j.get('rollout_path')}
        items, warnings, used = [], [], 0
        while state['frame'] < len(state['frames']) and used < max_chars:
            frame = state['frames'][state['frame']]
            if frame['path'] not in allowed:
                raise ValueError('Cursor references a source outside the inventory')
            with open(frame['path'], 'rb') as f:
                f.seek(state['offset'])
                line = f.readline()
                end = f.tell()
            if not line or state['offset'] >= frame['end']:
                state.update(frame=state['frame'] + 1, offset=0, part=0, turn_id=None)
                continue
            if end > frame['end']:
                warnings.append('来源快照在记录中间截断：' + frame['path'])
                state.update(frame=state['frame'] + 1, offset=0, part=0, turn_id=None)
                continue
            try:
                row = json.loads(line)
            except (json.JSONDecodeError, UnicodeDecodeError) as e:
                warnings.append('无法解析来源记录：' + frame['path'] + ':' + str(state['offset']) + ': ' + str(e))
                state.update(offset=end, part=0)
                continue
            item = public_item(row, state, state['offset'])
            if item:
                item['origin_thread_id'] = frame['thread_id']
                if frame.get('legacy_parent') and item.get('timestamp') and frame.get('created_at'):
                    try:
                        before_fork = dt.datetime.fromisoformat(item['timestamp'].replace('Z', '+00:00')) < dt.datetime.fromisoformat(frame['created_at'].replace('Z', '+00:00'))
                        if before_fork:
                            item['origin_thread_id'] = frame['legacy_parent']
                    except ValueError:
                        warnings.append('无法确认旧式派生对话的继承时间：' + frame['thread_id'])
                item['source_record_offset'] = state['offset']
                if 'text' in item:
                    full = item['text']
                    start = state['part']
                    fragment = full[start:start + max_chars - used]
                    item.update(text=fragment, text_offset=start, text_complete=start + len(fragment) >= len(full))
                    used += len(fragment)
                    items.append(item)
                    if not item['text_complete']:
                        state['part'] = start + len(fragment)
                        break
                else:
                    items.append(item)
                    used += 80
            state.update(offset=end, part=0)
        # Finish empty tails so the final meaningful page can return null.
        while state['frame'] < len(state['frames']) and state['offset'] >= state['frames'][state['frame']]['end']:
            state.update(frame=state['frame'] + 1, offset=0, part=0, turn_id=None)
        next_cursor = encode(state) if state['frame'] < len(state['frames']) else None
        job['cursor'] = next_cursor
        job['read_complete'] = next_cursor is None
        job['warnings'] = list(dict.fromkeys(job.get('warnings', []) + warnings))
        save_json(path, manifest)
        return {'thread_id': thread_id, 'title': job['title'], 'cwd': job.get('cwd'),
                'project_id': job.get('project_id'), 'items': items, 'next_cursor': next_cursor,
                'warnings': job['warnings'], 'read_complete': job['read_complete']}


def current_job(home, thread_id):
    """Resolve one explicit local thread. Only inventory may enumerate other sessions' metadata."""
    if not isinstance(thread_id, str) or not re.fullmatch(r'[A-Za-z0-9_.:-]+', thread_id):
        raise ValueError('A valid current thread ID is required')
    home = home.resolve()
    jobs, errors = database_jobs(home, only_id=thread_id)
    row = jobs.get(thread_id, {})
    roots = [home / name for name in ('sessions', 'archived_sessions')]

    def candidates():
        if row.get('rollout_path'):
            yield Path(row['rollout_path'])
        # No database entry or stale path after archiving. Match filenames, never parse the full history.
        matches = [p for folder in roots for p in folder.rglob('rollout-*' + thread_id + '.jsonl')
                   if p.name == 'rollout-' + thread_id + '.jsonl' or p.name.endswith('-' + thread_id + '.jsonl')]
        yield from sorted(matches, key=lambda p: p.stat().st_mtime_ns, reverse=True)

    checked = set()
    for path in candidates():
        path = path.resolve()
        if path in checked or not any(root in path.parents for root in roots) or not path.is_file():
            continue
        checked.add(path)
        try:
            meta = metadata(path)
        except (OSError, ValueError) as exc:
            errors.append({'source': str(path), 'error': str(exc)})
            continue
        if (meta.get('id') or meta.get('session_id')) != thread_id:
            continue
        if is_child(row) or is_child(meta):
            raise ValueError('Subagent work belongs in the parent thread')
        job = {**meta, **{k: v for k, v in row.items() if v}}
        if job.get('source') not in ROOT_SOURCES or job.get('source') == 'unknown':
            raise ValueError('Cannot confirm a local Codex/Work session source')
        job['rollout_path'] = str(path)
        job['title'] = row.get('name') or row.get('title') or '本机任务 ' + thread_id[:12]
        return job, errors
    raise ValueError('Current local thread source is unavailable; confirm this ID with the host')


def context(home, thread_id):
    job, errors = current_job(home, thread_id)
    turn = None
    with open(job['rollout_path'], encoding='utf-8') as f:
        for line in f:
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            p = row.get('payload', {})
            if row.get('type') == 'turn_context' and p.get('turn_id'):
                turn = p['turn_id']
            elif row.get('type') == 'event_msg' and p.get('type') == 'task_started':
                turn = p.get('turn_id') or turn
    return {'kind': 'work' if job.get('originator') == 'codex_work_desktop' else 'codex',
            'host_id': 'local', 'thread_id': thread_id, 'turn_id': turn, 'thread_title': job['title'],
            'cwd': job.get('cwd'), 'project_id': job.get('project_id'), 'event_time': now(),
            'source_warning_count': len(errors)}


def report(manifest):
    counts = {}
    rows = []
    for j in manifest['jobs'].values():
        status = j.get('status', 'pending')
        counts[status] = counts.get(status, 0) + 1
        rows.append({k: j.get(k) for k in ('id', 'title', 'archived', 'status', 'note', 'entry_ids', 'warnings', 'recovered_warnings')})
    return {'snapshot_at': manifest['snapshot_at'], 'total': len(rows), 'counts': counts,
            'inventory_errors': manifest.get('inventory_errors', []), 'tasks': rows}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--ai-root', type=Path, default=DEFAULT_ROOT)
    p.add_argument('--codex-home', type=Path, default=HOME)
    sub = p.add_subparsers(dest='command', required=True)
    sub.add_parser('inventory')
    next_p = sub.add_parser('next')
    next_p.add_argument('--limit', type=int, default=3)
    page_p = sub.add_parser('page')
    page_p.add_argument('--thread', required=True)
    page_p.add_argument('--cursor')
    page_p.add_argument('--max-chars', type=int, default=18000)
    context_p = sub.add_parser('context')
    context_p.add_argument('--thread', default=os.environ.get('CODEX_THREAD_ID'))
    mark_p = sub.add_parser('mark')
    mark_p.add_argument('--thread', required=True)
    mark_p.add_argument('--status', choices=('written', 'skipped', 'failed', 'missing', 'partial'), required=True)
    mark_p.add_argument('--note', default='')
    mark_p.add_argument('--entry-id', action='append', default=[])
    proof_p = sub.add_parser('read-proof')
    proof_p.add_argument('--thread', required=True)
    proof_p.add_argument('--input', type=Path, required=True)
    sub.add_parser('report')
    args = p.parse_args()
    try:
        if args.command == 'context':
            result = context(args.codex_home, args.thread)
        elif args.command == 'inventory':
            m = inventory(args.ai_root, args.codex_home)
            result = {k: v for k, v in report(m).items() if k != 'tasks'}
        elif args.command == 'page':
            result = page(args.ai_root, args.thread, args.cursor, args.max_chars)
        else:
            with locked(args.ai_root) as root:
                path = root / '_state/backfill.json'
                m = read_json(path)
                if not m:
                    raise ValueError('Run inventory first')
                if args.command == 'next':
                    result = {'tasks': [{k: j.get(k) for k in ('id', 'title', 'cwd', 'project_id', 'archived', 'cursor')}
                                        for j in m['jobs'].values() if j.get('status') == 'pending'][:args.limit]}
                elif args.command == 'read-proof':
                    pages = read_json(args.input)
                    if not isinstance(pages, list) or not pages:
                        raise ValueError('Read proof requires the complete read_thread page chain')
                    expected = None
                    for index, page_proof in enumerate(pages):
                        if page_proof.get('thread_id') != args.thread or page_proof.get('cursor') != expected:
                            raise ValueError('Read proof has a different thread or a gap in pagination')
                        expected = page_proof.get('next_cursor')
                        has_more = page_proof.get('has_more')
                        if not isinstance(has_more, bool) or bool(expected) != has_more:
                            raise ValueError('Read proof cursor and has_more disagree')
                        if not has_more and index != len(pages) - 1:
                            raise ValueError('Read proof continues after its final page')
                    if expected is not None:
                        raise ValueError('Read proof is incomplete')
                    j = m['jobs'][args.thread]
                    j.update(read_complete=True, cursor=None, external_read_proof=pages,
                             recovered_warnings=j.get('warnings', []), warnings=[],
                             note='已通过宿主完整分页读取恢复来源')
                    save_json(path, m)
                    result = {'status': 'read_verified', 'thread_id': args.thread, 'pages': len(pages)}
                elif args.command == 'mark':
                    j = m['jobs'][args.thread]
                    if args.status == 'written':
                        if not j.get('read_complete') or not args.entry_id or j.get('warnings'):
                            raise ValueError('Successful backfill requires complete reading, saved entry ids, and no missing-source warnings')
                        from ai_log import record_sources
                        receipts = {}
                        for log in root.glob('*.md'):
                            text = log.read_text()
                            for meta in record_sources(text):
                                receipts[meta['id']] = meta
                        if not all(e in receipts and receipts[e].get('thread_id') == args.thread for e in args.entry_id):
                            raise ValueError('Backfill receipt is missing, incomplete, or belongs to another thread')
                    elif args.status == 'skipped' and not j.get('read_complete'):
                        raise ValueError('A main thread can be skipped for lack of substance only after complete reading')
                    elif not args.note:
                        raise ValueError('Non-success statuses require a source-grounded explanation')
                    if args.status != 'written' and not args.note:
                        raise ValueError('Non-success statuses require a source-grounded explanation')
                    j.update(status=args.status, note=args.note or j.get('note', ''), entry_ids=args.entry_id)
                    save_json(path, m)
                    result = {'status': args.status, 'thread_id': args.thread}
                else:
                    result = report(m)
                    save_json(root / '_state/backfill-coverage.json', result)
                    content = '# AI 历史补录覆盖报告\n\n清单时间：' + result['snapshot_at'] + '\n\n'
                    content += '任务总数：' + str(result['total']) + '。状态计数：' + json.dumps(result['counts'], ensure_ascii=False) + '。\n\n'
                    content += '| 对话 | 归档 | 处理情况 | 说明 |\n| --- | --- | --- | --- |\n'
                    for task in result['tasks']:
                        title = re.sub(r'[\r\n|]', ' ', task.get('title') or task['id'])
                        note = re.sub(r'[\r\n|]', ' ', task.get('note') or '')
                        content += '| [' + title + '](codex://threads/' + task['id'] + ') | ' + ('是' if task['archived'] else '否') + ' | ' + task['status'] + ' | ' + note + ' |\n'
                    if result['inventory_errors']:
                        content += '\n## 清单读取错误\n\n' + '\n'.join('- ' + e['source'] + '：' + e['error'] for e in result['inventory_errors']) + '\n'
                    from ai_log import atomic_write
                    atomic_write(root / '历史补录覆盖报告.md', content)
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(json.dumps({'status': 'failed', 'error': str(e)}, ensure_ascii=False))
        return 1


if __name__ == '__main__':
    sys.exit(main())
