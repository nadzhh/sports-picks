"""Duel des IA : reglement au plus tot apres la fin des matchs (Wilson, 08/12/2026 : « comme tes paris a toi »).

Tourne dans le relais du chat (chat.yml : GitHub Actions, boucle continue, Claude Code deja installe avec le jeton
de l'abonnement) : toutes les 10 min, les pronostics dont le match est fini (debut + duree type + marge) partent chez
l'arbitre (Claude, recherche web, hors concours). Un « inconnu » (box score pas encore en ligne) est retente 30 min
plus tard ; au bout de 4 jours le pronostic est « non regle » et ne compte pas.

Fichiers (un seul ecrivain chacun, donc pas de conflit entre le PC et GitHub) :
- data/ia_duel.json          les pronostics, ecrits par le PC de Wilson (ia_duel.py, 14:30) ;
- data/ia_duel_results.json  les verdicts, ecrits ici ({"verdicts": {id: {resultat, constat, source, regle_le}}}) ;
- duel.html                  la page, regeneree par les deux (conflit de rebase -> on la regenere).

Usage local : `python ia_duel_settle.py` regle tout ce qui est du, publie, puis s'arrete.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

PARIS = ZoneInfo("Europe/Paris")
ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data" / "ia_duel.json"
RESULTS = ROOT / "data" / "ia_duel_results.json"

# duree type d'un match, coup d'envoi -> coup de sifflet final (minutes) ; + MARGE pour que le score soit en ligne
DUREE_MIN = {"foot": 115, "nba": 150, "nhl": 165}
DUREE_DEFAUT = 180
MARGE_MIN = 15
RETRY_MIN = 30            # « inconnu » : on redemande 30 min plus tard
GIVE_UP_DAYS = 4          # toujours introuvable 4 jours apres : « non regle », ne compte pas
TICK_S = 600              # le relais regarde toutes les 10 min s'il y a quelque chose a regler
BATCH = 12                # pronostics par appel a l'arbitre
ARBITRE_TIMEOUT_S = 1500


# ---------------------------------------------------------------- donnees

def load_db() -> dict:
    return json.loads(DATA.read_text(encoding="utf-8")) if DATA.exists() else {"runs": []}


def load_results() -> dict:
    if RESULTS.exists():
        d = json.loads(RESULTS.read_text(encoding="utf-8"))
        d.setdefault("verdicts", {})
        return d
    return {"verdicts": {}}


def save_results(res: dict, now: datetime):
    res["updated_at"] = now.isoformat(timespec="minutes")
    RESULTS.write_text(json.dumps(res, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")


def pick_id(run: dict, i: int, p: dict) -> str:
    """Identifiant stable d'un pronostic : jour, IA, rang et empreinte du pari (un reimport qui change le pari
    change l'identifiant : l'ancien verdict ne s'applique pas au nouveau pari)."""
    h = hashlib.sha1("|".join(str(p.get(k) or "") for k in ("match", "pari", "selection", "ligne")).encode("utf-8"))
    return f"{run['date']}|{run['ia']}|{i}|{h.hexdigest()[:6]}"


def merged(db: dict = None, res: dict = None) -> dict:
    """Pronostics + verdicts (pour la page) ; db n'est pas modifie."""
    db = json.loads(json.dumps(db if db is not None else load_db()))
    res = res if res is not None else load_results()
    v, co = res["verdicts"], res.get("compo") or {}
    for r in db.get("runs", []):
        for i, p in enumerate(r.get("picks", [])):
            pid = pick_id(r, i, p)
            if pid in co:
                p["compo"] = co[pid]          # pari joueur : compo confirmee / pari annule (ia_duel_compo)
            got = v.get(pid)
            if got:
                p.update(got)
    return db


def pick_start(p: dict, run_date: str) -> datetime:
    d = (p.get("date_match") or "")[:10] or run_date
    h = p.get("heure_paris") or ""
    try:
        return datetime.strptime(f"{d} {h[:5]}", "%Y-%m-%d %H:%M").replace(tzinfo=PARIS)
    except ValueError:      # heure inconnue : on attend le lendemain 09:00 (fin du perimetre de la demande)
        return datetime.strptime(run_date, "%Y-%m-%d").replace(tzinfo=PARIS) + timedelta(days=1, hours=9)


def pick_end(p: dict, run_date: str) -> datetime:
    dur = DUREE_MIN.get(str(p.get("sport") or "").lower(), DUREE_DEFAUT)
    return pick_start(p, run_date) + timedelta(minutes=dur + MARGE_MIN)


def due(db: dict, res: dict, now: datetime, tried: dict = None):
    """Pronostics termines, sans verdict, pas retentes depuis moins de RETRY_MIN."""
    tried = tried or {}
    out = []
    for r in db.get("runs", []):
        for i, p in enumerate(r.get("picks", [])):
            pid = pick_id(r, i, p)
            if pid in res["verdicts"] or now < pick_end(p, r["date"]):
                continue
            if pid in tried and now - tried[pid] < timedelta(minutes=RETRY_MIN):
                continue
            out.append((pid, r, p))
    out.sort(key=lambda t: pick_end(t[2], t[1]["date"]))
    return out


# ---------------------------------------------------------------- arbitre

def ask_referee(items) -> dict:
    """Claude Code en mode non interactif, recherche web seulement : verdict + preuve + source par pronostic."""
    # identifiants anonymes : l'arbitre (Claude) ne sait pas quelle IA a propose le pari (Claude concourt aussi)
    alias = {f"P{k + 1}": pid for k, (pid, _r, _p) in enumerate(items)}
    lines = []
    for (a, pid), (_pid, r, p) in zip(alias.items(), items):
        lines.append(json.dumps({"id": a, "sport": p.get("sport"), "date_match": (p.get("date_match") or r["date"])[:10],
                                 "heure_paris": p.get("heure_paris"), "competition": p.get("competition"),
                                 "match": p.get("match"), "marche": p.get("marche"), "periode": p.get("periode"),
                                 "joueur": p.get("joueur"),
                                 "selection": p.get("selection"), "ligne": p.get("ligne"), "pari": p.get("pari")},
                                ensure_ascii=False))
    prompt = ("Tu es l'arbitre neutre d'un concours de pronostics. Pour CHAQUE pari ci-dessous, cherche sur le web le "
              "résultat officiel (score final, stats du joueur dans le box score…) et dis si le pari est gagné. "
              "L'ordre domicile/extérieur du champ « match » peut être faux : identifie le match par les équipes et la date. "
              "Règles : NBA = prolongations comprises ; NHL = prolongation et tirs au but compris sauf marché « temps réglementaire » ; "
              "foot = 90 min + arrêts de jeu ; si une « periode » est indiquée (ex. 1re mi-temps), seule cette période compte. Joueur absent ou match reporté = « rembourse ». Si le match n'est pas "
              "encore terminé, si tu ne trouves pas de source fiable ou si le pari est ambigu, réponds « inconnu » "
              "plutôt que de deviner.\n\nParis (un JSON par ligne) :\n" + "\n".join(lines) +
              "\n\nRéponds UNIQUEMENT par un objet JSON : {\"<id>\": {\"resultat\": \"gagne|perdu|rembourse|inconnu\", "
              "\"constat\": \"<le fait vérifié, ex. score 4-2 ou 27 points>\", \"source\": \"<url>\"}, ...}")
    work = Path(tempfile.gettempdir()) / "ia_duel_arbitre"     # hors depot : ni CLAUDE.md ni reglages du projet
    work.mkdir(parents=True, exist_ok=True)
    claude = shutil.which("claude") or ("claude.cmd" if os.name == "nt" else "claude")
    cmd = [claude, "-p", "--output-format", "json", "--no-session-persistence",
           "--tools", "WebSearch,WebFetch", "--allowedTools", "WebSearch", "WebFetch",
           "--permission-mode", "dontAsk", "--setting-sources", "project"]
    if os.environ.get("CHAT_MODEL"):
        cmd += ["--model", os.environ["CHAT_MODEL"]]
    env = None
    if os.environ.get("GITHUB_ACTIONS"):     # environnement minimal : le jeton de l'abonnement, pas les secrets du relais
        env = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "CLAUDE_CODE_OAUTH_TOKEN", "TMPDIR") if k in os.environ}
    cp = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8", cwd=str(work), env=env,
                        timeout=ARBITRE_TIMEOUT_S)
    try:
        d = json.loads(cp.stdout)
    except ValueError:
        raise RuntimeError(f"claude -p code {cp.returncode} : {(cp.stderr or cp.stdout)[-300:]}")
    if d.get("is_error"):
        raise RuntimeError(f"claude -p : {str(d.get('result') or d.get('subtype'))[:300]}")
    txt = d.get("result") or ""
    dec = json.JSONDecoder()
    for m in re.finditer(r"\{", txt):
        try:
            obj, _ = dec.raw_decode(txt[m.start():])
        except ValueError:
            continue
        if isinstance(obj, dict) and set(alias) & set(obj):
            return {alias[a]: v for a, v in obj.items() if a in alias}
    raise RuntimeError("verdict de l'arbitre illisible : " + txt[:300])


def apply_verdicts(res: dict, db: dict, chunk, verdicts: dict, now: datetime) -> int:
    """Range les verdicts ; « non regle » apres GIVE_UP_DAYS. Renvoie le nombre de pronostics regles."""
    n = 0
    for pid, r, p in chunk:
        v = verdicts.get(pid) or {}
        out = {"gagne": "gagne", "perdu": "perdu", "rembourse": "rembourse"}.get(str(v.get("resultat", "")).strip().lower())
        if out:
            res["verdicts"][pid] = {"resultat": out, "constat": v.get("constat"), "source": v.get("source"),
                                    "regle_le": now.isoformat(timespec="minutes")}
            n += 1
        elif now >= pick_start(p, r["date"]) + timedelta(days=GIVE_UP_DAYS):
            res["verdicts"][pid] = {"resultat": "non_regle", "constat": v.get("constat") or "résultat introuvable",
                                    "regle_le": now.isoformat(timespec="minutes")}
    return n


# ---------------------------------------------------------------- publication (commune au PC et au relais)

def _git(*a, env=None):
    return subprocess.run(["git", *a], cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", timeout=180,
                          env=env)


def regen_page() -> bool:
    """Regenere duel.html depuis les donnees du depot ; vrai si la page a change."""
    import ia_duel_site
    sec = ia_duel_site.build_section()
    old = (ROOT / "duel.html").read_text(encoding="utf-8") if (ROOT / "duel.html").exists() else ""
    if sec and sec != old:
        ia_duel_site.write_fragment(sec)
        return True
    return False


def _resolve_rebase() -> bool:
    """Conflits possibles pendant le rebase : duel.html (derive : on le regenere) et les verdicts (union des deux
    cotes, si le PC a regle a la main pendant que le relais reglait). Tout autre conflit : on abandonne le rebase."""
    for _ in range(20):
        u = _git("diff", "--name-only", "--diff-filter=U").stdout.split()
        if not u:
            return True
        if not set(u) <= {"duel.html", "data/ia_duel_results.json"}:
            _git("rebase", "--abort")
            print(f"[duel] rebase abandonne, conflit sur {u}", flush=True)
            return False
        if "data/ia_duel_results.json" in u:
            sides = []
            for stage in (2, 3):
                s = _git("show", f":{stage}:data/ia_duel_results.json").stdout
                try:
                    sides.append(json.loads(s))
                except ValueError:
                    sides.append({"verdicts": {}})
            both = {"verdicts": {**sides[0].get("verdicts", {}), **sides[1].get("verdicts", {})},
                    "compo": {**sides[0].get("compo", {}), **sides[1].get("compo", {})},
                    "alertes": {**sides[0].get("alertes", {}), **sides[1].get("alertes", {})},
                    "updated_at": max(x.get("updated_at", "") for x in sides)}
            RESULTS.write_text(json.dumps(both, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
            _git("add", "data/ia_duel_results.json")
        if "duel.html" in u:
            _git("checkout", "--theirs", "duel.html")   # n'importe lequel : il est regenere juste apres
            regen_page()
            _git("add", "duel.html")
        if _git("-c", "core.editor=true", "rebase", "--continue").returncode and \
                not _git("diff", "--name-only", "--diff-filter=U").stdout.strip():
            # rien a continuer (commit devenu vide) : on le saute
            _git("rebase", "--skip")
    _git("rebase", "--abort")
    return False


LAST_ERROR = ""      # derniere erreur de publication / d'arbitrage, remontee par le relais dans data/relay_status.json


def _identity():
    """10/12/2026 : sur GitHub, le depot n'a pas d'auteur git -> chaque commit du duel etait refuse (« Author identity
    unknown ») : aucun verdict, aucune compo, aucune alerte publiee depuis le 08/12. Sur le PC, l'auteur de Wilson reste."""
    if os.environ.get("GITHUB_ACTIONS") and not _git("config", "user.email").stdout.strip():
        _git("config", "user.name", "sport-picks-bot")
        _git("config", "user.email", "actions@github.com")


def git_publish(paths, msg: str) -> bool:
    """Commit des fichiers du duel, rebase sur master (les robots poussent souvent), push, puis miroir gh-pages
    (le site est servi par gh-pages, comme picks-cron.yml / la veille NBA)."""
    global LAST_ERROR
    _identity()
    regen_page()
    paths = [p for p in [*paths, "duel.html"] if (ROOT / p).exists()]
    _git("add", "--", *paths)
    if _git("diff", "--cached", "--quiet", "--", *paths).returncode:
        c = _git("commit", "-q", "-m", msg, "--", *paths)
        if c.returncode:
            print("[duel] commit refuse :", c.stderr[-300:], flush=True)
            LAST_ERROR = "commit refuse : " + (c.stderr or c.stdout)[-200:].strip()
            return False
    for _ in range(4):
        if _git("pull", "-q", "--rebase", "--autostash", "origin", "master").returncode and not _resolve_rebase():
            time.sleep(15)
            continue
        if regen_page():      # verdicts / pronostics arrives avec le rebase : la page doit les montrer
            _git("add", "duel.html")
            _git("commit", "-q", "-m", "Duel des IA : page a jour", "--", "duel.html")
        if _git("rev-list", "--count", "origin/master..HEAD").stdout.strip() in ("", "0"):
            print("[duel] rien de nouveau a publier", flush=True)
            LAST_ERROR = ""
            return True
        if not _git("push", "-q", "origin", "HEAD:master").returncode:
            _git("fetch", "-q", "origin", "master")
            g = _git("push", "-q", "origin", "FETCH_HEAD:refs/heads/gh-pages", "--force")
            print("[duel] en ligne" if not g.returncode else f"[duel] master pousse, gh-pages en echec : {g.stderr[-200:]}",
                  flush=True)
            LAST_ERROR = ""
            return True
        time.sleep(15)
    print("[duel] push en echec (le commit local partira au prochain passage)", flush=True)
    LAST_ERROR = "push vers master en echec (4 essais)"
    return False


def _summary(res: dict, pids) -> str:
    lab = {"gagne": "G", "perdu": "P", "rembourse": "R", "non_regle": "NR"}
    c = {}
    for pid in pids:
        if pid in res["verdicts"]:
            k = lab.get(res["verdicts"][pid]["resultat"], "?")
            c[k] = c.get(k, 0) + 1
    return " ".join(f"{v}{k}" for k, v in sorted(c.items()))


# ---------------------------------------------------------------- deux facons de tourner

def settle_now(publish: bool = True) -> int:
    """Passage unique et bloquant (PC de Wilson, ou a la main)."""
    _git("pull", "-q", "--rebase", "--autostash", "origin", "master")
    now = datetime.now(PARIS)
    db, res = load_db(), load_results()
    todo = due(db, res, now)
    n = 0
    for k in range(0, len(todo), BATCH):
        chunk = todo[k:k + BATCH]
        try:
            n += apply_verdicts(res, db, chunk, ask_referee(chunk), now)
        except Exception as e:
            print(f"[arbitre] echec : {type(e).__name__}: {e}", flush=True)
            break
    print(f"[arbitre] {n} pronostic(s) regle(s) sur {len(todo)} termine(s)", flush=True)
    if todo:
        save_results(res, now)
        if publish:
            git_publish(["data/ia_duel_results.json"], f"Duel des IA : {n} pronostic(s) regle(s) ({_summary(res, [t[0] for t in todo])})")
    return n



# ---------------------------------------------------------------- surveillance du passage de 14:30 (Wilson, 09/12)
# « quoi qu'il en sorte tu m'avertis si le duel IA beugue a 16h ; le but : a 17h au plus tard on a tous les paris ».
# Le PC ne peut pas prevenir s'il est eteint ou si sa tache ne demarre pas (08/12) : c'est le relais GitHub qui
# regarde data/ia_duel.json. 15:15 : alerte si une IA manque ; 15:45 : « toujours manquant » ou « rattrape ».
# 09/12 : tache avancee de 16:00 a 14:30 (Wilson : « plus de temps pour corriger en cas de bug »), controles decales d'autant.
WATCH_AT = ((15, 15), (15, 45))


def expected_ias():
    try:
        import ia_duel as D
        web = [k for k in D.SITES if k not in D.MANUAL | D.PAUSED]
        return web + ["claude"] + (["chatgpt"] if D.codex_ready() and "chatgpt" not in web else [])
    except Exception:
        return ["perplexity", "grok", "gemini", "claude"]


def watch_report(db: dict, now: datetime):
    """(manquantes, lignes) pour le duel du jour : une IA manque si elle n'a pas de passage « ok » avec des pronostics."""
    day = f"{now:%Y-%m-%d}"
    runs = {r["ia"]: r for r in db.get("runs", []) if r.get("date") == day}
    miss, lines = [], []
    for ia in expected_ias():
        r = runs.get(ia)
        if r and r.get("status") == "ok" and r.get("picks"):
            continue
        miss.append(ia)
        if not r:
            lines.append(f"• {ia} : aucun passage")
        else:
            why = {"absente": "page bloquée ou modifiée", "sans_json": "réponse sans liste de pronostics"}.get(r.get("status"), r.get("status"))
            lines.append(f"• {ia} : {why}" + (f" ({str(r.get('error'))[:120]})" if r.get("error") else "")
                         + ("" if r.get("picks") or r.get("status") != "ok" else " (0 pronostic)"))
    return miss, lines


def watch(db: dict, res: dict, now: datetime) -> bool:
    """Envoie au plus une alerte par creneau et par jour (res["alertes"]). Vrai si quelque chose a ete envoye."""
    al = res.setdefault("alertes", {})
    day = f"{now:%Y-%m-%d}"
    sent = False
    for k, (h, m) in enumerate(WATCH_AT):
        key = f"watch|{day}|{k}"
        if key in al or (now.hour, now.minute) < (h, m) or now.hour >= 20:
            continue
        miss, lines = watch_report(db, now)
        if k == 0 and not miss:
            al[key] = "ok"                                        # tout est la : rien a dire
            continue
        if k == 1 and not miss and f"watch|{day}|0" in al and al[f"watch|{day}|0"] != "ok":
            txt = "✅ <b>Duel des IA</b> : rattrapé, les pronostics de toutes les IA sont arrivés."
        elif miss:
            names = ", ".join(miss)
            txt = ("🚨 <b>Duel des IA</b> : " + ("rien n'est arrivé" if len(miss) == len(expected_ias()) else f"il manque {names}")
                   + f" ({now:%H:%M}).\n" + "\n".join(lines)
                   + ("\n\nPC éteint ou tâche de 14:30 pas lancée ?" if len(miss) == len(expected_ias()) else "")
                   + "\nRelance sur le PC, dans C:\\PROJET\\sport-picks : " + " puis ".join(
                       f"<code>venv\\Scripts\\python ia_duel.py run {x}</code>" for x in (["all"] if len(miss) == len(expected_ias()) else miss))
                   + " (publie tout seul)."
                   + ("\n(2e contrôle : toujours manquant)" if k == 1 else ""))
        else:
            al[key] = "ok"
            continue
        try:
            import notify
            ok = notify.tg_send(txt, topic="alertes")
        except Exception as e:
            print(f"  [!] duel IA, alerte surveillance : {type(e).__name__}: {e}", flush=True)
            ok = False
        if ok:
            al[key] = now.isoformat(timespec="minutes") if miss else "ok"
            sent = True
    return sent


class Settler:
    """Pour le relais du chat : l'arbitre (plusieurs minutes) tourne dans un fil a part pour ne pas bloquer le chat ;
    le rangement et la publication (git) se font dans la boucle principale, comme le reste du relais."""

    def __init__(self):
        self.th = None
        self.out = None
        self.last = 0.0
        self.tried = {}

    def _work(self, chunk):
        try:
            self.out = (chunk, ask_referee(chunk), None)
        except Exception as e:
            self.out = (chunk, None, e)

    def tick(self):
        if self.th is not None:
            if self.th.is_alive():
                return
            chunk, verdicts, err = self.out
            self.th = self.out = None
            now = datetime.now(PARIS)
            if err:
                global LAST_ERROR
                LAST_ERROR = f"arbitre : {type(err).__name__}: {str(err)[:200]}"
                print(f"  [!] duel IA, {LAST_ERROR}", flush=True)
                return
            db, res = load_db(), load_results()        # etat frais (le relais a pu tirer master entre-temps)
            before = dict(res["verdicts"])
            n = apply_verdicts(res, db, chunk, verdicts, now)
            print(f"[duel] arbitre : {n} regle(s) sur {len(chunk)}", flush=True)
            if res["verdicts"] != before:
                save_results(res, now)
                git_publish(["data/ia_duel_results.json"],
                            f"Duel des IA : {n} pronostic(s) regle(s) ({_summary(res, [t[0] for t in chunk])})")
            return
        if time.time() - self.last < TICK_S:
            return
        self.last = time.time()
        now = datetime.now(PARIS)
        db, res = load_db(), load_results()
        if regen_page():        # pronostics du jour pousses par le PC sans page a jour : on la remet d'aplomb
            git_publish([], "Duel des IA : page a jour")
        try:                    # 15:15 / 15:45 : le duel du jour est-il complet ? sinon alerte Telegram (09/12)
            if watch(db, res, now):
                save_results(res, now)
                git_publish(["data/ia_duel_results.json"], "Duel des IA : controle du passage de 14:30")
        except Exception as e:
            print(f"  [!] duel IA, surveillance : {type(e).__name__}: {str(e)[:200]}", flush=True)
        try:                    # paris joueur : la compo officielle confirme ou annule (Wilson, 08/12)
            import ia_duel_compo
            ch = ia_duel_compo.check(db, res, now, pick_id, pick_start)
        except Exception as e:
            ch = []
            print(f"  [!] duel IA, compos : {type(e).__name__}: {str(e)[:200]}", flush=True)
        if ch:
            save_results(res, now)
            n_ann = sum(1 for pid in ch if (res["verdicts"].get(pid) or {}).get("resultat") == "annule")
            git_publish(["data/ia_duel_results.json"],
                        f"Duel des IA : compo verifiee pour {len(ch)} pari(s) joueur ({n_ann} annule(s))")
        todo = due(db, res, now, self.tried)[:BATCH]
        if not todo:
            return
        for pid, _r, _p in todo:
            self.tried[pid] = now
        print(f"[duel] {len(todo)} pronostic(s) termine(s) envoye(s) a l'arbitre", flush=True)
        self.th = threading.Thread(target=self._work, args=(todo,), daemon=True)
        self.th.start()


if __name__ == "__main__":
    settle_now()
