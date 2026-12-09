"""Bankroll IA foot : quels buteurs jouer ? Remesure chaque nuit (improve_bot), jamais fige.

Wilson, 09/12/2026, apres 0 buteur gagne sur 7 (paris joueur 2-16, -63 EUR) : « je ne veux pas arreter les paris
buteurs, je veux que tu t'ameliores sur le sujet ».
Mesure du 09/12 sur le suivi de TOUS les titulaires cotes (data/foot_player_track.json, 979 buteurs, 72 matchs,
30/11-08/12, buteurs reels verifies contre les feuilles de match) :
  - cote 2,5-5 (la ou la bankroll jouait) : 11 % puis 19 % de buteurs reels selon la periode, pour 28 % annonces par
    la cote et 22 % par notre formule -> le bookmaker y prend une marge enorme, notre « +14 % » etait illusoire ;
  - cote < 2,5 (les stars) : ~50 % de buteurs, comme annonce par la cote -> la marge y est faible ;
  - rejeu a 2 paris par jour : la selection de la bankroll 4/16 (-36 %), les stars < 2,5 8/13 (+23 %), positif sur
    les deux periodes (mais n petit : a confirmer).
D'ou une cote maximale pour les buteurs (scorer_odds_max, 2,50 au depart). Chaque nuit, chaque plafond candidat est
rejoue sur le suivi ; un autre plafond n'est adopte que s'il fait mieux sur les 21 derniers jours avec assez de paris
(MIN_BETS) et un rendement positif. Les passeurs ne changent pas (aucune variante n'est positive sur les deux periodes).
"""
import json
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

TRACK = Path("data/foot_player_track.json")
OUT = Path("data/foot_player_lab.json")
DEFAULT_MAX = 2.50
CAPS = (2.0, 2.5, 3.0, 3.5, 5.0)
LO = 1.25
PER_DAY = 2
RECENT_DAYS = 21
MIN_BETS = 40
MARGIN_GAP = 0.10        # un autre plafond doit battre le plafond en place de 10 points de rendement


def scorer_odds_max():
    """Cote maximale d'un pari buteur de la bankroll (plafond adopte, sinon 2,50)."""
    try:
        return float(json.loads(OUT.read_text(encoding="utf-8")).get("scorer_odds_max") or DEFAULT_MAX)
    except (OSError, ValueError):
        return DEFAULT_MAX


def _candidates():
    import foot_scorer_calib as FSC
    T = json.loads(TRACK.read_text(encoding="utf-8"))
    out = []
    for r in T.get("rows") or []:
        o = r.get("o_goal")
        if not o or r.get("p_goal") is None:
            continue
        pf = min(1 / o * 0.9, 0.95)
        out.append({"day": r["ko"][:10], "eid": r["eid"], "price": o, "p_fair": pf, "p_sim": FSC.cal(r["p_goal"]),
                    "y": r["goal"]})
    return out


def _replay(C, cap, since=None):
    """Comme la bankroll : par jour, les buteurs les plus probables pour le marche, 2 au plus, un par match."""
    by = defaultdict(list)
    for x in C:
        if LO <= x["price"] <= cap and (since is None or x["day"] >= since):
            by[x["day"]].append(x)
    bets = []
    for d, xs in sorted(by.items()):
        used, k = set(), 0
        for x in sorted(xs, key=lambda x: -x["p_fair"]):
            if k >= PER_DAY:
                break
            if x["eid"] in used:
                continue
            bets.append(x); used.add(x["eid"]); k += 1
    n = len(bets)
    w = sum(b["y"] for b in bets)
    roi = sum((b["price"] - 1) if b["y"] else -1 for b in bets) / n if n else None
    return {"n": n, "w": w, "roi": None if roi is None else round(roi, 4)}


def measure(at=None):
    now = datetime.now(timezone.utc)
    C = _candidates()
    since = (now - timedelta(days=RECENT_DAYS)).strftime("%Y-%m-%d")
    table = {str(c): {"tout": _replay(C, c), "recent": _replay(C, c, since)} for c in CAPS}
    cur = scorer_odds_max()
    best = cur
    rc = table.get(str(cur), {}).get("recent") or {}
    for c in CAPS:
        r = table[str(c)]["recent"]
        if r["n"] >= MIN_BETS and r["roi"] is not None and r["roi"] > 0 and \
                (rc.get("roi") is None or r["roi"] >= rc["roi"] + MARGIN_GAP) and \
                (best == cur or r["roi"] > table[str(best)]["recent"]["roi"]):
            best = c
    res = {"at": at or now.isoformat(timespec="minutes"), "scorer_odds_max": best, "avant": cur,
           "lignes": len(C), "table": table}
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return res


def report_line(res):
    t = res["table"][str(res["scorer_odds_max"])]["recent"]
    chg = "" if res["scorer_odds_max"] == res["avant"] else f" (changé : {res['avant']:.2f} → {res['scorer_odds_max']:.2f})"
    alt = " · ".join(f"≤ {float(c):.2f} : {v['recent']['w']}/{v['recent']['n']}"
                     + (f" {100 * v['recent']['roi']:+.0f} %" if v['recent']['roi'] is not None else "")
                     for c, v in res["table"].items())
    return (f"Buteurs de la bankroll : cote max {res['scorer_odds_max']:.2f}{chg} — sur {RECENT_DAYS} j, {t['w']}/{t['n']} "
            f"gagnés. Rejeu par plafond : {alt}")


if __name__ == "__main__":
    r = measure()
    print(report_line(r))
