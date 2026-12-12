"""Season artwork, rigs, stages and clips kept in the season media bucket.

Each object key ends with the file's SHA-256, so a key always names the same
bytes: replacing a file means uploading it under its new key and editing this
table. Browsers read them through `/story/packs/{pack}/assets/{asset_id}`,
which redirects to a short-lived signed URL.
"""

PACK_ASSETS: dict[str, dict[str, str]] = {
    "royal-trials-v1": {
        "asta_cinder_cut_skin": "seasons/royal-trials-v1/asta/asta_cinder_cut_skin-511ce678a0a90c9fe4c96eab9f014e2e841b547816aa7e2fca3351bb76f73b40.webp",
        "asta_cinder_ledger_back": "seasons/royal-trials-v1/asta/asta_cinder_ledger_back-c2ca83d9ab08201a375dd011e979b3e78f4154c5c04505c16521f48be7ccceaf.webp",
        "asta_dungeon_stage": "seasons/royal-trials-v1/asta/asta_dungeon_stage-65776a9b08ed5915585bd491b55ea25ad5f6ab46b24ffbcb4e6955dd38f096d7.glb",
        "asta_exam_stage": "seasons/royal-trials-v1/asta/asta_exam_stage-586e0eea08863df76035b562e0611cad88e5be53672ffe2a45140d41f0d7a6f2.glb",
        "asta_forge_frame": "seasons/royal-trials-v1/asta/asta_forge_frame-32d56c10dd37e0222d345caae6b6df6b3782619050156ce7d14a9386adfac636.webp",
        "asta_saussy_stage": "seasons/royal-trials-v1/asta/asta_saussy_stage-7d69884916cccaecc976c4f3e325c857eb823d76554923fcbdd56c476be04e64.glb",
        "black_bulls_workshop_skin": "seasons/royal-trials-v1/black_bulls/black_bulls_workshop_skin-6f1b419e7d6802aff5378f56d118182f89e19cb9f8b6bd93748a9fb62939d692.webp",
        "christmas_window_lantern_back": "seasons/royal-trials-v1/christmas/christmas_window_lantern_back-8a54dd4662b270ff523af0e44efb5e5da8a7655c3f9fd7b46f98dd197dc5ac85.webp",
        "golden_dawn_daybreak_skin": "seasons/royal-trials-v1/golden_dawn/golden_dawn_daybreak_skin-dac7b648ba0c3903a9bcee93e3a6338006d464a70c83cd67cf7bd45c0e093209.webp",
        "heath_portrait": "seasons/royal-trials-v1/heath/heath_portrait-4bddd6da717aa11f6192109b6833cf296ad361beb5aafdc2defca545f501ba5c.webp",
        "lotus_portrait": "seasons/royal-trials-v1/lotus/lotus_portrait-89404d214dd72e486a1a25f67e50d25180ebfe00a151cfbe2f78111a7b7e037d.webp",
        "mars_portrait": "seasons/royal-trials-v1/mars/mars_portrait-bc25e8a3a7f949fe67931b625261a21cdba3344f40486760842adccc19e55d07.webp",
        "noelle_pearl_frame": "seasons/royal-trials-v1/noelle/noelle_pearl_frame-b2a378251da3f2080c09ffd4ef1137c6bb3c99e95572a787b762cd103bcd00fc.webp",
        "noelle_tide_seal_back": "seasons/royal-trials-v1/noelle/noelle_tide_seal_back-5bbb174fd64210c010533be4ed5e0a9eaa05b57d3518df77dbf8f361bf977433.webp",
        "noelle_tideglass_skin": "seasons/royal-trials-v1/noelle/noelle_tideglass_skin-e9b6093ea50eff365f50f5949d1795d902b9d6a21614e182dded4596a74a3223.webp",
        "onam_pookalam_seal_back": "seasons/royal-trials-v1/onam/onam_pookalam_seal_back-7ce53677c7521881128abc7cd01500affa219ad5c4c47f88b2d07a1ee717b57d.webp",
        "revchi_portrait": "seasons/royal-trials-v1/revchi/revchi_portrait-4fc5582f888ae6e3ef85d041b2545fac326fecc9ea44a35f1b1a77bf56ae6c29.webp",
        "royal_asta_forge_tag_charm": "seasons/royal-trials-v1/asta/royal_asta_forge_tag_charm-5e3912b427b8427ddf67047fe92d569ae38543f3849b6322b7ec8e744129051b.webp",
        "royal_asta_rig": "seasons/royal-trials-v1/asta/royal_asta_rig-16d4d9c29000ce330707a37a23169bad0b5f81350f6627f160406579e0f0bea5.glb",
        "royal_final_bell_frame": "seasons/royal-trials-v1/rewards/royal_final_bell_frame-2bd6d63cfc84dbf0818d86a7bdcfdefea5b997ee4788b6b75b27e5f7aa63a604.webp",
        "royal_finral_open_gate_charm": "seasons/royal-trials-v1/finral/royal_finral_open_gate_charm-a9659df90b176702d034fb670d3e75401bc141c04c34c5c39466eca66ee7f6cf.webp",
        "royal_finral_rig": "seasons/royal-trials-v1/finral/royal_finral_rig-16cd8efa21cbd6ceadb827cbce138f3912d92a38cf9644f73ead602efd9c408e.glb",
        "royal_langris_brass_aperture_charm": "seasons/royal-trials-v1/langris/royal_langris_brass_aperture_charm-39c488761f769ee90673faa1562548631070c6fc0ec11356a11a7a31a3839840.webp",
        "royal_langris_rig": "seasons/royal-trials-v1/langris/royal_langris_rig-bc67d0517997bfb800f55d3bdcbb1f939bb2cd716770801e7dd194e156fd1ff8.glb",
        "royal_mimosa_rig": "seasons/royal-trials-v1/mimosa/royal_mimosa_rig-dcfadaf91fdec184a85d3e49b82574e93ae87db55a8fdaf5d18da93cf6fe2f1c.glb",
        "royal_mimosa_seed_locket_charm": "seasons/royal-trials-v1/mimosa/royal_mimosa_seed_locket_charm-8f73c680cf7a5fd845c1f28533b287dc8713a4f9d5a8806326df6aedb26ac392.webp",
        "royal_noelle_pearl_drop_charm": "seasons/royal-trials-v1/noelle/royal_noelle_pearl_drop_charm-c523b0981140e6b9cfbb77c1c3ff13bf320e4a8379418b65759f1d241a706f8f.webp",
        "royal_noelle_rig": "seasons/royal-trials-v1/noelle/royal_noelle_rig-c0e4a6c2dc560b353f9f13d2d5937c46c842fce45563389b8ed060fe9047ea56.glb",
        "royal_referee_seal_back": "seasons/royal-trials-v1/rewards/royal_referee_seal_back-afe22bb280f4c8eda93aefd7815689c231ad01d28bfd534899b77464bdbb5cf4.webp",
        "royal_trials_key_art": "seasons/royal-trials-v1/season/royal_trials_key_art-172599ab095a0150a2cb39f68994865941f928df9606430d43b5d96c85b6103b.webp",
        "royal_yuno_rig": "seasons/royal-trials-v1/yuno/royal_yuno_rig-42bc4a84287cd006d64487ac4988f14af9407f7ba6883bfc4e86cd30e5d61ad8.glb",
        "royal_yuno_silver_vane_charm": "seasons/royal-trials-v1/yuno/royal_yuno_silver_vane_charm-67ae1be0419fcb9b0b1ab2c445701685f17e73a2ef81c2f63adfe208d25e97de.webp",
        "salim_portrait": "seasons/royal-trials-v1/salim/salim_portrait-ef8322a8d3501faae938dea693c50e7c180a247662fe09806b019e47a1b03cb1.webp",
        "vishu_kani_light_frame": "seasons/royal-trials-v1/vishu/vishu_kani_light_frame-cfd5f63e033d882c1568bdf802d33ee40fba11520c3bad8c5eb3223790ea68b0.webp",
        "yami_after_hours_skin": "seasons/royal-trials-v1/yami/yami_after_hours_skin-03693c8185c395fad3f340dcd2f2dfb3b781243f3d3271dc87d6fce1deae39c0.webp",
        "yami_late_watch_frame": "seasons/royal-trials-v1/yami/yami_late_watch_frame-7ff625352abc036d5fe5825a5f80b8b47e59f168daf876956f5c335b9a5a60f2.webp",
        "yami_night_watch_back": "seasons/royal-trials-v1/yami/yami_night_watch_back-b6a38556d671cb7f33305c8ee29f2e173bb7bbdd38f721fe5b004b0c3bd6205d.webp",
        "yuno_candidate_fight": "seasons/royal-trials-v1/yuno/yuno_candidate_fight-b98fbc17856e143d1110cb0f06073fc28f15efbfc06789ee032265173de7d73f.webm",
        "yuno_candidate_stage": "seasons/royal-trials-v1/yuno/yuno_candidate_stage-9c9b4b160fbd517bae821697b9093ef39e3f3970524d398a0ee200d00191dc8d.glb",
        "yuno_candidate_still": "seasons/royal-trials-v1/yuno/yuno_candidate_still-978a2c0e0a831ccea0bee414ab8ba4ee9de8e7bad2b0cd1b5eb4a74fc2bdd16b.webp",
        "yuno_dungeon_fight": "seasons/royal-trials-v1/yuno/yuno_dungeon_fight-ddb5c63efafe62332275a8a2fa145c3786da4083404cd378d7904f465e4db2e0.webm",
        "yuno_dungeon_stage": "seasons/royal-trials-v1/yuno/yuno_dungeon_stage-0396fe82f76bc7b80912b3a9222d4f9f20053e30ddf48e56822f781181f11440.glb",
        "yuno_dungeon_still": "seasons/royal-trials-v1/yuno/yuno_dungeon_still-075ab4e361b6a4286954a03f3681cbadaa4cbf6bd2e1027569fe36046e8c1da1.webp",
        "yuno_night_fight": "seasons/royal-trials-v1/yuno/yuno_night_fight-a21ce262accbc075097fefa5f92ca6864dcb976d83e1eb9a0c2d4716745bc6cd.webm",
        "yuno_night_stage": "seasons/royal-trials-v1/yuno/yuno_night_stage-564460a883663e24b217e24ff710d84fb431a1f75db61ad110229e8645af0d2a.glb",
        "yuno_night_still": "seasons/royal-trials-v1/yuno/yuno_night_still-db81ca7944f95012e1a280135ec12c33d570f2a0f042c365b9c5c0d6a03cfa3d.webp",
        "yuno_place_fight": "seasons/royal-trials-v1/yuno/yuno_place_fight-9d991881b7bb71c3f0a3e94b65a7189c7c617d1c21dc1cbc6e69f9471b637d85.webm",
        "yuno_place_stage": "seasons/royal-trials-v1/yuno/yuno_place_stage-58778cc81e1504f9d05452f0b9179ba24ba3a8f39225870094180650957eba90.glb",
        "yuno_place_still": "seasons/royal-trials-v1/yuno/yuno_place_still-ceaca3763b868b65cce44866c0889cebbfbc248c6bdccdd147206fff6e9c2fdb.webp",
        "yuno_updraft_frame": "seasons/royal-trials-v1/yuno/yuno_updraft_frame-4ea9a43873e5e4622476cb22736f14b72c4fbd22168d5bed53bee4b62db08a7b.webp",
        "yuno_vane_back": "seasons/royal-trials-v1/yuno/yuno_vane_back-401701d81f797e4c54f5e4f35a0f48fdd719e394af93f46467d76bfe45b7da68.webp",
        "yuno_windfold_skin": "seasons/royal-trials-v1/yuno/yuno_windfold_skin-893628e08adf8595d34f5e949b359aaaecd358a136691c9a48db5dd38b7e0f0b.webp",
    },
}

# The bucket rig each season character uses until an admin upload replaces it.
PACK_RIGS: dict[str, dict[str, str]] = {
    "royal-trials-v1": {
        character: f"royal_{character}_rig"
        for character in ("asta", "yuno", "noelle", "langris", "finral", "mimosa")
    },
}


# Packs that reuse another pack's bucket rigs instead of uploading copies.
SHARED_RIGS = {"black-clover-s1": "royal-trials-v1"}


# Every bundled key; the hourly media sweep must never delete these.
PACK_KEYS: frozenset[str] = frozenset(
    key for assets in PACK_ASSETS.values() for key in assets.values()
)


def asset_key(pack_key: str, asset_id: str) -> str | None:
    return PACK_ASSETS.get(pack_key, {}).get(asset_id)


def asset_path(pack_key: str, asset_id: str) -> str:
    return f"/api/v1/story/packs/{pack_key}/assets/{asset_id}"


def rig_path(pack_key: str, character_id: str) -> str | None:
    source = SHARED_RIGS.get(pack_key, pack_key)
    asset_id = PACK_RIGS.get(source, {}).get(character_id)
    return asset_path(source, asset_id) if asset_id else None
