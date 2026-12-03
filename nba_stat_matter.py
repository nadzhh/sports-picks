"""
nba_stat_matter.py — « Ce qui compte vraiment » (Wilson, 03/12/2026, d'apres le tableau RotoBot « Which NBA betting stats
actually matter? ») : chaque nuit (improve_bot), sur nos box scores, quelles stats se repetent d'un match a l'autre et
lesquelles predisent la suite. Affiche dans Bilan > Bot de nuit (bot_site.py).

  - « Se repete » : correlation de la stat entre la 1re et la 2e moitie de la saison (meme joueur) ;
  - « Predit » : correlation de la stat en 1re moitie avec le resultat vise en 2e moitie (points, 3 pts marques,
    rebonds, passes) ;
  - « Match suivant » (2 dernieres saisons) : poids de la forme L5 et du face-a-face au-dela de la moyenne de saison
    (regression), et gain d'erreur hors echantillon (1re moitie des cas pour caler, 2e pour mesurer).

Mesure du 03/12/2026 (saison 2025-26, 394 joueurs) : volume 0,77 a 0,93 ; FG % 0,11, TS % 0,21, 3P % 0,28 ;
domicile / exterieur 0,06 ; back-to-back -0,07. Match suivant : L5 ~0,3 (minutes 0,46), H2H ~0,05 sans gain.

    python nba_stat_matter.py        # calcule et ecrit data/nba_stat_matter.json
"""
import json, statistics as st
from collections import defaultdict
from datetime import date, datetime, timezone
from html import escape as _e
from pathlib import Path

import numpy as np

OUT = Path("data/nba_stat_matter.json")
ROWS = (   # (cle, libelle, groupe, predicteur, cible)
    ("PTS", "Moyenne de points", "volume", "PTS", "PTS"),
    ("FGA", "Tirs tentés", "volume", "FGA", "PTS"),
    ("FTA", "Lancers francs tentés", "volume", "FTA", "PTS"),
    ("MIN", "Minutes", "volume", "MIN", "PTS"),
    ("3PA", "Tirs à 3 pts tentés", "volume", "3PA", "3PM"),
    ("REB", "Rebonds", "volume", "REB", "REB"),
    ("AST", "Passes", "volume", "AST", "AST"),
    ("FG%", "Adresse (FG %)", "adresse", "FG%", "PTS"),
    ("TS%", "True shooting %", "adresse", "TS%", "PTS"),
    ("3P%", "Adresse à 3 pts", "adresse", "3P%", "3PM"),
    ("HA", "Écart domicile / extérieur", "contexte", "HA", None),
    ("B2B", "Écart back-to-back", "contexte", "B2B", None),
)
GROUP = {"volume": "Volume (rôle)", "adresse": "Adresse", "contexte": "Contexte"}


def _season_of(d):
    return int(d[:4]) + (1 if d[5:7] >= "08" else 0)


def _games(season):
    import nba_boxdb as B
    try:
        box = B.load_season(season)
    except Exception:
        return []
    return sorted((g for g in box.values() if g.get("type") in (None, "regular")), key=lambda g: g["date"])


def _player_games(games):
    pl, last = defaultdict(list), {}
    for g in games:
        for side, opp in (("home", "away"), ("away", "home")):
            t = g.get(side) or {}
            prev = last.get(t.get("id"))
            b2b = prev is not None and (date.fromisoformat(g["date"][:10]) - date.fromisoformat(prev[:10])).days == 1
            last[t.get("id")] = g["date"]
            for p in t.get("players") or []:
                if p.get("dnp") or (p.get("MIN") or 0) < 1: continue
                pl[p["id"]].append((g["date"], side == "home", b2b, (g.get(opp) or {}).get("abbr"), p))
    return pl


def _corr(a, b):
    a, b = np.asarray(a, float), np.asarray(b, float)
    if len(a) < 20 or a.std() == 0 or b.std() == 0: return None
    return round(float(np.corrcoef(a, b)[0, 1]), 2)


def split_half(season, min_games=5):
    """{cle: {"stable", "predit", "n"}} sur une saison coupee en deux a la date mediane."""
    games = _games(season)
    if len(games) < 120: return None
    dates = sorted({g["date"][:10] for g in games})
    mid = dates[len(dates) // 2]
    S = {}
    for gs in _player_games(games).values():
        h = ([x for x in gs if x[0][:10] < mid], [x for x in gs if x[0][:10] >= mid])
        if min(len(h[0]), len(h[1])) < min_games: continue
        v = []
        for part in h:
            P = [x[4] for x in part]
            m = {k: st.mean((p.get(k) or 0) for p in P) for k in ("PTS", "FGA", "FTA", "MIN", "3PA", "3PM", "REB", "AST")}
            fga, tpa = sum(p.get("FGA") or 0 for p in P), sum(p.get("3PA") or 0 for p in P)
            m["FG%"] = sum(p.get("FGM") or 0 for p in P) / fga if fga else None
            m["TS%"] = sum(p.get("PTS") or 0 for p in P) / (2 * (fga + 0.44 * sum(p.get("FTA") or 0 for p in P))) if fga else None
            m["3P%"] = sum(p.get("3PM") or 0 for p in P) / tpa if tpa >= 15 else None
            for k, f in (("HA", lambda x: x[1]), ("B2B", lambda x: x[2])):
                a = [x[4]["PTS"] for x in part if f(x)]
                b = [x[4]["PTS"] for x in part if not f(x)]
                m[k] = st.mean(a) - st.mean(b) if len(a) >= 2 and len(b) >= 2 else None
            v.append(m)
        for key, _, _, x, y in ROWS:
            if v[0].get(x) is None or v[1].get(x) is None: continue
            r = S.setdefault(key, {"x1": [], "x2": [], "y2": []})
            r["x1"].append(v[0][x]); r["x2"].append(v[1][x]); r["y2"].append(v[1][y] if y else None)
    out = {}
    for key, _, _, _, y in ROWS:
        r = S.get(key)
        if not r: continue
        out[key] = {"stable": _corr(r["x1"], r["x2"]), "predit": _corr(r["x1"], r["y2"]) if y else None, "n": len(r["x1"])}
    return {"season": season, "cut": mid, "players": max((v["n"] for v in out.values()), default=0), "rows": out}


def next_game(seasons):
    """Poids de la forme L5 et du face-a-face au-dela de la moyenne de saison, match par match."""
    games = [g for s in seasons for g in _games(s)]
    log = _player_games(games)
    out = {}
    for stat in ("PTS", "REB", "AST", "3PM", "MIN"):
        X, Y = [], []
        for L in log.values():
            for i in range(15, len(L)):
                d, _, _, opp, p = L[i]
                if (p.get("MIN") or 0) < 15: continue
                y = _season_of(d)
                cur = [q[4].get(stat) or 0 for q in L[:i] if _season_of(q[0]) == y]
                h2h = [q[4].get(stat) or 0 for q in L[:i] if q[3] == opp]
                if len(cur) < 10 or len(h2h) < 2: continue
                X.append((st.mean(cur), st.mean(q[4].get(stat) or 0 for q in L[i - 5:i]), st.mean(h2h[-6:])))
                Y.append(p.get(stat) or 0)
        if len(Y) < 500: continue
        X, Y = np.asarray(X, float), np.asarray(Y, float)
        A = np.c_[np.ones(len(Y)), X[:, 0], X[:, 1] - X[:, 0], X[:, 2] - X[:, 0]]
        c = np.linalg.lstsq(A, Y, rcond=None)[0]
        h = len(Y) // 2
        cw = np.linalg.lstsq(A[:h], Y[:h], rcond=None)[0]
        cb = np.linalg.lstsq(A[:h, :3], Y[:h], rcond=None)[0]
        out[stat] = {"n": int(len(Y)), "l5": round(float(c[2]), 2), "h2h": round(float(c[3]), 2),
                     "err_avec_h2h": round(float(np.mean(np.abs(A[h:] @ cw - Y[h:]))), 3),
                     "err_sans_h2h": round(float(np.mean(np.abs(A[h:, :3] @ cb - Y[h:]))), 3)}
    return out


def run(write=True):
    import nba_boxdb as B
    season = B.season_year()
    res = {"at": datetime.now(timezone.utc).isoformat(timespec="minutes"),
           "current": split_half(season), "previous": split_half(season - 1, min_games=10),
           "next": next_game((season - 1, season))}
    if write:
        OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return res


def _sname(s):
    return f"{s - 1}-{str(s)[2:]}"


def card(res=None):
    """Carte HTML pour la page « Nuits du bot » (classes de bot_site : .card, .mu, table)."""
    if res is None:
        try:
            res = json.loads(OUT.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return ""
    cur, prev, nxt = res.get("current"), res.get("previous"), res.get("next") or {}
    if not (cur or prev): return ""
    ref = cur or prev

    def cell(v, bar=True):
        if v is None: return '<td class="mu">—</td>'
        tone = "g" if v >= 0.7 else "y" if v >= 0.4 else "r"
        txt = f"{v:+.2f}".replace(".", ",").replace("-", "−")
        return (f'<td><span class="sm-v">{txt}</span>'
                + (f'<span class="sm-b"><i class="sm-{tone} w{max(0, min(10, round(10 * v)))}"></i></span>' if bar else "")
                + '</td>')

    rows, grp = "", None
    for key, lab, g, _, y in ROWS:
        r, rp = (cur or {}).get("rows", {}).get(key), (prev or {}).get("rows", {}).get(key)
        if not (r or rp): continue
        if g != grp:
            rows += (f'<tr><th colspan="4" class="sm-grp">{GROUP[g]}'
                     + (' <small class="mu">(rien à prédire : l’écart du joueur se répète-t-il ? dernière colonne = saison passée)</small>'
                        if g == "contexte" else "") + '</th></tr>'); grp = g
        rows += (f'<tr><td>{_e(lab)}</td>' + cell((r or {}).get("predit")) + cell((r or {}).get("stable"))
                 + cell((rp or {}).get("predit" if y else "stable"), False) + '</tr>')
    nrows = "".join(
        f'<tr><td>{k}</td><td>{v["l5"]:+.2f}</td><td>{v["h2h"]:+.2f}</td>'
        f'<td>{v["err_sans_h2h"]:.3f} → {v["err_avec_h2h"]:.3f}</td><td>{v["n"]:,}</td></tr>'.replace(",", " ").replace(".", ",")
        for k, v in nxt.items())
    head_cur = f'{_sname(cur["season"])} (coupure {cur["cut"][8:]}/{cur["cut"][5:7]})' if cur else "saison en cours"
    return (
        '<div class="card sm"><h3>📐 Ce qui compte vraiment <small>recalculé chaque nuit sur nos box scores</small></h3>'
        f'<p class="mu">Même joueur, 1re moitié de saison contre 2e moitié. <b>Prédit</b> = la stat de la 1re moitié annonce-t-elle '
        f'le résultat de la 2e (points, 3 pts marqués, rebonds, passes) ; <b>Se répète</b> = la stat elle-même revient-elle. '
        f'1 = lien parfait, 0 = aucun lien. {ref["players"]} joueurs.</p>'
        f'<table><tr><th></th><th>Prédit · {head_cur}</th><th>Se répète</th><th>Prédit · {_sname(prev["season"]) if prev else "saison passée"}</th></tr>'
        f'{rows}</table>'
        + (f'<h3 class="sm-h">Au match suivant <small>2 saisons · au-delà de la moyenne de saison</small></h3>'
           '<table><tr><th>Stat</th><th>poids forme L5</th><th>poids face-à-face</th><th>erreur hors échantillon sans → avec H2H</th><th>cas</th></tr>'
           f'{nrows}</table>'
           '<p class="mu">Poids 0,30 = on garde 30 % de l’écart entre la forme L5 (ou le face-à-face) et la moyenne de saison. '
           'Une erreur qui ne baisse pas avec le face-à-face = il n’apporte rien.</p>' if nrows else "")
        + '<p class="mu">Ce que le site en fait : les fiches de pari montrent le <b>volume</b> (minutes, tirs) ; le face-à-face '
          'reste affiché mais grisé et ne compte plus comme un fait des 🔥 Bons coups.</p>'
        + '</div>')


CSS = """
.bt .sm .sm-v{display:inline-block;min-width:44px;font-variant-numeric:tabular-nums}
.bt .sm .sm-b{display:inline-block;width:70px;height:6px;border-radius:3px;background:#1e293b;vertical-align:middle;margin-left:6px;overflow:hidden}
.bt .sm .sm-b i{display:block;height:100%;border-radius:3px}
.bt .sm .sm-g{background:#4ade80}.bt .sm .sm-y{background:#facc15}.bt .sm .sm-r{background:#f87171}
.bt .sm th.sm-grp{color:var(--btx);font-weight:700;padding-top:10px}
.bt .sm .w0{width:0%}.bt .sm .w1{width:10%}.bt .sm .w2{width:20%}.bt .sm .w3{width:30%}.bt .sm .w4{width:40%}.bt .sm .w5{width:50%}.bt .sm .w6{width:60%}.bt .sm .w7{width:70%}.bt .sm .w8{width:80%}.bt .sm .w9{width:90%}.bt .sm .w10{width:100%}
.bt .sm .sm-h{margin-top:16px}
"""
if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8")
    r = run()
    for k in ("current", "previous"):
        s = r[k]
        if s: print(k, _sname(s["season"]), s["cut"], {kk: (v["predit"], v["stable"]) for kk, v in s["rows"].items()})
    print("next", r["next"])
