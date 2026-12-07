"""
nba_sim_site.py — Onglet « Simulation NBA » : liste des matchs a gauche, fiche du match a droite.

Donnees : data/nba_sim.json (nba_sim_run.py / veille nba_live.py, 10 000 simulations par match).
Publication : la section est ecrite dans nba_sim.html (mis a jour par la veille sans toucher a
index.html) ; index.html en garde une copie de secours et la remplace par nba_sim.html si plus recent.
Styles : composants .eb-* de site_theme.py ; JS de selection partage avec
foot_analyse_site.py. Visibilite par classes uniquement (optimize_html convertit
les styles en ligne en classes).
"""
import os
import html
import json
from datetime import datetime, timedelta, timezone

from foot_analyse_site import SCRIPT as EB_SCRIPT
import site_live
import site_verdict as V
import nba_prop_calib as PC

try:
    from zoneinfo import ZoneInfo
    TZ_PARIS, TZ_NY = ZoneInfo("Europe/Paris"), ZoneInfo("America/New_York")
except Exception:
    TZ_PARIS, TZ_NY = timezone(timedelta(hours=1)), timezone(timedelta(hours=-4))

SIM_PATH = "data/nba_sim.json"
FRAGMENT = "nba_sim.html"
SECTION_REV = "r7"   # r7 : calendrier jusqu au mois en cours (03/12/2026) ; r6 : calendrier avec data-daily (03/12/2026) ; a augmenter quand le code de la section change sans nouvelle simulation (r2 : match le plus probable face aux lignes, 18/11/2026)
JOURS = ["Lun.", "Mar.", "Mer.", "Jeu.", "Ven.", "Sam.", "Dim."]
STAT_LABELS = {"PTS": "Points", "REB": "Rebonds", "AST": "Passes", "3PM": "Paniers à 3 pts", "PRA": "Pts + Reb + Pas",
               "PR": "Pts + Reb", "PA": "Pts + Pas", "RA": "Reb + Pas", "STL": "Interceptions", "BLK": "Contres"}
STAT_SHORT = {"PTS": "Pts", "REB": "Reb", "AST": "Pas", "3PM": "3pts", "PRA": "PRA", "PR": "P+R", "PA": "P+A",
              "RA": "R+A", "STL": "Int", "BLK": "Ctr"}
# Bilan des backtests contre les vraies lignes (nba_backtest.py, labels m_U / late_U / blind_*)
BACKTEST_NOTE = ("Sur la ligne de clôture, le simulateur ne bat pas le bookmaker. Sa force : repérer les cotes "
                 "d’ouverture mal placées sur les 3 pts, passes, interceptions et contres (voir la sélection).")
PICKS_PATH = "data/nba_sim_picks.json"
PICK_STATS = ("3PM", "AST", "STL", "BLK")   # = nba_sim_run.PICK_STATS
SIM_BIAS = 0.025                            # = nba_sim_run.SIM_BIAS
PROPS_SHOWN = 10
SUSPECT_GAP = 0.20


def load_sim(path=SIM_PATH):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _e(s):
    return html.escape(str(s if s is not None else ""))


def _pct(x, d=1):
    return f"{100 * x:.{d}f}".replace(".", ",") + " %"


def _when(iso, now):
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(TZ_PARIS)
    except Exception:
        return ""
    if dt.date() == now.date(): day = "Auj."
    elif dt.date() == now.date() + timedelta(days=1): day = "Dem."
    else: day = JOURS[dt.weekday()]
    return f"{day} {dt:%H:%M}"


def _dec(ml):
    if ml is None: return None
    ml = float(ml)
    return 1 + ml / 100 if ml > 0 else 1 + 100 / -ml


def _am(o):
    return "" if o is None else (f"+{o}" if o > 0 else f"−{-o}")


def _nick(team):
    n = team.get("name") or team.get("abbr") or ""
    return n.split()[-1] if n else ""


def _vegas_line(g):
    L = g.get("lines") or {}
    if L.get("home_spread") is None: return None
    sp = L["home_spread"]
    return (g["home"], sp) if sp <= 0 else (g["away"], -sp)


# ── Liste de gauche ──────────────────────────────────────────────────────────

def _item(g, gid, now, first):
    L = g.get("lines") or {}
    chips = ""
    for team, key in ((g["away"], "away_ml"), (g["home"], "home_ml")):
        d = _dec(L.get(key))
        if d: chips += f'<span class="eb-chip"><em>{_e(team["abbr"])}</em>{d:.2f}</span>'
    if L.get("total"):
        chips += f'<span class="eb-chip"><em>O/U</em>{L["total"]}</span>'
    if g.get("events"):
        chips += f'<span class="eb-chip hl" title="Informations reçues depuis la première simulation"><em>Infos</em>{len(g["events"])}</span>'
    return (f'<button class="eb-item{" on" if first else ""}" data-id="{gid}" onclick="ebPick(\'nba\',\'{gid}\')">'
            f'<div class="eb-item-top"><span>NBA {site_live.badge("nba", "nba", g["gid"])}</span><span>{_when(g.get("date", ""), now)}</span></div>'
            f'<div class="eb-item-t">{_e(_nick(g["away"]))} @ {_e(_nick(g["home"]))}</div>'
            f'<div class="eb-chips">{chips}</div></button>')


# ── Fiche du match ───────────────────────────────────────────────────────────

def _form(team):
    cells = "".join(f'<i class="{"v" if r == "V" else "d"}">{r}</i>' for r in team.get("form") or [])
    return f'<div class="eb-form" title="5 derniers matchs, du plus ancien au plus récent">{cells}</div>' if cells else ""


def _kpi(label, p, sub=""):
    return (f'<div class="eb-card eb-kpi"><span class="eb-kpi-l">{label}</span>'
            f'<span class="eb-kpi-v">{_pct(p)}</span><span class="eb-bar"><i style="--w:{100 * p:.1f}%"></i></span>'
            + (f'<span class="eb-kpi-s">{sub}</span>' if sub else "") + '</div>')


def _livecard(g):
    """Carte « En direct » (scores ESPN dans le navigateur) avec l'avancement des selections du match."""
    picks = [[p["id"], p["name"], p["stat"], p["pick"], p["line"]] for p in g.get("props") or [] if p.get("pick")]
    return site_live.card("nba", "nba", g["gid"], picks)


def _header(g, now):
    t, h, a, L = g["team"], g["home"], g["away"], g.get("lines") or {}
    vl = _vegas_line(g)
    vegas = (f' · {_e(g.get("book") or "DraftKings")} : {_e(vl[0]["abbr"])} {vl[1]:+.1f} · O/U {L["total"]}'
             if vl and L.get("total") else "")

    def side(team, pts):
        return (f'<div class="eb-team"><span class="eb-team-n">{_e(_nick(team))}</span>{_form(team)}'
                f'<span class="eb-team-sub">Points attendus : <b>{pts:.1f}</b> · bilan <b>{_e(team.get("record", "–"))}</b></span></div>')
    lab = _e(f'{_nick(a)} @ {_nick(h)}').replace("'", "&#39;")
    return (f'<div class="eb-card"><div class="eb-meta">NBA · {_when(g.get("date", ""), now)}{vegas}</div>'
            f'<div class="eb-vs">{side(a, t["away_mean"])}<span class="eb-vs-x">@</span>{side(h, t["home_mean"])}</div>'
            f'<button class="eb-more eb-ask" data-ko="{_e(g.get("date", ""))}" data-live-key="nba|nba|{_e(g["gid"])}" '
            f'onclick="window.ebAnalyse&&ebAnalyse(\'nba\',\'{_e(g["gid"])}\',\'{lab}\',this)">'
            '💬 Analyse approfondie avec Claude</button></div>')


def _infobar(g):
    n = f'{g.get("n_sims", 10000):,}'.replace(",", " ")
    return ('<div class="eb-card"><div class="eb-ctrl">'
            f'<span class="eb-meta"><b class="eb-acc">{n}</b> simulations · rythme, adresse, minutes, blessures et lignes Vegas</span>'
            f'<span class="eb-ctrl-info">{BACKTEST_NOTE}</span></div></div>')


def _kpis(g):
    t, h, a, L = g["team"], g["home"], g["away"], g.get("lines") or {}
    p = t["p_home_win"]

    def odds(key, prob):
        fair = f"juste {1 / max(prob, 1e-3):.2f}"
        return f"cote {_dec(L.get(key)):.2f} · {fair}" if L.get(key) is not None else f"cote {fair}"
    row1 = (f'<div class="eb-g3">{_kpi("Victoire " + _e(_nick(a)), 1 - p, odds("away_ml", 1 - p))}'
            f'{_kpi("Match serré (écart ≤ 5 pts)", t.get("p_close", 0), "prolongation " + _pct(t["p_ot"]))}'
            f'{_kpi("Victoire " + _e(_nick(h)), p, odds("home_ml", p))}</div>')
    vl = _vegas_line(g)
    if t.get("p_over_total") is not None:
        over = _kpi(f'Plus de {L["total"]} pts', t["p_over_total"], f'total projeté {t["total_mean"]:.1f}')
    else:
        over = _kpi("Écart ≥ 15 pts", t.get("p_blowout", 0), f'total projeté {t["total_mean"]:.1f}')
    if vl and t.get("p_home_cover") is not None:
        pc = t["p_home_cover"] if vl[0] is h else 1 - t["p_home_cover"]
        cover = _kpi(f'{_e(_nick(vl[0]))} {vl[1]:+.1f} couvert', pc, f'écart projeté {abs(t["margin_mean"]):.1f} pts')
    else:
        cover = _kpi("Écart ≥ 15 pts", t.get("p_blowout", 0))
    tiles = "".join(f'<div class="eb-tile"><b>{_e(x["team"])} {x["range"]}</b><small>{_pct(x["p"])}</small></div>'
                    for x in (t.get("margin_top") or [])[:6])
    margins = (f'<div class="eb-card eb-kpi"><span class="eb-kpi-l">Écarts les plus probables</span>'
               f'<div class="eb-tiles">{tiles}</div></div>')
    return row1 + f'<div class="eb-g3">{over}{cover}{margins}</div>'


def _hist(g):
    t, L = g["team"], g.get("lines") or {}
    hist = t.get("total_hist") or []
    if not hist: return ""
    top = max(x["p"] for x in hist) or 1
    line = L.get("total")

    def has_line(lab):
        if line is None: return False
        lo = -1e9 if lab == "<200" else float(lab.rstrip("+"))
        hi = 200 if lab == "<200" else (1e9 if lab.endswith("+") else lo + 10)
        return lo <= line < hi
    bars = "".join(f'<div class="eb-hb{" mark" if has_line(x["label"]) else ""}"><em>{_pct(x["p"])}</em>'
                   f'<i style="--h:{100 * x["p"] / top:.1f}%"></i></div>' for x in hist)
    xs = "".join(f'<span>{_e(x["label"])}</span>' for x in hist)
    note = f' <small>hachuré = tranche de la ligne O/U {line}</small>' if line else ""
    return (f'<div class="eb-card"><h3 class="eb-h">Distribution du total de points{note}</h3>'
            f'<div class="eb-hist">{bars}</div><div class="eb-hx">{xs}</div></div>')


def _rb(q, scale, line=None):
    pos = lambda v: max(0.0, min(100.0, 100.0 * v / scale))
    out = (f'<span class="eb-rb" style="--a:{pos(q[0]):.1f}%;--b:{100 - pos(q[4]):.1f}%;--c:{pos(q[1]):.1f}%;'
           f'--d:{100 - pos(q[3]):.1f}%;--m:{pos(q[2]):.1f}%"><i class="o"></i><i class="in"></i><i class="m"></i>')
    if line is not None:
        out += f'<i class="l" style="--x:{pos(line):.1f}%" title="Ligne DraftKings {line}"></i>'
    return out + "</span>"


# Tableaux des joueurs (Wilson, 04/11/2026) : toutes les stats, moyennes des 10 000 simulations ET de la saison
# reelle, chacun dans un bloc qu'on ouvre / ferme (<details>) pour ne pas allonger la page.
PL_STATS = (("MIN", "Min"), ("PTS", "Pts"), ("REB", "Reb"), ("AST", "Pas"), ("3PM", "3pts"), ("STL", "Int"),
            ("BLK", "Ctr"), ("PR", "PR"), ("PA", "PA"), ("RA", "RP"), ("PRA", "PRA"))
PL_CSS = ("<style>.eb-det{margin:10px 0}.eb-det>summary{cursor:pointer;list-style:none;font:600 14px var(--sans);"
          "color:var(--tx);padding:10px 12px;border:1px solid var(--line2);border-radius:10px;background:var(--chip)}"
          ".eb-det>summary::-webkit-details-marker{display:none}.eb-det>summary::before{content:'▸ ';color:var(--acc)}"
          ".eb-det[open]>summary::before{content:'▾ '}.eb-det>summary small{color:var(--di);font:400 11.5px var(--mono);margin-left:6px}"
          ".eb-det .eb-scroll{margin-top:8px}.eb-tbl.eb-stk td:first-child,.eb-tbl.eb-stk th:first-child{position:sticky;left:0;"
          "background:var(--panel);z-index:1;max-width:150px;overflow:hidden;text-overflow:ellipsis}</style>")


_SEASON = {}


def season_stats(pid):
    """Moyennes REELLES de la saison d'un joueur, lues dans les feuilles de match (aucun lien avec la simulation :
    remarque de Wilson, 04/11/2026). Cache par processus."""
    if "logs" not in _SEASON:
        try:
            import nba_sim_run as R
            year = R.season_year(datetime.now(timezone.utc).date())
            logs, _, _ = R._logs(year)
            _SEASON.update(logs=logs, year=year)
        except Exception:
            _SEASON.update(logs={}, year=None)
    rs = [r for r in _SEASON["logs"].get(str(pid)) or _SEASON["logs"].get(pid) or [] if r.get("season") == _SEASON["year"]]
    if not rs: return None
    n = len(rs)
    m = lambda f: round(sum(f(r) for r in rs) / n, 1)
    return {"n": n, "MIN": m(lambda r: r["MIN"]), "PTS": m(lambda r: r["PTS"]), "REB": m(lambda r: r["REB"]),
            "AST": m(lambda r: r["AST"]), "3PM": m(lambda r: r["3PM"]), "STL": m(lambda r: r["STL"]), "BLK": m(lambda r: r["BLK"]),
            "PR": m(lambda r: r["PTS"] + r["REB"]), "PA": m(lambda r: r["PTS"] + r["AST"]), "RA": m(lambda r: r["REB"] + r["AST"]),
            "PRA": m(lambda r: r["PTS"] + r["REB"] + r["AST"])}


def _pl_groups(g):
    for side in ("away", "home"):
        ps = sorted([p for p in g["players"] if p["side"] == side and p["p_play"] >= 0.3 and p["MIN"] >= 8],
                    key=lambda p: -p["MIN"] * p["p_play"])
        starters = [p for p in ps if p.get("starter")][:5]
        if len(starters) < 5: starters = ps[:5]
        for label, group in (("5 majeur", starters), ("Banc", [p for p in ps if p not in starters])):
            if group: yield g[side], label, group


def _players(g):
    lines = {(p["id"], p["stat"]): p["line"] for p in g.get("props") or []}
    scale = max([p["PTS"]["q"][4] for p in g["players"]] + [30]) * 1.05
    ncol = len(PL_STATS) + 1
    sim, sea = "", ""
    for team, label, group in _pl_groups(g):
        sec = f'<tr class="sec"><td colspan="{ncol}">{_e(team.get("name"))} · {label}</td></tr>'
        sim += sec; sea += sec
        for p in group:
            tag = ""
            if p.get("status"): tag = '<span class="eb-tag warn">incertain</span>'
            elif p["p_play"] < 0.9: tag = f'<span class="eb-tag">joue {_pct(p["p_play"], 0)}</span>'
            if p.get("n_season", 0) < 2: tag += '<span class="eb-tag" title="Projection moins fiable">peu de données</span>'
            cells = ""
            for k, _ in PL_STATS:   # data-v : valeur de tri (ebSortPl)
                v = p["MIN"] if k == "MIN" else (p.get(k) or {}).get("mean", 0)
                if k == "MIN": cells += f'<td class="n" data-v="{v:.1f}">{v:.0f}</td>'
                elif k == "PTS": cells += f'<td class="n" data-v="{v:.2f}"><b>{v:.1f}</b>{_rb(p["PTS"]["q"], scale, lines.get((p["id"], "PTS")))}</td>'
                else: cells += f'<td class="n" data-v="{v:.2f}">{v:.1f}</td>'
            sim += f'<tr><td data-v="{_e(p["name"])}">{_e(p["name"])}{tag}</td>{cells}</tr>'
            se = season_stats(p["id"]) or p.get("season") or {}   # feuilles de match reelles
            sea += (f'<tr><td data-v="{_e(p["name"])}">{_e(p["name"])} <span class="eb-dim">{se.get("n", 0)} m.</span></td>'
                    + "".join(f'<td class="n" data-v="{se[k]}">{se[k]:.{0 if k == "MIN" else 1}f}</td>' if k in se
                              else '<td class="n eb-dim" data-v="-1">–</td>' for k, _ in PL_STATS) + '</tr>')
    head = ('<tr><th class="eb-sort" onclick="ebSortPl(this)" title="Trier">Joueur</th>'
            + "".join(f'<th class="eb-sort" onclick="ebSortPl(this)" title="Trier">{h}</th>' for _, h in PL_STATS) + "</tr>")
    n = g.get("n_sims") or 10000
    return (PL_CSS
            + f'<details class="eb-det"><summary>Moyennes des {n:,} simulations'.replace(",", " ")
            + '<small>ce soir · matchs où le joueur joue</small></summary>'
            '<p class="eb-note eb-note-top">Barre (points) : 8 matchs simulés sur 10 (fin), 1 sur 2 (épais), trait blanc = médiane, '
            'pointillés = ligne DraftKings. Int = interceptions, Ctr = contres, PR = points + rebonds, PA = points + passes, '
            'RP = rebonds + passes.</p>'
            f'<div class="eb-scroll"><table class="eb-tbl eb-stk">{head}{sim}</table></div></details>'
            '<details class="eb-det"><summary>Moyennes de la saison réelle<small>matchs joués cette saison (m.)</small></summary>'
            f'<div class="eb-scroll"><table class="eb-tbl eb-stk">{head}{sea}</table></div></details>')


def _props(g, gid):
    props = g.get("props") or []
    if not props:
        return '<div class="eb-empty">Lignes DraftKings pas encore publiées (en général la veille au soir).</div>'
    gap = lambda p: abs(p["p_sim"] - p["p_mkt"])
    rows = sorted(props, key=lambda p: (gap(p) >= SUSPECT_GAP, -gap(p)))
    stats = [s for s in STAT_LABELS if any(p["stat"] == s for p in rows)]
    seg = (f'<div class="eb-seg"><button class="on" onclick="ebProps(\'{gid}\',\'ALL\',this)">Tous</button>'
           + "".join(f'<button onclick="ebProps(\'{gid}\',\'{s}\',this)">{STAT_SHORT[s]}</button>' for s in stats) + '</div>')
    body = ""
    for i, p in enumerate(rows):
        d = p["p_sim"] - p["p_mkt"]
        over = d >= 0
        sus = gap(p) >= SUSPECT_GAP and p["stat"] not in PICK_STATS
        cls = "eb-dim" if sus else ("eb-acc" if gap(p) >= 0.08 else "")
        hide = " eb-off" if i >= PROPS_SHOWN else ""
        flag = ('<span class="eb-tag" title="Écart trop grand pour être crédible : le bookmaker intègre sûrement '
                'une info absente du modèle">suspect</span>') if sus else ""
        if p.get("pick"):
            flag += '<span class="eb-tag acc" title="Retenu par la sélection du simulateur">sélection</span>'
        price = p["over"] if over else p["under"]
        # data-v : valeur de tri de chaque colonne (ebSort)
        body += (f'<tr class="eb-prop{hide}" data-stat="{p["stat"]}" data-i="{i}"><td data-v="{_e(p["name"])}">{_e(p["name"])}</td>'
                 f'<td data-v="{_e(STAT_LABELS.get(p["stat"], p["stat"]))}">{_e(STAT_LABELS.get(p["stat"], p["stat"]))}</td>'
                 f'<td class="n" data-v="{p["line"]}"><b>{p["line"]}</b></td>'
                 f'<td class="n" data-v="{p["p_sim"]:.4f}"><span class="eb-pp"><i style="--w:{100 * p["p_sim"]:.1f}%"></i></span>{_pct(p["p_sim"], 0)}'
                 f'<small class="eb-dim" title="Probabilité calée : ce que la simulation apporte vraiment sur cette stat, mesuré sur 2 saisons de vraies lignes"> · calé {_pct(PC.p_over(p["stat"], p["p_sim"], p["p_mkt"]), 0)}</small></td>'
                 f'<td class="n" data-v="{p["p_mkt"]:.4f}"><span class="eb-pp bk"><i style="--w:{100 * p["p_mkt"]:.1f}%"></i></span>{_pct(p["p_mkt"], 0)}</td>'
                 f'<td class="n {cls}" data-v="{abs(d):.4f}">{"+" if d >= 0 else "−"}{abs(100 * d):.0f} pts{flag}</td>'
                 f'<td class="n" data-v="{"Over" if over else "Under"}{_dec(price):06.3f}">{"Over" if over else "Under"} '
                 f'<span class="eb-dim">{_am(price)}</span></td></tr>')
    more = (f'<button class="eb-more" onclick="ebPropsMore(\'{gid}\',this)">Voir les {len(rows)} props</button>'
            if len(rows) > PROPS_SHOWN else "")
    head = "".join(f'<th class="eb-sort" onclick="ebSort(this)" title="Trier">{h}</th>'
                   for h in ("Joueur", "Marché", "Ligne", "Over simu", "Over book", "Écart", "Côté simu"))
    return (f'{seg}<div class="eb-scroll"><table class="eb-tbl eb-cards" id="eb-props-{gid}"><tr>{head}</tr>{body}</table></div>{more}'
            '<p class="eb-note">Probabilité de dépasser la ligne, marge du bookmaker retirée. La simulation seule est trop sûre '
            'd’elle (sur sa sélection : 61 % annoncés, 52 % gagnés) : « calé » = marché + la part de son avis qui s’est vérifiée '
            'sur deux saisons de vraies lignes, stat par stat (c’est la probabilité utilisée pour les picks). Écarts ≥ 20 pts (« suspect ») '
            'en fin de liste : ils signalent presque toujours une info que le modèle n’a pas (minutes, nouveau rôle, blessure).</p>')


def _typical(g):
    ty, h, a = g["typical"], g["home"], g["away"]
    box = ty.get("box") or []
    rows = ""
    for side, team in (("away", a), ("home", h)):
        rows += f'<tr class="sec"><td colspan="6">{_e(team.get("name"))} · {ty[side]} pts</td></tr>'
        for b in sorted([b for b in box if b["side"] == side], key=lambda b: -b["PTS"])[:5]:
            rows += (f'<tr><td>{_e(b["name"])}</td><td class="n">{b["MIN"]}</td><td class="n"><b>{b["PTS"]}</b></td>'
                     f'<td class="n">{b["REB"]}</td><td class="n">{b["AST"]}</td><td class="n">{b["3PM"]}</td></tr>')
    ot = " · après prolongation" if ty.get("ot") else ""
    return (f'<div class="eb-vs eb-vs-typ"><div class="eb-team"><span class="eb-kpi-v">{ty["away"]}</span>'
            f'<span class="eb-team-sub">{_e(_nick(a))}</span></div><span class="eb-vs-x">–</span>'
            f'<div class="eb-team"><span class="eb-kpi-v">{ty["home"]}</span><span class="eb-team-sub">{_e(_nick(h))}</span></div></div>'
            f'<div class="eb-scroll"><table class="eb-tbl"><tr><th>Joueur</th><th>Min</th><th>Pts</th><th>Reb</th><th>Pas</th>'
            f'<th>3pts</th></tr>{rows}</table></div>'
            f'<p class="eb-note">Le tirage le plus proche du match médian{ot} : un scénario plausible pour se projeter, pas une prédiction.</p>')


def _tabs(g, gid):
    n_props = len(g.get("props") or [])
    return ('<div class="eb-card"><div class="eb-seg">'
            '<button class="on" onclick="ebSeg(this,\'pl\')">Joueurs</button>'
            f'<button onclick="ebSeg(this,\'pr\')">Props DraftKings · {n_props}</button></div>'
            f'<div class="eb-pane on" data-pane="pl">{_players(g)}</div>'
            f'<div class="eb-pane" data-pane="pr">{_props(g, gid)}</div></div>')


# ── Selection du simulateur ─────────────────────────────────────────────────

def load_picks(path=PICKS_PATH):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f).get("picks") or {}
    except (OSError, ValueError):
        return {}


UNIT = {"AST": "passes", "3PM": "paniers à 3 pts", "STL": "interceptions", "BLK": "contres"}


def _n(v, d=1):
    return f"{v:.{d}f}".replace(".", ",")


def _why_text(p):
    """Argumentaire d'un pick, redige a partir des faits calcules par nba_sim_run._why. Ordre (Wilson, 04/11/2026) :
    temps de jeu et sa raison -> rendement et role -> rythme -> adversaire -> projection et marge d'erreur ->
    historique remis en contexte (minutes de chaque match, reussite a temps de jeu comparable) -> marche."""
    w = p.get("why")
    if not w:
        return ""
    over = p["pick"] == "o"
    unit, line = UNIT.get(p["stat"], STAT_LABELS.get(p["stat"], p["stat"]).lower()), _n(p["line"])
    ps = min(max(p["p_sim"] + SIM_BIAS, 0), 1)
    ps, pm = (ps, p["p_mkt"]) if over else (1 - ps, 1 - p["p_mkt"])
    fav = lambda good: f'<b class="{"eb-acc" if good else "eb-neg"}">{"favorable" if good else "défavorable"}</b>'
    sg = lambda d: ("+" if d > 0 else "−") + _n(abs(d), 0)
    items = []
    cur, prev = w.get("cur"), w.get("prev")
    # 1. Temps de jeu
    base = w.get("min_cur") or (cur or {}).get("min")
    txt = f'🕒 <b>Temps de jeu</b> : <b>{w["min"]:.0f} min</b> prévues'
    if w.get("min_q"): txt += f' (8 matchs simulés sur 10 entre {w["min_q"][0]} et {w["min_q"][1]} min)'
    if base:
        d = w["min"] - base
        txt += f', pour {base:.0f} en moyenne cette saison' + (f' (<b>{sg(d)} min</b>, {fav((d > 0) == over)} au pari)' if abs(d) >= 2 else "")
    why_min = [f'sans {_e(c["who"])} il joue {c["min"][0]:.0f} min ({c["n"]} matchs, {c["min"][1]:.0f} avec lui)'
               for c in w.get("ctx") or [] if abs(c["min"][0] - c["min"][1]) >= 2]
    if w.get("spread") and w["spread"] >= 10:
        why_min.append(f'écart Vegas de {_n(w["spread"])} pts : les titulaires peuvent finir sur le banc')
    items.append(txt + (" — " + " ; ".join(why_min) if why_min else "") + ".")
    # 2. Rendement et role
    r = w.get("rate") or {}
    if r.get("cur") is not None:
        items.append(f'⚙️ <b>Rendement</b> : {_n(r["cur"])} {unit} par 36 min cette saison'
                     + (f', {_n(r["l10"])} sur ses 10 derniers matchs' if r.get("l10") is not None else "")
                     + f' ; le simulateur retient <b>{_n(r["now"])}</b> par 36 min ce soir (coéquipiers présents, adversaire, rythme).')
    ro = w.get("role")
    if ro:
        pct = ro["key"].startswith("s_")
        v, avg = (100 * ro["val"], 100 * ro["team_avg"]) if pct else (100 * ro["val"], 100 * ro["team_avg"])
        items.append(f'🎯 <b>Rôle</b> : ' + (f'{v:.0f} % {ro["txt"]}' if pct else f'{_n(v)} {ro["txt"].replace("par possession jouée", "pour 100 possessions jouées")}')
                     + f' quand il est sur le terrain (moyenne de son équipe : {avg:.0f}{" %" if pct else ""}'
                     + (f', {ro["rank"]}{"er" if ro["rank"] == 1 else "e"} sur {ro["n"]}' if ro.get("rank") else "") + ').')
    # 3. Rythme
    pc = w.get("pace")
    if pc and pc.get("league"):
        d = pc["game"] / pc["league"] - 1
        tm = lambda x: "rapide" if x >= 1 else "lent" if x <= -1 else "dans la moyenne"
        items.append(f'🏃 <b>Rythme</b> : {pc["game"]:.0f} possessions attendues (moyenne de la ligue {pc["league"]:.0f}) — '
                     f'son équipe joue {tm(pc["team"])} ({sg(pc["team"])}), {_e((w.get("opp") or {}).get("abbr") or "l’adversaire")} '
                     f'{tm(pc["opp"])} ({sg(pc["opp"])})'
                     + (f' : {abs(100 * d):.0f} % d’occasions en {"plus" if d > 0 else "moins"}, {fav((d > 0) == over)}.' if abs(d) >= 0.015 else " : sans effet notable."))
    # 4. Adversaire
    o = w.get("opp")
    if o and o["league"]:
        d = o["allowed"] / o["league"] - 1
        if abs(d) >= 0.05:
            items.append(f'🛡️ <b>Adversaire</b> : {_e(o["abbr"])} concède {_n(o["allowed"])} {unit} par match sur ses 15 derniers '
                         f'({"+" if d > 0 else "−"}{abs(100 * d):.0f} % par rapport à la moyenne de la ligue, {fav((d > 0) == over)}).')
        else:
            items.append(f'🛡️ <b>Adversaire</b> : {_e(o["abbr"])} dans la moyenne de la ligue ({_n(o["allowed"])} {unit} concédés par match).')
    for c in w.get("ctx") or []:   # le joueur dans ses matchs recents sans ce coequipier
        d = c["val"][0] - c["val"][1]
        tag = fav((d > 0) == over) if abs(d) >= 0.1 * max(c["val"][1], 1) else "neutre"
        items.append(f'👥 Sans {_e(c["who"])} ({c["n"]} matchs) : {c["min"][0]:.0f} min et <b>{_n(c["val"][0])} {unit}</b> par match, '
                     f'contre {c["min"][1]:.0f} min et {_n(c["val"][1])} avec lui → {tag}.')
    for c in w.get("opp_ctx") or []:   # ce que l'adversaire concede sans son absent
        d = c["val"][0] - c["val"][1]
        tag = fav((d > 0) == over) if abs(d) >= 0.08 * max(c["val"][1], 1) else "neutre"
        items.append(f'👥 En face, sans {_e(c["who"])} ({c["n"]} matchs) : {_e((o or {}).get("abbr") or "l’adversaire")} '
                     f'concède <b>{_n(c["val"][0])} {unit}</b> par match, contre {_n(c["val"][1])} avec lui → {tag}.')
    if w.get("out") and not w.get("ctx"):
        items.append(f'👥 Absents dans son équipe : {_e(", ".join(w["out"]))}. Le simulateur redistribue leurs minutes et leurs ballons.')
    # 5. Projection et marge d'erreur
    q = w.get("q")
    items.append(f'📐 <b>Projection</b> : <b>{_n(w["proj"])} {unit}</b> (médiane {_n(w["med"], 0)}'
                 + (f' ; 8 matchs simulés sur 10 entre {_n(q[0], 0)} et {_n(q[1], 0)}' if q else "") + ') → '
                 f'{"plus" if over else "moins"} de {line} dans <b>{_pct(ps, 0)}</b> des 10 000 matchs simulés, '
                 f'contre {_pct(pm, 0)} selon le bookmaker.')
    # 6. Historique remis en contexte
    if cur:
        l5 = " · ".join(f'{_n(v, 0)} ({mn} min)' for v, mn in (w.get("last5m") or [])) or ", ".join(_n(v, 0) for v in w.get("last") or [])
        items.append(f'📊 <b>Historique</b> : {_n(cur["avg"])} par match cette saison en {cur["min"]:.0f} min ({cur["n"]} matchs)'
                     + (f' ; 5 derniers : {l5}' if l5 else "") + '.')
    if w.get("l10_n") and w["l10_n"] > (cur or {}).get("n", 0):
        k = w["l10_over"] if over else w["l10_n"] - w["l10_over"]
        items.append(f'📊 Sur ses {w["l10_n"]} derniers matchs : {k}/{w["l10_n"]} {"au-dessus" if over else "en dessous"} de {line}.')
    cm = w.get("cmp")
    if cm and cm["n"] >= 3:
        k = cm["over"] if over else cm["n"] - cm["over"]
        items.append(f'📊 <b>À temps de jeu comparable</b> ({cm["thr"]}+ min, {cm["n"]} matchs récents) : <b>{k}/{cm["n"]}</b> '
                     f'{"au-dessus" if over else "en dessous"} de {line}, {_n(cm["avg"])} {unit} en moyenne.')
    if cm and cm["n"] >= 5:
        rate = (cm["over"] if over else cm["n"] - cm["over"]) / cm["n"]
        if rate < 0.45 and ps >= 0.55:
            items.append(f'<span class="eb-warn">⚠️ Contre-argument : à temps de jeu comparable, le pari n’est passé que '
                         f'{round(100 * rate)} % du temps ({cm["n"]} matchs) alors que le simulateur annonce {_pct(ps, 0)}. '
                         'Le simulateur voit autre chose (adversaire, coéquipiers, rythme) : à vérifier avant de jouer.</span>')
    if prev:
        txt = f'📊 Saison passée : {_n(prev["avg"])} en {prev["min"]:.0f} min'
        if cur and abs(cur["min"] - prev["min"]) >= 4:
            txt += (f', temps de jeu en {"hausse" if cur["min"] > prev["min"] else "baisse"} '
                    f'de {abs(cur["min"] - prev["min"]):.0f} min cette saison')
        items.append(txt + ".")
    n_games = (cur or {}).get("n", 0) + (prev or {}).get("n", 0)
    if n_games < 10:
        items.append(f'<span class="eb-warn">Prudence : seulement {n_games} match{"s" if n_games > 1 else ""} '
                     f'en {"deux saisons" if prev else "un an"}, la projection repose en partie sur des moyennes de poste.</span>')
    price = p["over"] if over else p["under"]
    opn = p.get("over_open") if over else p.get("under_open")
    if opn is not None and _dec(opn) and abs(_dec(opn) - _dec(price)) >= 0.02:
        moved = _dec(price) < _dec(opn)
        items.append(f'💱 Cote passée de {_dec(opn):.2f} à {_dec(price):.2f} depuis l’ouverture : '
                     + ("le marché va déjà dans ce sens, une partie de l’avantage est déjà prise." if moved
                        else "le marché va dans l’autre sens, prudence."))
    pro, con = sum("eb-acc" in t for t in items), sum("eb-neg" in t or "Contre-argument" in t for t in items)
    items.append(f'⚖️ <b>Bilan</b> : {pro} argument{"s" if pro > 1 else ""} pour, {con} contre. Rappel du suivi réel : '
                 'le simulateur annonce en moyenne 61 % sur ses sélections pour 52 % obtenus, la cote du bookmaker reste la référence.')
    return '<ul class="eb-why-l">' + "".join(f"<li>{t}</li>" for t in items) + "</ul>"


def _pick_rows(items, g=None):
    """Une ligne par pick (triee par ecart decroissant) + sa ligne « Pourquoi ? » (repliee sauf la premiere).
    g (vue Picks) : identifiant data-np et libelle data-npl pour la notification « nouveaux picks » (site_newpicks)."""
    rows = ""
    match = f'{_nick(g["away"])} @ {_nick(g["home"])}' if g else ""
    for n, p in enumerate(sorted(items, key=lambda p: -abs(p["p_sim"] + SIM_BIAS - p["p_mkt"]))):
        over = p["pick"] == "o"
        price = p["over"] if over else p["under"]
        opn = p.get("over_open") if over else p.get("under_open")
        ps = min(max(p["p_sim"] + SIM_BIAS, 0), 1)
        ps, pm = (ps, p["p_mkt"]) if over else (1 - ps, 1 - p["p_mkt"])
        moved = ""
        if opn is not None and _dec(opn) and abs(_dec(opn) - _dec(price)) >= 0.02:
            moved = f'<span class="eb-dim"> (ouv. {_dec(opn):.2f})</span>'
        why = _why_text(p)
        # 05/11/2026 : plus de data-np sur ces lignes (notification « nouveaux picks ») : en reel, la selection du
        # simulateur a perdu 25 u sur 740 ; la notification vient de la carte « Picks du jour » (site_today.picks_table)
        rows += (f'<tr class="eb-prop eb-pick{" open" if n == 0 and why else ""}" data-stat="{p["stat"]}" data-i="{n}"'
                 f'{" onclick=\"ebWhy(this)\"" if why else ""}><td data-v="{_e(p["name"])}">{_e(p["name"])}</td>'
                 f'<td data-v="{_e(STAT_LABELS.get(p["stat"], p["stat"]))}"><b>{"Over" if over else "Under"} {p["line"]}</b> '
                 f'{_e(STAT_LABELS.get(p["stat"], p["stat"]))}</td>'
                 f'<td class="n" data-v="{_dec(price):.3f}"><b>{_dec(price):.2f}</b>{moved}</td>'
                 f'<td class="n" data-v="{ps:.4f}">{_pct(ps, 0)}</td><td class="n" data-v="{pm:.4f}">{_pct(pm, 0)}</td>'
                 f'<td class="n eb-acc" data-v="{ps - pm:.4f}">+{100 * (ps - pm):.0f} pts</td>'
                 f'<td class="eb-why-b">{"Pourquoi ?" if why else ""}</td></tr>')
        if why:
            rows += f'<tr class="eb-why{"" if n == 0 else " eb-off"}"><td colspan="7">{why}</td></tr>'
    return rows


def _pick_head():
    cols = ("Joueur", "Pari", "Cote", "Simu", "Book", "Écart")
    return "".join(f'<th class="eb-sort" onclick="ebSort(this)" title="Trier">{h}</th>' for h in cols) + "<th></th>"


PICK_NOTE = ("Sélection = écart d’au moins 8 points entre le simulateur et le bookmaker sur les passes, paniers à 3 pts, "
             "interceptions et contres. En historique, le bookmaker corrige souvent sa cote dans notre sens, mais l’avantage "
             "mesuré « à l’ouverture » venait surtout de cotes d’ouverture aberrantes. <b>En réel</b> (suivi depuis le 27/10), "
             "les cotes obtenues valent la clôture (CLV négative) : <b>pas d’avantage démontré à ce jour</b>. À lire comme une "
             "analyse, pas comme un conseil de pari.")


def _track(picks):
    done = [r for r in picks.values() if r.get("result") in ("win", "loss", "push")]
    if not done:
        return '<span class="eb-meta">Suivi réel démarré le 27/10 : premiers résultats après les matchs de ce soir.</span>'
    w = sum(r["result"] == "win" for r in done); l = sum(r["result"] == "loss" for r in done)
    profit = sum((_dec(r["first_price"]) - 1) if r["result"] == "win" else -1 if r["result"] == "loss" else 0 for r in done)
    clv = [r["last_p_mkt"] * _dec(r["first_price"]) - 1 for r in done if r.get("last_p_mkt") is not None]
    clv_txt = f' · CLV {100 * sum(clv) / len(clv):+.1f} %' if clv else ""
    return (f'<span class="eb-meta">Suivi réel depuis le 27/10, tous matchs : <b>{w}-{l}</b> · '
            f'<b class="{"eb-acc" if profit >= 0 else "eb-neg"}">{profit:+.1f} €</b> '
            f'({100 * profit / len(done):+.1f} % sur {len(done)} picks, 1 € par pick, première cote proposée){clv_txt}</span>')


def _selection(g, picks):
    items = [p for p in g.get("props") or [] if p.get("pick")]
    if not items:
        msg = ("Aucune prop retenue pour ce match : pas d’écart assez net sur les 3 pts, passes, interceptions et contres."
               if g.get("props") else "Lignes DraftKings pas encore publiées (en général la veille au soir) : "
               "la sélection apparaîtra à leur sortie.")
        return f'<div class="eb-card eb-sel"><h3 class="eb-h">Sélection du simulateur</h3><div class="eb-empty">{msg}</div></div>'
    return ('<div class="eb-card eb-sel"><div class="eb-ctrl"><h3 class="eb-h eb-h-nomb">Sélection du simulateur '
            f'<small>{len(items)} props · cliquer une ligne pour l’argumentaire</small></h3>{_track(picks)}</div>'
            f'<div class="eb-scroll"><table class="eb-tbl eb-cards" data-all="1"><tr>{_pick_head()}</tr>'
            f'{_pick_rows(items)}</table></div><p class="eb-note">{PICK_NOTE}</p></div>')


def _combos_card(g):
    cs = g.get("combos") or []
    if not cs: return ""
    rows = ""
    for c in cs:
        legs = " + ".join(f'{_e(l["name"])} {"Over" if l["side"] == "o" else "Under"} {l["line"]:g} '
                          f'{_e(STAT_LABELS.get(l["stat"], l["stat"]).lower())}' for l in c["legs"])
        rows += (f'<tr><td class="eb-bk-legs">{legs}</td><td class="n">{_pct(c["p"], 0)}</td><td class="n"><b>{c["fair"]:.2f}</b></td>'
                 f'<td class="n">{c["indep_mkt"]:.2f}</td><td class="n eb-acc">+{100 * (c["lift"] - 1):.0f} %</td></tr>')
    return ('<div class="eb-card"><h3 class="eb-h">Combinés du même match <small>tirages conjoints du simulateur</small></h3>'
            '<div class="eb-scroll"><table class="eb-tbl eb-cards"><tr><th>Combiné</th><th>Proba</th><th>Cote juste</th>'
            f'<th>Cote « indépendante »</th><th>Corrélation</th></tr>{rows}</table></div>'
            '<p class="eb-note">Probabilité de chaque pari = celle du marché (sans marge), plus fiable que le simulateur ; '
            'le simulateur, qui joue le match entier, n’apporte que la <b>corrélation</b> entre les deux (ex. +20 % : ils '
            'arrivent ensemble 20 % plus souvent que s’ils étaient indépendants). « Cote indépendante » = ce que vaudrait '
            'le combiné sans ce lien. Sur Winamax (MyMatch) ou Betclic (Combi), le combiné vaut le coup si le prix proposé '
            '<b>dépasse la cote juste</b>. Outil de vérification, non validé sur l’historique (ces prix n’y figurent pas).</p></div>')


def _video(g, gid, keys=True):
    """Carte « match type en video » : le deroule (data/replays/<gid>.json, nba_replay.py)
    est charge a la demande et rejoue par le lecteur canvas (nba_replay_player.js)."""
    rp = g.get("replay")
    if not rp:
        return ""
    h, a = g["home"], g["away"]
    n = f'{rp["n"]:,}'.replace(",", " ")
    scen = rp.get("scenarios") or [{"path": rp["path"], "final": rp["final"], "home_wins": rp["final"][0] > rp["final"][1],
                                     "p": rp["p_home"] if rp["final"][0] > rp["final"][1] else 1 - rp["p_home"]}]
    btns, lines = "", []
    for i, sc in enumerate(scen):
        win = h if sc["home_wins"] else a
        fin = sc["final"]
        name = f'match-{a["abbr"]}-{h["abbr"]}-{(g.get("date") or "")[:10]}-victoire-{win["abbr"]}'
        lab = ('▶ Le match le plus probable' if sc.get("typical") else
               f'▶ Si {_nick(win)} gagne ({_pct(sc["p"], 0)})' if i else '▶ Regarder')   # ancienne video : libelle neutre
        btns += (f'<button class="eb-btn{" eb-btn-alt" if i else ""}" onclick="ebVideo(this,\'{_e(sc["path"])}\',\'{_e(name)}\')">'
                 f'{_e(lab)}</button>')
        q = sc.get("quarters") or []
        qt = (" <span class=\"eb-dim\">(" + " · ".join(f"{x[1]}-{x[0]}" for x in q) + ")</span>") if q else ""
        lines.append(f'{_e(_nick(a))} <b class="eb-acc">{fin[1]}-{fin[0]}</b> {_e(_nick(h))}{qt}')
    # lignes de props du soir par joueur (id ESPN) : suivies dans la video (alerte « passe », ecran final, 06/11/2026)
    lines_js = {}
    try:
        import nba_props_edge as PE
        for pr in list(g.get("props") or []) + PE._derived_ra(g):
            if pr.get("stat") in ("PTS", "REB", "AST", "3PM", "STL", "BLK", "PR", "PA", "RA", "PRA") and pr.get("line") is not None:
                lines_js.setdefault(str(pr["id"]), {})[pr["stat"]] = float(pr["line"])
    except Exception:
        pass
    lj = json.dumps(lines_js, separators=(",", ":")).replace("</", "<\\/")
    return ('<div class="eb-card eb-video">'
            f'<script type="application/json" class="eb-video-lines">{lj}</script>'
            '<div class="eb-video-head"><div>'
            '<h3 class="eb-h eb-h-nomb">Le match en vidéo <small>match complet ~10 min, toutes les possessions · bouton « Résumé 3 min »</small></h3>'
            f'<div class="eb-meta">{n} matchs simulés possession par possession · match retenu : ' + " / ".join(lines) + '</div></div>'
            f'<div class="eb-video-btns">{btns}</div></div>'
            '<div class="eb-video-host"></div>'
            '<p class="eb-note">' + (f'Match le plus probable : {_e(_nick(h if rp["p_home"] >= 0.5 else a))} gagne '
            f'({_pct(max(rp["p_home"], 1 - rp["p_home"]), 0)} des simulations), score proche de la médiane et chaque joueur '
            'important proche de sa moyenne simulée (points, rebonds, passes, minutes). Le second bouton montre le match type '
            'du scénario de l’outsider, avec sa probabilité. ' if rp.get("p_home") is not None and scen[0].get("typical") else
            'Vidéo en cours de mise à jour : le match le plus probable remplace le tirage au sort. ' if rp.get("p_home") is not None else "")
            + 'Chaque possession est jouée en temps de jeu accéléré : remontée de balle, mise en place, action, horloge des 24 secondes. '
            + 'Score par quart-temps entre parenthèses (visiteur-domicile). Joueurs placés selon leurs zones de tir réelles, défense homme à homme, fautes et '
            'lancers francs simulés (6 fautes = exclusion, joueur chargé de fautes mis au repos). '
            'Bouton « Télécharger MP4 » sous la vidéo.</p></div>' + (_keys(g) if keys else ""))


def _replay_box(path):
    """Feuille de match du match video, cumulee depuis ses evenements exactement comme le lecteur
    (nba_replay_player.js, prepare) : memes chiffres que l'ecran final de la video."""
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None, None
    n = len(d.get("players") or [])
    B = {k: [0.0] * n for k in ("MIN", "PTS", "REB", "AST", "3PM", "STL", "BLK")}
    on, gprev = set(d.get("starters") or []), 0.0
    for e in d.get("events") or []:
        q, c = e.get("q", 1), e.get("c", 0)
        g = (q - 1) * 720 + (720 - c) if q <= 4 else 2880 + (q - 5) * 300 + (300 - c)
        for j in on: B["MIN"][j] += max(0.0, g - gprev) / 60
        gprev = max(gprev, g)
        k = e.get("k")
        if k == "sub":
            on -= set(e.get("out") or []); on |= set(e.get("in") or [])
        elif k == "shot":
            if e.get("made"):
                B["PTS"][e["p"]] += e["v"]
                if e["v"] == 3: B["3PM"][e["p"]] += 1
                if e.get("ast") is not None: B["AST"][e["ast"]] += 1
            if e.get("blk") is not None: B["BLK"][e["blk"]] += 1
        elif k == "ft" and e.get("made"):
            B["PTS"][e["p"]] += 1
        elif k == "reb":
            B["REB"][e["p"]] += 1
        elif k == "to" and e.get("stl") is not None:
            B["STL"][e["stl"]] += 1
    return d, B


LIKELY_COMP = {"PTS": ("PTS",), "REB": ("REB",), "AST": ("AST",), "3PM": ("3PM",), "STL": ("STL",), "BLK": ("BLK",),
               "PR": ("PTS", "REB"), "PA": ("PTS", "AST"), "RA": ("REB", "AST"), "PRA": ("PTS", "REB", "AST")}


def _likely(g):
    """« Le match le plus probable face aux lignes » (Wilson, 18/11/2026) : chaque vraie ligne DraftKings du
    match (props principales, pas les Reb+Pas deduites) face a ce que le joueur fait dans le match le plus
    probable (celui de la video), avec la frequence sur toutes les simulations pour ne pas lire un seul
    match comme une certitude."""
    import nba_results as NR
    rp = g.get("replay") or {}
    sc = next((s for s in rp.get("scenarios") or [] if s.get("typical")), None)
    props = [p for p in g.get("props") or [] if p.get("stat") in LIKELY_COMP and p.get("line") is not None]
    if not sc or not props:
        return ""
    d, B = _replay_box(sc["path"])
    if not d:
        return ""
    idx = {str(p["id"]): j for j, p in enumerate(d["players"])}
    h, a = g["home"], g["away"]
    fin, q = sc["final"], sc.get("quarters") or []
    win = h if fin[0] > fin[1] else a
    by = {}
    for p in props:
        by.setdefault(str(p["id"]), []).append(p)
    rows, seen, n, n_over, agree, n_freq, nrow = "", [], 0, 0, 0, 0, 0
    for side, team in (("away", a), ("home", h)):
        pids = sorted((pid for pid, ps in by.items() if ps[0].get("side") == side),
                      key=lambda pid: -(B["MIN"][idx[pid]] if pid in idx else -1))
        for pid in pids:
            j = idx.get(pid)
            mins = B["MIN"][j] if j is not None else 0
            first = True
            for p in sorted(by[pid], key=lambda p: NR.ORDER.index(p["stat"]) if p["stat"] in NR.ORDER else 99):
                stat, line = p["stat"], float(p["line"])
                if stat not in seen: seen.append(stat)
                who = (f'<b>{_e(p["name"])}</b> <span class="eb-dim">{_e(team.get("abbr"))} · {round(mins)} min</span>')
                ps = p.get("p_sim")
                ag, dlt, v = "a", 0, 0
                if j is None or mins <= 0:
                    val, res = "—", '<span class="eb-dim">absent du match simulé</span>'
                else:
                    v = int(sum(B[c][j] for c in LIKELY_COMP[stat]))
                    dlt = v - line
                    n += 1; n_over += dlt > 0
                    if ps is not None:
                        n_freq += 1; agree += (dlt > 0) == (ps >= 0.5)
                        ag = "a" if (dlt > 0) == (ps >= 0.5) else "d"
                    val = f'<b>{v}</b>'
                    res = (f'<span class="nr-ok">Plus</span> <span class="eb-dim">(+{NR._fr(dlt, 1)})</span>' if dlt > 0 else
                           f'<span class="nr-ko">Moins</span> <span class="eb-dim">({NR._fr(dlt, 1)})</span>')
                ov, un = p.get("over"), p.get("under")
                odds = f'{int(ov):+d} / {int(un):+d}' if isinstance(ov, (int, float)) and isinstance(un, (int, float)) else ""
                freq = f'{round(100 * ps)} % plus' if ps is not None else ""
                mkt = f'{round(100 * p["p_mkt"])} %' if p.get("p_mkt") is not None else ""
                rk = "x" if val == "—" else ("o" if dlt > 0 else "u")
                rows += (f'<tr data-s="{stat}" data-r="{rk}" data-a="{ag}"><td class="{"" if first else "nr-rep"}" data-o="{nrow}">{who}</td>'
                         f'<td data-o="{NR.ORDER.index(stat) if stat in NR.ORDER else 99}">{_e(NR.LABEL.get(stat, stat))}</td>'
                         f'<td class="n num" data-o="{line}">{line:g}</td><td class="n num" data-o="{-999 if val == "—" else v}">{val}</td>'
                         f'<td data-o="{-999 if val == "—" else dlt}">{res}</td>'
                         f'<td class="n eb-dim nr-x" data-o="{_dec(ov) if isinstance(ov, (int, float)) else 0}">{odds}</td>'
                         f'<td class="n" data-o="{ps if ps is not None else -1}">{freq}</td>'
                         f'<td class="n eb-dim nr-x" data-o="{p.get("p_mkt") if p.get("p_mkt") is not None else -1}">{mkt}</td></tr>')
                nrow += 1
                first = False
    if not rows:
        return ""
    chips = ('<div class="nr-f" data-k="s"><button class="on" onclick="nlF(this,\'s\',\'\')">Toutes les stats</button>'
             + "".join(f'<button onclick="nlF(this,\'s\',\'{s}\')">{_e(NR.LABEL.get(s, s))}</button>'
                       for s in NR.ORDER if s in seen) + '</div>'
             '<div class="nr-f" data-k="r"><button class="on" onclick="nlF(this,\'r\',\'\')">Tous les résultats</button>'
             '<button onclick="nlF(this,\'r\',\'o\')">✅ Plus</button><button onclick="nlF(this,\'r\',\'u\')">❌ Moins</button>'
             '<button onclick="nlF(this,\'a\',\'a\')">Simu d’accord</button>'
             '<button onclick="nlF(this,\'a\',\'d\')">Simu en désaccord</button></div>')
    qt =(" <span class=\"eb-dim\">(" + " · ".join(f"{x[1]}-{x[0]}" for x in q) + ")</span>") if q else ""
    nsim = f'{rp.get("n") or 0:,}'.replace(",", " ")
    return (NL_ASSETS + '<div class="eb-card nr-likely"><h3 class="eb-h">🎬 Le match le plus probable face aux lignes '
            f'<small>{n} lignes {_e(g.get("book") or "DraftKings")} · {n_over} passées au-dessus'
            f'{f" ({round(100 * n_over / n)} %)" if n else ""}</small></h3>'
            f'<p class="nr-p">{_e(_nick(a))} <b class="eb-acc">{fin[1]}-{fin[0]}</b> {_e(_nick(h))}{qt} · '
            f'victoire {_e(_nick(win))} dans {_pct(sc.get("p") or 0, 0)} des {nsim} matchs simulés possession par possession</p>'
            f'{chips}<div class="eb-scroll"><table class="eb-tbl nr-props nl-sort"><tr>'
            + "".join(f'<th class="{c}" onclick="nlS(this,{i})" title="Trier">{t}<i></i></th>' for i, (t, c) in enumerate((
                ("Joueur", ""), ("Stat", ""), ("Ligne", "num"), ("Match simulé", "num"), ("Résultat", ""),
                ("Cotes plus / moins", "nr-x"), ("Toutes les simus", ""), ("Marché", "nr-x"))))
            + '</tr>' + rows + '</table></div>'
            '<p class="eb-note">« Match simulé » : la stat du joueur dans le match le plus probable, celui de la vidéo '
            '(même feuille de match que l’écran final). C’est un seul match : un joueur proche de sa ligne peut tomber d’un côté '
            'ou de l’autre. « Toutes les simus » donne la fréquence du « plus » sur l’ensemble des simulations, et « Marché » '
            'la probabilité du bookmaker, marge retirée. Clic sur un titre de colonne pour trier (deuxième clic : sens '
            'inverse). « Simu d’accord » : le match simulé et la majorité des simulations tombent du même côté de la ligne.'
            + (f' Ici, le match simulé va dans le même sens que la majorité des simulations sur {agree} lignes sur {n_freq}.'
               if n_freq else "") + '</p></div>')


NL_ASSETS = """<style>
.nl-sort th{cursor:pointer;user-select:none}.nl-sort th:hover{color:var(--tx)}
.nl-sort th i{font-style:normal;margin-left:3px;color:var(--acc)}
</style><script>
(function(){
  if(window.nlF)return;
  function apply(c){
    var f={s:c.getAttribute('data-fs')||'',r:c.getAttribute('data-fr')||'',a:c.getAttribute('data-fa')||''};
    var t=c.querySelector('.nr-props');
    if(t)t.classList.toggle('flt',!!(f.s||f.r||f.a||t.getAttribute('data-sorted')));
    c.querySelectorAll('tr[data-s]').forEach(function(x){
      var ok=(!f.s||x.getAttribute('data-s')===f.s)&&(!f.r||x.getAttribute('data-r')===f.r)&&(!f.a||x.getAttribute('data-a')===f.a);
      x.style.display=ok?'':'none';});
  }
  window.nlF=function(b,k,v){
    var c=b.closest('.eb-card'),row=b.closest('.nr-f');
    if(k==='a'){c.setAttribute('data-fr','');c.setAttribute('data-fa',v);}
    else if(k==='r'){c.setAttribute('data-fa','');c.setAttribute('data-fr',v);}
    else c.setAttribute('data-fs',v);
    row.querySelectorAll('button').forEach(function(x){x.classList.toggle('on',x===b);});
    apply(c);
  };
  window.nlS=function(th,i){
    var t=th.closest('table'),c=th.closest('.eb-card'),body=t.tBodies[0]||t;
    var dir=th.getAttribute('data-d')==='1'?-1:1;
    t.querySelectorAll('th').forEach(function(h){h.removeAttribute('data-d');var e=h.querySelector('i');if(e)e.textContent='';});
    th.setAttribute('data-d',dir===1?'1':'-1');th.querySelector('i').textContent=dir===1?'▲':'▼';
    var rows=[].slice.call(t.querySelectorAll('tr[data-s]'));
    rows.sort(function(a,b){var x=parseFloat(a.cells[i].getAttribute('data-o')),y=parseFloat(b.cells[i].getAttribute('data-o'));
      return (x-y)*dir||(parseFloat(a.cells[0].getAttribute('data-o'))-parseFloat(b.cells[0].getAttribute('data-o')));});
    rows.forEach(function(r){r.parentNode.appendChild(r);});
    if(i===0&&dir===1)t.removeAttribute('data-sorted');else t.setAttribute('data-sorted','1');
    apply(c);
  };
})();
</script>"""


def _likely_safe(g):
    try:
        return _likely(g)
    except Exception as e:   # la carte ne doit jamais casser la fiche
        print(f"  [!] match le plus probable {g.get('gid')} : {type(e).__name__}: {e}")
        return ""


def _ana_view(sim, games, now, write=False):
    """Basket > Analyse simu (nba_sim_analyse) : les matchs les uns sous les autres comme dans l'onglet Analyse
    (Wilson, 18/11/2026) ; chaque match (cadres facon Analyse sur les matchs simules) est charge depuis
    lazy/simana/<gid>.html quand on arrive dessus en defilant (~2,8 Mo chacun, 60 ko compresses)."""
    try:
        import nba_sim_analyse as SA
        vers = SA.write_all(sim) if write else SA.versions(sim)
    except Exception as e:
        print(f"  [!] analyse simu : {type(e).__name__}: {e}")
        vers = {}
    head = '<div class="eb eb-view" data-view="ana" data-eb="nbasa">'
    if not vers:
        return head + '<div class="eb-card eb-empty">Analyse simulation indisponible pour le moment.</div></div>'
    blocks = ""
    for g in games:
        gid = str(g["gid"])
        if gid not in vers: continue
        blocks += (f'<div class="sa-match"><div class="sa-host" data-src="lazy/simana/{_e(gid)}.html?v={vers[gid]}">'
                   f'<div class="sa-wait"><b>{_e(g["away"].get("name") or "")} @ {_e(g["home"].get("name") or "")}</b>'
                   f' <span>{_when(g.get("date", ""), now)} · chargement…</span></div></div></div>')
    return (head + '<div class="sa-intro">🎬 <b>Analyse simulation</b> — mêmes graphiques que l’onglet Analyse : '
            'chaque barre est le <b>vrai match</b> (vert / rouge selon la ligne) et le <b style="color:#60a5fa">━ trait bleu</b> la '
            '<b>simulation</b> faite avant ce match (le match le plus probable). ✅ / ❌ sous chaque match = la simu avait vu le bon '
            'côté de la ligne ou non. Dernière barre en pointillés violets = ce soir, pas encore joué : la simu seule.</div>'
            f'{blocks}</div>' + SA_CSS + SA_SCRIPT)


SA_CSS = """<style>
.sa-intro{background:#1b1530;border:1px solid #7c3aed;color:#ddd6fe;border-radius:12px;padding:10px 14px;font-size:13px;line-height:1.5;margin-bottom:14px}
.sa-match{background:#0f172a;border-radius:14px;margin-bottom:18px;padding:14px 18px;box-shadow:0 4px 20px rgba(0,0,0,.4)}
.sa-wait{min-height:260px;color:#94a3b8;font-size:13px}.sa-wait b{color:#f1f5f9;font-size:17px;margin-right:8px}
.sa-host .player-analyse{background:#1a1730!important}
.sa-host .player-analyse[data-is-starter="1"]{border-left-color:#a78bfa!important}
@media (max-width:640px){.sa-match{padding:10px 8px}}
</style>"""

SA_SCRIPT = """<script>
(function(){
  if(!window.saShow){
    window.saLoad=function(host){
      if(!host||host.getAttribute('data-st'))return;
      host.setAttribute('data-st','1');
      fetch(host.getAttribute('data-src'),{cache:'no-cache'}).then(function(r){if(!r.ok)throw 0;return r.text();})
        .then(function(h){host.innerHTML=h;})
        .catch(function(){host.removeAttribute('data-st');
          host.innerHTML='<div class="eb-card eb-empty">Chargement impossible. <button class="eb-more" onclick="saRetry(this)">Réessayer</button></div>';});
    };
    window.saRetry=function(b){saLoad(b.closest('.sa-host'));};
    var io='IntersectionObserver' in window?new IntersectionObserver(function(es){
      es.forEach(function(e){if(e.isIntersecting){io.unobserve(e.target);saLoad(e.target);}});},{rootMargin:'900px 0px'}):null;
    window.saShow=function(){
      document.querySelectorAll('[data-eb="nbasa"] .sa-host:not([data-ob])').forEach(function(h){
        h.setAttribute('data-ob','1');if(io)io.observe(h);else saLoad(h);});
    };
  }
  if(window.recalcChart&&!window.recalcChart._sa){
    var rc=window.recalcChart;
    window.recalcChart=function(chart,v){rc(chart,v);if(chart)saVerdict(chart,v);};window.recalcChart._sa=1;
  }
  window.saVerdict=window.saVerdict||function(chart,v){
    chart.querySelectorAll('.sa-pill').forEach(function(p){
      var ok=(+p.getAttribute('data-s')>v)===(+p.getAttribute('data-r')>v);
      p.textContent=ok?'✅ juste':'❌ ratée';p.style.color=ok?'#4ade80':'#f87171';});
    chart.querySelectorAll('.sa-score').forEach(function(e){
      var P=JSON.parse(e.getAttribute('data-p')||'[]'),k=0;
      P.forEach(function(x){if((x[0]>v)===(x[1]>v))k++;});e.querySelector('b').textContent=k;});
  };
  saShow();
})();
</script>"""


KEY_LOWER_BETTER = {"pertes de balle", "fautes"}


def _keys(g):
    """« Clés du match » : ce qui change entre les victoires de chaque equipe dans les simulations
    possession par possession, et le duel statistique moyen (forces et faiblesses face a face)."""
    ky = (g.get("replay") or {}).get("keys")
    if not ky:
        return ""
    h, a = g["home"], g["away"]
    nick = lambda side: _e(_nick(h if side == "home" else a))
    fmt = lambda r, v: (_pct(v, 1) if r["key"] == "3P%" else _n(v))
    sw = "".join(
        f'<li><b>{nick(r["team"])}</b> · {_e(r["stat"])} : <b>{fmt(r, r["if_home"])}</b> quand {nick("home")} gagne, '
        f'<b>{fmt(r, r["if_away"])}</b> quand {nick("away")} gagne</li>' for r in ky.get("swing") or [])
    rows = ""
    for r in ky.get("duel") or []:
        if r["away"] is None:
            rows += f'<tr><td>{_e(r["stat"])} par équipe</td><td class="n" colspan="2">{_n(r["home"])}</td></tr>'
            continue
        lower = r["stat"] in KEY_LOWER_BETTER
        best_a = (r["away"] < r["home"]) if lower else (r["away"] > r["home"])
        cls = lambda win: ' class="n eb-acc"' if win and abs(r["away"] - r["home"]) >= 0.05 * max(r["home"], r["away"], 1) else ' class="n"'
        rows += f'<tr><td>{_e(r["stat"])}</td><td{cls(best_a)}>{_n(r["away"])}</td><td{cls(not best_a)}>{_n(r["home"])}</td></tr>'
    return ('<div class="eb-card"><h3 class="eb-h">Clés du match <small>d’après les 5 000 matchs simulés possession par possession</small></h3>'
            + (f'<div class="eb-meta">Ce qui décide du vainqueur</div><ul class="eb-inj-l">{sw}</ul>' if sw else "")
            + f'<div class="eb-meta eb-ev-t">Forces et faiblesses face à face (moyennes par match, en vert l’avantage net)</div>'
            f'<div class="eb-scroll"><table class="eb-tbl eb-keys"><tr><th></th><th class="n">{nick("away")}</th><th class="n">{nick("home")}</th></tr>{rows}</table></div>'
            '<p class="eb-note">Chaque équipe y joue avec ses vraies forces : zones de tir et réussite de chaque joueur, '
            'défense adverse par zone, rebond, pertes de balle, fautes provoquées et commises, lancers francs. Le score moyen '
            'reste calé sur les cotes (elles prévoient mieux l’écart final que notre modèle seul : 11,2 contre 11,9 points '
            'd’erreur sur 1 065 matchs de 2025-26), mais l’issue de chaque simulation dépend de ces duels.</p></div>')


def _player_script():
    """Lecteur video (nba_replay_player.js) + chargement a la demande du deroule."""
    try:
        with open("nba_replay_player.js", encoding="utf-8") as f:
            js = f.read()
    except OSError:
        return ""
    return "<script>" + js + "</script>" + VIDEO_SCRIPT


VIDEO_SCRIPT = """<script>
window.ebVideo=function(btn,path,name){
  var card=btn.closest('.eb-video'),host=card.querySelector('.eb-video-host');
  if(host.getAttribute('data-path')===path)return;
  var label=btn.getAttribute('data-l')||btn.textContent;btn.setAttribute('data-l',label);
  btn.disabled=true;btn.textContent='Chargement…';
  fetch(path,{cache:'no-cache'}).then(function(r){if(!r.ok)throw new Error('HTTP '+r.status);return r.json();})
    .then(function(d){
      if(host._rp&&host._rp.stop)host._rp.stop();
      try{var L=card.querySelector('.eb-video-lines');if(L)d.lines=JSON.parse(L.textContent);}catch(x){}
      host.setAttribute('data-path',path);host._rp=SPReplay.open(host,d,name);
      card.querySelectorAll('.eb-video-btns .eb-btn').forEach(function(b){b.classList.toggle('on',b===btn);b.disabled=false;b.textContent=b.getAttribute('data-l')||b.textContent;});
      var p=host.querySelector('[data-a=play]');if(p)p.click();})
    .catch(function(e){btn.disabled=false;btn.textContent=label;host.innerHTML='<p class="eb-note">Vidéo indisponible ('+e.message+').</p>';});
};
</script>"""


# ── Infos d'avant-match : blessures, heure de simulation, journal de la veille ──

STATUS_FR = {"out": "absent", "doubtful": "douteux", "questionable": "incertain", "probable": "probable",
             "available": "de retour", "day-to-day": "au jour le jour", "suspension": "suspendu"}


def _hm(iso, tz=None):
    """Heure de Paris d'un horodatage UTC (iso avec fuseau) ou d'une heure de New York (iso naif + TZ_NY)."""
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        if dt.tzinfo is None: dt = dt.replace(tzinfo=tz or timezone.utc)
        return f"{dt.astimezone(TZ_PARIS):%H:%M}"
    except Exception:
        return ""


def _reason(r):
    return _e((r or "").replace("Injury/Illness - ", "").replace("G League - ", "G League : "))


def _delta(a, b, unit, d=1):
    v = a - b
    if abs(v) < (0.5 if unit == "min" else 0.3): return ""
    return f'<b class="{"eb-acc" if v > 0 else "eb-neg"}">{"+" if v > 0 else "−"}{_n(abs(v), d)}</b> {unit}'


def _absences_html(g):
    """« Impact des absences » : pour chaque absent qui compte, les matchs recents de son equipe sans lui."""
    blocks = ""
    for side in ("away", "home"):
        me, opp = g[side], g["home" if side == "away" else "away"]
        for a in (g.get("absences") or {}).get(side) or []:
            lines = []
            for m in a["mates"]:
                parts = [x for x in (_delta(*m["MIN"], "min", 0), _delta(*m["PTS"], "pts"), _delta(*m["REB"], "reb"),
                                     _delta(*m["AST"], "pd")) if x]
                if parts:
                    lines.append(f'{_e(m["name"])} : {", ".join(parts)} <span class="eb-dim">({_n(m["PTS"][0])} pts en '
                                 f'{m["MIN"][0]:.0f} min sans lui, {m["n"]} matchs)</span>')
            al = a.get("allowed")
            if al:
                parts = [x for x in (_delta(*al["PTS"], "pts"), _delta(*al["REB"], "reb"), _delta(*al["AST"], "pd"),
                                     _delta(*al["3PM"], "à 3 pts")) if x]
                if parts:
                    lines.append(f'{_e(me.get("abbr"))} concède {", ".join(parts)} par match sans lui '
                                 f'<span class="eb-dim">({al["n"]} matchs)</span> → bon signe pour les joueurs de {_e(opp.get("abbr"))}'
                                 if any("eb-acc" in x for x in parts) else
                                 f'{_e(me.get("abbr"))} concède {", ".join(parts)} par match sans lui <span class="eb-dim">({al["n"]} matchs)</span>')
            if not lines: continue
            blocks += (f'<div><div class="eb-meta">{_e(me.get("abbr"))} sans <b>{_e(a["name"])}</b>'
                       f'</div><ul class="eb-inj-l">'
                       + "".join(f"<li>{x}</li>" for x in lines) + "</ul></div>")
    if not blocks: return ""
    return ('<div class="eb-abs"><div class="eb-meta eb-ev-t">Impact des absences — matchs récents de l’équipe '
            'sans le joueur (5 au moins), comparés aux matchs avec lui ; les minutes en plus ou en moins sont intégrées à la simulation</div>'
            f'<div class="eb-abs-g">{blocks}</div></div>')


def _infos(g):
    inj = g.get("injuries")
    if not inj: return ""
    src = (f'rapport officiel NBA de {_hm(g["report_at"], TZ_NY)}' if g.get("report_at")
           and "officiel" in (inj["home"]["src"], inj["away"]["src"]) else "ESPN")
    head = (f'simulé à {_hm(g["sim_at"])} · blessures : {src}' if g.get("sim_at") else f"blessures : {src}")
    cols = ""
    for side in ("away", "home"):
        t, d = inj[side], g[side]
        # absents de l'effectif simule + joueurs du rapport hors effectif ESPN (two-way...)
        allout = (t.get("out") or []) + [x for x in t.get("extra") or [] if x["status"] in ("out", "doubtful")]
        outs = [o for o in allout if "G League" not in (o.get("reason") or "")]
        gl = len(allout) - len(outs)
        lines = []
        if outs:
            lines.append("<b>Absents</b> : " + ", ".join(
                f'{_e(o["name"])}' + (f' <span class="eb-dim">({_reason(o.get("reason"))})</span>' if o.get("reason") else "")
                for o in outs))
        for p in t.get("doubt") or []:
            lines.append(f'<b>{_e(p["name"])}</b> : {STATUS_FR.get(p["status"], _e(p["status"]))}, '
                         f'joue dans {_pct(p["p_play"], 0)} des simulations'
                         + (f' <span class="eb-dim">({_reason(p.get("reason"))})</span>' if p.get("reason") else ""))
        if gl: lines.append(f'<span class="eb-dim">{gl} joueur{"s" if gl > 1 else ""} en G League</span>')
        body = "".join(f"<li>{x}</li>" for x in lines) or '<li class="eb-dim">Aucun absent déclaré.</li>'
        cols += (f'<div><div class="eb-meta">{_e(d.get("abbr"))} · {"rapport officiel" if t["src"] == "officiel" else "ESPN (rapport officiel pas encore rempli)"}</div>'
                 f'<ul class="eb-inj-l">{body}</ul></div>')
    ev = "".join(f'<li><span class="eb-dim">{_hm(e["at"])}</span> {_e(e["txt"])}</li>' for e in reversed(g.get("events") or []))
    ev_html = (f'<div class="eb-meta eb-ev-t">Journal de la veille (chaque ligne a relancé la simulation)</div><ul class="eb-ev">{ev}</ul>'
               if ev else "")
    return (f'<div class="eb-card"><h3 class="eb-h">Infos d’avant-match <small>{head}</small></h3>'
            f'<div class="eb-inj">{cols}</div>{_absences_html(g)}{ev_html}</div>')


# ── Historique : bilan de chaque soiree (nba_sim_bilan) ──────────────────────

MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
        "novembre", "décembre"]
JOURS_L = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
RES_TAG = {"win": ("acc", "Gagné"), "loss": ("neg", "Perdu"), "push": ("", "Nul"), "void": ("", "Remboursé")}


def _sgn(x, d=1):
    return f"{x:+.{d}f}".replace(".", ",").replace("-", "−")


def _u(x):
    return _sgn(x) + " €"


def _record(s):
    return f'{s["w"]}-{s["l"]}' + (f'-{s["p"]}' if s["p"] else "")


def _night_item(rep):
    n, s = rep["night"], rep["sum"]
    d = datetime.strptime(n, "%Y-%m-%d")
    # 27/11/2026 (Wilson : « applique le foot à la NBA ») : unités en vert / rouge et pastilles comme le bilan foot
    title = (f'{_record(s)} · <b class="{"eb-acc" if s["units"] >= 0 else "eb-neg"}">{_u(s["units"])}</b>' if s["n"]
             else f'{rep["total"]} match{"s" if rep["total"] > 1 else ""}')
    chips = f'<span class="eb-chip"><em>Matchs</em>{rep["done"]}/{rep["total"]}</span>'
    if s["with_us"] is not None:
        chips += f'<span class="eb-chip"><em>Cotes dans notre sens</em>{100 * s["with_us"]:.0f} %</span>'
    return (f'<button class="eb-item" data-id="bilan-{n}" onclick="ebPick(\'nbahist\',\'bilan-{n}\')">'
            f'<div class="eb-item-top"><span>Bilan</span><span>{JOURS[d.weekday()]} {d:%d/%m}</span></div>'
            f'<div class="eb-item-t">{title}</div><div class="eb-chips">{chips}</div></button>')


def _stat(label, value, sub="", cls=""):
    return (f'<div class="eb-stat"><span class="eb-kpi-l">{label}</span><span class="eb-stat-v {cls}">{value}</span>'
            + (f'<span class="eb-kpi-s">{sub}</span>' if sub else "") + '</div>')


def _night_facts(rep):
    """« Ce qui s'est passe » : resultats, cotes, causes des pertes, matchs, minutes."""
    s, items = rep["sum"], []
    if s["n"]:
        by = s["by"]
        parts = [f'{UNIT.get(k, k)} {by[k][0]}-{by[k][1]}' for k in PICK_STATS if k in by]
        ou = [f'{lab} {by[k][0]}-{by[k][1]}' for k, lab in (("over", "overs"), ("under", "unders")) if k in by]
        items.append(f'<b>{s["w"]} gagnés, {s["l"]} perdus</b>' + (f', {s["p"]} nul{"s" if s["p"] > 1 else ""}' if s["p"] else "")
                     + f' : <b>{_u(s["units"])}</b> à la première cote proposée (1 € par pick). '
                     f'Par stat : {", ".join(parts)} · {", ".join(ou)}.')
    if s["void"]:
        items.append(f'{s["void"]} pick{"s" if s["void"] > 1 else ""} remboursé{"s" if s["void"] > 1 else ""} : joueur absent.')
    if s["pending"]:
        items.append(f'{s["pending"]} pick{"s" if s["pending"] > 1 else ""} en attente (match pas terminé ou base pas encore à jour).')
    if s["with_us"] is not None:
        items.append(f'Cotes : le marché est allé dans notre sens sur <b>{100 * s["with_us"]:.0f} %</b> des {s["n_moved"]} cotes '
                     "qui ont bougé avant le match (74-80 % au backtest ; c'est l'indicateur le plus fiable à court terme).")
    if s["l"]:
        c = s["causes"]
        parts = [(c["minutes"], "temps de jeu mal prévu"), (c["near"], "perdus d'une seule unité"), (c["rate"], "rendement")]
        items.append("Picks perdus : " + ", ".join(f"<b>{k}</b> {t}" for k, t in parts if k) + ".")
    g = [r for r in rep["games"] if r.get("final")]
    if g:
        ok = sum(r["winner_ok"] for r in g)
        gv = [r for r in g if r.get("vegas_ok") is not None]
        gt = [r for r in g if r.get("err_total_vegas") is not None]
        items.append(f'Vainqueur trouvé dans <b>{ok} match{"s" if ok > 1 else ""} sur {len(g)}</b>'
                     + (f' (favori Vegas : {sum(r["vegas_ok"] for r in gv)} sur {len(gv)})' if gv else "") + ". "
                     f'Erreur moyenne sur le total de points : {_n(sum(abs(r["err_total"]) for r in g) / len(g))} pts'
                     + (f' (Vegas : {_n(sum(abs(r["err_total_vegas"]) for r in gt) / len(gt))} pts)' if gt else "") + ".")
    m = rep["min"]
    if m["mae"] is not None:
        top = ", ".join(f'{_e(x["name"])} ({_e(x["team"])}) {x["proj"]:.0f} → {x["act"]:.0f} min'
                        + (" (absent)" if x["dnp"] else "") for x in m["misses"][:4])
        items.append(f'Minutes : erreur moyenne de {_n(m["mae"])} min par joueur ({m["n"]} joueurs)'
                     + (f". Plus gros écarts (prévu → joué) : {top}." if top else "."))
    return '<ul class="eb-why-l">' + "".join(f"<li>{t}</li>" for t in items) + "</ul>"


def _night_picks(rep):
    rows = ""
    for n, p in enumerate(rep["picks"]):
        over = p["side"] == "o"
        cls, lab = RES_TAG.get(p.get("result"), ("", "En attente"))
        price, last = _dec(p["first_price"]), _dec(p.get("last_price"))
        pm, am = p["proj_min"], p["act_min"]
        mins = f'{pm:.0f} → {am:.0f}' if pm and am is not None else (f'{pm:.0f} → –' if pm else "–")
        act = p.get("actual")
        rk = {"win": 3, "push": 2, "void": 1, "loss": 0}.get(p.get("result"), -1)
        rows += (f'<tr class="eb-prop" data-i="{n}"><td data-v="{_e(p["name"])}">{_e(p["name"])} '
                 f'<span class="eb-dim">{_e(p["team"])}</span></td>'
                 f'<td data-v="{_e(p["stat"])}"><b>{"Over" if over else "Under"} {p["line"]:g}</b> {_e(UNIT.get(p["stat"], p["stat"]))}</td>'
                 f'<td class="n" data-v="{price:.3f}"><b>{price:.2f}</b>'
                 + (f'<span class="eb-dim"> → {last:.2f}</span>' if last and abs(last - price) >= 0.02 else "") + "</td>"
                 f'<td class="n" data-v="{act if act is not None else -1}">{act if act is not None else "–"}</td>'
                 f'<td class="n" data-v="{(am or 0) - (pm or 0):.1f}">{mins}</td>'
                 f'<td data-v="{rk}"><span class="eb-tag {cls}">{lab}</span></td>'
                 f'<td class="eb-cause">{_e(p["cause_txt"])}</td></tr>')
    if not rows:
        return '<div class="eb-empty">Aucun pick proposé pour cette soirée.</div>'
    head = "".join(f'<th class="eb-sort" onclick="ebSort(this)" title="Trier">{h}</th>'
                   for h in ("Joueur", "Pari", "Cote prise", "Réel", "Minutes", "Résultat")) + "<th>Explication</th>"
    return f'<div class="eb-scroll"><table class="eb-tbl eb-cards" data-all="1"><tr>{head}</tr>{rows}</table></div>'


def _night_games(rep):
    rows = ""
    for r in rep["games"]:
        s, f, v = r["sim"], r.get("final"), r.get("vegas") or {}
        fav = r["home"] if s["p_home"] >= 0.5 else r["away"]
        vg = ""
        if v.get("spread") is not None:
            vg = f'{_e(r["home"] if v["spread"] <= 0 else r["away"])} −{abs(v["spread"]):g}'
            if v.get("total"): vg += f' · O/U {v["total"]:g}'
        final = f'<b>{f["away"]}-{f["home"]}</b>' if f else "–"
        res = (f'<span class="eb-tag {"acc" if r["winner_ok"] else "neg"}">{"trouvé" if r["winner_ok"] else "raté"}</span>'
               if f else '<span class="eb-tag">à venir</span>')
        rows += (f'<tr><td><b>{_e(r["away"])} @ {_e(r["home"])}</b></td>'
                 f'<td class="n">{s["away"]:.0f}-{s["home"]:.0f} <span class="eb-dim">({_e(fav)} '
                 f'{_pct(max(s["p_home"], 1 - s["p_home"]), 0)})</span></td>'
                 f'<td class="n">{vg or "–"}</td><td class="n">{final}</td><td>{res}</td></tr>')
    return ('<div class="eb-scroll"><table class="eb-tbl eb-cards"><tr><th>Match</th><th>Simulateur</th><th>Vegas</th>'
            f'<th>Final</th><th>Vainqueur</th></tr>{rows}</table></div>')


def _night_detail(rep, cum, insights):
    n, s = rep["night"], rep["sum"]
    d = datetime.strptime(n, "%Y-%m-%d")
    many = rep["total"] > 1
    state = (f'{rep["done"]}/{rep["total"]} matchs terminés' if rep["done"] < rep["total"]
             else f'{rep["total"]} match{"s" if many else ""} terminé{"s" if many else ""}')
    stats = ""
    if s["n"]:
        stats += _stat("Picks", _record(s), f'{s["n"]} réglés' + (f' · {s["void"]} remb.' if s["void"] else ""))
        stats += _stat("Résultat", _u(s["units"]), f'ROI {_sgn(100 * s["roi"])} %', "eb-acc" if s["units"] >= 0 else "eb-neg")
    if s["with_us"] is not None:
        stats += _stat("Cotes dans notre sens", f'{100 * s["with_us"]:.0f} %',
                       f'{s["n_moved"]} cotes ont bougé · backtest 74-80 %', "eb-acc" if s["with_us"] >= 0.6 else "eb-neg")
    if s["clv"] is not None:
        stats += _stat("CLV", f'{_sgn(100 * s["clv"])} %', "cote prise vs clôture sans marge",
                       "eb-acc" if s["clv"] >= 0 else "eb-neg")
    c = cum["sum"]
    cum_txt = ""
    if c["n"]:
        cum_txt = (f'Depuis le début ({cum["nights"]} soirée{"s" if cum["nights"] > 1 else ""}) : <b>{_record(c)}</b> · '
                   f'<b class="{"eb-acc" if c["units"] >= 0 else "eb-neg"}">{_u(c["units"])}</b> · ROI {_sgn(100 * c["roi"])} %')
    return (f'<section class="eb-detail" data-id="bilan-{n}">'
            f'<div class="eb-card"><div class="eb-meta">Bilan · soirée NBA du {JOURS_L[d.weekday()]} {d.day} '
            f'{MOIS[d.month - 1]} · {state}</div>'
            "<h3 class=\"eb-h eb-bil-t\">Ce que le simulateur avait prévu, ce qui s'est passé</h3>"
            + (f'<div class="eb-stats">{stats}</div>' if stats else "") + "</div>"
            f"<div class=\"eb-card\"><h3 class=\"eb-h\">Ce qui s'est passé</h3>{_night_facts(rep)}</div>"
            '<div class="eb-card"><h3 class="eb-h">Picks de la soirée <small>cote prise → dernière cote avant le match · '
            f'minutes prévues → jouées</small></h3>{_night_picks(rep)}</div>'
            f'<div class="eb-card"><h3 class="eb-h">Matchs</h3>{_night_games(rep)}</div>'
            + _night_watch(rep) +
            "<div class=\"eb-card\"><h3 class=\"eb-h\">Comment l'améliorer</h3>"
            '<ul class="eb-why-l">' + "".join(f"<li>{t}</li>" for t in insights) + "</ul>"
            + (f'<p class="eb-note">{cum_txt}</p>' if cum_txt else "") + "</div></section>")


def _night_watch(rep):
    """Journal de la veille : ce qui a change avant chaque match (statuts, lignes) et les joueurs
    encore incertains a la derniere simulation — pour juger le lendemain si l'info a pese."""
    blocks = ""
    for r in rep["games"]:
        ev = "".join(f'<li><span class="eb-dim">{_hm(e["at"])}</span> {_e(e["txt"])}</li>' for e in r["events"])
        dbt = [x for x in r["doubt"] if x[2] in ("questionable", "day-to-day")]
        if dbt:
            ev += ("<li>Incertains à la dernière simulation : " + ", ".join(
                f'{_e(x[0])} ({_e(x[1])}, joue dans {_pct(x[3], 0)} des simulations)' for x in dbt) + "</li>")
        if ev:
            blocks += f'<div class="eb-meta eb-ev-t">{_e(r["away"])} @ {_e(r["home"])}</div><ul class="eb-ev">{ev}</ul>'
    if not blocks:
        return ""
    return ('<div class="eb-card"><h3 class="eb-h">Journal de la veille <small>informations reçues avant les matchs, '
            f'chacune a relancé la simulation</small></h3>{blocks}</div>')


def _history(max_nights=10):
    """(items de la liste, fiches, nombre, bandeau « bilan d'hier ») des dernieres soirees dont au moins
    un match est termine."""
    try:
        import nba_sim_bilan as B
        hist, picks = B.load_history(), B.load_picks()
        cum = B.cumulative(hist, picks)
        reps = [B.night_report(n, hist, picks) for n, (t, d) in B.nights(hist).items() if d][:max_nights]
        if not reps and hist["games"]:   # rien de termine : on annonce le premier bilan
            first = datetime.strptime(min(h["night"] for h in hist["games"].values()), "%Y-%m-%d")
            return (f'<div class="eb-card eb-meta">Premier bilan (soirée du {first:%d/%m}) ici dès la fin des matchs : '
                    "picks, ce qui s'est passé et comment améliorer le simulateur.</div>", "", 0, "")
        banner = ""
        if reps:
            r, s_ = reps[0], reps[0]["sum"]
            d = datetime.strptime(r["night"], "%Y-%m-%d")
            res = (f'{_record(s_)} · <b class="{"eb-acc" if s_["units"] >= 0 else "eb-neg"}">{_u(s_["units"])}</b>'
                   if s_["n"] else f'{r["done"]}/{r["total"]} matchs')
            banner = (f'<button class="eb-banner" onclick="ebHist(\'bilan-{r["night"]}\')">'
                      f'<span class="eb-meta">Bilan · soirée du {JOURS[d.weekday()].lower()} {d:%d/%m}</span>'
                      f'<span class="eb-banner-t">{res}</span><span class="eb-banner-a">Voir le bilan →</span></button>')
        return ("".join(_night_item(r) for r in reps),
                "".join(_night_detail(r, cum, B.insights(r, cum)) for r in reps), len(reps), banner)
    except Exception as e:
        print(f"  [!] historique NBA : {type(e).__name__}: {e}")
        return "", "", 0, ""


def _picks_calendar():
    """Calendrier des picks envoyes, soiree par soiree (Wilson, 01/12/2026 : « le bilan du jour, de la veille »)."""
    try:
        import calendar_view as CV
        return CV.card(CV.picks_daily("nba"), "u", "Picks du soir, jour par jour",
                       "les picks envoyés (onglet Picks, Telegram) · 1 € par pick à la cote prise",
                       "Date de la soirée américaine (les matchs finissent dans la nuit, heure de Paris).", src="picks-nba")
    except Exception as e:
        print(f"  [!] calendrier picks NBA : {type(e).__name__}: {e}")
        return ""


def _picks_view(games, picks):
    """Vue « Picks » : toutes les selections du simulateur, par match, avec leur argumentaire."""
    from nba_bankroll import discipline, load as bk_load
    now = datetime.now(TZ_PARIS)
    blocks = ""
    for g in games:
        items = [p for p in g.get("props") or [] if p.get("pick")]
        if not items: continue
        blocks += (f'<div class="eb-card"><div class="eb-meta">NBA · {_when(g.get("date", ""), now)}</div>'
                   f'<h3 class="eb-h">{_e(_nick(g["away"]))} @ {_e(_nick(g["home"]))} <small>{len(items)} sélection'
                   f'{"s" if len(items) > 1 else ""} · cliquer une ligne pour l’argumentaire</small></h3>'
                   f'<div class="eb-scroll"><table class="eb-tbl eb-cards" data-all="1"><tr>{_pick_head()}</tr>{_pick_rows(items, g)}</table></div></div>')
    mode, clv, n = discipline(bk_load())
    state = (f'Suivi réel : <b>{n}</b> sélections réglées, CLV <b class="{"eb-acc" if clv >= 0 else "eb-neg"}">'
             f'{100 * clv:+.1f} %</b>'.replace(".", ",").replace("-", "−")
             + (" — en dessous de zéro, les cotes obtenues ne battent pas la clôture : pas d’avantage démontré." if clv < 0 else "."))
    head = (f'<div class="eb-card"><h3 class="eb-h">Pistes du simulateur <small>analyse, pas des picks</small></h3>'
            f'<p class="eb-note">{PICK_NOTE}</p><p class="eb-note">{state} {_track(picks)}</p></div>')
    import ev_site, site_today
    import nba_props_edge, props_edge_track
    return (site_today.picks_table("nba") + nba_props_edge.section_html() + props_edge_track.bilan_html()
            + ev_site.build_ev_card("nba") + head
            + (blocks or '<div class="eb-card eb-empty">Aucune sélection pour l’instant : props pas encore publiées ou pas d’écart assez net.</div>'))


def build_nba_sim_section(sim=None, write_ana=False):
    sim = sim if sim is not None else load_sim()
    games = sorted((sim or {}).get("games") or [], key=lambda g: g.get("date", ""))
    h_items, h_details, n_nights, banner = _history()
    now = datetime.now(TZ_PARIS)
    picks = load_picks()
    # Vue Simulation : matchs a venir + fiche
    if games:
        ids = [_e(g["gid"]) for g in games]
        items = "".join(_item(g, gid, now, i == 0) for i, (g, gid) in enumerate(zip(games, ids)))
        details = "".join(
            f'<section class="eb-detail{" on" if i == 0 else ""}" data-id="{gid}">'
            f'{_header(g, now)}{_livecard(g)}{V.nba(g)}{_selection(g, picks)}{_kpis(g)}{_video(g, gid, keys=False)}{_likely_safe(g)}'
            # verdict en tete, cartes detaillees repliees (site_verdict, 05/11/2026)
            + V.fold(f'{_combos_card(g)}{_infos(g)}{_infobar(g)}{_keys(g) if g.get("replay") else ""}{_hist(g)}{_tabs(g, gid)}',
                     "combinés, absences, contexte, clés du match, distribution, joueurs") + '</section>'
            for i, (g, gid) in enumerate(zip(games, ids)))
        sim_view = ('<div class="eb eb-view on" data-view="sim" data-eb="nba"><div class="eb-layout">'
                    f'<aside class="eb-side">{banner}<div class="eb-label">Matchs NBA à venir · {len(games)}</div>'
                    f'<div class="eb-list">{items}</div></aside><div class="eb-main">{details}</div></div></div>')
    else:
        sim_view = ('<div class="eb eb-view on" data-view="sim" data-eb="nba"><div class="eb-card eb-empty">Aucun match NBA à '
                    'venir dans les 36 h.' + (f' <button class="eb-more" onclick="spNav(\'basket\',\'nbahist2\')">Voir l’historique</button>'
                                               if n_nights else "") + '</div></div>')
    # Vue Historique : bilan de chaque soiree
    if n_nights:
        h_items = h_items.replace('class="eb-item"', 'class="eb-item on"', 1)
        h_details = h_details.replace('class="eb-detail"', 'class="eb-detail on"', 1)
        hist_view = ('<div class="eb eb-view" data-view="hist" data-eb="nbahist">' + _picks_calendar() + '<div class="eb-layout">'
                     f'<aside class="eb-side"><div class="eb-label">Bilan des soirées · {n_nights}</div><div class="eb-list">{h_items}</div></aside>'
                     f'<div class="eb-main">{h_details}</div></div></div>')
    else:
        hist_view = (f'<div class="eb eb-view" data-view="hist" data-eb="nbahist">{h_items or ""}'
                     '<div class="eb-card eb-empty">Premier bilan après les matchs.</div></div>')
    picks_view = f'<div class="eb eb-view" data-view="picks" data-eb="nbapick">{_picks_view(games, picks)}</div>'
    try:   # Basket > Resultats : matchs termines depuis moins de 24 h (nba_results, 18/11/2026)
        import nba_results
        res_view = f'<div class="eb eb-view" data-view="res" data-eb="nbares">{nba_results.view()}</div>'
        res_v = nba_results.stamp()
    except Exception as e:
        print(f"  [!] resultats NBA : {type(e).__name__}: {e}")
        res_view, res_v = '<div class="eb eb-view" data-view="res" data-eb="nbares"><div class="eb-card eb-empty">Résultats indisponibles.</div></div>', ""
    try:   # graphique joueur (nba_chart) : un seul bloc style + script dans la section
        import nba_chart
        picks_view = nba_chart.dedupe(picks_view)
    except Exception:
        pass
    return (f'<!--nba-sim:{_e((sim or {}).get("generated_at", ""))}{"|" + _e(res_v) if res_v else ""}|{SECTION_REV}-->'
            f'<!--eb:start-->{sim_view}{_ana_view(sim, games, now, write_ana)}{picks_view}{res_view}{hist_view}'
            + EB_SCRIPT + PROPS_SCRIPT + ASK_SCRIPT + SIDE_SCRIPT + site_live.LIVE_SCRIPT + _player_script() + V.CSS + V.SCRIPT + '<!--eb:end-->')


SIDE_SCRIPT = """<script>
(function(){
  if(window.ebHist)return;
  window.ebHist=function(id){
    if(window.spNav)spNav('basket','nbahist2');
    if(window.ebPick)ebPick('nbahist',id);
  };
})();
</script>"""


def build_nba_sim_page():
    """(bloc pour index.html, contenu de nba_sim.html). Le bloc embarque la section du moment (secours)
    et un chargeur qui la remplace par nba_sim.html des qu'une version plus recente est publiee par
    la veille (nba_live.py) ; la page se remet a jour quand on revient sur l'onglet."""
    sec = build_nba_sim_section()
    v = sec[len("<!--nba-sim:"):sec.index("-->")] if sec.startswith("<!--nba-sim:") else ""
    return f'<div id="eb-nba-wrap" data-v="{v}">{sec}</div>' + LOADER_SCRIPT, sec


def write_fragment(sec=None):
    # construire AVANT d'ouvrir le fichier, puis remplacer d'un coup : une erreur de construction laisse la page
    # precedente en place (17/11/2026 : foot_sim.html publie VIDE ~14 h apres un KeyError sur un petit club)
    sec = sec if sec is not None else build_nba_sim_section(write_ana=True)
    if not sec: raise ValueError("fragment vide : page precedente conservee")
    tmp = FRAGMENT + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(sec)
    os.replace(tmp, FRAGMENT)


LOADER_SCRIPT = """<script>
(function(){
  var wrap=document.getElementById('eb-nba-wrap');if(!wrap||window.ebNbaLive)return;
  var last=0;
  function run(el){el.querySelectorAll('script').forEach(function(s){var n=document.createElement('script');
    Array.prototype.forEach.call(s.attributes,function(a){n.setAttribute(a.name,a.value);});
    n.textContent=s.textContent;s.parentNode.replaceChild(n,s);});}
  window.ebNbaLive=function(){
    last=Date.now();
    fetch('""" + FRAGMENT + """?t='+Date.now(),{cache:'no-store'}).then(function(r){if(!r.ok)throw 0;return r.text();})
      .then(function(h){
        var m=/^<!--nba-sim:([^>]*)-->/.exec(h);if(!m||m[1]<=(wrap.getAttribute('data-v')||''))return;
        var on=wrap.querySelector('.eb-item.on'),id=on&&on.getAttribute('data-id');
        wrap.innerHTML=h;wrap.setAttribute('data-v',m[1]);run(wrap);if(window.spReapply)spReapply();
        if(id&&wrap.querySelector('.eb-item[data-id="'+id+'"]')&&window.ebPick)ebPick('nba',id);
      }).catch(function(){});
  };
  ebNbaLive();
  document.addEventListener('visibilitychange',function(){
    if(document.visibilityState==='visible'&&Date.now()-last>120000)ebNbaLive();});
})();
</script>"""


# « Analyse approfondie » d'un match : ouvre le chat et envoie la demande avec le match en contexte (chat_bot.py
# joint alors le dossier complet du match et peut lancer des simulations de scenario)
ASK_SCRIPT = """<script>
/* Tri des tableaux de joueurs (clic sur une colonne) : a l'interieur de chaque groupe (equipe, titulaires / banc),
   du plus grand au plus petit puis inverse au 2e clic. */
window.ebSortPl=function(th){
  var t=th.closest('table'),idx=[].indexOf.call(th.parentNode.children,th);
  var cur=th.getAttribute('data-dir'),dir=cur==='desc'?'asc':cur==='asc'?'desc':(idx===0?'asc':'desc');
  th.parentNode.querySelectorAll('th').forEach(function(h){h.removeAttribute('data-dir');});th.setAttribute('data-dir',dir);
  var k=dir==='asc'?1:-1,val=function(r){var c=r.children[idx],v=c?c.getAttribute('data-v'):'',f=parseFloat(v);return isNaN(f)?(v||''):f;};
  var rows=[].slice.call(t.rows).slice(1),groups=[],g=null;
  rows.forEach(function(r){if(r.classList.contains('sec')){g={sec:r,rows:[]};groups.push(g);}else{if(!g){g={sec:null,rows:[]};groups.push(g);}g.rows.push(r);}});
  var body=t.tBodies[0]||t;
  groups.forEach(function(G){G.rows.sort(function(a,b){var x=val(a),y=val(b);
    var c=(typeof x==='number'&&typeof y==='number')?x-y:String(x).localeCompare(String(y),'fr');return c*k;});
    if(G.sec)body.appendChild(G.sec);G.rows.forEach(function(r){body.appendChild(r);});});
};
/* « Analyse live » seulement pendant le match : etat ESPN (site_live, pastilles) s'il est connu, sinon fenetre
   depuis le coup d'envoi (foot 2 h 15, NBA 3 h). 05/11/2026 : Rennes restait « live » apres la fin. */
window.ebIsLive=function(b){
  if(!b)return false;var k=b.getAttribute('data-live-key')||'',s=window.spLiveState&&window.spLiveState[k];
  if(s)return s==='in';
  var t=Date.parse(b.getAttribute('data-ko')||''),n=Date.now(),d=k.indexOf('soccer')===0?135:180;
  return !isNaN(t)&&n>=t&&n<t+d*60e3;};
window.ebAnalyse=function(sport,id,label,btn){
  if(!window.spChat){alert('Chat indisponible sur cette page');return;}
  spChat.toggle(true);
  var u=window._fbUser;if(!u||!window._fb||!window._fb.chatSend)return;
  var live=window.ebIsLive(btn);
  window._fb.chatSend(u.uid,{role:'user',text:(live?'📡 Analyse live : ':'🔎 Analyse approfondie : ')+label,status:'pending',
    ctx:(live?'live:':'match:')+sport+':'+id});
};
if(!window.ebLiveTimer){var ebRelabel=window.ebRelabel=function(){document.querySelectorAll('.eb-ask[data-ko]').forEach(function(b){
  var l=window.ebIsLive(b),t=l?'📡 Analyse live avec Claude':'💬 Analyse approfondie avec Claude';
  if(b.textContent!==t){b.textContent=t;b.classList.toggle('eb-live',l);}});};
  window.ebLiveTimer=setInterval(ebRelabel,30000);ebRelabel();
  new MutationObserver(function(){clearTimeout(window.ebLiveT);window.ebLiveT=setTimeout(ebRelabel,200);}).observe(document.body,{childList:true,subtree:true});}
</script>"""
PROPS_SCRIPT = """<script>
(function(){
  if(window.ebProps)return;
  // Visibilite : filtre de stat (data-stat) + limite de lignes tant que « Voir les N props » n'a pas ete clique
  function apply(t){
    var stat=t.getAttribute('data-stat')||'ALL',all=t.getAttribute('data-all')==='1',shown=0;
    t.querySelectorAll('tr.eb-prop').forEach(function(r){
      var ok=stat==='ALL'||r.getAttribute('data-stat')===stat;
      var vis=ok&&(all||stat!=='ALL'||shown<""" + str(PROPS_SHOWN) + """);
      r.classList.toggle('eb-off',!vis);if(vis)shown++;
    });
  }
  window.ebProps=function(id,stat,btn){
    var t=document.getElementById('eb-props-'+id);if(!t)return;
    btn.parentNode.querySelectorAll('button').forEach(function(b){b.classList.toggle('on',b===btn);});
    t.setAttribute('data-stat',stat);apply(t);
  };
  window.ebPropsMore=function(id,btn){
    var t=document.getElementById('eb-props-'+id);if(!t)return;
    t.setAttribute('data-all','1');apply(t);btn.classList.add('eb-off');
  };
  window.ebWhy=function(tr){var n=tr.nextElementSibling;if(!n||!n.classList.contains('eb-why'))return;
    n.classList.toggle('eb-off');tr.classList.toggle('open',!n.classList.contains('eb-off'));};
  // Tri par colonne : 1er clic decroissant pour les nombres (croissant pour le texte), 2e clic inverse
  window.ebSort=function(th){
    var t=th.closest('table'),idx=Array.prototype.indexOf.call(th.parentNode.children,th);
    var rows=Array.prototype.slice.call(t.querySelectorAll('tr.eb-prop'));if(!rows.length)return;
    var val=function(r){var v=r.children[idx].getAttribute('data-v')||'';return /^-?[0-9.]+$/.test(v)?parseFloat(v):v;};
    var num=typeof val(rows[0])==='number';
    var dir=th.getAttribute('data-dir')==='desc'?'asc':th.getAttribute('data-dir')==='asc'?'desc':(num?'desc':'asc');
    th.parentNode.querySelectorAll('th').forEach(function(h){h.removeAttribute('data-dir');});
    th.setAttribute('data-dir',dir);
    var k=dir==='asc'?1:-1;
    rows.sort(function(a,b){var x=val(a),y=val(b);
      var c=typeof x==='number'&&typeof y==='number'?x-y:String(x).localeCompare(String(y),'fr');
      return c?c*k:(+a.getAttribute('data-i'))-(+b.getAttribute('data-i'));});
    var why=rows.map(function(r){var n=r.nextElementSibling;return n&&n.classList.contains('eb-why')?n:null;});
    var body=rows[0].parentNode;rows.forEach(function(r,i){body.appendChild(r);if(why[i])body.appendChild(why[i]);});
    apply(t);
  };
})();
</script>"""
