from collections import defaultdict
from itertools import groupby
from operator import itemgetter

from ..primitives import Problem


def apply_changes(previous, incoming):
    rows, removed, rights = {}, previous.tombstones.copy(), previous.scoped.copy()
    pending = [(ref,0,row) for ref,row in previous.rows.items()]
    pending.extend((row['key'],1,row) for row in incoming)
    edits, duplicates = [], []
    for ref, events in groupby(sorted(pending,key=lambda item:item[:2]),key=itemgetter(0)):
        chain = list(events)
        live = chain[0][2] if chain[0][1] == 0 else None
        kind, next_row = chain[-1][1:]
        if kind == 0:
            rows[ref] = live
            continue
        barrier = removed.get(ref,0)
        highest = max(barrier,live['revision'] if live else 0)
        if next_row['revision'] <= highest:
            if next_row == live or (next_row['withdraw'] and barrier == next_row['revision']):
                duplicates.append(ref)
                if live:
                    rows[ref] = live
                continue
            error = 'STALE_SOURCE_REVISION' if highest > next_row['revision'] else 'EDITION_RECORD_CONFLICT'
            raise Problem(error,ref,409)
        edits.append(ref)
        if next_row['withdraw']:
            removed[ref] = next_row['revision']
            rights.pop(ref,None)
        else:
            rows[ref] = next_row
            rights[ref] = next_row['audience']
    return rows,removed,rights,edits,duplicates


def recover_rows(active, archive):
    reopened = {}
    restrictions = {ref: frozenset(roles) for ref,roles in active.scoped.items()}
    for ref, previous in sorted(archive.rows.items()):
        if active.tombstones.get(ref,0) >= previous['revision']:
            continue
        prior = frozenset(previous['audience'])
        enforced = restrictions.get(ref,prior)
        if 'all' in prior:
            audience = enforced
        elif 'all' in enforced:
            audience = prior
        else:
            audience = prior.intersection(enforced)
        reopened[ref] = dict(previous,audience=sorted(audience))
    return reopened,dict(active.tombstones),dict(active.scoped)


def turn_budget(record):
    metadata = record['fields']
    window = min(metadata['minutes'], (record['closes']-record['opens'])//60)
    return max(0,window-metadata['cleaning_min'])


def summarize_change(before, after):
    lending_points = defaultdict(dict)
    tightened, unavailable = [], []
    for asset, rotation in sorted(after.items()):
        tools = rotation['fields']
        usable = turn_budget(rotation)
        if not tools['capacity'] or not usable:
            unavailable.append(asset)
        else:
            library = lending_points[tools['handoff']]
            available = library.setdefault(tools['tool_type'],[])
            available.append({'asset': asset, 'use_minutes': usable, 'simultaneous_loans': tools['capacity'],
                              'queued_since': tools['waiting_since']})
        if asset in before:
            last = before[asset]
            if turn_budget(last) > usable or last['fields']['capacity'] > tools['capacity']:
                tightened.append({'tool': asset, 'use_minutes': usable, 'old_use_minutes': turn_budget(last),
                                  'slots_remaining': tools['capacity']})
    for inventory in lending_points.values():
        for order in inventory.values():
            order.sort(key=lambda tool: (tool['queued_since'], -tool['use_minutes'], tool['asset']))
    return {'handoff_capacity': dict(lending_points), 'reduced_turns': tightened,
            'no_usable_loan_interval': unavailable}
