"""bank_charts.py — « 📊 Analyse des paris » des Bankroll IA (Wilson, 03/12/2026 : « un suivi tel que je l'ai fait des
bankroll avec les graphiques intégrés », son bet-tracker : répartition gains/pertes, profit par jour, performance
par type, ROI par confiance, ROI par cote).

Graphiques en SVG écrits côté serveur : la page est un fragment chargé à la demande, et optimize_html fige les
style= en ligne dans index.html (voir project_optimize_html_piege) -> uniquement des attributs SVG et des classes.
"""
import html
from collections import OrderedDict

_e = lambda s: html.escape(str(s), quote=True)


def _eur(v, sign=False):
    s = f"{abs(v):.2f}".replace(".", ",") + " €"
    return (("+" if v > 0 else "−" if v < 0 else "") if sign else ("−" if v < 0 else "")) + s


def _pct(v, sign=False):
    s = f"{abs(100 * v):.0f} %"
    return (("+" if v > 0 else "−" if v < 0 else "") if sign else ("−" if v < 0 else "")) + s


def _type(b):
    t = (b["legs"][0].get("tag") or "") if b.get("legs") else ""
    if b["kind"] == "combine":
        return "Gros combiné" if b.get("conf") == "gros" else "Combiné"
    return {"buteur": "Buteur", "passeur": "Passeur", "décisif": "Joueur décisif", "prop": "Props joueurs",
            "simple": "Simple"}.get(t, "Simple")


def _odds_band(o):
    for lo, hi, lab in ((0, 1.8, "moins de 1,80"), (1.8, 2.5, "1,80 – 2,50"), (2.5, 3.5, "2,50 – 3,50"),
                        (3.5, 5.0, "3,50 – 5,00"), (5.0, 1e9, "5,00 et plus")):
        if lo <= o < hi: return lab
    return "?"


def _group(bets, key, order=None):
    g = OrderedDict((k, []) for k in (order or []))
    for b in bets: g.setdefault(key(b), []).append(b)
    return [(k, v) for k, v in g.items() if v]


def _agg(bs):
    st = sum(b["stake"] for b in bs); pnl = sum(b.get("pnl", 0.0) for b in bs)
    w = sum(b["status"] == "won" for b in bs); l = sum(b["status"] == "lost" for b in bs)
    return {"n": len(bs), "w": w, "l": l, "stake": st, "pnl": pnl, "roi": pnl / st if st else 0.0}


def _hbars(rows, title, sub=""):
    """Barres horizontales divergentes (profit en euros), libelles en HTML pour rester lisibles sur mobile."""
    if not rows: return ""
    m = max(abs(a["pnl"]) for _, a in rows) or 1.0
    out = ""
    for lab, a in rows:
        w = abs(a["pnl"]) / m * 98
        x = 100 if a["pnl"] >= 0 else 100 - w
        cls = "bc-pos" if a["pnl"] > 0 else "bc-neg" if a["pnl"] < 0 else "bc-nul"
        out += (f'<div class="bc-row"><span class="bc-l">{_e(lab)}<small>{a["w"]}-{a["l"]}</small></span>'
                f'<svg class="bc-bar" viewBox="0 0 200 14" preserveAspectRatio="none" aria-hidden="true">'
                f'<line x1="100" y1="0" x2="100" y2="14" class="bc-axis"/>'
                f'<rect x="{x:.1f}" y="2" width="{max(w, 0.8):.1f}" height="10" rx="2" class="{cls}"/></svg>'
                f'<span class="bc-v"><b class="{"eb-acc" if a["pnl"] > 0 else "eb-neg" if a["pnl"] < 0 else ""}">'
                f'{_eur(a["pnl"], True)}</b><small>ROI {_pct(a["roi"], True)}</small></span></div>')
    return (f'<div class="bc-box"><h4 class="bc-t">{title}' + (f' <small>{sub}</small>' if sub else "") + '</h4>'
            + out + '</div>')


def _donut(a, void):
    tot = a["w"] + a["l"] + void
    if not tot: return ""
    C = 2 * 3.14159 * 40
    segs, off = "", 0.0
    for n, cls in ((a["w"], "bc-pos"), (a["l"], "bc-neg"), (void, "bc-nul")):
        if not n: continue
        ln = n / tot * C
        segs += (f'<circle cx="50" cy="50" r="40" fill="none" class="{cls}-s" stroke-width="14" '
                 f'stroke-dasharray="{ln:.2f} {C - ln:.2f}" stroke-dashoffset="{-off:.2f}" transform="rotate(-90 50 50)"/>')
        off += ln
    hit = a["w"] / (a["w"] + a["l"]) if a["w"] + a["l"] else 0
    return ('<div class="bc-box bc-donut"><h4 class="bc-t">Répartition gains / pertes</h4><div class="bc-dn">'
            f'<svg viewBox="0 0 100 100" role="img" aria-label="{a["w"]} gagnés, {a["l"]} perdus">{segs}'
            f'<text x="50" y="49" text-anchor="middle" class="bc-dn-v">{_pct(hit)}</text>'
            '<text x="50" y="63" text-anchor="middle" class="bc-dn-s">réussite</text></svg>'
            f'<ul class="bc-leg"><li><i class="bc-pos"></i>{a["w"]} gagné{"s" if a["w"] > 1 else ""}</li>'
            f'<li><i class="bc-neg"></i>{a["l"]} perdu{"s" if a["l"] > 1 else ""}</li>'
            + (f'<li><i class="bc-nul"></i>{void} remboursé{"s" if void > 1 else ""}</li>' if void else "")
            + '</ul></div></div>')


def _days(bets):
    """Profit / perte par jour de match (barres verticales)."""
    by = OrderedDict()
    for b in sorted(bets, key=lambda b: b.get("day") or b["placed_at"][:10]):
        d = b.get("day") or b["placed_at"][:10]
        by[d] = by.get(d, 0.0) + b.get("pnl", 0.0)
    if not by: return ""
    days = list(by.items())
    m = max(abs(v) for _, v in days) or 1.0
    W, H = 600, 150
    bw = W / len(days)
    bars = ""
    for i, (d, v) in enumerate(days):
        h = abs(v) / m * (H / 2 - 8)
        y = H / 2 - h if v >= 0 else H / 2
        bars += (f'<rect x="{i * bw + bw * 0.15:.1f}" y="{y:.1f}" width="{bw * 0.7:.1f}" height="{max(h, 1):.1f}" rx="2" '
                 f'class="{"bc-pos" if v > 0 else "bc-neg" if v < 0 else "bc-nul"}"><title>{d[8:]}/{d[5:7]} : '
                 f'{_eur(v, True)}</title></rect>')
    best = max(days, key=lambda kv: kv[1]); worst = min(days, key=lambda kv: kv[1])
    lab = lambda d: f"{d[8:]}/{d[5:7]}"
    return ('<div class="bc-box bc-wide"><h4 class="bc-t">Profit / perte par jour <small>meilleur '
            f'{lab(best[0])} {_eur(best[1], True)} · pire {lab(worst[0])} {_eur(worst[1], True)}</small></h4>'
            f'<svg class="bc-days" viewBox="0 0 {W} {H}" preserveAspectRatio="none" role="img" aria-label="Profit par jour">'
            f'<line x1="0" y1="{H / 2}" x2="{W}" y2="{H / 2}" class="bc-axis"/>{bars}</svg>'
            f'<div class="bc-dx"><span>{lab(days[0][0])}</span><span>{len(days)} jour{"s" if len(days) > 1 else ""} '
            f'joué{"s" if len(days) > 1 else ""}</span><span>{lab(days[-1][0])}</span></div></div>')


def card(bets, title="📊 Analyse des paris"):
    """bets : paris des défis (tous statuts) ; seuls les réglés comptent."""
    done = [b for b in bets if b["status"] in ("won", "lost", "void")]
    wl = [b for b in done if b["status"] in ("won", "lost")]
    if not wl:
        return ('<div class="eb-card"><h3 class="eb-h">' + title + '</h3><div class="eb-empty">Les graphiques apparaîtront '
                'après les premiers paris réglés.</div></div>')
    a = _agg(wl)
    void = sum(b["status"] == "void" for b in done)
    won = [b for b in wl if b["status"] == "won"]
    avg_w = sum(b["odds"] for b in won) / len(won) if won else 0
    big_w = max((b.get("pnl", 0) for b in wl), default=0); big_l = min((b.get("pnl", 0) for b in wl), default=0)
    # series en cours / plus longue
    seq = [b["status"] == "won" for b in sorted(wl, key=lambda b: b.get("settled_at", ""))]
    cur = 0
    for x in reversed(seq):
        if x != seq[-1]: break
        cur += 1
    best_w = best_l = run = 0
    for i, x in enumerate(seq):
        run = run + 1 if i and seq[i - 1] == x else 1
        if x: best_w = max(best_w, run)
        else: best_l = max(best_l, run)
    kpi = lambda l, v, s="", c="": (f'<div class="eb-stat"><span class="eb-kpi-l">{l}</span><span class="eb-stat-v {c}">{v}</span>'
                                    + (f'<span class="eb-kpi-s">{s}</span>' if s else "") + '</div>')
    stats = (kpi("Réussite", _pct(a["w"] / len(wl)), f'{a["w"]}-{a["l"]} sur {len(wl)} paris')
             + kpi("ROI", _pct(a["roi"], True), f'{_eur(a["pnl"], True)} sur {_eur(a["stake"])} misés',
                   "eb-acc" if a["pnl"] >= 0 else "eb-neg")
             + kpi("Cote moyenne", f'{sum(b["odds"] for b in wl) / len(wl):.2f}'.replace(".", ","),
                   f'gagnants {avg_w:.2f}'.replace(".", ",") if won else "")
             + kpi("Mise moyenne", _eur(a["stake"] / len(wl)), f'plus gros gain {_eur(big_w, True)}')
             + kpi("Série en cours", f'{cur} {"✅" if seq[-1] else "❌"}', f'record {best_w} ✅ · {best_l} ❌ d’affilée'))
    types = _group(wl, _type, ["Simple", "Props joueurs", "Buteur", "Passeur", "Combiné", "Gros combiné"])
    conf = _group(wl, lambda b: {"gros": "gros combiné"}.get(b.get("conf"), b.get("conf") or "?"),
                  ["forte", "moyenne", "correcte", "combiné", "gros combiné"])
    odds = _group(wl, lambda b: _odds_band(b["odds"]),
                  ["moins de 1,80", "1,80 – 2,50", "2,50 – 3,50", "3,50 – 5,00", "5,00 et plus"])
    return ('<div class="eb-card bc"><h3 class="eb-h">' + title + ' <small>paris des défis réglés · plus gros perdant '
            + _eur(big_l, True) + '</small></h3>'
            f'<div class="eb-stats">{stats}</div><div class="bc-grid">'
            + _donut(a, void) + _hbars([(k, _agg(v)) for k, v in types], "Performance par type")
            + _hbars([(k, _agg(v)) for k, v in conf], "ROI par confiance", "la mise suit la confiance")
            + _hbars([(k, _agg(v)) for k, v in odds], "ROI par cote")
            + _days(wl)
            + '</div><p class="eb-note">Les barres montrent le gain ou la perte en euros (vert à droite, rouge à gauche) ; '
              'le ROI rapporte ce gain à la somme misée. Peu de paris par case : un ou deux résultats suffisent à tout '
              'faire basculer, on ne tranche qu’avec du volume.</p></div>')


CSS = """<style>
.bc .eb-h small,.bc-t small{font-weight:400;color:var(--mu);font-size:12px}
.bc-grid{display:grid;grid-template-columns:1fr;gap:14px;margin-top:12px}
@media(min-width:760px){.bc-grid{grid-template-columns:1fr 1fr}}
.bc-box{background:var(--chip,rgba(148,163,184,.06));border-radius:12px;padding:12px 14px}
.bc-wide{grid-column:1/-1}
.bc-t{margin:0 0 10px;font-size:14px}
.bc-row{display:grid;grid-template-columns:minmax(92px,32%) 1fr auto;align-items:center;gap:8px;margin:6px 0;font-size:13px}
.bc-l small,.bc-v small{display:block;color:var(--mu);font-size:11.5px}
.bc-v{text-align:right;min-width:78px}
.bc-bar{width:100%;height:16px}
.bc-axis{stroke:var(--line2,rgba(148,163,184,.35));stroke-width:1;stroke-dasharray:3 3;vector-effect:non-scaling-stroke}
.bc-pos{fill:var(--acc,#4ade80)}.bc-neg{fill:var(--loss,#f87171)}.bc-nul{fill:var(--mu,#94a3b8)}
.bc-pos-s{stroke:var(--acc,#4ade80)}.bc-neg-s{stroke:var(--loss,#f87171)}.bc-nul-s{stroke:var(--mu,#94a3b8)}
.bc-dn{display:flex;align-items:center;gap:16px}
.bc-dn svg{width:130px;height:130px;flex:none}
.bc-dn-v{font-size:19px;font-weight:800;fill:var(--tx,#e5e7eb)}.bc-dn-s{font-size:9px;fill:var(--mu,#94a3b8)}
.bc-leg{list-style:none;margin:0;padding:0;font-size:13.5px}.bc-leg li{margin:5px 0;display:flex;align-items:center;gap:7px}
.bc-leg i{display:inline-block;width:11px;height:11px;border-radius:3px;background:currentColor}
.bc-leg i.bc-pos{color:var(--acc,#4ade80)}.bc-leg i.bc-neg{color:var(--loss,#f87171)}.bc-leg i.bc-nul{color:var(--mu,#94a3b8)}
.bc-days{width:100%;height:150px;display:block}
.bc-dx{display:flex;justify-content:space-between;font-size:11.5px;color:var(--mu);margin-top:4px}
</style>"""
