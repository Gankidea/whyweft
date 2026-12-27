"""Run a complete synthetic handoff in an ephemeral signed vault."""
from datetime import date
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def demo():
    with tempfile.TemporaryDirectory(prefix='whyweft-demo-') as temp:
        root = Path(temp).resolve()
        vault, key = root / 'demo', root / 'ephemeral'
        env = dict(os.environ, WHYWEFT_OWNER_KEY=str(key), PYTHONDONTWRITEBYTECODE='1')
        subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-f', key, '-N', '',
                        '-C', 'synthetic-demo'], check=True)

        def run(*args, data=None):
            proc = subprocess.run([sys.executable, '-m', 'whyweft', '--home', vault, *args],
                                  env=env, cwd=Path(__file__).resolve().parent, check=True,
                                  input=json.dumps(data or {}), text=True, stdout=subprocess.PIPE)
            return json.loads(proc.stdout)

        print('Whyweft · 合成演示，使用临时库和一次性签名密钥。', flush=True)
        run('init', '--device', 'demo')
        exchange = root / 'exchange'
        day = date.today().isoformat()
        run('first-weave', 'first', '--scope', 'orders', '--since', day, '--output', exchange)
        sample = {'project': 'orders', 'subject': 'payment/dedup', 'category': '03',
                  'title': '订单回调：按订单号去重', 'created_at': day, 'tier': 'medium',
                  'source': 'spec4', 'summary': '## 结论\n按订单号去重。\n## 依据\n订单规范 spec4。\n## 适用边界\n每单只付款一次。'}
        for tool in ('codex', 'claude'):
            (exchange / tool / 'summaries.jsonl').write_text(json.dumps(sample))
        report = run('collect-import', 'first', '--output', exchange)
        assert report['duplicates'] == 1
        cid = report['candidates'][0]['id']
        main = run('publish-import', 'first', cid)
        card = main['ids'][0]
        print('① 两份历史摘要来自同一证据，审核后只保存一条。')
        event = run('call', 'codex', 'orders', 'submit', data={
            'target': card, 'base': 1, 'stage': 'test', 'task': 'split-payment',
            'subject': 'payment/dedup', 'category': '03', 'title': '回调去重：改用支付事件 ID',
            'body': '## 结论\n改按支付事件 ID 去重。\n## 依据\n分批付款用例 T24 失败。\n## 适用边界\n支持分批付款的订单。', 'sources': ['T24']})
        brief = run('call', 'workbuddy', 'orders', 'open', data={'text':'回调'})
        print('② WorkBuddy 在同一项目接续')
        print('  已审核   ', brief['approved'][0]['summary'])
        print('  未核实   ', brief['pending'][0]['summary'])
        assert not run('call', 'claude', 'other', 'open')['pending']
        print('③ 另一项目看不到这条提案。')
        run('approve', event['id'])
        print('④ 模拟本人签署后的 v2', run('show', card)['body'])
        run('restore', card, main['commit'])
        print('⑤ 通过反向提交产生 v3', run('show', card)['body'])
        print('⑥ 已生成', run('daily')['report'], '。演示结束后临时库自动清除。')


if __name__ == '__main__':
    demo()
