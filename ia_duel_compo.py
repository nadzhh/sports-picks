"""Duel des IA : verification de la composition pour les paris JOUEUR (Wilson, 08/12/2026).

Regle validee par Wilson : un pari joueur ne compte que si la composition officielle le confirme.
- Foot : le joueur doit etre TITULAIRE (compo officielle ESPN, ~1 h avant le match). Remplacant ou absent : annule,
  meme s'il entre en jeu.
- NBA / NHL : le joueur doit JOUER. Avant le match, « Out » / « Injured Reserve » / « Suspension » dans la liste des
  absents ESPN -> annule ; apres le coup d'envoi, la feuille de match tranche (des statistiques = il a joue).
Un pari annule ne compte ni en gain ni en perte (resultat « annule »). Rien n'est planifie a l'avance : le relais
(ia_duel_settle.Settler, toutes les 10 min) appelle check() et chaque pari joueur est regarde a partir d'1 h 10 avant
son coup d'envoi, jusqu'a ce que la compo tranche. Joueur introuvable : on laisse l'arbitre decider au reglement.
Source : API publique ESPN (site.api.espn.com), la meme que la Bankroll IA foot (foot_player_props).
"""
import json
import urllib.request
from datetime import datetime, timedelta, timezone

import foot_player_props as FP          # same() (noms de joueurs), lineups() (compo officielle foot), SLUGS

API = "https://site.api.espn.com/apis/site/v2/sports"
SPORT_PATH = {"nba": "basketball/nba", "nhl": "hockey/nhl"}
FROM = timedelta(minutes=70)            # on commence a regarder 1 h 10 avant le coup d'envoi
UNTIL = timedelta(hours=4)              # au-dela : on laisse l'arbitre (match fini, joueur introuvable)
MATCH_GAP = timedelta(minutes=45)       # ecart toléré entre l'heure annoncee par l'IA et celle d'ESPN
ABSENT = ("out", "injured reserve", "suspension", "suspended")


def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        return json.loads(urllib.request.urlopen(req, timeout=30).read())
    except Exception:
        return {}


def _t(iso):
    return datetime.fromisoformat(iso.replace("Z", "+00:00"))


def _events(sport, ko):
    """[(path, event)] ESPN dont le coup d'envoi est a +/- 45 min de ko."""
    us_days = sorted({(ko + d).astimezone(timezone(timedelta(hours=-5))).strftime("%Y%m%d")
                      for d in (-MATCH_GAP, MATCH_GAP)})
    paths = [f"soccer/{s}" for s in FP.SLUGS] if sport == "foot" else [SPORT_PATH[sport]]
    out = []
    for path in paths:
        for day in us_days:
            for e in _get(f"{API}/{path}/scoreboard?dates={day}").get("events") or []:
                try:
                    if abs(_t(e["date"]) - ko) <= MATCH_GAP and not any(x[1]["id"] == e["id"] for x in out):
                        out.append((path, e))
                except (KeyError, ValueError):
                    continue
    return out


def _foot(name, ko):
    for path, e in _events("foot", ko):
        lu = FP.lineups(_get(f"{API}/{path}/summary?event={e['id']}"))
        for v in lu.values():
            if FP.same(v["name"], name):
                if v["starter"]:
                    return "confirme", f"{v['name']} titulaire (compo officielle, {e.get('shortName') or e.get('name')})"
                return "annule", f"{v['name']} pas titulaire (compo officielle, {e.get('shortName') or e.get('name')})"
    return None, None


def _us(sport, name, ko, now):
    for path, e in _events(sport, ko):
        sm = _get(f"{API}/{path}/summary?event={e['id']}")
        label = e.get("shortName") or e.get("name")
        state = ((e.get("status") or {}).get("type") or {}).get("state")      # pre / in / post
        if state in ("in", "post"):
            for team in (sm.get("boxscore") or {}).get("players") or []:
                for st in team.get("statistics") or []:
                    for a in st.get("athletes") or []:
                        if FP.same((a.get("athlete") or {}).get("displayName"), name):
                            # le champ « active » d'ESPN n'est pas fiable (Adebayo « inactif » alors qu'il a joue) :
                            # seules comptent les statistiques enregistrees
                            if a.get("stats") and not a.get("didNotPlay"):
                                return "confirme", f"{a['athlete']['displayName']} a joué ({label})"
                            if now - _t(e["date"]) > timedelta(minutes=30):
                                return "annule", (f"{a['athlete']['displayName']} n'a pas joué ({label}"
                                                  + (f", {a['reason'].lower()}" if a.get("reason") else "") + ")")
        for t in sm.get("injuries") or []:
            for i in t.get("injuries") or []:
                if FP.same((i.get("athlete") or {}).get("displayName"), name) and \
                        str(i.get("status") or "").lower() in ABSENT:
                    return "annule", f"{i['athlete']['displayName']} absent : {i.get('status')} ({label})"
    return None, None


def check(db, res, now, pick_id, pick_start):
    """Met a jour res["compo"] (et res["verdicts"] pour un pari annule). Renvoie les identifiants modifies."""
    res.setdefault("compo", {})
    changed = []
    for r in db.get("runs", []):
        for i, p in enumerate(r.get("picks", [])):
            name = (p.get("joueur") or "").strip()
            if not name or name.lower() in ("null", "none"):
                continue
            pid = pick_id(r, i, p)
            if pid in res["verdicts"] or (res["compo"].get(pid) or {}).get("etat") in ("confirme", "annule", "inconnu"):
                continue
            ko = pick_start(p, r["date"]).astimezone(timezone.utc)
            if now < ko - FROM:
                continue
            sport = str(p.get("sport") or "").lower()
            if now > ko + UNTIL:
                res["compo"][pid] = {"etat": "inconnu", "detail": "joueur introuvable dans les compos ESPN : l'arbitre tranchera",
                                     "at": now.isoformat(timespec="minutes")}
                changed.append(pid)
                continue
            try:
                etat, detail = _foot(name, ko) if sport == "foot" else _us(sport, name, ko, now) if sport in SPORT_PATH \
                    else (None, None)
            except Exception as e:
                print(f"  [!] duel IA, compo {name} : {type(e).__name__}: {e}", flush=True)
                continue
            if not etat:
                continue
            res["compo"][pid] = {"etat": etat, "detail": detail, "at": now.isoformat(timespec="minutes")}
            if etat == "annule":
                res["verdicts"][pid] = {"resultat": "annule", "constat": f"pari annulé : {detail}",
                                        "regle_le": now.isoformat(timespec="minutes")}
            print(f"[duel] compo : {r['ia']} · {name} -> {etat} ({detail})", flush=True)
            changed.append(pid)
    return changed
