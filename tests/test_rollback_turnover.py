"""回退旧版后的接力复查、原单号重试留痕与停借农具撤下。

覆盖任务叙述的五条约束：

1. 回滚后按旧版清理时长裁决新报价；
2. 新版已生效借单在回滚后仍按其签发时的保护时段占住交接；
3. 原单号重试返回排位版号与原单版号，且不覆盖已发回执；
4. 报修停借的农具（含在新版修订上登记的 block）回滚后仍不进倒排与排位；
5. 跨身份的借单同样占住公共交接时段。
"""

import os
import sys
from pathlib import Path

from toolturn.domain import ROUTE
from toolturn.http_api import dispatch
from toolturn.handoff_plan.service import stored
from toolturn.rollback_turnover import (
    BASE_AT, WINDOW_END, NEW_HOE_CLEANING, OLD_HOE_CLEANING,
    NEW_ORDER_REQUEST, RECHECK_REQUEST, REPAIR_CHECK_REQUEST, READER_NAME,
    borrow_message, walkthrough,
)
from toolturn.desk import principal
from tests import Workspace


def hoe_row(revision, cleaning_min, *, key='turn-hoe', label='轮值锄头'):
    return {
        'key': key,
        'revision': revision,
        'label': label,
        'body': '菜园工具锄头在北区交接，清土后登记下一借用人。',
        'market': 'garden',
        'group': 'north',
        'opens': 1796173200,
        'closes': 1796205600,
        'audience': ['reader', 'reviewer'],
        'tags': ['菜园', '工具', '锄头'],
        'fields': {'tool_type': 'hoe', 'material': 'soil', 'minutes': 180,
                   'cleaning_min': cleaning_min, 'capacity': 1,
                   'handoff': 'north', 'waiting_since': 1796175900},
    }


class TestRollbackTurnover(Workspace):
    def test_walkthrough_matches_every_narrative_clause(self):
        report = walkthrough(self.desk)
        expected = report['expected']

        # 版号线：旧版 1 -> 新版（清理时长 12 -> 30）版 2 -> 回滚生成版 3（恢复自 1）。
        self.assertEqual(report['old_release']['edition'], 1)
        self.assertEqual(report['new_release']['edition'], 2)
        self.assertEqual(report['rollback']['edition'], 3)
        self.assertEqual(report['rollback']['restored_from'], 1)
        self.assertEqual(expected['old_hoe_cleaning_min'], OLD_HOE_CLEANING)
        self.assertEqual(expected['new_hoe_cleaning_min'], NEW_HOE_CLEANING)

        # 新版原单按 30 分钟清理出具，保护到 03:45。
        new_hoe = next(row for row in report['new_order']['rows'] if row['key'] == 'turn-hoe')
        self.assertEqual(report['new_order']['edition'], 2)
        self.assertEqual(new_hoe['edition'], 2)
        self.assertEqual(new_hoe['revision'], 2)
        self.assertEqual(new_hoe['details']['published_cleaning_min'], 30)
        self.assertEqual(new_hoe['details']['clean_until'],
                         WINDOW_END + NEW_HOE_CLEANING * 60)
        self.assertEqual(report['new_order_protected_until'], 1796183100)

        # 回滚后新单号复查：当前排位用旧版 12 分钟清理（行内带当前版号 3、对象修订 1），
        # 但最早可借时刻必须避让新版原单含 30 分钟清理的保护尾。
        recheck = report['recheck']
        self.assertEqual(recheck['edition'], 3)
        self.assertEqual(set(recheck['versions'].values()), {3})
        hoe = report['recheck_hoe']
        self.assertIsNotNone(hoe)
        self.assertEqual(hoe['rank'], 1)
        self.assertEqual(hoe['edition'], 3)
        self.assertEqual(hoe['revision'], 1)
        self.assertEqual(hoe['reason'], 'HANDOFF_FITS')
        self.assertEqual(hoe['details']['listing_revision'], 1)
        self.assertEqual(hoe['details']['published_cleaning_min'], 12)
        self.assertEqual(hoe['details']['opens'], expected['recheck_earliest_open'])
        self.assertEqual(hoe['details']['opens'], 1796183100)
        self.assertEqual(hoe['details']['returns_at'], 1796187300)
        self.assertEqual(hoe['details']['clean_until'], expected['recheck_clean_until'])
        self.assertEqual(hoe['details']['clean_until'], 1796188020)
        # 新报价的清理结束不得早于新版原单的清理结束（杜绝赶在清理结束前交接）。
        self.assertGreaterEqual(hoe['details']['opens'], report['new_order_protected_until'])

        # 报修耙具在回滚后的复查中既不在排位结果里，也没有进入倒排集合。
        self.assertFalse(report['recheck_rake_present'])
        self.assertEqual([row['key'] for row in recheck['rows']], ['turn-hoe'])
        self.assertEqual(recheck['metrics']['indexed'], 1)
        self.assertEqual(recheck['metrics']['considered'], 1)

        # 原单号重试：回执同时标明排位版号（当前回滚版 3）与原单版号（新版 2）。
        retry = report['retry']
        self.assertEqual(retry['request'], NEW_ORDER_REQUEST)
        self.assertEqual(retry['edition'], 3)
        self.assertEqual(retry['ranking_edition'], 3)
        self.assertEqual(retry['order_edition'], 2)
        block = retry['retry']
        self.assertTrue(block['replayed'])
        self.assertTrue(block['receipt_preserved'])
        self.assertFalse(block['overwritten'])
        self.assertEqual(block['ranking_edition'], 3)
        self.assertEqual(block['order_edition'], 2)
        self.assertEqual(block['rank_edition'], 3)
        self.assertEqual(block['original_edition'], 2)
        self.assertEqual(block['ranking']['edition'], 3)
        self.assertEqual(block['order']['edition'], 2)
        # 原单回执全文随回执带回，仍停留在新版裁决。
        original_receipt = block['original_receipt']
        self.assertIs(block['order']['receipt'], original_receipt)
        self.assertEqual(original_receipt['edition'], 2)
        original_hoe = next(row for row in original_receipt['rows'] if row['key'] == 'turn-hoe')
        self.assertEqual(original_hoe['edition'], 2)
        self.assertEqual(original_hoe['details']['published_cleaning_min'], 30)
        self.assertEqual(original_hoe['details']['clean_until'], 1796183100)
        # 重试顶部的排位是回滚版重新计算的结果（旧清理时长、旧对象修订）。
        retry_hoe = next(row for row in retry['rows'] if row['key'] == 'turn-hoe')
        self.assertEqual(retry_hoe['edition'], 3)
        self.assertEqual(retry_hoe['ranking_edition'], 3)
        self.assertEqual(retry_hoe['order_edition'], 2)
        self.assertEqual(retry_hoe['order_revision'], 2)
        self.assertEqual(retry_hoe['revision'], 1)
        self.assertEqual(retry_hoe['details']['published_cleaning_min'], 12)

        # 已发回执在台账中保持原样：版号 2、新版 30 分钟清理时段未被覆盖。
        self.assertEqual(report['preserved_original']['edition'], 2)
        self.assertEqual(report['preserved_original']['turn_hoe_cleaning_min'], 30)
        self.assertEqual(report['preserved_original']['turn_hoe_clean_until'], 1796183100)
        owner = ':'.join((self.reader.market, self.reader.role, READER_NAME))
        with self.desk.store.transaction() as connection:
            saved = stored(connection, owner, NEW_ORDER_REQUEST)
        self.assertIsNotNone(saved)
        self.assertEqual(saved['edition'], 2)
        self.assertEqual(saved['result']['edition'], 2)
        saved_hoe = next(row for row in saved['result']['rows'] if row['key'] == 'turn-hoe')
        self.assertEqual(saved_hoe['details']['clean_until'], 1796183100)

        # 回滚后报修耙具仍从召回与排位撤下。
        repair = report['repair_check']
        self.assertEqual([row['key'] for row in repair['rows']], ['turn-hoe'])
        self.assertEqual(repair['metrics']['indexed'], 1)
        self.assertNotIn('turn-rake', [row['key'] for row in repair['rows']])

    def test_new_edition_order_occupies_handoff_for_another_identity(self):
        # 公共农具由全体轮值管理员共享：A 身份在新版签发的借单，
        # 回滚后 B 身份用新单号复查时同样被该保护时段挡住。
        admin_a = principal('reader', 'rotation-admin-a')
        admin_b = principal('reader', 'rotation-admin-b')
        self.desk.stage({'batch': 'cross-old', 'rows': [hoe_row(1, 12)]})
        self.desk.release({'batch': 'cross-old', 'expected': 0,
                           'aliases': [{'term': '菜园小锄', 'target': '菜园 工具', 'priority': 10}],
                           'at': BASE_AT})
        self.desk.stage({'batch': 'cross-new', 'rows': [hoe_row(2, 30, label='锄头新规')]})
        self.desk.release({'batch': 'cross-new', 'expected': 1,
                           'aliases': [{'term': '菜园小锄', 'target': '菜园 工具', 'priority': 10}],
                           'at': BASE_AT + 150})
        order = self.desk.lookup(borrow_message('cross-order-a', BASE_AT, tool_types=('hoe',)), admin_a)
        self.assertEqual(order['rows'][0]['details']['clean_until'], 1796183100)
        self.desk.restore({'expected': 2, 'target': 1, 'at': BASE_AT + 220})

        other = self.desk.lookup(borrow_message('cross-recheck-b', BASE_AT + 220,
                                                tool_types=('hoe',)), admin_b)
        row = other['rows'][0]
        self.assertEqual(row['edition'], 3)
        self.assertEqual(row['details']['published_cleaning_min'], 12)
        self.assertEqual(row['details']['opens'], 1796183100)
        self.assertEqual(row['details']['clean_until'], 1796188020)

        # B 用 A 的原单号字符串发起调用时，B 名下没有该单号的已发回执，
        # 因此按新请求正常出榜（不产生重试留痕块），版号为回滚后的 3。
        retry_b = self.desk.lookup(borrow_message('cross-order-a', BASE_AT, tool_types=('hoe',)), admin_b)
        self.assertNotIn('retry', retry_b)
        self.assertEqual(retry_b['edition'], 3)

    def test_same_edition_retry_keeps_refresh_semantics_without_provenance_block(self):
        # 未发生版号更替时，原有的同键重试/授权刷新语义保持不变。
        self.install_catalog()
        question = self.case['normal']
        first = self.desk.lookup(question, self.reader)
        again = self.desk.lookup(question, self.reader)
        self.assertNotIn('retry', again)
        self.assertEqual(again, first)

        target = first['rows'][0]['key']
        self.desk.update({'event': 'access-narrowed-rollback-test', 'kind': 'access',
                          'target': target, 'revision': 1, 'at': self.at,
                          'data': {'roles': ['reviewer']}})
        refreshed = self.desk.lookup(question, self.reader)
        self.assertNotIn('retry', refreshed)
        self.assertNotIn(target, {row['key'] for row in refreshed['rows']})

    def test_retry_provenance_survives_http_dispatch(self):
        token = 'reader-token-rollback'
        old = os.environ.get('SERVICE_READER_TOKEN')
        os.environ['SERVICE_READER_TOKEN'] = token
        http_reader = principal('reader', 'http-reader')
        try:
            self.desk.stage({'batch': 'http-old', 'rows': [hoe_row(1, 12)]})
            self.desk.release({'batch': 'http-old', 'expected': 0,
                               'aliases': [{'term': '菜园小锄', 'target': '菜园 工具', 'priority': 10}],
                               'at': BASE_AT})
            self.desk.stage({'batch': 'http-new', 'rows': [hoe_row(2, 30, label='锄头新规')]})
            self.desk.release({'batch': 'http-new', 'expected': 1,
                               'aliases': [{'term': '菜园小锄', 'target': '菜园 工具', 'priority': 10}],
                               'at': BASE_AT + 150})
            message = borrow_message('http-order-1', BASE_AT, tool_types=('hoe',))
            first = self.desk.lookup(message, http_reader)
            self.assertEqual(first['edition'], 2)
            self.desk.restore({'expected': 2, 'target': 1, 'at': BASE_AT + 220})

            status, answer = dispatch(self.desk, 'POST', ROUTE, message,
                                      authorization=f'Bearer {token}')
            self.assertEqual(status, 200)
            self.assertEqual(answer['edition'], 3)
            self.assertEqual(answer['retry']['ranking_edition'], 3)
            self.assertEqual(answer['retry']['order_edition'], 2)
            self.assertTrue(answer['retry']['receipt_preserved'])
            self.assertEqual(answer['retry']['original_receipt']['edition'], 2)
        finally:
            if old is None:
                os.environ.pop('SERVICE_READER_TOKEN', None)
            else:
                os.environ['SERVICE_READER_TOKEN'] = old

    def test_blocked_tool_absent_from_inverted_recall_after_rollback(self):
        from toolturn.rotation_editions.service import head
        from toolturn.borrower_intake.service import prepare
        from toolturn.lending_queue.service import retrieve
        from toolturn.checkout_events.service import snapshot
        from toolturn.primitives import RequestFrame

        walkthrough(self.desk)
        message = borrow_message(REPAIR_CHECK_REQUEST, BASE_AT + 260)
        with self.desk.store.transaction() as tx:
            edition = head(tx)
            live = snapshot(tx, edition, message['at'])
            frame = RequestFrame.read(message, principal('reader', 'recall-check'))
            terms = prepare(frame, edition)
            supply = retrieve(terms, edition, frame, live)
        keys = {hit.row['key'] for hit in supply.hits}
        self.assertNotIn('turn-rake', keys)
        self.assertIn('turn-hoe', keys)
        self.assertEqual(supply.pool_size, 1)
        self.assertEqual(sum(supply.route_counts.values()), 3)

    def test_cli_file_sequence_reports_edition_provenance_and_keeps_receipt(self):
        import json
        import subprocess

        root = self.path.parent
        inbox = root / 'cli-inputs'
        inbox.mkdir()
        env = {**os.environ, 'PYTHONPATH': str(Path(__file__).resolve().parents[1] / 'src'),
               'PYTHONDONTWRITEBYTECODE': '1'}

        def write(name, payload):
            path = inbox / name
            path.write_text(json.dumps(payload, ensure_ascii=False), encoding='utf-8')
            return path

        def cli(*args):
            completed = subprocess.run(
                [sys.executable, '-m', 'toolturn', '--db', str(self.path), *args],
                cwd=Path(__file__).resolve().parents[1], env=env,
                capture_output=True, text=True, check=True)
            return json.loads(completed.stdout)

        old_feed = {'batch': 'cli-old', 'rows': [hoe_row(1, OLD_HOE_CLEANING, label='锄头旧规')]}
        new_feed = {'batch': 'cli-new', 'rows': [hoe_row(2, NEW_HOE_CLEANING, label='锄头新规')]}
        old_release = {'batch': 'cli-old', 'expected': 0,
                       'aliases': [{'term': '菜园小锄', 'target': '菜园 工具', 'priority': 10}],
                       'at': BASE_AT}
        new_release = {'batch': 'cli-new', 'expected': 1,
                       'aliases': [{'term': '菜园小锄', 'target': '菜园 工具', 'priority': 10}],
                       'at': BASE_AT + 150}
        order = borrow_message('cli-order-1', BASE_AT, tool_types=('hoe',))
        recheck = borrow_message('cli-recheck-2', BASE_AT + 220, tool_types=('hoe',))
        rollback = {'expected': 2, 'target': 1, 'at': BASE_AT + 220}

        cli('import', '--input', str(write('old-feed.json', old_feed)))
        self.assertEqual(cli('publish', '--input', str(write('old-release.json', old_release)))['edition'], 1)
        cli('import', '--input', str(write('new-feed.json', new_feed)))
        self.assertEqual(cli('publish', '--input', str(write('new-release.json', new_release)))['edition'], 2)
        issued = cli('pair-borrow', '--input', str(write('order.json', order)))
        self.assertEqual(issued['edition'], 2)
        self.assertEqual(issued['rows'][0]['details']['clean_until'], 1796183100)
        self.assertEqual(cli('rollback', '--input', str(write('rollback.json', rollback)))['edition'], 3)

        again = cli('pair-borrow', '--input', str(write('recheck.json', recheck)))
        self.assertEqual(again['rows'][0]['details']['opens'], 1796183100)
        self.assertEqual(again['rows'][0]['details']['published_cleaning_min'], 12)

        retry = cli('pair-borrow', '--input', str(write('order-retry.json', order)))
        self.assertEqual(retry['edition'], 3)
        self.assertEqual(retry['retry']['ranking_edition'], 3)
        self.assertEqual(retry['retry']['order_edition'], 2)
        self.assertTrue(retry['retry']['receipt_preserved'])
        self.assertEqual(retry['retry']['original_receipt']['edition'], 2)

        with self.desk.store.transaction() as connection:
            saved = stored(connection, 'garden:reader:local-console', 'cli-order-1')
        self.assertEqual(saved['edition'], 2)
        self.assertEqual(saved['result']['rows'][0]['details']['clean_until'], 1796183100)
