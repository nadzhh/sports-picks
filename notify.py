"""
notify.py — Notification Telegram des picks 30 min avant chaque match.

Usage :
  python notify.py setup    -> recupere ton chat_id (apres avoir envoye un message au bot)
  python notify.py test     -> envoie un message test
  python notify.py          -> scan les matchs upcoming, envoie les notifs (mode normal)

Strategie :
  1. Tourne en cron toutes les 15 min
  2. Identifie les matchs avec kickoff dans 15-60 min (foot et NBA)
  3. Re-fetch les compos FotMob pour valider les titulaires
  4. Filtre/flag les picks joueur selon compo confirmee
  5. Envoie une notif par match, garde le log pour eviter les doublons

Format message :
  ⚽ Arsenal vs Burnley  (Premier League)
  🕐 Coup d'envoi dans 30 min
  ✅ COMPO OFFICIELLE  (ou ⚠️ Compo probable)

  PICKS ÉQUIPE
  • Arsenal gagne (81%) @ 1.45
  • BTTS Non (78%) @ 1.55

  PICKS JOUEUR
  ✅ Bukayo Saka but/passe décisive (72%) — TITULAIRE
  ⚠️ Viktor Gyökeres marque (68%) — REMPLAÇANT (skip)
"""
import json, os, urllib.request, urllib.parse, urllib.error, sys
from pathlib import Path
from datetime import datetime, timedelta, timezone

try:
    from config import TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID
except ImportError:
    TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID = "", ""

NOTIF_LOG_FILE = Path("data/notif_log.json")

# Fenetre de notification (en minutes avant kickoff)
# La compo OFFICIELLE sort généralement 60 min avant le KO. On vise 45-75 min
# pour avoir le maximum d'information utile (composition + absences) AVANT
# d'envoyer les picks au canal.
WINDOW_MIN_FROM = 45
WINDOW_MIN_TO   = 75

# Seuils pour les alertes "high value" (immediat, hors fenetre kickoff)
# Filtre commun : cote minimum 1.60 pour Telegram (les picks a @1.10 ne valent
# rien a parier meme si la confiance est tres haute - mise inutile)
HIGH_VALUE_MIN_COTE = 1.60

# Marge bookmaker estimee : quand on n'a pas la cote book, on simule
# cote_estimee = (1 / proba_modele) * (1 - MARGIN). Le book serre la cote
# de ~8% vs la cote "juste" pour son benefice. Ex : conf 50% -> 2.00 juste
# -> 1.84 chez le book.
BOOK_MARGIN_ESTIMATE = 0.08


def estimate_book_cote(confidence):
    """Simule la cote book a partir de la confidence du modele.
    cote_book ~= (1/proba) * (1 - margin)
    confidence=50  -> 1.84
    confidence=60  -> 1.53
    confidence=65  -> 1.41
    confidence=70  -> 1.31
    """
    if not confidence or confidence <= 0: return None
    p = confidence / 100.0
    fair = 1.0 / p
    return round(fair * (1 - BOOK_MARGIN_ESTIMATE), 2)
# Pour la NBA : on alerte UNIQUEMENT sur les matchs jouables dans la nuit a venir
# (ex: si on est le 19/05 a 12h, on alerte que les matchs jusqu'au 20/05 12h max,
# pas les matchs du 21/05 qui sont 2 nuits plus loin).
HIGH_VALUE_NBA_MAX_HOURS_AHEAD = 30

# Pour le FOOT : on alerte UNIQUEMENT sur les matchs dans les 24h. Avant,
# un match WC à J+1.5 (38h) pouvait être pushé alors que la compo n'est
# pas confirmée et que l'user peut confondre avec un match passé.
HIGH_VALUE_FOOT_MAX_HOURS_AHEAD = 24

# Seuils generous : on envoie tout pick "interessant" dans la journee.
# L'idee : recevoir un large panel de propositions sur Telegram, l'user
# choisit ce qu'il joue. Le top 10/jour seulement est sauvegarde en
# historique (pour le tracking WR/ROI propre).
HIGH_VALUE_NBA = {
    "confidence_min":  65,
    "edge_min":        15,
    "hit_l20_pct_min": 55,
}
HIGH_VALUE_FOOT = {
    "confidence_min": 70,
}

# Edge minimum (en pp) pour pousser un pick foot Telegram, par categorie.
# L'edge_pp est calcule par picks_engine quand on a la cote book :
# edge_pp = (P_modele - 1/cote_book) * 100
HIGH_VALUE_FOOT_EDGE_TEAM   = 5    # team picks : >=5pp d'edge suffit
HIGH_VALUE_FOOT_EDGE_PLAYER = 7    # player picks : seuil + strict (compo incertaine)

# Fenetre kickoff pour push de picks joueur : doit etre dans les 4h pour que
# la compo officielle soit dispo (sort generalement 1h avant le KO)
PUSH_PLAYER_KICKOFF_WINDOW_HOURS = 4

# Throttle alertes HV : 30 min entre 2 batches (permet d'envoyer plusieurs
# picks dans la journee sans spammer toutes les 10 min du cron).
HIGH_VALUE_THROTTLE_HOURS = 0.5


# ─── Telegram API ────────────────────────────────────────────────────────────

def _tg(method, params=None, post=False):
    """Appel a l'API Telegram. Retourne dict ou None."""
    if not TELEGRAM_BOT_TOKEN:
        return None
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/{method}"
    try:
        if post:
            data = urllib.parse.urlencode(params or {}).encode()
            r = urllib.request.urlopen(url, data=data, timeout=15)
        else:
            if params:
                url += "?" + urllib.parse.urlencode(params)
            r = urllib.request.urlopen(url, timeout=15)
        return json.loads(r.read())
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "ignore")
        print(f"[telegram {e.code}] {body[:200]}")
        return None
    except Exception as e:
        print(f"[telegram err] {e}")
        return None


def discover_chat_id():
    """Recupere les chat_id via getUpdates. L'utilisateur doit avoir envoye un message au bot."""
    if not TELEGRAM_BOT_TOKEN:
        print("[X] Pas de TELEGRAM_BOT_TOKEN dans config.py")
        return
    data = _tg("getUpdates")
    if not data or not data.get("ok"):
        print("[X] Erreur API Telegram. Verifie le token.")
        return
    updates = data.get("result", [])
    if not updates:
        print("[!] Aucun message recu par le bot.")
        print("    1. Sur ton telephone, cherche ton bot dans Telegram (@username du bot)")
        print("    2. Lance la conversation, envoie n'importe quel message (ex: /start)")
        print("    3. Relance : python notify.py setup")
        return
    seen = set()
    for u in updates:
        msg = u.get("message") or u.get("edited_message") or u.get("channel_post") or {}
        chat = msg.get("chat") or {}
        cid = chat.get("id")
        if cid is None or cid in seen: continue
        seen.add(cid)
        name = chat.get("first_name") or chat.get("title") or "?"
        ctype = chat.get("type", "?")
        print(f"  chat_id = {cid}  |  type = {ctype}  |  name = {name}")
    print()
    print("=> Copie le chat_id dans config.py :  TELEGRAM_CHAT_ID = \"...\"")


# Deux canaux (Wilson, 04/11/2026) : TELEGRAM_CHAT_ID = « Picks » (le message quotidien des meilleurs picks) ;
# TELEGRAM_CHAT_ID_BANKROLL = « Bankroll IA » (mes paris, reglements, alertes). Sans le second : repli sur le premier.
TELEGRAM_CHAT_ID_BANKROLL = os.environ.get("TELEGRAM_CHAT_ID_BANKROLL") or TELEGRAM_CHAT_ID

# 08/12/2026 (Wilson : « un seul canal avec plusieurs onglets ») : groupe « Pronos IA » a sujets, decrit dans
# telegram_topics.json. Onglets : picks (message quotidien, picks par match, value bets), bankroll (paris des
# bankrolls), duel (Duel des IA), alertes (tout le reste : live, sentinelle, pannes, bot d'amelioration...).
# Sans ce fichier : les 2 anciens canaux, comme avant.
TOPICS_FILE = Path(__file__).resolve().parent / "telegram_topics.json"


def tg_target(chat_id=None, topic=None):
    """(chat_id, message_thread_id ou None) ou envoyer. Sans onglet precise : « bankroll » pour l'ancien canal
    Bankroll IA, sinon « alertes » (les picks passent topic="picks" explicitement)."""
    try:
        g = json.loads(TOPICS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        g = None
    if not g or not g.get("group_id"):
        return chat_id or TELEGRAM_CHAT_ID, None
    if not topic:
        topic = "bankroll" if (chat_id and chat_id == TELEGRAM_CHAT_ID_BANKROLL
                               and TELEGRAM_CHAT_ID_BANKROLL != TELEGRAM_CHAT_ID) else "alertes"
    return g["group_id"], (g.get("topics") or {}).get(topic)


def tg_send(text, parse_mode="HTML", chat_id=None, topic=None):
    """Envoie un message : onglet `topic` du groupe « Pronos IA » (tg_target), sinon le canal chat_id
    (par defaut TELEGRAM_CHAT_ID, le canal « Picks »)."""
    chat_id, thread = tg_target(chat_id, topic)
    if not chat_id:
        print("[X] TELEGRAM_CHAT_ID vide - lance d'abord : python notify.py setup")
        return False
    params = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": parse_mode,
        "disable_web_page_preview": "true",
    }
    if thread:
        params["message_thread_id"] = thread
    res = _tg("sendMessage", params, post=True)
    return bool(res and res.get("ok"))


# ─── Notif log (anti-doublon) ────────────────────────────────────────────────

def _load_notif_log():
    if not NOTIF_LOG_FILE.exists(): return {"notified": {}}
    try: return json.loads(NOTIF_LOG_FILE.read_text(encoding="utf-8"))
    except Exception: return {"notified": {}}


def _save_notif_log(log):
    NOTIF_LOG_FILE.parent.mkdir(exist_ok=True)
    NOTIF_LOG_FILE.write_text(json.dumps(log, ensure_ascii=False, indent=2), encoding="utf-8")


# ─── Detection des matchs upcoming ───────────────────────────────────────────

def _upcoming_football():
    """Retourne [(match_dict, kickoff_utc), ...] avec kickoff dans la fenetre."""
    out = []
    try:
        matches = json.load(open("data/matches.json", encoding="utf-8"))
    except Exception:
        return out
    now = datetime.now(tz=timezone.utc)
    for m in matches:
        ts = m.get("start_ts")
        if not ts: continue
        try:
            ko = datetime.fromtimestamp(int(ts), tz=timezone.utc)
        except Exception:
            continue
        mins = (ko - now).total_seconds() / 60
        if WINDOW_MIN_FROM <= mins <= WINDOW_MIN_TO:
            out.append((m, ko))
    return out


def _upcoming_nba():
    """Retourne [(game_dict, tipoff_utc), ...] pour NBA."""
    out = []
    try:
        games = json.load(open("data/nba_matches.json", encoding="utf-8"))
    except Exception:
        return out
    now = datetime.now(tz=timezone.utc)
    for g in games:
        date_str = g.get("date")
        if not date_str: continue
        try:
            ko = datetime.fromisoformat(date_str.replace("Z", "+00:00"))
            if ko.tzinfo is None: ko = ko.replace(tzinfo=timezone.utc)
        except Exception:
            continue
        mins = (ko - now).total_seconds() / 60
        if WINDOW_MIN_FROM <= mins <= WINDOW_MIN_TO:
            out.append((g, ko))
    return out


# ─── Lineup refresh ─────────────────────────────────────────────────────────

def _refresh_lineup(page_url):
    """
    Re-fetch la compo FotMob (force=True bypass cache) au moment de la notif.
    Compo type :
      - 'standard' / 'confirmed' = OFFICIELLE (sortie ~60 min avant kickoff)
      - 'predicted' = PROBABLE (XI suppose)
    On veut envoyer la notif UNIQUEMENT quand confirmed - sinon on attend.

    Retourne {confirmed, lineup_type, home_starters, away_starters,
              home_unavail, away_unavail}.
    """
    empty = {"confirmed": False, "lineup_type": None, "home_starters": [],
             "away_starters": [], "home_unavail": [], "away_unavail": []}
    try:
        from fotmob_client import match_lineup
    except ImportError:
        return empty
    try:
        # force=True : on veut TOUJOURS la derniere version (cache 30 min OK)
        ln = match_lineup(page_url, ttl=30 * 60, force=True)
    except TypeError:
        # Fallback si signature sans force
        try: ln = match_lineup(page_url)
        except Exception: return empty
    except Exception as e:
        print(f"  [lineup err] {e}")
        return empty
    if not ln:
        return empty

    lineup_type = (ln.get("type") or "").lower()
    home = ln.get("home", {}) or ln.get("homeLineup", {}) or {}
    away = ln.get("away", {}) or ln.get("awayLineup", {}) or {}

    def _names(arr):
        out = []
        for p in (arr or []):
            n = p.get("name") if isinstance(p, dict) else None
            if n: out.append(n)
        return out

    home_starters = _names(home.get("starters") or home.get("starting"))
    away_starters = _names(away.get("starters") or away.get("starting"))
    home_unavail  = _names(home.get("unavailable") or home.get("absent"))
    away_unavail  = _names(away.get("unavailable") or away.get("absent"))

    # Compo officielle uniquement si FotMob indique 'standard' ou 'confirmed'
    # (PAS de fallback "11 joueurs == confirme" car les predicted XI ont aussi 11 joueurs)
    confirmed = lineup_type in ("standard", "confirmed") and len(home_starters) >= 11 and len(away_starters) >= 11
    return {
        "confirmed":     confirmed,
        "lineup_type":   lineup_type or "unknown",
        "home_starters": home_starters,
        "away_starters": away_starters,
        "home_unavail":  home_unavail,
        "away_unavail":  away_unavail,
    }


def _player_in_lineup(player_name, lineup, side):
    """Verifie si player est titulaire dans son cote (home/away)."""
    if not lineup: return None  # unknown
    starters = lineup.get("home_starters" if side == "home" else "away_starters", []) or []
    if not starters: return None
    pl = player_name.lower().strip()
    for s in starters:
        sl = s.lower().strip()
        if pl == sl: return True
        # fuzzy : lastname match
        if pl.split()[-1] == sl.split()[-1]: return True
        if pl in sl or sl in pl: return True
    return False


# ─── Format messages ─────────────────────────────────────────────────────────

def _player_unavailable(player_name, lineup):
    """Verifie si player est dans la liste des indisponibles (blessure / suspendu)."""
    if not lineup: return False
    unavail = (lineup.get("home_unavail", []) or []) + (lineup.get("away_unavail", []) or [])
    if not unavail: return False
    pl = player_name.lower().strip()
    for s in unavail:
        sl = s.lower().strip()
        if pl == sl or pl in sl or sl in pl: return True
        if pl.split()[-1] == sl.split()[-1]: return True
    return False


def _format_foot(match, kickoff, picks_data, lineup):
    """
    Format Telegram foot. Retourne None si :
     - aucun pick a envoyer (cotes manquantes ou joueurs indispos)
     - lineup non dispo ET kickoff > 50 min (on attend encore)

    Comportement par compo :
     - confirmed (standard) → '✅ COMPO OFFICIELLE'
     - predicted ≥ 11 starters → '⚠️ Compo PROBABLE' (on envoie quand même)
     - aucune compo dispo + kickoff <= 50 min → on envoie '⚠️ Compo non disponible'
       (préfère un message au prix d'une info incomplète que pas de message du tout)
     - aucune compo + kickoff > 50 min → on attend (retour None)

    User : 'hier j'ai reçu aucun pick pour Norvège-Sénégal / Jordan-Algeria',
    cause : FotMob ne pousse pas la compo standard à T-60min pour les
    équipes moins médiatisées.
    """
    home = match.get("home", "?"); away = match.get("away", "?")
    league = match.get("league", "")
    now = datetime.now(tz=timezone.utc)
    mins = max(0, int((kickoff - now).total_seconds() / 60))
    confirmed = (lineup or {}).get("confirmed", False)
    lineup_type = (lineup or {}).get("lineup_type") or ""
    n_home_starters = len((lineup or {}).get("home_starters") or [])
    n_away_starters = len((lineup or {}).get("away_starters") or [])
    has_predicted_xi = (lineup_type == "predicted"
                        and n_home_starters >= 11 and n_away_starters >= 11)

    # Fallback : on accepte predicted (compos probables) à partir de 50 min
    # avant le KO si on a au moins les 11 titulaires des 2 équipes.
    accept_predicted = mins <= 60 and has_predicted_xi
    accept_no_lineup = mins <= 50  # dernière limite : envoyer quand même

    if not confirmed and not accept_predicted and not accept_no_lineup:
        print(f"  [skip foot {home} vs {away}] lineup_type={lineup_type} - on attend la compo")
        return None

    compo_label = (
        "✅ <b>COMPO OFFICIELLE</b>" if confirmed
        else "⚠️ <b>Compo PROBABLE</b> (officielle attendue plus tard)" if has_predicted_xi
        else "⚠️ <b>Compo non disponible</b> à T-{mins}min - picks envoyés sans vérif titulaires"
    )

    # ── PICKS ÉQUIPE ──
    # On accepte aussi les picks sans cote book si on a une cote_min (estimation
    # fair value du modèle, ex: WC où on n'a pas toujours de cote bookmaker).
    # On affiche alors "≥ X.XX" pour signaler le seuil minimum.
    team_picks = (picks_data or {}).get("picks", []) or []
    fun_picks  = (picks_data or {}).get("fun_picks", []) or []
    # Pour la WC, on inclut aussi les fun picks (score exact + autres avec
    # cote_min >= 2.0) car ils sont garantis par l'engine. Les autres sports
    # ne touchent qu'aux team_picks ici.
    all_picks = list(team_picks[:8]) + list(fun_picks[:6])
    team_rows = []
    for p in all_picks:
        cote = p.get("cote")
        cote_min = p.get("cote_min")
        if not cote and not cote_min:
            continue
        label = p.get("label", "?")
        conf = p.get("confidence", 0)
        reasoning = (p.get("reasoning") or "").strip()
        first_line = reasoning.split("\n")[0][:160] if reasoning else ""
        if cote:
            cote_str = f" @ <b>{cote:.2f}</b>"
        else:
            cote_str = f" @ <b>≥ {float(cote_min):.2f}</b>"
        prefix = "🎲" if p.get("is_fun") else "•"
        row = f"{prefix} <b>{label}</b> ({conf}%){cote_str}"
        if first_line:
            row += f"\n  <i>{first_line}</i>"
        team_rows.append(row)

    # ── PICKS JOUEUR (skip indispos, skip si pas titulaire) ──
    # Quand la compo n'est PAS confirmée (predicted ou absent), on relax le
    # filtre 'titulaire vérifié' car _player_in_lineup va renvoyer None ou
    # False par manque d'info. Sinon TOUS les player picks seraient skippés
    # pour les matchs WC où la compo standard n'arrive jamais (cf. bug user
    # Norvège-Sénégal, Jordan-Algeria).
    player_picks = ((picks_data or {}).get("home_players", []) or []) + ((picks_data or {}).get("away_players", []) or [])
    player_rows = []
    for p in player_picks[:12]:
        player = p.get("player", "?")
        side = p.get("team", "")
        if _player_unavailable(player, lineup):
            continue
        in_xi = _player_in_lineup(player, lineup, side)
        # Strict (compo confirmée) : garde uniquement les titulaires.
        # Relax (compo non confirmée) : garde tous les picks (avec ⚠️ implicite)
        if confirmed and in_xi is not True:
            continue
        # Si compo non confirmée et joueur dans la liste predicted, on flag :
        prefix_player = "✅" if in_xi is True else "⚠️"
        label = p.get("label", "?")
        conf = p.get("confidence", 0)
        cote = p.get("cote")
        cote_str = f" @ <b>{cote:.2f}</b>" if cote else ""
        reasoning = (p.get("reasoning") or "").strip()
        first_line = reasoning.split("\n")[0][:160] if reasoning else ""
        row = f"{prefix_player} <b>{label}</b> ({conf}%){cote_str}"
        if first_line:
            row += f"\n  <i>{first_line}</i>"
        player_rows.append(row)

    # Si rien d'envoyable -> skip toute la notif
    if not team_rows and not player_rows:
        return None

    lines = [
        f"⚽ <b>{home}</b> vs <b>{away}</b>",
        f"🕐 Coup d'envoi dans <b>{mins} min</b> · {league}",
        compo_label.format(mins=mins) if "{mins}" in compo_label else compo_label,
        "",
    ]
    if team_rows:
        lines.append("<b>━━ PICKS ÉQUIPE ━━</b>")
        lines.extend(team_rows)
        lines.append("")
    if player_rows:
        lines.append("<b>━━ PICKS JOUEUR ━━</b>")
        lines.extend(player_rows)
    return "\n".join(lines)


def _format_nba(game, tipoff, picks_data):
    """Format NBA. Retourne None si aucun pick a envoyer (evite messages vides)."""
    home = game.get("home", "?"); away = game.get("away", "?")
    mins = max(0, int((tipoff - datetime.now(tz=timezone.utc)).total_seconds() / 60))

    home_picks = (picks_data or {}).get("home_picks", []) or []
    away_picks = (picks_data or {}).get("away_picks", []) or []
    # Skip rotation_warning (joueurs hors rotation) sur l'alerte Telegram
    home_picks = [p for p in home_picks if not p.get("rotation_warning")]
    away_picks = [p for p in away_picks if not p.get("rotation_warning")]
    if not home_picks and not away_picks:
        return None

    lines = [
        f"🏀 <b>{away}</b> @ <b>{home}</b>",
        f"🕐 Tip-off dans <b>{mins} min</b> · NBA",
        "",
    ]
    for team_label, picks in [(home, home_picks), (away, away_picks)]:
        if not picks: continue
        lines.append(f"<b>━━ {team_label} ━━</b>")
        for p in picks:
            label = p.get("label", "?")
            conf  = p.get("confidence", 0)
            cote  = p.get("real_cote") or p.get("cote_min")
            edge  = p.get("edge")
            cote_str = f"  @ <b>{cote}</b>" if cote else ""
            edge_str = f" (+{edge}%)" if edge and edge > 0 else ""
            lines.append(f"• {label} <b>({conf}%)</b>{cote_str}{edge_str}")
        lines.append("")
    return "\n".join(lines).rstrip()


def _get_foot_picks(match_id):
    try:
        data = json.load(open("data/picks.json", encoding="utf-8"))
        for m in data:
            if m.get("match_id") == match_id: return m
    except Exception:
        pass
    return None


def _get_nba_picks(game_id):
    try:
        data = json.load(open("data/nba_picks.json", encoding="utf-8"))
        return data.get(str(game_id)) or data.get(game_id)
    except Exception:
        return None


# ─── High-value alerts (single pick, hors fenetre kickoff) ───────────────────

def _is_high_value_nba(pick):
    """Pick NBA qualifie pour alerte single-pick.
    EXCLUT les picks suspects (flags du moteur) :
    - rotation_warning      : joueur sorti de rotation
    - injury_warning        : Tank01 Day-to-Day / Questionable
    - last_min_warning      : dernier match MIN<<mediane (rotation evolutive)
    - book_divergence_warning : book line << notre mu (bookmaker voit autre chose)
    Resultat : ne pousse que les picks "propres" (pas de piege detecte)."""
    if pick.get("rotation_warning"):         return False
    if pick.get("injury_warning"):           return False
    if pick.get("last_min_warning"):         return False
    if pick.get("book_divergence_warning"):  return False
    conf = pick.get("confidence", 0)
    edge = pick.get("edge") or 0
    hit_l20 = pick.get("hit_l20_pct", 0)
    cote = pick.get("real_cote") or pick.get("cote_min") or 0
    return (conf >= HIGH_VALUE_NBA["confidence_min"]
            and edge >= HIGH_VALUE_NBA["edge_min"]
            and hit_l20 >= HIGH_VALUE_NBA["hit_l20_pct_min"]
            and cote >= HIGH_VALUE_MIN_COTE)


def _is_high_value_foot(pick):
    """Pick foot qualifie. Skip si cote bookmaker < 1.40 (trop bas pour valoir une mise)."""
    conf = pick.get("confidence", 0)
    cote = pick.get("cote")
    if conf < HIGH_VALUE_FOOT["confidence_min"]:
        return False
    # Si pas de cote bookmaker disponible : skip (on ne saurait pas si betable)
    if cote is None or cote < HIGH_VALUE_MIN_COTE:
        return False
    return True


def _effective_cote(pick):
    """Retourne (cote, source) ou cote = cote_book si dispo, sinon
    cote_min (estimation fair value du modèle), sinon simulation via confidence.
    source = 'book' | 'cote_min' | 'simule'.
    """
    cote = pick.get("cote")
    if cote and cote > 0:
        return float(cote), "book"
    cote_min = pick.get("cote_min")
    if cote_min and cote_min > 0:
        return float(cote_min), "cote_min"
    conf = pick.get("confidence", 0)
    sim = estimate_book_cote(conf)
    return sim, "simule"


def _is_push_eligible_team(pick):
    """Critere stricte pour push Telegram d'un team pick :
    - cote (book ou simulee) >= 1.60 sinon pas de mise interessante
    - confiance >= 50 minimum (sinon trop random meme avec une bonne cote)
    - edge_pp >= 2 minimum quand connu (sinon book a la même opinion que nous,
      aucun edge → loterie)
    - bonus : edge_pp >= 5 si dispo
    Retourne (eligible_bool, reason_str)."""
    conf = pick.get("confidence", 0)
    edge = pick.get("edge_pp")
    cote, src = _effective_cote(pick)

    # Edge minimum 2pp quand connu (book = nous → loterie)
    if edge is not None and edge < 2:
        return False, f"edge {edge}pp trop faible (min 2)"

    if cote is None:
        return False, "pas de cote ni de conf"
    if cote < HIGH_VALUE_MIN_COTE:
        return False, f"cote {cote:.2f} ({src}) < {HIGH_VALUE_MIN_COTE}"
    if conf < 50:
        return False, f"conf {conf}% trop basse (min 50)"
    # OK : cote >= 1.60 et conf >= 50. On signale l'edge si pertinent.
    extra = ""
    if edge is not None:
        if edge >= HIGH_VALUE_FOOT_EDGE_TEAM:
            extra = f", edge +{edge}pp"
        elif edge < 0:
            return False, f"conf {conf}% mais edge {edge}pp negatif"
    return True, f"conf {conf}% @ {cote:.2f} ({src}){extra}"


def _is_push_eligible_player(pick, lineup_state):
    """Critere stricte pour push Telegram d'un player pick :
    - cote (book ou simulee) >= 1.60
    - confiance >= 60 ET edge_pp >= 7 (si edge dispo) OU conf >= 65
    - lineup CONFIRMED (sinon on ne sait pas s'il sera titulaire)
    - joueur EFFECTIVEMENT dans le XI confirme (re-verif)
    - joueur PAS dans la liste des indisponibles
    Retourne (eligible_bool, reason_str)."""
    conf = pick.get("confidence", 0)
    edge = pick.get("edge_pp")
    player = pick.get("player", "")
    team_side = pick.get("team") or pick.get("side") or "home"

    # 1) Compo confirmee obligatoire
    if not lineup_state or not lineup_state.get("confirmed"):
        return False, "compo non confirmee"

    # 2) Joueur titulaire dans la compo officielle (re-verif)
    in_xi = _player_in_lineup(player, lineup_state, team_side)
    if in_xi is False:
        return False, f"{player} pas dans le XI confirme"
    if in_xi is None:
        return False, "compo dispo mais XI inconnu"

    # 3) Joueur pas blesse / suspendu
    if _player_unavailable(player, lineup_state):
        return False, f"{player} dans la liste des indisponibles"

    # 4) Cote (book ou simulee) + edge
    cote, src = _effective_cote(pick)
    if cote is None:
        return False, "pas de cote ni de conf"
    if cote < HIGH_VALUE_MIN_COTE:
        return False, f"cote {cote:.2f} ({src}) < {HIGH_VALUE_MIN_COTE}"
    if conf < 50:
        return False, f"conf {conf}% trop basse (min 50)"
    # OK : compo confirmee + titulaire + cote >= 1.60 + conf >= 50
    extra = ""
    if edge is not None:
        if edge >= HIGH_VALUE_FOOT_EDGE_PLAYER:
            extra = f", edge +{edge}pp"
        elif edge < 0:
            return False, f"conf {conf}% mais edge {edge}pp negatif"
    return True, f"conf {conf}% @ {cote:.2f} ({src}) - compo confirmee{extra}"


BOOK_LABELS = {
    "draftkings": "DK", "fanduel": "FanDuel", "betmgm": "BetMGM", "caesars": "Caesars",
    "pointsbetus": "PointsBet", "pinnacle": "Pinnacle", "unibet_eu": "Unibet",
    "unibet_uk": "Unibet UK", "betfair_ex_eu": "Betfair", "marathonbet": "Marathon",
    "betclic": "Betclic", "bwin": "Bwin",
}


def _format_hv_nba(pick, game):
    home = game.get("home_team", "?")
    away = game.get("away_team", "?")
    cote = pick.get("real_cote")
    book = BOOK_LABELS.get(pick.get("book"), (pick.get("book") or "").upper())
    edge = pick.get("edge")
    s = pick.get("stats", {})
    books_list = pick.get("books") or []
    lines = [
        "🚨 <b>PICK HIGH VALUE NBA</b> 🚨",
        "",
        f"🏀 <b>{away}</b> @ <b>{home}</b>",
        "",
        f"<b>{pick.get('label', '?')}</b>",
        "",
    ]
    if cote:
        lines.append(f"💰 Meilleure cote : <b>{book} @ {cote}</b> · edge <b>+{edge}%</b>")
        # Autres books si plusieurs
        others = [b for b in books_list if b.get("book") != pick.get("book")][:4]
        if others:
            others_str = " · ".join(
                f'{BOOK_LABELS.get(b["book"], b["book"])} @ {b["cote"]}'
                for b in others
            )
            lines.append(f"   <i>Autres : {others_str}</i>")
    lines.append(f"🎯 Confidence <b>{pick.get('confidence', 0)}%</b>")
    # Hit rate L10 / L20 + trend
    if pick.get("hit_l10") and pick.get("hit_l20"):
        td = pick.get("trend_delta", 0)
        trend_icon = ""
        if td >= 10: trend_icon = f" 📈 +{td:.0f}pp"
        elif td <= -10: trend_icon = f" 📉 {td:.0f}pp"
        lines.append(f"📊 L10 {pick['hit_l10']} ({pick.get('hit_l10_pct',0)}%) · L20 {pick['hit_l20']} ({pick.get('hit_l20_pct',0)}%){trend_icon}")
    # Stats
    if s:
        lines.append(f"📈 L5 {s.get('L5','?')} · L10 {s.get('L10','?')} · Saison {s.get('Saison','?')} → attendu <b>{s.get('mu','?')}</b>")
    # Def argument
    if pick.get("def_argument"):
        lines.append(f"🎯 {pick['def_argument']}")
    # Context chips
    ctx = pick.get("context", {})
    chips = []
    if ctx.get("pace"):  chips.append(f"pace×{ctx['pace']}")
    if ctx.get("vegas"): chips.append(f"vegas×{ctx['vegas']}")
    if ctx.get("def"):   chips.append(f"def×{ctx['def']}")
    if ctx.get("b2b"):   chips.append("B2B -4%")
    if chips:
        lines.append("⚙️ " + " · ".join(chips))
    return "\n".join(lines)


def _format_hv_foot(pick, match):
    home = match.get("home", "?")
    away = match.get("away", "?")
    league = match.get("league", "")
    cote = pick.get("cote")
    edge = pick.get("edge_pp")
    tier = pick.get("tier", "")
    lineup_status = pick.get("lineup_status") or (pick.get("context") or {}).get("lineup_status", "")
    is_player = bool(pick.get("player"))
    tier_emoji = {"safe": "🛡️", "ok": "🎯", "fun": "🎲"}.get(tier, "🚨")
    lines = [
        f"{tier_emoji} <b>PICK HIGH VALUE FOOT</b> {tier_emoji}",
        "",
        f"⚽ <b>{home}</b> vs <b>{away}</b>",
        f"<i>{league}</i>",
        "",
        f"<b>{pick.get('label', '?')}</b>",
        "",
    ]
    if cote:
        line = f"💰 Cote book <b>@ {cote:.2f}</b>"
        if edge is not None:
            color = "🟢" if edge >= 5 else ("🔵" if edge >= 0 else "🔴")
            line += f" · {color} edge <b>{edge:+.1f}pp</b>"
        lines.append(line)
    else:
        # Pas de cote book - on affiche la cote simulee comme reference
        sim = estimate_book_cote(pick.get("confidence", 0))
        if sim:
            lines.append(f"💰 Cote estimee ~<b>{sim:.2f}</b> (book inconnu - cherche au moins {HIGH_VALUE_MIN_COTE})")
    lines.append(f"🎯 Confidence <b>{pick.get('confidence', 0)}%</b>")
    if is_player and lineup_status == "confirmed":
        lines.append("✅ <b>Compo officielle - titulaire verifie</b>")
    elif is_player and lineup_status == "predicted":
        lines.append("⚠️ Compo PROBABLE (a re-confirmer 1h avant)")
    reasoning = pick.get("reasoning", "")
    if reasoning:
        lines.append("")
        lines.append(f"<i>{reasoning[:300]}</i>")
    return "\n".join(lines)


def _format_hv_match(match, hours_to_ko, lineup_state, team_picks, player_picks, fun_picks):
    """Format Telegram REGROUPÉ : 1 message par match avec tous les picks HV.
    User : "au lieu d'envoyer 6 messages, je veux 1 seul message avec tous
    les picks du match"."""
    home = match.get("home", "?")
    away = match.get("away", "?")
    league = match.get("league", "")
    lines = [f"⚽ <b>{home}</b> vs <b>{away}</b>"]
    if hours_to_ko is not None:
        if hours_to_ko < 1:
            ko_lbl = f"Coup d'envoi dans <b>{max(0, int(hours_to_ko * 60))} min</b>"
        elif hours_to_ko < 24:
            ko_lbl = f"Coup d'envoi dans <b>{hours_to_ko:.1f}h</b>"
        else:
            ko_lbl = f"Coup d'envoi dans <b>{int(hours_to_ko / 24)}j</b>"
    else:
        ko_lbl = "Match à venir"
    lines.append(f"🕐 {ko_lbl} · {league}")
    # Statut compo
    if lineup_state and lineup_state.get("confirmed"):
        lines.append("✅ <b>COMPO OFFICIELLE</b>")
    elif lineup_state and lineup_state.get("lineup_type") == "predicted":
        lines.append("⚠️ Compo PROBABLE (officielle à T-60min)")
    lines.append("")

    # Extrait UNE seule fois le bloc 'contexte du match' (FIFA gap, fiches, météo)
    # pour le mettre EN TÊTE du message au lieu de répéter sur chaque pick.
    shared_context_lines = []
    if team_picks or fun_picks:
        all_reasons = []
        for pk in (team_picks + fun_picks):
            all_reasons.append(pk.get("reasoning") or "")
        # Détecte les lignes qui se répètent dans 2+ picks (= contexte partagé)
        line_counts = {}
        for r in all_reasons:
            for ln in r.split("\n"):
                ln = ln.strip()
                if ln and not ln.startswith(("📉", "✅ Prendre", "⚠️ Compo")):
                    line_counts[ln] = line_counts.get(ln, 0) + 1
        # Garde les 3 premières lignes répétées ≥ 2 fois (signature contexte)
        for ln, cnt in line_counts.items():
            if cnt >= 2 and ln.startswith(("📊", "⭐", "🏆", "📋", "🌦", "🎯 Importance")):
                shared_context_lines.append(ln)
        shared_context_lines = shared_context_lines[:4]  # cap 4 lignes max

    if shared_context_lines:
        lines.append("<b>━━ CONTEXTE MATCH ━━</b>")
        for ctx_ln in shared_context_lines:
            lines.append(f"<i>{ctx_ln}</i>")
        lines.append("")

    _shared_set = set(shared_context_lines)

    def _short_reason(pk):
        r = (pk.get("reasoning") or "").strip()
        if not r: return ""
        # Prend la 1re ligne pertinente, en SKIPPANT les lignes déjà dans
        # le bloc contexte partagé (pour éviter la répétition).
        for line in r.split("\n"):
            line = line.strip()
            if not line: continue
            if line in _shared_set: continue
            if line.startswith(("📉", "✅ Prendre", "⚠️ Compo")): continue
            return line[:180]
        return ""

    def _cote_str(pk):
        c = pk.get("cote"); cm = pk.get("cote_min")
        if c and c > 0: return f"@ <b>{float(c):.2f}</b>"
        if cm and cm > 0: return f"@ <b>≥ {float(cm):.2f}</b>"
        return ""

    # ── PICKS ÉQUIPE ──
    if team_picks:
        lines.append("<b>━━ PICKS ÉQUIPE ━━</b>")
        for pk in team_picks[:6]:
            conf = pk.get("confidence", 0)
            row = f"• <b>{pk.get('label','?')}</b> ({conf}%) {_cote_str(pk)}"
            reason = _short_reason(pk)
            if reason:
                row += f"\n  <i>{reason}</i>"
            lines.append(row)
        lines.append("")

    # ── FUN PICKS (score exact + autres) ──
    if fun_picks:
        for pk in fun_picks[:4]:
            conf = pk.get("confidence", 0)
            lines.append(f"🎲 <b>{pk.get('label','?')}</b> ({conf}%) {_cote_str(pk)}")
            reason = _short_reason(pk)
            if reason:
                lines.append(f"  <i>{reason}</i>")
            # Pour les score exact WC : afficher le TOP 3 des alternatives
            top3 = pk.get("wc_top3") or []
            if top3 and (pk.get("direction") or "").startswith("wc_score_"):
                alts_str = " · ".join(
                    f"{t[0][0]}-{t[0][1]} ({t[1]:.1f}%)"
                    for t in top3[:3]
                    if isinstance(t, (list, tuple)) and len(t) >= 2
                )
                if alts_str:
                    lines.append(f"  <i>📐 Top 3 scores : {alts_str}</i>")
        lines.append("")

    # ── PICKS JOUEUR (uniquement si compo confirmée et titulaire vérifié) ──
    if player_picks:
        lines.append("<b>━━ PICKS JOUEUR ━━</b>")
        for pk in player_picks[:8]:
            conf = pk.get("confidence", 0)
            player = pk.get("player", "?")
            label = pk.get("label", "?")
            cote_s = _cote_str(pk)
            lines.append(f"✅ <b>{label}</b> ({conf}%) {cote_s}")
            reason = _short_reason(pk)
            if reason:
                lines.append(f"  <i>{reason}</i>")

    return "\n".join(lines).rstrip()


def send_high_value_alerts():
    """
    Scan tous les picks (NBA + foot), envoie une alerte Telegram pour CHAQUE
    pick high-value pas encore notifie. Throttle : pas plus de 1 batch par
    HIGH_VALUE_THROTTLE_HOURS (default 1h) pour permettre un cron toutes les
    5 min sans spammer le mobile.
    """
    if not TELEGRAM_CHAT_ID:
        return

    log = _load_notif_log()
    sent_ids = set(log.get("high_value_sent", []))
    new_count = 0

    # Throttle : check timestamp du dernier batch HV
    last_batch = log.get("last_hv_batch_at")
    if last_batch:
        try:
            last_dt = datetime.fromisoformat(last_batch)
            if last_dt.tzinfo is None: last_dt = last_dt.replace(tzinfo=timezone.utc)
            elapsed_h = (datetime.now(tz=timezone.utc) - last_dt).total_seconds() / 3600
            if elapsed_h < HIGH_VALUE_THROTTLE_HOURS:
                print(f"  [throttle HV] {elapsed_h:.2f}h depuis dernier batch (min {HIGH_VALUE_THROTTLE_HOURS}h) - on attend")
                return
        except Exception:
            pass

    # ─── NBA picks (uniquement matchs <= 30h ahead) ────────────────────────
    try:
        nba = json.load(open("data/nba_picks.json", encoding="utf-8"))
        now = datetime.now(tz=timezone.utc)
        for gid, game in nba.items():
            # Skip si match trop loin (eviter d'alerter sur matchs de demain+1)
            game_date = game.get("date") or ""
            try:
                ko = datetime.fromisoformat(game_date.replace("Z", "+00:00"))
                if ko.tzinfo is None: ko = ko.replace(tzinfo=timezone.utc)
                hours_ahead = (ko - now).total_seconds() / 3600
                if hours_ahead > HIGH_VALUE_NBA_MAX_HOURS_AHEAD:
                    print(f"  [HV-NBA skip] {game.get('away_team')} @ {game.get('home_team')} dans {hours_ahead:.1f}h (>30h)")
                    continue
                if hours_ahead < 0:
                    continue  # match passe
            except Exception:
                pass
            date_part = game_date[:10]
            for pk in (game.get("home_picks", []) + game.get("away_picks", [])):
                pid = f"nba_{date_part}_{gid}_{pk.get('player','?')}_{pk.get('prop','?')}_{pk.get('direction','?')}_{pk.get('line','?')}"
                if pid in sent_ids: continue
                if not _is_high_value_nba(pk): continue
                text = _format_hv_nba(pk, game)
                if tg_send(text, topic="picks"):
                    sent_ids.add(pid)
                    new_count += 1
                    print(f"  [HV-NBA] {pk.get('label','?')[:60]} (conf {pk.get('confidence')}%, edge {pk.get('edge')}%)")
    except FileNotFoundError:
        pass
    except Exception as e:
        print(f"  [hv-nba err] {e}")

    # ─── Foot picks (1 message GROUPÉ par match) ────────────────────────────
    # Regroupe TOUS les picks HV éligibles d'un match dans 1 SEUL message.
    # User : "au lieu d'envoyer 12 push pour 1 match, je veux 1 message
    # qui contient toutes les picks éligibles".
    # Tracking par match_id (pas par pick_id) → 1 envoi par match max.
    try:
        foot = json.load(open("data/picks.json", encoding="utf-8"))
        now = datetime.now(tz=timezone.utc)
        lineup_cache = {}
        def _get_lineup_state(match):
            mid = match.get("match_id")
            if mid in lineup_cache: return lineup_cache[mid]
            url = match.get("page_url") or match.get("_page_url")
            if not url:
                lineup_cache[mid] = None
                return None
            state = _refresh_lineup(url)
            lineup_cache[mid] = state
            return state

        for m in foot:
            mid = m.get("match_id")
            ko_ts = m.get("start_ts")
            hours_to_ko = None
            if ko_ts:
                try:
                    ko_dt = datetime.fromtimestamp(int(ko_ts), tz=timezone.utc)
                    hours_to_ko = (ko_dt - now).total_seconds() / 3600
                    # Skip si match déjà joué (kickoff dépassé)
                    if hours_to_ko < 0:
                        continue
                    # Skip si match trop loin (compo pas confirmée, user
                    # peut confondre avec un match passé)
                    if hours_to_ko > HIGH_VALUE_FOOT_MAX_HOURS_AHEAD:
                        continue
                    # IMPORTANT : dans la fenêtre kickoff (75 min < T < 75 min),
                    # c'est run_notifications() qui envoie le summary complet
                    # avec compo officielle. Si on push aussi le HV ici, l'user
                    # reçoit 2 messages quasi-identiques (bug Portugal vu en prod).
                    # Plage de la fenêtre kickoff : WINDOW_MIN_FROM=45 à WINDOW_MIN_TO=75 min
                    # On skip si on est dans cette fenêtre OU plus proche.
                    if hours_to_ko * 60 <= WINDOW_MIN_TO:
                        continue
                except Exception:
                    pass

            # Match déjà notifié en HV global ? skip
            match_hv_id = f"foot_hv_match_{mid}"
            if match_hv_id in sent_ids: continue

            # ── Collecte tous les picks HV éligibles du match ────────────────
            # Lineup state (compo officielle ou pas) — utile pour les player picks
            ln_state = _get_lineup_state(m)
            elig_team = []
            for pk in m.get("picks", []):
                ok, _r = _is_push_eligible_team(pk)
                if ok: elig_team.append(pk)
            elig_player = []
            # Player picks : seulement si dans la fenêtre kickoff et compo confirmée
            if hours_to_ko is None or hours_to_ko <= PUSH_PLAYER_KICKOFF_WINDOW_HOURS:
                for pk in (m.get("home_players", []) + m.get("away_players", [])):
                    ok, _r = _is_push_eligible_player(pk, ln_state)
                    if ok: elig_player.append(pk)
            elig_fun = []
            for pk in m.get("fun_picks", []):
                dir_str = (pk.get("direction") or "")
                is_score = dir_str.startswith("wc_score_")
                if is_score and (ln_state is None or not ln_state.get("confirmed")):
                    continue  # score exact attend la compo confirmée
                cote_eff, src = _effective_cote(pk)
                if cote_eff is None: continue
                if is_score:
                    min_cote = 4.0 if src == "book" else 3.5
                    if cote_eff < min_cote: continue
                else:
                    if cote_eff < 2.0: continue
                elig_fun.append(pk)

            # Skip si aucun pick éligible pour ce match
            if not (elig_team or elig_player or elig_fun):
                continue

            # ── Construit 1 SEUL message regroupé pour ce match ──────────────
            text = _format_hv_match(m, hours_to_ko, ln_state, elig_team, elig_player, elig_fun)
            if not text: continue
            if tg_send(text, topic="picks"):
                sent_ids.add(match_hv_id)
                new_count += 1
                print(f"  [HV-FOOT-MATCH] {m.get('home')} vs {m.get('away')} : "
                      f"{len(elig_team)}T + {len(elig_player)}P + {len(elig_fun)}F")
    except FileNotFoundError:
        pass
    except Exception as e:
        print(f"  [hv-foot err] {e}")

    log["high_value_sent"] = sorted(sent_ids)
    if new_count > 0:
        # On marque le timestamp uniquement si on a effectivement envoye -> evite
        # de bloquer le throttle inutilement si pas de pick HV ce run.
        log["last_hv_batch_at"] = datetime.now(tz=timezone.utc).isoformat()
    _save_notif_log(log)
    if new_count:
        print(f"[HV] {new_count} alerte(s) high-value envoyee(s) - throttle {HIGH_VALUE_THROTTLE_HOURS}h activee")
    else:
        print(f"[HV] Aucune nouvelle alerte (deja {len(sent_ids)} pick(s) high-value envoyes au total)")


# ─── Recapitulatif quotidien (1 seul message) ───────────────────────────────
# Demande de Wilson (30/10/2026) : plus un message par pick ou par match, mais UN message par jour,
# vers 20 h (heure de Paris), avec match par match tous les picks high value des 24 h suivantes
# (foot du soir, nuit NBA, foot du lendemain apres-midi). Envoye par la veille (nba_live.py), qui tourne
# en continu ; la Bankroll IA garde ses propres messages.
DIGEST_HOUR_PARIS = 20
DIGEST_WINDOW_H = 24
JOURS_FR = ["lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim."]


def _paris(dt):
    try:
        from zoneinfo import ZoneInfo
        return dt.astimezone(ZoneInfo("Europe/Paris"))
    except Exception:
        return dt + timedelta(hours=1)


def build_hv_digest(now=None, window_h=DIGEST_WINDOW_H):
    """Texte du message unique : picks high value (NBA + foot) des matchs qui commencent dans les
    window_h prochaines heures, regroupes par match et tries par heure. None si aucun pick."""
    now = now or datetime.now(timezone.utc)
    blocks = []
    try:
        nba = json.load(open("data/nba_picks.json", encoding="utf-8"))
    except (OSError, ValueError):
        nba = {}
    for gid, game in nba.items():
        try:
            ko = datetime.fromisoformat((game.get("date") or "").replace("Z", "+00:00"))
            if ko.tzinfo is None: ko = ko.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        if not 0 <= (ko - now).total_seconds() / 3600 <= window_h: continue
        picks = [pk for pk in (game.get("home_picks") or []) + (game.get("away_picks") or []) if _is_high_value_nba(pk)]
        if not picks: continue
        kl = _paris(ko)
        lines = [f"🏀 <b>{game.get('away_team', '?')} @ {game.get('home_team', '?')}</b> · {JOURS_FR[kl.weekday()]} {kl:%H:%M}"]
        for pk in picks:
            book = BOOK_LABELS.get(pk.get("book"), (pk.get("book") or "").upper())
            cote = f" — <b>{book} @ {pk['real_cote']}</b>" if pk.get("real_cote") else ""
            lines.append(f"• {pk.get('label', '?')}{cote} · edge +{pk.get('edge')} % · confiance {pk.get('confidence')} %")
        blocks.append((ko, "\n".join(lines)))
    try:
        foot = json.load(open("data/picks.json", encoding="utf-8"))
    except (OSError, ValueError):
        foot = []
    for m in foot:
        try:
            ko = datetime.fromtimestamp(int(m.get("start_ts")), tz=timezone.utc)
        except (TypeError, ValueError):
            continue
        if not 0 <= (ko - now).total_seconds() / 3600 <= window_h: continue
        sel = [pk for pk in m.get("picks") or [] if _is_push_eligible_team(pk)[0]]
        for pk in m.get("fun_picks") or []:
            if (pk.get("direction") or "").startswith("wc_score_"): continue   # score exact : attend la compo officielle
            c, _src = _effective_cote(pk)
            if c is not None and c >= 2.0: sel.append(pk)
        if not sel: continue
        kl = _paris(ko)
        lines = [f"⚽ <b>{m.get('home', '?')} - {m.get('away', '?')}</b> · {JOURS_FR[kl.weekday()]} {kl:%H:%M} · <i>{m.get('league', '')}</i>"]
        for pk in sel:
            c, src = _effective_cote(pk)
            cote = (f" — <b>@ {c:.2f}</b>" if src == "book" else f" — cote mini {c:.2f}") if c else ""
            edge = f" · edge {pk['edge_pp']:+.1f} pts" if pk.get("edge_pp") is not None else ""
            lines.append(f"• {pk.get('label', '?')}{cote}{edge} · confiance {pk.get('confidence', 0)} %")
        blocks.append((ko, "\n".join(lines)))
    safe = _safe_block(now, window_h)
    if not blocks and not safe:
        return None
    blocks.sort(key=lambda b: b[0])
    n_picks = sum(b[1].count("\n•") for b in blocks)
    head = (f"🎯 <b>Tes picks du soir</b> · {_paris(now):%d/%m}\n"
            f"Matchs des {window_h} prochaines heures, heures de Paris. (Ma Bankroll IA parie à part.)")
    hv = (f"🔥 <b>High value</b> · {len(blocks)} match{'s' if len(blocks) > 1 else ''}, {n_picks} pick{'s' if n_picks > 1 else ''}\n\n"
          + "\n\n".join(b[1] for b in blocks)) if blocks else "🔥 <b>High value</b> : aucun ce soir."
    return head + ("\n\n" + safe if safe else "") + "\n\n" + hv


SAFE_MAX = 3   # paris safe par message (simples d'abord, combine si moins de 3 simples)


def _safe_block(now, window_h=DIGEST_WINDOW_H):
    """Props NBA « safe » (demande de Wilson, 29/10 puis 04/11/2026 : pour lui, plus dans la bankroll) : le cote que
    le bookmaker ET la simulation donnent nettement favori, cote 1,50 mini, ou un combine de deux jambes tres
    probables de matchs differents qui atteint 1,50 (regles nba_bankroll.SAFE)."""
    try:
        import nba_bankroll as BK
        games = json.load(open("data/nba_sim.json", encoding="utf-8")).get("games") or []
    except Exception:
        return ""
    soon = []
    for g in games:
        try:
            ko = datetime.fromisoformat(g["date"].replace("Z", "+00:00"))
        except (KeyError, ValueError):
            continue
        if 0 <= (ko - now).total_seconds() / 3600 <= window_h: soon.append(g)
    cands = BK.safe_candidates(soon)
    plan = BK.SAFE
    old = dict(plan)
    try:
        plan["per_night"] = SAFE_MAX
        bets = BK.plan_safe(cands, 100.0, set(), 0)
    finally:
        plan.clear(); plan.update(old)
    if not bets:
        return ""
    unit = BK.UNIT_FR
    leg = lambda c: (f"{c['name']} ({c['team']} vs {c['opp']}, {_paris(datetime.fromisoformat(c['date'].replace('Z', '+00:00'))):%H:%M}) : "
                     f"{'Over' if c['side'] == 'o' else 'Under'} {c['line']:g} {unit.get(c['stat'], c['stat'])}")
    out = [f"🛡️ <b>Safe</b> · NBA"]
    for b in bets:
        c = b["legs"]
        if len(c) == 1:
            out.append(f"• {leg(c[0])} — <b>@ {b['odds']:.2f}</b> · proba {round(100 * b['p'])} % "
                       f"(simu {round(100 * c[0]['p_sim'])} %, bookmaker {round(100 * c[0]['p_mkt'])} %)")
        else:
            out.append(f"• Combiné <b>@ {b['odds']:.2f}</b> · proba {round(100 * b['p'])} %\n   – " + "\n   – ".join(leg(x) for x in c))
    out.append("<i>Cotes DraftKings ; forte probabilité ≠ gain garanti (la marge du bookmaker reste dessus).</i>")
    return "\n".join(out)


# ─── Main ────────────────────────────────────────────────────────────────────

def run_notifications():
    if not TELEGRAM_CHAT_ID:
        print("[!] TELEGRAM_CHAT_ID vide. Lance d'abord : python notify.py setup")
        return

    # Depuis le 30/10/2026 : plus d'alerte par pick ni de resume par match ; un seul recapitulatif par jour
    # (build_hv_digest), envoye vers 20 h par la veille nba_live.py.
    print("[notify] alertes par pick / par match desactivees : recapitulatif quotidien envoye par la veille (20 h)")
    return

    # 2. Notifications par match (30 min avant kickoff, summary complet)
    log = _load_notif_log()
    notified = log.get("notified", {})

    foot = _upcoming_football()
    nba  = _upcoming_nba()
    print(f"\n=== Notifs kickoff : {len(foot)} matchs foot + {len(nba)} matchs NBA dans la fenetre ({WINDOW_MIN_FROM}-{WINDOW_MIN_TO} min) ===")

    n_sent = 0
    for match, ko in foot:
        mid = match.get("id")
        key = f"foot_{mid}"
        if key in notified:
            print(f"  [skip] {match.get('home')} vs {match.get('away')} - deja notifie a {notified[key]}")
            continue
        # Refresh lineup
        page_url = match.get("_page_url")
        lineup = _refresh_lineup(page_url) if page_url else None
        # Picks
        picks = _get_foot_picks(mid)
        text = _format_foot(match, ko, picks, lineup)
        if text is None:
            # Compo pas encore officielle OU rien d'envoyable - on attend la prochaine notif
            # On NE marque PAS comme notified pour retenter au prochain cron
            continue
        ok = tg_send(text, topic="picks")
        if ok:
            notified[key] = datetime.now(timezone.utc).isoformat()
            n_sent += 1
            print(f"  [OK] {match.get('home')} vs {match.get('away')} (kickoff dans {int((ko - datetime.now(tz=timezone.utc)).total_seconds()/60)} min)")
        else:
            print(f"  [ERR] echec envoi pour {mid}")

    for game, tip in nba:
        gid = game.get("game_id")
        key = f"nba_{gid}"
        if key in notified:
            print(f"  [skip] {game.get('away')} @ {game.get('home')} - deja notifie")
            continue
        picks = _get_nba_picks(gid)
        text = _format_nba(game, tip, picks)
        if text is None:
            print(f"  [skip {game.get('away')} @ {game.get('home')}] aucun pick a notifier")
            continue
        ok = tg_send(text, topic="picks")
        if ok:
            notified[key] = datetime.now(timezone.utc).isoformat()
            n_sent += 1
            print(f"  [OK] {game.get('away')} @ {game.get('home')} (tip dans {int((tip - datetime.now(tz=timezone.utc)).total_seconds()/60)} min)")
        else:
            print(f"  [ERR] echec envoi pour {gid}")

    log["notified"] = notified
    _save_notif_log(log)
    print(f"\n[OK] {n_sent} notif(s) envoyee(s)")


def main():
    if len(sys.argv) > 1:
        cmd = sys.argv[1]
        if cmd == "setup":
            discover_chat_id()
            return
        if cmd == "test":
            ok = tg_send("🎯 <b>Test sport-picks</b>\n\nSi tu vois ce message, ton bot Telegram est OK !")
            print("OK" if ok else "Echec")
            return
    run_notifications()


if __name__ == "__main__":
    main()
