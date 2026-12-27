"""Card structure validation, smart summary extraction, and owner offline normalization."""
from __future__ import annotations

import json
from pathlib import Path
import re
from unicodedata import normalize as _unicode_norm

from .common import artifact_loads, atomic, safe, slug
from .layout import CARD_BODY_TEMPLATE

SUBJECT_RE = re.compile(r'^[a-z0-9]+(?:-[a-z0-9]+)*/[a-z0-9]+(?:-[a-z0-9]+)*$')
SUBJECT_MAX_CHARS = 64
DISPLAY_PREFIX_RE = re.compile(r'^(?:【[^】\n]+·[^】\n]+】\s*)+')
_OID40 = re.compile(r'[a-f0-9]{40}')
_MAX_PLAN_BYTES = 4 * 1024 * 1024

STANDARD_SECTIONS = ('结论', '依据', '适用边界', '关联与演进')
REQUIRED_SECTIONS = STANDARD_SECTIONS[:3]
_PLACEHOLDERS = tuple(re.findall(r'<[^>]+>', CARD_BODY_TEMPLATE))

_FENCE_RE = re.compile(r'^\s*(```|~~~)')
_HEADING2_RE = re.compile(r'^##\s+(.+?)\s*$')
_MD_LINK_RE = re.compile(r'!?\[([^\]]+)\]\([^)]+\)')
_MD_CODE_RE = re.compile(r'`([^`\n]+)`')
_MD_STRONG_RE = re.compile(r'(\*\*|__|~~)(.+?)\1')
_MD_ITALIC_STAR_RE = re.compile(r'\*([^*\n]+)\*')
_MD_ITALIC_UNDER_RE = re.compile(r'(?<!\w)_([^_\n]+)_(?!\w)')
_MD_LINE_PREFIX_RE = re.compile(r'^\s*(?:>+\s*|#+\s*|(?:[-*+]|\d+[.)])\s+)+')

# Legacy single-line card field labels mapped to canonical 3+1 skeleton roles.
_LEGACY_LABELS: dict[str, str] = {
    '核心结论': 'conclusion',
    '核心决策': 'conclusion',
    '核心规则': 'conclusion',
    '结论': 'conclusion',
    '摘要': 'conclusion',
    '背景与理由': 'basis',
    '背景与约束': 'basis',
    '事实依据': 'basis',
    '实测依据': 'basis',
    '依据': 'basis',
    '背景': 'basis',
    '理由': 'basis',
    '原因': 'basis',
    '适用条件': 'condition',
    '适用范围': 'condition',
    '适用前提': 'condition',
    '生效条件': 'condition',
    '复核条件': 'review',
    '复核触发': 'review',
    '重审条件': 'review',
    '失效条件': 'review',
    '关联与演进': 'related',
    '关联主题': 'related',
    '替代说明': 'related',
    '后续方向': 'related',
}
_LEGACY_LABEL_ALT = '|'.join(sorted(_LEGACY_LABELS, key=len, reverse=True))
_LEGACY_LABEL_RE = re.compile(
    rf'(?:(?<=^)|(?<=[\s。；！？.;!?\n]))({_LEGACY_LABEL_ALT})[：:]'
)


def is_canonical_subject(subject: str, scope: str | None = None) -> bool:
    """Return True iff subject matches `<domain>/<topic>` <= 64 chars without redundant `<scope>/`."""
    if not isinstance(subject, str):
        return False
    value = subject.strip()
    if not value or len(value) > SUBJECT_MAX_CHARS or not SUBJECT_RE.fullmatch(value):
        return False
    if scope and value.casefold().startswith(scope.casefold() + '/'):
        return False
    return True


def strip_display_prefix(title: str) -> tuple[str, bool]:
    """Strip leading hand-written `【scope·group】` display prefixes while keeping ordinary brackets intact."""
    if not isinstance(title, str):
        return '', False
    match = DISPLAY_PREFIX_RE.match(title)
    if not match:
        return title, False
    return title[match.end():].strip(), True


def has_colon_title(title: str) -> bool:
    """Return True iff title follows `<object>：<conclusion>` (full-width or ASCII colon, non-empty sides)."""
    if not isinstance(title, str):
        return False
    clean = strip_display_prefix(title)[0].strip()
    for sep in ('：', ':'):
        if sep in clean:
            left, right = clean.split(sep, 1)
            if left.strip() and right.strip():
                return True
    return False


def extract_sections(body: str) -> dict[str, str]:
    """Extract level-2 Markdown sections (`## Heading`), ignoring fenced code blocks."""
    if not isinstance(body, str):
        return {}
    sections: dict[str, list[str]] = {}
    current: str | None = None
    in_fence = False
    fence_marker = ''
    for line in body.splitlines():
        fence = _FENCE_RE.match(line)
        if fence:
            marker = fence.group(1)
            if not in_fence:
                in_fence = True
                fence_marker = marker
            elif marker == fence_marker:
                in_fence = False
                fence_marker = ''
            if current is not None:
                sections[current].append(line)
            continue
        if not in_fence:
            heading = _HEADING2_RE.match(line)
            if heading:
                name = heading.group(1).strip()
                current = name
                sections.setdefault(name, [])
                continue
        if current is not None:
            sections[current].append(line)
    return {name: '\n'.join(lines).strip() for name, lines in sections.items()}


def _unfinished(text: str) -> bool:
    content = re.sub(r'<!--.*?-->', '', text, flags=re.S).strip()
    return (any(marker in content for marker in _PLACEHOLDERS)
            or re.sub(r'[^\w]+', '', content).casefold() in ('', '待填', '待补', '待填写', '待补充', 'todo', 'tbd'))


def require_content(doc: dict) -> None:
    """Reject unfilled drafts on new writes without invalidating legacy signed records."""
    body = doc['body']
    sections = extract_sections(body)
    if (doc['title'].strip() == '核心对象：明确结论' or _unfinished(body)
            or any(_unfinished(sections[k]) for k in REQUIRED_SECTIONS if k in sections)):
        raise ValueError('Remove unfinished template fields and supply actual card content')


def missing_sections(body: str) -> list[str]:
    """Return required 3+1 skeleton sections that are missing or empty."""
    sections = extract_sections(body)
    return [name for name in REQUIRED_SECTIONS if _unfinished(sections.get(name, ''))]


def format_warnings(doc: dict, *, scope: str | None = None, stripped_prefix: bool = False) -> list[str]:
    """Compute non-intrusive soft-validation warning codes for a proposal or card."""
    warnings: list[str] = []
    title = doc.get('title', '')
    if stripped_prefix:
        warnings.append('stripped_display_prefix')
    elif isinstance(title, str) and DISPLAY_PREFIX_RE.match(title):
        warnings.append('redundant_display_prefix')

    effective_scope = scope if scope is not None else doc.get('scope')
    if not is_canonical_subject(doc.get('subject', ''), effective_scope):
        warnings.append('non_canonical_subject')

    clean_title = strip_display_prefix(title)[0] if isinstance(title, str) else ''
    if not has_colon_title(clean_title):
        warnings.append('missing_colon_title')

    body = doc.get('body', '') or ''
    sections = extract_sections(body)
    if any(_unfinished(sections.get(k, '')) for k in REQUIRED_SECTIONS):
        warnings.append('missing_sections')
    elif tuple(k for k in sections if k in STANDARD_SECTIONS) not in (REQUIRED_SECTIONS, STANDARD_SECTIONS):
        warnings.append('section_order')
    if clean_title.strip() == '核心对象：明确结论' or any(marker in body for marker in _PLACEHOLDERS):
        warnings.append('unfinished_template')
    return warnings


def _plain_markdown(text: str) -> str:
    """Convert Markdown fragment into clean single-paragraph plain text."""
    cleaned_lines: list[str] = []
    in_fence = False
    fence_marker = ''
    for raw in text.splitlines():
        fence = _FENCE_RE.match(raw)
        if fence:
            marker = fence.group(1)
            if not in_fence:
                in_fence = True
                fence_marker = marker
            elif marker == fence_marker:
                in_fence = False
                fence_marker = ''
            continue
        line = raw.strip()
        if not line:
            continue
        if not in_fence:
            line = _MD_LINE_PREFIX_RE.sub('', line)
            line = _MD_LINK_RE.sub(r'\1', line)
            line = _MD_CODE_RE.sub(r'\1', line)
            # Run bold/strong twice for nested wrappers like **`code`**.
            for _ in range(2):
                line = _MD_STRONG_RE.sub(r'\2', line)
            line = _MD_ITALIC_STAR_RE.sub(r'\1', line)
            line = _MD_ITALIC_UNDER_RE.sub(r'\1', line)
        line = ' '.join(line.split())
        if line:
            cleaned_lines.append(line)
    return ' '.join(cleaned_lines).strip()


def _clip_sentence(text: str, limit: int) -> str:
    """Clip UTF-8 text to <= limit bytes, preferring sentence or clause boundaries."""
    raw_bytes = text.encode('utf-8')
    if len(raw_bytes) <= limit:
        return text
    clipped = raw_bytes[:limit].decode('utf-8', errors='ignore')
    min_keep = max(1, limit // 3)
    best_sent = -1
    for idx, ch in enumerate(clipped):
        if ch in '。！？；':
            best_sent = idx + 1
        elif ch in '.!?;' and (idx + 1 == len(clipped) or clipped[idx + 1].isspace()):
            best_sent = idx + 1
    if best_sent > 0:
        candidate = clipped[:best_sent].rstrip()
        if len(candidate.encode('utf-8')) >= min_keep:
            return candidate
    min_clause = max(1, limit // 2)
    best_clause = -1
    for idx, ch in enumerate(clipped):
        if ch in '，、, ':
            best_clause = idx
    if best_clause > 0:
        candidate = clipped[:best_clause].rstrip('，、, ')
        if len(candidate.encode('utf-8')) >= min_clause:
            return candidate
    return clipped.rstrip()


def extract_summary(body: str, limit: int = 180) -> str:
    """Extract summary preferring `## 结论` plain text; fallback seamlessly to raw prefix clip."""
    if not isinstance(body, str):
        return ''
    conclusion = extract_sections(body).get('结论')
    if conclusion is not None:
        if _unfinished(conclusion):
            return ''
        plain = _plain_markdown(conclusion)
        if plain:
            return _clip_sentence(plain, limit)
    return body.encode('utf-8')[:limit].decode('utf-8', errors='ignore')


def _split_clauses(text: str) -> list[str]:
    """Split a semicolon- or newline-delimited rationale text into clean bullet clauses losslessly."""
    items: list[str] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith(('- ', '* ', '+ ')):
            line = line[2:].strip()
        if '；' in line:
            parts = [p.strip() for p in line.split('；') if p.strip()]
            items.extend(parts)
        else:
            items.append(line)
    return items


def split_legacy_body(body: str) -> tuple[str, bool]:
    """Losslessly split historical single-line labeled cards into the 3+1 Markdown skeleton."""
    if not isinstance(body, str) or not body.strip():
        return body, False
    if extract_sections(body) or any(_FENCE_RE.match(line) for line in body.splitlines()):
        return body, False
    matches = list(_LEGACY_LABEL_RE.finditer(body))
    if len(matches) < 2:
        return body, False
    roles_found = {_LEGACY_LABELS[m.group(1)] for m in matches}
    if len(roles_found) < 2 or 'conclusion' not in roles_found or body[:matches[0].start()].strip():
        return body, False

    buckets: dict[str, list[str]] = {
        'conclusion': [],
        'basis': [],
        'condition': [],
        'review': [],
        'related': [],
    }
    for idx, match in enumerate(matches):
        role = _LEGACY_LABELS[match.group(1)]
        start = match.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(body)
        segment = body[start:end].strip()
        if not segment:
            return body, False
        buckets[role].append(segment)

    blocks: list[str] = []
    if buckets['conclusion']:
        blocks.append('## 结论\n' + '\n'.join(buckets['conclusion']))
    if buckets['basis']:
        bullets: list[str] = []
        for entry in buckets['basis']:
            bullets.extend(_split_clauses(entry))
        if bullets:
            blocks.append('## 依据\n' + '\n'.join('- ' + b for b in bullets))
    boundary_lines: list[str] = []
    for cond in buckets['condition']:
        boundary_lines.append(f'- 适用条件：{cond}')
    for rev in buckets['review']:
        boundary_lines.append(f'- 复核触发：{rev}')
    if boundary_lines:
        blocks.append('## 适用边界\n' + '\n'.join(boundary_lines))
    if buckets['related']:
        rel_bullets: list[str] = []
        for entry in buckets['related']:
            rel_bullets.extend(_split_clauses(entry))
        if rel_bullets:
            blocks.append('## 关联与演进\n' + '\n'.join('- ' + b for b in rel_bullets))

    if not blocks:
        return body, False
    return '\n\n'.join(blocks), True


def suggest_subject(card: dict) -> str:
    """Conservatively suggest a canonical `<domain>/<topic>` subject when safely derivable."""
    subject = card.get('subject', '').strip()
    scope = card.get('scope', '')
    if is_canonical_subject(subject, scope):
        return subject
    candidate = subject
    if scope and candidate.casefold().startswith(scope.casefold() + '/'):
        candidate = candidate[len(scope) + 1:]
    lowered = re.sub(r'[_\s]+', '-', candidate.lower()).strip('-')
    lowered = re.sub(r'-{2,}', '-', lowered)
    if is_canonical_subject(lowered, scope):
        return lowered
    if '/' not in lowered and '-' in lowered:
        domain, topic = lowered.split('-', 1)
        joined = f'{domain}/{topic}'
        if is_canonical_subject(joined, scope):
            return joined
    return subject


def diagnose_card(card: dict) -> dict:
    """Analyze a single active card and build its normalization proposal entry."""
    scope = card['scope']
    title = card['title']
    subject = card['subject']
    body = card['body']
    category = card['category']

    issues = format_warnings(card)
    clean_title = strip_display_prefix(title)[0].strip() or title
    if scope and subject.casefold().startswith(scope.casefold() + '/'):
        issues.append('redundant_scope_prefix')
    split_body, was_split = split_legacy_body(body)
    if was_split:
        issues.append('single_line_legacy_body')
    if ':' not in clean_title and '：' not in clean_title:
        # Never truncate a condition or infer a conclusion from unlabelled prose.
        conclusion = extract_sections(split_body).get('结论', '')
        candidate = clean_title + '：' + conclusion.rstrip('。')
        if (not _unfinished(conclusion) and _plain_markdown(conclusion) == conclusion
                and len(candidate.encode()) <= 240 and conclusion != clean_title):
            clean_title = candidate

    proposed = {
        'category': category,
        'subject': suggest_subject(card),
        'title': clean_title,
        'body': split_body if was_split else body,
    }
    current = {
        'category': category,
        'subject': subject,
        'title': title,
        'body': body,
    }
    return {
        'id': card['id'],
        'base_revision': card['revision'],
        'scope': scope,
        'issues': issues,
        'missing_sections': missing_sections(split_body),
        'current': current,
        'proposed': proposed,
    }


def _validate_external_path(home: Path, raw_path: Path, *, must_exist: bool) -> Path:
    """Validate that a plan/template path is outside the vault and not a symbolic link."""
    home_resolved = Path(home).resolve()
    raw = Path(raw_path).expanduser()
    if raw.is_symlink():
        raise ValueError('Plan path cannot be a symbolic link')
    resolved = raw.resolve()
    if resolved == home_resolved or resolved.is_relative_to(home_resolved):
        raise ValueError('Plan path must be outside the vault')
    if must_exist:
        if not resolved.is_file():
            raise ValueError('Expected an existing external plan file')
    else:
        if raw.exists() and raw.is_dir():
            raise ValueError('Plan path cannot be a directory')
    return resolved


def check_draft(home: Path, path: Path, *, scope: str | None = None) -> dict:
    """Check an external JSON or Markdown draft without opening a vault or returning its text."""
    from . import store
    resolved = _validate_external_path(home, path, must_exist=True)
    if resolved.stat().st_size > _MAX_PLAN_BYTES:
        raise ValueError('Draft file too large')
    raw = resolved.read_text(encoding='utf-8')
    doc = store.parse(raw) if raw.startswith('---\n') else artifact_loads(raw)
    if not isinstance(doc, dict) or (scope is not None and doc.get('scope', scope) != scope):
        raise ValueError('Invalid draft or scope mismatch')
    doc.setdefault('scope', scope)
    doc.setdefault('id', 'draft')
    doc.setdefault('tier', 'medium')
    store.check(doc)
    warnings = format_warnings(doc)
    return {'valid': not warnings, 'warnings': warnings, 'missing_sections': missing_sections(doc['body'])}


def export_plan(home: Path, output_path: Path, *, scope: str | None = None, include_history: bool = False) -> dict:
    """Strictly read-only scan of Brain/ producing an external JSON normalization plan."""
    from . import api, store
    home = Path(home)
    if scope is not None:
        slug(scope)
    dest = _validate_external_path(home, output_path, must_exist=False)
    ctx = api.check_read_access(home)
    head = ctx['state']['main']
    cards = store.reviewed_records(home, ctx)[0]

    scanned = 0
    items: list[dict] = []
    history: list[dict] = []
    issue_counts: dict[str, int] = {}
    for cid in sorted(cards):
        card = cards[cid]
        if card['category'] == '01' or (scope is not None and card['scope'] != scope):
            continue
        if card['status'] != 'active':
            if include_history and card['status'] in ('demoted', 'superseded', 'archived'):
                history.append({'id': cid, 'scope': card['scope'], 'revision': card['revision'],
                                'status': card['status'], 'issues': format_warnings(card),
                                'missing_sections': missing_sections(card['body'])})
            continue
        scanned += 1
        entry = diagnose_card(card)
        if entry['issues']:
            items.append(entry)
            for code in entry['issues']:
                issue_counts[code] = issue_counts.get(code, 0) + 1

    summary = {
        'scanned': scanned,
        'needs_normalization': len(items),
        'issue_counts': dict(sorted(issue_counts.items())),
    }
    plan = {
        'base_head': head,
        'scope': scope,
        'summary': summary,
        'items': items,
    }
    if include_history:
        summary['history_scanned'] = len(history)
        plan['history_read_only'] = history
    atomic(dest, json.dumps(plan, ensure_ascii=False, indent=2, sort_keys=True) + '\n')
    dest.chmod(0o600)
    return {
        'exported': str(dest),
        'base_head': head,
        'scope': scope,
        'summary': summary,
    }


def _load_plan(home: Path, plan_path: Path) -> dict:
    resolved = _validate_external_path(home, plan_path, must_exist=True)
    if resolved.stat().st_size > _MAX_PLAN_BYTES:
        raise ValueError('Plan file too large')
    plan = artifact_loads(resolved.read_text(encoding='utf-8'))
    if not isinstance(plan, dict):
        raise ValueError('Invalid normalization plan')
    base_head = plan.get('base_head')
    items = plan.get('items')
    if not isinstance(base_head, str) or not _OID40.fullmatch(base_head):
        raise ValueError('Plan missing valid 40-hex base_head')
    if not isinstance(items, list) or not all(isinstance(i, dict) for i in items):
        raise ValueError('Plan missing items list')
    return plan


def _recompute_deps(
    cards: dict[str, dict],
    changed: dict[str, dict],
    *,
    cascade_deps: bool,
) -> tuple[dict[str, dict], list[dict]]:
    """Detect active downstream cards referencing bumped upstream cards, optionally cascading."""
    bumped_active = {cid: c['revision'] for cid, c in changed.items() if c['status'] == 'active'}
    bumped_inactive = {cid for cid, c in changed.items() if c['status'] != 'active'}
    cascaded: dict[str, dict] = {}

    if cascade_deps:
        rev_map = dict(bumped_active)
        while True:
            progressed = False
            for cid in sorted(cards):
                orig = cards[cid]
                if orig['category'] == '01' or orig['status'] != 'active':
                    continue
                cur = changed.get(cid) or cascaded.get(cid) or orig
                if cur['status'] != 'active':
                    continue
                deps = list(cur.get('depends_on', []))
                if not deps:
                    continue
                new_deps = []
                updated_any = False
                for ref in deps:
                    dep_id, dep_rev_str = ref.rsplit('@', 1)
                    dep_rev = int(dep_rev_str)
                    if dep_id in rev_map and dep_rev == cards[dep_id]['revision'] and rev_map[dep_id] != dep_rev:
                        new_deps.append(f'{dep_id}@{rev_map[dep_id]}')
                        updated_any = True
                    else:
                        new_deps.append(ref)
                if updated_any:
                    if cid in changed:
                        changed[cid]['depends_on'] = new_deps
                    else:
                        if cid not in cascaded:
                            cc = orig.copy()
                            cc['depends_on'] = new_deps
                            cc['revision'] = orig['revision'] + 1
                            cc['supersedes'] = f"{cid}@{orig['revision']}"
                            cascaded[cid] = cc
                            rev_map[cid] = cc['revision']
                        else:
                            cascaded[cid]['depends_on'] = new_deps
                    progressed = True
            if not progressed:
                break
        final_rev_map = rev_map
    else:
        final_rev_map = bumped_active

    affected: list[dict] = []
    for cid in sorted(cards):
        orig = cards[cid]
        if orig['category'] == '01' or orig['status'] != 'active':
            continue
        orig_deps = list(orig.get('depends_on', []))
        if not orig_deps:
            continue
        stale_refs: list[str] = []
        updated_refs: list[str] = []
        broken_refs: list[str] = []
        for ref in orig_deps:
            dep_id, dep_rev_str = ref.rsplit('@', 1)
            dep_rev = int(dep_rev_str)
            if dep_id in bumped_inactive and dep_rev == cards[dep_id]['revision']:
                broken_refs.append(ref)
            elif dep_id in final_rev_map and dep_rev == cards[dep_id]['revision'] and final_rev_map[dep_id] != dep_rev:
                stale_refs.append(ref)
                updated_refs.append(f'{dep_id}@{final_rev_map[dep_id]}')
        if stale_refs or broken_refs:
            target_card = changed.get(cid) or cascaded.get(cid)
            is_cascaded = bool(cascade_deps and stale_refs and not broken_refs and target_card is not None)
            row: dict[str, object] = {
                'id': cid,
                'scope': orig['scope'],
                'current_revision': orig['revision'],
                'stale_refs': stale_refs,
                'updated_refs': updated_refs,
                'cascaded': is_cascaded,
            }
            if broken_refs:
                row['broken_refs'] = broken_refs
            if is_cascaded and target_card is not None:
                row['new_revision'] = target_card['revision']
            affected.append(row)
    return cascaded, affected


def _check_destinations(home: Path, all_writes: list[dict], paths: dict[str, Path]) -> None:
    """Pre-flight check that destination paths have no symlink or case-insensitive collisions."""
    from . import store
    destinations: set[str] = set()
    for card in all_writes:
        dest = store.path_for(home, card)
        key = _unicode_norm('NFC', str(dest)).casefold()
        old = paths.get(card['id'])
        if (key in destinations or dest.is_symlink()
                or (dest.exists() and (not old or not old.samefile(dest)))):
            raise ValueError('Card destination collision')
        destinations.add(key)


def apply_plan(
    home: Path,
    plan_path: Path,
    *,
    apply: str | None = None,
    cascade_deps: bool = False,
) -> dict:
    """Preview (default read-only) or owner-sign a single atomic normalization commit."""
    from . import api, policy, search, store, vcs
    home = Path(home)
    plan = _load_plan(home, plan_path)
    plan_scope = plan.get('scope')
    if plan_scope is not None:
        slug(plan_scope)
    ctx = api.check_read_access(home)
    head = ctx['state']['main']
    if plan['base_head'] != head:
        raise ValueError('Plan base_head does not match current main')
    if apply is not None:
        if not isinstance(apply, str) or not _OID40.fullmatch(apply) or apply != head:
            raise ValueError('Preview the current main before signing')

    cards, paths = store.reviewed_records(home, ctx)[:2]
    mode = policy.mode(home)
    brain = home / 'Brain'
    today = store.now()
    seen_ids: set[str] = set()
    changed: dict[str, dict] = {}
    unchanged: list[str] = []
    change_previews: list[dict] = []
    preview_by_id: dict[str, dict] = {}
    pending_supersedes: list[tuple[str, str, object]] = []
    plan_allowed = store.EDITABLE | {'status', 'demote_reason', 'superseded_by'}

    for item in plan['items']:
        cid = slug(item.get('id', ''))
        if cid in seen_ids:
            raise ValueError(f'Duplicate card ID in plan: {cid}')
        seen_ids.add(cid)
        base_rev = item.get('base_revision')
        if type(base_rev) is not int or base_rev < 1:
            raise ValueError(f'Invalid base_revision for {cid}')
        old = cards.get(cid)
        if not old:
            raise ValueError(f'Unknown card: {cid}')
        if old['category'] == '01':
            raise ValueError('Identity cards cannot be normalized here')
        if old['status'] != 'active':
            raise ValueError(f'Card is not active: {cid}')
        if old['revision'] != base_rev:
            raise ValueError(f'Stale base_revision for {cid}')
        if (plan_scope is not None and plan_scope != old['scope']) or item.get('scope', old['scope']) != old['scope']:
            raise ValueError(f'Scope mismatch for {cid}')
        proposed = item.get('proposed')
        if not isinstance(proposed, dict):
            raise ValueError(f'Missing proposed fields for {cid}')
        if set(proposed) - plan_allowed:
            raise ValueError(f'Only editable or lifecycle fields are allowed for {cid}')
        if proposed.get('category') == '01':
            raise ValueError('Identity is owner-only. Invalid category')

        raw_status = proposed.get('status')
        if raw_status is not None and raw_status not in ('active', 'demoted', 'superseded'):
            raise ValueError(f'Unsupported status in normalization plan for {cid}')
        if raw_status != 'superseded' and 'superseded_by' in proposed:
            raise ValueError(f'superseded_by is only valid when status is superseded for {cid}')
        if raw_status not in ('demoted', 'superseded') and 'demote_reason' in proposed:
            raise ValueError(f'demote_reason is only valid for demoted or superseded status for {cid}')

        updated = old.copy()
        for key, value in proposed.items():
            if key in store.EDITABLE:
                updated[key] = value
        # Drop inherited section if category changed and section is no longer listed under it.
        if 'category' in proposed and proposed['category'] != old['category'] and 'section' not in proposed:
            updated.pop('section', None)

        if raw_status == 'demoted':
            target_status = 'demoted'
        elif raw_status == 'superseded':
            target_status = 'superseded'
        elif updated['category'] == '90':
            if raw_status == 'active':
                raise ValueError(f'Category 90 card cannot remain active for {cid}')
            target_status = 'archived'
        else:
            target_status = 'active'

        changed_fields = sorted(
            key for key in proposed
            if key in store.EDITABLE and updated.get(key) != old.get(key)
        )
        if target_status != old['status']:
            changed_fields = sorted(set(changed_fields) | {'status'})
        if not changed_fields:
            unchanged.append(cid)
            continue

        if 'title' in changed_fields and isinstance(updated.get('title'), str) and DISPLAY_PREFIX_RE.match(updated['title']):
            raise ValueError(f'Remove display prefix from proposed title for {cid}')
        if target_status == 'active' and isinstance(updated.get('title'), str) and DISPLAY_PREFIX_RE.match(updated['title']):
            raise ValueError(f'Remove display prefix from proposed title for {cid}')

        # Validate text safety and card schema invariants.
        for text_key in ('title', 'subject', 'body'):
            safe(updated[text_key])
        if target_status == 'active':
            policy.validate(updated, mode)
        for k in store._LIFECYCLE_FIELDS:
            updated.pop(k, None)
        updated['revision'] = old['revision'] + 1
        updated['supersedes'] = f"{cid}@{old['revision']}"
        # A structural migration does not re-verify facts or extend their review window.
        updated['status'] = target_status

        if target_status == 'demoted':
            updated['demoted_at'] = today
            updated['demote_reason'] = store._validate_reason(
                proposed.get('demote_reason'), default='规范化批处理降级'
            )
            store.check(updated, identity=False)
        elif target_status == 'superseded':
            raw_sup_by = proposed.get('superseded_by')
            if not isinstance(raw_sup_by, str) or not raw_sup_by.strip():
                raise ValueError(f'superseded_by is required when status is superseded for {cid}')
            updated['demoted_at'] = today
            pending_supersedes.append((cid, raw_sup_by.strip(), proposed.get('demote_reason')))
        else:
            store.check(updated, identity=False)

        changed[cid] = updated
        from_rel = paths[cid].relative_to(brain).as_posix()
        to_rel = store.path_for(home, updated).relative_to(brain).as_posix()
        preview = {
            'id': cid,
            'scope': old['scope'],
            'from_revision': old['revision'],
            'to_revision': updated['revision'],
            'changed_fields': changed_fields,
            'from_path': from_rel,
            'to_path': to_rel,
            'path_changed': from_rel != to_rel,
            'remaining_warnings': format_warnings(updated) if target_status == 'active' else [],
        }
        if target_status != old['status']:
            preview['status'] = {'from': old['status'], 'to': target_status}
        if target_status == 'demoted':
            preview['demote_reason'] = updated['demote_reason']
        if 'title' in changed_fields:
            preview['title'] = {'from': old['title'], 'to': updated['title']}
        if 'subject' in changed_fields:
            preview['subject'] = {'from': old['subject'], 'to': updated['subject']}
        if 'category' in changed_fields:
            preview['category'] = {'from': old['category'], 'to': updated['category']}
        if 'body' in changed_fields:
            preview['body_summary'] = {
                'from': extract_summary(old['body'], 180),
                'to': extract_summary(updated['body'], 180),
            }
        change_previews.append(preview)
        preview_by_id[cid] = preview

    effective_after_plan = {k: changed.get(k, v) for k, v in cards.items()}

    # Pass 2: resolve cross-card superseded_by pointers against post-plan revisions & statuses.
    for cid, raw_sup_by, raw_reason in pending_supersedes:
        if '@' in raw_sup_by:
            rep_id_raw, rep_rev_raw = raw_sup_by.rsplit('@', 1)
            rep_id = slug(rep_id_raw)
            if not rep_rev_raw.isdecimal() or int(rep_rev_raw) < 1:
                raise ValueError(f'Invalid superseded_by reference for {cid}')
            expected_rev: int | None = int(rep_rev_raw)
        else:
            rep_id = slug(raw_sup_by)
            expected_rev = None
        if rep_id == cid:
            raise ValueError(f'Cannot supersede a card with itself: {cid}')
        rep_card = effective_after_plan.get(rep_id)
        if not rep_card or rep_card['category'] == '01' or rep_card['status'] != 'active':
            raise ValueError(f'superseded_by target must be an active card for {cid}: {rep_id}')
        if any(rep_card.get(k) and rep_card[k] <= today for k in ('valid_until', 'review_due')):
            raise ValueError(f'superseded_by target is expired for {cid}: {rep_id}')
        if rep_card['scope'] != changed[cid]['scope']:
            raise ValueError(f'Cannot supersede across different scopes for {cid}')
        if expected_rev is not None and rep_card['revision'] != expected_rev:
            raise ValueError(f'superseded_by revision mismatch for {cid}: expected {rep_card["revision"]}')
        resolved_ref = f"{rep_id}@{rep_card['revision']}"
        changed[cid]['superseded_by'] = resolved_ref
        changed[cid]['demote_reason'] = store._validate_reason(
            raw_reason, default=f'已被 {resolved_ref} 替代'
        )
        store.check(changed[cid], identity=False)
        preview_by_id[cid]['superseded_by'] = resolved_ref
        preview_by_id[cid]['demote_reason'] = changed[cid]['demote_reason']
        if rep_id in changed:
            merged = list(dict.fromkeys([
                *changed[rep_id].get('supersedes_cards', []),
                f"{cid}@{changed[cid]['revision']}",
            ]))
            changed[rep_id]['supersedes_cards'] = merged

    # Check same-scope subject uniqueness for all normalized active cards.
    subjects_by_scope: dict[tuple[str, str], list[str]] = {}
    for cid, card in effective_after_plan.items():
        if card['category'] == '01' or card['status'] != 'active':
            continue
        key = (card['scope'], search._norm(card['subject']))
        subjects_by_scope.setdefault(key, []).append(cid)
    for cid, card in changed.items():
        if card['status'] != 'active':
            continue
        key = (card['scope'], search._norm(card['subject']))
        owners = subjects_by_scope.get(key, [])
        if len(owners) > 1:
            raise ValueError(f"Duplicate subject in scope {card['scope']}: {card['subject']}")

    cascaded, affected_dependents = _recompute_deps(
        cards, changed, cascade_deps=cascade_deps,
    )
    all_writes = [changed[k] for k in sorted(changed)]
    if cascade_deps:
        all_writes.extend(cascaded[k] for k in sorted(cascaded))

    final_effective = dict(cards)
    for card in all_writes:
        final_effective[card['id']] = card

    for card in all_writes:
        store.check(card, identity=False)
        if card['status'] == 'active':
            store.validate_links(final_effective, card)
    _check_destinations(home, all_writes, paths)

    cascaded_previews = [
        {
            'id': cid,
            'scope': c['scope'],
            'from_revision': cards[cid]['revision'],
            'to_revision': c['revision'],
            'depends_on': list(c.get('depends_on', [])),
        }
        for cid, c in sorted(cascaded.items())
    ]

    report: dict[str, object] = {
        'base_head': head,
        'applied': False,
        'cascade_deps': bool(cascade_deps),
        'changes': change_previews,
        'unchanged': sorted(u for u in unchanged if u not in cascaded),
        'affected_dependents': affected_dependents,
        'cascaded': cascaded_previews,
        'total_writes': len(all_writes),
    }

    if apply is None:
        return report

    vcs.require_owner(home)
    vcs.verify(home, state=ctx['state'])
    if not all_writes:
        return report

    res = store._write(home, all_writes, [], 'normalize', paths)
    report.update(applied=True, commit=res['commit'], ids=res['ids'])
    return report


def write_draft_template(home: Path, mode: str, cid: str, dest: Path | str | None = None) -> dict:
    """Generate a 3+1 skeleton draft template for `ww create --template` or `ww edit --template`."""
    from . import layout, policy, store
    home = Path(home)
    cid = slug(cid)
    if mode == 'create':
        draft = {
            'scope': '' if policy.mode(home) == 'personal' else 'global',
            'category': '03',
            'tier': 'medium',
            'subject': 'domain/topic',
            'title': '核心对象：明确结论',
            'body': layout.CARD_BODY_TEMPLATE.strip(),
        }
        if dest is None or str(dest) == '-':
            return {'id': cid, 'mode': 'create', 'draft': draft}
        out = _validate_external_path(home, Path(dest), must_exist=False)
        atomic(out, json.dumps(draft, ensure_ascii=False, indent=2) + '\n')
        out.chmod(0o600)
        return {'id': cid, 'mode': 'create', 'template': str(out)}
    if mode == 'edit':
        cards = store.snapshot(home)[0]
        old = cards.get(cid)
        if not old or old['category'] == '01':
            raise ValueError('Use the separate profile command for identity fields')
        draft = dict(diagnose_card(old)['proposed'], tier=old['tier'])
        if dest is None or str(dest) == '-':
            return {'id': cid, 'mode': 'edit', 'draft': draft}
        out = _validate_external_path(home, Path(dest), must_exist=False)
        if out.suffix.lower() == '.md':
            atomic(out, store.card_text(dict(old, **draft)))
        else:
            atomic(out, json.dumps(draft, ensure_ascii=False, indent=2) + '\n')
        out.chmod(0o600)
        return {'id': cid, 'mode': 'edit', 'template': str(out)}
    raise ValueError('Unsupported template mode')


def _cli_handler(home: Path, args) -> dict:
    if sum(bool(path) for path in (args.export_plan, args.plan, args.check_draft)) != 1:
        raise ValueError('Specify exactly one of --check-draft, --export-plan or --plan')
    if args.plan is None and (args.apply is not None or args.cascade_deps):
        raise ValueError('--apply and --cascade-deps require --plan')
    if args.include_history and args.export_plan is None:
        raise ValueError('--include-history requires --export-plan')
    if args.check_draft is not None:
        return check_draft(home, args.check_draft, scope=args.scope)
    if args.export_plan is not None:
        return export_plan(home, args.export_plan, scope=args.scope, include_history=args.include_history)
    if args.scope is not None:
        raise ValueError('--scope requires --check-draft or --export-plan')
    return apply_plan(home, args.plan, apply=args.apply, cascade_deps=args.cascade_deps)


def commands(subparsers) -> None:
    p = subparsers.add_parser(
        'normalize-cards',
        help='Owner-only offline card normalization: --export-plan, read-only --plan preview, or --apply REVIEWED_HEAD',
    )
    p.add_argument('--export-plan', type=Path, metavar='PATH',
                   help='Read-only scan of Brain/ and export normalization draft JSON outside the vault')
    p.add_argument('--scope', help='Scope for --check-draft or filter for --export-plan')
    p.add_argument('--check-draft', type=Path, metavar='PATH',
                   help='Check the format of an external JSON or Markdown card draft, without signing')
    p.add_argument('--include-history', action='store_true',
                   help='Include read-only diagnostics for demoted, superseded and archived cards')
    p.add_argument('--plan', type=Path, metavar='PATH',
                   help='Validate and preview a reviewed normalization plan (read-only unless --apply is set)')
    p.add_argument('--cascade-deps', action='store_true',
                   help='Also update active downstream depends_on pointers to the new upstream revisions in one commit')
    p.add_argument('--apply', metavar='REVIEWED_HEAD',
                   help='Owner only: sign and apply the reviewed plan atomically against this exact 40-hex main HEAD')
    p.set_defaults(handler=_cli_handler)
