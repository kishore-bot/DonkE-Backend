import asyncio
import base64
import hashlib
import hmac
from time import monotonic
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError
from test_admin_console import admin_login
from test_multiplayer import prepare_match, ready_room
from test_online import client as client  # noqa: PLC0414
from test_online import create_app, headers, profile, sign_in
from test_online import settings as settings  # noqa: PLC0414
from test_online import TestGoogle
from test_social_plus import befriend

from app.core.config import Settings
from app.core.platform import open_platform
from app.modules.matches.services.match import MatchService
from app.modules.social.helpers.ice import ice_servers
from app.modules.social.repositories import voice_chat as voice_repo
from app.modules.social.schemas.voice_chat import VoicePeer, VoiceSignalPost

RELAY_SECRET = "synthetic-relay-secret-with-32-characters"


def test_relay_passwords_are_signed_for_one_player_and_expire():
    player = uuid4()
    config = Settings(
        voice_chat_stun_urls="stun:talk.example.test:3478",
        voice_chat_turn_urls="turn:talk.example.test:3478?transport=udp",
        voice_chat_turn_secret=RELAY_SECRET,
        voice_chat_turn_seconds=600,
    )
    stun, relay = ice_servers(config, player)
    assert stun.urls == ["stun:talk.example.test:3478"] and stun.credential is None
    assert relay.username is not None and relay.credential is not None
    expires, owner = relay.username.split(":")
    assert owner == str(player) and int(expires) > 0
    signed = hmac.new(RELAY_SECRET.encode(), relay.username.encode(), hashlib.sha1)
    assert relay.credential == base64.b64encode(signed.digest()).decode()
    assert ice_servers(Settings(), player) == []


@pytest.mark.parametrize(
    "values",
    [
        {"voice_chat_turn_urls": "turn:talk.example.test"},
        {
            "voice_chat_turn_urls": "turn:talk.example.test",
            "voice_chat_turn_secret": "short",
        },
        {"voice_chat_turn_urls": "https://talk.example.test"},
        {"voice_chat_stun_urls": "talk.example.test"},
    ],
)
def test_incomplete_voice_settings_are_refused(values):
    with pytest.raises(ValidationError):
        Settings(**values)


def talk(client, tokens, channel):
    """Voice chat requests as one player in one channel."""
    path = f"/api/v1/voice-chat/{channel}"
    auth = headers(tokens)

    class Talk:
        def join(self):
            return client.post(path, headers=auth)

        def view(self):
            return client.get(path, headers=auth)

        def poll(self, session, after=None):
            body = {"session": session, "after": after}
            return client.post(path + "/poll", json=body, headers=auth)

        def signal(self, session, to_id, to_session, data="{}", kind="offer"):
            body = {
                "session": session,
                "to_id": to_id,
                "to_session": to_session,
                "link": "link-1",
                "kind": kind,
                "data": data,
            }
            return client.post(path + "/signals", json=body, headers=auth)

        def leave(self, session):
            return client.delete(path, params={"session": session}, headers=auth)

    return Talk()


def code(response):
    return response.json()["error"]["code"]


@pytest.mark.integration
def test_friends_signal_each_other_and_nobody_else_gets_in(client, settings):
    asha, bimal, cara = (sign_in(client) for _ in range(3))
    a_id, b_id = befriend(client, asha, bimal)
    from_asha = talk(client, asha, f"friend:{b_id}")
    from_bimal = talk(client, bimal, f"friend:{a_id}")

    first = from_asha.join()
    assert first.status_code == 201, first.text
    mine = first.json()
    assert mine["peers"] == [] and mine["relay_only"] is False
    # Without joining, the friend can see that someone is talking.
    waiting = from_bimal.view().json()["peers"]
    assert [peer["player_id"] for peer in waiting] == [a_id]

    theirs = from_bimal.join().json()
    assert [peer["session"] for peer in theirs["peers"]] == [mine["session"]]

    sent = from_bimal.signal(theirs["session"], a_id, mine["session"], '{"sdp": 1}')
    assert sent.status_code == 204, sent.text
    update = from_asha.poll(mine["session"]).json()
    assert [peer["player_id"] for peer in update["peers"]] == [b_id]
    (signal,) = update["signals"]
    assert signal["from_id"] == b_id and signal["data"] == '{"sdp": 1}'
    assert signal["from_session"] == theirs["session"]
    # Each message is delivered once.
    again = from_asha.poll(mine["session"], update["next_after"]).json()
    assert again["signals"] == [] and again["next_after"] == update["next_after"]

    # A stranger naming either friend reaches no channel of theirs.
    for other in (a_id, b_id):
        outsider = talk(client, cara, f"friend:{other}")
        for refused in (outsider.view(), outsider.join()):
            assert refused.status_code == 403 and code(refused) == "friend_required"
    assert talk(client, asha, f"friend:{a_id}").join().status_code == 422
    assert talk(client, asha, "global").join().status_code == 422

    # A second window takes over, and messages to the old one go nowhere.
    newer = from_asha.join().json()
    assert code(from_asha.poll(mine["session"])) == "voice_replaced"
    gone = from_bimal.signal(theirs["session"], a_id, mine["session"])
    assert gone.status_code == 404 and code(gone) == "voice_peer_gone"
    # Leaving with the old session keeps the new one.
    assert from_asha.leave(mine["session"]).status_code == 204
    assert from_asha.poll(newer["session"]).status_code == 200
    assert from_asha.leave(newer["session"]).status_code == 204
    assert from_bimal.view().json()["peers"] == []
    assert code(from_asha.poll(newer["session"])) == "voice_expired"


@pytest.mark.integration
def test_blocking_and_muting_end_voice_chat(client, settings):
    asha, bimal = (sign_in(client) for _ in range(2))
    a_id, b_id = befriend(client, asha, bimal)
    from_asha = talk(client, asha, f"friend:{b_id}")
    from_bimal = talk(client, bimal, f"friend:{a_id}")
    mine = from_asha.join().json()["session"]
    theirs = from_bimal.join().json()["session"]
    _, csrf = admin_login(client, settings)

    def mute(minutes):
        response = client.post(
            f"/api/v1/admin/players/{b_id}/mute",
            json={"minutes": minutes, "reason": "Abuse"},
            headers=csrf,
        )
        assert response.status_code == 200, response.text

    mute(60)
    for refused in (from_bimal.poll(theirs), from_bimal.join()):
        assert refused.status_code == 403 and code(refused) == "chat_muted"
    # The muted player left the channel, so the friend stops connecting.
    assert from_asha.poll(mine).json()["peers"] == []
    mute(0)

    theirs = from_bimal.join().json()["session"]
    assert len(from_asha.poll(mine).json()["peers"]) == 1
    blocked = client.post(f"/api/v1/blocks/{a_id}", headers=headers(bimal))
    assert blocked.status_code == 204
    assert from_asha.poll(mine).status_code == 403
    assert from_bimal.poll(theirs).status_code == 403
    assert from_bimal.signal(theirs, a_id, mine).status_code == 403


@pytest.mark.integration
def test_match_voice_is_for_seated_players_and_respects_blocks(settings):
    config = settings.model_copy(
        update={
            "room_start_seconds": 0,
            "voice_chat_turn_urls": "turn:talk.example.test:3478",
            "voice_chat_turn_secret": SecretStr(RELAY_SECRET),
        }
    )
    with prepare_match(config) as client:
        tokens = [sign_in(client) for _ in range(2)]
        outsider = sign_in(client)
        ids = [profile(client, item)["id"] for item in tokens]
        _, room_id = ready_room(client, [headers(item) for item in tokens])

        async def start():
            async with open_platform(config) as platform:
                return await MatchService(platform).start(room_id)

        game = asyncio.run(start())
        channel = f"match:{game}"
        first, second = (talk(client, item, channel) for item in tokens)
        mine = first.join()
        assert mine.status_code == 201, mine.text
        joined = mine.json()
        # Matches seat strangers, so audio goes through the relay.
        assert joined["relay_only"] is True
        assert joined["ice_servers"][0]["username"].endswith(ids[0])
        theirs = second.join().json()["session"]
        assert len(first.poll(joined["session"]).json()["peers"]) == 1

        stranger = talk(client, outsider, channel)
        assert stranger.join().status_code == 404 and stranger.view().status_code == 404
        assert talk(client, tokens[0], f"match:{uuid4()}").join().status_code == 404

        assert second.signal(theirs, ids[0], joined["session"]).status_code == 204
        client.post(f"/api/v1/blocks/{ids[1]}", headers=headers(tokens[0]))
        update = first.poll(joined["session"]).json()
        # Blocked players disappear, including messages already waiting.
        assert update["peers"] == [] and update["signals"] == []
        refused = second.signal(theirs, ids[0], joined["session"])
        assert refused.status_code == 403 and code(refused) == "player_blocked"


@pytest.mark.integration
def test_voice_poll_waits_then_wakes_on_a_signal_or_a_new_member(settings):
    config = settings.model_copy(update={"voice_chat_poll_block_ms": 3000})
    channel = f"match:{uuid4()}"
    asha, bimal, cara = UUID(int=1), UUID(int=2), UUID(int=3)

    async def run():
        async with open_platform(config) as platform:
            await voice_repo.enter(
                platform, channel, VoicePeer(player_id=asha, name="Asha", session="sa")
            )
            await voice_repo.enter(
                platform,
                channel,
                VoicePeer(player_id=bimal, name="Bimal", session="sb"),
            )

            # With nothing waiting, the poll holds open until its own timeout.
            start = monotonic()
            await voice_repo.wait_signal(platform, channel, asha, None, 400)
            assert 0.3 <= monotonic() - start < 2.0

            async def signal_soon():
                await asyncio.sleep(0.2)
                await voice_repo.send_signal(
                    platform,
                    channel,
                    bimal,
                    VoiceSignalPost(
                        session="sb",
                        to_id=asha,
                        to_session="sa",
                        link="l",
                        kind="offer",
                        data="{}",
                    ),
                )

            # A connection message wakes a waiting poll long before its timeout.
            start = monotonic()
            await asyncio.gather(
                voice_repo.wait_signal(platform, channel, asha, None, 3000),
                signal_soon(),
            )
            assert monotonic() - start < 1.5

            async def join_soon():
                await asyncio.sleep(0.2)
                await voice_repo.enter(
                    platform,
                    channel,
                    VoicePeer(player_id=cara, name="Cara", session="sc"),
                )

            # A new member joining wakes the others through the roster marker.
            start = monotonic()
            await asyncio.gather(
                voice_repo.wait_signal(platform, channel, asha, None, 3000), join_soon()
            )
            assert monotonic() - start < 1.5

    asyncio.run(run())


@pytest.mark.integration
def test_voice_poll_endpoint_holds_an_idle_channel(settings):
    config = settings.model_copy(update={"voice_chat_poll_block_ms": 500})
    with TestClient(
        create_app(config, TestGoogle()), base_url="https://testserver"
    ) as client:
        asha, bimal = (sign_in(client) for _ in range(2))
        _, b_id = befriend(client, asha, bimal)
        mine = talk(client, asha, f"friend:{b_id}").join().json()["session"]
        start = monotonic()
        update = talk(client, asha, f"friend:{b_id}").poll(mine).json()
        assert monotonic() - start >= 0.4
        assert update["peers"] == [] and update["signals"] == []


@pytest.mark.integration
def test_silent_players_drop_out(settings, monkeypatch):
    monkeypatch.setattr(voice_repo, "PEER_SECONDS", 1)
    channel, player = f"match:{uuid4()}", UUID(int=7)

    async def run():
        async with open_platform(settings) as platform:
            peer = voice_repo.VoicePeer(player_id=player, name="Asha", session="one")
            await voice_repo.enter(platform, channel, peer)
            assert list(await voice_repo.peers(platform, channel)) == [player]
            await asyncio.sleep(1.2)
            assert await voice_repo.peers(platform, channel) == {}

    asyncio.run(run())


@pytest.mark.integration
def test_link_reports_are_logged_without_addresses(client, settings, caplog):
    asha, bimal = (sign_in(client) for _ in range(2))
    _, b_id = befriend(client, asha, bimal)
    path = f"/api/v1/voice-chat/friend:{b_id}/report"
    body = {
        "session": "s1",
        "to_id": b_id,
        "state": "failed",
        "detail": "ice=failed local=relay remote=none",
    }
    with caplog.at_level("INFO", logger="donke.voice"):
        sent = client.post(path, json=body, headers=headers(asha))
    assert sent.status_code == 204, sent.text
    assert any(
        "voice link failed" in line and "local=relay" in line
        for line in caplog.messages
    )
    # Only short facts in a fixed alphabet are accepted.
    for bad in ({**body, "state": "great"}, {**body, "detail": "<script>"}):
        assert client.post(path, json=bad, headers=headers(asha)).status_code == 422
