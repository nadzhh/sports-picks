"""
ia_duel_site.py — Section « 🥊 Duel des IA » (Bilan › Σ Tous › Duel des IA), Wilson 07/12/2026 : la meme demande de
picks envoyee chaque jour a Perplexity, ChatGPT, Grok et Gemini (ia_duel.py, Playwright sur son PC), pour voir
laquelle performe le mieux.

Fragment duel.html charge par site_nav.py a la premiere ouverture (comme hockey.html) : rien dans index.html.
Pas de style= en ligne (optimize_html les fige en classes dans index.html).

Mesures, par IA, sur les paris regles par l'arbitre (Claude, hors concours) :
- reussite reelle contre reussite annoncee (moyenne des p) : une IA honnete a les deux proches ;
- Brier (moyenne de (p - resultat)^2, 0 = parfait, 0,25 = pile ou face a 50 %) : juge les probabilites ;
- unites a 1 u par pari, a la cote ANNONCEE par l'IA (non verifiee : elle peut l'inventer).
"""
import hashlib
import html
import json
import os
from datetime import datetime

_ROOT = os.path.dirname(os.path.abspath(__file__))
FRAGMENT = os.path.join(_ROOT, "duel.html")
DATA = os.path.join(_ROOT, "data", "ia_duel.json")
NAMES = {"perplexity": "Perplexity", "chatgpt": "ChatGPT", "grok": "Grok", "gemini": "Gemini"}
JOURS = ["lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim."]
RES = {"gagne": ("acc", "Gagné"), "perdu": ("neg", "Perdu"), "rembourse": ("", "Remboursé"),
       "non_regle": ("", "Non réglé"), None: ("", "En attente")}
SPORT = {"foot": "⚽", "nba": "🏀", "nhl": "🏒"}


def _e(s):
    return html.escape(str(s if s is not None else ""))


def _fr(x, d=2):
    return f"{x:.{d}f}".replace(".", ",")


def _u(x):
    return f"{x:+.2f}".replace(".", ",").replace("-", "−") + " u"


def _odds(p):
    return p.get("cote_trouvee") or p.get("cote_minimale")


def load():
    if not os.path.exists(DATA):
        return {"runs": []}
    with open(DATA, encoding="utf-8") as f:
        return json.load(f)


def stats(runs):
    by = {}
    for r in runs:
        s = by.setdefault(r["ia"], {"jours": 0, "absent": 0, "picks": 0, "w": 0, "l": 0, "psum": 0.0, "brier": 0.0,
                                    "units": 0.0, "pend": 0, "web": 0})
        s["jours"] += 1
        s["absent"] += r["status"] != "ok"
        s["web"] += bool(r.get("recherche_web"))
        for p in r["picks"]:
            s["picks"] += 1
            res = p.get("resultat")
            if res is None:
                s["pend"] += 1
            if res not in ("gagne", "perdu"):
                continue
            won = res == "gagne"
            s["w" if won else "l"] += 1
            pp = p.get("p") or 0.5
            s["psum"] += pp
            s["brier"] += (pp - won) ** 2
            o = _odds(p)
            s["units"] += (o - 1) if (won and o) else (0 if won else -1)
    for s in by.values():
        n = s["w"] + s["l"]
        s["n"] = n
        s["hit"] = s["w"] / n if n else None
        s["exp"] = s["psum"] / n if n else None
        s["brier_m"] = s["brier"] / n if n else None
        s["roi"] = s["units"] / n if n else None
    return by


def _ranking(runs):
    st = stats(runs)
    if not st:
        return ('<div class="eb-card"><h3 class="eb-h">🥊 Duel des IA</h3><div class="eb-empty">Premier duel en préparation : '
                'les IA sont interrogées chaque jour à 17:00.</div></div>')
    order = sorted(st.items(), key=lambda kv: (kv[1]["brier_m"] is None, kv[1]["brier_m"] or 0, -(kv[1]["units"])))
    rows = ""
    for rank, (ia, s) in enumerate(order, 1):
        rows += (f'<tr><td class="n">{rank}</td><td><b>{_e(NAMES.get(ia, ia))}</b></td>'
                 f'<td class="n">{s["jours"] - s["absent"]}/{s["jours"]}</td><td class="n">{s["picks"]}</td>'
                 f'<td class="n">{s["w"]}-{s["l"]}' + (f' <span class="eb-dim">({s["pend"]} en attente)</span>' if s["pend"] else "") + '</td>'
                 f'<td class="n">{f"{round(100 * s["hit"])} %" if s["hit"] is not None else "–"}</td>'
                 f'<td class="n">{f"{round(100 * s["exp"])} %" if s["exp"] is not None else "–"}</td>'
                 f'<td class="n">{_fr(s["brier_m"], 3) if s["brier_m"] is not None else "–"}</td>'
                 f'<td class="n"><b class="{"eb-acc" if s["units"] >= 0 else "eb-neg"}">{_u(s["units"])}</b></td></tr>')
    n_tot = sum(s["n"] for s in st.values())
    warn = ("" if n_tot >= 300 else
            f'<p class="eb-note">⚠ Seulement {n_tot} pari(s) réglé(s) au total : à ce stade le classement relève surtout du hasard. '
            'Il faut environ 100 paris réglés par IA (3 à 6 mois) avant de conclure.</p>')
    return ('<div class="eb-card"><h3 class="eb-h">🥊 Duel des IA <small>Perplexity · ChatGPT · Grok · Gemini — même demande, '
            'chaque jour à 17:00</small></h3><div class="eb-scroll"><table class="eb-tbl eb-cards"><tr><th>#</th><th>IA</th>'
            '<th>Jours présents</th><th>Paris</th><th>Bilan</th><th>Réussite</th><th>Annoncée</th><th>Brier</th>'
            f'<th>Unités</th></tr>{rows}</table></div>{warn}<p class="eb-note">Classement au <b>Brier</b> (qualité des '
            'probabilités annoncées : 0 = parfait, 0,25 = une pièce à 50 %), puis aux unités. <b>Réussite</b> réelle contre '
            '<b>annoncée</b> (moyenne des probabilités de l’IA) : une IA trop sûre d’elle annonce bien plus qu’elle ne gagne. '
            'Unités : 1 u par pari à la cote annoncée par l’IA, non vérifiée. Paris réglés par un arbitre hors concours '
            '(Claude, recherche web), avec la preuve et la source.</p></div>')


def _pick_rows(r, show_result=True):
    rows = ""
    for p in r["picks"]:
        cls, lab = RES.get(p.get("resultat"), ("", p.get("resultat") or "En attente"))
        o = p.get("cote_trouvee")
        proof = _e(p.get("constat") or "")
        if p.get("source"):
            proof += f' <a href="{_e(p["source"])}" target="_blank" rel="noopener">source</a>'
        rows += (f'<tr><td class="n eb-dim">{_e(p.get("heure_paris") or "–")}</td><td>{SPORT.get(p.get("sport"), "")} '
                 f'{_e(p.get("match"))}</td><td><b>{_e(p.get("pari") or " ".join(str(x) for x in (p.get("joueur"), p.get("marche"), p.get("selection"), p.get("ligne")) if x))}</b></td>'
                 f'<td class="n">{round(100 * p["p"]) if p.get("p") else "–"} %</td>'
                 f'<td class="n">{_fr(p["cote_minimale"]) if p.get("cote_minimale") else "–"}</td>'
                 f'<td class="n">{_fr(o) if o else "–"}' + (f' <span class="eb-dim">{_e(p.get("source_cote"))}</span>' if o and p.get("source_cote") else "")
                 + f'</td><td>{_e(p.get("confiance") or "")}</td>'
                 + (f'<td><span class="eb-tag {cls}">{lab}</span></td><td class="eb-cause">{proof}</td>' if show_result else "")
                 + '</tr>')
    return rows


def _day_card(day, runs, title):
    dt = datetime.strptime(day, "%Y-%m-%d")
    body = ""
    for r in sorted(runs, key=lambda r: list(NAMES).index(r["ia"]) if r["ia"] in NAMES else 9):
        name = _e(NAMES.get(r["ia"], r["ia"]))
        raw = f' · <a href="{_e(r["raw"])}" target="_blank" rel="noopener">réponse complète</a>' if r.get("raw") else ""
        if r["status"] == "absente":
            body += f'<p class="eb-note"><b>{name}</b> : absente ce jour-là (page bloquée ou modifiée).</p>'
            continue
        if r["status"] == "sans_json":
            body += f'<p class="eb-note"><b>{name}</b> : a répondu sans la liste de paris exploitable{raw}.</p>'
            continue
        if not r["picks"]:
            body += (f'<p class="eb-note"><b>{name}</b> : aucun pari retenu ({r.get("matchs_analyses") or "?"} matchs '
                     f'analysés){raw}.</p>')
            continue
        done = [p for p in r["picks"] if p.get("resultat") in ("gagne", "perdu")]
        head = (f'{sum(p["resultat"] == "gagne" for p in done)}-{sum(p["resultat"] == "perdu" for p in done)}'
                if done else "en attente")
        body += (f'<h4 class="eb-h">{name} <small>{len(r["picks"])} pari(s) · {head} · '
                 f'{r.get("matchs_analyses") or "?"} matchs analysés{raw}</small></h4>'
                 '<div class="eb-scroll"><table class="eb-tbl eb-cards"><tr><th>Heure</th><th>Match</th><th>Pari</th>'
                 '<th>Proba</th><th>Cote mini</th><th>Cote vue</th><th>Confiance</th><th>Résultat</th><th>Preuve</th></tr>'
                 f'{_pick_rows(r)}</table></div>')
    return f'<div class="eb-card"><h3 class="eb-h">{title} {JOURS[dt.weekday()]} {dt:%d/%m}</h3>{body}</div>'


def build_section():
    runs = load()["runs"]
    days = sorted({r["date"] for r in runs}, reverse=True)
    out = _ranking(runs)
    for i, d in enumerate(days[:14]):
        out += _day_card(d, [r for r in runs if r["date"] == d], "Paris du jour —" if i == 0 else "Paris du")
    out += ('<p class="eb-note">Cote mini = 1,08 / probabilité annoncée : ne jouer que si la cote Winamax est au moins égale. '
            'Chaque IA reçoit la même demande (recherche web obligatoire, foot Top 5 + C1/C3, NBA et NHL de la nuit '
            'suivante, 5 paris au plus) via son site, sans compte payant.</p>')
    body = f'<div class="eb">{out}</div>'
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
    print(f"{FRAGMENT} ecrit")
