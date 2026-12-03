"""Recalage des probabilites « buteur » de la simulation foot sur les vrais buteurs des matchs passes.

Wilson, 03/12/2026 : « il faut que tu prennes les stats des matchs de la veille [...] le but est que les simulations
s'ameliorent aussi en fonction des matchs de la veille ». La remesure de nuit (improve_bot) ne jugeait la simulation
foot que sur le 1X2, +2,5 buts et les deux marquent : les buteurs reels n'entraient nulle part.
Mesure du 03/12 (323 matchs a liste de buteurs complete, 1 840 predictions, 27/10-02/12) : annonces 30 % -> 20 % reels,
40 % -> 33 %, 51 % -> 39 %, 67 % -> 46 %. Les paris buteurs du defi (sim 42 % contre marche 29 %) prenaient justement
ces ecarts : 0 sur 4.

    logit p = a + b x logit(p_simu)

appris chaque nuit sur data/foot_sim_history.json (matchs dont le nombre de buteurs = le score : les listes
incompletes, buts contre son camp ou petites equipes de coupe, feraient croire a des rates). ADOPTE seulement s'il
bat la probabilite brute sur les semaines les plus recentes pour chaque decoupage SPLITS ; sinon aucun effet.
Les probabilites brutes restent celles enregistrees dans l'historique (pas de boucle).
"""
import json
import math
import unicodedata
from pathlib import Path

PATH = Path("data/foot_scorer_calib.json")
HIST = Path("data/foot_sim_history.json")
SPLITS = (0.7, 0.8)
MIN_ROWS = 800
_C = None


def _logit(p):
    p = min(max(p, 1e-3), 1 - 1e-3)
    return math.log(p / (1 - p))


def _n(s):
    return unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower().strip()


def coef():
    global _C
    if _C is None:
        try:
            d = json.loads(PATH.read_text(encoding="utf-8"))
            _C = tuple(d["coef"]) if d.get("adopted") else None
        except (OSError, ValueError, KeyError):
            _C = None
    return _C


def cal(p):
    """Probabilite buteur recalee (inchangee si le recalage n'est pas adopte)."""
    c = coef()
    if c is None or p is None: return p
    return 1 / (1 + math.exp(-(c[0] + c[1] * _logit(float(p)))))


def rows():
    try:
        G = json.loads(HIST.read_text(encoding="utf-8")).get("games") or {}
    except (OSError, ValueError):
        return []
    out = []
    for g in sorted(G.values(), key=lambda g: g["ko"]):
        fin, gs = g.get("final"), g.get("goalscorers")
        if not fin or gs is None or sum(fin[:2]) != len(gs): continue
        names = {_n(x) for x in gs if isinstance(x, str)}
        for nm, p in g.get("scorers") or []:
            out.append((g["day"], float(p), float(_n(nm) in names)))
    return out


def _fit(X):
    import numpy as np
    z = np.array([_logit(r[1]) for r in X]); y = np.array([r[2] for r in X])
    M = np.c_[np.ones(len(X)), z]; w = np.array([0.0, 1.0])
    for _ in range(50):
        q = 1 / (1 + np.exp(-(M @ w)))
        w -= np.linalg.solve((M.T * (q * (1 - q))) @ M + 1e-3 * np.eye(2), M.T @ (q - y))
    return [round(float(w[0]), 4), round(float(w[1]), 4)]


def _ll(X, w=(0.0, 1.0)):
    s = 0.0
    for _, p, y in X:
        q = 1 / (1 + math.exp(-(w[0] + w[1] * _logit(p))))
        s -= math.log(q if y else 1 - q)
    return round(s / len(X), 5)


def refit(at):
    """Remesure de nuit ; ecrit data/foot_scorer_calib.json et renvoie le rapport."""
    global _C
    R = rows()
    rep = {"at": at, "n": len(R), "adopted": False}
    if len(R) < MIN_ROWS:
        rep["note"] = f"moins de {MIN_ROWS} predictions de buteurs reglees"
    else:
        rep["tests"] = []
        for frac in SPLITS:
            c = int(len(R) * frac); w = _fit(R[:c])
            rep["tests"].append({"depuis": R[c][0], "n": len(R) - c, "w": w, "brut": _ll(R[c:]), "recale": _ll(R[c:], w)})
        rep["adopted"] = all(t["recale"] < t["brut"] for t in rep["tests"])
        if rep["adopted"]:
            rep["coef"] = _fit(R)
            rep["exemples"] = {f"{p:.2f}": round(1 / (1 + math.exp(-(rep["coef"][0] + rep["coef"][1] * _logit(p)))), 3)
                               for p in (0.2, 0.3, 0.4, 0.5, 0.65)}
        else:
            rep["note"] = "ne bat pas la probabilite brute sur les semaines recentes : recalage inactif"
    PATH.write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    _C = tuple(rep["coef"]) if rep["adopted"] else None
    return rep


# ---------------------------------------------------------------- passeurs (03/12/2026)
# Meme recalage pour la proba « 1+ passe decisive » (foot_player_props.p_assist, modele jamais verifie), appris sur
# data/foot_player_track.json (tous les titulaires cotes, reglés sur la feuille ESPN). Inactif tant qu'il n'y a pas
# MIN_ROWS lignes (~3 semaines), puis adopte seulement s'il bat le brut sur les semaines recentes.
AST_PATH = Path("data/foot_assist_calib.json")
_CA = None


def ast_rows():
    try:
        T = json.loads(Path("data/foot_player_track.json").read_text(encoding="utf-8")).get("rows") or []
    except (OSError, ValueError):
        return []
    return sorted((r["ko"][:10], float(r["p_ast"]), float(r["ast"])) for r in T if r.get("p_ast") is not None)


def cal_ast(p):
    global _CA
    if _CA is None:
        try:
            d = json.loads(AST_PATH.read_text(encoding="utf-8"))
            _CA = tuple(d["coef"]) if d.get("adopted") else ()
        except (OSError, ValueError, KeyError):
            _CA = ()
    if not _CA or p is None: return p
    return 1 / (1 + math.exp(-(_CA[0] + _CA[1] * _logit(float(p)))))


def refit_ast(at):
    global _CA
    R = ast_rows()
    rep = {"at": at, "n": len(R), "adopted": False}
    if len(R) < MIN_ROWS:
        rep["note"] = f"{len(R)} titulaires suivis sur {MIN_ROWS} necessaires : modele passeur garde tel quel"
    else:
        rep["tests"] = []
        for frac in SPLITS:
            c = int(len(R) * frac); w = _fit(R[:c])
            rep["tests"].append({"depuis": R[c][0], "n": len(R) - c, "w": w, "brut": _ll(R[c:]), "recale": _ll(R[c:], w)})
        rep["adopted"] = all(t["recale"] < t["brut"] for t in rep["tests"])
        if rep["adopted"]: rep["coef"] = _fit(R)
        else: rep["note"] = "ne bat pas le modele brut sur les semaines recentes : inactif"
    AST_PATH.write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    _CA = tuple(rep["coef"]) if rep["adopted"] else ()
    return rep


if __name__ == "__main__":
    from datetime import datetime, timezone
    print(json.dumps(refit(datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M+00:00")), ensure_ascii=False, indent=1))
