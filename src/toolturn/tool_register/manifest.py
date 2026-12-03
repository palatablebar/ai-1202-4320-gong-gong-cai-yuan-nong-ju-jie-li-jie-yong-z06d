from collections import defaultdict

from .contracts import Listing
from ..primitives import Problem, fingerprint, integer, key, real, text, vector, words


from dataclasses import dataclass

@dataclass(frozen=True)
class ToolRegisterAttributes:
    tool_type: str
    material: str
    minutes: int
    cleaning_min: int
    waiting_since: int
    capacity: int
    handoff: str

    @classmethod
    def read(cls, attributes):
        unknown = sorted(set(attributes) - {'tool_type', 'material', 'minutes', 'cleaning_min', 'waiting_since', 'capacity', 'handoff'})
        if unknown:
            raise Problem('UNRECOGNIZED_ATTRIBUTE', unknown[0])
        if 'tool_type' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'tool_type')
        tool_type = text(attributes['tool_type'], 'tool_type', 96)
        if 'material' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'material')
        material = text(attributes['material'], 'material', 96)
        if 'minutes' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'minutes')
        minutes = integer(attributes['minutes'], 'minutes', 0, 1440)
        if 'cleaning_min' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'cleaning_min')
        cleaning_min = integer(attributes['cleaning_min'], 'cleaning_min', 0, 180)
        if 'waiting_since' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'waiting_since')
        waiting_since = integer(attributes['waiting_since'], 'waiting_since')
        if 'capacity' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'capacity')
        capacity = integer(attributes['capacity'], 'capacity', 0, 50)
        if 'handoff' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'handoff')
        handoff = text(attributes['handoff'], 'handoff', 96)
        return cls(
            tool_type=tool_type,
            material=material,
            minutes=minutes,
            cleaning_min=cleaning_min,
            waiting_since=waiting_since,
            capacity=capacity,
            handoff=handoff,
        )

    def export(self):
        return {
            'tool_type': self.tool_type,
            'material': self.material,
            'minutes': self.minutes,
            'cleaning_min': self.cleaning_min,
            'waiting_since': self.waiting_since,
            'capacity': self.capacity,
            'handoff': self.handoff,
        }


def handoff_cleaning(fields):
    if fields['cleaning_min'] >= fields['minutes']:
        raise Problem('CLEANING_EXCEEDS_TOOL_TURN')


def validate_fields(fields, schema):
    verified = ToolRegisterAttributes.read(fields).export()
    handoff_cleaning(verified)
    return verified


def review_rows(stream, policy, market):
    versions = defaultdict(list)
    rejected = []
    for line, raw in enumerate(stream, 1):
        try:
            listing = Listing.read(raw, market)
            row = listing.envelope()
            if not listing.withdraw:
                row['fields'] = validate_fields(listing.fields, policy)
        except Problem as error:
            rejected.append({'line': line, **error.response()})
            continue
        versions[listing.key].append((line, row))
    ordered = []
    for identity, changes in versions.items():
        revisions = defaultdict(list)
        for file_line, content in changes:
            revisions[content['revision']].append((file_line, content))
        latest_revision = max(revisions)
        for revision in sorted(revisions, reverse=True):
            entries = revisions[revision]
            contents = {fingerprint(body) for _,body in entries}
            if revision < latest_revision:
                discarded = entries
                reason = 'SUPERSEDED_INGEST_VERSION'
            elif len(contents) > 1:
                discarded = entries
                reason = 'HEAD_REQUIRES_RECONCILIATION'
            else:
                ordered.append(entries[0][1])
                discarded = entries[1:]
                reason = 'DUPLICATED_INGEST_VERSION'
            rejected.extend(dict(line=line,error=reason,key=identity) for line,_ in discarded)
    ordered.sort(key=lambda item: item['key'])
    return ordered, sorted(rejected, key=lambda issue: issue['line'])
