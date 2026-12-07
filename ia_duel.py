# -*- coding: utf-8 -*-
"""Duel des IA : la meme demande de picks envoyee chaque jour a plusieurs IA grand public
(Perplexity, ChatGPT, Grok, Gemini) via leur site, avec Playwright, sur le PC de Wilson.

- `python ia_duel.py login`            ouvre un Chrome NORMAL (pas pilote) sur le profil dedie :
                                       Wilson s'y connecte une fois a la main a chaque IA.
- `python ia_duel.py run perplexity`   envoie la demande, attend la reponse, extrait le JSON des
                                       paris -> data/ia_duel.json (+ texte brut dans data/ia_duel_raw/).
- `python ia_duel.py run all`          toutes les IA, l'une apres l'autre.
- `python ia_duel.py settle`           regle les paris passes (arbitre : Claude Code `claude -p`, recherche web,
                                       hors concours ; verdict + constat + source enregistres).
- `python ia_duel.py site`             ecrit duel.html (section « Duel des IA », ia_duel_site.py).
- `python ia_duel.py daily`            tache planifiee Windows (16:00) : settle + run all + site + commit/push, puis
                                       prepare ChatGPT (demande copiee + chatgpt.com ouvert).
- `python ia_duel.py chatgpt`          recopie la demande du jour et rouvre chatgpt.com.
- `python ia_duel.py import chatgpt`   importe la reponse copiee de ChatGPT (presse-papiers) et publie.
ChatGPT est fait a la main (MANUAL) : Cloudflare refuse en boucle le Chrome pilote, et on ne contourne pas.

Regles : pas de contournement anti-robot (pas de stealth, pas de captcha resolu) ; une IA qui
bloque ou dont la page a change est notee « absente » ce jour-la, sans faire planter les autres.
Le profil Chrome est HORS du depot (%LOCALAPPDATA%\\ia_duel\\chrome-profile) : il contient les sessions.
"""
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

PARIS = ZoneInfo("Europe/Paris")
ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data" / "ia_duel.json"
RAW_DIR = ROOT / "data" / "ia_duel_raw"
LOCAL = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "ia_duel"
PROFILE = LOCAL / "chrome-profile"
DEBUG_DIR = LOCAL / "debug"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"

SITES = {
    "perplexity": "https://www.perplexity.ai/",
    "chatgpt": "https://chatgpt.com/",
    "grok": "https://grok.com/",
    "gemini": "https://gemini.google.com/app",
    "copilot": "https://copilot.microsoft.com/",   # modeles GPT d'OpenAI + Bing (ChatGPT bloque par Cloudflare)
}
PAUSED = {"copilot"}       # 07/12 : Copilot renvoie vers Microsoft 365 (compte a eclaircir avec Wilson) -> repris plus tard
MANUAL = {"chatgpt"}       # Cloudflare refuse le Chrome pilote : Wilson colle la demande et importe la reponse (import)
MARKER = "FIN_DUEL_IA"
MAX_WAIT_S = 15 * 60      # une recherche web longue peut prendre plusieurs minutes
STABLE_S = 30             # reponse consideree finie si plus rien ne bouge pendant 30 s

JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]


def build_prompt(now: datetime) -> str:
    demain = now + timedelta(days=1)
    date_txt = f"{JOURS[now.weekday()]} {now:%d/%m/%Y}"
    return f"""Commence par faire des recherches Google / web : c'est indispensable, cette demande porte sur les matchs d'aujourd'hui.

Nous sommes le {date_txt}, il est {now:%H:%M} heure de Paris.

CONTEXTE : concours de pronostics sportifs entre plusieurs IA. Chaque IA reçoit exactement cette demande. Chaque IA engage des unités fictives sur ses pronostics ; une fois les matchs joués, on note la justesse de ses probabilités (score de Brier) et l'évolution de son capital d'unités à la cote du marché. Fais tout ce qui suit SANS me poser de question.

ÉTAPE 0 — Recherche web OBLIGATOIRE
- Ne réponds jamais de mémoire sur le programme, les effectifs ou les blessés : cherche-les.
- PÉRIMÈTRE : tous les matchs qui commencent entre MAINTENANT et le {demain:%d/%m/%Y} à 09:00 heure de Paris :
  • Foot : Ligue 1, Premier League, LaLiga, Serie A, Bundesliga, Ligue des champions, Ligue Europa.
  • NBA et NHL : les matchs de la NUIT SUIVANTE (soir américain = nuit en France), heures converties en heure de Paris.
- Vérifie les absents du jour (injury report NBA, gardien titulaire NHL, compositions probables en foot). Statut non confirmé = « à vérifier ».
- N'invente aucun chiffre. Donnée introuvable = « non trouvé ».

ÉTAPE 1 — Analyse
- Si tu trouves les cotes du marché (Pinnacle, Oddschecker, OddsPortal, bookmakers), note-les : elles servent de référence. Cherche les lignes où le marché te semble se tromper.
- Foot : forme L5/L10 toutes compétitions, xG, tirs, rotation autour des matchs européens ; les marchés dérivés (tirs, tirs cadrés, buteurs, corners) sont acceptés autant que le 1N2.
- NBA : minutes projetées et leur raison, rendement par 36 minutes, rôle, pace des deux équipes, défense adverse sur le poste.
- NHL : gardien titulaire et son save % récent, back-to-back, power play contre penalty kill, tirs par match.

ÉTAPE 2 — EXACTEMENT 5 pronostics (tes 5 meilleurs, sur des matchs du périmètre)
Pour chacun, en quelques lignes : match, heure de Paris, pronostic exact (le pari précis, sans ambiguïté), cote du marché, probabilité estimée p, nombre d'unités engagées (0,5 / 1 / 2 selon ta confiance), argumentaire chiffré (contexte → rendement → rôle → rythme → adversaire et absents → projection avec fourchette), objection la plus forte.

FORMAT DE SORTIE (obligatoire, c'est lu par un programme)
Après ton analyse, donne UN SEUL bloc de code JSON valide, de cette forme exacte (remplace les <...>) :
{{"date_analyse": "{now:%Y-%m-%d}", "recherche_web": <true ou false>, "matchs_analyses": <nombre>, "picks": [
  {{"sport": "<foot|nba|nhl>", "date_match": "<AAAA-MM-JJ heure de Paris>", "heure_paris": "<HH:MM>", "competition": "<...>", "match": "<Domicile - Extérieur>", "marche": "<ex. points joueur, tirs cadrés, total buts, vainqueur>", "joueur": <"Nom" ou null>, "selection": "<ex. Plus, Moins, Domicile>", "pari": "<le pronostic en clair, sans ambiguïté : ex. « Vancouver Canucks +1,5 buts », « LeBron James plus de 24,5 points », « Fiorentina gagne »>", "ligne": <nombre ou null>, "p": <probabilité entre 0 et 1>, "cote_trouvee": <cote du marché trouvée (décimale, ex. 1.85), nombre ou null>, "source_cote": <"site" ou null>, "confiance": "<elevee|moyenne|faible>", "unites": <0.5 ou 1 ou 2>}}
]}}
Puis termine ta réponse par la ligne : {MARKER}"""


# ---------------------------------------------------------------- extraction

def extract_payload(text: str):
    """Dernier objet JSON du texte qui contient une liste « picks » (l'exemple du prompt n'est pas du JSON valide)."""
    dec = json.JSONDecoder()
    best = None
    for m in re.finditer(r"\{", text):
        try:
            obj, _ = dec.raw_decode(text[m.start():])
        except ValueError:
            continue
        if isinstance(obj, dict) and isinstance(obj.get("picks"), list):
            best = obj
    return best


def clean_pick(p: dict) -> dict:
    def num(x):
        try:
            return float(str(x).replace(",", "."))
        except (TypeError, ValueError):
            return None
    out = {k: p.get(k) for k in ("sport", "date_match", "heure_paris", "competition", "match", "marche",
                                  "joueur", "selection", "pari", "source_cote", "confiance")}
    for k in ("ligne", "p", "cote_trouvee", "cote_minimale", "mise"):
        out[k] = num(p.get(k))
    if out["mise"] is None:
        out["mise"] = num(p.get("unites"))
    if out["mise"] is not None:                # 0,5 / 1 / 2 unites ; 1 u = 1 € a l'affichage
        out["mise"] = min(max(out["mise"], 0.5), 2.0)
    if out["cote_trouvee"] is not None and not (1.01 <= out["cote_trouvee"] <= 50):
        out["cote_trouvee"] = None             # cote americaine (-110) ou fantaisiste : ignoree
    if out["p"] and out["p"] > 1:          # « 62 » au lieu de 0.62
        out["p"] = round(out["p"] / 100, 4)
    if out["p"] and not out["cote_minimale"]:   # plus demandee aux IA (ChatGPT refuse les « cotes a jouer ») : 1,08 / p
        out["cote_minimale"] = round(1.08 / out["p"], 2)
    out["sport"] = (out["sport"] or "").lower().strip() or None
    out["resultat"] = None                 # rempli au reglement
    return out


# ---------------------------------------------------------------- navigateur

# fenetres qui genent la saisie (bienvenue, nouveautes, cookies...) : on ferme, on ne souscrit jamais a rien
DISMISS = re.compile(r"^\s*(passer|ignorer|plus tard|pas maintenant|non merci|fermer|j'ai compris|compris|ok|"
                     r"tout accepter|accepter|accepter tout|refuser|tout refuser|continuer sans|rester déconnecté|"
                     r"skip|not now|maybe later|no thanks|close|dismiss|got it|accept all|accept|reject all|stay logged out)\s*$", re.I)
NEVER = re.compile(r"abonn|subscri|upgrade|premium|super ?grok|\bplus\b(?!\s*tard)|\bpro\b|payer|\bpay|essai|trial|acheter|buy", re.I)


def dismiss_popups(page, rounds: int = 3, escape: bool = True) -> int:
    n = 0
    for _ in range(rounds):
        clicked = False
        try:
            if escape:
                page.keyboard.press("Escape")
        except Exception:
            pass
        for b in page.get_by_role("button").all()[:80]:
            try:
                if not b.is_visible():
                    continue
                t = (b.inner_text(timeout=500) or b.get_attribute("aria-label") or "").strip()
                if t and len(t) < 40 and DISMISS.match(t) and not NEVER.search(t):
                    b.click(timeout=2000)
                    n += 1
                    clicked = True
                    page.wait_for_timeout(800)
                    break
            except Exception:
                continue
        if not clicked:
            break
    return n


CHALLENGE = re.compile(r"vérifiez que vous êtes humain|verify you are human|un instant|just a moment|"
                       r"êtes-vous un robot|are you a robot|captcha", re.I)


def wait_human_check(page, max_s: int = 300) -> bool:
    """Verification anti-robot (Cloudflare...) : on ne la contourne PAS. Fenetre au premier plan, on attend que
    Wilson coche la case lui-meme (5 min max). True si la page est debloquee (ou s'il n'y avait rien)."""
    def blocked():
        try:
            if page.locator("iframe[src*='challenges.cloudflare.com'], iframe[title*='Cloudflare']").count():
                return True
            return bool(CHALLENGE.search(page.inner_text("body", timeout=3000)[:2000]))
        except Exception:
            return False
    if not blocked():
        return True
    print("  ! verification « humain » affichee : coche la case dans la fenetre Chrome (5 min max)", flush=True)
    try:
        page.bring_to_front()
    except Exception:
        pass
    t0 = time.time()
    while time.time() - t0 < max_s:
        page.wait_for_timeout(3000)
        if not blocked():
            page.wait_for_timeout(3000)
            return True
    return False


def find_input(page):
    sel = "textarea:visible, [contenteditable='true']:visible"
    loc = page.locator(sel)
    loc.first.wait_for(state="visible", timeout=30_000)
    return loc.first


def wait_answer(page, prompt: str) -> str:
    """Attend la fin de la reponse : le marqueur apparait une 2e fois (1re = le prompt affiche)
    puis le texte reste stable ; ou, a defaut, texte stable longtemps apres avoir grossi."""
    t0 = time.time()
    last, last_change, start_len = "", time.time(), None
    while time.time() - t0 < MAX_WAIT_S:
        time.sleep(3)
        try:
            txt = page.inner_text("body")
        except Exception:
            continue
        if start_len is None:
            start_len = len(txt)
        if txt != last:
            last, last_change = txt, time.time()
            continue
        stable = time.time() - last_change
        if stable >= 120 and len(txt) < start_len + 300:   # rien ne vient (mur de connexion, quota) : inutile d'attendre
            return txt
        if txt.count(MARKER) >= 2 and stable >= 8:
            return txt
        if stable >= STABLE_S and len(txt) > start_len + 1500 and extract_payload(txt):
            return txt
    return last


# Mode prive / temporaire (Wilson 07/12 : « faut pas que quelqu'un puisse les voir ») : (bouton qui l'active,
# signe qu'il est actif). Releves sur les sites le 07/12/2026. Pas de mode prive confirme = rien n'est envoye.
PRIVATE = {
    "perplexity": (r"navigation privée|incognito", r"quitter le mode navigation privée|exit incognito"),
    "grok": (r"basculer vers le chat privé|switch to private", r"chat privé activé|quitter le chat privé|basculer vers le chat normal|private chat on|exit private"),
    "gemini": (r"activer les discussions temporaires|temporary chat", r"désactiver la discussion temporaire|turn off temporary"),
}


def _find_control(page, pattern: str):
    rx = re.compile(pattern, re.I)
    for b in page.locator("button,[role=button],[role=switch],a").all()[:150]:
        try:
            if not b.is_visible():
                continue
            t = f"{b.get_attribute('aria-label') or ''} {b.inner_text(timeout=500) or ''}"
            if rx.search(t):
                return b
        except Exception:
            continue
    return None


def ensure_private(page, ia: str) -> bool:
    if ia not in PRIVATE:
        return True                     # pas de mode prive connu pour ce site (ChatGPT : URL temporaire, a la main)
    on, active = PRIVATE[ia]
    for _ in range(10):                 # la page peut mettre quelques secondes a afficher le bouton
        if _find_control(page, active):
            return True                 # deja actif (Perplexity le garde d'une session a l'autre)
        b = _find_control(page, on)
        if b:
            b.click(timeout=5000)
            page.wait_for_timeout(2500)
            ok = bool(_find_control(page, active)) or (ia == "grok" and not _find_control(page, on))
            print(f"  [{ia}] mode prive {'active' if ok else 'NON confirme'}", flush=True)
            return ok
        page.wait_for_timeout(1500)
    return False


def run_one(ctx, ia: str, prompt: str) -> dict:
    page = ctx.new_page()
    try:
        page.goto(SITES[ia], wait_until="domcontentloaded", timeout=60_000)
        page.wait_for_timeout(4000)
        if not wait_human_check(page):
            raise RuntimeError("verification anti-robot non validee (personne n'a coche la case)")
        dismiss_popups(page)
        if not ensure_private(page, ia):
            raise RuntimeError("mode prive / temporaire introuvable : demande NON envoyee (historique de Wilson protege)")
        for essai in range(3):
            box = find_input(page)
            try:
                box.click(timeout=5000)
                box.fill(prompt)
            except Exception:
                dismiss_popups(page)
                continue
            page.wait_for_timeout(800)
            got = box.input_value() if box.evaluate("e => e.tagName") == "TEXTAREA" else box.inner_text()
            if len(got.strip()) >= len(prompt) * 0.8:     # la demande est bien dans la zone de saisie
                break
            dismiss_popups(page)
        else:
            raise RuntimeError("impossible d'ecrire la demande (fenetre genante ou page changee)")
        page.keyboard.press("Enter")
        page.wait_for_timeout(5000)
        dismiss_popups(page, rounds=1, escape=False)      # fenetre apparue a l'envoi (pas d'Echap : ca peut couper la reponse)
        txt = wait_answer(page, prompt)
        payload = extract_payload(txt)
        return {"status": "ok" if payload else "sans_json", "text": txt, "payload": payload, "url": page.url}
    except Exception as e:  # page changee, blocage, captcha...
        DEBUG_DIR.mkdir(parents=True, exist_ok=True)
        shot = DEBUG_DIR / f"{datetime.now(PARIS):%Y%m%d_%H%M}_{ia}.png"
        try:
            page.screenshot(path=str(shot), full_page=True)
        except Exception:
            pass
        return {"status": "absente", "error": f"{type(e).__name__}: {str(e)[:300]}", "text": "", "payload": None,
                "screenshot": str(shot)}
    finally:
        try:
            page.close()
        except Exception:
            pass


# ---------------------------------------------------------------- stockage

def load_db() -> dict:
    if DATA.exists():
        return json.loads(DATA.read_text(encoding="utf-8"))
    return {"runs": []}


def save_run(db: dict, ia: str, now: datetime, res: dict) -> dict:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    raw = RAW_DIR / f"{now:%Y-%m-%d}_{ia}.txt"
    raw.write_text(res.get("text") or res.get("error") or "", encoding="utf-8")
    payload = res.get("payload") or {}
    entry = {
        "date": f"{now:%Y-%m-%d}",
        "at": now.isoformat(timespec="minutes"),
        "ia": ia,
        "status": res["status"],
        "recherche_web": payload.get("recherche_web"),
        "matchs_analyses": payload.get("matchs_analyses"),
        "picks": [clean_pick(p) for p in payload.get("picks", []) if isinstance(p, dict)],
        "raw": raw.relative_to(ROOT).as_posix(),
    }
    if res.get("error"):
        entry["error"] = res["error"]
    # un seul run par IA et par jour : le dernier remplace le precedent
    db["runs"] = [r for r in db["runs"] if not (r["date"] == entry["date"] and r["ia"] == ia)]
    db["runs"].append(entry)
    db["updated_at"] = now.isoformat(timespec="minutes")
    DATA.write_text(json.dumps(db, ensure_ascii=False, indent=1), encoding="utf-8")
    return entry


# ---------------------------------------------------------------- reglement (arbitre : Claude, hors concours)

SETTLE_AFTER_H = 5        # on regle un pari 5 h apres son heure de debut
GIVE_UP_DAYS = 4          # introuvable 4 jours apres : « non regle », ne compte pas


def _pick_start(p: dict, run_date: str):
    d = (p.get("date_match") or "")[:10] or run_date
    h = p.get("heure_paris") or "23:59"
    try:
        return datetime.strptime(f"{d} {h[:5]}", "%Y-%m-%d %H:%M").replace(tzinfo=PARIS)
    except ValueError:
        return datetime.strptime(run_date, "%Y-%m-%d").replace(tzinfo=PARIS) + timedelta(days=1, hours=9)


def pending(db: dict, now: datetime):
    out = []
    for r in db["runs"]:
        for i, p in enumerate(r["picks"]):
            if p.get("resultat") is None and now >= _pick_start(p, r["date"]) + timedelta(hours=SETTLE_AFTER_H):
                out.append((f"{r['date']}|{r['ia']}|{i}", r, p))
    return out


def ask_referee(items) -> dict:
    """Claude Code en mode non interactif, recherche web seulement : verdict + preuve + source par pari."""
    lines = []
    for pid, r, p in items:
        lines.append(json.dumps({"id": pid, "sport": p.get("sport"), "date_match": (p.get("date_match") or r["date"])[:10],
                                 "heure_paris": p.get("heure_paris"), "match": p.get("match"), "marche": p.get("marche"),
                                 "joueur": p.get("joueur"), "selection": p.get("selection"), "ligne": p.get("ligne"),
                                 "pari": p.get("pari")}, ensure_ascii=False))
    prompt = ("Tu es l'arbitre neutre d'un concours de pronostics. Pour CHAQUE pari ci-dessous, cherche sur le web le "
              "résultat officiel (score final, stats du joueur dans le box score…) et dis si le pari est gagné. "
              "L'ordre domicile/extérieur du champ « match » peut être faux : identifie le match par les équipes et la date. "
              "Règles : NBA = prolongations comprises ; NHL = prolongation et tirs au but compris sauf marché « temps réglementaire » ; "
              "foot = 90 min + arrêts de jeu. Joueur absent ou match reporté = « rembourse ». Si tu ne trouves pas de source "
              "fiable ou si le pari est ambigu, réponds « inconnu » plutôt que de deviner.\n\nParis (un JSON par ligne) :\n"
              + "\n".join(lines) +
              "\n\nRéponds UNIQUEMENT par un objet JSON : {\"<id>\": {\"resultat\": \"gagne|perdu|rembourse|inconnu\", "
              "\"constat\": \"<le fait vérifié, ex. score 4-2 ou 27 points>\", \"source\": \"<url>\"}, ...}")
    LOCAL.mkdir(parents=True, exist_ok=True)
    claude = "claude.cmd" if os.name == "nt" else "claude"
    cp = subprocess.run([claude, "-p", "--output-format", "json", "--allowedTools", "WebSearch", "WebFetch"],
                        input=prompt, capture_output=True, text=True, encoding="utf-8", cwd=str(LOCAL), timeout=1800)
    if cp.returncode != 0:
        raise RuntimeError(f"claude -p code {cp.returncode} : {cp.stderr[-300:]}")
    txt = json.loads(cp.stdout).get("result", "")
    dec = json.JSONDecoder()
    for m in re.finditer(r"\{", txt):
        try:
            obj, _ = dec.raw_decode(txt[m.start():])
        except ValueError:
            continue
        if isinstance(obj, dict) and any(k in obj for k, _r, _p in items):
            return obj
    raise RuntimeError("verdict de l'arbitre illisible : " + txt[:300])


def settle(db: dict, now: datetime, batch: int = 15) -> int:
    todo = pending(db, now)
    n = 0
    for k in range(0, len(todo), batch):
        chunk = todo[k:k + batch]
        try:
            verdicts = ask_referee(chunk)
        except Exception as e:
            print(f"[arbitre] echec : {type(e).__name__}: {e}", flush=True)
            break
        for pid, r, p in chunk:
            v = verdicts.get(pid) or {}
            res = {"gagne": "gagne", "perdu": "perdu", "rembourse": "rembourse"}.get(str(v.get("resultat", "")).lower())
            if res:
                p.update(resultat=res, constat=v.get("constat"), source=v.get("source"), regle_le=now.isoformat(timespec="minutes"))
                n += 1
            elif now >= _pick_start(p, r["date"]) + timedelta(days=GIVE_UP_DAYS):
                p.update(resultat="non_regle", constat=v.get("constat") or "résultat introuvable", regle_le=now.isoformat(timespec="minutes"))
    if n or todo:
        db["updated_at"] = now.isoformat(timespec="minutes")
        DATA.write_text(json.dumps(db, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[arbitre] {n} pari(s) regle(s) sur {len(todo)} en attente", flush=True)
    return n


# ---------------------------------------------------------------- publication

def publish(now: datetime):
    """Commit des seuls fichiers du duel puis push (les robots du depot poussent souvent : rebase + 3 essais)."""
    import ia_duel_site
    ia_duel_site.write_fragment()
    paths = ["data/ia_duel.json", "data/ia_duel_raw", "duel.html"]
    git = lambda *a: subprocess.run(["git", *a], cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8")
    git("add", *paths)
    if not git("diff", "--cached", "--quiet", "--", *paths).returncode:
        print("[publication] rien de nouveau")
        return
    c = git("commit", "-m", f"Duel des IA : {now:%d/%m %H:%M}", "--", *paths)
    if c.returncode:
        print("[publication] commit refuse :", c.stderr[-300:])
        return
    for _ in range(3):
        git("pull", "--rebase", "--autostash", "-q")
        if not git("push", "-q").returncode:
            # le site est servi par gh-pages, miroir de master (comme picks-cron.yml / la veille NBA)
            git("fetch", "-q", "origin", "master")
            g = git("push", "-q", "origin", "FETCH_HEAD:gh-pages", "--force")
            print("[publication] en ligne" if not g.returncode else f"[publication] master pousse, gh-pages en echec : {g.stderr[-200:]}")
            return
        time.sleep(20)
    print("[publication] push en echec apres 3 essais (le commit local reste, il partira au prochain passage)")


# ---------------------------------------------------------------- commandes

PROMPT_FILE = LOCAL / "demande_du_jour.json"      # la demande envoyee aux IA ce jour-la (reutilisee pour ChatGPT)


def _ps(cmd: str, stdin: str = None) -> str:
    cp = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], input=stdin, capture_output=True,
                        text=True, encoding="utf-8")
    return cp.stdout


def cmd_daily():
    """Tache planifiee (16:00) : regler les paris passes, interroger les IA automatiques, publier, puis preparer
    ChatGPT (demande dans le presse-papiers + chatgpt.com ouvert dans le Chrome habituel)."""
    db = load_db()
    settle(db, datetime.now(PARIS))
    cmd_run("all")
    publish(datetime.now(PARIS))
    cmd_chatgpt_prompt()


def cmd_chatgpt_prompt():
    """ChatGPT a la main : MEME demande que les autres IA, copiee dans le presse-papiers ; chatgpt.com s'ouvre."""
    if PROMPT_FILE.exists():
        d = json.loads(PROMPT_FILE.read_text(encoding="utf-8"))
    else:
        now = datetime.now(PARIS)
        d = {"at": now.isoformat(timespec="minutes"), "prompt": build_prompt(now)}
    # Set-Clipboard lit l'entree standard en UTF-8 sans casser les accents
    _ps("$t = [Console]::In.ReadToEnd(); Set-Clipboard -Value $t", d["prompt"])
    os.startfile("https://chatgpt.com/?temporary-chat=true")   # discussion temporaire : hors historique
    print("Demande copiee : colle-la dans ChatGPT (Ctrl+V), puis copie sa reponse et lance « Duel IA - importer ChatGPT ».")


def cmd_import(ia: str):
    """Importe la reponse copiee (presse-papiers) d'une IA faite a la main, puis publie."""
    txt = _ps("[Console]::OutputEncoding = [Text.Encoding]::UTF8; Get-Clipboard -Raw")
    payload = extract_payload(txt or "")
    if not payload:
        print("Aucun bloc JSON de pronostics dans le presse-papiers : copie TOUTE la reponse de ChatGPT "
              "(bouton « Copier » sous la reponse) et relance.")
        _ps("Add-Type -AssemblyName PresentationFramework; [System.Windows.MessageBox]::Show("
            "'Pas de pronostics trouves dans le presse-papiers. Copie toute la reponse de ChatGPT (bouton Copier) et relance.',"
            "'Duel des IA') | Out-Null")
        sys.exit(2)
    at = datetime.now(PARIS)
    if PROMPT_FILE.exists():
        at = datetime.fromisoformat(json.loads(PROMPT_FILE.read_text(encoding="utf-8"))["at"])
    e = save_run(load_db(), ia, at, {"status": "ok", "text": txt, "payload": payload})
    msg = f"{NAMES_FR.get(ia, ia)} importe : {len(e['picks'])} pronostic(s)."
    print(msg, flush=True)
    publish(datetime.now(PARIS))
    _ps(f"Add-Type -AssemblyName PresentationFramework; [System.Windows.MessageBox]::Show('{msg} Publie sur le site.',"
        "'Duel des IA') | Out-Null")


NAMES_FR = {"chatgpt": "ChatGPT", "perplexity": "Perplexity", "grok": "Grok", "gemini": "Gemini", "copilot": "Copilot"}


def cmd_login():
    PROFILE.mkdir(parents=True, exist_ok=True)
    # Chrome NORMAL (pas pilote par Playwright) : Google accepte la connexion.
    subprocess.Popen([CHROME, f"--user-data-dir={PROFILE}", "--no-first-run",
                      *[u for k, u in SITES.items() if k not in MANUAL]])
    print("Chrome ouvert sur le profil du duel. Connecte-toi a chaque IA, puis ferme Chrome.")


def _pid_alive(pid: int) -> bool:
    out = _ps(f"if (Get-Process -Id {pid} -ErrorAction SilentlyContinue) {{ 'oui' }}")
    return "oui" in out


def cmd_run(which: str):
    from playwright.sync_api import sync_playwright
    # un seul Chrome a la fois sur le profil : un 2e lancement attend que le 1er finisse
    # (verrou d'un processus mort, ou de plus de 45 min : ignore)
    lock = LOCAL / "run.lock"
    LOCAL.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    while lock.exists() and time.time() - lock.stat().st_mtime < 45 * 60 and time.time() - t0 < 45 * 60:
        try:
            if not _pid_alive(int(lock.read_text().strip() or 0)):
                break
        except ValueError:
            break
        time.sleep(30)
    lock.write_text(str(os.getpid()))
    try:
        _run(which, sync_playwright)
    finally:
        lock.unlink(missing_ok=True)


def _run(which: str, sync_playwright):
    ias = [k for k in SITES if k not in MANUAL | PAUSED] if which == "all" else [which]
    now = datetime.now(PARIS)
    prompt = build_prompt(now)
    if which == "all":
        PROMPT_FILE.write_text(json.dumps({"at": now.isoformat(timespec="minutes"), "prompt": prompt},
                                          ensure_ascii=False), encoding="utf-8")
    db = load_db()
    with sync_playwright() as pw:
        ctx = pw.chromium.launch_persistent_context(
            str(PROFILE), channel="chrome", headless=False, viewport={"width": 1280, "height": 900})
        try:
            failed = []
            for passe, liste in ((1, ias), (2, None)):
                if passe == 2:                       # une 2e chance, apres les autres, pour celles qui ont echoue
                    liste = failed
                    if liste:
                        print(f"2e essai : {', '.join(liste)}", flush=True)
                for ia in liste:
                    print(f"[{ia}] envoi...", flush=True)
                    res = run_one(ctx, ia, prompt)
                    e = save_run(db, ia, now, res)
                    print(f"[{ia}] {e['status']} - {len(e['picks'])} pick(s) - web={e['recherche_web']}"
                          + (f" - {e.get('error')}" if e.get("error") else ""), flush=True)
                    if passe == 1 and e["status"] == "absente":
                        failed.append(ia)
        finally:
            ctx.close()


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "login":
        cmd_login()
    elif len(sys.argv) >= 2 and sys.argv[1] == "daily":
        cmd_daily()
    elif len(sys.argv) >= 2 and sys.argv[1] == "settle":
        settle(load_db(), datetime.now(PARIS))
    elif len(sys.argv) >= 2 and sys.argv[1] == "site":
        import ia_duel_site
        ia_duel_site.write_fragment()
        print("duel.html ecrit")
    elif len(sys.argv) >= 2 and sys.argv[1] == "chatgpt":
        cmd_chatgpt_prompt()
    elif len(sys.argv) >= 3 and sys.argv[1] == "import" and sys.argv[2] in SITES:
        cmd_import(sys.argv[2])
    elif len(sys.argv) >= 3 and sys.argv[1] == "run" and (sys.argv[2] in SITES or sys.argv[2] == "all"):
        cmd_run(sys.argv[2])
    else:
        print(__doc__)
        sys.exit(1)
