"""End-to-end unit and API tests for HexCoach Zero-Touch Automation."""

from __future__ import annotations

import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, ImageFont

from hextool.data_store import DataStore, parse_major_minor
from hextool.recommender import analyze_team_comp, evaluate_choices, get_core_action_phrases, rank_bench_heroes
from hextool.server import AppController, create_app
from hextool.vision_watcher import DEFAULT_BOXES_3, AugmentNameMatcher, hit_test_card_slot
from hextool.voice_engine import VoiceManager, text_hash


def test_hero_and_augment_resolution(store: DataStore) -> None:
    assert len(store.heroes) >= 25
    assert len(store.augments) >= 35
    wukong_id = store.resolve_hero_id("Wukong")
    assert wukong_id is not None
    assert store.resolve_hero_id("MonkeyKing") == wukong_id
    assert store.resolve_hero_id("game_character_displayname_MonkeyKing") == wukong_id
    assert store.resolve_hero_id("孙悟空") == wukong_id


@pytest.mark.integration
def test_full_dataset_resolution_integration() -> None:
    ds = DataStore()
    ds.load_or_sync()
    assert len(ds.heroes) >= 165
    assert len(ds.augments) >= 230


def test_comp_diagnostics_and_synergy_conflict(store: DataStore) -> None:
    jinx = store.resolve_hero_id("Jinx")
    allies = [store.resolve_hero_id(x) for x in ("Zed", "Talon", "Jayce", "Pyke")]
    enemies = [store.resolve_hero_id(x) for x in ("Sion", "Ornn", "Leona", "DrMundo", "Swain")]

    ctx = analyze_team_comp(store, jinx, allies, enemies, picked_augment_ids=["1004"])
    kinds = {d["kind"] for d in ctx["diagnostics"]}
    assert "enemy_tank" in kinds
    assert "enemy_cc" in kinds
    assert "ally_dmg_skew" in kinds
    assert ctx["tag_bonuses"]["anti_tank"][0] > 0.01

    ult_augs = [aid for aid, a in store.augments.items() if "ultimate_focus" in a["tags"] and a["in_current_stats"]]
    assert ult_augs
    res = evaluate_choices(store, "Jinx", [ult_augs[0]], picked_augment_ids=["1004"], rerolls_left=1)
    card = res["cards"][0]
    assert card["modifier"] <= -0.03
    assert any("封印大招" in r["text"] for r in card["reasons"])


def test_per_slot_reroll_decision_modes(store: DataStore) -> None:
    ez = store.resolve_hero_id("Ezreal")
    assert ez is not None
    _, ha, _ = store.get_hero_band_stats(ez, "all")
    golds = sorted(
        [
            (aid, row["win_rate"])
            for aid, row in ha.items()
            if aid in store.augments and store.augments[aid]["rarity"] == "gold" and row.get("games", 0) > 3000
        ],
        key=lambda x: x[1],
        reverse=True,
    )
    top_card = golds[0][0]
    good_card = golds[8][0]
    bad_1 = golds[-4][0]
    bad_2 = golds[-3][0]
    bad_3 = golds[-1][0]

    # Case 1: Top-1 ceiling card -> PICK immediately without rolling other slots
    r_elite = evaluate_choices(store, ez, [top_card, bad_1, bad_2], slot_rerolled=[False, False, False])
    assert {c["id"]: c["action"] for c in r_elite["cards"]}[top_card] == "PICK"
    assert "直接选左卡" in r_elite["voice_cue"]

    # Case 2: Solid #8 card + 2 bad cards on a fresh round -> Lock #8 as BACKUP, free-roll slots 2 & 3!
    r_fresh = evaluate_choices(store, ez, [good_card, bad_1, bad_2], slot_rerolled=[False, False, False])
    acts_fresh = [c["action"] for c in r_fresh["cards"]]
    assert acts_fresh == ["BACKUP", "REROLL", "REROLL"]
    assert "保底" in r_fresh["voice_cue"]

    # Case 3: After rolling slots 2 & 3 (`slot_rerolled=[False, True, True]`) and they bricked -> PICK slot 1!
    r_after = evaluate_choices(store, ez, [good_card, bad_2, bad_3], slot_rerolled=[False, True, True])
    assert [c["action"] for c in r_after["cards"]] == ["PICK", "SKIP", "SKIP"]

    # Case 4: All 3 cards terrible and slots 2 & 3 already rolled (`[False, True, True]`) -> Gamble slot 1 (+EV)!
    r_gamble = evaluate_choices(store, ez, [bad_1, bad_2, bad_3], slot_rerolled=[False, True, True])
    assert r_gamble["cards"][0]["action"] == "REROLL"


def test_zero_touch_round_lifecycle(store: DataStore) -> None:
    ctrl = AppController(store, start_workers=False)
    ctrl.picked_augment_ids = []
    ez = store.resolve_hero_id("Ezreal")
    assert ez is not None
    ctrl.my_hero_id = ez
    _, ha, _ = store.get_hero_band_stats(ez, "all")
    golds = sorted(
        [
            (aid, row["win_rate"])
            for aid, row in ha.items()
            if aid in store.augments and store.augments[aid]["rarity"] == "gold" and row.get("games", 0) > 3000
        ],
        key=lambda x: x[1],
        reverse=True,
    )
    c_good, c_bad1, c_bad2, c_roll2, c_roll3 = golds[8][0], golds[-5][0], golds[-4][0], golds[-3][0], golds[5][0]

    # 1. Round 1 opens on screen
    assert ctrl.ingest_detected_cards([c_good, c_bad1, c_bad2], now=100.0)
    assert ctrl.selection_active is True
    assert ctrl.slot_rerolled == [False, False, False]

    # 2. Player rerolls Slot 2 in game -> detected automatically!
    assert ctrl.ingest_detected_cards([c_good, c_roll2, c_bad2], now=102.0)
    assert ctrl.slot_rerolled == [False, True, False]

    # 3. Player rerolls Slot 3 in game and hits an even better card `c_roll3` (#5)!
    assert ctrl.ingest_detected_cards([c_good, c_roll2, c_roll3], now=104.0)
    assert ctrl.slot_rerolled == [False, True, True]

    # 4. Player clicks the winning card in game; selection closes for >2s -> auto-recorded into picked_augment_ids!
    assert ctrl.ingest_detected_cards([], now=107.0)
    assert ctrl.selection_active is False
    assert c_roll3 in ctrl.picked_augment_ids


def test_cursor_slot_pick_overrides_recommendation(store: DataStore) -> None:
    # Verify card body hit-test geometry vs reroll dice button exclusion
    assert hit_test_card_slot(0.31, 0.45, DEFAULT_BOXES_3) == 0
    assert hit_test_card_slot(0.50, 0.45, DEFAULT_BOXES_3) == 1
    assert hit_test_card_slot(0.70, 0.45, DEFAULT_BOXES_3) == 2
    assert hit_test_card_slot(0.70, 0.84, DEFAULT_BOXES_3) is None  # Reroll button below card

    ctrl = AppController(store, start_workers=False)
    ctrl.picked_augment_ids = []
    ez = store.resolve_hero_id("Ezreal")
    assert ez is not None
    ctrl.my_hero_id = ez
    _, ha, _ = store.get_hero_band_stats(ez, "all")
    golds = sorted(
        [
            (aid, row["win_rate"])
            for aid, row in ha.items()
            if aid in store.augments and store.augments[aid]["rarity"] == "gold" and row.get("games", 0) > 3000
        ],
        key=lambda x: x[1],
        reverse=True,
    )
    c_top, c_mid, c_fun = golds[0][0], golds[15][0], golds[-2][0]

    # Recommendation is Slot 0 (`c_top`), but player hovers & clicks Slot 2 (`c_fun`),
    # then flicks mouse fast across Slot 1 right after clicking!
    assert ctrl.ingest_detected_cards([c_top, c_mid, c_fun], now=200.0)
    for dt in (0.04, 0.08, 0.12, 0.16):
        ctrl.record_cursor_sample(0.695, 0.48, now=200.0 + dt)  # Stationary hover/click on Right Card (slot 2)
    ctrl.record_cursor_sample(0.50, 0.52, now=200.22)           # Fast post-click flick across Mid Card (slot 1)
    ctrl.record_cursor_sample(0.20, 0.85, now=200.28)           # Continues moving away

    # First frame where OCR notices cards vanished -> snapshots cursor slot = 2
    assert not ctrl.ingest_detected_cards([], now=200.35)
    # Selection stays closed past 2.0s debounce -> commits Slot 2 (`c_fun`)!
    assert ctrl.ingest_detected_cards([], now=202.50)
    assert ctrl.selection_active is False
    assert ctrl.picked_augment_ids == [c_fun]
    assert ctrl.last_auto_pick_method == "cursor"


def test_bench_ranking(store: DataStore) -> None:
    ranked = rank_bench_heroes(
        store,
        candidate_hero_ids=["Ornn", "Zed"],
        locked_ally_ids=[store.resolve_hero_id(x) for x in ("Jinx", "Lux", "Xerath")],
    )
    ornn_entry = next(x for x in ranked if x["alias"] == "Ornn")
    assert any("前排" in n for n in ornn_entry["fit_notes"])


def test_ocr_matcher_and_api_endpoints(store: DataStore) -> None:
    matcher = AugmentNameMatcher(store)
    # English, Mainland zh_CN, Riot Overseas zh_MY, and Traditional zh_TW must all match!
    for variant, expected_id in [
        ("Titan's Resolve", "1001"),
        ("泰坦的坚决", "1001"),
        ("泰坦的决意", "1001"),  # zh_MY
        ("泰坦的決意", "1001"),  # zh_TW
        ("顶尖发明家", "1002"),  # zh_MY
        ("頂尖發明家", "1002"),  # zh_TW
        ("返璞归真", "1004"),    # zh_MY (zh_CN is 回归基本功)
        ("基本功夫", "1004"),    # zh_TW
    ]:
        aid, score = matcher.match(variant)
        assert aid == expected_id, f"Failed matching {variant!r} -> got {aid}"
        assert score >= 90.0

    # Shards in EN, zh_MY, zh_TW, zh_CN must all be rejected
    for shard_name in ("Tenacity Shard", "Ability Haste Shard", "勇猛碎片", "技能加速碎片", "关爱包裹"):
        assert matcher.is_shard(shard_name)
        assert matcher.match(shard_name)[0] is None

    app = create_app(store=store, start_workers=False)
    client = TestClient(app)

    assert client.get("/").status_code == 200
    st = client.get("/api/state").json()
    assert "voice_cue" in st["evaluation"]

    # Upload synthetic 3-card zh_MY Chinese screenshot (exact NA zh_MY client titles!)
    w, h = 1920, 1080
    img = Image.new("RGB", (w, h), (16, 22, 32))
    draw = ImageDraw.Draw(img)
    font = None
    for font_name in (
        "msyhbd.ttc",
        "msyh.ttc",
        "simhei.ttf",
        "arialbd.ttf",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
    ):
        try:
            font = ImageFont.truetype(font_name, 28)
            break
        except Exception:
            continue
    if font is None:
        font = ImageFont.load_default()

    for (x0, y0, x1, y1), title in zip(DEFAULT_BOXES_3, ["泰坦的决意", "顶尖发明家", "返璞归真"], strict=True):
        cx, cy = int((x0 + x1) / 2 * w), int((y0 + y1) / 2 * h)
        bbox = draw.textbbox((0, 0), title, font=font)
        draw.text((cx - (bbox[2] - bbox[0]) // 2, cy - (bbox[3] - bbox[1]) // 2), title, fill=(245, 240, 225), font=font)
    buf = io.BytesIO()
    img.save(buf, format="PNG")

    up = client.post("/api/vision/upload", files={"file": ("screen_zh_my.png", buf.getvalue(), "image/png")}).json()
    assert up["scan"]["matched_ids"] == ["1001", "1002", "1004"]
    assert up["snapshot"]["round_state"]["selection_active"] is True
    assert up["snapshot"]["evaluation"]["cards"][2]["display_name"] == "返璞归真"


def test_patch_gap_detection_and_new_augment_bridge(store: DataStore) -> None:
    assert parse_major_minor("16.24") == (16, 24)
    assert parse_major_minor("16.24.1") == (16, 24)
    assert parse_major_minor("17.1.650.1234") == (17, 1)

    orig_patch = store.latest.get("patch")
    orig_dd = store.ddragon_version
    try:
        store.latest["patch"] = "16.24"
        store.ddragon_version = "16.24.1"
        assert store.get_patch_gap_info("16.24.640.1")["active"] is False
        # Season-offset internal build string (e.g. 26.24 vs 16.24) must not false-trigger
        assert store.get_patch_gap_info("26.24.640.1")["active"] is False

        # NA patch morning: client / DataDragon moves to 17.1 while stats are still 16.24
        gap = store.get_patch_gap_info("17.1.650.2")
        assert gap["active"] is True
        assert gap["client_patch"] == "17.1"
        assert gap["stats_patch"] == "16.24"
    finally:
        store.latest["patch"] = orig_patch
        store.ddragon_version = orig_dd

    # Verify unseen Day-1 CDragon ARAM_* augment evaluates cleanly with patch_bridge note
    unseen_aids = [aid for aid, a in store.augments.items() if not a["in_current_stats"]]
    if unseen_aids:
        res = evaluate_choices(store, "Jinx", [unseen_aids[0], "1001", "1002"])
        unseen_card = next(c for c in res["cards"] if c["id"] == unseen_aids[0])
        assert unseen_card["unseen"] is True
        assert any("新版本新卡" in r["text"] for r in unseen_card["reasons"])


def test_idle_guard_and_atomic_hot_swap(store: DataStore, monkeypatch: pytest.MonkeyPatch) -> None:
    ctrl = AppController(store, start_workers=False)

    # Idle when Offline or in Lobby
    ctrl.game_status["phase"] = "Lobby"
    ctrl.selection_active = False
    assert ctrl.is_busy_in_game() is False

    # Busy during active match or while augment cards are open
    ctrl.game_status["phase"] = "InGame"
    assert ctrl.is_busy_in_game() is True
    ctrl.game_status["phase"] = "Lobby"
    ctrl.selection_active = True
    assert ctrl.is_busy_in_game() is True
    ctrl.selection_active = False

    def _fake_sync(self: DataStore, force: bool = False, timeout: float = 25.0):
        self.load()
        self.last_checked_at = 1766800000.0
        self.last_updated_at = 1766800000.0
        self.last_check_result = "updated" if force else "up_to_date"
        self.last_summary = "模拟增量同步成功"
        return {
            "changed": bool(force),
            "patch": self.latest.get("patch", "16.24"),
            "seq": self.latest.get("seq", 29),
            "matches": self.latest.get("matches", 0),
            "matches_delta": 0,
            "updated_files": ["latest.json"] if force else [],
            "result": self.last_check_result,
            "summary": self.last_summary,
        }

    monkeypatch.setattr(DataStore, "sync", _fake_sync)
    app = create_app(store=store, start_workers=False)
    client = TestClient(app)
    prev_cat_ver = app.state.controller.catalog_version

    # 1. Incremental check (unchanged) updates check metadata without bumping catalog_version
    r1 = client.post("/api/data/sync", json={"force": False}).json()
    assert r1["sync"]["changed"] is False
    assert r1["snapshot"]["dataset"]["last_summary"] == "模拟增量同步成功"
    assert app.state.controller.catalog_version == prev_cat_ver

    # 2. Changed sync atomically swaps DataStore + OCR matcher and increments catalog_version
    r2 = client.post("/api/data/sync", json={"force": True}).json()
    assert r2["sync"]["changed"] is True
    assert app.state.controller.catalog_version == prev_cat_ver + 1
    assert app.state.controller.riot.store is app.state.controller.store
    assert app.state.controller.detector.store is app.state.controller.store


def test_voice_parts_and_core_phrases(store: DataStore) -> None:
    core_phrases = get_core_action_phrases()
    assert len(core_phrases) >= 20
    for must in ("选左卡", "直接选左卡", "留左卡保底，先刷中卡和右卡", "全自动语音播报已激活"):
        assert must in core_phrases

    ez = store.resolve_hero_id("Ezreal")
    assert ez is not None
    _, ha, _ = store.get_hero_band_stats(ez, "all")
    golds = sorted(
        [
            (aid, row["win_rate"])
            for aid, row in ha.items()
            if aid in store.augments and store.augments[aid]["rarity"] == "gold" and row.get("games", 0) > 3000
        ],
        key=lambda x: x[1],
        reverse=True,
    )
    top_card, good_card, bad_1, bad_2 = golds[0][0], golds[8][0], golds[-4][0], golds[-3][0]

    # PICK mode emits split action_text + augment_id/name
    r_pick = evaluate_choices(store, ez, [top_card, bad_1, bad_2], slot_rerolled=[False, False, False])
    vp_pick = r_pick["voice_parts"]
    assert vp_pick["action_text"] in core_phrases
    assert vp_pick["augment_id"] == top_card
    assert vp_pick["augment_name"]

    # REROLL mode emits pure action_text with augment_id=None
    r_roll = evaluate_choices(store, ez, [good_card, bad_1, bad_2], slot_rerolled=[False, False, False])
    vp_roll = r_roll["voice_parts"]
    assert vp_roll["action_text"] in core_phrases
    assert vp_roll["augment_id"] is None


def test_voice_manager_registry_and_wav_stitching(store: DataStore, tmp_path) -> None:
    import json
    import math
    import struct
    import wave

    def _make_wav(path, freq=440.0, sec=0.2, sr=24000):
        path.parent.mkdir(parents=True, exist_ok=True)
        n = int(sec * sr)
        samples = [int(12000 * math.sin(2 * math.pi * freq * i / sr)) for i in range(n)]
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(sr)
            w.writeframes(struct.pack(f"<{n}h", *samples))

    voices_dir = tmp_path / "voices"
    packs_dir = tmp_path / "packs"
    (voices_dir / "refs").mkdir(parents=True)
    (voices_dir / "custom").mkdir(parents=True)
    _make_wav(voices_dir / "refs" / "taffy.wav", freq=523.0, sec=0.3)
    _make_wav(voices_dir / "custom" / "MyVtuber.wav", freq=659.0, sec=0.3)
    (voices_dir / "registry.json").write_text(
        json.dumps({
            "voices": [{
                "id": "taffy",
                "name": "永雏塔菲",
                "badge": "🐱",
                "ref_audio": "refs/taffy.wav",
            }]
        }),
        encoding="utf-8",
    )

    vm = VoiceManager(voices_dir=voices_dir, packs_dir=packs_dir)
    listed = {v["id"]: v for v in vm.list_voices(store=store)}
    assert "browser" in listed
    assert "taffy" in listed
    assert "custom_myvtuber" in listed

    # Verify real bundled VTuber avatars exist locally and are exposed
    from pathlib import Path
    real_vm = VoiceManager()
    avatars_dir = Path(__file__).resolve().parent.parent / "hextool" / "static" / "avatars"
    real_voices = [v for v in real_vm.list_voices(store=store) if v["id"] != "browser" and not v["is_custom"]]
    assert len(real_voices) >= 6
    for rv in real_voices:
        assert rv["avatar"].startswith("/static/avatars/"), rv
        fname = rv["avatar"].split("/static/avatars/", 1)[1]
        assert (avatars_dir / fname).is_file(), f"Missing avatar file for {rv['id']}: {fname}"

    # Seed pre-generated action + augment clips and verify zero-GPU stitching
    act_text = "直接选左卡"
    act_wav = packs_dir / "taffy" / "actions" / f"{text_hash(act_text)}.wav"
    aug_wav = packs_dir / "taffy" / "augments" / "1004.wav"
    _make_wav(act_wav, freq=440.0, sec=0.25)
    _make_wav(aug_wav, freq=660.0, sec=0.25)

    stitched = vm.resolve_audio("taffy", action_text=act_text, augment_id="1004", augment_name="返璞归真", allow_live=False)
    assert stitched is not None and stitched[:4] == b"RIFF"
    with wave.open(io.BytesIO(stitched), "rb") as w:
        assert w.getframerate() == 22050
        assert w.getnchannels() == 1
        dur = w.getnframes() / float(w.getframerate())
        assert dur >= 0.65

    # Missing clip returns None when allow_live=False
    assert vm.resolve_audio("taffy", action_text="不存在的指令", allow_live=False) is None

    # API integration + user_prefs persistence
    app = create_app(store=store, start_workers=False)
    ctrl = app.state.controller
    ctrl.voice_mgr = vm
    ctrl.user_prefs_path = tmp_path / "user_prefs.json"
    client = TestClient(app)

    vs = client.get("/api/voices").json()
    assert any(v["id"] == "taffy" for v in vs["voices"])

    r_hit = client.get("/api/voice/audio", params={"voice_id": "taffy", "action_text": act_text, "augment_id": "1004", "allow_live": "false"})
    assert r_hit.status_code == 200
    assert r_hit.headers["content-type"] == "audio/wav"
    assert r_hit.content[:4] == b"RIFF"

    r_miss = client.get("/api/voice/audio", params={"voice_id": "taffy", "text": "未缓存测试", "allow_live": "false"})
    assert r_miss.status_code == 204

    r_upd = client.post("/api/state", json={"voice_id": "taffy", "voice_speed": 0.95, "live_tts_fallback": True}).json()
    assert r_upd["settings"]["voice_id"] == "taffy"
    assert r_upd["settings"]["voice_speed"] == 0.95
    assert r_upd["voice_status"]["voice_speed"] == 0.95
    assert r_upd["settings"]["live_tts_fallback"] is True
    saved = json.loads((tmp_path / "user_prefs.json").read_text(encoding="utf-8"))
    assert saved["voice_id"] == "taffy"
    assert saved["voice_speed"] == 0.95
    assert saved["live_tts_fallback"] is True


def test_taffy_persona_styling(store: DataStore) -> None:
    vm = VoiceManager()
    # Taffy (natural playful persona; intro gag only on activation, clean augment names without forced 喵)
    assert vm.style_full_cue("taffy", "直接选左卡，返璞归真", action_text="直接选左卡", augment_name="返璞归真") == "别发呆啦，直接拿左卡，返璞归真"
    assert vm.style_full_cue("taffy", "留中卡保底，先刷左卡和右卡", action_text="留中卡保底，先刷左卡和右卡") == "中卡先留着保底哦，快去刷左卡和右卡吧喵！"
    assert vm.style_full_cue("taffy", "全自动语音播报已激活") == "关注永雏塔菲谢谢喵！语音播报已经准备好啦！"
    assert vm.style_full_cue("taffy", "全部偏弱，把右卡也刷了搏一搏", action_text="全部偏弱，把右卡也刷了搏一搏") == "这波全员臭鱼烂虾呀，把右卡也刷了搏一搏吧！"

    # Azuma, Nana7mi, Hazel, Azusa & Nailv expressive natural personas
    assert vm.style_full_cue("azuma", "直接选左卡，返璞归真", action_text="直接选左卡", augment_name="返璞归真") == "别犹豫啦，直接锁左卡，返璞归真"
    assert vm.style_full_cue("azuma", "留中卡保底，先刷左卡和右卡", action_text="留中卡保底，先刷左卡和右卡") == "先把中卡留着保底哦，快去刷左卡和右卡吧！"
    assert vm.style_full_cue("nana7mi", "直接选左卡，返璞归真", action_text="直接选左卡", augment_name="返璞归真") == "哇兄弟，直接锁左卡，返璞归真"
    assert vm.style_full_cue("nana7mi", "留中卡保底，先刷左卡和右卡", action_text="留中卡保底，先刷左卡和右卡") == "兄弟，先留住中卡保底，把左卡和右卡刷了冲上限！"
    assert vm.style_full_cue("hazel", "直接选左卡，返璞归真", action_text="直接选左卡", augment_name="返璞归真") == "这还用想吗，直接锁左卡，返璞归真"
    assert vm.style_full_cue("hazel", "全部偏弱，把右卡也刷了搏一搏", action_text="全部偏弱，把右卡也刷了搏一搏") == "这三张也太抽象了吧，把右卡也刷了搏一搏！"
    assert vm.style_full_cue("azusa", "直接选左卡，返璞归真", action_text="直接选左卡", augment_name="返璞归真") == "哇好强呀，直接锁左卡，返璞归真"
    assert vm.style_full_cue("azusa", "留中卡保底，先刷左卡和右卡", action_text="留中卡保底，先刷左卡和右卡") == "先把中卡留着保底哦，快去刷左卡和右卡试试看！"
    assert vm.style_full_cue("nailv", "直接选左卡，返璞归真", action_text="直接选左卡", augment_name="返璞归真") == "这张超厉害的，直接锁左卡，返璞归真"
    assert vm.style_full_cue("nailv", "语音播报已开启") == "奶绿来陪你选海克斯啦，嗯呢！"

    listed_by_id = {v["id"]: v for v in vm.list_voices(store=store)}
    assert {"azuma", "taffy", "nana7mi", "hazel", "azusa", "nailv"}.issubset(listed_by_id.keys())
    assert listed_by_id["azuma"]["engine"] == "gpt_sovits"

    manifest = vm.build_manifest("taffy", store, "zh_MY", mode="core")
    texts = {m["text"] for m in manifest}
    assert "别发呆啦，直接拿左卡" in texts
    assert "左卡先留着保底哦，快去刷中卡和右卡吧喵！" in texts
    assert "返璞归真" in texts
    assert "关注永雏塔菲谢谢喵！语音播报已经准备好啦！" in texts


def test_english_ui_mode_and_state_persistence(store: DataStore, tmp_path) -> None:
    ez = store.resolve_hero_id("Ezreal")
    assert ez is not None
    allies = [store.resolve_hero_id(x) for x in ("Zed", "Talon", "Jayce", "Pyke")]
    enemies = [store.resolve_hero_id(x) for x in ("Sion", "Ornn", "Leona", "DrMundo", "Swain")]

    res = evaluate_choices(
        store,
        ez,
        ["1001", "1002", "1004"],
        ally_ids=allies,
        enemy_ids=enemies,
        ui_lang="en",
        client_locale="en_US",
    )
    assert res["cards"][0]["slot_label"] == "LEFT"
    assert res["cards"][0]["display_name"] == store.augments["1001"]["name_en"]
    assert res["cards"][0]["sub_name"] == ""
    assert any("Enemy" in d["title"] or "Single-Damage" in d["title"] for d in res["comp"]["diagnostics"])
    assert any(k in res["voice_cue"] for k in ("Pick", "Keep", "reroll"))

    ranked = rank_bench_heroes(
        store,
        candidate_hero_ids=["Ornn", "Zed"],
        locked_ally_ids=[store.resolve_hero_id(x) for x in ("Jinx", "Lux", "Xerath")],
        ui_lang="en",
    )
    ornn_entry = next(x for x in ranked if x["alias"] == "Ornn")
    assert any("Frontline" in n for n in ornn_entry["fit_notes"])

    app = create_app(store=store, start_workers=False)
    app.state.controller.user_prefs_path = tmp_path / "user_prefs.json"
    client = TestClient(app)
    upd = client.post("/api/state", json={"ui_lang": "en"}).json()
    assert upd["settings"]["ui_lang"] == "en"
    assert upd["evaluation"]["cards"][0]["slot_label"] == "LEFT"
    assert upd["item_advice"]["boots"]["item"]["sub_name"] == ""
    assert "ui_lang" in (tmp_path / "user_prefs.json").read_text(encoding="utf-8")
