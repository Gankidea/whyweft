"""Owner-only reading copies (1:1 mirror of Brain global/projects). No writes to Brain or grants."""
import hashlib
import os
import re
import stat
from pathlib import Path
from unicodedata import normalize

from . import api, layout, normalize as card_norm, search, store, vcs
from .common import atomic
from .layout import FOLDERS, SCOPE_ROOTS

INDEX = 'README.md'
PLAN = '原件迁移预览.md'


def _plain(text):
    return re.sub(r'([\`*_\[\]<>!|~&])', r'\\\1', ' '.join(text.split()))


def _page(card, usable):
    title = layout.display_title(card)
    group = layout.GROUP_BY_CODE[card['category']]
    scope, cid = card['scope'], card['id']
    rel_path = layout.group_path(card)
    body = card['body'].strip()
    if card_norm.extract_sections(body).get('结论', '').strip():
        excerpt = card_norm.extract_summary(body, 180)
    else:
        excerpt = ' '.join(body.split())
        if len(excerpt) > 100:
            excerpt = excerpt[:100] + '…'
    status = '检索有效' if usable else '待复核，勿作当前依据'
    lines = [f'# {_plain(title)}', '', f"**{status}** · `{cid}@{card['revision']}` · {card['created_at']}",
             '', '## 摘要', '', '原文摘录　' + _plain(excerpt), '', '## 正文', '']
    lines.extend('    ' + line if line else '' for line in body.split('\n'))
    lines.extend(['', '## 依据', ''])
    lines.extend('- ' + _plain(s) for s in (card.get('sources') or ['原件未列独立来源']))
    lines.extend(['', '## 适用边界', '', f"- 范围　`{scope}` · {group} · {card['category']}",
                  '- 主题　' + _plain(card['subject']),
                  '- 依赖　' + ('、'.join(card.get('depends_on', [])) or '未列出'),
                  '- 复核日　' + (card.get('review_due') or '未指定'),
                  '- 有效期至　' + (card.get('valid_until') or '未指定'), '',
                  '本机阅读副本，勿直接编辑。使用前按编号和版本复核。', ''])
    return rel_path, '\n'.join(lines)


def _managed_v1(path, text):
    name = normalize('NFC', path.parent.name + '/' + path.name)
    digest = hashlib.sha256((name + '\0' + text).encode()).hexdigest()
    return f'<!-- Whyweft reading v1 {digest} -->\n' + text


def _managed(path, text, root=None):
    rel = path.relative_to(root).as_posix() if root is not None else (path.parent.name + '/' + path.name)
    name = normalize('NFC', rel)
    digest = hashlib.sha256((name + '\0' + text).encode()).hexdigest()
    return f'<!-- Whyweft reading v2 {digest} -->\n' + text


def _old(path, root=None):
    if path.is_symlink():
        raise ValueError('Unexpected reading copy link')
    if not path.exists():
        return None
    info = path.stat()
    limit = 16777216 if path.name in (INDEX, PLAN) else 524288
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid()
            or info.st_mode & 0o077 or info.st_size > limit):
        raise ValueError('Unexpected reading copy file')
    raw = path.read_bytes().decode()
    body = raw.partition('\n')[2]
    if raw != _managed(path, body, root=root) and raw != _managed_v1(path, body):
        raise ValueError('Keep manual edits outside the managed reading copies')
    return raw


def _check_private_dir(directory: Path):
    if directory.is_symlink():
        raise ValueError('Unexpected reading directory link')
    if directory.exists():
        s = directory.stat()
        if not stat.S_ISDIR(s.st_mode) or s.st_uid != os.getuid() or s.st_mode & 0o077:
            raise ValueError('Expected private reading directory')


def _ensure_reading_parents(root: Path, dest: Path):
    cur = root
    for part in dest.parent.relative_to(root).parts:
        cur = cur / part
        _check_private_dir(cur)
        if not cur.exists():
            cur.mkdir(mode=0o700)


def _walk_existing_reading_tree(root: Path):
    """Return existing subdirs and managed card files under V2 and legacy V1.6 roots."""
    managed_roots = [root / name for name in (*SCOPE_ROOTS, *FOLDERS.values())]
    subdirs: list[Path] = []
    existing_pages: list[Path] = []
    for base in managed_roots:
        _check_private_dir(base)
        if not base.exists():
            continue
        subdirs.append(base)
        for walk_root, dirnames, filenames in os.walk(base, topdown=True, followlinks=False):
            wp = Path(walk_root)
            for dname in dirnames:
                dp = wp / dname
                _check_private_dir(dp)
                subdirs.append(dp)
            for fname in filenames:
                if '__' in fname and fname.endswith('.md'):
                    existing_pages.append(wp / fname)
    return subdirs, existing_pages


def refresh(home, *, automatic=False, snapshot=None, db=None):
    root = home / '记忆'
    readme = root / INDEX
    plan = root / PLAN
    if root.is_symlink():
        raise ValueError('Unexpected reading directory link')
    if automatic and not readme.exists() and not plan.exists():
        return
    ctx = api.check_read_access(home)
    heads, day = vcs._heads(home), store.now()
    stamp = f"<!-- {heads['main']} {vcs.stamp(home, heads=heads)} {day} -->"
    previous_readme = _old(readme, root=root)
    previous_plan = _old(plan, root=root)
    if (automatic and snapshot is None and previous_readme and previous_plan
            and previous_readme.splitlines()[1:2] == [stamp]
            and previous_plan.splitlines()[1:2] == [stamp]):
        return
    if snapshot is None:
        snapshot = store.snapshot(home, ctx=ctx)
    cards, paths = snapshot[:2]
    if db is None:
        db = store.database(home, snapshot=snapshot, ctx=ctx)
    files: dict[Path, str] = {}
    review = 0
    scoped_rows: dict[str, dict[str, list[str]]] = {}
    due, validity, moving = [], {}, set()
    with search.open_reader(db) as conn:
        for cid, card in cards.items():
            if card['status'] != 'active' or card['category'] not in layout.GROUP_BY_CODE:
                continue
            visible = search.get(db, card['scope'], cid, card['revision'], today=day,
                                 conn=conn, validity=validity)
            usable = bool(visible and not visible.get('pending'))
            review += int(not usable)
            rel_path, text = _page(card, usable)
            dest = root / rel_path
            files[dest] = _managed(dest, text, root=root)
            source = paths[cid].relative_to(home).as_posix()
            target = rel_path.as_posix()
            if source != 'Brain/' + target:
                moving.add(paths[cid])
            state = '有效' if usable else '待复核'
            if not usable:
                if (card.get('valid_until') or '9999') <= day:
                    reason = '有效期已过，核实新证据或提请归档'
                elif (card.get('review_due') or '9999') <= day:
                    reason = '复核日已到，重新验证后再提修订'
                else:
                    reason = '检查依赖和来源版本'
                due.append(f"- [{_plain(layout.display_title(card))}]({target}) · {reason}")
            folder = FOLDERS[layout.GROUP_BY_CODE[card['category']]]
            scoped_rows.setdefault(card['scope'], {}).setdefault(folder, []).append(
                f"- [{_plain(layout.display_title(card))}]({target}) · {state} · "
                f"`{cid}@{card['revision']}`\n  - 原件　`{source}`\n"
                f"  - {'拟迁至' if paths[cid] in moving else '已归位'}　`Brain/{target}`"
            )
    count = sum(len(links) for groups in scoped_rows.values() for links in groups.values())
    index = [stamp, '# 记忆目录与原件迁移预览', '', f'检索日 {day} UTC · 共 {count} 条 · 待复核 {review} 条',
             '', f"原件主线 `{heads['main']}` · 待迁移 {len(moving)} 条",
             '', '仅供本人阅读。本目录与 `Brain/` 的 `global/` 与 `projects/<scope>/` 分层 1:1 镜像。'
             '先更新所有同步设备，再由本人核对并签署。禁止直接搬动。',
             '保留原件编号、范围、版本、来源与正文。摘要为开头摘录。待复核条目不作为当前依据。',
             '', '## 使用与更新', '',
             '- 平时打开本目录（`记忆/README.md`）。Brain 存放签名原件和历史，原目录继续由系统维护。请勿手动删改或搬迁。',
             '- 先查同一主题。无新增信息时不提交，例行成功、闲聊和重复进度不留存。',
             '- 有新证据时，先核对原件编号和版本，说明原结论、变化、依据和适用条件，交本人审核。',
             '- 超期后先验证。仍有效则提请续审，已被取代则提请归档，证据不足则保留待复核。',
             '', '## 待复核', '', *(sorted(due) or ['无']), '',
             '## 迁移后仅余默认索引的旧目录', '', '本人核对 compact-layout 预览后方可签署清理。', '',
             *(['- ' + _plain(d) for d in layout.unused_indexes(home / 'Brain', moving)] or ['无']),
             '', '## 原件与拟迁路径', '']
    if not scoped_rows:
        index.extend(['暂无记录', ''])
    for scope in sorted(scoped_rows, key=lambda s: (s != 'global', s)):
        scope_label = '全局共享（global）' if scope == 'global' else f'项目 {scope}'
        scope_total = sum(len(v) for v in scoped_rows[scope].values())
        index.extend([f'### {scope_label}（{scope_total} 条）', ''])
        for folder in FOLDERS.values():
            links = scoped_rows[scope].get(folder)
            if links:
                index.extend([f'#### {folder}（{len(links)} 条）', '', *sorted(links), ''])
    index_body = '\n'.join(index)
    files[readme] = _managed(readme, index_body, root=root)
    files[plan] = _managed(plan, index_body, root=root)
    identities = {normalize('NFC', str(p)).casefold() for p in files}
    if (len(identities) != len(files)
            or len(files[readme].encode()) > 16777216
            or len(files[plan].encode()) > 16777216):
        raise ValueError('Reading copy collision or oversized index')
    _check_private_dir(root)
    for dest in files:
        if dest in (readme, plan):
            continue
        cur = root
        for part in dest.parent.relative_to(root).parts:
            cur = cur / part
            _check_private_dir(cur)
    existing_subdirs, existing_pages = _walk_existing_reading_tree(root)
    stale = {}
    for path in existing_pages:
        if path not in files:
            old = _old(path, root=root)
            if normalize('NFC', str(path)).casefold() in identities:
                for dest in files:
                    if dest.exists() and dest.samefile(path):
                        raise ValueError('Review case-only rename before refreshing')
            stale[path] = old
    before = {p: _old(p, root=root) for p in files}
    changed = {p: text for p, text in files.items() if before[p] != text}
    root.mkdir(mode=0o700, exist_ok=True)
    for p, text in changed.items():
        if p in (readme, plan):
            continue
        _ensure_reading_parents(root, p)
        if _old(p, root=root) != before[p]:
            raise ValueError('Reading copy changed during refresh')
        atomic(p, text)
    for p, old in stale.items():
        if _old(p, root=root) != old:
            raise ValueError('Reading copy changed during refresh')
        p.unlink()
    prune_dirs = set(existing_subdirs) | {p.parent for p in stale}
    for d in list(prune_dirs):
        cur = d.parent
        while cur != root and cur.is_relative_to(root):
            prune_dirs.add(cur)
            cur = cur.parent
    for directory in sorted(prune_dirs, key=lambda p: -len(p.parts)):
        if directory.exists() and directory.is_dir() and not directory.is_symlink() and not any(directory.iterdir()):
            directory.rmdir()
    # Publish the refresh stamps only after stale pages have actually gone.
    for idx_file, prev_val in ((readme, previous_readme), (plan, previous_plan)):
        if idx_file in changed:
            if _old(idx_file, root=root) != prev_val:
                raise ValueError('Reading index changed during refresh')
            atomic(idx_file, changed[idx_file])
    return dict(cards=count, review=review, written=len(changed), removed=len(stale))
