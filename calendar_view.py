"""
calendar_view.py — Calendrier mensuel du bilan jour par jour (Wilson, 01/12/2026 : « j'aime beaucoup la façon de voir le
bilan du jour, de la veille »). Un mois à la fois (flèches ‹ ›), chaque jour en vert (gagnant) ou rouge (perdant), total
du mois en haut. Sert aux Bankroll IA (en euros) et aux historiques des picks (1 u = 1 €, affichés en euros depuis le 07/12/2026).

Pas de script global : les flèches portent leur propre code (les fragments rechargés par innerHTML n'exécutent pas les
<script>), et pas de style= en ligne (optimize_html les fige en classes dans index.html).
"""
import json
from datetime import date, datetime, timedelta
from html import escape

MOIS = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre",
        "décembre")
JOURS = ("Lun", "Mar", "Mer", "Jeu", "Ven", "Sam", "Dim")
NAV = ("var c=this.closest('.cal'),m=c.querySelectorAll('.cal-m'),i=[].indexOf.call(m,c.querySelector('.cal-m.on'))"
       "+{d};if(i<0||i>=m.length)return;m.forEach(function(x){{x.classList.remove('on')}});m[i].classList.add('on');")


def _fmt(v, unit, short=False):
    if unit == "€":   # 01/12/2026 (Wilson) : « € » aussi dans les cases du calendrier
        s = f"{v:+.0f}" if short and abs(v) >= 10 else f"{v:+.2f}" if not short else f"{v:+.1f}"
        return s.replace(".", ",").replace("-", "−") + (" €" if short else " €")
    # picks (unit « u ») : affiches en euros, 1 u = 1 € (Wilson, 07/12/2026 : « je préfère que tu parles en € »)
    return (f"{v:+.1f}" if short else f"{v:+.2f}").replace(".", ",").replace("-", "−") + (" €" if short else " €")


def card(daily, unit="u", title="Calendrier", sub="", note="", today=None, src=""):
    """daily : {"AAAA-MM-JJ": (gain, nombre de paris)} ; renvoie une carte HTML (vide si aucune donnee).
    src (« bank-foot », « bank-nba », « picks-foot », « picks-nba ») : les donnees sont aussi posees en data-daily pour
    le bandeau « Hier » et les vues « Les 2 » du site (site_nav.py, 03/12/2026)."""
    daily = {d: v for d, v in daily.items() if v and v[1]}
    if not daily: return ""
    today = today or date.today().isoformat()
    # du 1er mois avec un pari jusqu'au mois en cours, meme vide (Wilson, 03/12/2026 : « je ne peux pas changer de mois »)
    months, (y0, m0) = [], map(int, min(daily)[:7].split("-"))
    last = max(max(daily)[:7], today[:7])
    while f"{y0}-{m0:02d}" <= last:
        months.append(f"{y0}-{m0:02d}"); y0, m0 = (y0 + 1, 1) if m0 == 12 else (y0, m0 + 1)
    out = ""
    for k, ym in enumerate(months):
        y, m = int(ym[:4]), int(ym[5:])
        first = date(y, m, 1)
        n_days = ((date(y + m // 12, m % 12 + 1, 1)) - first).days
        tot = sum(v[0] for d, v in daily.items() if d.startswith(ym))
        dw = [v[0] for d, v in daily.items() if d.startswith(ym)]
        wins, losses = sum(x > 0.004 for x in dw), sum(x < -0.004 for x in dw)
        cells = '<i class="cal-x"></i>' * first.weekday()
        for dd in range(1, n_days + 1):
            iso = f"{ym}-{dd:02d}"
            v = daily.get(iso)
            cls = "cal-d" + (" cal-today" if iso == today else "")
            if v:
                cls += " cal-w" if v[0] > 0.004 else " cal-l" if v[0] < -0.004 else " cal-z"
                tip = f'{dd} {MOIS[m - 1]} : {_fmt(v[0], unit)} · {v[1]} pari{"s" if v[1] > 1 else ""}'
                cells += f'<span class="{cls}" title="{escape(tip)}"><b>{dd}</b><em>{_fmt(v[0], unit, True)}</em></span>'
            else:
                cells += f'<span class="{cls}"><b>{dd}</b></span>'
        last = k == len(months) - 1
        out += (f'<div class="cal-m{" on" if last else ""}"><div class="cal-top">'
                f'<button class="cal-nav" onclick="{NAV.format(d=-1)}"{" disabled" if k == 0 else ""} aria-label="Mois précédent">‹</button>'
                f'<span class="cal-t">{MOIS[m - 1].capitalize()} {y}</span>'
                f'<button class="cal-nav" onclick="{NAV.format(d=1)}"{" disabled" if last else ""} aria-label="Mois suivant">›</button>'
                f'<span class="cal-tot {"eb-acc" if tot >= 0 else "eb-neg"}">{_fmt(tot, unit)}</span></div>'
                + (f'<div class="cal-sub">{wins} jour{"s" if wins > 1 else ""} gagnant{"s" if wins > 1 else ""} · {losses} perdant'
                   f'{"s" if losses > 1 else ""}</div>' if dw else '<div class="cal-sub">aucun pari réglé ce mois-ci</div>') +
                '<div class="cal-g">' + "".join(f'<i class="cal-h">{j}</i>' for j in JOURS) + cells + '</div></div>')
    data = (f' data-src="{src}" data-unit="{escape(unit)}" data-daily="'
            + escape(json.dumps({d: [round(v[0], 2), v[1]] for d, v in sorted(daily.items())}, separators=(",", ":")))
            + '"') if src else ""
    return (f'<div class="eb-card cal"{data}><h3 class="eb-h">{title}' + (f' <small>{sub}</small>' if sub else "") + '</h3>'
            f'<div class="cal-wrap"><div class="cal-ms">{out}</div>{_side(daily, unit, today)}</div>'
            + (f'<p class="eb-note">{note}</p>' if note else "") + CSS + '</div>')


def _day_lab(iso):
    d = date.fromisoformat(iso)
    return f"{d.day} {MOIS[d.month - 1]}"


def _side(daily, unit, today):
    """Panneau a droite du calendrier (Wilson, 01/12/2026 : « optimiser l'espace a droite ») : bilan du jour, de la
    veille, de la semaine, du mois, meilleur / pire jour, serie en cours, moyenne."""
    t = date.fromisoformat(today)
    days = sorted(daily)

    def tile(lab, v, sub=""):
        if v is None:
            val, cls = "–", ""
        else:
            val, cls = _fmt(v, unit), (" eb-acc" if v > 0.004 else " eb-neg" if v < -0.004 else "")
        return (f'<div class="cal-st"><span>{lab}</span><b class="cal-sv{cls}">{val}</b>'
                + (f'<small>{sub}</small>' if sub else "") + '</div>')

    def span(d0, d1):
        ks = [d for d in days if d0 <= d <= d1]
        return (sum(daily[d][0] for d in ks), len(ks), sum(daily[d][1] for d in ks))

    def n_paris(n): return f'{n} pari{"s" if n > 1 else ""}'

    out = ""
    for lab, d in (("Aujourd’hui", t), ("Hier", t - timedelta(days=1))):
        v = daily.get(d.isoformat())
        out += tile(lab, v[0] if v else None, n_paris(v[1]) if v else "pas de pari réglé")
    g, nd, nb = span((t - timedelta(days=6)).isoformat(), today)
    out += tile("7 derniers jours", g if nd else None, f'{nd} jour{"s" if nd > 1 else ""} joué{"s" if nd > 1 else ""} · {n_paris(nb)}' if nd else "rien de réglé")
    g, nd, nb = span(today[:7] + "-01", today)
    out += tile(f"{MOIS[t.month - 1].capitalize()}", g if nd else None, f'{nd} jour{"s" if nd > 1 else ""} joué{"s" if nd > 1 else ""}' if nd else "pas encore de jour joué")
    best = max(days, key=lambda d: daily[d][0]); worst = min(days, key=lambda d: daily[d][0])
    out += tile("Meilleur jour", daily[best][0], _day_lab(best))
    out += tile("Pire jour", daily[worst][0], _day_lab(worst))
    # serie en cours : jours joues consecutifs de meme signe (en partant du dernier)
    sign = lambda x: 1 if x > 0.004 else -1 if x < -0.004 else 0
    last = sign(daily[days[-1]][0]); n = 0
    for d in reversed(days):
        if sign(daily[d][0]) != last or last == 0: break
        n += 1
    serie = (f'{n} jour{"s" if n > 1 else ""} gagnant{"s" if n > 1 else ""}' if last > 0
             else f'{n} jour{"s" if n > 1 else ""} perdant{"s" if n > 1 else ""}' if last < 0 else "dernier jour à zéro")
    cls = " eb-acc" if last > 0 else " eb-neg" if last < 0 else ""
    out += (f'<div class="cal-st"><span>Série en cours</span><b class="cal-sv{cls}">{serie}</b>'
            f'<small>jours joués d’affilée</small></div>')
    tot = sum(daily[d][0] for d in days)
    w = sum(daily[d][0] > 0.004 for d in days)
    out += tile("Moyenne par jour joué", tot / len(days), f'{w} gagnant{"s" if w > 1 else ""} sur {len(days)}')
    return f'<div class="cal-side">{out}</div>'


CSS = """<style>
.cal-top{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.cal-t{font-weight:700;font-size:16px;min-width:130px;text-align:center}
.cal-nav{background:var(--chip,rgba(148,163,184,.12));border:0;color:var(--tx);border-radius:8px;width:30px;height:30px;
  font-size:18px;cursor:pointer}
.cal-nav[disabled]{opacity:.3;cursor:default}
.cal-tot{margin-left:auto;font-weight:800;font-size:17px}
.cal-sub{font-size:12.5px;color:var(--mu);margin:4px 0 8px}
.cal-wrap{display:flex;flex-wrap:wrap;gap:14px 22px;align-items:flex-start}
.cal-ms{flex:1 1 420px;max-width:640px;min-width:0}
.cal-side{flex:1 1 300px;display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;align-content:start;
  margin-top:38px}
.cal-st{background:var(--chip,rgba(148,163,184,.07));border-radius:10px;padding:10px 12px;display:flex;flex-direction:column;
  gap:3px;min-width:0}
.cal-st span{font-size:12px;color:var(--mu)}
.cal-sv{font-size:18px;font-weight:800;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.cal-st small{font-size:11.5px;color:var(--mu)}
.cal-m{display:none}.cal-m.on{display:block}
.cal-g{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:5px}
.cal-h{font-style:normal;text-align:center;font-size:12px;color:var(--mu);padding-bottom:2px}
.cal-d{display:flex;flex-direction:column;align-items:center;justify-content:center;min-height:52px;border-radius:9px;
  background:var(--chip,rgba(148,163,184,.07));font-size:13px;padding:3px 1px;overflow:hidden}
.cal-d b{font-weight:700}
.cal-d em{font-style:normal;font-weight:800;font-size:12px;white-space:nowrap}
.cal-w{background:rgba(74,222,128,.22);border:1px solid rgba(74,222,128,.55)}
.cal-l{background:rgba(248,113,113,.22);border:1px solid rgba(248,113,113,.55)}
.cal-z{border:1px solid rgba(148,163,184,.45)}
.cal-today{outline:2px solid var(--acc);outline-offset:1px}
@media(max-width:760px){.cal-side{margin-top:0}}
@media(max-width:480px){.cal-sv{font-size:16px}.cal-d{min-height:44px;font-size:12px}.cal-d em{font-size:10.5px}.cal-g{gap:3px}}
</style>"""


def picks_daily(sport):
    """{jour: (unites, n)} des picks envoyes (onglet Picks / Telegram), 1 u par pick a la cote prise."""
    import picks_du_jour as PJ
    if sport in ("nba", "nhl"):   # NHL : meme nuit americaine que la NBA (07/12/2026)
        from nba_sim_bilan import night_of as day
    else:
        from foot_sim_bilan import day_of as day
    out = {}
    for p in PJ.load()["picks"]:
        if p.get("sport") != sport or p.get("result") not in ("win", "loss", "push"): continue
        d = day(p["ko"])
        u, n = out.get(d, (0.0, 0))
        out[d] = (u + p.get("units", 0) / (p.get("stake") or 1), n + 1)
    return out


def bank_daily(state):
    """{jour: (gain en euros, n)} des paris regles des defis (jour du match)."""
    out = {}
    for b in state.get("bets") or []:
        if b.get("challenge") is None or b["status"] not in ("won", "lost", "void"): continue
        d = b.get("day") or b["placed_at"][:10]
        g, n = out.get(d, (0.0, 0))
        out[d] = (g + b.get("pnl", 0.0), n + 1)
    return out
