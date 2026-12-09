"""Tirs / tirs cadres : coter les lignes Betclic avec notre simulation, puis verifier apres les matchs.

Wilson, 09/12/2026 : « voici quelques exemples Betclic pour que tu adaptes les cotes, cela devrait te permettre de
coter une stat tirs ; ca sert a rien de me proposer des lignes trop basses ». Les cotes sont relevees a la main
(captures) dans data/betclic_shots.json : Betclic bloque les scripts.

Modele (mesure du 09/12 sur 550 equipes-matchs relies a ESPN) : moyenne = simulation x 1,068 (tirs) / x 1,039
(tirs cadres) ; loi binomiale negative (k = 19 tirs, 75 tirs cadres) ; correlation entre les deux equipes -0,15.
Avant d'etre utile, c'est la MARGE Betclic qu'il faut battre : ~15 % sur ces marches (1,75 / 1,72 au milieu).
Comme le signal de la simulation est moyen (correlation 0,50 avec les tirs reels), la probabilite retenue est a
mi-chemin entre la cote Betclic (marge retiree) et le modele. AUCUN avantage n'est prouve tant que le suivi
(verify) n'a pas assez de lignes.

    python shots_lab.py            # cotes du jour (lignes a 1,60 et plus)
    python shots_lab.py verify     # apres les matchs : nos probabilites contre les tirs reels (ESPN)
"""
import json
import math
import sys
from pathlib import Path

QUOTES = Path("data/betclic_shots.json")
SIM = Path("data/foot_sim.json")
LEVEL = {"sh": 1.068, "so": 1.039}
K = {"sh": 19.1, "so": 74.8}
RHO = {"sh": -0.15, "so": -0.11}
MARGIN = 0.15
BLEND = 0.5
MIN_ODDS = 1.60
MIN_EV = 0.03


def _nb_cdf(y, mu, k):
    """P(Y <= y), binomiale negative de moyenne mu et de forme k (k tres grand : Poisson)."""
    if y < 0:
        return 0.0
    if k > 1e5:
        return sum(math.exp(-mu + i * math.log(mu) - math.lgamma(i + 1)) for i in range(int(y) + 1))
    p = k / (k + mu)
    return sum(math.exp(math.lgamma(i + k) - math.lgamma(k) - math.lgamma(i + 1) + k * math.log(p) + i * math.log(1 - p))
               for i in range(int(y) + 1))


def dist(sim_game):
    """{marche: (moyenne, k)} pour home/away/tot, tirs (sh) et tirs cadres (so)."""
    sh = sim_game["shots"]
    out = {}
    for j, m in ((0, "sh"), (1, "so")):
        mh, ma = sh["home"][j] * LEVEL[m], sh["away"][j] * LEVEL[m]
        vh, va = mh + mh * mh / K[m], ma + ma * ma / K[m]
        out[f"home_{m}"], out[f"away_{m}"] = (mh, K[m]), (ma, K[m])
        mt = mh + ma
        vt = vh + va + 2 * RHO[m] * math.sqrt(vh * va)
        out[f"tot_{m}"] = (mt, mt * mt / (vt - mt) if vt > mt else 1e9)
    return out


def p_over(mu, k, line):
    return 1 - _nb_cdf(math.floor(line), mu, k)


def _same(a, b):
    import difflib
    return difflib.SequenceMatcher(None, a.lower(), b.lower()).ratio()


def _sim_for(q, games):
    best, bs = None, 0.0
    for g in games:
        h = (g.get("home") or {}).get("name") if isinstance(g.get("home"), dict) else g.get("home")
        a = (g.get("away") or {}).get("name") if isinstance(g.get("away"), dict) else g.get("away")
        qh, qa = q["match"].split(" - ", 1)
        sc = _same(qh, h or "") + _same(qa, a or "")
        if sc > bs and str(g.get("ko", ""))[:10] == q["day"]:
            best, bs = g, sc
    return best if bs > 1.2 else None


def price(day=None):
    Q = json.loads(QUOTES.read_text(encoding="utf-8"))["quotes"]
    games = json.loads(SIM.read_text(encoding="utf-8")).get("games") or []
    rows = []
    for q in Q:
        if day and q["day"] != day:
            continue
        g = _sim_for(q, games)
        if not g or not g.get("shots"):
            continue
        d = dist(g)
        for mk, lines in q.items():
            if mk not in d:
                continue
            mu, k = d[mk]
            both = {L: (o, u) for L, o, u in lines if o and u}
            for L, o_over, o_under in lines:
                pm = p_over(mu, k, L)
                for side, o in (("plus", o_over), ("moins", o_under)):
                    if not o:
                        continue
                    if L in both:
                        a, b = 1 / both[L][0], 1 / both[L][1]
                        fair = (a if side == "plus" else b) / (a + b)
                    else:
                        fair = (1 / o) / (1 + MARGIN)
                    model = pm if side == "plus" else 1 - pm
                    p = fair + BLEND * (model - fair)
                    rows.append({"match": q["match"], "ko": q["ko"], "market": mk, "side": side, "line": L, "odds": o,
                                 "mean": round(mu, 1), "p_model": round(model, 3), "p_betclic": round(fair, 3),
                                 "p": round(p, 3), "ev": round(p * o - 1, 3)})
    return rows


LAB = {"home_sh": "tirs {h}", "away_sh": "tirs {a}", "tot_sh": "tirs du match", "home_so": "tirs cadrés {h}",
       "away_so": "tirs cadrés {a}", "tot_so": "tirs cadrés du match"}


def label(r):
    h, a = r["match"].split(" - ", 1)
    return f"{LAB[r['market']].format(h=h, a=a)} : {r['side']} de {str(r['line']).replace('.', ',')}"


# ---- « Betclic virtuel » (09/12/2026, Wilson : les captures servent a « trouver plus facilement les lignes de tirs
# par rapport au match et les cotes », pas a sortir un pick) ----
# Mesure sur 160 cotes Betclic (6 matchs) : Betclic vise la MEME moyenne que notre simulation corrigee (pente 1,00 ;
# +0,33 tir, +0,09 tir cadre), suppose des tirs plus disperses que la realite (forme 10, contre 19 / 75 reels) et prend
# ~15 % de marge, un peu plus sur les petites probabilites. Paliers : tirs du match +-3 autour du centre, tirs d'une
# equipe -2 / +3, tirs cadres de 1 en 1 (Betclic). Ici : un palier par tir autour de floor(moyenne) + 0,5 (voir STEPS). Cotes jouables (1,50-2,20) retrouvees a 0,16 pres en moyenne.
# A moyenne egale, aucune tranche de cote n'est gagnante (-10 a -20 %) : un avantage ne peut venir que d'un desaccord
# sur la moyenne.
B_OFF = {"sh": 0.33, "so": 0.09}
B_K = {"sh": 10.0, "so": 10.0}
B_A = {"sh": 0.2, "so": 0.1}
STEPS = {"tot_sh": (-2, -1, 0, 1, 2), "home_sh": (-2, -1, 0, 1, 2), "away_sh": (-2, -1, 0, 1, 2),
         "tot_so": (-2, -1, 0, 1), "home_so": (-2, -1, 0, 1), "away_so": (-2, -1, 0, 1)}
# Placement mesure sur les captures : tirs cadres, 37 paliers sur 38 ; tirs, notre moyenne s'ecarte d'environ un tir de
# celle de Betclic pour des paliers espaces de 3 -> un palier par tir sur +-2 : TOUS les paliers jouables (1,60-2,30)
# des captures sont dans la liste (5/5 match, 9/9 equipe). Les paliers extremes (1,20 / 2,90) n'y sont pas : voulu.
SHOW_ODDS = (1.25, 2.60)      # cote ATTENDUE : la vraie cote Betclic peut etre jouable (1,85 sur -27,5 Arsenal-Real) alors que la notre est basse


def betclic_odds(p, typ):
    """Cote Betclic estimee d'une issue de probabilite p (marge ~15 %, plus forte sur les petites probabilites)."""
    p = min(max(p, 0.02), 0.98)
    return round(max(1.01, 1 / (p * (1.15 + B_A[typ] * (0.5 - p)))), 2)


def ladder(sim_game):
    """{marche: [(ligne, {"plus": (p_reelle, cote_betclic_estimee), "moins": (...)}), ...]} aux paliers Betclic."""
    d = dist(sim_game)
    out = {}
    for mk, (mu, k) in d.items():
        typ = mk[-2:]
        mu_b = mu + B_OFF[typ]
        kb = B_K[typ] * (2 if mk.startswith("tot") else 1)
        centre = math.floor(mu_b) + 0.5
        rows = []
        for st in STEPS[mk]:
            line = centre + st
            if line < 0.5:
                continue
            pr = p_over(mu, k, line)          # probabilite REELLE (dispersion mesuree sur les vrais tirs)
            pb = p_over(mu_b, kb, line)       # probabilite que Betclic a en tete
            rows.append((line, {"plus": (round(pr, 3), betclic_odds(pb, typ)),
                                "moins": (round(1 - pr, 3), betclic_odds(1 - pb, typ))}))
        out[mk] = rows
    return out


def _actual(q):
    """Tirs et tirs cadres reels (ESPN) du match cote, ou None s'il n'est pas termine."""
    import urllib.request
    from datetime import datetime, timedelta
    get = lambda u: json.loads(urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0"}),
                                                       timeout=30).read())
    qh, qa = q["match"].split(" - ", 1)
    for slug in ("uefa.champions", "uefa.europa", "eng.1", "esp.1", "ger.1", "ita.1", "fra.1"):
        for d in {q["day"].replace("-", ""), (datetime.strptime(q["day"], "%Y-%m-%d") - timedelta(days=1)).strftime("%Y%m%d")}:
            for e in get(f"https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/scoreboard?dates={d}").get("events") or []:
                c = (e.get("competitions") or [{}])[0]
                t = {x.get("homeAway"): (x.get("team") or {}).get("displayName", "") for x in c.get("competitors") or []}
                if _same(qh, t.get("home", "")) + _same(qa, t.get("away", "")) < 1.2:
                    continue
                if ((e.get("status") or {}).get("type") or {}).get("state") != "post":
                    return None
                sm = get(f"https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/summary?event={e['id']}")
                st = {x.get("homeAway"): {y["name"]: y.get("displayValue") for y in x.get("statistics") or []}
                      for x in (sm.get("boxscore") or {}).get("teams") or []}
                try:
                    h = (float(st["home"]["totalShots"]), float(st["home"]["shotsOnTarget"]))
                    a = (float(st["away"]["totalShots"]), float(st["away"]["shotsOnTarget"]))
                except (KeyError, ValueError, TypeError):
                    return None
                return {"home_sh": h[0], "away_sh": a[0], "tot_sh": h[0] + a[0],
                        "home_so": h[1], "away_so": a[1], "tot_so": h[1] + a[1]}
    return None


def verify():
    """Chaque ligne cotee (cote du cote « plus ») : notre probabilite, celle de Betclic (marge retiree), le resultat.
    Score de Brier cumule : le modele n'apporte quelque chose que s'il bat Betclic sur beaucoup de lignes."""
    Q = json.loads(QUOTES.read_text(encoding="utf-8"))["quotes"]
    rows = [r for r in price() if r["side"] == "plus"]
    acts = {}
    for q in Q:
        acts[q["match"]] = _actual(q)
    done = [(r, acts[r["match"]][r["market"]] > r["line"]) for r in rows if acts.get(r["match"])]
    if not done:
        print("aucun match termine"); return
    n = len(done)
    bm = sum((r["p_model"] - y) ** 2 for r, y in done) / n
    bb = sum((r["p_betclic"] - y) ** 2 for r, y in done) / n
    print(f"{n} lignes sur {len({r['match'] for r, _ in done})} match(s) : Brier modele {bm:.4f} | Betclic {bb:.4f} "
          f"({'le modele fait mieux' if bm < bb else 'Betclic fait mieux'})")
    for m, a in acts.items():
        if a:
            print(f"   {m} : tirs {a['home_sh']:.0f}-{a['away_sh']:.0f} (total {a['tot_sh']:.0f}), cadres {a['home_so']:.0f}-{a['away_so']:.0f}")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "verify":
        verify()
    else:
        R = price()
        keep = sorted([r for r in R if r["odds"] >= MIN_ODDS and r["ev"] >= MIN_EV], key=lambda r: -r["ev"])
        for r in keep:
            print(f"{label(r):45s} @ {r['odds']:.2f}  moyenne prevue {r['mean']:5.1f}  modele {r['p_model']:.0%}  "
                  f"Betclic {r['p_betclic']:.0%}  retenu {r['p']:.0%}  EV {r['ev']:+.0%}")
