from dataclasses import dataclass, field

from ..primitives import Problem, integer, key, text, vector


@dataclass(frozen=True)
class Edition:
    number: int = 0
    stamp: str = 'empty'
    written_at: int = 0
    rows: dict = field(default_factory=dict)
    aliases: tuple = ()
    tombstones: dict = field(default_factory=dict)
    scoped: dict = field(default_factory=dict)

    def payload(self):
        return {'rows': self.rows, 'aliases': list(self.aliases),
                'tombstones': self.tombstones, 'scoped': self.scoped}


from bisect import bisect_left
import unicodedata


def alias_entries(data):
    registry = {}
    dictionary = []
    for value in vector(data,'aliases',80):
        if type(value) is not dict:
            raise Problem('ALIAS_OBJECT_REQUIRED','aliases')
        original = text(value.get('term'),'term',70)
        effective = text(value.get('target'),'target',70)
        locale = key(value.get('locale','any'),'locale')
        opening = integer(value.get('from',0),'from')
        expiry = integer(value.get('until',4_102_444_800),'until')
        if opening>=expiry:
            raise Problem('EMPTY_ALIAS_WINDOW','aliases')
        priority = integer(value.get('priority',0),'priority',0,100)
        signature = (unicodedata.normalize('NFKC',original).casefold(),locale,priority)
        collisions = registry.setdefault(signature,[])
        offset = bisect_left(collisions,(opening,expiry))
        previous = collisions[offset-1] if offset>0 else None
        next_match = collisions[offset] if offset<len(collisions) else None
        if (previous and previous[1]>opening) or (next_match and next_match[0]<expiry):
            raise Problem('OVERLAPPING_ALIASES','aliases')
        collisions.insert(offset,(opening,expiry))
        dictionary.append({'term':original,'target':effective,'locale':locale,'from':opening,'until':expiry,'priority':priority})
    return tuple(dictionary)
