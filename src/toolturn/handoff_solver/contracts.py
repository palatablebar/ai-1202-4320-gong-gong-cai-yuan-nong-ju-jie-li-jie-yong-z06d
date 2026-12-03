from dataclasses import dataclass, field
from typing import Mapping

from ..primitives import Problem, integer, real, text, words


@dataclass(frozen=True)
class Decision:
    hit: object
    eligible: bool
    reason: str
    value: float = 0.0
    details: Mapping = field(default_factory=dict)

    def alternatives(self):
        return self.hit.row['key'], self.reason


def allow(hit, reason, value, **evidence):
    return Decision(hit, True, reason, value, evidence)


def refuse(hit, reason, **evidence):
    return Decision(hit, False, reason, 0.0, evidence)


@dataclass(frozen=True)
class BorrowerIntake:
    tool_types: tuple[str, ...]
    material: str
    start: int
    end: int
    station: str
    walk_penalty: int
    borrower: str

    @classmethod
    def read(cls, values):
        supported = {'borrower', 'end', 'locale', 'material', 'start', 'station', 'tool_types', 'walk_penalty'}
        unknown = sorted(values.keys() - supported)
        if unknown:
            raise Problem('UNKNOWN_QUERY_FACT', unknown[0])
        parsed = cls(
            tool_types=words(values.get('tool_types'), 'tool_types'),
            material=text(values.get('material'), 'material'),
            start=integer(values.get('start'), 'start'),
            end=integer(values.get('end'), 'end'),
            station=text(values.get('station'), 'station'),
            walk_penalty=integer(values.get('walk_penalty'), 'walk_penalty', 0, 240),
            borrower=text(values.get('borrower'), 'borrower'),
        )
        return parsed
