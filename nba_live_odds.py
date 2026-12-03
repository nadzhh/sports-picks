"""
nba_live_odds.py — collecte des cotes NBA en direct (ESPN core API, fournisseurs « … Live Odds ») pendant les matchs.

Wilson, 01/12/2026 : « parfois tu peux envoyer en live des paris aussi pour les bankroll ». Pas de cote live gardee
apres le match chez ESPN : on releve donc, toutes les LIVE_EVERY_S secondes par match en cours, les lignes live
(ecart, total, cotes de victoire) avec le score et le temps de jeu. Rien n'est parie : une fois quelques semaines
collectees, on mesure si la resimulation en direct bat ces lignes (comme pour les paliers DraftKings).
Appele par la veille (nba_live.py) a chaque cycle ; ne leve jamais d'exception.
"""
import json, time
from datetime import datetime, timedelta, timezone
from pathlib import Path

PATH = Path("data/nba_live_odds.json")
CORE = "https://sports.core.api.espn.com/v2/sports/basketball/leagues/nba"
SCOREBOARD = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard"
LIVE_EVERY_S = 240
KEEP_DAYS = 90
_last = {}


def _row(it):
    p = it.get("provider") or {}
    h, a = it.get("homeTeamOdds") or {}, it.get("awayTeamOdds") or {}
    return {"prov": p.get("id"), "name": p.get("name"), "spread": it.get("spread"), "total": it.get("overUnder"),
            "over": it.get("overOdds"), "under": it.get("underOdds"),
            "ml_h": h.get("moneyLine"), "ml_a": a.get("moneyLine"),
            "sp_h": h.get("spreadOdds"), "sp_a": a.get("spreadOdds")}


def collect(now=None):
    """Releve les cotes des matchs en cours ; renvoie le nombre de releves ajoutes (0 si aucun match en direct)."""
    try:
        from nba_boxdb import _get
        now = now or datetime.now(timezone.utc)
        sb = _get(SCOREBOARD) or {}
        live = []
        for ev in sb.get("events") or []:
            stt = ((ev.get("status") or {}).get("type") or {})
            if stt.get("state") != "in": continue
            comp = (ev.get("competitions") or [{}])[0]
            sc = {c.get("homeAway"): int(c.get("score") or 0) for c in comp.get("competitors") or []}
            live.append((ev["id"], (ev.get("status") or {}).get("period"), (ev.get("status") or {}).get("displayClock"),
                         sc.get("home"), sc.get("away")))
        if not live: return 0
        try:
            D = json.loads(PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            D = {"rows": []}
        cut = (now - timedelta(days=KEEP_DAYS)).isoformat()
        D["rows"] = [r for r in D["rows"] if r.get("at", "") >= cut]
        n = 0
        for gid, per, clock, hs, as_ in live:
            if time.time() - _last.get(gid, 0) < LIVE_EVERY_S: continue
            _last[gid] = time.time()
            odds = _get(f"{CORE}/events/{gid}/competitions/{gid}/odds?lang=en&region=us") or {}
            provs = [_row(it) for it in odds.get("items") or []]
            if not provs: continue
            D["rows"].append({"at": now.isoformat(timespec="seconds"), "gid": gid, "period": per, "clock": clock,
                              "home": hs, "away": as_, "odds": provs})
            n += 1
        if n:
            D["updated"] = now.isoformat(timespec="seconds")
            PATH.write_text(json.dumps(D, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        return n
    except Exception as e:
        print(f"  [!] cotes live NBA : {type(e).__name__}: {e}")
        return 0
