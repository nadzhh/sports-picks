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
    try:
        measure_single(res)
    except Exception as e:
        res["single_erreur"] = f"{type(e).__name__}: {e}"[:200]
    try:
        measure_other(res)
    except Exception as e:
        res["autres_erreur"] = f"{type(e).__name__}: {e}"[:200]
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return res


# ---- paris simples (audit du 09/12) : avantage minimal de la simulation sur le marche, remesure chaque nuit ----
HIST = Path("data/foot_sim_history.json")
EDGES = (0.0, 0.03, 0.05, 0.08)
DEFAULT_EDGE = 0.03
SINGLE_ODDS = (1.25, 3.0)
EDGE_MIN_BETS = 30


def single_edge_min():
    """Avantage minimal (simulation - marche) d'un pari simple foot de la bankroll (adopte, sinon 3 pts)."""
    try:
        v = json.loads(OUT.read_text(encoding="utf-8")).get("single_edge_min")
        return DEFAULT_EDGE if v is None else float(v)
    except (OSError, ValueError):
        return DEFAULT_EDGE


def _singles(since=None):
    """(ecart simu - marche, cote, gagne) des issues 1N2 de l'historique de la simulation (cote DraftKings)."""
    H = json.loads(HIST.read_text(encoding="utf-8")).get("games") or {}
    out = []
    for g in H.values():
        o, pc, f = g.get("odds") or {}, g.get("p_cal") or {}, g.get("final")
        if not f or not pc or not all(o.get(k) for k in "1X2") or (since and g.get("day", "") < since):
            continue
        s = sum(1 / o[k] for k in "1X2")
        res = "1" if f[0] > f[1] else "X" if f[0] == f[1] else "2"
        for k in "1X2":
            if SINGLE_ODDS[0] <= o[k] <= SINGLE_ODDS[1] and pc.get(k) is not None:
                out.append((pc[k] - (1 / o[k]) / s, o[k], k == res))
    return out


def measure_single(res):
    now = datetime.now(timezone.utc)
    since = (now - timedelta(days=RECENT_DAYS)).strftime("%Y-%m-%d")
    R, Rr = _singles(), _singles(since)
    tab = {}
    for e in EDGES:
        for lab, rows in (("tout", R), ("recent", Rr)):
            sel = [r for r in rows if r[0] >= e]
            n = len(sel)
            tab.setdefault(str(e), {})[lab] = {"n": n, "w": sum(r[2] for r in sel),
                                              "roi": round(sum((r[1] - 1) if r[2] else -1 for r in sel) / n, 4) if n else None}
    cur = single_edge_min()
    best = cur
    rc = tab.get(str(cur), {}).get("recent") or {}
    for e in EDGES:
        r = tab[str(e)]["recent"]
        if r["n"] >= EDGE_MIN_BETS and r["roi"] is not None and r["roi"] > 0 and                 (rc.get("roi") is None or r["roi"] >= rc["roi"] + MARGIN_GAP) and                 (best == cur or r["roi"] > tab[str(best)]["recent"]["roi"]):
            best = e
    res.update(single_edge_min=best, single_avant=cur, single_table=tab)
    return res


def report_line(res):
    t = res["table"][str(res["scorer_odds_max"])]["recent"]
    chg = "" if res["scorer_odds_max"] == res["avant"] else f" (changé : {res['avant']:.2f} → {res['scorer_odds_max']:.2f})"
    alt = " · ".join(f"≤ {float(c):.2f} : {v['recent']['w']}/{v['recent']['n']}"
                     + (f" {100 * v['recent']['roi']:+.0f} %" if v['recent']['roi'] is not None else "")
                     for c, v in res["table"].items())
    line = (f"Buteurs de la bankroll : cote max {res['scorer_odds_max']:.2f}{chg} — sur {RECENT_DAYS} j, {t['w']}/{t['n']} "
            f"gagnés. Rejeu par plafond : {alt}")
    for k, lab in (("decisif", "Joueur décisif"), ("passeur", "Passeurs (priorité basse, mise / 2)")):
        v = (res.get(k) or {}).get("recent")
        if v and v["n"]:
            line += f"\n{lab} (cote ≤ {res[k]['cap']:.2f}) sur {RECENT_DAYS} j : {v['w']}/{v['n']} {100 * v['roi']:+.0f} %"
    tt = res.get("totaux")
    if tt and tt["n"]:
        line += (f"\nPlus / moins de buts (sans mise depuis le 09/12) sur {RECENT_DAYS} j : {tt['w']}/{tt['n']} "
                 f"{100 * tt['roi']:+.0f} %")
    if res.get("single_table"):
        e = res["single_edge_min"]
        se = " · ".join(f"≥ +{100 * float(k):.0f} pts : {v['recent']['w']}/{v['recent']['n']}"
                        + (f" {100 * v['recent']['roi']:+.0f} %" if v['recent']['roi'] is not None else "")
                        for k, v in res["single_table"].items())
        line += (f"\nParis simples : la simulation doit dépasser le marché de {100 * e:.0f} pts"
                 + ("" if e == res["single_avant"] else f" (changé, avant {100 * res['single_avant']:.0f} pts)")
                 + f". Rejeu 1N2 sur {RECENT_DAYS} j : {se}")
    return line


# ---- joueur decisif et passeurs (09/12) : suivis chaque nuit sur le meme rejeu (2 par jour, plus probables d'abord) ----
def _cands_other():
    T = json.loads(TRACK.read_text(encoding="utf-8"))
    dec, ast = [], []
    for r in T.get("rows") or []:
        og, oa = r.get("o_goal"), r.get("o_ast")
        if oa:
            ast.append({"day": r["ko"][:10], "eid": r["eid"], "price": oa, "p_fair": min(1 / oa * 0.9, 0.95), "y": r["ast"]})
        if og and oa:
            price = round(1 / (1 - (1 - 1 / og) * (1 - 1 / oa)), 2)      # cote calculee, comme la bankroll
            pf = 1 - (1 - min(1 / og * 0.9, 0.95)) * (1 - min(1 / oa * 0.9, 0.95))
            dec.append({"day": r["ko"][:10], "eid": r["eid"], "price": price, "p_fair": pf, "y": int(r["goal"] or r["ast"])})
    return dec, ast


def measure_other(res):
    now = datetime.now(timezone.utc)
    since = (now - timedelta(days=RECENT_DAYS)).strftime("%Y-%m-%d")
    dec, ast = _cands_other()
    res["decisif"] = {"cap": res["scorer_odds_max"], "recent": _replay(dec, res["scorer_odds_max"], since)}
    res["passeur"] = {"cap": 5.0, "recent": _replay(ast, 5.0, since)}
    # plus / moins de buts : sortis des mises le 09/12, suivis sans mise (fantomes de la bankroll)
    try:
        st = json.loads(Path("data/foot_bankroll.json").read_text(encoding="utf-8"))
        tot = [x for x in st.get("shadow") or [] if x.get("status") in ("won", "lost") and x.get("day", "") >= since
               and str(x["legs"][0]["pj"].get("label", "")).startswith(("Plus de", "Moins de"))]
        n = len(tot)
        res["totaux"] = {"n": n, "w": sum(x["status"] == "won" for x in tot),
                         "roi": round(sum((x["odds"] - 1) if x["status"] == "won" else -1 for x in tot) / n, 4) if n else None}
    except (OSError, ValueError, KeyError, IndexError):
        pass
    return res


if __name__ == "__main__":
    r = measure()
    print(report_line(r))
