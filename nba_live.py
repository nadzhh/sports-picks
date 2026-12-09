"""
nba_live.py — Veille NBA : resimule un match des qu'une information le justifie, puis publie
la section « Simulation NBA » (nba_sim.html, chargee par index.html) sans regenerer tout le site.

Declencheurs, par match a venir dans les 36 h (cycle toutes les 10 min, plus serre avant les coups d'envoi) :
  - nouveau match, ou props DraftKings publiees depuis la derniere simulation : les picks doivent
    sortir le plus tot possible (l'avantage mesure est a la cote d'OUVERTURE) ;
  - statut d'un joueur modifie : rapport officiel NBA (toutes les 15 min), ESPN sinon ;
  - ligne Vegas deplacee (ecart >= 1,5 pt, total >= 3 pts) : le marche a recu une information ;
  - derniere simulation d'avant-match (coup d'envoi dans moins de 35 min : statuts definitifs) ;
  - simulation de plus de 3 h (cotes des props a jour pour le suivi des picks).
Matchs termines : resultats des picks et historique (nba_sim_bilan) mis a jour.

Usage : python nba_live.py              # un cycle
        python nba_live.py --loop       # veille tant qu'un match arrive dans les 36 h (budget --max-minutes)
        python nba_live.py --no-push    # sans commit / push (tests)
"""
import argparse, json, os, shutil, subprocess, sys, tempfile, time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import nba_sim_run as R
from nba_boxdb import BASE, _get, _lines, load_season, update_season
from nba_client import team_roster
from nba_props_hist import fetch_game_props, props_main_lines
from nba_sim_site import FRAGMENT, write_fragment
import nba_bankroll as BK
import nba_bankroll_site as BS
import foot_db
import foot_sim_run as FR
import foot_sim_site as FS
import foot_sim_bilan as FB
import ev_scan as EV
import site_today as ST

DIGEST_PATH = "data/telegram_digest.json"   # jour du dernier recapitulatif Telegram envoye (pas de doublon)
PUBLISHED = [FRAGMENT, R.OUT_PATH, str(R.PICKS_PATH), "data/nba_sim_history.json", BS.FRAGMENT, str(BK.BANK_PATH),
             FS.FRAGMENT, str(FR.OUT_PATH), str(FB.HIST_PATH), str(EV.PATH), DIGEST_PATH, "data/telegram_picks.json",
             "data/foot_competitions.json", "data/strategy_lab.json", ST.FRAGMENT, "data/boosts.json", "data/props_edge.json", "data/sentinel.json",
             "data/espn_foot_odds.json", "data/espn_nhl_odds.json", "data/foot_scorer_odds.json", "data/props_edge_track.json", "data/nba_results.json",
             "data/foot_bankroll.json", "foot_bankroll.html", "data/nhl_bankroll.json", "nhl_bankroll.html", "data/espn_foot_props.json", "data/foot_player_track.json", "data/foot_live_alerts.json",
             "data/nba_live_odds.json", "hockey.html"]
LAZY_DIRS = ["data/replays", "lazy/simana"]   # dossiers publies en entier (lazy/simana : Basket > Analyse simu, 18/11/2026)
# Foot (Top 5 + coupes d'Europe) : base mise a jour par tranches (premiere constitution en plusieurs
# passages), simulation toutes les 30 min, a chaque cycle quand un match approche (composition officielle)
FOOT_SEASONS = ("2026/2027", "2025/2026")   # saison en cours d'abord
FOOT_EVERY, FOOT_DB_BUDGET, FOOT_REFRESH = 30 * 60, 10 * 60, timedelta(hours=3)
FOOT_PS_BUDGET = 4 * 60   # rattrapage des stats joueurs foot (~5 000 pages, ~2 jours par tranches de 4 min)   # 10 min : extension de la base (04/11/2026)
LIVE_KEEP = timedelta(hours=4)   # NBA : suivi en direct apres le coup d'envoi
# Foot (16/11/2026) : « termine » vient du statut reel (foot_sim_run.live_status, decide par foot_sim_site.state) ;
# un match termine reste dans data/foot_sim.json, replie dans « Terminés » avec son score, jusqu'a 6 h apres le
# coup d'envoi (plafond : jamais garde indefiniment, meme sans statut)
FOOT_DONE_KEEP = timedelta(hours=6)
HORIZON = timedelta(hours=36)
FINAL_BEFORE = timedelta(minutes=35)
REFRESH_AGE = timedelta(hours=3)   # + resimulation immediate des matchs dont la video n'est pas a la version R.REPLAY_V
PROPS_AGE = timedelta(hours=1)
SPREAD_MOVE, TOTAL_MOVE = 1.5, 3.0
EVENTS_KEPT = 15
CONTINUE_FLAG = ".nba_live_continue"   # lu par le workflow : relancer la veille a la fin du job
STATUS_FR = {"out": "absent", "doubtful": "douteux", "questionable": "incertain", "probable": "probable",
             "day-to-day": "au jour le jour", "suspension": "suspendu", "": "disponible"}


def _t(iso):
    return datetime.fromisoformat(iso.replace("Z", "+00:00"))


def _status_diff(old_sig, new_sts, g):
    """Changements de statut lisibles : « T. Haliburton (IND) incertain → absent »."""
    old = dict(x.split(":", 1) for x in (old_sig or "").split("|") if ":" in x)
    new = {k: v for side in ("home", "away") for k, v in new_sts[side]["status"].items()}
    names, team = {}, {}
    for side in ("home", "away"):
        for p in team_roster(str(g[side].get("id")), ttl=12 * 3600):
            names[p["PLAYER_ID"]], team[p["PLAYER_ID"]] = p["PLAYER_NAME"], g[side].get("abbreviation", "")
    out = []
    for pid in sorted(set(old) | set(new)):
        a, b = old.get(pid, ""), new.get(pid, "")
        if a != b and pid in names:
            out.append(f"{names[pid]} ({team[pid]}) {STATUS_FR.get(a, a)} → {STATUS_FR.get(b, b)}")
    return out


def due_games(games, prev, report, now):
    """[(match, [raisons])] a resimuler."""
    due = []
    for g in games:
        p, why = prev.get(g["gid"]), []
        tip = _t(g["date"])
        if not p:
            why.append("première simulation")
        else:
            age = now - _t(p["sim_at"]) if p.get("sim_at") else REFRESH_AGE
            if tip - now <= FINAL_BEFORE and not p.get("final_sim"):
                why.append("dernière simulation avant le match")
            if age >= REFRESH_AGE:
                why.append("cotes rafraîchies")
            if p.get("replay") and p["replay"].get("v") != R.REPLAY_V:
                why.append("nouvelle version de la vidéo")
            if p.get("players") and not any(x.get("season") for x in p["players"]):
                why.append("moyennes de la saison réelle (tableau des joueurs)")   # simulations d'avant le 04/11/2026
            if not p.get("props") and age >= PROPS_AGE and props_main_lines(fetch_game_props(g["gid"])):   # pas les seuls paliers « X+ » (01/12/2026)
                why.append("props DraftKings publiées")
            summary = _get(f"{BASE}/summary?event={g['gid']}") or {}
            try:
                sts = R.statuses(g, report, summary)
                if R.signature(sts) != p.get("sig"):
                    why += _status_diff(p.get("sig"), sts, g) or ["statuts modifiés"]
            except Exception as e:
                print(f"  [!] statuts {g['gid']} : {type(e).__name__}: {e}")
            L, L0 = _lines(summary, str(g["home"].get("id"))) or {}, p.get("lines") or {}
            if L.get("home_spread") is not None and L0.get("home_spread") is not None \
                    and abs(L["home_spread"] - L0["home_spread"]) >= SPREAD_MOVE:
                why.append(f"écart Vegas {L0['home_spread']:+g} → {L['home_spread']:+g}")
            if L.get("total") and L0.get("total") and abs(L["total"] - L0["total"]) >= TOTAL_MOVE:
                why.append(f"total Vegas {L0['total']:g} → {L['total']:g}")
        if why:
            due.append((g, why))
    return due


def _git(*a, check=True):
    r = subprocess.run(["git", *a], capture_output=True, text=True)
    if check and r.returncode:
        raise RuntimeError(f"git {' '.join(a)} : {r.stderr.strip()[:300]}")
    return r


def publish(msg):
    """Commit des seuls fichiers NBA (jamais index.html : le cron principal le possede, d'ou aucun
    conflit possible entre les deux workflows), push master puis gh-pages."""
    try:   # onglet Aujourd'hui : picks du jour, matchs, Bankroll IA, avec les donnees de ce cycle
        ST.write_fragment()
    except Exception as e:
        print(f"  [!] today.html non ecrit : {type(e).__name__}: {e}")
    try:   # Hockey (07/12/2026) : picks du palier 🏒 et leur historique, charges par site_nav a l'ouverture
        import hockey_site
        hockey_site.write_fragment()
    except Exception as e:
        print(f"  [!] hockey.html non ecrit : {type(e).__name__}: {e}")
    _git("add", "-f", *[f for f in PUBLISHED if os.path.exists(f)])
    _git("add", "-A", "-f", *[d for d in LAZY_DIRS if os.path.exists(d)])
    if not _git("diff", "--cached", "--quiet", check=False).returncode:
        print("  [publication] rien de nouveau"); return False
    _git("commit", "-q", "-m", msg)
    for i in range(5):
        if _git("pull", "-q", "--rebase", "--autostash", "origin", "master", check=False).returncode:
            # Ne devrait pas arriver (fichiers disjoints) : on repart de master avec nos fichiers
            _git("rebase", "--abort", check=False)
            tmp = Path(tempfile.mkdtemp())
            for f in PUBLISHED + LAZY_DIRS:
                if os.path.exists(f): shutil.copytree(f, tmp / f) if os.path.isdir(f) else (
                    (tmp / f).parent.mkdir(parents=True, exist_ok=True), shutil.copy2(f, tmp / f))
            _git("reset", "-q", "--hard", "origin/master")
            for f in PUBLISHED + LAZY_DIRS:
                src = tmp / f
                if src.is_dir(): shutil.rmtree(f, ignore_errors=True); shutil.copytree(src, f)
                elif src.exists(): shutil.copy2(src, f)
            _git("add", "-f", *[f for f in PUBLISHED if os.path.exists(f)])
            _git("add", "-A", "-f", *[d for d in LAZY_DIRS if os.path.exists(d)])
            _git("commit", "-q", "-m", msg, check=False)
        if not _git("push", "-q", "origin", "HEAD:master", check=False).returncode:
            _git("push", "-q", "--force", "origin", "HEAD:gh-pages", check=False)
            print(f"  [publication] {msg}"); return True
        time.sleep(3 * (i + 1))
    print("  [!] publication impossible apres 5 tentatives"); return False


class Live:
    def __init__(self, n_sims, push, update=True):
        self.n_sims, self.push, self.update = n_sims, push, update
        self.day = datetime.now(timezone.utc).date()
        self.year, self.st, self.profiles = R.prepare(self.day, update)
        self.n_box = len(load_season(self.year))
        self.box_at = time.time()
        R._clean_replays()
        self.foot_st, self.foot_at = None, 0.0

    def refresh_box(self):
        """Matchs termines depuis le dernier passage -> base, etat du modele, resultats."""
        if not self.update or time.time() - self.box_at < 20 * 60: return False
        self.box_at = time.time()
        update_season(self.year)
        n = len(load_season(self.year))
        if n == self.n_box: return False
        print(f"  [base] {n - self.n_box} match(s) termine(s) : etat du modele reconstruit")
        self.n_box, self.st = n, R.build_state(self.year)
        return True

    def cycle(self):
        now = datetime.now(timezone.utc)
        new_results = self.refresh_box()
        games = [g for g in R.upcoming_games(now.date()) if _t(g["date"]) - now <= HORIZON]
        games = list({g["gid"]: g for g in games}.values())
        prev = {g["gid"]: g for g in R.load_out()}
        report = R.latest_report()
        due = due_games(games, prev, report, now)
        for g, why in due:
            print(f"  -> {g['away'].get('abbreviation')} @ {g['home'].get('abbreviation')} : {' ; '.join(why)}")
        # Video du match type gardee si seuls les cotes / props ont change
        keep_rp = {g["gid"]: prev[g["gid"]]["replay"] for g, why in due
                if (prev.get(g["gid"], {}).get("replay") or {}).get("v") == R.REPLAY_V and not self._reroll(why)}
        fresh = R.sim_games(self.st, [g for g, _ in due], self.n_sims, self.profiles, report, keep_rp) if due else []
        whys = {g["gid"]: why for g, why in due}
        for r in fresh:
            old = prev.get(r["gid"]) or {}
            r["final_sim"] = _t(r["date"]) - now <= FINAL_BEFORE
            ev = old.get("events") or []
            if old:   # la premiere simulation n'est pas un evenement
                ev = ev + [{"at": r["sim_at"], "txt": w} for w in whys[r["gid"]]]
            r["events"] = ev[-EVENTS_KEPT:]
        live = {g["gid"] for g in games}
        # matchs commences : gardes 4 h apres le coup d'envoi pour le suivi en direct (score ESPN dans le navigateur)
        keep = {gid: g for gid, g in prev.items() if gid in live or now - _t(g["date"]) < LIVE_KEEP}
        keep.update({r["gid"]: r for r in fresh})
        try:   # Basket > Resultats : lignes DraftKings des matchs termines, proba simu d'avant-match (18/11/2026)
            import nba_results
            res_changed = nba_results.refresh(now)
        except Exception as e:
            print(f"  [!] resultats NBA : {type(e).__name__}: {e}"); res_changed = False
        changed = bool(fresh) or new_results or res_changed or set(keep) != set(prev)
        if changed:
            R.save(list(keep.values()), fresh, self.year)
            write_fragment()
        bank = self.bankroll(fresh)
        self.espn_foot()     # avant foot() : la resimulation se declenche quand une cote de marche arrive
        foot = self.foot()
        ev = self.ev()
        fbank = self.foot_bankroll()
        hbank = self.hockey_bankroll()
        ev = " ; ".join(x for x in (ev, fbank, hbank, self.boosts(), self.digest(), self.lab(), self.improve_kick(), self.sentinel()) if x)
        self.health()
        try:   # cotes live ESPN des matchs en cours, collectees pour mesure (nba_live_odds, 03/12/2026)
            import nba_live_odds
            nba_live_odds.collect(now)   # pas de publication dediee : le fichier part avec les suivantes
        except Exception as e:
            print(f"  [!] cotes live : {type(e).__name__}: {e}")
        if (foot or ev) and not (changed or bank) and self.push:
            publish("Foot live : " + " ; ".join(x for x in (foot, ev) if x))
        if (changed or bank) and self.push:
            parts = [f"{r['away']['abbr']}@{r['home']['abbr']}" for r in fresh]
            publish("NBA live : " + (f"{len(fresh)} match(s) resimule(s) ({', '.join(parts[:6])})" if fresh
                                     else "resultats et liste des matchs" if changed else "bankroll") + bank)
        return games

    def telegram(self, *msgs, bank=False, topic=None):
        """Envoi Telegram : uniquement depuis GitHub Actions avec publication (jamais d'un poste local,
        dont le .env contient aussi le jeton du bot)."""
        if not (self.push and os.environ.get("GITHUB_ACTIONS")): return
        try:
            from notify import tg_send
            for m in msgs:
                if not m: continue
                parts, cur = [], ""
                for block in m.split("\n\n"):   # limite Telegram : 4 096 caracteres par message
                    if cur and len(cur) + len(block) > 3800: parts.append(cur); cur = ""
                    cur = f"{cur}\n\n{block}" if cur else block
                parts.append(cur)
                import notify
                chat = notify.TELEGRAM_CHAT_ID_BANKROLL if bank else None   # canal « Bankroll IA » / « Picks »
                topic = topic or ("bankroll" if bank else None)            # onglet du groupe « Pronos IA » (08/12)
                for part in parts: print("  [telegram] " + ("envoye" if tg_send(part, chat_id=chat, topic=topic) else "ECHEC"))
        except Exception as e:
            print(f"  [!] telegram : {type(e).__name__}: {e}")

    def bank_chart(self, st, sp, just):
        """Image du bilan de la journee de Bankroll IA quand tous ses paris sont regles (bank_report, Wilson 03/12/2026) :
        (chemin, legende) ou None. Marque le jour comme envoye dans l'etat (sauve et publie juste apres)."""
        if not (self.push and os.environ.get("GITHUB_ACTIONS")): return None
        try:
            import tempfile
            import bank_report as BR
            d = BR.due(st, just)
            if not d: return None
            out = os.path.join(tempfile.gettempdir(), f"bank_{sp}_{d}.png")
            cap = BR.render(st, sp, d, out)
            st["chart_sent"] = (st.get("chart_sent") or [])[-30:] + [d]
            return out, cap
        except Exception as e:
            print(f"  [!] image du bilan bankroll {sp} : {type(e).__name__}: {e}")
            return None

    def telegram_photo(self, chart, bank=True):
        """Envoi d'une image (sendPhoto) : uniquement depuis GitHub Actions, comme telegram()."""
        if not chart or not (self.push and os.environ.get("GITHUB_ACTIONS")): return
        try:
            import requests
            import notify
            chat, thread = notify.tg_target(notify.TELEGRAM_CHAT_ID_BANKROLL if bank else notify.TELEGRAM_CHAT_ID,
                                            "bankroll" if bank else "picks")
            data = {"chat_id": chat, "caption": chart[1], "parse_mode": "HTML"}
            if thread:
                data["message_thread_id"] = thread
            with open(chart[0], "rb") as fh:
                r = requests.post(f"https://api.telegram.org/bot{notify.TELEGRAM_BOT_TOKEN}/sendPhoto",
                                  data=data,
                                  files={"photo": fh}, timeout=60)
            # jamais l'URL (elle contient le jeton)
            print("  [telegram] image " + ("envoyee" if r.ok and r.json().get("ok") else f"ECHEC {r.status_code}"))
        except Exception as e:
            print(f"  [!] telegram image : {type(e).__name__}")

    def digest(self):
        """Un seul message Telegram par jour, vers 20 h (Paris) : les picks high value des 24 h suivantes,
        match par match (notify.build_hv_digest). Le jour envoye est publie (data/telegram_digest.json)
        pour qu'une relance de la veille ne renvoie pas le message."""
        if not (self.push and os.environ.get("GITHUB_ACTIONS")): return ""
        try:
            import notify
            now = datetime.now(timezone.utc)
            loc = notify._paris(now)
            if loc.hour < notify.DIGEST_HOUR_PARIS: return ""
            day = loc.strftime("%Y-%m-%d")
            try:
                done = json.loads(Path(DIGEST_PATH).read_text(encoding="utf-8")).get("day")
            except (OSError, ValueError):
                done = None
            if done == day: return ""
            import picks_du_jour as PJ   # 04/11/2026 : au plus 5 picks, esperance positive en probabilite recalee
            txt, picks = PJ.build(now)
            self.telegram(txt, topic="picks")
            PJ.record(picks, now)
            try:   # Bankroll IA : ses 1-2 paris conviction du soir parmi ces picks (06/11/2026)
                st = BK.load()
                placed = BK.decide_conviction(st, picks, now)
                if placed:
                    BK.save(st); BS.write_fragment()
                    self.telegram(BK.telegram_placed(placed, st), bank=True)
            except Exception as e:
                print(f"  [!] paris conviction : {type(e).__name__}: {e}")
            Path(DIGEST_PATH).write_text(json.dumps({"day": day, "at": now.isoformat(timespec="minutes")}), encoding="utf-8")
            return "recapitulatif Telegram des picks"
        except Exception as e:
            print(f"  [!] recapitulatif : {type(e).__name__}: {e}")
            return ""

    def foot_bankroll(self):
        """Bankroll IA foot (defi x2, foot_bankroll, 26/11/2026) : regle les paris termines, place ceux du jour (a
        partir de 9 h, cotes DraftKings fraiches de espn_foot), publie la page et previent le canal Bankroll IA."""
        try:
            import foot_bankroll as FBK
            import foot_bankroll_site as FBS
            msg = []
            try:   # alertes live de 2e mi-temps (pour Wilson, hors bankroll : pas de cote en direct)
                import foot_live_alerts as LA
                new, done = LA.check(), LA.settle()
                # 30/11/2026 (Wilson) : canal Bankroll IA = paris des 2 bankrolls seulement ; le reste -> Picks
                if new: self.telegram(LA.telegram(new))
                if done: self.telegram(LA.telegram_settled(done))
                if new or done: msg.append(f"alertes live : {len(new)} nouvelle(s), {len(done)} reglee(s)")
            except Exception as e:
                print(f"  [!] alertes live foot : {type(e).__name__}: {e}")
            st = FBK.load()
            fresh_state = not Path(str(FBK.PATH)).exists()
            sig = [c.get("status") for c in st.get("challenges") or []]   # relance de defi (data/defi_reset.json)
            settled = FBK.settle(st)
            placed = FBK.decide(st)
            new_ch = sig != [c.get("status") for c in st.get("challenges") or []]
            if not (settled or placed or fresh_state or new_ch or msg or not Path(FBS.FRAGMENT).exists()): return ""
            chart = self.bank_chart(st, "foot", settled) if settled else None
            FBK.save(st); FBS.write_fragment()
            self.telegram(FBK.telegram_placed(placed, st) if placed else None,
                          FBK.telegram_settled(settled, st) if settled else None, bank=True)
            self.telegram_photo(chart)
            print(f"  [bankroll foot] capital {FBK.equity(st):.2f} EUR, {len(settled)} regle(s), {len(placed)} place(s)")
            return " ; ".join([f"bankroll foot : {len(placed)} pari(s) place(s), {len(settled)} regle(s)"] + msg)
        except Exception as e:
            print(f"  [!] bankroll foot : {type(e).__name__}: {e}")
            return ""

    def hockey_bankroll(self):
        """🏒 Bankroll IA hockey (Wilson, 08/12/2026 : « rajoute une bankroll hockey, comme ca plus de quiproquo ») : meme
        moteur de defi (foot_bankroll, sp="nhl"), matchs NHL (cotes espn_nhl_odds, relevees par espn_foot), reglement au
        score ESPN ; page nhl_bankroll.html ; canal Bankroll IA comme les deux autres."""
        try:
            import foot_bankroll as FBK
            import foot_bankroll_site as FBS
            path = FBK.CFG["nhl"]["path"]
            fresh_state = not Path(str(path)).exists()
            st = FBK.load(sp="nhl")
            sig = [c.get("status") for c in st.get("challenges") or []]
            n_mv, src, src_sp = FBK.move_in(st, "nhl")   # paris deplaces (data/bankroll_move.json, 08/12/2026)
            settled = FBK.settle(st, sp="nhl")
            placed = FBK.decide(st, sp="nhl")
            new_ch = sig != [c.get("status") for c in st.get("challenges") or []]
            if not (settled or placed or fresh_state or new_ch or n_mv or src or not Path(FBS.HFRAGMENT).exists()): return ""
            chart = self.bank_chart(st, "nhl", settled) if settled else None
            FBK.save(st, sp="nhl"); FBS.write_nhl_fragment(st)
            if src is not None:   # source apres la destination : un pari ne peut pas disparaitre des deux
                FBK.save(src, sp=src_sp)
                if src_sp == "nba": BS.write_fragment()
                elif src_sp == "foot": FBS.write_fragment()
                print(f"  [bankroll hockey] {n_mv} pari(s) recu(s) de la bankroll {src_sp}")
            self.telegram(FBK.telegram_placed(placed, st, "nhl") if placed else None,
                          FBK.telegram_settled(settled, st, "nhl") if settled else None, bank=True)
            self.telegram_photo(chart)
            print(f"  [bankroll hockey] capital {FBK.equity(st):.2f} EUR, {len(settled)} regle(s), {len(placed)} place(s)")
            return (f"bankroll hockey : {len(placed)} pari(s) place(s), {len(settled)} regle(s)"
                    + (f", {n_mv} deplace(s) depuis {src_sp}" if n_mv else ""))
        except Exception as e:
            print(f"  [!] bankroll hockey : {type(e).__name__}: {e}")
            return ""

    def bankroll(self, fresh):
        """Bankroll IA : regle les paris termines, place les nouveaux sur les matchs simules a l'instant
        (cote actuelle ; une simulation plus ancienne aurait une cote perimee)."""
        try:
            st = BK.load()
            before = {b["id"] for b in st["bets"] if b["status"] == "open"}
            box = load_season(self.year)
            n_set = BK.settle(st, box)
            try:   # picks postes sur le canal « Picks » : reglement (suivi du canal)
                import picks_du_jour as PJ
                PJ.resolve(box)
            except Exception as e:
                print(f"  [!] picks du jour : {type(e).__name__}: {e}")
            try:
                import nba_props_edge as PE
                PE.resolve()
            except Exception as e:
                print(f"  [!] props du soir (reglement) : {type(e).__name__}: {e}")
            try:   # suivi reel par type (DraftKings / combinees deduites) et par stat
                import props_edge_track as PT
                PT.resolve()
            except Exception as e:
                print(f"  [!] suivi des props (reglement) : {type(e).__name__}: {e}")
            try:   # labo des strategies
                import strategy_lab as SL
                SL.resolve(box)
            except Exception as e:
                print(f"  [!] labo (reglement) : {type(e).__name__}: {e}")
            # 27/11/2026 : la bankroll NBA passe au moteur de defi (foot_bankroll, sp="nba", paliers securises)
            import foot_bankroll as FBK
            sig = [c.get("status") for c in st.get("challenges") or []]   # relance de defi (data/defi_reset.json)
            d_set = FBK.settle(st, box, sp="nba")
            placed = FBK.decide(st, sp="nba")
            new_ch = sig != [c.get("status") for c in st.get("challenges") or []]
            if not (n_set or d_set or placed or new_ch or not Path(BS.FRAGMENT).exists()): return ""
            chart = self.bank_chart(st, "nba", d_set) if d_set else None
            BK.save(st); BS.write_fragment()
            settled = [b for b in st["bets"] if b["id"] in before and b["status"] != "open" and b.get("mode") != "défi"]
            self.telegram(FBK.telegram_placed(placed, st, "nba") if placed else None,
                          BK.telegram_settled(settled, st) if settled else None,
                          FBK.telegram_settled(d_set, st, "nba") if d_set else None, bank=True)
            self.telegram_photo(chart)
            for b in placed:
                print(f"  [bankroll] {b['kind']} {b['stake']:.2f} EUR @ {b['odds']:.2f} : "
                      + " + ".join(f"{l['name']} {l['side']}{l['line']:g} {l['stat']}" for l in b["legs"]))
            print(f"  [bankroll] capital {BK.equity(st):.2f} EUR, {n_set + len(d_set)} pari(s) regle(s), {len(placed)} place(s)")
            return f" ; bankroll : {len(placed)} pari(s) place(s), {n_set + len(d_set)} regle(s)"
        except Exception as e:
            print(f"  [!] bankroll : {type(e).__name__}: {e}")
            return ""

    def sentinel(self):
        """Sentinelle des bots (sentinel.py) : au plus une verification par heure, alertes sur le canal Picks.
        Renvoie un resume quand il y a une alerte, pour que l'etat soit publie (pas de double alerte au run suivant)."""
        if not (self.push and os.environ.get("GITHUB_ACTIONS")) or time.time() - getattr(self, "_sentinel_at", 0) < 3600:
            return ""
        self._sentinel_at = time.time()
        try:
            import sentinel as SN
            msgs = SN.check()
            if msgs: self.telegram(*msgs)
            return f"sentinelle : {len(msgs)} message(s)" if msgs else ""
        except Exception as e:
            print(f"  [!] sentinelle : {type(e).__name__}: {e}")
            return ""

    def improve_kick(self):
        """Relance le bot d'amelioration (improve.yml) s'il n'a pas tourne aujourd'hui a 6 h 30 UTC : la planification
        GitHub peut prendre des heures de retard (validation foot du 05/11 : prevue 4 h 41, lancee 12 h 42). Une fois par
        jour, seulement si aucune execution du jour n'existe. Jeton GH_TOKEN lu dans l'environnement, jamais affiche."""
        now = datetime.now(timezone.utc)
        day = now.strftime("%Y-%m-%d")
        if getattr(self, "_kicked", None) == day or now.hour * 60 + now.minute < 390 or not os.environ.get("GH_TOKEN"):
            return ""
        try:
            if json.loads(Path("data/improve_report.json").read_text(encoding="utf-8"))["last"]["at"][:10] == day:
                self._kicked = day; return ""
        except (OSError, ValueError, KeyError):
            pass
        try:
            import requests
            repo = os.environ.get("GITHUB_REPOSITORY", "nadzhh/sports-picks")
            h = {"Authorization": f"Bearer {os.environ['GH_TOKEN']}", "Accept": "application/vnd.github+json"}
            api = f"https://api.github.com/repos/{repo}/actions/workflows/improve.yml"
            runs = requests.get(f"{api}/runs", params={"created": f">={day}"}, headers=h, timeout=20).json()
            self._kicked = day
            R = runs.get("workflow_runs") or []
            # deja lance (en cours ou reussi), ou deja relance une fois apres un echec : rien
            if any(x.get("conclusion") != "failure" for x in R) or len(R) >= 2: return ""
            r = requests.post(f"{api}/dispatches", json={"ref": "master"}, headers=h, timeout=20)
            print(f"  [bot] relance du bot d'amelioration : HTTP {r.status_code}")
            return "bot d'amelioration relance" if r.status_code == 204 else ""
        except Exception as e:
            print(f"  [!] relance du bot : {type(e).__name__}")
            return ""

    def boosts(self):
        """Cotes boostees Winamax (boosts.py) : releve au plus toutes les 2 h sur la page publique, prix juste, verdict.
        Avant le recapitulatif de 20 h, qui les reprend."""
        try:
            import boosts as BO
            n = BO.scan()
            return f"cotes boostees : {n}" if n else ""
        except Exception as e:
            print(f"  [!] cotes boostees : {type(e).__name__}: {e}")
            return ""

    def lab(self):
        """Labo des strategies (strategy_lab.py) : a 20 h chaque strategie choisit ses 10 paris ; a chaque cycle, derniere
        cote vue avant le match (CLV). Le reglement se fait avec la bankroll (feuilles de match)."""
        try:
            import strategy_lab as SL
            n = SL.decide()
            SL.update_prices()
            try:   # props du soir facon PropsEdge (nba_props_edge) : suivi reel de ceux affiches
                import nba_props_edge as PE
                cards = PE.candidates()
                PE.record(cards)
            except Exception as e:
                cards = None
                print(f"  [!] props du soir : {type(e).__name__}: {e}")
            if cards is not None:
                try:   # suivi reel detaille (props_edge_track) : type, cote DK, rang, derniere ligne vue
                    import props_edge_track as PT
                    PT.record(cards)
                except Exception as e:
                    print(f"  [!] suivi des props : {type(e).__name__}: {e}")
            try:   # CLV des picks postes sur le canal (05/11/2026)
                import picks_du_jour as PJ
                PJ.update_close()
            except Exception as e:
                print(f"  [!] CLV picks du jour : {type(e).__name__}: {e}")
            return f"labo des strategies : {n} paris" if n else ""
        except Exception as e:
            print(f"  [!] labo : {type(e).__name__}: {e}")
            return ""

    def health(self):
        """Alerte Telegram (1 par jour) si les value bets ne relevent plus aucune cote depuis 30 h : cles absentes,
        quota epuise, API en erreur. Le 30/10-04/11/2026 la veille a tourne 5 jours sans cle sans que personne le voie."""
        if not (self.push and os.environ.get("GITHUB_ACTIONS")): return
        try:
            st = EV.load()
            ok = st.get("ok_at") or st.get("scanned_at")
            now = datetime.now(timezone.utc)
            day = now.strftime("%Y-%m-%d")
            if not ok or now - _t(ok) < timedelta(hours=30) or st.get("alert_day") == day: return
            keys = [n for n, k in EV._keys()]
            self.telegram(f"⚠️ <b>Value bets à l'arrêt</b> : aucune cote Pinnacle relevée depuis {int((now - _t(ok)).total_seconds() // 3600)} h "
                          f"(clés The Odds API présentes : {', '.join(keys) or 'aucune'} ; quota : {st.get('quota')}). "
                          "La Bankroll IA ne peut plus jouer ses value bets.")
            st["alert_day"] = day
            EV.save(st)
        except Exception as e:
            print(f"  [!] sante : {type(e).__name__}: {e}")

    def espn_foot(self):
        """Cotes DraftKings du foot via ESPN (gratuit, toutes les 2 h) : cote de marche quand Pinnacle manque."""
        if not self.update: return
        try:
            import espn_foot_odds as EF
            if EF.due(): EF.scan()
        except Exception as e:
            print(f"  [!] cotes foot ESPN : {type(e).__name__}: {e}")
        try:   # NHL (07/12/2026) : lignes de match de la Bankroll IA basket
            import espn_nhl_odds as NHL
            if NHL.due(): NHL.scan()
        except Exception as e:
            print(f"  [!] cotes NHL ESPN : {type(e).__name__}: {e}")

    def ev(self):
        """Value bets (cotes francaises vs cote juste Pinnacle) : ~2 balayages par jour (quota The Odds API)."""
        if not self.update or not EV.due(): return ""
        try:
            new = EV.scan()
            write_fragment(); FS.write_fragment()      # cartes « Value bets » et calculateur des vues Picks
            if new:
                self.telegram(EV.telegram_msg(new), topic="picks")
                st = BK.load()                         # la Bankroll IA joue les value bets (avantage valide)
                placed = BK.decide_value(st, new)
                if placed:
                    BK.save(st); BS.write_fragment()
                    self.telegram(BK.telegram_placed(placed, st), bank=True)
            return f"value bets : {len(new)} nouveau(x)"
        except Exception as e:
            print(f"  [!] value bets : {type(e).__name__}: {e}")
            return ""

    def foot(self):
        """Simulation foot : nouveaux matchs, simulations de plus de 3 h, et composition officielle
        attendue a moins de 2 h du coup d'envoi. Renvoie un resume si quelque chose a ete publie."""
        try:
            now = datetime.now(timezone.utc)
            prev = {g["id"]: g for g in (json.loads(FR.OUT_PATH.read_text(encoding="utf-8")).get("games") or [])}                 if FR.OUT_PATH.exists() else {}
            ended = self.foot_status(prev, now)   # statut reel des matchs commences, a chaque cycle (appels legers)
            soon = any(timedelta(0) < _t(g["ko"]) - now <= timedelta(hours=2) for g in prev.values())
            if not soon and time.time() - self.foot_at < FOOT_EVERY:
                if not ended: return ""
                # match(s) fini(s) entre deux passages : on publie la liste a jour sans resimuler ni toucher a la base
                self.foot_save({gid: g for gid, g in prev.items() if now - _t(g["ko"]) < FOOT_DONE_KEEP}, now)
                return f"{ended} match(s) foot termine(s)"
            self.foot_at = time.time()
            # base : perimetre du modele d'abord, puis l'extension (C4, championnats des clubs europeens, coupes
            # nationales, selections : foot_comps), dans le meme budget
            added, ext = foot_db.update_all(FOOT_SEASONS, budget=FOOT_DB_BUDGET) if self.update else (0, 0)
            if self.update:   # stats detaillees des joueurs (notes /100), rattrapees par tranches (03/12/2026)
                try:
                    foot_db.backfill_ps(budget=FOOT_PS_BUDGET)
                except Exception as e:
                    print(f"  [!] stats joueurs foot : {type(e).__name__}: {e}")
                try:   # buteurs / passeurs du soir contre la realite (recalage des passeurs, 03/12/2026)
                    import foot_player_props as FP
                    FP.track()
                except Exception as e:
                    print(f"  [!] suivi joueurs foot : {type(e).__name__}: {e}")
            if added or self.foot_st is None or getattr(self, "foot_ext", None) != FR.model_ext():
                self.foot_ext = FR.model_ext()      # base etendue validee (foot_validate.py) ou non
                self.foot_st = FR.build_state(ext=self.foot_ext)
            if added or ext:
                FR._RECS.clear()   # forme, profil tactique, joueurs relus avec les nouveaux matchs
            games = FR.upcoming(48)
            due = []
            for g in games:
                p = prev.get(g["id"])
                if not p or now - _t(p["sim_at"]) >= FOOT_REFRESH or (p.get("replay") or {}).get("v") != 2 or not (p.get("shots") or {}).get("lines")                         or not (p.get("home_info") or {}).get("players") or "style" not in p:
                    due.append(g)      # (v != 2 : video de l'ancien format ; sans « shots.lines » : avant les lignes de tirs recalees)
                elif FR.ANCHOR and not p.get("anchor") and FR.market_fair(g):
                    due.append(g)      # cote Pinnacle arrivee depuis la simulation : on l'ancre (09/11/2026)
                elif _t(g["ko"]) - now <= timedelta(minutes=120) and now - _t(p["sim_at"]) >= timedelta(minutes=15)                         and "officielle" not in (p["home_info"]["lineup"], p["away_info"]["lineup"]):
                    due.append(g)      # composition officielle attendue : on reverifie
            fresh = []
            for g in due:
                try:
                    r = FR.run_game(self.foot_st, g, self.n_sims)
                    old = prev.get(g["id"])
                    if old and r["home_info"]["lineup"] == old["home_info"]["lineup"]                             and r["away_info"]["lineup"] == old["away_info"]["lineup"] and now - _t(old["sim_at"]) < FOOT_REFRESH:
                        continue   # composition toujours pas officielle : rien de neuf a publier
                    fresh.append(r)
                except Exception as e:
                    print(f"  [!] foot {g['id']} : {type(e).__name__}: {e}")
            live = {g["id"] for g in games}
            keep = {gid: g for gid, g in prev.items() if gid in live or now - _t(g["ko"]) < FOOT_DONE_KEEP}
            keep.update({r["id"]: r for r in fresh})
            added_hist = 0     # historique des tirs L5/L10/L20 (05/11/2026) : ajoute sans resimuler
            for p in keep.values():
                if "shots_hist" not in p and _t(p["ko"]) > now:
                    p["shots_hist"] = FR.shots_hist_pair(p); added_hist += 1
                if _t(p["ko"]) > now and FR.foot_calib.ensure(p): added_hist += 1   # recalage (05/11/2026)
            FB.archive(fresh)                      # historique : derniere simulation d'avant-match
            resolved = FB.resolve()                # et resultats des matchs termines
            if not fresh and not resolved and not added_hist and not ended and set(keep) == set(prev): return ""
            self.foot_save(keep, now)
            print(f"  [foot] {len(fresh)} match(s) simule(s), {len(keep)} affiches, base +{added}, {resolved} resultat(s)")
            return f"{len(fresh)} match(s) foot simule(s)"
        except Exception as e:
            print(f"  [!] foot : {type(e).__name__}: {e}")
            return ""

    @staticmethod
    def foot_status(prev, now):
        """Releve le statut reel (ESPN, sinon FotMob) des matchs commences et pas encore donnes termines ; l'ecrit
        dans chaque match (g["status"]). Renvoie le nombre de matchs passes a « termine »."""
        todo = [g for g in prev.values() if _t(g["ko"]) <= now < _t(g["ko"]) + FOOT_DONE_KEEP
                and (g.get("status") or {}).get("state") != "post"]
        if not todo: return 0
        try:
            sts = FR.live_status(todo)
        except Exception as e:
            print(f"  [!] foot statut : {type(e).__name__}: {e}")
            return 0
        ended = 0
        for g in todo:
            s = sts.get(g["id"])
            if not s: continue
            if s["state"] == "post":
                ended += 1
                print(f"  [foot] termine : {g['home']['name']} - {g['away']['name']} {s.get('score')} ({s['src']} {s.get('detail')})")
            g["status"] = dict(s, at=now.isoformat(timespec="minutes"))
        return ended

    @staticmethod
    def foot_save(keep, now):
        FR.OUT_PATH.write_text(json.dumps({"generated_at": now.isoformat(timespec="seconds"),
                                           "games": sorted(keep.values(), key=lambda g: g["ko"])}, ensure_ascii=False),
                               encoding="utf-8")
        FS.write_fragment()

    @staticmethod
    def _reroll(why):
        return any(not w.startswith(("cotes rafraîchies", "props DraftKings", "écart Vegas", "total Vegas", "moyennes de la saison"))
                   for w in why)

    def next_wake(self, games, interval):
        """Prochain reveil : intervalle normal, ou juste a temps pour la derniere simulation d'un match."""
        now = datetime.now(timezone.utc)
        wake = now + timedelta(seconds=interval)
        for g in games:
            t = _t(g["date"]) - FINAL_BEFORE + timedelta(minutes=2)
            if now < t < wake: wake = t
        return max((wake - now).total_seconds(), 60)


def other_work(now):
    """Raisons de rester en veille sans match NBA dans les 36 h (09/12/2026 : pause de la NBA Cup ; la veille s'est
    arretee a 03:04 UTC pendant Spurs @ Grizzlies -> pari De'Aaron Fox jamais regle, soiree de C1 et NHL sans veille) :
    un pari ouvert dans une bankroll, un match de foot ou de NHL qui commence dans les 36 h ou a commence il y a
    moins de 4 h (cotes ESPN relevees par la veille elle-meme)."""
    why = []
    for f in ("data/nba_bankroll.json", "data/foot_bankroll.json", "data/nhl_bankroll.json"):
        try:
            if any(b.get("status") == "open" for b in json.loads(Path(f).read_text(encoding="utf-8")).get("bets", [])):
                why.append(f"pari ouvert ({Path(f).stem})")
        except (OSError, ValueError):
            pass
    for f, lab in (("data/espn_foot_odds.json", "foot"), ("data/espn_nhl_odds.json", "NHL")):
        try:
            fair = json.loads(Path(f).read_text(encoding="utf-8")).get("fair") or {}
            if any(-timedelta(hours=4) <= _t(v["commence"]) - now <= HORIZON for v in fair.values() if v.get("commence")):
                why.append(f"match {lab} dans les 36 h ou en cours")
        except (OSError, ValueError, KeyError):
            pass
    return why


def code_changed(start):
    """Vrai si le code publie sur master (.py, .js, ce workflow) differe de celui charge au demarrage : la veille
    se relance alors d'elle-meme (avant le 04/11/2026, il fallait annuler le run a la main)."""
    if not start or _git("fetch", "-q", "origin", "master", check=False).returncode: return False
    return _git("diff", "--quiet", start, "origin/master", "--", "*.py", "*.js", ".github/workflows/nba-live.yml",
                check=False).returncode == 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--loop", action="store_true")
    ap.add_argument("--interval", type=int, default=600, help="secondes entre deux cycles a moins de 6 h d'un match")
    ap.add_argument("--idle", type=int, default=1800, help="secondes entre deux cycles sinon (props, statuts)")
    ap.add_argument("--max-minutes", type=int, default=330)
    ap.add_argument("--sims", type=int, default=10000)
    ap.add_argument("--no-push", action="store_true")
    ap.add_argument("--no-update", action="store_true")
    a = ap.parse_args()
    t0 = time.time()
    live = Live(a.sims, not a.no_push, not a.no_update)
    Path(CONTINUE_FLAG).unlink(missing_ok=True)
    start = _git("rev-parse", "HEAD", check=False).stdout.strip() if a.loop else ""
    while True:
        # Code publie plus recent que le notre : on relance AVANT de publier quoi que ce soit (sinon la veille ecrase
        # les fiches du site avec l'ancien code, ex. bouton « Analyse approfondie » et tri disparus le 04/11/2026)
        if a.loop and not a.no_push and code_changed(start):
            Path(CONTINUE_FLAG).write_text(datetime.now(timezone.utc).isoformat(), encoding="utf-8")
            print("Nouveau code sur master (debut de cycle) : relance de la veille"); break
        print(f"=== Cycle {datetime.now(timezone.utc):%H:%M} UTC ===", flush=True)
        games = live.cycle()
        now = datetime.now(timezone.utc)
        soon = [g for g in games if timedelta(0) < _t(g["date"]) - now <= timedelta(hours=6)]
        try:   # grand match de foot dans les 2 h ou en cours : cycles de 10 min (compositions, alerte live de 2e MT)
            import foot_player_props as FP
            if not soon and FP.busy(now): soon = [None]
        except Exception:
            pass
        left = a.max_minutes * 60 - (time.time() - t0)
        other = [] if games or not a.loop else other_work(now)
        if not a.loop or not (games or other):
            print("Veille terminee" + (" : aucun match dans les 36 h, aucun pari ouvert" if a.loop else ""))
            break
        if other and not games:
            print("Pas de match NBA dans les 36 h, veille maintenue : " + ", ".join(other), flush=True)
        if a.loop and not a.no_push and code_changed(start):
            Path(CONTINUE_FLAG).write_text(now.isoformat(), encoding="utf-8")
            print("Nouveau code sur master : relance de la veille"); break
        if left < 15 * 60:
            # Budget du job epuise, des matchs arrivent : le workflow relance la veille (nba-live.yml)
            Path(CONTINUE_FLAG).write_text(now.isoformat(), encoding="utf-8")
            print("Budget epuise : relance demandee"); break
        time.sleep(min(live.next_wake(games, a.interval if soon else a.idle), left - 10 * 60))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    main()
