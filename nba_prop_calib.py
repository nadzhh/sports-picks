"""Calage des probabilites de props NBA (Wilson, 09/11/2026 : « c'est a l'algorithme de mieux faire son travail »).

La simulation seule est trop sure d'elle (selection du simulateur : 61 % annonces, 52 % gagnes) et le bookmaker
surcote les « plus de » (2025-26 : over 48,0 % reel pour 49,5 % sans marge ; 2026-27 : 47,5 % pour 49,5 %). Plutot que de
retirer des stats ou un cote, on apprend PAR STAT, sur les rejeux de la simulation contre les vraies lignes
(nba_backtest.py --blind, deux saisons) :

    logit p = logit(p_marche) + biais[stat] + poids[stat] x (logit(p_simu) - logit(p_marche))

(biais = ce que le marche sans marge rate en moyenne sur cette stat, poids = la part de l'avis de la simulation qui
apporte vraiment quelque chose). La ligne du marche garde un coefficient 1 : un coefficient libre devenait instable
(PRA 0,23 sur 2025-26). Mesures du 09/11 : appris sur 2025-26, teste sur 2026-27 log-loss 0,6847 contre 0,6857 pour le
marche et 0,6855 pour l'ancien melange fixe (marche + 10 % de l'ecart) ; sur les 966 paris reels de la selection du
simulateur (production, jamais vus) 0,6787 contre 0,6824 (marche) et 0,6812 (ancien melange).

Refait chaque nuit par improve_bot (data/nba_prop_calib.json), garde seulement s'il bat le marche hors echantillon.
"""
import json
import math
from pathlib import Path

PATH = Path("data/nba_prop_calib.json")
L2 = 5.0   # retrait vers 0 (aucune correction) des deux coefficients d'une stat : peu de donnees -> peu de correction
_COEF = None


def _logit(p):
    p = min(max(p, 1e-3), 1 - 1e-3)
    return math.log(p / (1 - p))


def coefs():
    global _COEF
    if _COEF is None:
        try:
            _COEF = json.loads(PATH.read_text(encoding="utf-8")).get("coef") or {}
        except (OSError, ValueError):
            _COEF = {}
    return _COEF


def p_over(stat, p_sim, p_mkt):
    """Probabilite calee de l'over (stat inconnue : marche + biais moyen, sans avis de la simulation)."""
    c = coefs()
    a, w = c.get(stat) or c.get("_all") or (0.0, 0.0)
    z = _logit(p_mkt) + a + w * (_logit(p_sim) - _logit(p_mkt))
    return 1 / (1 + math.exp(-z))


def p_side(stat, p_sim_over, p_mkt_over, over, x=None):
    """x = signaux du prop (nba_lab.x_for) : modele du labo d'analyses s'il a adopte des analyses, sinon le calage."""
    p = None
    if x is not None:
        try:
            import nba_lab
            p = nba_lab.p_over(stat, p_sim_over, p_mkt_over, x)
        except Exception:
            p = None
    if p is None:
        p = p_over(stat, p_sim_over, p_mkt_over)
    p = live_adjust(p, p_sim_over, p_mkt_over)
    return p if over else 1 - p


# ---------------------------------------------------------------- couche « direct » (03/12/2026)
# Le calage ci-dessus est appris sur des REJEUX de la simulation (nba_backtest --blind : sans les statuts et
# compositions connus le jour J). Sur les vraies soirees suivies, quand la simulation du jour s'ecarte du marche de
# 5 pts ou plus, la reussite depasse le marche de ~7 pts (879 cartes Props du soir, 17/11-03/12, stable sur les deux
# moitiees) : la simulation en direct en sait plus que ses rejeux. Couche residuelle par-dessus le calage :
#     logit p = logit(p_cale) + a + w x (logit p_simu - logit p_marche)
# apprise chaque nuit (improve_bot) sur les props reelles reglees (cartes Props du soir + selections du simulateur),
# ADOPTEE seulement si elle bat le calage sur les semaines les plus recentes pour chaque decoupage LIVE_SPLITS ;
# sinon a = w = 0 (aucun effet). La base de l'apprentissage est toujours le calage SANS cette couche (pas de boucle).
LIVE_PATH = Path("data/nba_prop_live.json")
LIVE_SPLITS = (0.7, 0.8)    # appris sur les 70 % / 80 % plus anciens, juge sur le reste (le plus recent)
LIVE_MIN = 2000
_LIVE = None


def live_coef():
    global _LIVE
    if _LIVE is None:
        try:
            d = json.loads(LIVE_PATH.read_text(encoding="utf-8"))
            _LIVE = tuple(d["coef"]) if d.get("adopted") else (0.0, 0.0)
        except (OSError, ValueError, KeyError):
            _LIVE = (0.0, 0.0)
    return _LIVE


def live_adjust(p_over_base, p_sim_over, p_mkt_over):
    a, w = live_coef()
    if not a and not w: return p_over_base
    z = _logit(p_over_base) + a + w * (_logit(p_sim_over) - _logit(p_mkt_over))
    return 1 / (1 + math.exp(-z))


def live_rows():
    """[(date, p_sim_over, p_mkt_over, over_reel, stat)] des props reelles reglees, une fois chacune, par date."""
    rows = {}
    try:
        T = json.loads(Path("data/props_edge_track.json").read_text(encoding="utf-8")).get("props") or []
    except (OSError, ValueError):
        T = []
    for p in T:   # cartes « Props du soir » (lignes DraftKings ; les REB+AST deduites ont leur propre formule)
        if p.get("type") != "dk" or p.get("result") not in ("win", "loss") or p.get("p_sim") is None \
                or p.get("actual") is None or p["actual"] == p["line"]: continue
        o = p["side"] == "o"
        rows[(str(p["gid"]), str(p["id"]), p["stat"], float(p["line"]))] = (
            p["ko"], p["p_sim"] if o else 1 - p["p_sim"], p["p_mkt"] if o else 1 - p["p_mkt"], p["actual"] > p["line"], p["stat"])
    try:
        S = json.loads(Path("data/nba_sim_picks.json").read_text(encoding="utf-8")).get("picks") or {}
    except (OSError, ValueError):
        S = {}
    for p in S.values():   # selections du simulateur (avis a la premiere apparition)
        if p.get("result") not in ("win", "loss") or p.get("actual") is None or p["actual"] == p["line"] \
                or p.get("first_p_sim") is None or p.get("first_p_mkt") is None: continue
        o = p["side"] == "o"
        rows.setdefault((str(p["gid"]), str(p["id"]), p["stat"], float(p["line"])), (
            p["date"], p["first_p_sim"] if o else 1 - p["first_p_sim"], p["first_p_mkt"] if o else 1 - p["first_p_mkt"],
            p["actual"] > p["line"], p["stat"]))
    return sorted(rows.values())


def _fit_res(X, l2=L2):
    import numpy as np
    off = np.array([r[0] for r in X]); M = np.c_[np.ones(len(X)), [r[1] for r in X]]; y = np.array([r[2] for r in X])
    w = np.zeros(2)
    for _ in range(50):
        q = 1 / (1 + np.exp(-(off + M @ w)))
        w -= np.linalg.solve((M.T * (q * (1 - q))) @ M + l2 * np.eye(2), M.T @ (q - y) + l2 * w)
    return [round(float(w[0]), 4), round(max(float(w[1]), 0.0), 4)]


def _ll_res(X, w=(0.0, 0.0)):
    s = 0.0
    for off, d, y in X:
        q = 1 / (1 + math.exp(-(off + w[0] + w[1] * d)))
        s -= math.log(q if y else 1 - q)
    return round(s / len(X), 5)


def refit_live(at):
    """Remesure de la couche directe ; ecrit data/nba_prop_live.json (adopted, coef, tests) et renvoie le rapport."""
    global _LIVE
    R = live_rows()
    rep = {"at": at, "n": len(R), "adopted": False, "coef": [0.0, 0.0]}
    if len(R) < LIVE_MIN:
        rep["note"] = f"moins de {LIVE_MIN} props reelles reglees"
    else:
        X = [(_logit(p_over(st, ps, pm)), _logit(ps) - _logit(pm), float(y)) for _, ps, pm, y, st in R]
        rep["tests"] = []
        for frac in LIVE_SPLITS:
            c = int(len(X) * frac); w = _fit_res(X[:c])
            rep["tests"].append({"depuis": R[c][0][:10], "n": len(X) - c, "w": w,
                                 "cale": _ll_res(X[c:]), "direct": _ll_res(X[c:], w)})
        rep["adopted"] = all(t["direct"] < t["cale"] for t in rep["tests"])
        if rep["adopted"]: rep["coef"] = _fit_res(X)
        else: rep["note"] = "ne bat pas le calage sur les semaines recentes : couche inactive"
    LIVE_PATH.write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    _LIVE = tuple(rep["coef"]) if rep["adopted"] else (0.0, 0.0)
    return rep


# ---------------------------------------------------------------- apprentissage (numpy seulement ici)
def _fit_one(rows, l2=L2):
    import numpy as np
    pm = np.clip(np.array([r[1] for r in rows]), 1e-3, 1 - 1e-3); ps = np.clip(np.array([r[0] for r in rows]), 1e-3, 1 - 1e-3)
    y = np.array([float(r[2]) for r in rows])
    off = np.log(pm / (1 - pm)); X = np.c_[np.ones(len(rows)), np.log(ps / (1 - ps)) - off]
    w = np.zeros(2)
    for _ in range(50):
        p = 1 / (1 + np.exp(-(off + X @ w)))
        w -= np.linalg.solve((X.T * (p * (1 - p))) @ X + l2 * np.eye(2), X.T @ (p - y) + l2 * w)
    # poids >= 0 : une simulation sans apport sur une stat (PA, PRA en 2025-26) est ignoree, pas prise a contre-pied
    return [round(float(w[0]), 4), round(max(float(w[1]), 0.0), 4)]


def fit(rows):
    """rows : [(p_sim_over, p_mkt_over, over_reel, stat)] -> {stat: [biais, poids], "_all": [...]}."""
    by = {}
    for r in rows: by.setdefault(r[3], []).append(r)
    out = {s: _fit_one(R) for s, R in by.items() if len(R) >= 200}
    out["_all"] = _fit_one(rows)
    return out


def logloss(rows, coef=None):
    """(log-loss marche, log-loss calee) ; coef=None -> coefficients en service."""
    global _COEF
    keep = _COEF
    if coef is not None: _COEF = coef
    try:
        lm = lc = 0.0
        for ps, pm, y, st in rows:
            q = p_over(st, ps, pm); m = min(max(pm, 1e-4), 1 - 1e-4)
            lm -= math.log(m if y else 1 - m); lc -= math.log(q if y else 1 - q)
        return round(lm / len(rows), 5), round(lc / len(rows), 5)
    finally:
        _COEF = keep


def refit(old_rows, cur_rows, at, notes=None):
    """Apprend sur la saison passee, juge sur la saison en cours (hors echantillon) ; si le calage bat le marche,
    les coefficients de service sont refaits sur les deux saisons et ecrits. Renvoie le rapport."""
    global _COEF
    rep = {"at": at, "n": [len(old_rows), len(cur_rows)]}
    if len(old_rows) < 2000 or len(cur_rows) < 500:
        rep["note"] = "pas assez de props pour recaler"; return rep
    test = logloss(cur_rows, fit(old_rows))
    rep["test"] = {"marche": test[0], "cale": test[1]}
    if test[1] >= test[0]:
        rep["note"] = "le calage ne bat pas le marche hors echantillon : coefficients precedents gardes"; return rep
    coef = fit(old_rows + cur_rows)
    PATH.write_text(json.dumps({"at": at, "coef": coef, "test": rep["test"], "n": rep["n"]}, ensure_ascii=False, indent=1),
                    encoding="utf-8")
    _COEF = coef
    rep["coef"] = coef
    return rep


def rows_from_backtest(path):
    D = json.loads(Path(path).read_text(encoding="utf-8"))
    return [(r["p_sim"], r["p_mkt"], r["actual"] > r["line"], r["stat"]) for r in D.get("real") or []
            if r["actual"] != r["line"] and r.get("p_play", 1) >= 0.9]


if __name__ == "__main__":
    import sys
    from datetime import datetime, timezone
    old, cur = sys.argv[1], sys.argv[2]   # fichiers backtest_*.json : saison passee, saison en cours
    print(json.dumps(refit(rows_from_backtest(old), rows_from_backtest(cur),
                           datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M+00:00")), ensure_ascii=False, indent=1))
