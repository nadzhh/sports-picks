"""
nba_props_edge.py — « Props du soir » NBA facon PropsEdge / PrizePicks (Wilson, 05/11/2026 : « analyse pareil que ce
post : DeAnthony Melton plus de 6 reb+pas, les books a 5,5, environ -119 sans le jus, 5 sur 8 cette saison, mediane de
8 sur ses 10 derniers »).

Pour chaque prop DraftKings du soir (via ESPN, gratuit ; stats simples et combinees : PTS, REB, AST, 3PM, PTS+REB,
PTS+AST, REB+AST, PTS+REB+AST) :
  - probabilite SANS LA MARGE du bookmaker a sa ligne (p_mkt), corrigee de 10 % de l'ecart de ma simulation
    (poids valide sur 613 selections reelles, comme les picks du jour) -> cote juste ;
  - historique du joueur : saison, face a l'adversaire du soir (2 saisons), L5, L10, L20, moyenne et mediane ;
  - « prends si ta cote >= X » : X = cote juste + 3 % (seuil de rentabilite avec marge de securite).
Pourquoi ce seuil : le pick du post est rentable parce que PrizePicks paie un prix FIXE (~-118 par jambe) au-dessus de
la probabilite ; chez Betclic / Winamax, c'est rentable seulement si leur cote depasse la cote juste.
Selection (toutes celles qui passent, 3 par joueur au plus) : cote du cote choisi au moins 1,60, historique ET marche dans le meme sens (L10 et saison >= 60 %,
mediane du bon cote de la ligne), simulation pas contre. L'historique seul ne prouve rien (le marche le connait) :
il sert a eviter les paris que tout contredit. Suivi reel (data/props_edge.json) : resultat et CLV.
"""
import json, math, statistics
from datetime import datetime, timedelta, timezone
from pathlib import Path

import nba_prop_calib as PC

PATH = Path("data/props_edge.json")
LABEL = {"PTS": "points", "REB": "rebonds", "AST": "passes", "3PM": "paniers à 3 pts", "PR": "points + rebonds",
         "PA": "points + passes", "RA": "rebonds + passes", "PRA": "points + rebonds + passes", "STL": "interceptions",
         "BLK": "contres"}
SHORT = {"PR": "PTS+REB", "PA": "PTS+AST", "RA": "REB+AST", "PRA": "PTS+REB+AST"}
W_PROP, EDGE, MIN_ODDS, MAX_SHOW = 0.10, 0.03, 1.60, 40   # toutes celles qui passent les filtres (10 visibles), 3 dans Telegram
SHOW_FIRST = 10
# REB+AST : absent de DraftKings via ESPN (0 ligne sur 1 370 matchs). Ligne DEDUITE des lignes rebonds et passes
# (moyennes retrouvees, somme, loi binomiale negative r = 40) ; verifie sur 3 758 cas 2025-26 : annonce 47,6 % /
# reel 47,2 %, legere surestimation des « plus » (~1,5 pt) -> corrigee ; marge de securite portee a 5 %.
# (props_combo_validate.py, 05/11/2026)
RA_R, RA_BIAS, EDGE_DERIVED = 40, -0.015, 0.05


def _t(iso):
    return datetime.fromisoformat(str(iso).replace("Z", "+00:00"))


def _dec(am):
    return 1 + (am / 100 if am > 0 else 100 / -am)


def _am(p):
    """Cote americaine equivalente a une probabilite (pour la lecture « -119 » comme dans le post)."""
    return round(-100 * p / (1 - p)) if p >= 0.5 else round(100 * (1 - p) / p)


def _val(row, stat):
    if stat in ("PTS", "REB", "AST", "3PM", "STL", "BLK"): return row.get(stat, 0)
    return sum(row.get(k, 0) for k in {"PR": ("PTS", "REB"), "PA": ("PTS", "AST"), "RA": ("REB", "AST"),
                                       "PRA": ("PTS", "REB", "AST")}[stat])


def game_logs(years):
    """{athlete_id: [(date, adversaire, ligne de stats), ...] du plus recent au plus ancien} (matchs joues)."""
    import nba_boxdb as B
    logs = {}
    for y in years:
        for g in B.load_season(y).values():
            if g.get("type") not in (None, "regular", "postseason", "playoffs"): continue
            for side, opp in (("home", "away"), ("away", "home")):
                for r in (g.get(side) or {}).get("players") or []:
                    if r.get("dnp") or not r.get("MIN"): continue
                    logs.setdefault(r["id"], []).append((g["date"], g[opp]["abbr"], r, y))
    for v in logs.values(): v.sort(key=lambda x: x[0], reverse=True)
    return logs


VOL_STATS = {"PTS": ("MIN", "FGA", "FTA"), "PR": ("MIN", "FGA"), "PA": ("MIN", "FGA"), "PRA": ("MIN", "FGA"),
             "3PM": ("MIN", "3PA"), "REB": ("MIN",), "AST": ("MIN",), "RA": ("MIN",)}
VOL_LAB = {"MIN": "Minutes", "FGA": "Tirs tentés", "FTA": "Lancers francs tentés", "3PA": "Tirs à 3 pts tentés"}


def volume(log, stat, season):
    """Volume du joueur (Wilson, 03/12/2026, d'apres le tableau RotoBot « Which NBA betting stats actually matter? »).
    Mesure sur notre base (box scores 2025-26, 394 joueurs, 1re moitie de saison -> 2e) : minutes, tirs et 3 pts
    tentes se repetent (0,85 a 0,91) et predisent le resultat (0,77 a 0,89) ; les % d'adresse (0,11 a 0,28), le
    domicile / exterieur (0,06) et le back-to-back (-0,07) presque pas. Au match suivant (17 117 cas, 2 saisons), la forme
    L5 compte pour ~30 % de son ecart a la moyenne (minutes : 46 %) et le face-a-face pour ~5 %, sans gain hors
    echantillon. -> [(libelle, moyenne saison, moyenne L5)] + tendance des minutes."""
    cur = [r for _, _, r, y in log if y == season]
    if len(cur) < 5: cur = [r for _, _, r, _ in log[:20]]
    l5 = [r for _, _, r, _ in log[:5]]
    if len(cur) < 5 or len(l5) < 3: return None
    rows = [(VOL_LAB[k], statistics.mean(r.get(k, 0) or 0 for r in cur), statistics.mean(r.get(k, 0) or 0 for r in l5))
            for k in VOL_STATS.get(stat, ("MIN",))]
    dm = rows[0][2] - rows[0][1]
    return {"rows": rows, "trend": 1 if dm >= 3 else -1 if dm <= -3 else 0, "n": len(cur)}


def _vol_html(v):
    if not v: return ""
    arrow = lambda a, b: ("↑", "eb-acc") if b - a >= max(1.0, 0.1 * a) else ("↓", "eb-neg") if a - b >= max(1.0, 0.1 * a) else ("=", "eb-dim")
    rows = "".join(f'<div class="pe-vr"><span>{lab}</span><b>{_fr(a, 1)}</b><b>{_fr(b, 1)}</b>'
                   f'<i class="{arrow(a, b)[1]}">{arrow(a, b)[0]}</i></div>' for lab, a, b in v["rows"])
    verdict = ("⬆️ Temps de jeu en hausse sur 5 matchs : son rôle grandit, la forme récente compte plus que d’habitude."
               if v["trend"] > 0 else
               "⬇️ Temps de jeu en baisse sur 5 matchs : rôle réduit, méfiance sur un « plus »." if v["trend"] < 0 else
               "Rôle stable : sa moyenne de saison reste le meilleur repère.")
    return (f'<div class="pe-vol"><div class="pe-vh"><b>Volume</b><span>saison ({v["n"]} m.)</span><span>5 derniers</span><span></span></div>'
            f'{rows}<p class="pe-vn">{verdict} <span class="eb-dim">Mesuré sur 2 saisons : le volume (minutes, tirs) se '
            f'répète d’un match à l’autre ; l’adresse, le face-à-face et domicile / extérieur presque pas.</span></p></div>')


def _h2h_all(h, pid, stat, line, over, opp, season):
    """Remplace le H2H de history() (2 saisons) par celui de toutes les saisons en base (nba_argument.h2h, 16/11/2026).
    Affichage seulement : appele apres les filtres de selection."""
    try:
        import nba_argument as A
        H = A.h2h(pid, opp, stat, line, over, season)
    except Exception:
        return h
    if H: h.update(h2h=(H["hit"], H["n"]), h2h_med=H["med"])
    return h


def history(log, stat, line, over, opp, season):
    vals = [(d, o, _val(r, stat), y) for d, o, r, y in log]
    hit = lambda L: (sum(1 for x in L if (x[2] > line) == over), len(L))
    cur = [x for x in vals if x[3] == season]
    return {"season": hit(cur), "h2h": hit([x for x in vals if x[1] == opp]), "l5": hit(vals[:5]),
            "l10": hit(vals[:10]), "l20": hit(vals[:20]),
            "avg": round(statistics.mean(x[2] for x in vals[:10]), 1) if vals else None,
            "med": statistics.median([x[2] for x in vals[:10]]) if vals else None,
            "bars": [[d[5:], o, v] for d, o, v, _ in vals[:10]][::-1]}


def candidates(now=None, hours=24):
    now = now or datetime.now(timezone.utc)
    try:
        sim = json.loads(Path("data/nba_sim.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    import nba_boxdb as B
    season = B.season_year()
    logs = game_logs((season - 1, season))
    out = []
    for g in sim.get("games") or []:
        ko = _t(g["date"])
        if not timedelta(0) < ko - now <= timedelta(hours=hours): continue
        for pr in list(g.get("props") or []) + _derived_ra(g):
            if pr.get("p_play", 0) < 0.9 or pr.get("over") is None or pr.get("under") is None: continue
            if pr["stat"] not in LABEL: continue
            log = logs.get(str(pr["id"])) or []
            if len(log) < 10: continue
            opp = g["away"]["abbr"] if pr["side"] == "home" else g["home"]["abbr"]
            for over in (True, False):
                pm = pr["p_mkt"] if over else 1 - pr["p_mkt"]
                ps = pr["p_sim"] if over else 1 - pr["p_sim"]
                p = _p(pr, pm, ps, over, g)
                fair = 1 / p
                edge = EDGE_DERIVED if pr.get("derived") else EDGE
                if fair * (1 + edge) < MIN_ODDS: continue
                h = history(log, pr["stat"], pr["line"], over, opp, season)
                rate = lambda k: h[k][0] / h[k][1] if h[k][1] else None
                ok_hist = (rate("l10") or 0) >= 0.6 and (rate("season") or 0) >= 0.6 and h["med"] is not None \
                    and ((h["med"] > pr["line"]) == over)
                if not ok_hist or ps < pm - 0.02: continue
                _h2h_all(h, pr["id"], pr["stat"], pr["line"], over, opp, season)   # apres la selection : affichage
                out.append({"gid": g["gid"], "ko": g["date"], "match": f'{g["away"]["abbr"]} @ {g["home"]["abbr"]}',
                            "opp": opp, "id": str(pr["id"]), "name": pr["name"], "stat": pr["stat"], "line": pr["line"],
                            "over": over, "p_mkt": round(pm, 4), "p_sim": round(ps, 4), "p": round(p, 4),
                            "fair": round(fair, 2), "take": round(fair * (1 + edge), 2), "am_novig": _am(pm),
                            "dk": pr["over"] if over else pr["under"], "hist": h, "derived": pr.get("derived")})
    # les plus probables d'abord, a historique egal ; un seul prop par joueur
    out.sort(key=lambda x: (-x["p"], -(x["hist"]["l10"][0] / max(x["hist"]["l10"][1], 1))))
    # au plus 3 props par joueur (05/11/2026 : la REB+AST de Melton passait derriere ses props points et PRA)
    seen, top = {}, []
    for x in out:
        if seen.get(x["id"], 0) >= 3: continue
        seen[x["id"]] = seen.get(x["id"], 0) + 1; top.append(x)
        if len(top) >= MAX_SHOW: break
    return top


_LOGS = {}
ANALYSE_KEY = {"PTS": "PTS", "REB": "REB", "AST": "AST", "3PM": "FG3M", "RA": "RA", "PR": "PR", "PA": "PA", "PRA": "PRA"}


def hist_ok(pid, stat, line, over, min_l10=0.5):
    """Garde-fou de contexte (06/11/2026) : l'historique du joueur ne contredit pas le pari (L10 >= 50 % du bon cote et
    mediane L10 du bon cote de la ligne). True si l'historique manque (rien pour juger)."""
    import nba_boxdb as B
    season = B.season_year()
    if _LOGS.get("season") != season: _LOGS.update(season=season, logs=game_logs((season - 1, season)))
    log = _LOGS["logs"].get(str(pid)) or []
    # des 3 matchs (06/11 : Dybantsa, rookie a 3 matchs, 1/3 et mediane 19 pour un « moins de 17,5 » passait)
    if len(log) < 3 or stat not in LABEL: return True
    h = history(log, stat, float(line), over, "", season)
    return h["l10"][0] / max(h["l10"][1], 1) >= min_l10 and h["med"] is not None and ((h["med"] > float(line)) == over)         and (len(log) >= 10 or h["l10"][0] / max(h["l10"][1], 1) >= 0.6)   # petit echantillon : exigence plus forte


def card_for(gid, pid, stat, line, over):
    """Fiche facon PropsEdge d'une prop precise (clic sur un pick : graphe L10, saison, H2H, L5, L10, L20, cote sans
    marge, « prends si ») + lien vers Basket > Analyse. Chaine vide si la prop n'est plus dans la simulation du soir."""
    try:
        sim = json.loads(Path("data/nba_sim.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    import nba_boxdb as B
    season = B.season_year()
    if _LOGS.get("season") != season: _LOGS.update(season=season, logs=game_logs((season - 1, season)))
    g = next((g for g in sim.get("games") or [] if str(g["gid"]) == str(gid)), None)
    if not g: return ""
    pr = next((x for x in list(g.get("props") or []) + _derived_ra(g)
               if str(x["id"]) == str(pid) and x["stat"] == stat and float(x["line"]) == float(line)), None)
    log = _LOGS["logs"].get(str(pid)) or []
    if not pr or stat not in LABEL or not log: return ""
    opp = g["away"]["abbr"] if pr["side"] == "home" else g["home"]["abbr"]
    pm = pr["p_mkt"] if over else 1 - pr["p_mkt"]
    ps = pr["p_sim"] if over else 1 - pr["p_sim"]
    p_ = _p(pr, pm, ps, over, g)
    edge = EDGE_DERIVED if pr.get("derived") else EDGE
    x = {"gid": g["gid"], "ko": g["date"], "match": f'{g["away"]["abbr"]} @ {g["home"]["abbr"]}', "opp": opp,
         "id": str(pid), "name": pr["name"], "stat": stat, "line": pr["line"], "over": over, "p_mkt": round(pm, 4),
         "p_sim": round(ps, 4), "p": round(p_, 4), "fair": round(1 / p_, 2), "take": round((1 + edge) / p_, 2),
         "am_novig": _am(pm), "dk": pr["over"] if over else pr["under"], "derived": pr.get("derived"),
         "hist": _h2h_all(history(log, stat, pr["line"], over, opp, season), pid, stat, pr["line"], over, opp, season),
         "vol": volume(log, stat, season)}
    link = ""
    if stat in ANALYSE_KEY:
        # nom passe en JSON (guillemets doubles) puis echappe pour l'attribut HTML : « De'Anthony » reste valide
        arg = _e(json.dumps(pr["name"])) + "," + _e(json.dumps(ANALYSE_KEY[stat]))
        link = (f'<button class="td-go pe-go" onclick="event.stopPropagation();spNav(&quot;basket&quot;,&quot;analyse&quot;);goToAnalyse({arg})">'
                'Analyse complète (L5 · L10 · L20 · H2H) →</button>')
    return CSS + assets() + card_html(x, link=link, wide=True)



def _p(pr, pm, ps, over, g=None):
    """Probabilite retenue : calee par stat (nba_prop_calib, 09/11) ; les REB+AST deduites gardent leur propre
    correction (RA_BIAS) et l'ancien melange marche + 10 % de l'ecart."""
    if pr.get("derived"): return pm + W_PROP * (ps - pm)
    x = None
    if g is not None:   # analyses adoptees par le labo (nba_lab, 16/11/2026)
        import nba_lab
        x = nba_lab.x_for(g, pr)
    return PC.p_side(pr["stat"], pr["p_sim"], pr["p_mkt"], over, x=x)


def _derived_ra(g):
    """Props REB+AST deduites des lignes principales rebonds et passes du meme joueur (voir RA_*)."""
    from props_combo_validate import nb_sf, mean_from
    by = {}
    for pr in g.get("props") or []:
        by.setdefault(pr["id"], {})[pr["stat"]] = pr
    sim_pl = {str(p["id"]): p for p in g.get("players") or []}
    out = []
    for pid, S in by.items():
        if "RA" in S or "REB" not in S or "AST" not in S: continue
        r, a = S["REB"], S["AST"]
        mu = mean_from(r["line"], r["p_mkt"], RA_R) + mean_from(a["line"], a["p_mkt"], RA_R)
        line = math.floor(mu) + 0.5
        pm = min(max(nb_sf(math.floor(line), mu, 2 * RA_R) + RA_BIAS, 0.02), 0.98)
        sp = (sim_pl.get(str(pid)) or {}).get("RA") or {}
        ps = nb_sf(math.floor(line), sp["mean"], 2 * RA_R) if sp.get("mean") else pm
        out.append({"id": pid, "name": r["name"], "side": r["side"], "stat": "RA", "line": line, "p_mkt": round(pm, 4),
                    "p_sim": round(ps, 4), "p_play": min(r.get("p_play", 1), a.get("p_play", 1)), "over": _am(pm),
                    "under": _am(1 - pm), "derived": {"REB": r["line"], "AST": a["line"]}})
    return out


# ─── Suivi reel ──────────────────────────────────────────────────────────────
def record(props, now=None):
    now = now or datetime.now(timezone.utc)
    try:
        st = json.loads(PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        st = {"props": []}
    # une seule fois par joueur / stat / sens et par match : la ligne bouge dans la soiree (05/11 : 115 enregistrements
    # pour 78 props distinctes)
    have = {(p["gid"], p["id"], p["stat"], p["over"]) for p in st["props"]}
    for x in props:
        k = (x["gid"], x["id"], x["stat"], x["over"])
        if k in have: continue
        st["props"].append({kk: x[kk] for kk in ("gid", "ko", "match", "id", "name", "stat", "line", "over", "p_mkt", "p", "fair", "take")}
                           | {"at": now.isoformat(timespec="minutes")})
    PATH.write_text(json.dumps(st, ensure_ascii=False, indent=0), encoding="utf-8")


def resolve():
    """Regle les props suivis d'apres les feuilles de match (stat reelle vs ligne)."""
    try:
        st = json.loads(PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    import nba_boxdb as B
    db = {}
    for y in (B.season_year() - 1, B.season_year()): db.update(B.load_season(y))
    n = 0
    for p in st["props"]:
        if p.get("result"): continue
        g = db.get(str(p["gid"]))
        if not g: continue
        row = next((r for s in ("home", "away") for r in (g.get(s) or {}).get("players") or [] if r.get("id") == p["id"]), None)
        if row is None: continue
        if row.get("dnp") or not row.get("MIN"):
            p["result"] = "void"
        else:
            v = _val(row, p["stat"]); p["actual"] = v
            p["result"] = "push" if v == p["line"] else ("win" if (v > p["line"]) == p["over"] else "loss")
        n += 1
    if n: PATH.write_text(json.dumps(st, ensure_ascii=False, indent=0), encoding="utf-8")
    return n


def stats():
    try:
        P = json.loads(PATH.read_text(encoding="utf-8"))["props"]
    except (OSError, ValueError, KeyError):
        return None
    done = [p for p in P if p.get("result") in ("win", "loss")]
    if not done: return None
    w = sum(p["result"] == "win" for p in done)
    exp = sum(p["p"] for p in done)
    return {"n": len(done), "w": w, "expected": round(exp, 1),
            "roi_at_take": round(sum((p["take"] - 1) if p["result"] == "win" else -1 for p in done) / len(done), 4)}


# ─── Affichage ───────────────────────────────────────────────────────────────
def _e(s):
    import html
    return html.escape(str(s if s is not None else ""))


def _dm(md):
    """« 11-08 » -> « 08/11 »."""
    m, _, d = str(md).partition("-")
    return f"{d}/{m}" if d else str(md)


def _fr(x, d=2):
    return f"{x:.{d}f}".replace(".", ",")


_LINES = {}


def _player_lines(gid, pid):
    """{stat: ligne du soir} de toutes les props DraftKings du joueur (onglets du graphique)."""
    try:
        from pathlib import Path as _P
        f = _P("data/nba_sim.json"); mt = f.stat().st_mtime
        if _LINES.get("mt") != mt:
            sim = json.loads(f.read_text(encoding="utf-8"))
            d = {}
            for g in sim.get("games") or []:
                for pr in g.get("props") or []:
                    d.setdefault((str(g["gid"]), str(pr["id"])), {})[pr["stat"]] = pr["line"]
            _LINES.clear(); _LINES.update(mt=mt, d=d)
        return _LINES["d"].get((str(gid), str(pid))) or {}
    except Exception:
        return {}


def _chart(x):
    """Graphique joueur interactif facon StatsHub (nba_chart, 17/11/2026) ; chaine vide en cas de souci."""
    try:
        import nba_chart, nba_boxdb as B
        return nba_chart.html(x["id"], x["name"], x["stat"], x["line"], x["over"], x["opp"], B.season_year(),
                              lines=_player_lines(x.get("gid"), x["id"]),
                              price=(f'DK {x["dk"]:+d}' if isinstance(x.get("dk"), (int, float)) else ""))
    except Exception as e:
        print(f"  [!] graphique {x.get('name')} : {type(e).__name__}: {e}")
        return ""


def assets():
    try:
        import nba_chart
        return nba_chart.assets()
    except Exception:
        return ""


def card_html(x, link="", wide=False):
    """Fiche d'une prop. wide (clic sur un pick, 17/11/2026, Wilson : « l'argumentaire ecrit a droite du graphique ») :
    graphique et chiffres a gauche, argumentaire a droite (empiles quand la fiche est etroite)."""
    h, line = x["hist"], x["line"]
    chart = _chart(x)
    side = "Plus" if x["over"] else "Moins"
    top = max([v for _, _, v in h["bars"]] + [line]) * 1.2 or 1
    bars = "".join(
        f'<div class="pe-b {"ok" if (v > line) == x["over"] else "ko"}" title="{_e(d)} · {_e(o)} · {v:g}"><em>{v:g}</em>'
        f'<i style="height:{100 * v / top:.1f}%"></i><small>{_e(o)}</small></div>' for d, o, v in h["bars"])
    chip = lambda lab, k, cls="", tip="": (f'<div class="pe-c{cls}"' + (f' title="{tip}"' if tip else "") + f'><small>{lab}</small><b>{h[k][0]}/{h[k][1]}</b>'
                           f'<span>{round(100 * h[k][0] / h[k][1]) if h[k][1] else 0} %</span></div>')
    stat = SHORT.get(x["stat"], LABEL[x["stat"]])
    mine = (f'<div class="pe-mine" data-p="{x["p"]:.4f}"><input type="text" inputmode="decimal" autocomplete="off" '
            f'placeholder="Ta cote (Betclic, Winamax…)" oninput="peEv(this)" onclick="event.stopPropagation()">'
            f'<span class="pe-mv"></span></div>')
    arg = _arg(x, wide)
    head = (f'<div class="pe-hd"><div><b class="pe-n">{_e(x["name"])}</b>'
            f'<span class="eb-dim"> · {_e(x["match"])} · {datetime.fromisoformat(x["ko"].replace("Z", "+00:00")).astimezone(_tz()):%H:%M}</span></div>'
            f'<span class="pe-p">{_am(x["p"]):+d}</span></div>'
            f'<div class="pe-line">{side} de <b>{line:g}</b> {_e(LABEL[x["stat"]])}'
            + (f' <span class="eb-dim">({_e(stat)})</span>' if x["stat"] in SHORT else "") + '</div>')
    body = ((chart or (
            f'<div class="pe-plot"><div class="pe-ln" style="bottom:{100 * line / top:.1f}%"><span>{line:g}</span></div>{bars}</div>'
            + (f'<div class="pe-ax"><span>◀ plus ancien · {_dm(h["bars"][0][0])}</span>'
               f'<span>{_dm(h["bars"][-1][0])} · plus récent ▶</span></div>' if h["bars"] else '') +
            f'<div class="pe-chips">{chip("Saison", "season")}{chip("L5", "l5")}{chip("L10", "l10")}{chip("L20", "l20")}'
            + chip("H2H", "h2h", " pe-weak", "Face-à-face : mesuré, il n’apporte presque rien au-delà de la moyenne") + '</div>'
            f'<div class="pe-ft"><span>Moyenne L10 <b>{_fr(h["avg"], 1)}</b></span><span>Médiane L10 <b>{h["med"]:g}</b></span></div>'))
            + _vol_html(x.get("vol"))
            # ecart net moyenne / mediane (16/11/2026) : un match extreme tire la moyenne, la mediane est plus parlante
            + (f'<p class="pe-why" style="color:var(--warn)">⚠️ Moyenne et médiane s’écartent : un match '
               f'{"très haut" if h["avg"] > h["med"] else "très bas"} tire la moyenne, fie-toi plutôt à la médiane.</p>'
               if h.get("avg") is not None and h.get("med") is not None
               and abs(h["avg"] - h["med"]) >= max(0.5, 0.10 * float(line)) else '')
            + (f'<p class="pe-why">Ligne déduite des lignes DraftKings rebonds ({x["derived"]["REB"]:g}) et passes '
               f'({x["derived"]["AST"]:g}) : <b>≈ {x["am_novig"]:+d} sans la marge</b> ({round(100 * x["p_mkt"])} %), '
               if x.get("derived") else
               f'<p class="pe-why">DraftKings : {x["dk"]:+d} ; <b>{x["am_novig"]:+d} sans la marge</b> ({round(100 * x["p_mkt"])} %), ')
            + f'ma simu {round(100 * x["p_sim"])} % → <b>cote juste {_fr(x["fair"])}</b>. '
            f'<b class="eb-acc">Prends si ta cote ≥ {_fr(x["take"])}</b> (Betclic, Winamax…), sinon passe.</p>{mine}')
    if wide and arg:
        return (f'<div class="pe-card pe-wide">{head}<div class="pe-cols"><div class="pe-main">{body}{link}</div>'
                f'<div class="pe-side">{arg}</div></div></div>')
    return f'<div class="pe-card">{head}{body}{arg}{link}</div>'


def _arg(x, wide=False):
    """Argumentaire facon « NBA PLAY » (nba_argument) : replie sous la fiche, ou colonne de droite (wide)."""
    try:
        import nba_argument as A
        a = A.for_pick(x["gid"], x["id"], x["stat"], x["line"], x["over"])
    except Exception:
        return ""
    # ouvert d'office (Wilson, 06/11 : « quand je clique sur l'analyse, l'argumentaire doit s'afficher tout de suite »)
    if not a: return ""
    if wide: return f'<div class="pe-arg"><div class="pe-ah">📝 Argumentaire</div>{A.html_block(a)}</div>'
    return f'<details class="eb-det pe-arg" open><summary>📝 Argumentaire</summary>{A.html_block(a)}</details>'


def _tz():
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo("Europe/Paris")
    except Exception:
        return timezone(timedelta(hours=1))


CSS = """<style>
.pe-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:12px}
.pe-card{background:var(--panel2,#141b16);border:1px solid var(--line);border-radius:12px;padding:14px}
.pe-hd{display:flex;justify-content:space-between;align-items:flex-start;gap:8px}
.pe-n{font-size:15.5px}
.pe-p{font:700 12px var(--mono);color:#c084fc;background:rgba(192,132,252,.12);border-radius:6px;padding:3px 7px}
.pe-line{font-size:14px;margin:6px 0 10px}
.pe-plot{position:relative;display:flex;align-items:flex-end;gap:3px;height:120px;border-bottom:1px solid var(--line);padding-right:30px}
.pe-b{flex:1;min-width:0;height:100%;display:flex;flex-direction:column;justify-content:flex-end;align-items:center}
.pe-b em{font:10px var(--mono);font-style:normal;color:var(--mu);margin-bottom:2px}
.pe-b i{display:block;width:100%;border-radius:4px 4px 0 0;min-height:2px}
.pe-b.ok i{background:var(--acc)} .pe-b.ko i{background:var(--loss);opacity:.8}
.pe-b small{font:9px var(--mono);color:var(--mu);margin-top:3px;position:absolute;bottom:-15px}
.pe-b{position:relative}
.pe-ln{position:absolute;left:0;right:0;border-top:2px dashed #e5e7eb;opacity:.7}
.pe-ln span{position:absolute;right:0;top:-9px;font:600 10.5px var(--mono);background:var(--panel2,#141b16);padding:0 3px}
.pe-ax{display:flex;justify-content:space-between;font:10px var(--mono);color:var(--mu);margin-top:18px}
.pe-chips{display:grid;grid-template-columns:repeat(5,1fr);gap:4px;margin-top:8px}
.pe-c{background:var(--chip);border-radius:8px;padding:5px 2px;text-align:center;display:flex;flex-direction:column}
.pe-c.pe-weak{opacity:.5}
.pe-vol{margin:10px 0 4px;border:1px solid var(--line);border-radius:10px;padding:8px 10px}
.pe-vh,.pe-vr{display:grid;grid-template-columns:minmax(0,1.6fr) 1fr 1fr 22px;gap:6px;align-items:baseline;font-size:13px}
.pe-vh{font-size:11.5px;color:var(--mu)}.pe-vh b{color:var(--tx);font-size:13px}
.pe-vr{padding:3px 0;border-top:1px solid var(--line)}.pe-vr b{font:600 13px var(--mono)}.pe-vr i{font-style:normal;font-weight:800;text-align:center}
.pe-vn{font-size:12.5px;margin:6px 0 0;line-height:1.45}
.pe-c small{font:10px var(--mono);color:var(--mu)} .pe-c b{font-size:13px} .pe-c span{font:10.5px var(--mono);color:var(--acc)}
.pe-ft{display:flex;justify-content:space-between;font-size:12.5px;color:var(--mu);margin-top:8px}
.pe-why{font-size:12.5px;line-height:1.5;margin:8px 0 0;color:var(--tx)}
.pe-go{margin-top:10px}
.pe-arg{margin-top:10px}
.pe-wide{container-type:inline-size}
.pe-cols{display:grid;grid-template-columns:minmax(0,600px) minmax(0,1fr);gap:22px;align-items:start}
.pe-side .pe-arg{margin-top:0;border-left:1px solid var(--line);padding-left:20px}
.pe-ah{font-weight:700;font-size:14px;margin:2px 0 4px}
.pe-side .vd-why{margin-top:6px}
@container (max-width:860px){.pe-cols{grid-template-columns:minmax(0,1fr);gap:4px}
  .pe-side .pe-arg{border-left:0;padding-left:0;border-top:1px solid var(--line);padding-top:10px;margin-top:10px}}
.na-w{font-weight:600;font-size:13px;margin:8px 0 2px;color:var(--warn)}
.na-r{font-size:12.5px;line-height:1.5;color:var(--mu);margin:8px 0 0}
.pe-mine{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-top:10px}
.pe-mine input{width:170px;background:var(--bg);border:1px solid var(--line2);color:var(--tx);border-radius:8px;padding:7px 9px;font:13px var(--sans)}
.pe-mv{font-size:12.5px;line-height:1.45}
</style><script>
/* « Ta cote » (Wilson, 06/11/2026 : « tu me dis a prendre si > 1,8 alors que je suis a 1,6 max ») : esperance a la
   cote francaise, chance qu'une serie de 10 paris de ce type soit positive, verdict. */
window.peEv=function(inp){
  var w=inp.closest('.pe-mine'),p=+w.getAttribute('data-p'),o=parseFloat(String(inp.value).replace(',','.')),out=w.querySelector('.pe-mv');
  if(!(o>1)){out.textContent='';return;}
  var ev=p*o-1,need=0,k,pos=0,c=1;
  for(k=0;k<=10;k++){ if(k>0)c=c*(10-k+1)/k; if(k*(o-1)-(10-k)>0) pos+=c*Math.pow(p,k)*Math.pow(1-p,10-k); }
  var f=function(x){return (x>0?'+':'')+(100*x).toFixed(1).replace('.',',')+' %';};
  out.innerHTML='espérance <b class="'+(ev>=0?'eb-acc':'eb-neg')+'">'+f(ev)+'</b> · série de 10 positive '+Math.round(100*pos)+' % · '
    +(ev>=0.03?'<b class="eb-acc">à jouer</b>':ev>=0?'<b>jouable, petite mise</b>':ev>=-0.04?'<span class="eb-dim">légèrement perdant : seulement en conviction, petite mise</span>'
      :'<b class="eb-neg">à éviter</b> : tu perds en moyenne '+(100*-ev).toFixed(0)+' centimes par euro misé');
};
</script><style>
</style>"""


def section_html(now=None):
    """Carte « Props du soir » (onglet Aujourd'hui et Basket > Picks)."""
    try:
        P = candidates(now)
    except Exception as e:
        print(f"  [!] props du soir : {type(e).__name__}: {e}")
        return ""
    s = stats()
    track = (f'Suivi réel : {s["w"]}/{s["n"]} gagnés (attendu {_fr(s["expected"], 1)}) ; aux cotes « prends si », ROI '
             f'{100 * s["roi_at_take"]:+.0f} %.'.replace(".", ",", 0) if s else "Suivi réel : chaque prop affiché est réglé sur la feuille de match.")
    more = (f'<details class="eb-det"><summary>Voir les {len(P) - SHOW_FIRST} autres props</summary>'
            f'<div class="pe-grid" style="margin-top:12px">{"".join(card_html(x) for x in P[SHOW_FIRST:])}</div></details>'
            if len(P) > SHOW_FIRST else "")
    body = (f'<div class="pe-grid">{"".join(card_html(x) for x in P[:SHOW_FIRST])}</div>{more}' if P else
            '<p class="td-none">Aucun prop ce soir où le marché, ma simulation et l’historique vont dans le même sens à une '
            'cote d’au moins 1,60.</p>')
    return (CSS + assets() + '<div class="eb-card"><h3 class="eb-h">📊 Props du soir <small>façon PropsEdge · marché sans marge + '
            'historique + ma simu</small></h3>' + body +
            '<p class="eb-note">Cote juste = probabilité DraftKings sans sa marge, corrigée de 10 % de l’écart de ma simulation '
            '(réglage validé sur 613 sélections réelles). L’historique (saison, face à l’adversaire, L5, L10, L20) sert de '
            'garde-fou : le marché le connaît déjà, il ne crée pas d’avantage à lui seul. Le pari est rentable seulement si ton '
            f'bookmaker paie au moins la cote « prends si » (cote juste + 3 %). {track}</p></div>')
