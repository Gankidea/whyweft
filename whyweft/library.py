"""Owner-only reading copies. No writes to Brain or grants."""
import hashlib
import os
import re
import stat
from unicodedata import normalize

from . import api, layout, search, store, vcs
from .common import atomic
from .layout import FOLDERS

PLAN = '原件迁移预览.md'


def _plain(text):
    return re.sub(r'([\`*_\[\]<>!|~&])', r'\\\1', ' '.join(text.split()))


def _page(card, usable):
    title = layout.display_title(card)
    group = layout.GROUP_BY_CODE[card['category']]
    scope, cid = card['scope'], card['id']
    filename = layout.group_path(card).name
    body = card['body'].strip()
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
    return FOLDERS[group], filename, '\n'.join(lines)


def _managed(path, text):
    name = normalize('NFC', path.parent.name + '/' + path.name)
    digest = hashlib.sha256((name + '\0' + text).encode()).hexdigest()
    return f'<!-- Whyweft reading v1 {digest} -->\n' + text


def _old(path):
    if path.is_symlink():
        raise ValueError('Unexpected reading copy link')
    if not path.exists():
        return None
    info = path.stat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid()
            or info.st_mode & 0o077 or info.st_size > (16777216 if path.name == PLAN else 524288)):
        raise ValueError('Unexpected reading copy file')
    raw = path.read_bytes().decode()
    if raw != _managed(path, raw.partition('\n')[2]):
        raise ValueError('Keep manual edits outside the managed reading copies')
    return raw


def refresh(home, *, automatic=False, snapshot=None, db=None):
    root = home / '记忆'
    plan = root / PLAN
    if root.is_symlink():
        raise ValueError('Unexpected reading directory link')
    if automatic and not plan.exists():
        return
    ctx = api.check_read_access(home)
    heads, day = vcs._heads(home), store.now()
    stamp = f"<!-- {heads['main']} {vcs.stamp(home, heads=heads)} {day} -->"
    previous = _old(plan)
    if automatic and snapshot is None and previous and previous.splitlines()[1:2] == [stamp]:
        return
    if snapshot is None:
        snapshot = store.snapshot(home, ctx=ctx)
    cards, paths = snapshot[:2]
    if db is None:
        db = store.database(home, snapshot=snapshot, ctx=ctx)
    files = {}
    review = 0
    rows = {group: [] for group in FOLDERS.values()}
    due, validity, moving = [], {}, set()
    with search.open_reader(db) as conn:
        for cid, card in cards.items():
            if card['status'] != 'active' or card['category'] not in layout.GROUP_BY_CODE:
                continue
            visible = search.get(db, card['scope'], cid, card['revision'], today=day,
                                 conn=conn, validity=validity)
            usable = bool(visible and not visible.get('pending'))
            review += int(not usable)
            folder, name, text = _page(card, usable)
            dest = root / folder / name
            files[dest] = _managed(dest, text)
            source = paths[cid].relative_to(home).as_posix()
            target = dest.relative_to(root).as_posix()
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
            rows[folder].append(f"- [{_plain(layout.display_title(card))}]({target}) · {state} · "
                                f"`{cid}@{card['revision']}`\n  - 原件　`{source}`\n  - {'拟迁至' if paths[cid] in moving else '已归位'}　`Brain/{target}`")
    count = sum(map(len, rows.values()))
    index = [stamp, '# 记忆目录与原件迁移预览', '', f'检索日 {day} UTC · 共 {count} 条 · 待复核 {review} 条',
             '', f"原件主线 `{heads['main']}` · 待迁移 {len(moving)} 条",
             '', '仅供本人阅读。下列链接指向本机副本。先更新所有同步设备，再由本人核对并签署。禁止直接搬动。',
             '保留原件编号、范围、版本、来源与正文。摘要为开头摘录。待复核条目不作为当前依据。',
             '', '## 使用与更新', '',
             '- 平时打开本目录。Brain 存放签名原件和历史，原目录继续由系统维护。请勿手动删改或搬迁。',
             '- 先查同一主题。无新增信息时不提交，例行成功、闲聊和重复进度不留存。',
             '- 有新证据时，先核对原件编号和版本，说明原结论、变化、依据和适用条件，交本人审核。',
             '- 超期后先验证。仍有效则提请续审，已被取代则提请归档，证据不足则保留待复核。',
             '', '## 待复核', '', *(sorted(due) or ['无']), '',
             '## 迁移后仅余默认索引的旧目录', '', '本人核对 compact-layout 预览后方可签署清理。', '',
             *(['- ' + _plain(d) for d in layout.unused_indexes(home / 'Brain', moving)] or ['无']),
             '', '## 原件与拟迁路径', '']
    for group, links in rows.items():
        index.extend([f'### {group}（{len(links)} 条）', '', *(sorted(links) or ['暂无记录']), ''])
    files[plan] = _managed(plan, '\n'.join(index))
    identities = {normalize('NFC', str(p)).casefold() for p in files}
    if len(identities) != count + 1 or len(files[plan].encode()) > 16777216:
        raise ValueError('Reading copy collision or oversized index')
    dirs = [root] + [root / folder for folder in FOLDERS.values()]
    for directory in dirs:
        if directory.is_symlink():
            raise ValueError('Unexpected reading directory link')
        if directory.exists():
            s = directory.stat()
            if not stat.S_ISDIR(s.st_mode) or s.st_uid != os.getuid() or s.st_mode & 0o077:
                raise ValueError('Expected private reading directory')
    stale = {}
    for directory in dirs[1:]:
        for path in directory.glob('*__*.md'):
            if path not in files:
                old = _old(path)
                if normalize('NFC', str(path)).casefold() in identities:
                    for dest in files:
                        if dest.exists() and dest.samefile(path):
                            raise ValueError('Review case-only rename before refreshing')
                stale[path] = old
    before = {p: _old(p) for p in files}
    changed = {p: text for p, text in files.items() if before[p] != text}
    root.mkdir(mode=0o700, exist_ok=True)
    for folder, links in rows.items():
        if links:
            (root / folder).mkdir(mode=0o700, exist_ok=True)
    for p, text in changed.items():
        if p == plan:
            continue
        if _old(p) != before[p]:
            raise ValueError('Reading copy changed during refresh')
        atomic(p, text)
    for p, old in stale.items():
        if _old(p) != old:
            raise ValueError('Reading copy changed during refresh')
        p.unlink()
    if previous:
        for directory in dirs[1:]:
            if directory.exists() and not any(directory.iterdir()):
                directory.rmdir()
    # Publish the refresh stamp only after stale pages have actually gone.
    if plan in changed:
        if _old(plan) != previous:
            raise ValueError('Reading index changed during refresh')
        atomic(plan, changed[plan])
    return dict(cards=count, review=review, written=len(changed), removed=len(stale))
