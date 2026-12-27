"""Read-only Riot Live Client Data API (127.0.0.1:2999) & LCU Local API connector.

Safety boundaries:
- Strictly read-only localhost HTTP GET calls to Riot's official local endpoints.
- Never reads game process memory, never injects DLLs, never simulates input.
- Automatically detects:
  1. In-Game 5v5 full team composition (my hero, 4 allies, 5 enemies) via port 2999
  2. Champ Select my hero, teammates, and ARAM bench champions via LCU API
  3. Loading screen 5v5 composition via LCU `/lol-gameflow/v1/session`
"""

from __future__ import annotations

import logging
import re
from typing import Any

import httpx
import psutil

from .data_store import DataStore

log = logging.getLogger(__name__)

LIVE_CLIENT_BASE = "https://127.0.0.1:2999/liveclientdata"
_PORT_RE = re.compile(r"--app-port=(\d+)")
_TOKEN_RE = re.compile(r"--remoting-auth-token=([^\s\"']+)")
_LOCALE_RE = re.compile(r"--locale=([A-Za-z_]+)")
_REGION_RE = re.compile(r"--region=([A-Za-z0-9_]+)")


def _is_ok(resp: Any) -> bool:
    val = getattr(resp, "is_success", None)
    if isinstance(val, bool):
        return val
    return bool(getattr(resp, "ok", False))


def _norm_riot_name(name: str | None) -> str:
    if not name:
        return ""
    s = str(name).strip().lower()
    return s.split("#", 1)[0].strip()


class RiotLiveConnector:
    """Polls local League game & client endpoints for live 5v5 team state."""

    def __init__(self, store: DataStore) -> None:
        self.store = store
        self._session = httpx.Client(verify=False, timeout=1.0)  # nosec B501  # Riot official localhost self-signed cert
        self._lcu_auth: tuple[int, str] | None = None
        self.client_locale: str = ""
        self.client_region: str = ""
        self.client_version: str = ""

    def close(self) -> None:
        try:
            self._session.close()
        except Exception:
            pass

    # ------------------------------------------------------------------
    # 1. Live Client Data API (In-Game port 2999)
    # ------------------------------------------------------------------

    def poll_live_client(self) -> dict[str, Any] | None:
        """Query Riot's official Live Client Data API on 127.0.0.1:2999."""
        try:
            r_players = self._session.get(f"{LIVE_CLIENT_BASE}/playerlist", timeout=0.6)
            if not _is_ok(r_players):
                return None
            players = r_players.json()
            if not isinstance(players, list) or not players:
                return None
        except (httpx.HTTPError, ValueError, OSError):
            return None

        active_name = ""
        current_gold = 0
        active_level = 0
        try:
            r_active = self._session.get(f"{LIVE_CLIENT_BASE}/activeplayer", timeout=0.5)
            if _is_ok(r_active):
                adata = r_active.json()
                if isinstance(adata, dict):
                    active_name = str(adata.get("riotId") or adata.get("summonerName") or "")
                    try:
                        current_gold = max(0, int(round(float(adata.get("currentGold") or 0))))
                    except (TypeError, ValueError):
                        current_gold = 0
                    try:
                        active_level = int(adata.get("level") or 0)
                    except (TypeError, ValueError):
                        active_level = 0
        except (httpx.HTTPError, ValueError, OSError):
            pass

        game_time_sec = 0.0
        try:
            r_gs = self._session.get(f"{LIVE_CLIENT_BASE}/gamestats", timeout=0.4)
            if _is_ok(r_gs):
                gdata = r_gs.json()
                if isinstance(gdata, dict):
                    game_time_sec = max(0.0, round(float(gdata.get("gameTime") or 0.0), 1))
        except (httpx.HTTPError, ValueError, OSError):
            pass

        if not active_name:
            try:
                r_active_name = self._session.get(f"{LIVE_CLIENT_BASE}/activeplayername", timeout=0.5)
                if _is_ok(r_active_name):
                    val = r_active_name.json()
                    active_name = str(val) if val else ""
            except (httpx.HTTPError, ValueError, OSError):
                pass

        active_norm = _norm_riot_name(active_name)
        me_entry: dict[str, Any] | None = None
        for p in players:
            if not isinstance(p, dict):
                continue
            candidates = (
                p.get("riotId"),
                p.get("summonerName"),
                p.get("riotIdGameName"),
            )
            if active_name and any(str(c or "").strip().lower() == active_name.strip().lower() for c in candidates):
                me_entry = p
                break
            if active_norm and any(_norm_riot_name(str(c or "")) == active_norm for c in candidates):
                me_entry = p
                break

        if me_entry is None:
            me_entry = players[0]

        my_team_code = me_entry.get("team", "ORDER")
        self_player = self._parse_live_player(me_entry, "self")
        if self_player and active_level and not self_player.get("level"):
            self_player["level"] = active_level
        my_hero_id = self_player["hero_id"] if self_player else None
        ally_ids: list[str] = []
        enemy_ids: list[str] = []
        ally_players: list[dict[str, Any]] = []
        enemy_players: list[dict[str, Any]] = []

        for p in players:
            if not isinstance(p, dict) or p is me_entry:
                continue
            is_ally = p.get("team") == my_team_code
            parsed = self._parse_live_player(p, "ally" if is_ally else "enemy")
            if not parsed or not parsed.get("hero_id"):
                continue
            if is_ally:
                ally_ids.append(parsed["hero_id"])
                ally_players.append(parsed)
            else:
                enemy_ids.append(parsed["hero_id"])
                enemy_players.append(parsed)

        return {
            "connected": True,
            "phase": "InGame",
            "source": "LiveClient:2999",
            "active_player": active_name or me_entry.get("riotId") or me_entry.get("summonerName") or "",
            "my_hero_id": my_hero_id,
            "ally_ids": ally_ids[:4],
            "enemy_ids": enemy_ids[:5],
            "bench_hero_ids": [],
            "live_match": {
                "in_game": True,
                "current_gold": current_gold,
                "game_time_sec": game_time_sec,
                "self": self_player,
                "allies": ally_players[:4],
                "enemies": enemy_players[:5],
            },
        }

    def _parse_live_player(self, player: dict[str, Any], role: str) -> dict[str, Any] | None:
        hid = self._resolve_player_hero(player)
        if not hid:
            return None
        raw_sc = player.get("scores")
        scores_raw: dict[str, Any] = raw_sc if isinstance(raw_sc, dict) else {}
        items_out: list[dict[str, Any]] = []
        for it in player.get("items") or []:
            if not isinstance(it, dict) or it.get("itemID") is None:
                continue
            try:
                iid = str(int(it["itemID"]))
            except (TypeError, ValueError):
                iid = str(it["itemID"]).strip()
            if not iid or iid == "0":
                continue
            items_out.append({
                "id": iid,
                "count": int(it.get("count") or 1),
                "price": int(it.get("price") or 0),
                "slot": int(it.get("slot") or 0),
            })
        return {
            "hero_id": hid,
            "team": role,
            "riot_id": str(player.get("riotId") or player.get("summonerName") or ""),
            "level": int(player.get("level") or 0),
            "is_dead": bool(player.get("isDead", False)),
            "respawn_timer": round(float(player.get("respawnTimer") or 0.0), 1),
            "scores": {
                "kills": int(scores_raw.get("kills") or 0),
                "deaths": int(scores_raw.get("deaths") or 0),
                "assists": int(scores_raw.get("assists") or 0),
            },
            "items": items_out,
        }

    def _resolve_player_hero(self, player: dict[str, Any]) -> str | None:
        for field in ("rawChampionName", "championName"):
            raw = player.get(field)
            if raw:
                hid = self.store.resolve_hero_id(str(raw))
                if hid:
                    return hid
        return None

    # ------------------------------------------------------------------
    # 2. LCU Local API (Champ Select & Loading Screen)
    # ------------------------------------------------------------------

    def _find_lcu_credentials(self) -> tuple[int, str] | None:
        if self._lcu_auth is not None:
            return self._lcu_auth
        try:
            for proc in psutil.process_iter(["name", "cmdline"]):
                name = (proc.info.get("name") or "").lower()
                if name not in ("leagueclientux.exe", "leagueclientux"):
                    continue
                cmdline = " ".join(proc.info.get("cmdline") or [])
                m_loc = _LOCALE_RE.search(cmdline)
                m_reg = _REGION_RE.search(cmdline)
                if m_loc:
                    self.client_locale = m_loc.group(1)
                if m_reg:
                    self.client_region = m_reg.group(1)
                m_port = _PORT_RE.search(cmdline)
                m_tok = _TOKEN_RE.search(cmdline)
                if m_port and m_tok:
                    self._lcu_auth = (int(m_port.group(1)), m_tok.group(1))
                    return self._lcu_auth
        except (psutil.Error, OSError):
            pass
        return None

    def _lcu_get(self, path: str) -> Any | None:
        creds = self._find_lcu_credentials()
        if not creds:
            return None
        port, token = creds
        try:
            r = self._session.get(
                f"https://127.0.0.1:{port}{path}",
                auth=("riot", token),
                timeout=0.6,
            )
            if r.status_code in (401, 403):
                self._lcu_auth = None
                self.client_version = ""
                return None
            if not _is_ok(r):
                return None
            return r.json()
        except (httpx.HTTPError, ValueError, OSError):
            self._lcu_auth = None
            self.client_version = ""
            return None

    def _refresh_lcu_version(self) -> None:
        if self.client_version or not self._lcu_auth:
            return
        ver = self._lcu_get("/lol-patch/v1/game-version")
        if isinstance(ver, str) and ver.strip():
            self.client_version = ver.strip()

    def poll_lcu(self) -> dict[str, Any] | None:
        """Query LCU Local API for ChampSelect or GameStart/InProgress."""
        phase = self._lcu_get("/lol-gameflow/v1/gameflow-phase")
        if not isinstance(phase, str):
            return None

        if phase == "ChampSelect":
            sess = self._lcu_get("/lol-champ-select/v1/session")
            if not isinstance(sess, dict):
                return {"connected": True, "phase": phase, "source": "LCU", "my_hero_id": None,
                        "ally_ids": [], "enemy_ids": [], "bench_hero_ids": []}
            local_cell = sess.get("localPlayerCellId")
            my_hero_id: str | None = None
            ally_ids: list[str] = []
            for member in sess.get("myTeam") or []:
                if not isinstance(member, dict):
                    continue
                cid = member.get("championId") or member.get("championPickIntent") or 0
                hid = self.store.resolve_hero_id(cid) if cid else None
                if member.get("cellId") == local_cell:
                    my_hero_id = hid
                elif hid:
                    ally_ids.append(hid)

            bench_ids: list[str] = []
            for b in sess.get("benchChampions") or []:
                cid = b.get("championId") if isinstance(b, dict) else None
                hid = self.store.resolve_hero_id(cid) if cid else None
                if hid:
                    bench_ids.append(hid)

            return {
                "connected": True,
                "phase": "ChampSelect",
                "source": "LCU",
                "my_hero_id": my_hero_id,
                "ally_ids": ally_ids[:4],
                "enemy_ids": [],
                "bench_hero_ids": bench_ids,
                "live_match": None,
            }

        if phase in ("GameStart", "InProgress", "Reconnect"):
            gf = self._lcu_get("/lol-gameflow/v1/session")
            me_sum = self._lcu_get("/lol-summoner/v1/current-summoner")
            my_puuid = (me_sum or {}).get("puuid") if isinstance(me_sum, dict) else None
            my_sum_id = (me_sum or {}).get("summonerId") if isinstance(me_sum, dict) else None

            gdata = (gf or {}).get("gameData") or {}
            t1 = gdata.get("teamOne") or []
            t2 = gdata.get("teamTwo") or []

            def _is_me(entry: dict[str, Any]) -> bool:
                if my_puuid and entry.get("puuid") == my_puuid:
                    return True
                if my_sum_id and entry.get("summonerId") == my_sum_id:
                    return True
                return False

            in_t2 = any(isinstance(p, dict) and _is_me(p) for p in t2)
            own_team, opp_team = (t2, t1) if in_t2 else (t1, t2)
            my_hero_id = None
            ally_ids = []
            enemy_ids = []
            for p in own_team:
                if not isinstance(p, dict):
                    continue
                hid = self.store.resolve_hero_id(p.get("championId"))
                if _is_me(p) and hid:
                    my_hero_id = hid
                elif hid:
                    ally_ids.append(hid)
            for p in opp_team:
                if isinstance(p, dict):
                    hid = self.store.resolve_hero_id(p.get("championId"))
                    if hid:
                        enemy_ids.append(hid)

            if my_hero_id or ally_ids or enemy_ids:
                return {
                    "connected": True,
                    "phase": phase,
                    "source": "LCU",
                    "my_hero_id": my_hero_id,
                    "ally_ids": ally_ids[:4],
                    "enemy_ids": enemy_ids[:5],
                    "bench_hero_ids": [],
                    "live_match": None,
                }

        return {
            "connected": True,
            "phase": phase,
            "source": "LCU",
            "my_hero_id": None,
            "ally_ids": [],
            "enemy_ids": [],
            "bench_hero_ids": [],
            "live_match": None,
        }

    def poll(self) -> dict[str, Any]:
        """Prefer LiveClient:2999 when in-game; fall back to LCU; else idle."""
        self._find_lcu_credentials()
        self._refresh_lcu_version()
        live = self.poll_live_client()
        if live and live.get("my_hero_id"):
            live["locale"] = self.client_locale
            live["region"] = self.client_region
            live["client_version"] = self.client_version
            return live
        lcu = self.poll_lcu()
        if lcu:
            lcu["locale"] = self.client_locale
            lcu["region"] = self.client_region
            lcu["client_version"] = self.client_version
            return lcu
        return {
            "connected": False,
            "phase": "Offline",
            "source": "none",
            "locale": self.client_locale,
            "region": self.client_region,
            "client_version": self.client_version,
            "my_hero_id": None,
            "ally_ids": [],
            "enemy_ids": [],
            "bench_hero_ids": [],
            "live_match": None,
        }
