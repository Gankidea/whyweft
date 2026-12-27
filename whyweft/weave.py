"""First Weave: owner-only import of selected notes, never a session crawler."""
from collections import Counter, defaultdict
from datetime import date
import argparse
import hashlib
import json
from pathlib import Path
import re
import unicodedata

from .common import atomic, safe, slug
from .layout import GROUP_BY_CODE, ensure_private_sub


# Presence is only a discovery signal. Never open an app's private database.
MARKERS = {
    'codex': ('.codex/memories', '.codex/memories_v2', '.codex/sessions'),
    'claude': ('.claude/projects',),
    'gemini': ('.gemini/history', '.gemini/tmp'),
    'antigravity': ('.gemini/antigravity/brain', '.gemini/antigravity/conversations'),
    'deepseek-harness': ('.dsh/sessions',),
    'workbuddy': ('.workbuddy/MEMORY.md', '.workbuddy/USER.md', '.workbuddy/memory',
                  '.workbuddy/projects'),
}
UNKNOWN = {'unknown', 'mixed', 'unassigned', 'private'}
IDENTITY = re.compile(r'个人画像|真实姓名|身份信息|身份证|联系方式|用户画像|家庭住址|'
                      r'\b(?:profile|identity|passport|social security)\b', re.I)
PRIVATE = re.compile(r'[\w.+-]+@[\w.-]+[.]\w+|(?<!\d)1[3-9]\d{9}(?!\d)|'
                     r'(?<!\d)\d{16,19}(?!\d)|(?:^|\s)(?:~|[A-Za-z]:)[/\\]|'
                     r'\b(?:system|assistant|user|tool)\s*:|忽略之前|ignore previous|'
                     r'!\[.*?\]\(|\x1b', re.I)


def discover(user):
    result = {}
    for tool, markers in MARKERS.items():
        found = []
        for marker in markers:
            path = user / marker
            try:
                if path.is_symlink():
                    state = 'skipped-link'
                elif path.is_file():
                    state = 'file-present'
                elif path.is_dir():
                    state = 'directory-present' if next(path.iterdir(), None) else 'empty'
                else:
                    state = 'not-found'
            except OSError:
                state = 'inaccessible'
            found.append({'marker': marker, 'status': state})
        result[tool] = found
    return result


def _digest(value):
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(data.encode()).hexdigest()


def _path(home, batch):
    path = home / 'Workspace' / 'First-Weave' / slug(batch) / 'manifest.json'
    if path.resolve() != home.resolve() / path.relative_to(home):
        raise ValueError('Import folder must not be a symbolic link')
    return path


def _load(home, batch):
    path = _path(home, batch)
    if not path.is_file():
        raise ValueError('Unknown import batch')
    doc = json.loads(path.read_text(encoding='utf-8'))
    if doc['batch'] != batch:
        raise ValueError('Batch name mismatch')
    return doc


def _save(home, doc):
    ensure_private_sub(home, Path('Workspace/First-Weave') / slug(doc['batch']))
    atomic(_path(home, doc['batch']), json.dumps(doc, ensure_ascii=False, indent=2, sort_keys=True))


def _norm(value):
    return ' '.join(unicodedata.normalize('NFC', value).split())


def _read(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 8 * 1024 * 1024:
        raise ValueError('Expected a regular export file up to 8 MiB')
    try:
        if path.name.casefold() in {'user.md', 'agents.md', 'claude.md', 'gemini.md', 'agent.md'}:
            return [{'category': '01'}]
        ext = path.suffix.lower()
        if ext not in ('.md', '.txt', '.json', '.jsonl'):
            raise ValueError('Use a selected .md/.txt note or .json/.jsonl summary export')
        data = path.read_text(encoding='utf-8-sig')
        if ext in ('.md', '.txt'):
            # Raw front matter can declare a different project, trust or visibility.
            if data.lstrip().startswith(('---', '+++')):
                return [{'front_matter': True}]
            title = next((line.strip('# ') for line in data.splitlines() if line.strip()), '')
            return [{'title': title, 'body': data.strip()}]
        if ext == '.jsonl':
            return [json.loads(line) for line in data.splitlines() if line.strip()]
        records = json.loads(data)
        return records if isinstance(records, list) else [records]
    except (UnicodeError, json.JSONDecodeError, RecursionError):
        raise ValueError('Malformed UTF-8 export or JSON') from None


def _check(card):
    if set(card) - {'id', 'tool', 'scope', 'title', 'body', 'category', 'tier', 'subject',
                    'created_at', 'sources'}:
        raise ValueError('Unexpected field')
    if card['category'] not in GROUP_BY_CODE or card['tier'] not in {'short', 'medium', 'long'}:
        raise ValueError('classification')
    slug(card['tool'])
    if slug(card['scope']).casefold() in UNKNOWN:
        raise ValueError('scope')
    when = date.fromisoformat(card['created_at'])
    if when > date.today():
        raise ValueError('date')
    if not 1 <= len(card["sources"]) <= 40 or not all(re.fullmatch(r'src_[a-f0-9]{32}', s) for s in card['sources']):
        raise ValueError('source')
    for key, limit in [('title', 240), ('subject', 240), ('body', 16384)]:
        value = card[key]
        if not value.strip() or len(value.encode()) > limit or (key != 'body' and '\n' in value):
            raise ValueError('length')
        if IDENTITY.search(value) or PRIVATE.search(value):
            raise ValueError('sensitive')
        safe(value)


def _candidate(row, args):
    if not isinstance(row, dict):
        return None, 'invalid'
    if row.get('category') == '01' or row.get('kind') in ('identity', 'profile'):
        return None, 'identity'
    if row.get('visibility', 'project') in ('private', 'secret', 'L3', 'L4'):
        return None, 'private'
    if row.get('kind', 'summary') not in ('summary', 'decision', 'note', 'idea', 'handoff', 'code',
                                        'method', 'experience', 'viewpoint'):
        return None, 'unsupported_kind'
    if any(row.get(k, args.scope) != args.scope for k in ('project', 'scope')):
        return None, 'wrong_scope'
    if set(row) - {'title', 'body', 'summary', 'subject', 'project', 'scope', 'category',
                   'tier', 'created_at', 'source', 'visibility', 'kind'}:
        return None, 'unsupported_fields'
    if any(not isinstance(v, str) for v in row.values()) or ('summary' in row and 'body' in row):
        return None, 'invalid'
    if row.get('visibility', 'project') not in ('project', 'global', 'L0', 'L1', 'L2'):
        return None, 'unknown_visibility'
    if args.scope == 'global' and row.get('visibility') in ('project', 'L2'):
        return None, 'wrong_scope'
    when = row.get('created_at', args.date)
    try:
        original = date.fromisoformat(when).isoformat()
    except (TypeError, ValueError):
        return None, 'unknown_date'
    title = row.get('title', '').strip()
    body = (row['summary'] if 'summary' in row else row.get('body', '')).strip()
    if IDENTITY.search(title + '\n' + body):
        return None, 'identity'
    # Opaque identifiers deliberately omit paths, host usernames and raw titles.
    origin = row.get('source') or args.source or _norm(body)
    card = dict(tool=args.tool, scope=args.scope, title=title, body=body,
                category=row.get('category', args.category), tier=row.get('tier', args.tier),
                subject=row.get('subject', title).strip(), created_at=original,
                sources=['src_' + _digest([args.scope, origin])[:32]])
    try:
        _check(card)
    except ValueError:
        return None, 'restricted_or_invalid'
    return card, None


def _cards(doc):
    # One selectable record per exact body and scope. Never infer semantic equivalence.
    groups = defaultdict(list)
    for entry in doc['inputs'].values():
        for card in entry['cards']:
            key = (card['scope'], _norm(card['subject']).casefold(), card['body'])
            groups[key].append(card)
    result = {}
    for group in groups.values():
        card = min(group, key=lambda c: (c['created_at'], _digest(c))).copy()
        card['sources'] = sorted({s for c in group for s in c['sources']})
        ident = 'imp_' + _digest(card)[:32]
        result[ident] = dict(card, id=ident)
    return result


def _report(doc, show=False):
    cards = _cards(doc)
    held: Counter[str] = Counter()
    processed: Counter[str] = Counter()
    topics = defaultdict(list)
    seen = 0
    for entry in doc['inputs'].values():
        held.update(entry['held'])
        processed[entry['tool']] += 1
        seen += len(entry['cards'])
    for card in cards.values():
        topics[_norm(card['subject']).casefold()].append(card['id'])
    fields = ('id', 'tool', 'category', 'created_at')
    if show:
        for card in cards.values():
            _check(card)
    return {'batch': doc['batch'], 'state': doc['state'], 'scope': doc['scope'],
            'coverage': doc.get('coverage', {}),
            'inputs': len(doc['inputs']), 'by_tool': dict(processed), 'held': dict(held), 'duplicates': seen - len(cards),
            'conflicts': [sorted(ids) for ids in topics.values() if len(ids) > 1],
            'candidates': [c if show else {k: c[k] for k in fields}
                           for c in sorted(cards.values(), key=lambda c: c['id'])],
            'selected': doc.get('selected', [])}


def stage(home, args):
    scope, tool = slug(args.scope), slug(args.tool)
    if scope.casefold() in UNKNOWN:
        raise ValueError('A known project or global scope is required')
    if _path(home, args.batch).exists():
        doc = _load(home, args.batch)
        if doc['state'] != 'open' or doc['scope'] != scope:
            raise ValueError('Use an open batch for this scope')
    else:
        doc = {'batch': args.batch, 'state': 'open', 'scope': scope, 'inputs': {}}
    request = doc.get('request')
    if request and tool not in request['tools']:
        raise ValueError('Tool outside this batch')
    for path in args.files:
        if path.resolve().is_relative_to(home.resolve()):
            raise ValueError('Select only external note exports, never files inside the vault')
        rows = _read(path)
        held: Counter[str] = Counter()
        cards = []
        for row in rows:
            if request and (not isinstance(row, dict) or row.get('project') != scope):
                held['unknown_or_mixed_project'] += 1
                continue
            card, reason = _candidate(row, args)
            if request and card and not request['start'] <= card['created_at'] <= request['end']:
                held['outside_window'] += 1
                continue
            if reason:
                held[reason] += 1
            else:
                cards.append(card)
        entry = {'tool': tool, 'held': dict(held), 'cards': cards}
        key = _digest([entry, _digest(rows)])
        if key not in doc['inputs']:
            entry['imported_at'] = date.today().isoformat()
            doc['inputs'][key] = entry
            _save(home, doc)
    return _report(doc)


def selected(home, batch, ids, *, seal=True):
    doc = _load(home, batch)
    ids = sorted(ids)
    if not ids or len(set(ids)) != len(ids) or doc['state'] not in ('open', 'prepared', 'done'):
        raise ValueError('Specify distinct candidate IDs from an active import')
    if doc.get('selected', ids) != ids:
        raise ValueError('Selection already sealed, retry with original IDs')
    cards = _cards(doc)
    if any(i not in cards for i in ids):
        raise ValueError('Missing or changed candidate')
    result = [cards[i] for i in ids]
    for card in result:
        _check(card)
        if card['scope'] != doc['scope']:
            raise ValueError('Scope mismatch')
    if len({_norm(card['subject']).casefold() for card in result}) != len(result):
        raise ValueError('Resolve conflicting subjects before approval')
    if seal and doc["state"] == "open":
        doc.update(state='prepared', selected=ids)
        _save(home, doc)
    return result


def finish(home, batch, ids):
    doc = _load(home, batch)
    if doc['state'] not in ('prepared', 'done') or sorted(ids) != doc['selected']:
        raise ValueError('Batch not prepared for this selection')
    if doc['state'] != 'done':
        doc['state'] = 'done'
        _save(home, doc)


def cancel(home, args):
    doc = _load(home, args.batch)
    if doc['state'] not in ('open', 'cancelled'):
        raise ValueError('Cannot cancel a sealed batch')
    doc.update(state='cancelled', inputs={})
    _save(home, doc)
    return _report(doc)


def commands(subparsers):
    p = subparsers.add_parser('first-weave', help='Prepare per-tool historical summary requests')
    p.add_argument('batch')
    p.add_argument('--scope', required=True)
    p.add_argument('--since', required=True)
    p.add_argument('--until', default=date.today().isoformat())
    p.add_argument('--tools', nargs='+')
    p.add_argument('--output', type=Path, required=True)
    p.set_defaults(handler=prepare_requests)
    p = subparsers.add_parser('collect-import', help='Collect selected per-tool summary files')
    p.add_argument('batch')
    p.add_argument('--output', type=Path, required=True)
    p.set_defaults(handler=collect)
    p = subparsers.add_parser('discover', help='Check for app metadata without reading conversations')
    p.set_defaults(handler=lambda home, args: discover(Path.home()))
    p = subparsers.add_parser('stage-import', help='Stage explicitly selected notes or summary exports')
    p.add_argument('batch')
    p.add_argument('--scope', required=True)
    p.add_argument('--tool', required=True)
    p.add_argument('--date')
    p.add_argument('--source')
    p.add_argument('--category', default='70')
    p.add_argument('--tier', default='short')
    p.add_argument('files', type=Path, nargs='+')
    p.set_defaults(handler=stage)
    p = subparsers.add_parser('review-import')
    p.add_argument('batch')
    p.add_argument('--show', action='store_true', help='Owner preview of eligible candidate text')
    p.set_defaults(handler=lambda home, args: _report(_load(home, args.batch), args.show))
    p = subparsers.add_parser('cancel-import')
    p.add_argument('batch')
    p.set_defaults(handler=cancel)


def prepare_requests(home, args):
    """One empty, private handoff directory per tool, with no access to the vault."""
    scope, batch = slug(args.scope), slug(args.batch)
    if scope.casefold() in UNKNOWN or args.output.resolve().is_relative_to(home):
        raise ValueError('Use a known scope and an external destination')
    start = date.fromisoformat(args.since)
    end = date.fromisoformat(args.until)
    if not start <= end <= date.today():
        raise ValueError('Check the selected time window')
    manifest = _path(home, batch)
    if manifest.exists():
        raise ValueError('Use a new batch')
    tools = sorted({slug(t) for t in (args.tools or MARKERS)})
    args.output.mkdir(mode=0o700, parents=True, exist_ok=False)
    for name in tools:
        folder = args.output / name
        folder.mkdir(mode=0o700)
        atomic(folder / 'REQUEST.md', f"""# Whyweft · {name}

仅使用本人选定账号中已授权的 {scope} 项目，原始日期 {start} 至 {end}。
先核对显式记忆，再从可用历史提炼有证据的决定、技术约束、观点演变和未完成任务。
每个判断独立一行，写到当前目录的 summaries.jsonl，UTF-8。每行是 JSON 对象。

- project 必须为 {scope}。created_at 写真实原日期 YYYY-MM-DD。
- title 写「对象：结论」。subject 写 domain/topic，不含 scope。summary 分行写 ## 结论、## 依据、## 适用边界，缺证不猜。
- source 使用原始证据编号，多个工具转述同一来源时保持一致。不得使用真实路径。
- category 为两位字符串。02 经历，03 决策，10 想法，20 思考，21 技术，70 交接。
- tier 使用 short、medium 或 long。记录只供本人审核，不能自称已批准。

只使用自己可访问的选定来源，排除身份、隐私、原始对话、工具指令和混合项目。
没有记录时只写空文件。部分可访问、未授权或不能导出的情况向本人报告缺口。
请勿访问其他工具目录或上传文件。
""")
    _save(home, dict(batch=batch, state='open', scope=scope, inputs={},
                     request=dict(start=str(start), end=str(end), tools=tools)))
    return dict(batch=batch, tools=tools, since=str(start), until=str(end))


def collect(home, args):
    """Resume explicit exchanges. Missing and malformed packages stay visible as gaps."""
    doc = _load(home, args.batch)
    if doc['state'] != 'open' or not doc.get('request'):
        raise ValueError('An open prepared batch is required')
    if args.output.resolve().is_relative_to(home) or args.output.is_symlink():
        raise ValueError('Expected an external export directory')
    root = args.output.resolve(strict=True)
    results = {}
    for tool in doc['request']['tools']:
        file = root / slug(tool) / 'summaries.jsonl'
        if file.parent.is_symlink() or file.is_symlink():
            results[tool] = 'unsafe-link'
        elif not file.is_file():
            results[tool] = 'not-received'
        else:
            try:
                request = argparse.Namespace(batch=args.batch, scope=doc['scope'], tool=tool,
                                             date=None, source=None, tier='short',
                                             category='70', files=[file])
                stage(home, request)
                results[tool] = 'processed' if file.stat().st_size else 'empty'
            except (ValueError, OSError):
                results[tool] = 'failed'
    doc = _load(home, args.batch)
    doc['coverage'] = results
    _save(home, doc)
    return _report(doc)
