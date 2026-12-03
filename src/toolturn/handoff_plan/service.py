from collections import Counter

from .present import render
from ..primitives import Problem, decode, fingerprint, stable


def stored(connection, owner, request):
    packet = connection.execute('SELECT * FROM served_requests WHERE owner = ? AND request_id = ?',(owner,request)).fetchone()
    if packet is None:
        return None
    attrs = {key:packet[key] for key in ('edition','signal_head','question','input_stamp')}
    attrs['result'] = decode(packet['response'])
    return attrs


def guard(connection, owner, request, message):
    digest = fingerprint(message)
    receipt = stored(connection,owner,request)
    if receipt is not None:
        original = receipt['input_stamp']
        if original != digest:
            raise Problem('REQUEST_ID_CONFLICT','request',409)
    return receipt,digest


def issue(connection, original, owner, stamp, frame, terms, retrieval, policy):
    view = render(frame,terms,retrieval,policy)
    result = view.summary()
    compact = stable(result)
    lookup = {'edition':view.edition,'signal':view.signal_head,'question':terms.original,'response':compact,
              'owner':owner,'request':view.request,'stamp':stamp}
    if original is not None:
        if stable(original['result']) == compact:
            return result
        sql = '''UPDATE served_requests SET edition=:edition,signal_head=:signal,question=:question,response=:response
                  WHERE owner=:owner AND request_id=:request AND input_stamp=:stamp'''
    else:
        sql = '''INSERT INTO served_requests (owner,request_id,input_stamp,edition,signal_head,question,response)
                 VALUES (:owner,:request,:stamp,:edition,:signal,:question,:response)'''
    written = connection.execute(sql,lookup)
    if written.rowcount != 1:
        raise Problem('REQUEST_ID_CONFLICT','request',409)
    return result


def previous(connection, actor, follows):
    saved = stored(connection,actor,follows) if follows else None
    if saved:
        return {key:saved[key] for key in ('edition','question')}
    return None


def reconcile(connection, capacity=150):
    recent = connection.execute("SELECT response FROM served_requests ORDER BY rowid DESC LIMIT ?",(capacity,))
    receipts = tuple(decode(row[0]) for row in recent)
    reasons = Counter()
    for receipt in receipts:
        counts = receipt['metrics']
        if counts['considered'] != counts['eligible'] + counts['withheld']:
            raise RuntimeError('stored disposition does not reconcile')
        reasons.update(receipt['filters'])
    return {'recent_receipts':len(receipts),'outcomes':dict(Counter(r['status'] for r in receipts)),
            'by_edition':dict(Counter(str(r['edition']) for r in receipts)),
            'observed_signal_head':max((r['signal_head'] for r in receipts),default=0),
            'uncovered':sum(not r['metrics']['query_coverage'] for r in receipts),
            'reason_totals':dict(reasons),'return_schedule':inspect_garden_handoffs(receipts)}


def inspect_garden_handoffs(responses):
    from collections import defaultdict

    stations = defaultdict(list)
    for note in responses:
        for tool in note['rows']:
            window = tool['details']
            stations[window['pick_up']].append((window['clean_until']-window['returns_at'], window['queue_age_minutes'], tool['key']))
    planner = []
    for station, handoffs in sorted(stations.items()):
        planner.append({'station': station, 'asset_count': len({asset for _,_,asset in handoffs}),
                        'max_cleaning_seconds': max(clean for clean,_,_ in handoffs),
                        'longest_waiting_minutes': max(wait for _,wait,_ in handoffs)})
    return {'handoff_planner': planner, 'offered_turn_spans': handoff_delays(responses), 'unavailable_requests': sum(not note['rows'] for note in responses)}


def handoff_delays(proposals):
    observed_turns = {}
    for offer in proposals:
        for entry in offer['rows']:
            schedule = entry['details']
            plan = observed_turns.setdefault(entry['key'],[schedule['opens'],schedule['returns_at']])
            plan[0] = min(plan[0],schedule['opens'])
            plan[1] = max(plan[1],schedule['returns_at'])
    return [{'asset':key,'first_offered_open':times[0],'last_offered_return':times[1]}
            for key,times in sorted(observed_turns.items(),key=lambda item:(item[1][0],item[0]))]
