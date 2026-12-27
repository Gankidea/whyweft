"""Owner-signed card format and personal-vault boundary."""
from . import normalize, vcs
from .common import atomic

PATH = '99_系统/卡片规范.md'
STANDARD = '# Whyweft · 3+1 v1\n\n主题 domain/topic，标题「对象：结论」。正文依次写结论、依据、适用边界，可补充关联与演进。\n'
AREAS = ('background', 'preferences', 'health', 'ideas')
PERSONAL = STANDARD + '\n个人库。仅在独立授权的个人域内使用，禁止跨域、公开或同步。\n'


def mode(home):
    path = home / 'Brain' / PATH
    if path.is_symlink() or path.parent.is_symlink():
        raise ValueError('Invalid card policy path')
    if not path.exists():
        return 'legacy'
    text = path.read_text()
    if text == PERSONAL:
        return 'personal'
    if text == STANDARD:
        return 'standard'
    raise ValueError('Unknown card policy, check the signed original')


def enforce(home, reviewed_head):
    vcs.verify(home)
    head = vcs.head(home)
    current = mode(home)
    result = dict(head=head, mode=current, applied=False)
    if reviewed_head is None or current != 'legacy':
        return result
    if reviewed_head != head:
        raise ValueError('Review the current main before enforcing card format')
    vcs.require_owner(home)
    path = home / 'Brain' / PATH
    atomic(path, STANDARD)
    try:
        commit = vcs.commit(home, 'Require structured memory cards', [path])
    except Exception:
        if vcs.head(home) == head:
            path.unlink()
        raise
    return dict(head=commit, mode='standard', applied=True)


def validate(card, policy):
    if policy == 'personal' and card['scope'] not in AREAS:
        raise ValueError('Expected a personal area')
    normalize.require_content(card)
    if policy != 'legacy':
        issues = normalize.format_warnings(card)
        if issues:
            raise ValueError('Check card format before signing: ' + ', '.join(issues))
