"""Cotes DraftKings de la NHL via ESPN (gratuit) : vainqueur (prolongation et tirs au but compris) et total de buts.

Wilson, 07/12/2026 : « ajoute le NHL / tennis dans les paris (pas dans l'interface), juste dans les paris ». Les matchs
NHL entrent dans la Bankroll IA basket (meme nuit US, meme moteur foot_bankroll sp="nba") comme les lignes de match :
probabilite du marche sans marge (aucune simulation NHL), reglement par le score final ESPN (ev_scan._espn_result,
qui compte prolongation et tirs au but comme DraftKings). Format des entrees = ev_scan["fair"], comme espn_foot_odds.
"""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

PATH = Path("data/espn_nhl_odds.json")
CORE = "https://sports.core.api.espn.com/v2/sports/hockey/leagues/nhl/events/{eid}/competitions/{eid}/odds"
SB = "https://site.api.espn.com/apis/site/v2/sports/hockey/nhl/scoreboard?dates={day}"
EVERY = timedelta(hours=2)
HORIZON = timedelta(hours=36)


def _dec(am):
    try:
        am = float(am)
    except (TypeError, ValueError):
        return None
    if am == 0: return None
    return round(1 + am / 100, 3) if am > 0 else round(1 + 100 / -am, 3)


def _get(url):
    from nba_boxdb import _get as eget
    return eget(url) or {}


def load():
    try:
        return json.loads(PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"at": None, "fair": {}}


def due(now=None):
    now = now or datetime.now(timezone.utc)
    at = load().get("at")
    return not at or now - datetime.fromisoformat(at) >= EVERY


def entry(e, now):
    c = (e.get("competitions") or [{}])[0]
    sides = {x.get("homeAway"): (x.get("team") or {}).get("displayName", "") for x in c.get("competitors") or []}
    home, away = sides.get("home"), sides.get("away")
    if not home or not away: return None
    od = _get(CORE.format(eid=e["id"]) + "?lang=en&region=us")
    dk = next((it for it in od.get("items") or [] if str((it.get("provider") or {}).get("id")) == "100"), None)
    if not dk: return None
    h, a = _dec((dk.get("homeTeamOdds") or {}).get("moneyLine")), _dec((dk.get("awayTeamOdds") or {}).get("moneyLine"))
    if not (h and a): return None
    lines, fr, keys = [], {}, {}
    s = 1 / h + 1 / a
    for lab, price, key in ((f"Victoire {home}", h, ["h2h", home, None]), (f"Victoire {away}", a, ["h2h", away, None])):
        lines.append([lab, round(1 / ((1 / price) / s), 3)]); fr[lab] = [price, "DraftKings"]; keys[lab] = key
    ou, o, u = dk.get("overUnder"), _dec(dk.get("overOdds")), _dec(dk.get("underOdds"))
    if ou and o and u:
        t = 1 / o + 1 / u
        for lab, price, nm in ((f"Plus de {ou:g} buts", o, "Over"), (f"Moins de {ou:g} buts", u, "Under")):
            lines.append([lab, round(1 / ((1 / price) / t), 3)]); fr[lab] = [price, "DraftKings"]; keys[lab] = ["totals", nm, float(ou)]
    return {"sport": "nhl", "league": "NHL", "home": home, "away": away, "commence": e["date"],
            "at": now.isoformat(timespec="minutes"), "lines": lines, "fr": fr, "keys": keys, "espn": "hockey/nhl",
            "espn_id": str(e["id"]), "src": "DraftKings (ESPN)"}


def scan(now=None, dry=False):
    """Releve les cotes DraftKings des matchs NHL des 36 h. Renvoie le nombre de matchs cotes."""
    now = now or datetime.now(timezone.utc)
    fair = {k: v for k, v in (load().get("fair") or {}).items()
            if datetime.fromisoformat(v["commence"].replace("Z", "+00:00")) > now}
    n = 0
    for k in range(3):
        day = (now + timedelta(days=k - 1)).strftime("%Y%m%d")
        for e in (_get(SB.format(day=day)).get("events") or []):
            try:
                ko = datetime.fromisoformat(e["date"].replace("Z", "+00:00"))
            except (KeyError, ValueError):
                continue
            if not timedelta(0) < ko - now <= HORIZON: continue
            if ((e.get("status") or {}).get("type") or {}).get("state") not in (None, "pre"): continue
            try:
                v = entry(e, now)
            except Exception as ex:
                print(f"  [!] cotes NHL {e.get('id')} : {type(ex).__name__}: {ex}")
                v = None
            if v:
                fair["nhl|" + v["espn_id"]] = v; n += 1
    if not dry: PATH.write_text(json.dumps({"at": now.isoformat(timespec="minutes"), "fair": fair}, ensure_ascii=False, indent=0),
                                encoding="utf-8")
    print(f"[espn nhl] {n} match(s) cote(s) DraftKings dans les 36 h")
    return n


def fair_entries():
    now = datetime.now(timezone.utc)
    return {k: v for k, v in (load().get("fair") or {}).items()
            if datetime.fromisoformat(v["commence"].replace("Z", "+00:00")) > now}


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8")
    scan(dry="--dry" in sys.argv)
    for v in list(fair_entries().values())[:5]:
        print(v["home"], "-", v["away"], v["commence"], v["lines"])
