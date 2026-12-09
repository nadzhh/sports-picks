"""
chat_lectures.py — « Lectures » de Claude dans le chat du site (Wilson, 09/12/2026).

Demande : « quand je fais une analyse approfondie, il me sort souvent "aucun value bet". Ok, mais j'aimerais quand même
1-2 picks, juste pour voir et suivre si l'analyse est bonne : si tu me donnes +3,5 buts et que ça finit 0-0 c'est pété,
si tu me dis -12,5 tirs et qu'il y en a 24 c'est à chier. Le but est de pouvoir améliorer ça. »

Fonctionnement :
  1. Dans une analyse approfondie (ou live), Claude termine par 1-2 lignes « LECTURE: {json} » : sa lecture la plus
     nette du match, avec la ligne, le sens, SA PRÉVISION chiffrée (ex. 2,1 buts) et la cote s'il la connaît.
     Ce n'est pas un conseil de mise : c'est un témoin de la qualité de l'analyse.
  2. Le relais (chat_bot.py) les enregistre ici (data/chat_lectures.json) en complétant le match d'après la page ouverte.
  3. Toutes les 10 min, le relais règle les lectures dont le match est fini avec les stats réelles d'ESPN (buts,
     mi-temps, tirs, tirs cadrés, corners, cartons, fautes, stats des joueurs ; NBA : points, stats des joueurs).
  4. Chaque lecture reçoit un verdict qui mesure DE COMBIEN on s'est trompé, pas seulement gagné / perdu :
        z = (réel - ligne) dans le sens du pari, en écarts-types typiques de la stat (repères ci-dessous)
        ✅ bonne lecture (z >= 0) · 🟠 raté de peu (> -0,5) · 🔴 raté (> -1,25) · 💥 à côté (<= -1,25)
     ex. « plus de 3,5 buts » fini 0-0 : z = -3,5 / 1,6 = -2,2 -> 💥 ; « moins de 12,5 tirs » avec 24 : -2,6 -> 💥.
     Et l'erreur de prévision (réel - prévu) : son biais moyen par stat dit dans quel sens l'analyse se trompe.
  5. Le bilan (par famille de stat : réussite, ratés « à côté », biais de prévision, derniers ratés) est joint au
     briefing de chaque question (chat_context) : Claude voit ses propres erreurs et les corrige. Fragment du site :
     lectures.html (Bilan > Σ Tous > 🔎 Lectures de Claude).

    python chat_lectures.py              # bilan dans le terminal
    python chat_lectures.py settle       # règle ce qui peut l'être (sans publier)
    python chat_lectures.py page         # régénère lectures.html
"""
import difflib
import html
import json
import re
import subprocess
import sys
import time
import unicodedata
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PATH = ROOT / "data" / "chat_lectures.json"
FRAG = ROOT / "lectures.html"
MAX_PER_MSG = 2

# Durée d'un match (coup d'envoi -> stats finales chez ESPN), puis délai avant d'abandonner un match introuvable.
DUREE = {"foot": timedelta(minutes=125), "nba": timedelta(minutes=160)}
GIVE_UP = timedelta(days=3)

# Repères d'écart-type (dispersion typique d'un match à l'autre) pour juger « de combien » une lecture se trompe.
# Foot : mesurés sur nos historiques (tirs : binomiale négative de shots_lab, ~550 équipes-matchs) ; NBA : simulations.
SD = {
    ("foot", "match", "buts"): 1.6, ("foot", "team", "buts"): 1.15,
    ("foot", "match", "buts_1mt"): 1.1, ("foot", "team", "buts_1mt"): 0.8,
    ("foot", "match", "buts_2mt"): 1.25, ("foot", "team", "buts_2mt"): 0.9,
    ("foot", "match", "tirs"): 6.5, ("foot", "team", "tirs"): 4.5,
    ("foot", "match", "tirs_cadres"): 3.0, ("foot", "team", "tirs_cadres"): 2.2,
    ("foot", "match", "corners"): 3.3, ("foot", "team", "corners"): 2.4,
    ("foot", "match", "cartons"): 2.0, ("foot", "team", "cartons"): 1.4,
    ("foot", "match", "fautes"): 5.5, ("foot", "team", "fautes"): 3.8,
    ("foot", "player", "buts"): 0.5, ("foot", "player", "passes"): 0.45, ("foot", "player", "decisif"): 0.65,
    ("foot", "player", "tirs"): 1.3, ("foot", "player", "tirs_cadres"): 0.9,
    ("foot", "match", "ecart"): 1.6,
    ("nba", "match", "points"): 18.0, ("nba", "team", "points"): 12.0, ("nba", "match", "ecart"): 13.0,
}
# NBA joueurs : la dispersion grandit avec la moyenne (plancher, part de la ligne)
SD_NBA_PLAYER = {"pts": (4.0, 0.30), "reb": (2.0, 0.38), "ast": (1.6, 0.42), "3pm": (1.0, 0.55), "stl": (0.8, 0.7),
                 "blk": (0.8, 0.7), "pra": (5.0, 0.24), "pr": (4.5, 0.26), "pa": (4.5, 0.27), "ra": (2.6, 0.32)}

STATS_FOOT = {"buts", "buts_1mt", "buts_2mt", "tirs", "tirs_cadres", "corners", "cartons", "fautes",
              "passes", "decisif", "resultat", "btts", "handicap"}
STATS_NBA = {"points", "resultat", "handicap"} | set(SD_NBA_PLAYER)
ALIAS = {"but": "buts", "goals": "buts", "goal": "buts", "tirs cadres": "tirs_cadres", "tirs_cadrés": "tirs_cadres",
         "cadres": "tirs_cadres", "shots": "tirs", "sot": "tirs_cadres", "corner": "corners", "cartons_jaunes": "cartons",
         "passes_decisives": "passes", "passe": "passes", "assists": "passes", "joueur_decisif": "decisif",
         "1n2": "resultat", "vainqueur": "resultat", "victoire": "resultat", "les_deux_marquent": "btts",
         "points_match": "points", "pts_match": "points", "rebonds": "reb", "passes_nba": "ast", "3pts": "3pm",
         "paniers_3pts": "3pm", "interceptions": "stl", "contres": "blk", "mi_temps": "buts_1mt", "buts_mt1": "buts_1mt",
         "buts_mt2": "buts_2mt"}

VERDICTS = (("juste", "✅", "Bonne lecture"), ("peu", "🟠", "Raté de peu"), ("rate", "🔴", "Raté"),
            ("cote", "💥", "À côté"), ("annule", "⚪", "Annulé"))


# ─── Données ─────────────────────────────────────────────────────────────────
def load():
    try:
        return json.loads(PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"lectures": []}


def save(d):
    d["updated_at"] = datetime.now(timezone.utc).isoformat(timespec="minutes")
    PATH.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


def _norm(s):
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9 ]+", " ", s).strip()


def _sim(a, b):
    return difflib.SequenceMatcher(None, _norm(a), _norm(b)).ratio()


def _num(v):
    try:
        return float(str(v).replace(",", "."))
    except (TypeError, ValueError):
        return None


def _game(sport, mid):
    """Match du simulateur (foot_sim.json / nba_sim.json) -> champs utiles, sinon None."""
    try:
        if sport == "foot":
            for g in json.loads((ROOT / "data/foot_sim.json").read_text(encoding="utf-8")).get("games") or []:
                if str(g.get("id")) == str(mid):
                    e = g.get("espn") or {}
                    return {"match_id": str(g["id"]), "home": g["home"]["name"], "away": g["away"]["name"],
                            "ko": g.get("ko"), "league": g.get("league_name"), "espn_slug": e.get("slug"),
                            "espn_id": str(e.get("id") or "") or None}
        if sport == "nba":
            for g in json.loads((ROOT / "data/nba_sim.json").read_text(encoding="utf-8")).get("games") or []:
                if str(g.get("gid")) == str(mid):
                    return {"match_id": str(g["gid"]), "home": g["home"]["name"], "away": g["away"]["name"],
                            "ko": g.get("date"), "league": "NBA", "espn_slug": "nba", "espn_id": str(g["gid"])}
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


# ─── 1. Enregistrement (appelé par le relais) ───────────────────────────────
def split(txt):
    """Lignes « LECTURE: {json} » écrites par Claude -> (texte sans elles, [requêtes])."""
    keep, reqs = [], []
    for line in txt.splitlines():
        t = line.strip().strip("`*_ ").lstrip("🔎📌 ")
        up = t.upper()
        if up.startswith("LECTURE:") or up.startswith("LECTURE :"):
            try:
                r = json.loads(t.split(":", 1)[1].strip())
                if isinstance(r, dict):
                    reqs.append(r)
            except (ValueError, IndexError):
                pass
        else:
            keep.append(line)
    return "\n".join(keep).strip(), reqs[:MAX_PER_MSG]


def _clean(r, ctx):
    """Requête de Claude + page ouverte -> lecture enregistrable, ou (None, raison)."""
    parts = str(ctx or "").split(":")
    sport = str(r.get("sport") or (parts[1] if len(parts) == 3 else "")).lower().replace("basket", "nba")
    mid = str(r.get("match") or (parts[2] if len(parts) == 3 else ""))
    if sport not in ("foot", "nba"):
        return None, "sport non suivi (foot ou NBA seulement)"
    g = _game(sport, mid)
    if not g:
        return None, "match introuvable dans le simulateur"
    stat = _norm(r.get("stat")).replace(" ", "_")
    stat = ALIAS.get(stat, ALIAS.get(stat.replace("_", " "), stat))
    if stat not in (STATS_FOOT if sport == "foot" else STATS_NBA):
        return None, f"stat « {r.get('stat')} » non réglable automatiquement"
    qui = str(r.get("qui") or "match").strip()
    is_team = lambda q, name: _sim(q, name) >= 0.8 or (len(_norm(q)) >= 4 and _norm(q) in _norm(name))
    if _norm(qui) in ("match", "total", ""):
        qui, kind = "match", "match"
    elif _norm(qui) in ("home", "domicile", "dom") or is_team(qui, g["home"]):
        qui, kind = "home", "team"
    elif _norm(qui) in ("away", "exterieur", "ext") or is_team(qui, g["away"]):
        qui, kind = "away", "team"
    else:
        kind = "player"
    if sport == "nba" and stat in SD_NBA_PLAYER and kind != "player":
        return None, "stat de joueur NBA sans joueur"
    if sport == "foot" and stat in ("passes", "decisif") and kind != "player":
        return None, "passes / décisif : un joueur est attendu"
    sens = _norm(r.get("sens"))
    choix = _norm(r.get("choix"))
    ligne = _num(r.get("ligne"))
    if stat in ("resultat", "btts"):
        ok = {"resultat": {"home", "draw", "away", "1", "n", "x", "2", "1n", "1x", "n2", "x2", "12"},
              "btts": {"oui", "non"}}[stat]
        if choix not in ok:
            return None, f"choix « {r.get('choix')} » inconnu pour {stat}"
        ligne, sens = None, ""
    elif stat == "handicap":
        if kind != "team" or ligne is None:
            return None, "handicap : une équipe et une ligne (ex. -1,5) sont attendues"
        sens = ""
    else:
        if ligne is None or sens not in ("plus", "moins"):
            return None, "ligne et sens (plus / moins) attendus"
        if kind == "player" and sport == "foot" and stat in ("buts", "passes", "decisif") and ligne < 0.5:
            ligne = 0.5
    cote = _num(r.get("cote"))
    rec = {**g, "sport": sport, "stat": stat, "qui": qui, "kind": kind, "sens": sens, "choix": choix, "ligne": ligne,
           "prevision": _num(r.get("prevision")), "proba": _num(r.get("proba")),
           "cote": cote if cote and 1.01 <= cote <= 50 else None,
           "label": str(r.get("pari") or r.get("label") or "")[:120] or _label({"stat": stat, "qui": qui, "sens": sens,
                                                                                 "ligne": ligne, "choix": choix, **g}),
           "pourquoi": str(r.get("pourquoi") or "")[:240], "status": "ouvert"}
    if rec["proba"] and rec["proba"] > 1:
        rec["proba"] /= 100
    return rec, ""


def _label(l):
    who = {"match": "", "home": l.get("home", ""), "away": l.get("away", "")}.get(l["qui"], l["qui"])
    if l["stat"] == "resultat":
        return {"home": f"{l.get('home')} gagne", "1": f"{l.get('home')} gagne", "away": f"{l.get('away')} gagne",
                "2": f"{l.get('away')} gagne", "draw": "Match nul", "n": "Match nul", "x": "Match nul",
                "1n": f"{l.get('home')} ou nul", "1x": f"{l.get('home')} ou nul", "n2": f"{l.get('away')} ou nul",
                "x2": f"{l.get('away')} ou nul", "12": "Pas de match nul"}.get(l["choix"], l["choix"])
    if l["stat"] == "btts":
        return "Les deux équipes marquent : " + l["choix"]
    if l["stat"] == "handicap":
        return f"{who} {l['ligne']:+g}".replace(".", ",")
    s = {"buts_1mt": "buts en 1re mi-temps", "buts_2mt": "buts en 2e mi-temps", "tirs_cadres": "tirs cadrés",
         "decisif": "but ou passe", "3pm": "paniers à 3 pts", "pts": "points", "reb": "rebonds", "ast": "passes",
         "stl": "interceptions", "blk": "contres", "pra": "pts+reb+pas", "pr": "pts+reb", "pa": "pts+pas",
         "ra": "reb+pas"}.get(l["stat"], l["stat"])
    return f"{who + ' : ' if who else ''}{'Plus' if l['sens'] == 'plus' else 'Moins'} de {l['ligne']:g} {s}".replace(".", ",")


def record(reqs, ctx, msg_id=""):
    """Enregistre les lectures valides ; renvoie (lignes de confirmation pour Wilson, nombre enregistré)."""
    if not reqs:
        return [], 0
    d, out, n = load(), [], 0
    now = datetime.now(timezone.utc)
    live = str(ctx or "").startswith("live:")
    for r in reqs:
        rec, why = _clean(r, ctx)
        if not rec:
            out.append(f"⚠️ Lecture non suivie ({why}).")
            continue
        rec.update({"id": f"{now:%Y%m%d%H%M%S}-{len(d['lectures'])}", "at": now.isoformat(timespec="minutes"),
                    "live": live, "msg": msg_id})
        d["lectures"].append(rec)
        n += 1
        prev = f" · prévu {rec['prevision']:g}".replace(".", ",") if rec.get("prevision") is not None else ""
        out.append(f"📌 Lecture suivie : {rec['label']}{prev}"
                   + (f" @ {rec['cote']:.2f}".replace(".", ",") if rec.get("cote") else "")
                   + " (réglée sur les stats réelles après le match, bilan dans Bilan › 🔎 Lectures de Claude)")
    if n:
        save(d)
    return out, n


# ─── 2. Règlement (stats réelles ESPN) ───────────────────────────────────────
def _get(u):
    return json.loads(urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0"}),
                                             timeout=30).read())


def _summary(l):
    sp = "basketball/nba" if l["sport"] == "nba" else f"soccer/{l.get('espn_slug')}"
    eid = l.get("espn_id")
    if not eid or not l.get("espn_slug"):
        return None
    return _get(f"https://site.api.espn.com/apis/site/v2/sports/{sp}/summary?event={eid}")


def _facts(l, sm):
    """Résumé ESPN -> {'state', 'score', 'half', 'team', 'players'} ou None."""
    c = ((sm.get("header") or {}).get("competitions") or [{}])[0]
    state = ((c.get("status") or {}).get("type") or {}).get("state")
    f = {"state": state, "score": {}, "half": {}, "team": {"home": {}, "away": {}}, "players": {}}
    for x in c.get("competitors") or []:
        side = x.get("homeAway")
        f["score"][side] = _num(x.get("score"))
        ls = [_num(v.get("displayValue")) for v in x.get("linescores") or []]
        f["half"][side] = ls
    if l["sport"] == "foot":
        for t in (sm.get("boxscore") or {}).get("teams") or []:
            f["team"][t.get("homeAway")] = {y["name"]: _num(y.get("displayValue")) for y in t.get("statistics") or []}
        for r in sm.get("rosters") or []:
            for p in r.get("roster") or []:
                s = {y["name"]: _num(y.get("value", y.get("displayValue"))) for y in p.get("stats") or []}
                played = (s.get("appearances") or 0) > 0 or p.get("starter") or (s.get("subIns") or 0) > 0
                f["players"][(p.get("athlete") or {}).get("displayName", "")] = s if played else None
    else:
        for t in (sm.get("boxscore") or {}).get("players") or []:
            st = (t.get("statistics") or [{}])[0]
            keys = st.get("keys") or []
            for a in st.get("athletes") or []:
                name = (a.get("athlete") or {}).get("displayName", "")
                if a.get("didNotPlay") or not a.get("stats"):
                    f["players"][name] = None
                    continue
                v = dict(zip(keys, a["stats"]))
                g = lambda k: _num(str(v.get(k, "0")).split("-")[0]) or 0.0
                pts, reb, ast = g("points"), g("rebounds"), g("assists")
                f["players"][name] = {"pts": pts, "reb": reb, "ast": ast,
                                      "3pm": g("threePointFieldGoalsMade-threePointFieldGoalsAttempted"),
                                      "stl": g("steals"), "blk": g("blocks"), "pra": pts + reb + ast, "pr": pts + reb,
                                      "pa": pts + ast, "ra": reb + ast}
    return f


def _player(name, players):
    if not players:
        return None, False
    n = _norm(name)
    for k in players:
        if _norm(k) == n:
            return players[k], True
    last = n.split()[-1] if n else ""
    cand = [k for k in players if _norm(k).split()[-1:] == [last]]
    if len(cand) == 1:
        return players[cand[0]], True
    best = max(players, key=lambda k: _sim(k, name))
    if _sim(best, name) >= 0.82:
        return players[best], True
    return None, False


def _value(l, f):
    """Valeur réelle de la stat de la lecture ; ('absent', None) si le joueur n'a pas joué ; (None, None) si inconnue."""
    st, qui = l["stat"], l["qui"]
    sides = ("home", "away")
    if l["sport"] == "foot":
        def team(side):
            t = f["team"].get(side) or {}
            hv = f["half"].get(side) or []
            return {"buts": f["score"].get(side), "buts_1mt": hv[0] if len(hv) > 0 else None,
                    "buts_2mt": hv[1] if len(hv) > 1 else None, "tirs": t.get("totalShots"),
                    "tirs_cadres": t.get("shotsOnTarget"), "corners": t.get("wonCorners"),
                    "cartons": (t.get("yellowCards") or 0) + (t.get("redCards") or 0) if t else None,
                    "fautes": t.get("foulsCommitted")}
        T = {s: team(s) for s in sides}
        if st in ("resultat", "btts") or (st == "handicap"):
            return ("score", (T["home"]["buts"], T["away"]["buts"]))
        if l["kind"] == "player":
            p, found = _player(qui, f["players"])
            if not found:
                return (None, None)
            if p is None:
                return ("absent", None)
            m = {"buts": p.get("totalGoals"), "passes": p.get("goalAssists"), "tirs": p.get("totalShots"),
                 "tirs_cadres": p.get("shotsOnTarget")}
            if st == "decisif":
                return ("ok", (p.get("totalGoals") or 0) + (p.get("goalAssists") or 0))
            return ("ok", m.get(st))
        if qui == "match":
            a, b = T["home"].get(st), T["away"].get(st)
            return ("ok", a + b if a is not None and b is not None else None)
        return ("ok", T[qui].get(st))
    # NBA
    if st in ("resultat", "handicap"):
        return ("score", (f["score"].get("home"), f["score"].get("away")))
    if st == "points":
        if qui == "match":
            a, b = f["score"].get("home"), f["score"].get("away")
            return ("ok", a + b if a is not None and b is not None else None)
        return ("ok", f["score"].get(qui))
    p, found = _player(qui, f["players"])
    if not found:
        return (None, None)
    return ("absent", None) if p is None else ("ok", p.get(st))


def _sd(l):
    if l["sport"] == "nba" and l["stat"] in SD_NBA_PLAYER:
        base, part = SD_NBA_PLAYER[l["stat"]]
        return max(base, part * (l.get("ligne") or l.get("prevision") or 0))
    key = "ecart" if l["stat"] in ("resultat", "handicap", "btts") else l["stat"]
    return SD.get((l["sport"], "match" if key == "ecart" else l["kind"], key), 1.0)


def _grade(z):
    return "juste" if z >= 0 else "peu" if z > -0.5 else "rate" if z > -1.25 else "cote"


def _judge(l, kind, v):
    """-> dict de règlement (status, valeur, z, verdict...) ou None si incomplet."""
    if kind == "absent":
        return {"status": "annule", "verdict": "annule", "valeur": None, "note": "n'a pas joué"}
    if v is None:
        return None
    sd = _sd(l)
    if kind == "score":
        h, a = v
        if h is None or a is None:
            return None
        if l["stat"] == "btts":
            won = (h > 0 and a > 0) == (l["choix"] == "oui")
            # écart : buts manquants (oui) ou en trop (non) pour que le pari passe
            miss = (0 if h > 0 else 1) + (0 if a > 0 else 1) if l["choix"] == "oui" else min(h, a)
            z = 0.0 if won else -miss / 1.15
            return {"status": "gagne" if won else "perdu", "valeur": f"{h:g}-{a:g}", "z": round(z, 2),
                    "verdict": "juste" if won else _grade(z)}
        if l["stat"] == "handicap":
            d = (h - a) if l["qui"] == "home" else (a - h)
            m = d + l["ligne"]
            won = m > 0
            if m == 0:
                return {"status": "annule", "verdict": "annule", "valeur": f"{h:g}-{a:g}", "note": "remboursé"}
            return {"status": "gagne" if won else "perdu", "valeur": f"{h:g}-{a:g}", "z": round(m / sd, 2),
                    "verdict": "juste" if won else _grade(m / sd)}
        d = h - a
        c = l["choix"].replace("x", "n").replace("1", "home").replace("2", "away") if len(l["choix"]) == 1 else l["choix"]
        ok = {"home": d > 0, "away": d < 0, "n": d == 0, "draw": d == 0, "1n": d >= 0, "1x": d >= 0, "n2": d <= 0,
              "x2": d <= 0, "12": d != 0}[c]
        # écart au résultat visé, en buts / points (ex. victoire visée, défaite 0-3 -> 3 buts de retard)
        need = {"home": d - 0.5, "away": -d - 0.5, "n": -abs(d), "draw": -abs(d), "1n": d + 0.5, "1x": d + 0.5,
                "n2": -d + 0.5, "x2": -d + 0.5, "12": abs(d) - 0.5}[c]
        z = 0.0 if ok else need / sd
        return {"status": "gagne" if ok else "perdu", "valeur": f"{h:g}-{a:g}", "z": round(z, 2),
                "verdict": "juste" if ok else _grade(z)}
    line = l["ligne"]
    sign = 1 if l["sens"] == "plus" else -1
    if v == line:
        return {"status": "annule", "verdict": "annule", "valeur": v, "note": "remboursé (ligne entière)"}
    won = (v - line) * sign > 0
    z = (v - line) * sign / sd
    out = {"status": "gagne" if won else "perdu", "valeur": v, "z": round(z, 2), "verdict": "juste" if won else _grade(z)}
    if l.get("prevision") is not None:
        out["err"] = round(v - l["prevision"], 2)        # > 0 : il y en a eu plus que prévu
        out["z_prev"] = round((v - l["prevision"]) / sd, 2)
    return out


def _ko(l):
    try:
        return datetime.fromisoformat(str(l["ko"]).replace("Z", "+00:00"))
    except (TypeError, ValueError, KeyError):
        return None


def settle(now=None, verbose=False):
    """Règle les lectures ouvertes dont le match est fini ; renvoie le nombre réglé (données sauvegardées)."""
    now = now or datetime.now(timezone.utc)
    d = load()
    todo = [l for l in d["lectures"] if l.get("status") == "ouvert" and _ko(l) and _ko(l) + DUREE[l["sport"]] <= now]
    if not todo:
        return 0
    n, cache = 0, {}
    for l in todo:
        key = (l["sport"], l.get("espn_id"))
        try:
            if key not in cache:
                sm = _summary(l)
                cache[key] = _facts(l, sm) if sm else None
            f = cache[key]
        except Exception as e:
            if verbose:
                print(f"  [lectures] ESPN {key} : {type(e).__name__}")
            continue
        res = None
        if f and f["state"] == "post":
            kind, v = _value(l, f)
            res = _judge(l, kind, v) if kind else None
            if not res and kind is None and l["kind"] == "player":
                res = {"status": "annule", "verdict": "annule", "valeur": None, "note": "joueur introuvable chez ESPN"}
        if not res and now - _ko(l) > GIVE_UP:
            res = {"status": "annule", "verdict": "annule", "valeur": None, "note": "match introuvable chez ESPN"}
        if res:
            l.update(res)
            l["settled_at"] = now.isoformat(timespec="minutes")
            n += 1
    if n:
        save(d)
    return n


# ─── 3. Bilan (briefing du chat, page du site) ───────────────────────────────
FAMILLE = {"buts": "Buts", "buts_1mt": "Buts par mi-temps", "buts_2mt": "Buts par mi-temps", "btts": "Buts",
           "tirs": "Tirs", "tirs_cadres": "Tirs cadrés", "corners": "Corners", "cartons": "Cartons / fautes",
           "fautes": "Cartons / fautes", "resultat": "Résultat / handicap", "handicap": "Résultat / handicap",
           "passes": "Joueurs foot", "decisif": "Joueurs foot", "points": "Points NBA (équipe / match)"}


def _fam(l):
    if l["sport"] == "foot" and l["kind"] == "player":
        return "Joueurs foot"
    if l["sport"] == "nba" and l["stat"] in SD_NBA_PLAYER:
        return "Joueurs NBA"
    return FAMILLE.get(l["stat"], l["stat"])


def stats(lectures):
    done = [l for l in lectures if l.get("status") in ("gagne", "perdu")]
    def agg(xs):
        n = len(xs)
        w = sum(l["status"] == "gagne" for l in xs)
        odds = [l for l in xs if l.get("cote")]
        roi = sum((l["cote"] - 1) if l["status"] == "gagne" else -1 for l in odds)
        errs = [l["err"] for l in xs if l.get("err") is not None]
        return {"n": n, "w": w, "peu": sum(l["verdict"] == "peu" for l in xs),
                "rate": sum(l["verdict"] == "rate" for l in xs), "cote": sum(l["verdict"] == "cote" for l in xs),
                "z": sum(l.get("z", 0) for l in xs) / n if n else 0.0,
                "n_odds": len(odds), "eur": roi,
                "bias": sum(errs) / len(errs) if errs else None, "mae": sum(abs(e) for e in errs) / len(errs) if errs else None,
                "n_err": len(errs)}
    fam = {}
    for l in done:
        fam.setdefault(_fam(l), []).append(l)
    return agg(done), {k: agg(v) for k, v in sorted(fam.items(), key=lambda kv: -len(kv[1]))}


def _f(x, nd=1):
    return f"{x:+.{nd}f}".replace(".", ",")


def brief_lines():
    """Bloc joint au briefing du chat : Claude voit ses propres lectures réglées et le sens de ses erreurs."""
    L = load()["lectures"]
    if not L:
        return []
    tot, fam = stats(L)
    opn = [l for l in L if l.get("status") == "ouvert"]
    out = ["## 5. Tes lectures suivies (analyses approfondies : témoins de la qualité de l'analyse, pas des paris)"]
    if not tot["n"]:
        out.append(f"- {len(opn)} lecture(s) en attente de résultat, aucune réglée pour l'instant.")
        return out
    out.append(f"- {tot['n']} réglées : {tot['w']} bonnes ({tot['w'] / tot['n']:.0%}), {tot['peu']} ratées de peu, "
               f"{tot['rate']} ratées, **{tot['cote']} « à côté »** (lecture fausse, écart > 1,25 écart-type) ; "
               f"écart moyen à la ligne {_f(tot['z'], 2)} écart-type" + (f" ; à la cote donnée, 1 € par lecture : {_f(tot['eur'], 2)} € "
                                                                      f"sur {tot['n_odds']}" if tot["n_odds"] else "") + ".")
    for k, a in fam.items():
        b = (f", tes prévisions sont trop {'BASSES' if a['bias'] > 0 else 'HAUTES'} de {abs(a['bias']):.1f} en moyenne "
             f"(erreur moyenne {a['mae']:.1f}, {a['n_err']} prévisions) : corrige-les" if a["bias"] is not None and a["n_err"] >= 3
             and abs(a["bias"]) >= 0.25 * (a["mae"] or 1) else "")
        out.append(f"  - {k} : {a['w']}/{a['n']} bonnes, {a['cote']} à côté{b}.".replace(".", ",", 0))
    miss = [l for l in L if l.get("verdict") == "cote"][-4:]
    if miss:
        out.append("- Derniers « à côté » (à ne pas refaire) : " + " ; ".join(
            f"{l['home']}-{l['away']} {l['label']} (prévu {l.get('prevision', '?')}, réel {l.get('valeur')})" for l in miss))
    if opn:
        out.append(f"- {len(opn)} lecture(s) en attente de résultat.")
    out.append("- Petit échantillon tant qu'il y a moins de ~30 lectures réglées par famille : tendance, pas preuve.")
    return out


def _esc(s):
    return html.escape(str(s if s is not None else ""))


def build_page():
    L = load()["lectures"]
    tot, fam = stats(L)
    V = {k: (ic, lb) for k, ic, lb in VERDICTS}
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M")
    css = ("<style>.lc-t{width:100%;border-collapse:collapse;font-size:13px}.lc-t td,.lc-t th{padding:6px 8px;"
           "border-bottom:1px solid #1e293b;text-align:left;vertical-align:top}.lc-t th{color:#94a3b8;font-weight:600;"
           "font-size:12px}.lc-k{display:flex;gap:10px;flex-wrap:wrap;margin:8px 0}.lc-k div{background:#0f172a;"
           "border:1px solid #1e293b;border-radius:8px;padding:8px 12px}.lc-k b{display:block;font-size:18px}"
           ".lc-s{color:#94a3b8;font-size:12px}</style>")
    head = (f'<!--lectures:{stamp}-->{css}<div class="eb-card"><h3 class="eb-h">🔎 Lectures de Claude '
            '<small>1-2 lectures par analyse approfondie, même sans value : le témoin de la qualité de l’analyse</small></h3>'
            '<p class="lc-s">Chaque lecture est réglée sur les stats réelles (ESPN) et jugée sur <b>de combien</b> elle se '
            'trompe : ✅ bonne · 🟠 ratée de peu (moins d’un demi écart-type) · 🔴 ratée · 💥 à côté (plus de 1,25 '
            'écart-type : ex. « plus de 3,5 buts » fini 0-0, « moins de 12,5 tirs » pour 24). Ce ne sont pas des '
            'conseils de mise ; le bilan est redonné à Claude à chaque question pour qu’il corrige ses biais.</p>')
    if tot["n"]:
        head += ('<div class="lc-k">'
                 f'<div><b>{tot["w"]}/{tot["n"]}</b><span class="lc-s">bonnes lectures</span></div>'
                 f'<div><b>{tot["peu"]}</b><span class="lc-s">🟠 ratées de peu</span></div>'
                 f'<div><b>{tot["rate"]}</b><span class="lc-s">🔴 ratées</span></div>'
                 f'<div><b>{tot["cote"]}</b><span class="lc-s">💥 à côté</span></div>'
                 + (f'<div><b>{_f(tot["eur"], 2)} €</b><span class="lc-s">si 1 € à la cote donnée ({tot["n_odds"]})</span></div>'
                    if tot["n_odds"] else "") + '</div>')
        rows = "".join(
            f'<tr><td>{_esc(k)}</td><td>{a["w"]}/{a["n"]}</td><td>{a["peu"]} · {a["rate"]} · {a["cote"]}</td><td>'
            + (f'{"trop basses" if a["bias"] > 0 else "trop hautes"} de {abs(a["bias"]):.1f}'.replace(".", ",")
               if a["bias"] is not None and a["n_err"] >= 3 else "–") + '</td></tr>' for k, a in fam.items())
        head += ('<table class="lc-t"><tr><th>Famille</th><th>Bonnes</th><th>🟠 · 🔴 · 💥</th><th>Prévisions</th></tr>'
                 + rows + '</table>')
    else:
        head += '<div class="eb-empty">Aucune lecture réglée pour l’instant.</div>'
    head += '</div>'
    items = sorted(L, key=lambda l: l.get("ko") or "", reverse=True)[:80]
    if items:
        tr = []
        for l in items:
            ko = _ko(l)
            day = ko.astimezone(timezone(timedelta(hours=1))).strftime("%d/%m") if ko else ""
            ic, lb = V.get(l.get("verdict"), ("⏳", "En attente"))
            prev = f'{l["prevision"]:g}'.replace(".", ",") if l.get("prevision") is not None else "–"
            val = _esc(l.get("valeur")).replace(".0", "") if l.get("valeur") is not None else ("–" if l["status"] != "ouvert" else "")
            tr.append(f'<tr><td>{day}{" 📡" if l.get("live") else ""}</td><td>{_esc(l["home"])} - {_esc(l["away"])}</td>'
                      f'<td>{_esc(l["label"])}' + (f' @ {l["cote"]:.2f}'.replace(".", ",") if l.get("cote") else "")
                      + (f'<div class="lc-s">{_esc(l["pourquoi"])}</div>' if l.get("pourquoi") else "")
                      + f'</td><td>{prev}</td><td>{val}</td><td title="{_esc(lb)}">{ic} {_esc(lb)}'
                      + (f'<div class="lc-s">{_esc(l["note"])}</div>' if l.get("note") else "") + '</td></tr>')
        head += ('<div class="eb-card"><h3 class="eb-h">Détail <small>récentes d’abord</small></h3><table class="lc-t">'
                 '<tr><th>Jour</th><th>Match</th><th>Lecture</th><th>Prévu</th><th>Réel</th><th>Verdict</th></tr>'
                 + "".join(tr) + '</table></div>')
    return head


def write_page():
    sec = build_page()
    old = FRAG.read_text(encoding="utf-8") if FRAG.exists() else ""
    if re.sub(r"^<!--lectures:\d+-->", "", old) == re.sub(r"^<!--lectures:\d+-->", "", sec):
        return False
    FRAG.write_text(sec, encoding="utf-8")
    return True


# ─── 4. Publication (depuis le relais du chat) ───────────────────────────────
def _git(*a):
    return subprocess.run(["git", *a], cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", timeout=180)


def _resolve():
    """Conflit sur les lectures (deux relais qui se chevauchent) : union par id, la version réglée l'emporte."""
    for _ in range(10):
        u = _git("diff", "--name-only", "--diff-filter=U").stdout.split()
        if not u:
            return True
        if not set(u) <= {"data/chat_lectures.json", "lectures.html"}:
            _git("rebase", "--abort")
            return False
        if "data/chat_lectures.json" in u:
            by = {}
            for stage in (2, 3):
                try:
                    side = json.loads(_git("show", f":{stage}:data/chat_lectures.json").stdout)
                except ValueError:
                    side = {"lectures": []}
                for l in side.get("lectures") or []:
                    if l["id"] not in by or by[l["id"]].get("status") == "ouvert":
                        by[l["id"]] = l
            save({"lectures": sorted(by.values(), key=lambda l: l["id"])})
            _git("add", "data/chat_lectures.json")
        if "lectures.html" in u:
            _git("checkout", "--theirs", "lectures.html")
            FRAG.write_text(build_page(), encoding="utf-8")
            _git("add", "lectures.html")
        if _git("-c", "core.editor=true", "rebase", "--continue").returncode and \
                not _git("diff", "--name-only", "--diff-filter=U").stdout.strip():
            _git("rebase", "--skip")
    _git("rebase", "--abort")
    return False


def publish(msg):
    write_page()
    paths = [p for p in ("data/chat_lectures.json", "lectures.html") if (ROOT / p).exists()]
    _git("config", "user.name", "sport-picks-bot")
    _git("config", "user.email", "actions@github.com")
    _git("add", "--", *paths)
    if _git("diff", "--cached", "--quiet", "--", *paths).returncode:
        if _git("commit", "-q", "-m", msg, "--", *paths).returncode:
            return False
    for _ in range(4):
        if _git("pull", "-q", "--rebase", "--autostash", "origin", "master").returncode and not _resolve():
            time.sleep(15)
            continue
        if _git("rev-list", "--count", "origin/master..HEAD").stdout.strip() in ("", "0"):
            return True
        if not _git("push", "-q", "origin", "HEAD:master").returncode:
            _git("fetch", "-q", "origin", "master")
            _git("push", "-q", "origin", "FETCH_HEAD:refs/heads/gh-pages", "--force")
            print("  [lectures] en ligne", flush=True)
            return True
        time.sleep(15)
    print("  [lectures] push en échec (le commit local partira au prochain passage)", flush=True)
    return False


class Ticker:
    """Appelé à chaque tour de boucle du relais : règle toutes les 10 min ce qui peut l'être."""
    EVERY = 600

    def __init__(self):
        self.at = 0.0

    def tick(self):
        if time.time() - self.at < self.EVERY:
            return
        self.at = time.time()
        n = settle()
        if n:
            print(f"  [lectures] {n} lecture(s) réglée(s)", flush=True)
            publish(f"Lectures de Claude : {n} lecture(s) reglee(s) sur les stats reelles (ESPN)")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "settle":
        print(f"{settle(verbose=True)} lecture(s) réglée(s)")
    elif cmd == "page":
        print("lectures.html", "réécrite" if write_page() else "inchangée")
    else:
        print("\n".join(brief_lines()) or "aucune lecture")
