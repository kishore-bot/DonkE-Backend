from types import SimpleNamespace
from uuid import uuid4

from app.modules.progression.helpers.season_content import PACKS
from app.modules.progression.models.season import Season
from app.modules.progression.services.play_setup import (
    cast_ids,
    chosen_character,
    has_online_setup,
)


def player(character, season_id, *, setup_required=False):
    return SimpleNamespace(
        online_character_id=character,
        online_character_season_id=season_id,
        online_setup_required=setup_required,
    )


def season(pack_key=None):
    return Season(id=uuid4(), pack_key=pack_key)


def test_roster_character_carries_into_a_new_season():
    old, new = season("grimoire-awakening-v1"), season("skybound-voyage-v1")
    chosen = player("mimosa", old.id)
    assert chosen_character(chosen, new.id, cast_ids(new)) == "mimosa"
    assert has_online_setup(chosen, new.id, cast_ids(new))


def test_season_cast_character_stays_in_its_own_season():
    old = season("grimoire-awakening-v1")
    assert chosen_character(player("ashblade", old.id), old.id) == "ashblade"


def test_cast_character_carries_when_new_season_casts_it():
    old, new = season("grimoire-awakening-v1"), season("grimoire-awakening-v2")
    assert "ashblade" in {item.id for item in PACKS["grimoire-awakening-v2"].cast}
    assert chosen_character(player("ashblade", old.id), new.id, cast_ids(new)) == (
        "ashblade"
    )


def test_previous_season_only_cast_character_is_not_carried():
    old, new = season("grimoire-awakening-v1"), season("skybound-voyage-v1")
    assert "ashblade" not in cast_ids(new)
    stale = player("ashblade", old.id)
    assert chosen_character(stale, new.id, cast_ids(new)) is None
    assert not has_online_setup(stale, new.id, cast_ids(new))


def test_first_time_player_gets_none():
    new = season("grimoire-awakening-v1")
    fresh = player(None, None)
    assert chosen_character(fresh, new.id, cast_ids(new)) is None
    assert chosen_character(fresh, None) is None
    assert not has_online_setup(fresh, new.id, cast_ids(new))
