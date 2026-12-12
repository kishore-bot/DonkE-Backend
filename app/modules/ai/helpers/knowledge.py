from donke_engine import rank_passages

from app.modules.ai.dto.rule import Rule
from app.modules.identity.schemas.profile import Language

NO_MATCH: dict[Language, str] = {
    "en": "I could not find that in the Kazhutha rules.",
}


RULES = (
    Rule(
        "opening",
        "ace spades start opening opens opener lead first deal cards deck thudakkam thudangum",
        "The Ace of Spades opens the first trick. The whole 52-card deck is dealt.",
    ),
    Rule(
        "follow_suit",
        "follow suit matching hearts spades diamonds clubs lead inam cheettu",
        "Play a card of the led suit if you have one. Otherwise you may play any card in your hand.",
    ),
    Rule(
        "vettu",
        "strike cut vettu penalty pickup take pile highest off suit vetti vettiyal",
        "A Strike ends the trick immediately. The highest card of the led suit takes the entire pile and leads next.",
    ),
    Rule(
        "clean",
        "clean discard completed trick leader highest clear pile kali",
        "When everyone follows suit, discard the trick. Its highest card leads next, or the lead passes if that seat has escaped.",
    ),
    Rule(
        "escape",
        "escape safe finish empty hand donkey loss lose winner kazhutha irangi irangum",
        "An empty hand is safe after the trick resolves. The last player still holding cards is the Donkey.",
    ),
    Rule(
        "timeout",
        "timeout minutes seconds turn timer missed bot samayam",
        "By default a turn lasts 45 seconds. A timed-out turn auto-plays a legal card.",
    ),
)


def sources(query: str) -> list[Rule]:
    return [
        RULES[index]
        for index in rank_passages(query, [rule.terms for rule in RULES])[:3]
    ]
