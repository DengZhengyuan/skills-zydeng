#!/usr/bin/env python3
"""Append source-grounded AI records. Python 3.9+, standard library only."""
import argparse
import contextlib
import datetime as dt
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
import unicodedata
from zoneinfo import ZoneInfo

DEFAULT_ROOT = Path('/Users/zydeng/Library/Mobile Documents/iCloud~md~obsidian/Documents/Purple Sys/05 AI')
TZ = ZoneInfo('Asia/Shanghai')
START = re.compile(r'^<!-- purple-ai-log: (\{[^\n]+\}) -->$', re.M)


def now():
    return dt.datetime.now(TZ).isoformat(timespec='seconds')


def timestamp(value):
    if isinstance(value, (int, float)):
        return dt.datetime.fromtimestamp(value, TZ)
    if not isinstance(value, str) or not value.strip():
        raise ValueError('event_time is required; use the original event timestamp')
    t = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
    return (t.replace(tzinfo=TZ) if t.tzinfo is None else t).astimezone(TZ)


def read_json(path, default=None):
    return json.loads(path.read_text()) if path.exists() else default


def atomic_write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o600
    fd, name = tempfile.mkstemp(prefix='.' + path.name + '.', dir=str(path.parent))
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            os.fchmod(f.fileno(), mode)
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(name, path)
        parent_fd = os.open(str(path.parent), os.O_RDONLY)
        try:
            os.fsync(parent_fd)
        finally:
            os.close(parent_fd)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def save_json(path, value):
    atomic_write(path, json.dumps(value, ensure_ascii=False, indent=2) + '\n')


@contextlib.contextmanager
def locked(root):
    root = Path(root).resolve()
    state = root / '_state'
    state.mkdir(parents=True, exist_ok=True)
    with (state / 'writer.lock').open('a') as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield root
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def normalize_projects(raw):
    if 'content' in raw and isinstance(raw['content'], list):
        raw = json.loads(next(x['text'] for x in raw['content'] if x.get('type') == 'text'))
    rows = raw.get('projects', raw) if isinstance(raw, dict) else raw
    return [{k: p.get(k) for k in ('projectId', 'projectKind', 'label', 'path', 'hostId')}
            for p in rows if p.get('projectId') and p.get('hostId') in (None, 'local')]


def resolve_project(source, projects):
    project_id = source.get('project_id')
    if not project_id and source.get('kind') == 'chatgpt':
        return 'unassigned:chatgpt', None, '无项目 ChatGPT 工作'
    if not project_id:
        m = re.search(r'/(?:\.chatgpt-projects)/(g-p-[^/]+)(?:/|$)', source.get('cwd', ''))
        if m:
            project_id = m.group(1)
    by_id = {p['projectId']: p for p in projects}
    if project_id:
        p = by_id.get(project_id, {})
        label = p.get('label') or source.get('project_name') or '历史项目 ' + project_id[:12]
        return 'project:' + project_id, project_id, label
    cwd = Path(source['cwd']).resolve() if source.get('cwd') else None
    matches = []
    for p in projects:
        if cwd is not None and p.get('path'):
            base = Path(p['path']).resolve()
            try:
                cwd.relative_to(base)
                matches.append((len(base.parts), p))
            except ValueError:
                pass
    if matches:
        matches.sort(key=lambda x: x[0], reverse=True)
        best = [p for n, p in matches if n == matches[0][0]]
        if len(best) == 1:
            p = best[0]
            return 'project:' + p['projectId'], p['projectId'], p['label']
    return 'unassigned:local', None, '无项目本机任务'


def excluded(source, projects):
    project_id = source.get('project_id')
    if project_id in {'g-p-9eb74d9464ac8191beeef9e0b01699e0', 'g-p-6b16cdb015d88191b91013e44b7102b1',
                      'local-50ee7c562be904f8520ec642f33ce9ec'}:
        return True
    labels = {p['label'] for p in projects if p.get('projectId') == project_id}
    if labels.intersection({'家庭与个人', 'Obsidian'}):
        return True
    if source.get('cwd'):
        cwd = Path(source['cwd']).resolve()
        if cwd.is_relative_to(DEFAULT_ROOT.parents[1].resolve()):
            return True
    return False


def filename(label):
    label = unicodedata.normalize('NFC', label)
    label = re.sub(r'[\x00-\x1f/\\:*?"<>|\[\]#]', ' ', label)
    label = re.sub(r'\s+', ' ', label).strip(' .')[:90] or '无项目本机任务'
    return 'AI Log ' + label + '.md'


def frontmatter_value(text, key):
    head = text.split('\n---', 1)[0] if text.startswith('---\n') else ''
    match = re.search(r'^' + re.escape(key) + r':\s*(.*)$', head, re.M)
    if not match:
        return None
    value = match.group(1).strip()
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return value.strip("'\"")


def find_log(root, registry, key, label):
    saved = registry.get(key, {}).get('file')
    if saved and Path(saved).name != saved:
        raise ValueError('Invalid registry path')
    if saved and (root / saved).is_file():
        p = root / saved
        if frontmatter_value(p.read_text(), 'source_project_key') == key:
            return p
    for p in sorted(root.glob('*.md')):
        if frontmatter_value(p.read_text(), 'source_project_key') == key:
            return p
    # A ChatGPT project and a local project may share a label, never an ID.
    if key.startswith('project:g-p-') and (root / filename(label)).exists():
        label += '（ChatGPT）'
    p = root / filename(label)
    if p.exists():
        suffix = hashlib.sha256(key.encode()).hexdigest()[:8]
        p = root / (p.stem + ' ' + suffix + '.md')
        if p.exists():
            raise ValueError('Log filename collision; existing file preserved')
    return p


def validate(payload):
    s = payload.get('source', {})
    if not isinstance(s, dict) or 'host_id' not in s:
        raise ValueError('Explicit source.host_id required')
    if s.get('kind') == 'chatgpt':
        if s['host_id'] is not None or s.get('cwd') or s.get('reviewed') is not True:
            raise ValueError('Only reviewed ChatGPT history with host_id=null is supported')
        if not isinstance(s.get('is_work'), bool) or 'project_id' not in s:
            raise ValueError('Provide is_work and project_id from thread metadata')
        if s['project_id'] is not None and not re.fullmatch(r'g-p-[A-Za-z0-9_-]+', s['project_id']):
            raise ValueError('Use the ChatGPT project ID, never a local project ID')
        for k in ('thread_id', 'turn_id'):
            if not re.fullmatch(r'[a-zA-Z0-9_-]+', s.get(k, '')):
                raise ValueError('Invalid ChatGPT identifier')
        if s.get('thread_url') or not re.fullmatch(r'result|progress:message_[A-Za-z0-9_-]+', payload.get('checkpoint', '')):
            raise ValueError('Only completed turns with a generated link may be reviewed')
        if timestamp(s.get('completed_at')) != timestamp(payload.get('event_time')):
            raise ValueError('Use original completedAt for ChatGPT history')
    elif s.get('host_id') != 'local' or s.get('kind') not in ('codex', 'work'):
        raise ValueError('Explicit source.host_id=local and source.kind=codex or work are required')
    for key in ('thread_id', 'turn_id', 'thread_title'):
        if not isinstance(s.get(key), str) or not s[key].strip():
            raise ValueError('source.' + key + ' is required')
    checkpoint = payload.get('checkpoint', '')
    if not re.fullmatch(r'(start|result|progress:[a-zA-Z0-9_-]+|blocked:[a-zA-Z0-9_-]+)', checkpoint):
        raise ValueError('checkpoint must be start, result, progress:<stable-name>, or blocked:<stable-name>')
    event_time = timestamp(payload.get('event_time'))
    if not isinstance(payload.get('overview'), str) or not payload['overview'].strip():
        raise ValueError('overview is required')
    details = payload.get('details', [])
    if not isinstance(details, list):
        raise ValueError('details must be a list')
    if 'event_title' in payload and (not isinstance(payload['event_title'], str) or not payload['event_title'].strip()):
        raise ValueError('event_title must be a nonempty string')
    for d in details:
        if not isinstance(d, dict) or not all(isinstance(d.get(k), str) and d[k].strip() for k in ('heading', 'text')):
            raise ValueError('Each detail needs a nonempty heading and text')
    content = json.dumps(payload, ensure_ascii=False)
    if '<!-- purple-ai-log:' in content or '<!-- /purple-ai-log:' in content:
        raise ValueError('Reserved record markers in content')
    return s, checkpoint, event_time


def record_sources(text):
    """Yield complete records and their preserved pre-merge identities."""
    for match in START.finditer(text):
        meta = json.loads(match.group(1))
        closing = '<!-- /purple-ai-log: ' + meta['id'] + ' -->'
        next_start = START.search(text, match.end())
        boundary = next_start.start() if next_start else len(text)
        if closing not in text[match.end():boundary]:
            raise ValueError('Incomplete existing record; file preserved')
        yield meta
        for source in meta.get('source_events', []):
            required = ('id', 'thread_id', 'turn_id', 'checkpoint', 'event_time', 'recorded_at')
            if not isinstance(source, dict) or not all(source.get(k) for k in required):
                raise ValueError('Invalid merged source identity')
            if source['thread_id'] != meta['thread_id']:
                raise ValueError('Merged records must belong to the same thread')
            if timestamp(source['event_time']).date() != timestamp(meta['event_time']).date():
                raise ValueError('Merged records must belong to the same local date')
            if source['id'] != meta['id']:
                yield source


def append(root, payload):
    source, checkpoint, event_time = validate(payload)
    identity = [source['thread_id'], source['turn_id'], checkpoint]
    entry_id = hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()
    with locked(root) as root:
        projects = read_json(root / '_state/projects.json', [])
        registry_path = root / '_state/project-registry.json'
        registry = read_json(registry_path, {})
        key, project_id, label = resolve_project(source, projects)
        if source.get('kind') == 'chatgpt':
            if project_id and not any(row.get('projectId') == project_id and row.get('projectKind') == 'chatgpt'
                                      for row in projects):
                raise ValueError('Unknown ChatGPT project, refresh projects before review')
            if excluded(source, projects):
                raise ValueError('Excluded project')
        # Locate an existing event across logs first, so a later project correction
        # cannot silently record the same event twice.
        existing_path = None
        for candidate in root.glob('*.md'):
            candidate_text = candidate.read_text()
            for meta in record_sources(candidate_text):
                if meta.get('id') == entry_id:
                    existing_path = candidate
                    break
            if existing_path:
                break
        p = existing_path or find_log(root, registry, key, label)
        if existing_path:
            old_key = frontmatter_value(p.read_text(), 'source_project_key')
            if old_key != key:
                return {'status': 'project_conflict', 'log_path': str(p), 'entry_id': entry_id,
                        'verified': False, 'error': 'Event already recorded under another project; preserve it and add an explicit correction'}
            registry[key] = {'file': p.name, 'project_id': project_id, 'latest_name': label}
            save_json(registry_path, registry)
            return {'status': 'already_recorded', 'log_path': str(p), 'entry_id': entry_id, 'verified': True}
        if p.exists():
            text = p.read_text()
        else:
            props = {'type': 'record', 'record_type': 'ai_log', 'status': 'ongoing',
                     'source_project_key': key, 'source_project_id': project_id,
                     'source_project_name': label, 'created': event_time.date().isoformat(),
                     'related_projects': []}
            text = '---\n' + ''.join(k + ': ' + json.dumps(v, ensure_ascii=False) + '\n' for k, v in props.items())
            text += '---\n\n# AI Log ' + label + '\n\n本文件按原始工作时间记录 AI 工作。来源项目与 Purple 项目分别组织，关联链接写在具体条目中。\n\n'
        seen = []
        for match in START.finditer(text):
            meta = json.loads(match.group(1))
            end = '<!-- /purple-ai-log: ' + meta['id'] + ' -->'
            if end not in text[match.end():]:
                raise ValueError('Incomplete existing record; file preserved')
            seen.append((match.start(), timestamp(meta['event_time'])))
        related = payload.get('related_projects', [])
        for name in related:
            if not isinstance(name, str) or Path(name).name != name or '\n' in name or ']]' in name:
                raise ValueError('related_projects must contain exact existing Purple project note titles')
            if not (root.parent / '01 Project' / (name + '.md')).is_file():
                raise ValueError('Related project does not exist: ' + name)
        meta = {'id': entry_id, 'thread_id': source['thread_id'], 'turn_id': source['turn_id'],
                'checkpoint': checkpoint, 'event_time': event_time.isoformat(), 'recorded_at': now()}
        title = re.sub(r'[\r\n]', ' ', payload.get('event_title', source['thread_title'])).strip()
        url = source.get('thread_url') or 'codex://threads/' + source['thread_id']
        if not re.match(r'^(codex://threads/|https://chatgpt\.com/c/)', url) or re.search(r'[\r\n<>]', url):
            raise ValueError('Invalid source thread URL')
        if source['kind'] == 'chatgpt':
            url = 'https://chatgpt.com/c/' + source['thread_id']
            meta.update(kind='chatgpt', is_work=source['is_work'])
        meta['thread_title'] = source['thread_title']
        block = '<!-- purple-ai-log: ' + json.dumps(meta, ensure_ascii=True) + ' -->\n'
        block += '## ' + event_time.strftime('%Y-%m-%d %H:%M:%S') + '｜' + title + '\n\n'
        display = 'ChatGPT' if source['kind'] == 'chatgpt' else source['kind'].capitalize()
        block += '来源：' + display + ' · 项目：' + label + ' · [原对话](<' + url + '>)\n\n'
        if related:
            block += '关联 Purple 项目：' + '、'.join('[[' + n + ']]' for n in related) + '\n\n'
        block += payload['overview'].strip() + '\n\n'
        if payload.get('details'):
            block += '### 补充记录\n\n'
        for d in payload.get('details', []):
            heading = re.sub(r'[\r\n]', ' ', d['heading']).strip()
            block += '#### ' + heading + '\n\n' + d['text'].strip() + '\n\n'
        block += '<!-- /purple-ai-log: ' + entry_id + ' -->\n\n'
        position = next((pos for pos, when in seen if when > event_time), len(text))
        updated = text[:position] + block + text[position:]
        atomic_write(p, updated)
        if p.read_text() != updated:
            raise OSError('Read-back verification failed')
        registry[key] = {'file': p.name, 'project_id': project_id, 'latest_name': label}
        save_json(registry_path, registry)
        return {'status': 'written', 'log_path': str(p), 'entry_id': entry_id, 'verified': True,
                'source_project_id': project_id, 'source_project_name': label}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ai-root', type=Path, default=DEFAULT_ROOT)
    sub = parser.add_subparsers(dest='command', required=True)
    for command in ('append', 'sync-projects'):
        p = sub.add_parser(command)
        p.add_argument('--input', type=Path, required=True)
    args = parser.parse_args()
    try:
        data = read_json(args.input)
        if args.command == 'append':
            result = append(args.ai_root, data)
        else:
            projects = normalize_projects(data)
            with locked(args.ai_root) as root:
                save_json(root / '_state/projects.json', projects)
            result = {'status': 'saved', 'projects': len(projects)}
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result.get('verified', True) else 2
    except (OSError, ValueError, KeyError, StopIteration, TypeError) as error:
        print(json.dumps({'status': 'failed', 'verified': False, 'error': str(error)}, ensure_ascii=False))
        return 1


if __name__ == '__main__':
    sys.exit(main())
