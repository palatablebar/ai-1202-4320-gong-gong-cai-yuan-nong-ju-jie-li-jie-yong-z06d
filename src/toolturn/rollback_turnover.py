"""回滚后的接力复查情景重放。

把任务叙述固化为一条可对账的台账流程：

1. 旧版清单里锄头 ``turn-hoe`` 的清理时长为 12 分钟；
2. 新版把同一把锄头的清理时长改为 30 分钟（对象修订升到 2），并发布版号 2；
3. 轮值管理员用原单号 ``turnover-order-new`` 在新版下取得已发回执，
   该回执按新版 30 分钟清理占住交接时段；
4. 另一件耙具 ``turn-rake`` 在新版修订上登记报修停借（block）；
5. 清单回退到旧版内容（生成版号 3，恢复自版号 1）；
6. 用新单号复查：新报价按旧版 12 分钟清理裁决，但必须避让新版原单
   已经占住的、含 30 分钟清理的保护时段；报修耙具仍不进倒排与排位；
7. 用原单号重试：回执同时标明本次排位版号与原单版号，且已发回执不被覆盖。

``walkthrough`` 只依赖 :class:`toolturn.desk.Desk`，供 ``demo`` 与回归测试共用。
"""

from .handoff_plan.service import stored as stored_receipt
from .desk import principal

BASE_AT = 1796176800          # 2026-12-02 02:00:00 UTC
WINDOW_START = BASE_AT + 300  # 02:05
WINDOW_END = BASE_AT + 4500   # 03:15（借用 70 分钟）
LIST_OPENS = BASE_AT - 3600   # 01:00
LIST_CLOSES = BASE_AT + 28800  # 13:00
WAITING_SINCE = BASE_AT - 900  # 01:45

OLD_HOE_CLEANING = 12
NEW_HOE_CLEANING = 30
RAKE_CLEANING = 14

OLD_EDITION_TARGET = 1
NEW_EDITION = 2
ROLLBACK_EDITION = 3

NEW_ORDER_REQUEST = 'turnover-order-new'
RECHECK_REQUEST = 'turnover-recheck'
REPAIR_CHECK_REQUEST = 'turnover-repair-check'
REPAIR_EVENT = 'turnover-rake-repair'
READER_NAME = 'rotation-admin'

ALIASES = [{'term': '菜园小锄', 'target': '菜园 工具', 'priority': 10}]


def tool_row(key, revision, *, tool_type, cleaning_min, label, tags, handoff='north',
             group='north', audience=('reader', 'reviewer')):
    return {
        'key': key,
        'revision': revision,
        'label': label,
        'body': f'公共菜园接力农具 {key}，{label}；交接后须按本版清理时长清土再登记下一借用人。',
        'market': 'garden',
        'group': group,
        'opens': LIST_OPENS,
        'closes': LIST_CLOSES,
        'audience': list(audience),
        'tags': list(tags),
        'fields': {
            'tool_type': tool_type,
            'material': 'soil',
            'minutes': 180,
            'cleaning_min': cleaning_min,
            'capacity': 1,
            'handoff': handoff,
            'waiting_since': WAITING_SINCE,
        },
    }


def old_shipment():
    return {
        'batch': 'turnover-old-catalog',
        'rows': [
            tool_row('turn-hoe', 1, tool_type='hoe', cleaning_min=OLD_HOE_CLEANING,
                     label='轮值锄头（旧版十二分钟清土）', tags=['菜园', '工具', '锄头']),
            tool_row('turn-rake', 1, tool_type='rake', cleaning_min=RAKE_CLEANING,
                     label='松土耙（旧版清理规程）', tags=['菜园', '工具', '耙具'],
                     handoff='south', group='south'),
        ],
    }


def new_shipment():
    return {
        'batch': 'turnover-new-cleaning',
        'rows': [
            tool_row('turn-hoe', 2, tool_type='hoe', cleaning_min=NEW_HOE_CLEANING,
                     label='轮值锄头（新版三十分钟清土）', tags=['菜园', '工具', '锄头']),
            tool_row('turn-rake', 2, tool_type='rake', cleaning_min=RAKE_CLEANING,
                     label='松土耙（报修前登记修订）', tags=['菜园', '工具', '耙具'],
                     handoff='south', group='south'),
        ],
    }


def borrow_message(request, at, *, tool_types=('hoe', 'rake')):
    return {
        'at': at,
        'request': request,
        'query': '借 菜园小锄',
        'facts': {
            'tool_types': list(tool_types),
            'material': 'soil',
            'start': WINDOW_START,
            'end': WINDOW_END,
            'station': 'north',
            'walk_penalty': 15,
            'borrower': 'gardener-rotation',
        },
        'limit': 6,
    }


def walkthrough(desk):
    """Run the full rollback turnover scenario on ``desk`` and return evidence."""
    reader = principal('reader', READER_NAME)
    owner = ':'.join((reader.market, reader.role, reader.name))

    staged_old = desk.stage(old_shipment())
    old_release = desk.release({'batch': staged_old['batch'], 'expected': 0,
                                'aliases': ALIASES, 'at': BASE_AT})

    staged_new = desk.stage(new_shipment())
    new_release = desk.release({'batch': staged_new['batch'], 'expected': old_release['edition'],
                                'aliases': ALIASES, 'at': BASE_AT + 150})

    # 新版已生效的借单：原单号回执，按新版 30 分钟清理占住时段。
    new_order_message = borrow_message(NEW_ORDER_REQUEST, BASE_AT)
    new_order = desk.lookup(new_order_message, reader)
    new_hoe = next(row for row in new_order['rows'] if row['key'] == 'turn-hoe')
    new_order_protected_until = new_hoe['details']['clean_until']

    # 报修停借登记在新版对象修订上；回滚后这条持续撤回标记仍须生效。
    repair = desk.update({'event': REPAIR_EVENT, 'kind': 'block', 'target': 'turn-rake',
                          'revision': 2, 'at': BASE_AT + 190, 'data': {}})

    rollback = desk.restore({'expected': new_release['edition'],
                             'target': OLD_EDITION_TARGET, 'at': BASE_AT + 220})

    # 回滚后用新单号复查：当前裁决使用旧版清理，同时避让新版原单保护时段。
    recheck = desk.lookup(borrow_message(RECHECK_REQUEST, BASE_AT + 220), reader)
    recheck_hoe = next((row for row in recheck['rows'] if row['key'] == 'turn-hoe'), None)
    recheck_rake = next((row for row in recheck['rows'] if row['key'] == 'turn-rake'), None)

    # 用原单号重试：排位按回滚后的当前版重新计算，原单回执原样保留并标注版号。
    retry = desk.lookup(new_order_message, reader)

    # 回滚后再次复查报修耙具，确认它没有回到倒排集合或排位结果。
    repair_check = desk.lookup(borrow_message(REPAIR_CHECK_REQUEST, BASE_AT + 260), reader)

    with desk.store.transaction() as connection:
        preserved = stored_receipt(connection, owner, NEW_ORDER_REQUEST)
    preserved_summary = None
    if preserved is not None:
        preserved_summary = {
            'edition': preserved['edition'],
            'signal_head': preserved['signal_head'],
            'question': preserved['question'],
            'turn_hoe_clean_until': next(
                row['details']['clean_until']
                for row in preserved['result']['rows'] if row['key'] == 'turn-hoe'),
            'turn_hoe_cleaning_min': next(
                row['details']['published_cleaning_min']
                for row in preserved['result']['rows'] if row['key'] == 'turn-hoe'),
        }

    return {
        'base_at': BASE_AT,
        'old_release': old_release,
        'new_release': new_release,
        'new_order': new_order,
        'new_order_protected_until': new_order_protected_until,
        'repair_event': repair,
        'rollback': rollback,
        'recheck': recheck,
        'recheck_hoe': recheck_hoe,
        'recheck_rake_present': recheck_rake is not None,
        'retry': retry,
        'repair_check': repair_check,
        'preserved_original': preserved_summary,
        'expected': {
            'old_edition': OLD_EDITION_TARGET,
            'new_edition': NEW_EDITION,
            'rollback_edition': ROLLBACK_EDITION,
            'old_hoe_cleaning_min': OLD_HOE_CLEANING,
            'new_hoe_cleaning_min': NEW_HOE_CLEANING,
            'new_order_protected_until': WINDOW_END + NEW_HOE_CLEANING * 60,
            'recheck_earliest_open': WINDOW_END + NEW_HOE_CLEANING * 60,
            'recheck_clean_until': WINDOW_END + NEW_HOE_CLEANING * 60 + 4200
                                   + OLD_HOE_CLEANING * 60,
        },
    }
