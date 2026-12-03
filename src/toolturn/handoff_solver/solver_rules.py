from .contracts import allow, refuse
from ..primitives import Problem


def earliest(tool, booking, existing, target, claims=()):
    cleaning = tool['cleaning_min']*60
    start = max(booking.start, target['opens'])
    duration = booking.end-booking.start
    periods = sorted((event['opens']-cleaning, event['closes']+cleaning) for event in existing
                     if event['request'] != booking.borrower)
    # Durable claims issued by earlier receipts already carry the protected
    # interval computed with the edition that issued the order; rollback must
    # not shrink that tail to the older catalog's cleaning duration.
    periods.extend((claim['left'], claim['right']) for claim in claims)
    if tool['capacity'] < 1:
        return None
    while start+duration+cleaning <= target['closes']:
        closing = start+duration
        # Sweep only the portions intersecting the prospective use period.
        marks = [(max(start,left),1,right) for left,right in periods if left < closing and start < right]
        marks += [(min(closing,right),-1,right) for left,right in periods if left < closing and start < right]
        active = []
        for point, kind, boundary in sorted(marks):
            if kind < 0:
                if boundary in active:
                    active.remove(boundary)
                continue
            active.append(boundary)
            if len(active) >= tool['capacity']:
                start = min(active)
                break
        else:
            return start, closing
    return None


def evaluate(hits, booking, frame, states, intent, orders=()):
    if booking.start < frame.at or booking.end <= booking.start:
        raise Problem('BORROWING_WINDOW_INVALID')
    offers, excluded = [], []
    for hit in hits:
        row = hit.row
        implement = row['fields']
        if implement['tool_type'] not in booking.tool_types or implement['material'] != booking.material:
            excluded.append(refuse(hit, 'TOOL_NOT_COMPATIBLE'))
            continue
        if implement['minutes']*60 < booking.end-booking.start or implement['waiting_since'] > frame.at:
            excluded.append(refuse(hit, 'TOOL_TURN_NOT_READY'))
            continue
        signal = states.get(row['key'])
        owner_key = ':'.join((frame.actor.market, frame.actor.role, frame.actor.name))

        def is_self_claim(claim):
            if claim.get('request') != frame.request:
                return False
            # The current caller's own issued receipt is the order being
            # re-ranked; another identity sharing the request id still occupies
            # the physical tool and must keep blocking.
            return claim.get('owner') is None or claim.get('owner') == owner_key

        claims = [claim for claim in orders
                  if claim.get('key') == row['key'] and not is_self_claim(claim)]
        available = earliest(implement, booking, signal.reservations if signal else (), row, claims)
        if available is None:
            excluded.append(refuse(hit, 'CLEANING_HANDOFF_OCCUPIED'))
            continue
        wait_bonus = min(90,(frame.at-implement['waiting_since'])/60)
        walk = 0 if implement['handoff'] == booking.station else booking.walk_penalty
        start, end = available
        score = wait_bonus - (start-booking.start)/60 - walk
        offers.append(allow(hit,'HANDOFF_FITS',score, opens=start, returns_at=end, clean_until=end+implement['cleaning_min']*60,
                            pick_up=implement['handoff'], queue_age_minutes=wait_bonus))
    return sorted(offers,key=lambda offer:(-offer.value,offer.details['opens'],offer.hit.row['key'])) + excluded



def tool_return(hit, requirements, frame):
    """Cleaning time is part of the protected turn window."""
    listing = hit.row
    row = listing['fields']
    value = (requirements.end-requirements.start)//60 + row['cleaning_min']
    return {
        'use_and_cleanup_minutes': round(value, 6),
        'published_cleaning_min': row['cleaning_min'],
        'listing_revision': listing['revision'],
        'record_opens': listing['opens'],
        'record_closes': listing['closes'],
    }


def verify_need(self):
    if self.start >= self.end or not self.tool_types:
        raise Problem('BORROWING_WINDOW_INVALID')



def tool_disposition(requirements, confirmed, excluded):
    review = {
        'work_seconds': requirements.end-requirements.start,
        'requested_tool_types': list(requirements.tool_types),
        'handoff_station': requirements.station,
    }
    effects = {reason:0 for reason in ('CLEANING_HANDOFF_OCCUPIED', 'TOOL_TURN_NOT_READY')}
    measurements = {}
    for decision in confirmed:
        part = decision.details.get('returns_at')
        if part is not None:
            measurements[decision.hit.row['key']] = part
    for deferred in excluded:
        restriction = deferred.reason
        if restriction in effects:
            effects[restriction] += 1
    review['dispositions'] = effects
    review['observed_returns_at'] = measurements
    review['material_checks_complete'] = all(item.hit.row['revision']>0 for item in confirmed)
    return {'cleanup_request':review}
