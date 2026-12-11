"""
ia_duel_site.py — Section « 🥊 Duel des IA » (Bilan › Σ Tous › Duel des IA), Wilson 07/12/2026 : la meme demande de
pronostics envoyee chaque jour a Perplexity, Grok, Gemini, Copilot (ia_duel.py, Playwright sur son PC) et ChatGPT
(a la main : Cloudflare refuse le Chrome pilote), pour voir laquelle performe le mieux.

Fragment duel.html charge par site_nav.py a la premiere ouverture (comme hockey.html) : rien dans index.html.
Pas de style= en ligne (optimize_html les fige en classes) : CSS statique en tete du fragment, classes du-*, et les
graphiques d'analyse reprennent bank_charts.py (memes visuels que les Bankroll IA).

Argent : jusqu'au 09/12, chaque IA engage 0,5 / 1 / 2 unites par pronostic (1 u = 1 €, Wilson 07/12) ; depuis le
10/12 (Wilson 09/12), elle engage 15 % de son capital par jour, reparti par elle sur ses 5 pronostics (1 a 8 % chacun),
converti en € par ia_duel.save_run (p["mise"] en €, p["mise_pct"] en %). Capital de depart 100 € par IA, courbe continue.
Gain d'un pari gagne = mise x (cote - 1), a la cote du marche ANNONCEE par l'IA (non verifiee) ; sans cote annoncee,
cote juste 1/p (gain attendu nul : l'IA n'y gagne rien), signale. Classement au capital ; Brier et calibration a cote.
"""
import hashlib
import html
import json
import os
from collections import OrderedDict
from datetime import datetime

_ROOT = os.path.dirname(os.path.abspath(__file__))
FRAGMENT = os.path.join(_ROOT, "duel.html")
DATA = os.path.join(_ROOT, "data", "ia_duel.json")
START = 100.0
# couleur fixe par IA (palette categorielle validee sur fond sombre #111413, daltonisme compris : dataviz/validate_palette)
IAS = OrderedDict([("perplexity", ("Perplexity", "#338ced")), ("grok", ("Grok", "#e76624")),
                   ("chatgpt", ("ChatGPT", "#00a888")), ("gemini", ("Gemini", "#9887ef")),
                   ("copilot", ("Copilot", "#d28e05")), ("claude", ("Claude", "#e24d8b"))])
JOURS = ["lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim."]
RES = {"gagne": ("acc", "Gagné"), "perdu": ("neg", "Perdu"), "rembourse": ("", "Remboursé"),
       "non_regle": ("", "Non réglé"), "annule": ("", "Annulé (compo)"), None: ("", "En attente")}
SPORT = {"foot": "⚽ Foot", "nba": "🏀 NBA", "nhl": "🏒 NHL"}
CONF = {"elevee": "élevée", "élevée": "élevée", "moyenne": "moyenne", "faible": "faible"}

CSS = """<style>
.du-leg{display:flex;flex-wrap:wrap;gap:6px 16px;margin:4px 0 10px;font-size:13px}
.du-leg i{display:inline-block;width:14px;height:3px;border-radius:2px;margin-right:6px;vertical-align:middle}
.du-chart{width:100%;height:auto;display:block}
.du-chart .du-grid{stroke:rgba(148,163,184,.14);stroke-width:1}
.du-chart .du-base{stroke:rgba(148,163,184,.45);stroke-width:1;stroke-dasharray:4 4}
.du-chart text{fill:var(--mu,#9aa89e);font-size:11px;font-family:var(--mono,monospace)}
.du-chart .du-line{fill:none;stroke-width:2;stroke-linejoin:round;stroke-linecap:round}
.du-chart .du-pt{stroke:#111413;stroke-width:2}
.du-chart .du-hit{fill:transparent;stroke:none}
.du-chart .du-end{font-weight:700;font-size:11px}
.du-chart .du-endv{font-weight:400;fill:var(--mu,#9aa89e)}
.du-dot{display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:6px;vertical-align:baseline}
.du-tag{font-size:11px;color:var(--mu,#9aa89e)}
.du-cons td:first-child{white-space:nowrap}
/* 11/12/2026 : raison / risque (demande v4) etiraient le tableau, Resultat et Preuve sortaient de l'ecran */
.du-picks td.du-m{white-space:normal;min-width:130px}
.du-picks td.du-w{white-space:normal;min-width:240px}
.du-picks td.eb-cause{white-space:normal;min-width:150px;max-width:260px;font-size:12px}
details.du-det{margin-top:10px}
details.du-det>summary{cursor:pointer;font-weight:600;padding:6px 0}
</style>"""


def _e(s):
    return html.escape(str(s if s is not None else ""), quote=True)


def _fr(x, d=2):
    return f"{x:.{d}f}".replace(".", ",")


def _eur(x, sign=True):
    s = f"{abs(x):.2f}".replace(".", ",") + " €"
    return (("+" if x > 0 else "−" if x < 0 else "") if sign else ("−" if x < 0 else "")) + s


def _roi(x):
    if x is None:
        return "–"
    v = round(100 * x)
    return f'{"+" if v > 0 else "−" if v < 0 else ""}{abs(v)} %'


def _name(ia):
    return IAS.get(ia, (ia, "#888"))[0]


def _color(ia):
    return IAS.get(ia, (ia, "#888"))[1]


def _dot(ia):
    # la couleur passe par l'attribut SVG fill (pas de style= : optimize_html)
    return f'<svg class="du-dot" viewBox="0 0 10 10" aria-hidden="true"><circle cx="5" cy="5" r="5" fill="{_color(ia)}"/></svg>'


def load():
    """Pronostics (data/ia_duel.json, PC de Wilson) + verdicts de l'arbitre (data/ia_duel_results.json, relais)."""
    import ia_duel_settle
    return ia_duel_settle.merged()


# ─── argent ──────────────────────────────────────────────────────────────────
def stake(p):
    return p.get("mise") or 1.0


def _mise_txt(p):
    """« 5,60 € · 5 % » depuis le 10/12 (part du capital), « 1 € » avant ; part annoncee par l'IA si ajustee."""
    if p.get("mise_pct") is None:
        return f'{_fr(stake(p), 1).replace(",0", "")} €'
    adj = p.get("mise_pct_ia")
    return (f'{_fr(stake(p))} € <span class="du-tag">{_fr(p["mise_pct"], 1).replace(",0", "")} %'
            + (f' (annoncé {_fr(adj, 1).replace(",0", "")} %)' if adj is not None else "") + '</span>')


def odds_used(p):
    """(cote, estimee?) : cote du marche annoncee par l'IA, sinon cote juste 1/p."""
    o = p.get("cote_trouvee")
    if o and 1.01 <= o <= 50:
        return o, False
    if p.get("p"):
        return round(1 / p["p"], 3), True
    return 2.0, True


def pnl(p):
    r = p.get("resultat")
    if r == "gagne":
        return stake(p) * (odds_used(p)[0] - 1)
    if r == "perdu":
        return -stake(p)
    return 0.0


def _day(p, r):
    return ((p.get("date_match") or "")[:10] or r["date"])


def settled(runs, ia=None):
    """[(jour du match, run, pick)] regles gagne/perdu/rembourse, tries par jour."""
    out = []
    for r in runs:
        if ia and r["ia"] != ia:
            continue
        for p in r["picks"]:
            if p.get("resultat") in ("gagne", "perdu", "rembourse"):
                out.append((_day(p, r), r, p))
    return sorted(out, key=lambda t: (t[0], t[1]["ia"]))


def stats(runs):
    by = OrderedDict((ia, None) for ia in IAS)
    for ia in list(by):
        rs = [r for r in runs if r["ia"] == ia]
        if not rs:
            del by[ia]
            continue
        picks = [p for r in rs for p in r["picks"]]
        wl = [p for p in picks if p.get("resultat") in ("gagne", "perdu")]
        w = sum(p["resultat"] == "gagne" for p in wl)
        g = sum(pnl(p) for p in wl)
        st = sum(stake(p) for p in wl)
        by[ia] = {
            "jours": len(rs), "absent": sum(r["status"] != "ok" for r in rs), "picks": len(picks),
            "pend": sum(p.get("resultat") is None for p in picks), "w": w, "l": len(wl) - w, "n": len(wl),
            "hit": w / len(wl) if wl else None,
            "exp": sum((p.get("p") or .5) for p in wl) / len(wl) if wl else None,
            "brier": sum(((p.get("p") or .5) - (p["resultat"] == "gagne")) ** 2 for p in wl) / len(wl) if wl else None,
            "gain": g, "mise": st, "roi": g / st if st else None, "capital": START + g,
            "est": sum(odds_used(p)[1] for p in wl),
            # cote moyenne de TOUS ses pronostics (en attente compris) : cote du marche annoncee, sinon cote juste 1/p
            "cote": sum(odds_used(p)[0] for p in picks) / len(picks) if picks else None,
            "cote_g": sum(odds_used(p)[0] for p in wl if p["resultat"] == "gagne") / w if w else None,
        }
    return by


# ─── cartes ──────────────────────────────────────────────────────────────────
def _ranking(runs):
    st = stats(runs)
    if not st:
        return ('<div class="eb-card"><h3 class="eb-h">🥊 Duel des IA</h3><div class="eb-empty">Premier duel en préparation : '
                'les IA sont interrogées chaque jour à 14:30.</div></div>')
    order = sorted(st.items(), key=lambda kv: (-kv[1]["capital"], kv[1]["brier"] if kv[1]["brier"] is not None else 9))
    rows = ""
    for rank, (ia, s) in enumerate(order, 1):
        pc = lambda x: f"{round(100 * x)} %" if x is not None else "–"
        rows += (f'<tr><td class="n">{rank}</td><td>{_dot(ia)}<b>{_e(_name(ia))}</b></td>'
                 f'<td class="n"><b class="{"eb-acc" if s["gain"] >= 0 else "eb-neg"}">{_fr(s["capital"])} €</b></td>'
                 f'<td class="n">{_eur(s["gain"])}</td><td class="n">{_roi(s["roi"])}</td>'
                 f'<td class="n">{_fr(s["cote"]) if s["cote"] else "–"}'
                 + (f' <span class="du-tag">gagnés {_fr(s["cote_g"])}</span>' if s["cote_g"] else "") + '</td>'
                 f'<td class="n">{s["w"]}-{s["l"]}' + (f' <span class="du-tag">+{s["pend"]} en attente</span>' if s["pend"] else "")
                 + f'</td><td class="n">{pc(s["hit"])} <span class="du-tag">/ {pc(s["exp"])}</span></td>'
                 f'<td class="n">{_fr(s["brier"], 3) if s["brier"] is not None else "–"}</td>'
                 f'<td class="n">{s["jours"] - s["absent"]}/{s["jours"]}</td></tr>')
    n_tot = sum(s["n"] for s in st.values())
    est = sum(s["est"] for s in st.values())
    warn = ("" if n_tot >= 300 else
            f'<p class="eb-note">⚠ {n_tot} pronostic(s) réglé(s) au total : à ce stade, le classement relève surtout du '
            'hasard. Il faut environ 100 pronostics réglés par IA (3 à 6 semaines à 5 par jour) avant de conclure.</p>')
    return ('<div class="eb-card"><h3 class="eb-h">🥊 Duel des IA <small>même demande chaque jour à 14:30 · '
            f'{START:.0f} € de départ chacune · 15 % du capital engagé par jour</small></h3><div class="eb-scroll"><table class="eb-tbl eb-cards">'
            '<tr><th>#</th><th>IA</th><th>Capital</th><th>Gains</th><th>ROI</th><th>Cote moy.</th><th>Bilan</th><th>Réussite / annoncée</th>'
            f'<th>Brier</th><th>Jours</th></tr>{rows}</table></div>{warn}'
            '<p class="eb-note">Depuis le 10/12, chaque IA engage <b>15 % de son capital par jour</b>, qu’elle répartit elle-même '
            'sur ses 5 pronostics (1 à 8 % chacun) : une IA qui gagne mise plus, une IA qui perd mise moins (jusqu’au 09/12 : '
            '0,5, 1 ou 2 € par pronostic). Gain à la '
            '<b>cote du marché annoncée par l’IA</b> (non vérifiée)' + (f' ; {est} pronostic(s) sans cote annoncée, comptés à '
                                                                       'la cote juste (gain nul en moyenne)' if est else '')
            + '. <b>Cote moy.</b> : cote moyenne de tous ses pronostics, et celle de ses pronostics gagnés. '
            '<b>Réussite / annoncée</b> : taux de réussite réel contre la probabilité moyenne que l’IA annonçait — une IA '
            'trop sûre d’elle annonce bien plus qu’elle ne gagne. <b>Brier</b> : qualité des probabilités (0 = parfait, '
            '0,25 = pile ou face). Paris réglés par un arbitre hors concours (Claude, recherche web), preuve et source à '
            'l’appui.</p></div>')


def _capital_chart(runs):
    """Courbe du capital de chaque IA, jour par jour (jour du match), depuis 100 €."""
    S = settled(runs)
    days = sorted({d for d, _, _ in S})
    if not days:
        return ('<div class="eb-card"><h3 class="eb-h">📈 Évolution du capital</h3><div class="eb-empty">La courbe démarre '
                'au premier pronostic réglé (le lendemain du premier duel).</div></div>')
    series = OrderedDict()
    for ia in IAS:
        if not any(r["ia"] == ia for r in runs):
            continue
        cap, pts = START, [(None, START)]
        for d in days:
            cap += sum(pnl(p) for dd, r, p in S if dd == d and r["ia"] == ia)
            pts.append((d, cap))
        series[ia] = pts
    vals = [v for pts in series.values() for _, v in pts]
    lo, hi = min(vals + [START]), max(vals + [START])
    pad = max((hi - lo) * 0.12, 2)
    lo, hi = lo - pad, hi + pad
    W, H, L, R, T, B = 640, 240, 44, 128, 12, 24
    n = len(days)
    X = lambda i: L + (W - L - R) * (i / n if n else 0)
    Y = lambda v: T + (H - T - B) * (1 - (v - lo) / (hi - lo))
    g = ""
    step = max(1, round((hi - lo) / 4 / 5) * 5) if hi - lo > 10 else 2
    v = (int(lo // step) + 1) * step
    while v < hi:
        g += (f'<line x1="{L}" x2="{W - R}" y1="{Y(v):.1f}" y2="{Y(v):.1f}" class="du-grid"/>'
              f'<text x="{L - 6}" y="{Y(v) + 4:.1f}" text-anchor="end">{v:g} €</text>')
        v += step
    g += f'<line x1="{L}" x2="{W - R}" y1="{Y(START):.1f}" y2="{Y(START):.1f}" class="du-base"/>'
    lab = lambda d: f"{d[8:]}/{d[5:7]}"
    g += f'<text x="{X(0):.1f}" y="{H - 6}" text-anchor="start">départ</text>'
    g += f'<text x="{X(n):.1f}" y="{H - 6}" text-anchor="end">{lab(days[-1])}</text>'
    lines, ends = "", []
    for ia, pts in series.items():
        c = _color(ia)
        path = " ".join(f"{'M' if i == 0 else 'L'}{X(i):.1f},{Y(v):.1f}" for i, (_, v) in enumerate(pts))
        lines += f'<path d="{path}" class="du-line" stroke="{c}"/>'
        for i, (d, v) in enumerate(pts):
            if d is None:
                continue
            day_g = v - pts[i - 1][1]
            tip = f"{_name(ia)} · {lab(d)} : {_fr(v)} € ({_eur(day_g)} ce jour-là)"
            lines += (f'<g><circle cx="{X(i):.1f}" cy="{Y(v):.1f}" r="4" class="du-pt" fill="{c}"/>'
                      f'<circle cx="{X(i):.1f}" cy="{Y(v):.1f}" r="11" class="du-hit"><title>{_e(tip)}</title></circle></g>')
        ends.append([Y(pts[-1][1]), ia, pts[-1][1]])
    # etiquettes directes en bout de courbe, ecartees de 14 px au moins
    ends.sort()
    for k in range(1, len(ends)):
        ends[k][0] = max(ends[k][0], ends[k - 1][0] + 14)
    for y, ia, v in ends:
        lines += (f'<text x="{W - R + 8}" y="{y + 4:.1f}" class="du-end" fill="{_color(ia)}">{_e(_name(ia))}'
                  f'<tspan dx="5" class="du-endv">{_fr(v, 0)} €</tspan></text>')
    leg = "".join(f'<span><svg class="du-dot" viewBox="0 0 10 10" aria-hidden="true"><circle cx="5" cy="5" r="5" '
                  f'fill="{_color(ia)}"/></svg>{_e(_name(ia))}</span>' for ia in series)
    return ('<div class="eb-card"><h3 class="eb-h">📈 Évolution du capital <small>100 € au départ pour chaque IA · '
            'jour du match · survole un point pour le détail</small></h3>'
            f'<div class="du-leg">{leg}</div>'
            f'<svg class="du-chart" viewBox="0 0 {W} {H}" role="img" aria-label="Capital de chaque IA jour par jour">'
            f'{g}{lines}</svg></div>')


def _breakdown(runs):
    """Tableau IA x (sport, confiance, unites) : bilan et gains — ou l'IA gagne, ou elle perd."""
    S = settled(runs)
    S = [t for t in S if t[2]["resultat"] in ("gagne", "perdu")]
    if not S:
        return ""
    ias = [ia for ia in IAS if any(r["ia"] == ia for _, r, _ in S)]

    def table(title, keyf, keys):
        head = "".join(f"<th>{_dot(ia)}{_e(_name(ia))}</th>" for ia in ias)
        rows = ""
        for k in keys:
            cells = ""
            any_ = False
            for ia in ias:
                L = [p for _, r, p in S if r["ia"] == ia and keyf(p) == k]
                if not L:
                    cells += '<td class="n eb-dim">–</td>'
                    continue
                any_ = True
                w = sum(p["resultat"] == "gagne" for p in L)
                g = sum(pnl(p) for p in L)
                co = sum(odds_used(p)[0] for p in L) / len(L)
                cells += (f'<td class="n">{w}-{len(L) - w} · <b class="{"eb-acc" if g >= 0 else "eb-neg"}">{_eur(g)}</b>'
                          f' <span class="du-tag">@ {_fr(co)}</span></td>')
            if any_:
                rows += f"<tr><td><b>{_e(k)}</b></td>{cells}</tr>"
        return (f'<h4 class="eb-h">{title}</h4><div class="eb-scroll"><table class="eb-tbl eb-cards"><tr><th></th>{head}</tr>'
                f'{rows}</table></div>')

    sport = lambda p: SPORT.get(p.get("sport"), "Autre")
    conf = lambda p: CONF.get((p.get("confiance") or "").lower(), "?")
    def units(p):
        x = p.get("mise_pct")
        if x is None:                                   # jusqu'au 09/12 : 0,5 / 1 / 2 €
            return f"{_fr(stake(p), 1)} €".replace(",0 €", " €")
        return "1 – 2 %" if x <= 2 else "2,1 – 4 %" if x <= 4 else "4,1 – 6 %" if x <= 6 else "6,1 – 8 %"
    joueur = lambda p: "Pari joueur" if p.get("joueur") else "Pari équipe / match"

    def tranche(p):
        o = odds_used(p)[0]
        return "≤ 1,60" if o <= 1.6 else "1,61 – 2,00" if o <= 2.0 else "2,01 – 3,00" if o <= 3.0 else "> 3,00"
    return ('<div class="eb-card"><h3 class="eb-h">🔎 Où chaque IA gagne et perd <small>pronostics réglés · bilan · '
            'gains en € · @ cote moyenne</small></h3>'
            + table("Par sport", sport, list(SPORT.values()) + ["Autre"])
            + table("Par type de pari", joueur, ["Pari équipe / match", "Pari joueur"])
            + table("Par confiance annoncée", conf, ["élevée", "moyenne", "faible", "?"])
            + table("Par mise", units, ["1 – 2 %", "2,1 – 4 %", "4,1 – 6 %", "6,1 – 8 %", "0,5 €", "1 €", "1,5 €", "2 €"])
            + table("Par tranche de cote", tranche, ["≤ 1,60", "1,61 – 2,00", "2,01 – 3,00", "> 3,00"])
            + '</div>')


def _consensus(runs, day):
    """Matchs du jour choisis par plusieurs IA : d'accord ou pas ?"""
    by = OrderedDict()
    for r in runs:
        if r["date"] != day:
            continue
        for p in r["picks"]:
            teams = sorted(x.strip().lower() for x in (p.get("match") or "").replace("–", "-").split(" - ") if x.strip())
            key = " / ".join(teams)
            if key:
                by.setdefault(key, []).append((r["ia"], p))
    rows = ""
    for key, L in by.items():
        if len({ia for ia, _ in L}) < 2:
            continue
        m = L[0][1].get("match")
        picks = " · ".join(f'{_dot(ia)}<b>{_e(_name(ia))}</b> {_e(p.get("pari") or p.get("selection"))} '
                           f'<span class="du-tag">({round(100 * p["p"]) if p.get("p") else "?"} %)</span>' for ia, p in L)
        rows += f'<tr><td>{_e(L[0][1].get("heure_paris") or "")} {_e(m)}</td><td>{picks}</td></tr>'
    if not rows:
        return ""
    return ('<div class="eb-card"><h3 class="eb-h">🤝 Matchs choisis par plusieurs IA <small>même match, d’accord ou '
            f'pas</small></h3><div class="eb-scroll"><table class="eb-tbl eb-cards du-cons"><tr><th>Match</th><th>Pronostics</th>'
            f'</tr>{rows}</table></div></div>')


def _pick_rows(r):
    rows = ""
    for p in r["picks"]:
        cls, lab = RES.get(p.get("resultat"), ("", p.get("resultat") or "En attente"))
        o, est = odds_used(p)
        g = pnl(p)
        proof = _e(p.get("constat") or "")
        if p.get("source"):
            proof += f' <a href="{_e(p["source"])}" target="_blank" rel="noopener">source</a>'
        res = f'<span class="eb-tag {cls}">{lab}</span>'
        if p.get("resultat") in ("gagne", "perdu"):
            res += f' <b class="{"eb-acc" if g >= 0 else "eb-neg"}">{_eur(g)}</b>'
        pari = p.get("pari") or " ".join(str(x) for x in (p.get("joueur"), p.get("marche"), p.get("selection"), p.get("ligne")) if x)
        per = (p.get("periode") or "").strip()
        if per and per.lower() not in ("match entier", "temps reglementaire", "temps réglementaire", "match"):
            pari += f" ({per})"
        why = ""                                 # demande v4 (08/12) : raison et risque principaux annonces par l'IA
        if p.get("joueur") and p.get("resultat") in (None, "gagne", "perdu", "rembourse"):
            co = (p.get("compo") or {}).get("etat")
            why += ('<br><span class="du-tag">✅ compo confirmée</span>' if co == "confirme" else
                    '<br><span class="du-tag">❔ compo non trouvée</span>' if co == "inconnu" else
                    '<br><span class="du-tag">⏳ sous réserve de la compo officielle</span>' if p.get("resultat") is None else "")
        if p.get("raison"):
            why += f'<br><span class="du-tag">✔ {_e(p["raison"])}</span>'
        if p.get("risque"):
            why += f'<br><span class="du-tag">⚠ {_e(p["risque"])}</span>'
        rows += (f'<tr><td class="n eb-dim">{_e(p.get("heure_paris") or "–")}</td><td class="du-m">{_e(SPORT.get(p.get("sport"), "")[:2])} '
                 f'{_e(p.get("match"))}</td><td class="du-w"><b>{_e(pari)}</b>{why}</td>'
                 f'<td class="n">{round(100 * p["p"]) if p.get("p") else "–"} %</td>'
                 f'<td class="n">{_fr(o)}' + (' <span class="du-tag">juste</span>' if est else
                                              (f' <span class="du-tag">{_e(p.get("source_cote"))}</span>' if p.get("source_cote") else ""))
                 + (f'<br><span class="du-tag">mini {_fr(p["cote_minimale"])}</span>' if p.get("cote_minimale") else "")
                 + f'</td><td class="n">{_mise_txt(p)}</td>'
                 f'<td>{res}</td><td class="eb-cause">{proof}</td></tr>')
    return rows


def _day_card(day, runs, title):
    dt = datetime.strptime(day, "%Y-%m-%d")
    body = ""
    for r in sorted(runs, key=lambda r: list(IAS).index(r["ia"]) if r["ia"] in IAS else 9):
        name = f'{_dot(r["ia"])}{_e(_name(r["ia"]))}'
        raw = f' · <a href="{_e(r["raw"])}" target="_blank" rel="noopener">réponse complète</a>' if r.get("raw") else ""
        if r["status"] == "absente":
            body += f'<p class="eb-note"><b>{name}</b> : absente ce jour-là (page bloquée ou modifiée).</p>'
            continue
        if r["status"] == "sans_json":
            body += f'<p class="eb-note"><b>{name}</b> : a répondu sans la liste de pronostics exploitable{raw}.</p>'
            continue
        if not r["picks"]:
            body += (f'<p class="eb-note"><b>{name}</b> : aucun pronostic ({r.get("matchs_analyses") or "?"} matchs '
                     f'analysés){raw}.</p>')
            continue
        done = [p for p in r["picks"] if p.get("resultat") in ("gagne", "perdu")]
        head = (f'{sum(p["resultat"] == "gagne" for p in done)}-{sum(p["resultat"] == "perdu" for p in done)} · '
                f'{_eur(sum(pnl(p) for p in done))}' if done else "en attente")
        body += (f'<h4 class="eb-h">{name} <small>{len(r["picks"])} pronostic(s) · {head} · '
                 f'{r.get("matchs_analyses") or "?"} matchs analysés{raw}</small></h4>'
                 '<div class="eb-scroll"><table class="eb-tbl eb-cards du-picks"><tr><th>Heure</th><th>Match</th><th>Pari</th>'
                 '<th>Proba</th><th>Cote</th><th>Mise</th><th>Résultat</th><th>Preuve</th></tr>'
                 f'{_pick_rows(r)}</table></div>')
    return f'<div class="eb-card"><h3 class="eb-h">{title} {JOURS[dt.weekday()]} {dt:%d/%m}</h3>{body}</div>'


def _analysis(runs):
    """« 📊 Analyse des paris » de chaque IA, avec les graphiques des Bankroll IA (bank_charts), repliee."""
    try:
        import bank_charts as BC
    except Exception:
        return ""
    out = ""
    for ia in IAS:
        L = [(d, r, p) for d, r, p in settled(runs, ia)]
        if not L:
            continue
        bets = []
        for d, r, p in L:
            bets.append({"status": {"gagne": "won", "perdu": "lost", "rembourse": "void"}[p["resultat"]],
                         "odds": odds_used(p)[0], "stake": stake(p), "pnl": pnl(p), "day": d, "placed_at": r["at"],
                         "settled_at": p.get("regle_le") or d, "kind": "simple",
                         "legs": [{"tag": "prop" if p.get("joueur") else "simple"}],
                         "conf": {"élevée": "forte", "moyenne": "moyenne", "faible": "correcte"}.get(
                             CONF.get((p.get("confiance") or "").lower(), ""), "?")})
        card = BC.card(bets, f"📊 Analyse des paris de {_name(ia)}")
        out += f'<details class="du-det"><summary>{_dot(ia)}Analyse détaillée de {_e(_name(ia))}</summary>{card}</details>'
    if not out:
        return ""
    return ('<div class="eb-card"><h3 class="eb-h">📊 Analyse des paris par IA <small>mêmes graphiques que les Bankroll IA · '
            'confiance élevée = « forte », faible = « correcte »</small></h3>' + out + '</div>')


def build_section():
    runs = load()["runs"]
    days = sorted({r["date"] for r in runs}, reverse=True)
    out = _ranking(runs) + _capital_chart(runs)
    if days:
        out += _consensus(runs, days[0])
        out += _day_card(days[0], [r for r in runs if r["date"] == days[0]], "Pronostics du")
    out += _breakdown(runs) + _analysis(runs)
    for d in days[1:14]:
        out += _day_card(d, [r for r in runs if r["date"] == d], "Pronostics du")
    out += ('<p class="eb-note">Cote mini = 1,08 / probabilité annoncée : ne jouer que si la cote Winamax est au moins égale. '
            'Chaque IA reçoit la même demande, présentée comme un concours de pronostics (recherche web obligatoire, '
            'foot Top 5 + C1/C3, NBA et NHL de la nuit suivante, exactement 5 pronostics avec probabilité, cote et unités) '
            'gratuitement. Perplexity et Grok : par leur site, en mode privé ; Gemini : par son site, en discussion normale '
            '(en discussion temporaire, sa recherche Google ne répond pas), outil « Rechercher sur Google » activé, '
            'avec la demande du premier jour (la version détaillée déclenche son filtre : sans raison ni risque par pari). '
            'Claude : le Claude de base (Claude Code, dossier vide, recherche web seule, sans nos données ni notre '
            'algorithme). ChatGPT (refuse les pronostics destinés aux paris) et Copilot (bloque l’automatisation) ne participent pas. L’arbitre (Claude) ne sait pas quelle IA a proposé '
            'le pari et cite sa source.</p>')
    try:
        import bank_charts as BC
        css = BC.CSS
    except Exception:
        css = ""
    body = f'{CSS}{css}<div class="eb">{out}</div>'
    return f'<!--duel:{hashlib.sha1(body.encode("utf-8")).hexdigest()[:12]}-->' + body


def write_fragment(sec=None):
    sec = sec if sec is not None else build_section()
    if not sec:
        raise ValueError("fragment vide : page precedente conservee")
    tmp = FRAGMENT + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(sec)
    os.replace(tmp, FRAGMENT)


if __name__ == "__main__":
    write_fragment()
    print("duel.html ecrit")
