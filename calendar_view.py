"""
calendar_view.py — Calendrier mensuel du bilan jour par jour (Wilson, 01/12/2026 : « j'aime beaucoup la façon de voir le
bilan du jour, de la veille »). Un mois à la fois (flèches ‹ ›), chaque jour en vert (gagnant) ou rouge (perdant), total
du mois en haut. Sert aux Bankroll IA (en euros) et aux historiques des picks (en unités).

Pas de script global : les flèches portent leur propre code (les fragments rechargés par innerHTML n'exécutent pas les
<script>), et pas de style= en ligne (optimize_html les fige en classes dans index.html).
"""
from datetime import date, datetime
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
    return (f"{v:+.1f}" if short else f"{v:+.2f}").replace(".", ",").replace("-", "−") + " u"


def card(daily, unit="u", title="Calendrier", sub="", note="", today=None):
    """daily : {"AAAA-MM-JJ": (gain, nombre de paris)} ; renvoie une carte HTML (vide si aucune donnee)."""
    daily = {d: v for d, v in daily.items() if v and v[1]}
    if not daily: return ""
    today = today or date.today().isoformat()
    months = sorted({d[:7] for d in daily})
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
                f'<div class="cal-sub">{wins} jour{"s" if wins > 1 else ""} gagnant{"s" if wins > 1 else ""} · {losses} perdant'
                f'{"s" if losses > 1 else ""}</div>'
                '<div class="cal-g">' + "".join(f'<i class="cal-h">{j}</i>' for j in JOURS) + cells + '</div></div>')
    return (f'<div class="eb-card cal"><h3 class="eb-h">{title}' + (f' <small>{sub}</small>' if sub else "") + '</h3>'
            + out + (f'<p class="eb-note">{note}</p>' if note else "") + CSS + '</div>')


CSS = """<style>
.cal-top{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.cal-t{font-weight:700;font-size:16px;min-width:130px;text-align:center}
.cal-nav{background:var(--chip,rgba(148,163,184,.12));border:0;color:var(--tx);border-radius:8px;width:30px;height:30px;
  font-size:18px;cursor:pointer}
.cal-nav[disabled]{opacity:.3;cursor:default}
.cal-tot{margin-left:auto;font-weight:800;font-size:17px}
.cal-sub{font-size:12.5px;color:var(--mu);margin:4px 0 8px}
.cal-m{display:none;max-width:640px}.cal-m.on{display:block}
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
@media(max-width:480px){.cal-d{min-height:44px;font-size:12px}.cal-d em{font-size:10.5px}.cal-g{gap:3px}}
</style>"""


def picks_daily(sport):
    """{jour: (unites, n)} des picks envoyes (onglet Picks / Telegram), 1 u par pick a la cote prise."""
    import picks_du_jour as PJ
    if sport == "nba":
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
