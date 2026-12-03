from .contracts import Edition, alias_entries
from .reconcile import apply_changes, recover_rows, summarize_change
from ..primitives import Problem, decode, fingerprint, integer, stable


def head(connection, sequence=None):
    if sequence is None:
        record = connection.execute('SELECT active FROM serving_head WHERE singleton=1').fetchone()
        sequence = record['active']
    if sequence == 0:
        return Edition()
    stored = connection.execute('SELECT * FROM serving_editions WHERE sequence=?', (sequence,)).fetchone()
    if stored is None:
        raise Problem('NO_SUCH_EDITION', 'edition', 404)
    payload = decode(stored['payload'])
    return Edition(number=sequence, stamp=stored['stamp'], written_at=stored['written_at'], **payload)


def checked_head(connection, expected):
    active = head(connection)
    if active.number != integer(expected, 'expected'):
        raise Problem('EDITION_ADVANCED', 'expected', 409)
    return active


def _activate(connection, previous, parts, source, at):
    number = previous.number + 1
    edition = Edition(number, '', at, **parts)
    stamp = fingerprint(edition.payload())
    connection.execute('INSERT INTO serving_editions VALUES (?,?,?,?,?,?)',
                       (number, previous.number, stamp, stable(edition.payload()), source, at))
    connection.execute('UPDATE serving_head SET active=? WHERE singleton=1', (number,))
    return {'edition': number, 'parent': previous.number, 'stamp': stamp, 'records': len(edition.rows)}


def release(connection, expected, incoming, aliases, source, at):
    current = checked_head(connection, expected)
    vocab = current.aliases if aliases is None else alias_entries(aliases)
    rows, tombstones, scope, changed, skipped = apply_changes(current, incoming)
    parts = dict(rows=rows, aliases=vocab, tombstones=tombstones, scoped=scope)
    if fingerprint(parts) == current.stamp:
        raise Problem('EMPTY_EDITION', status=409)
    report = _activate(connection, current, parts, source, at)
    report.update(changed=changed, unchanged=skipped, impact=summarize_change(current.rows, rows))
    return report


def restore(connection, expected, target, at):
    active = checked_head(connection, expected)
    previous = head(connection, integer(target, 'target', 1))
    if previous.number >= active.number:
        raise Problem('TARGET_MUST_BE_OLDER', 'target', 409)
    rows, blocked, scope = recover_rows(active, previous)
    parts = dict(rows=rows, aliases=previous.aliases, tombstones=blocked, scoped=scope)
    restored = _activate(connection, active, parts, f'restore:{target}', at)
    restored.update(restored_from=target, suppressed=sorted(previous.rows.keys() - rows.keys()),
                    impact=summarize_change(active.rows, rows))
    return restored


def history(connection, cap):
    data = connection.execute('''SELECT sequence,parent,stamp,source,written_at
                                 FROM serving_editions ORDER BY sequence DESC LIMIT ?''', (cap,))
    return [dict(row) for row in data]
