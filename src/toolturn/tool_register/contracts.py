from dataclasses import asdict, dataclass
from typing import Any

from ..primitives import Problem, integer, key, record, text, vector, words


@dataclass(frozen=True)
class Listing:
    key: str
    revision: int
    label: str
    body: str
    market: str
    group: str
    opens: int
    closes: int
    audience: tuple[str, ...]
    tags: tuple[str, ...]
    fields: dict[str, Any]
    withdraw: bool = False

    def envelope(self):
        output = asdict(self)
        for field in ('audience','tags'):
            output[field] = list(output[field])
        return output

    @classmethod
    def read(cls, raw, market):
        wire = record(raw,'row')
        ident = key(wire.get('key'),'key')
        serial = integer(wire.get('revision'),'revision',1)
        drop = wire.get('withdraw',False)
        if type(drop) is not bool:
            raise Problem('BOOLEAN_REQUIRED','withdraw')
        if drop:
            if wire.keys() != {'key','revision','withdraw'}:
                raise Problem('WITHDRAW_MUST_BE_BARE')
            return cls(ident,serial,'','',market,'',0,0,(),(),{},withdraw=True)
        received_area = key(wire.get('market'),'market')
        if received_area != market:
            raise Problem('FOREIGN_MARKET','market')
        opens, closes = interval(wire)
        allowed = audience(wire)
        properties = record(wire.get('fields'),'fields')
        if len(properties) > 30:
            raise Problem('TOO_MANY_FIELDS','fields')
        return cls(key=ident,revision=serial,label=text(wire.get('label'),'label',100),
                   body=text(wire.get('body'),'body',1600),market=received_area,group=key(wire.get('group'),'group'),
                   opens=opens,closes=closes,audience=allowed,tags=words(wire.get('tags',[]),'tags',18),fields=properties)


def interval(message):
    values = [integer(message.get(side),side,0 if i==0 else 1) for i,side in enumerate(('opens','closes'))]
    if values[0]>=values[1]:
        raise Problem('EMPTY_INTERVAL','closes')
    return tuple(values)


def audience(message):
    listed = words(message.get('audience',['reader','reviewer']),'audience',4)
    if not listed or any(role not in ('reader','reviewer','operator','all') for role in listed):
        raise Problem('UNKNOWN_AUDIENCE','audience')
    return listed


@dataclass(frozen=True)
class ImportRequest:
    batch: str
    rows: tuple

    @classmethod
    def read(cls, raw):
        return cls(key(raw.get('batch'), 'batch'), tuple(vector(raw.get('rows'), 'rows', 400)))
