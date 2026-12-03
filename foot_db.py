"""
foot_db.py — Base historique des matchs de foot (FotMob) pour le simulateur foot.

Competitions : Top 5 europeen + Ligue des champions + Ligue Europa (perimetre historique LEAGUES, celui du modele de
forces), plus depuis le 04/11/2026 l'extension du registre foot_comps (C4, championnats des clubs europeens, coupes
nationales, 2e divisions, selections) pour les analyses. Pour chaque match termine :
  - tirs : equipe, joueur, minute, position (x, y), xG, xG cadre, situation, type, issue ;
  - joueurs : titulaire / remplacant, poste, minutes jouees (entree / sortie + raison : blessure,
    choix tactique, carton rouge), note ;
  - indisponibles (blessure, suspension...) ; cartons ; score final et a la mi-temps.
Une page de match = https://www.fotmob.com/match/<id> (l'adresse /matches/<slug> designe la
confrontation et renvoie le dernier match entre les deux equipes, pas forcement le bon).

Produit : data/foot_db/<ligue>_<saison>.json  {match_id: enregistrement}   (incremental)
Usage   : python foot_db.py [--seasons 2024/2025 2025/2026 2026/2027] [--leagues 47 87] [--max 50]
"""
import argparse, gzip, json, re, sys, time, urllib.request
from pathlib import Path

import fotmob_client as F

DB_DIR = Path("data/foot_db")
LEAGUES = {47: "Premier League", 87: "LaLiga", 54: "Bundesliga", 55: "Serie A", 53: "Ligue 1",
           42: "Champions League", 73: "Europa League"}
SEASONS = ("2024/2025", "2025/2026", "2026/2027")
DELAY = 0.6     # politesse : au moins 0,6 s entre deux pages
# Copie compressee versionnee (saisons utiles en production) : la veille GitHub en part au lieu de
# retelecharger ~2 600 pages (6 h par tranches) ; elle n'ajoute ensuite que les nouveaux matchs.
SEED = Path("data/foot_db_seed.json.gz")
SEED_SEASONS = ("2024/2025", "2025/2026", "2026/2027")   # 2024-25 : 1re saison du test du bot de nuit (09/11/2026)


def _path(lid, season):
    return DB_DIR / f"{lid}_{season.replace('/', '-')}.json"


def load(lid, season):
    p = _path(lid, season)
    if not p.exists() and SEED.exists():
        seed_from_snapshot()
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def seed_from_snapshot():
    """Recree les fichiers absents a partir de la copie versionnee (une fois)."""
    DB_DIR.mkdir(parents=True, exist_ok=True)
    data = json.loads(gzip.decompress(SEED.read_bytes()).decode("utf-8"))
    for key, db in data.items():
        p = DB_DIR / f"{key}.json"
        if not p.exists():
            p.write_text(json.dumps(db, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def write_snapshot(seasons=SEED_SEASONS):
    """Copie compressee des saisons utiles (a commiter apres une mise a jour locale complete)."""
    data = {}
    for lid in LEAGUES:
        for s_ in seasons:
            p = _path(lid, s_)
            if p.exists(): data[p.stem] = json.loads(p.read_text(encoding="utf-8"))
    SEED.write_bytes(gzip.compress(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), 9))
    return SEED.stat().st_size


def ext_targets():
    """[(competition, saison)] du registre foot_comps (championnats des clubs europeens, coupes nationales, C4,
    selections...) hors perimetre historique LEAGUES, saison la plus recente d'abord."""
    try:
        import foot_comps
        comps = foot_comps.load()
    except Exception as e:
        print(f"  [!] registre foot_comps : {type(e).__name__}: {e}"); return []
    out = []
    for lid, c in comps.items():
        for s in sorted(c.get("seasons") or [], reverse=True):
            if lid in LEAGUES and s in SEASONS: continue
            out.append((lid, s))
    rank = lambda lid: (0 if comps[lid]["kind"] == "euro" else 1 if lid in foot_comps.TOP5_CUPS else
                        2 if comps[lid]["kind"] == "league" else 3 if comps[lid]["kind"] == "intl" else 4)
    # saison en cours d'abord, puis C4 > coupes nationales du Top 5 > championnats > selections > autres coupes
    return sorted(out, key=lambda x: (x[1][:4] != "2026", rank(x[0]), x[0]))


def load_all_ext():
    """Toute la base (perimetre historique + extension) : forme, profil tactique, joueurs, cartons (descriptif).
    Le modele de forces (foot_sim_run.build_state) reste sur LEAGUES tant que l'extension n'est pas validee."""
    out = load_all()
    for lid, s in ext_targets():
        for mid, r in load(lid, s).items():
            out.setdefault(mid, r)
    return out


def update_all(seasons, budget=None):
    """Perimetre historique d'abord (saisons demandees), puis l'extension, dans le meme budget (secondes).
    Renvoie (ajouts historiques, ajouts extension)."""
    t0 = time.time()
    core = update(list(LEAGUES), list(seasons), budget=budget)
    left = None if budget is None else budget - (time.time() - t0)
    ext = 0
    for lid, s in ext_targets():
        if left is not None and left <= 5: break
        t1 = time.time()
        ext += update([lid], [s], budget=left, quiet=True)
        if left is not None: left -= time.time() - t1
    return core, ext


def load_all(leagues=LEAGUES, seasons=SEASONS):
    out = {}
    for lid in leagues:
        for s in seasons:
            for mid, r in load(lid, s).items():
                out[mid] = r
    return out


def fixtures(lid, season, ttl=6 * 3600):
    """ttl court (foot_sim_run.live_status) : etat des matchs du jour (commence, termine, score)."""
    d = {} if F.api_refused() else (F.fetch(f"https://www.fotmob.com/api/data/leagues?id={lid}&season={season.replace('/', '%2F')}",
                                            ttl=ttl) or {})
    fx = ((d.get("fixtures") or {}).get("allMatches")) or []
    # 03/12/2026 : l'API repond 401 depuis la nuit (simulation foot vide, plus de pick foot) -> page publique de la ligue
    return fx or F.page_fixtures(lid, season, ttl=ttl)


def _page(mid, fresh=False):
    """fresh : contourne le cache CDN (10 min) pour l'etat d'un match en cours (Analyse live)."""
    time.sleep(DELAY)
    F._throttle()
    url = f"https://www.fotmob.com/match/{mid}" + (f"?t={int(time.time())}" if fresh else "")
    raw = urllib.request.urlopen(urllib.request.Request(url, headers=F.HEADERS),
                                 timeout=25).read()
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', raw.decode("utf-8", "ignore"), re.S)
    return json.loads(m.group(1))["props"]["pageProps"] if m else None


def _minutes(perf, starter, end):
    """(entree, sortie, raison de sortie) depuis performance.substitutionEvents."""
    t_in, t_out, why = (0 if starter else None), None, ""
    for e in (perf or {}).get("substitutionEvents") or []:
        if e.get("type") == "subIn": t_in = e.get("time")
        elif e.get("type") == "subOut": t_out, why = e.get("time"), e.get("reason") or ""
    if t_in is None: return None, None, ""
    return t_in, (t_out if t_out is not None else end), why


# ─── Stats detaillees des joueurs (Wilson, 03/12/2026 : notes /100 facon FIFA, « le plus realiste possible ») ─────
# Page de match FotMob, content.playerStats : ~45 stats par joueur, dont des mesures physiques (vitesse de pointe,
# distance, sprints). Stockees en listes dans l'ordre de PS_KEYS (puis les tentatives de PS_TOTAL) pour garder la base
# compacte : rec["ps"] = {id joueur: [valeurs]}, None si la stat manque. Changer l'ordre = augmenter PS_V.
PS_V = 1
PS_KEYS = ("minutes_played", "rating_title", "goals", "assists", "expected_goals", "expected_goals_non_penalty",
           "expected_goals_on_target_variant", "expected_assists", "total_shots", "ShotsOnTarget", "big_chance_missed_title",
           "chances_created", "big_chance_created_team_title", "accurate_passes", "passes_into_final_third",
           "line_breaking_passes", "accurate_crosses", "long_balls_accurate", "touches", "touches_opp_box",
           "dribbles_succeeded", "dispossessed", "matchstats.headers.tackles", "interceptions", "recoveries", "clearances",
           "shot_blocks", "dribbled_past", "ground_duels_won", "aerials_won", "duel_won", "duel_lost", "fouls", "was_fouled",
           "defensive_actions", "physical_metrics_topspeed", "physical_metrics_distance_covered", "physical_metrics_running",
           "physical_metrics_sprinting", "physical_metrics_number_of_sprints", "saves", "goals_conceded",
           "expected_goals_on_target_faced", "goals_prevented", "corners", "Offsides", "errors_led_to_goal")
PS_TOTAL = ("accurate_passes", "accurate_crosses", "long_balls_accurate", "dribbles_succeeded", "ground_duels_won",
            "aerials_won")
PS_INDEX = {k: i for i, k in enumerate(PS_KEYS + tuple(k + "/n" for k in PS_TOTAL))}


def _num(x):
    if isinstance(x, bool) or x is None: return None
    if isinstance(x, float): return int(x) if x.is_integer() else round(x, 2)
    return x if isinstance(x, int) else None


def player_stats(pp):
    """{id joueur: [valeurs PS_KEYS + tentatives PS_TOTAL]} d'une page de match ({} si absent)."""
    out = {}
    for p in ((pp.get("content") or {}).get("playerStats") or {}).values():
        vals = {}
        for blk in p.get("stats") or []:
            for v in (blk.get("stats") or {}).values():
                k, st = v.get("key"), v.get("stat") or {}
                if k in PS_INDEX and k not in vals:
                    vals[k] = _num(st.get("value"))
                    if k in PS_TOTAL: vals[k + "/n"] = _num(st.get("total"))
        if vals and p.get("id") is not None:
            out[str(p["id"])] = [vals.get(k) for k in PS_INDEX]
    return out


def ps_get(row, key):
    """Valeur d'une stat dans une ligne de rec["ps"] (« accurate_passes/n » = passes tentees)."""
    i = PS_INDEX.get(key)
    return row[i] if i is not None and i < len(row) else None


def backfill_ps(budget=120, leagues=None, seasons=None):
    """Rattrape les stats detaillees des matchs deja en base (saison en cours d'abord, matchs recents d'abord), dans
    le budget (secondes). Renvoie (matchs completes, matchs restant a faire)."""
    t0, done, left = time.time(), 0, 0
    for season in (seasons or sorted(SEASONS, reverse=True)):
        for lid in (leagues or list(LEAGUES)):
            db = load(lid, season)
            todo = sorted((mid for mid, r in db.items() if r.get("ps_v") != PS_V), key=lambda m: db[m].get("date") or "",
                          reverse=True)
            if not todo: continue
            n0 = done
            for mid in todo:
                if time.time() - t0 > budget: break
                try:
                    pp = _page(mid)
                    if not pp or str((pp.get("general") or {}).get("matchId")) != str(mid): continue
                    db[mid]["ps"], db[mid]["ps_v"] = player_stats(pp), PS_V
                    done += 1
                except Exception as e:
                    print(f"  [err ps] {mid} : {type(e).__name__}: {e}", flush=True)
            left += sum(1 for r in db.values() if r.get("ps_v") != PS_V)
            if done > n0:
                _path(lid, season).write_text(json.dumps(db, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    if done: print(f"  [foot_db] stats joueurs : +{done} matchs, {left} restant(s)", flush=True)
    return done, left


def extract(pp, lid, season):
    g, c = pp.get("general") or {}, pp.get("content") or {}
    head = pp.get("header") or {}
    teams = head.get("teams") or [{}, {}]
    hid, aid = str(teams[0].get("id")), str(teams[1].get("id"))
    ev = ((c.get("matchFacts") or {}).get("events") or {}).get("events") or []
    extra = any(e.get("type") == "Half" and (e.get("halfStrShort") or "").upper() in ("ET", "EP", "PEN") for e in ev) \
        or any((e.get("time") or 0) > 100 for e in ev if e.get("type") in ("Goal", "Card", "Substitution"))
    end = 120 if extra else 90
    rec = {
        "id": str(g.get("matchId")), "league": lid, "season": season, "date": g.get("matchTimeUTCDate"),
        "round": g.get("matchRound"),
        "home": {"id": hid, "name": teams[0].get("name")}, "away": {"id": aid, "name": teams[1].get("name")},
        "score": [teams[0].get("score"), teams[1].get("score")], "extra_time": extra,
    }
    # Mi-temps : buts marques avant la pause
    ht = [0, 0]
    for e in ev:
        if e.get("type") == "Goal" and not e.get("isPenaltyShootoutEvent") and (e.get("time") or 0) <= 45:
            ht[0 if e.get("isHome") else 1] += 1
    rec["ht"] = ht
    rec["cards"] = [[e.get("time"), e.get("overloadTime") or 0, 1 if e.get("isHome") else 0,
                     str((e.get("player") or {}).get("id") or ""), e.get("card")]
                    for e in ev if e.get("type") == "Card"]
    # Joueurs : minutes jouees et raison de sortie
    red = {c_[3]: c_[0] for c_ in rec["cards"] if c_[4] in ("Red", "YellowRed")}
    players, unav = [], {}
    lu = c.get("lineup") or {}
    for side, key in ((1, "homeTeam"), (0, "awayTeam")):
        t = lu.get(key) or {}
        for starter, lst in ((True, t.get("starters") or []), (False, t.get("subs") or [])):
            for p in lst:
                pid = str(p.get("id"))
                t_in, t_out, why = _minutes(p.get("performance"), starter, end)
                if t_in is not None and pid in red and red[pid] < t_out:
                    t_out, why = red[pid], "red"
                players.append([pid, p.get("name"), side, int(starter), p.get("positionId") or p.get("usualPlayingPositionId"),
                                t_in, t_out, why, (p.get("performance") or {}).get("rating")])
        unav["home" if side else "away"] = [[str(u.get("id")), u.get("name"), (u.get("unavailability") or {}).get("type"),
                                            (u.get("unavailability") or {}).get("expectedReturn")]
                                           for u in t.get("unavailable") or []]
        rec["formation_" + ("home" if side else "away")] = t.get("formation")
    rec["players"], rec["unavailable"] = players, unav
    # Tirs
    rec["shots"] = [[1 if str(s.get("teamId")) == hid else 0, str(s.get("playerId")), s.get("min"), s.get("minAdded") or 0,
                     s.get("x"), s.get("y"), round(s.get("expectedGoals") or 0, 4), round(s.get("expectedGoalsOnTarget") or 0, 4),
                     s.get("eventType"), s.get("situation"), s.get("shotType"), int(bool(s.get("isOnTarget"))),
                     int(bool(s.get("isBlocked"))), int(bool(s.get("isOwnGoal"))), s.get("period")]
                    for s in (c.get("shotmap") or {}).get("shots") or []]
    rec["ps"], rec["ps_v"] = player_stats(pp), PS_V   # stats detaillees des joueurs (03/12/2026)
    return rec


def update(leagues, seasons, max_games=None, budget=None, quiet=False):
    """budget : secondes maximum (la veille constitue la base en plusieurs passages). Renvoie le nombre
    de matchs ajoutes."""
    DB_DIR.mkdir(parents=True, exist_ok=True)
    total, t0 = 0, time.time()
    for lid in leagues:
        for season in seasons:
            db = load(lid, season)
            fx = [m for m in fixtures(lid, season) if (m.get("status") or {}).get("finished")
                  and not (m.get("status") or {}).get("cancelled") and not (m.get("status") or {}).get("awarded")]
            todo = [m for m in fx if str(m["id"]) not in db]
            if max_games: todo = todo[:max_games]
            if todo or not quiet:
                print(f"=== {LEAGUES.get(lid, lid)} {season} : {len(fx)} matchs joues, {len(db)} en base, {len(todo)} a recuperer",
                      flush=True)
            for i, m in enumerate(todo, 1):
                if budget and time.time() - t0 > budget: break
                try:
                    pp = _page(m["id"])
                    if not pp or str((pp.get("general") or {}).get("matchId")) != str(m["id"]):
                        print(f"  [!] {m['id']} : page introuvable ou autre match", flush=True); continue
                    db[str(m["id"])] = extract(pp, lid, season)
                    total += 1
                except Exception as e:
                    print(f"  [err] {m['id']} : {type(e).__name__}: {e}", flush=True)
                if i % 25 == 0:
                    _path(lid, season).write_text(json.dumps(db, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
                    print(f"  {i}/{len(todo)}", flush=True)
            if todo or not quiet:
                _path(lid, season).write_text(json.dumps(db, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
            if budget and time.time() - t0 > budget: break
        if budget and time.time() - t0 > budget: break
    if total or not quiet: print(f"[OK] {total} matchs ajoutes", flush=True)
    return total


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--leagues", type=int, nargs="*", default=list(LEAGUES))
    ap.add_argument("--seasons", nargs="*", default=list(SEASONS))
    ap.add_argument("--max", type=int)
    ap.add_argument("--snapshot", action="store_true", help="ecrit la copie compressee versionnee")
    a = ap.parse_args()
    if a.snapshot:
        print(f"[OK] {SEED} : {write_snapshot() / 1e6:.1f} Mo")
    else:
        update(a.leagues, a.seasons, a.max)
