"""
hockey_site.py — Section 🏒 Hockey du site (Wilson, 07/12/2026 : « vas-y pour le hockey, rajoute juste les picks avec un
suivi comme foot / basket »). Deux vues, comme les sections foot / basket :

    Matchs › Hockey › Picks       picks du jour du palier 🏒 (picks_du_jour.hockey_picks) + matchs NHL cotes
    Bilan  › Hockey › Historique  bilan du palier, calendrier jour par jour (src « picks-nhl »), picks par nuit

Pas de simulation ni d'analyse NHL : les probabilites sont celles des cotes DraftKings sans leur marge (espn_nhl_odds,
ESPN gratuit : aucun credit The Odds API). Fragment hockey.html publie par la veille (nba_live.publish) ; site_nav.py le
charge a la premiere ouverture de l'onglet (aucune copie dans index.html : rien a changer dans generate_site).
Pas de style= en ligne (optimize_html les fige en classes dans index.html).
"""
import html
import os
from datetime import datetime, timedelta, timezone

import picks_du_jour as PJ

FRAGMENT = "hockey.html"
try:
    from zoneinfo import ZoneInfo
    TZ = ZoneInfo("Europe/Paris")
except Exception:
    TZ = timezone(timedelta(hours=1))
JOURS = ["lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim."]
RESULT = {"win": ("acc", "Gagné"), "loss": ("neg", "Perdu"), "push": ("", "Remboursé")}


def _e(s):
    return html.escape(str(s if s is not None else ""))


def _fr(x, d=2):
    return f"{x:.{d}f}".replace(".", ",")


def _u(x):
    return (f"{x:+.2f}".replace(".", ",").replace("-", "−")) + " €"


def _t(iso):
    return datetime.fromisoformat(str(iso).replace("Z", "+00:00"))


def _when(iso):
    d = _t(iso).astimezone(TZ)
    return f"{JOURS[d.weekday()]} {d:%H:%M}"


# ─── Vue Picks ───────────────────────────────────────────────────────────────
def _games_card(now):
    """Matchs NHL cotes des 36 h : probabilites sans marge (vainqueur, total), pour situer les picks."""
    try:
        import espn_nhl_odds as NHL
        games = sorted(NHL.fair_entries().values(), key=lambda v: v["commence"])
    except Exception as e:
        print(f"  [!] hockey, matchs : {type(e).__name__}: {e}")
        games = []
    rows = ""
    for v in games:
        L = dict(v.get("lines") or [])
        ph, pa = L.get(f"Victoire {v['home']}"), L.get(f"Victoire {v['away']}")
        tot = next(((lab, fo) for lab, fo in L.items() if lab.startswith("Plus de")), None)
        rows += (f'<tr><td class="n eb-dim">{_when(v["commence"])}</td><td><b>{_e(v["home"])} - {_e(v["away"])}</b></td>'
                 f'<td class="n">{round(100 / ph) if ph else "–"} %</td><td class="n">{round(100 / pa) if pa else "–"} %</td>'
                 + (f'<td>{_e(tot[0][len("Plus de "):].replace(".", ","))} : plus {round(100 / tot[1])} %</td>' if tot else "<td>–</td>") + '</tr>')
    if not rows:
        return ('<div class="eb-card"><h3 class="eb-h">Matchs NHL</h3><div class="eb-empty">Aucun match NHL coté dans les '
                '36 prochaines heures.</div></div>')
    return ('<div class="eb-card"><h3 class="eb-h">Matchs NHL <small>36 prochaines heures · probabilités DraftKings sans '
            'la marge · prolongation et tirs au but compris</small></h3><div class="eb-scroll"><table class="eb-tbl eb-cards">'
            '<tr><th>Heure</th><th>Match (domicile - extérieur)</th><th>Victoire dom.</th><th>Victoire ext.</th><th>Total de buts</th></tr>'
            f'{rows}</table></div></div>')


def _picks_view(now):
    import site_today
    rule = (f'<div class="eb-card"><h3 class="eb-h">Comment sont choisis les picks hockey</h3><p class="eb-note">'
            f'Pas de simulation hockey : la probabilité vient de la cote DraftKings dont on retire la marge. Je garde les issues '
            f'gagnées au moins {round(100 * PJ.HOCKEY_MIN_P)} % du temps, à une cote d’au moins {_fr(PJ.HOCKEY_MIN_ODDS)}, '
            f'un pari par match, {PJ.HOCKEY_MAX} au plus par soir, mise {f'{PJ.STAKE["hockey"]:g}'.replace('.', ',')} € (celle du palier Complément). Ce n’est pas de la value : '
            'chaque pari coûte la marge DraftKings (environ 4 %), davantage en France. Le bilan '
            '(Bilan › Hockey) dira si ça vaut la peine d’aller plus loin.</p></div>')
    return site_today.picks_table("nhl") + _games_card(now) + rule


# ─── Vue Historique ──────────────────────────────────────────────────────────
def _why(p):
    try:
        from foot_sim_site import _pick_why
        return _pick_why(p)
    except Exception:
        return ""


def _hist_view():
    from nba_sim_bilan import night_of
    picks = [p for p in PJ.load()["picks"] if p.get("sport") == "nhl"]
    s = PJ.stats(("hockey",))
    if s:
        head = (f'<div class="eb-card"><h3 class="eb-h">Bilan des picks hockey <small>depuis le {s["since"][8:]}/{s["since"][5:7]}'
                f'</small></h3><p class="eb-note"><b>{s["w"]}-{s["n"] - s["w"]}</b> · '
                f'<b class="{"eb-acc" if s["units"] >= 0 else "eb-neg"}">{_u(s["units"])}</b> (ROI {100 * s["roi"]:+.0f} %) à la cote '
                f'DraftKings' + (f' · au prix français estimé {_u(s["units_fr"])} (ROI {100 * s["roi_fr"]:+.0f} %)'
                                 if s["units_fr"] != s["units"] else "")
                + (f' · CLV moyenne {f"{100 * s['clv']:+.1f}".replace(".", ",")} % sur {s["clv_n"]}' if s.get("clv") is not None else "")
                + '.</p></div>')
    else:
        head = ('<div class="eb-card"><h3 class="eb-h">Bilan des picks hockey</h3><div class="eb-empty">'
                + ('Premiers picks en attente de leur résultat : le bilan s’affiche au premier match réglé.' if picks else
                   'Premiers picks hockey avec la sélection de 20 h (canal Telegram) : le bilan démarre au premier match réglé.')
                + '</div></div>')
    cal = ""
    try:
        import calendar_view as CV
        cal = CV.card(CV.picks_daily("nhl"), "u", "Picks hockey, nuit par nuit",
                      "gain ou perte des picks réglés, 1 € par pick à la cote prise", src="picks-nhl")
    except Exception as e:
        print(f"  [!] hockey, calendrier : {type(e).__name__}: {e}")
    by = {}
    for p in picks:
        by.setdefault(night_of(p["ko"]), []).append(p)
    cards = ""
    for d in sorted(by, reverse=True)[:14]:
        dt = datetime.strptime(d, "%Y-%m-%d")
        L = sorted(by[d], key=lambda p: (p["ko"], p["match"]))
        u = sum(p.get("units", 0) for p in L if p.get("result"))
        rows = ""
        for p in L:
            cls, lab = RESULT.get(p.get("result"), ("", "En attente"))
            last = 1 / p["last_p"] if p.get("last_p") else None
            sc = p.get("score")
            rows += (f'<tr><td><b>{_e(p["match"])}</b></td><td><b>{_e(p["label"])}</b></td>'
                     f'<td class="n"><b>{_fr(p["price"])}</b>' + (f'<span class="eb-dim"> → {_fr(last)}</span>' if last else "")
                     + f'</td><td class="n">{round(100 * p["p"])} %</td>'
                     f'<td class="n">{f"<b>{sc[0]}-{sc[1]}</b>" if sc else "–"}</td>'
                     f'<td><span class="eb-tag {cls}">{lab}</span></td><td class="eb-cause">{_e(_why(p))}</td></tr>')
        done = [p for p in L if p.get("result")]
        cards += (f'<div class="eb-card"><h3 class="eb-h">Nuit du {JOURS[dt.weekday()]} {dt:%d/%m} <small>'
                  + (f'{sum(p["result"] == "win" for p in done)}-{sum(p["result"] == "loss" for p in done)} · {_u(u)}'
                     if done else "en attente") + '</small></h3><div class="eb-scroll"><table class="eb-tbl eb-cards"><tr>'
                  '<th>Match (domicile - extérieur)</th><th>Pari</th><th>Cote prise</th><th>Gagné</th><th>Score</th><th>Résultat</th>'
                  f'<th>Explication</th></tr>{rows}</table></div></div>')
    note = ('<p class="eb-note">Cote prise = DraftKings au moment de la sélection de 20 h ; → cote juste (sans marge) juste '
            'avant le match. Score final ESPN, prolongation et tirs au but compris (comme DraftKings).</p>')
    return head + cal + cards + (note if cards else "")


def build_section(now=None):
    now = now or datetime.now(timezone.utc)
    try:
        pv = _picks_view(now)
    except Exception as e:
        print(f"  [!] hockey, vue picks : {type(e).__name__}: {e}")
        pv = '<div class="eb-card eb-empty">Picks hockey indisponibles.</div>'
    try:
        hv = _hist_view()
    except Exception as e:
        print(f"  [!] hockey, historique : {type(e).__name__}: {e}")
        hv = '<div class="eb-card eb-empty">Historique hockey indisponible.</div>'
    body = (f'<div class="eb eb-view on" data-view="picks" data-eb="hkpick">{pv}</div>'
            f'<div class="eb eb-view" data-view="hist" data-eb="hkhist">{hv}</div>')
    # version = empreinte du contenu : le fichier ne change (et n'est republie) que si un pick ou un resultat change
    import hashlib
    return f'<!--hockey:{hashlib.sha1(body.encode("utf-8")).hexdigest()[:12]}-->' + body


def write_fragment(sec=None):
    # construire AVANT d'ouvrir le fichier, puis remplacer d'un coup (meme garde que foot_sim_site)
    sec = sec if sec is not None else build_section()
    if not sec: raise ValueError("fragment vide : page precedente conservee")
    tmp = FRAGMENT + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(sec)
    os.replace(tmp, FRAGMENT)


if __name__ == "__main__":
    write_fragment()
    print(f"{FRAGMENT} ecrit")
