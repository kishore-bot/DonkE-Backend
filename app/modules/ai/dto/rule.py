from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Rule:
    source: str
    terms: str
    en: str
