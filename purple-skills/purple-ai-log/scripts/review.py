"""Compare a bounded, title-free host inventory with actual AI Log receipts."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys
from ai_log import (DEFAULT_ROOT, excluded, locked, normalize_projects, now, read_json,
                    record_sources, save_json, timestamp)

SOURCES = {'codex', 'codex_archived', 'chatgpt', 'chatgpt_archived'}


def review(root, data, close=False):
    start, end = timestamp(data['start']), timestamp(data['end'])
    if start >= end or end > timestamp(now()):
        raise ValueError('Invalid review window')
    projects = normalize_projects(data['projects'])
    existing = defaultdict(dict)
    for p in root.rglob('AI Log *.md'):
        if '_state' in p.relative_to(root).parts:
            continue
        for m in record_sources(p.read_text()):
            if start <= timestamp(m['event_time']) <= end:
                existing[m['thread_id']][m['id']] = [m['turn_id'], m['checkpoint'], m['event_time'], p.name]
    missing = sorted(SOURCES.difference(data.get('complete_sources', [])))
    todo, counts, seen, gaps = {}, Counter(), set(), []
    for t in data['threads']:
        tid, kind = t['id'], t['kind']
        if not tid or tid in seen or kind not in ('codex', 'chatgpt'):
            raise ValueError('Missing or duplicate thread ID or unsupported source')
        seen.add(tid)
        if timestamp(t['updatedAt']) < start or timestamp(t['createdAt']) > end:
            continue
        pid = t.get('projectId')
        if excluded({'project_id': pid, 'cwd': t.get('cwd')}, projects) or t.get('exclude') is True:
            counts['excluded'] += 1
            continue
        if (kind == 'codex' and (t.get('hostId') != 'local' or not t.get('cwd'))) or (
                kind == 'chatgpt' and (t.get('hostId') is not None or 'projectId' not in t
                or not isinstance(t.get('isWork'), bool) or (pid is not None and not any(
                    p['projectId'] == pid and p['projectKind'] == kind for p in projects)))):
            raise ValueError('Unconfirmed source or project, check the host metadata')
        if not close:
            todo[tid] = dict(existing[tid])
            continue
        state = t.get('outcome', 'gap')
        if state not in ('written', 'covered', 'skip', 'gap'):
            raise ValueError('Unknown outcome')
        ids = t.get('entry_ids', [])
        if state in ('written', 'covered') and not ids:
            raise ValueError('Receipt required for written or covered')
        if any(i not in existing[tid] for i in ids):
            raise ValueError('Wrong, missing or out-of-range receipt')
        if state == 'gap':
            gaps.append(tid)
        counts[state] += 1
    if not close:
        return {'missing_sources': missing, 'candidates': todo, 'counts': counts}
    result = {'start': start.isoformat(), 'end': end.isoformat(), 'checked_at': now(),
              'counts': counts, 'missing_sources': missing, 'retry': gaps,
              'status': 'partial' if gaps or missing else 'reviewed'}
    path = root / '_state' / 'review' / (start.strftime('%Y%m%dT%H%M%S') + '-' + end.strftime('%Y%m%dT%H%M%S') + '.json')
    save_json(path, result)
    if read_json(path) != result:
        raise OSError('Review receipt mismatch')
    return result


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--ai-root', type=Path, default=DEFAULT_ROOT)
    cli.add_argument('--input', type=Path, required=True)
    cli.add_argument('--close', action='store_true')
    args = cli.parse_args()
    try:
        data = read_json(args.input)
        if args.close:
            with locked(args.ai_root) as root:
                result = review(root, data, True)
        else:
            result = review(args.ai_root, data)
        print(json.dumps(result, ensure_ascii=False))
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
