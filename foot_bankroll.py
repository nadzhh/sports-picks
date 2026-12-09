"""
foot_bankroll.py — Bankroll IA foot : « défi x2 » (Wilson, 26/11/2026 : « une deuxième bankroll IA spécial foot,
100 € de départ, tu te gères comme tu veux, tu paries ce que tu veux, combien tu veux ; le but est de faire x2 en
10 jours »).

Chiffré avant de construire (Monte Carlo, 200 000 défis, espérance -4 % par pari faute d'avantage démontré, ~20 paris) :
règles prudentes 0 % de chances de x2 ; ce mode défi 15-20 % de x2 et 25-30 % de finir sous 50 € ; tout miser sur une
cote de 2,0 : 48 % (pile ou face). Wilson a choisi ce mode défi, avec des défis de 10 jours enchaînés qui repartent du
solde. Ce mode ne vaut que pour cette bankroll : la Bankroll IA NBA garde ses règles prudentes.

Règles du défi :
  - chaque jour de match (jour de Paris du coup d'envoi) : au plus 2 paris simples (cote 1,80 à 3,00) et 1 combiné
    de 2-3 matchs différents (cote totale 3 à 5, coût <= 8 %), un seul pari par match ;
  - mise selon la confiance : forte 15 % (espérance >= 0 et simulation d'accord), moyenne 10 % (coût <= 3 %,
    simulation pas contre), correcte 5 % (coût <= 6 % ; 8 % jusqu'au 04/12/2026 : 0 sur 5 en foot) ; combiné 8 % ; au plus 35 % du capital engagé par jour ;
  - freins : sous 50 €, mises divisées par 2 ; objectif atteint (x2) -> défi gagné, plus aucun pari jusqu'à la fin
    des 10 jours ; à la fin, nouveau défi x2 à partir du solde (recharge à 100 € si la bankroll est à sec) ;
  - cotes DraftKings publiées par ESPN (marge retirée pour la probabilité juste, simulation foot sur les +/- 2,5 buts),
    comme les picks du jour : bankroll fictive, aucun argent réel ; la cote française estimée est ~15 % plus basse.

Paliers sécurisés (Wilson, 27/11/2026 : « hier 2 paris à 15 € passés, tu es monté à 128 € ; puis 19 € sur 2 buteurs :
c'est ce que j'attends de toi, mais il fallait anticiper que si les 2 ne passaient pas tu passais à 90 €, -10 sur
l'objectif ») : paliers départ, x1,2, x1,5, x1,75, x2 ; dès qu'un palier est atteint, le précédent est sécurisé :
la somme des mises EN COURS (pire cas : tout perdu) ne peut plus faire passer sous ce plancher. Avant le 1er palier,
au plus 30 % du départ en jeu. Coincé au plancher : une seule petite mise (5 %) quand rien n'est en cours.
Chiffré (Monte Carlo, 7 jours de match, EV -4 %) : x2 7,8 % -> 5,2 %, finir sous 50 € 23 % -> 0 %.

Même moteur pour la Bankroll IA NBA depuis le 27/11/2026 (Wilson : « gère la bankroll basket de la même manière,
on stagne à 110 € depuis 3 semaines ») : sport="nba", props NBA du simulateur (probabilité calée), décision dans les
2 h 30 avant le match (rapport des blessures), nuit NBA ; ses anciens paris restent réglés par nba_bankroll.

    st = load(); settle(st); placed = decide(st); save(st)        # foot
    st = load(sp="nba"); settle(st, box, sp="nba"); decide(st, sp="nba")
"""
import json
import math
from datetime import datetime, timedelta, timezone
from itertools import combinations
from pathlib import Path

PATH = Path("data/foot_bankroll.json")
START = 100.0
DAYS = 10
RULES = {
    "single_odds": (1.25, 2.00), "per_day_single": 2, "per_day_combo": 2,
    "stake": {"forte": 0.15, "moyenne": 0.10, "correcte": 0.05}, "combo_stake": 0.08,
    "cost": {"moyenne": -0.12, "correcte": -0.12},   # 07/12 : la marge ne compte plus (Wilson)
    "leg_odds": (1.10, 1.60), "leg_p": 0.60, "leg_ev": -0.15, "combo_odds": (2.0, 4.5), "combo_cost": -1.0,
    "day_max": 0.35, "brake_below": 50.0, "brake": 0.5, "min_stake": 0.5,
    "lead_min": 25, "horizon_h": 16, "first_hour": 9,
    # 26/11/2026 (Wilson : « buteurs titulaires, passes décisives », mises normales) : paris joueurs, compositions
    # officielles publiees (foot_player_props), 2 par jour, 1 par match, cote 1,80 a 5,00
    "per_day_player": 2, "player_odds": (1.25, 5.00), "player_max": 0.05, "odds_ref": 2.5,
    # 30/11/2026 (Wilson : « mises de 0,5 % a 15 %, tu peux faire des gros combines jusqu'a 10 matchs pour cumuler des
    # cotes, en gardant la gestion du foot ») : 1 gros combine par jour, 4 a 10 matchs, cote 5 a 30 ; la marge se
    # multiplie a chaque match (mesure 30/11 : -5 a -7 % de CLV par jambe courte -> ~-40 % sur 10) : cout <= 25 % selon
    # mon modele et petite mise (1,5 % a cote 4, 0,75 % a 8, 0,5 % au-dela de 12) ; paliers / plancher inchanges
    "per_day_big": 1, "big_legs": (4, 10), "big_odds": (5.0, 30.0), "big_cost": -0.25, "big_leg_odds": (1.12, 1.80),
    "big_leg_p": 0.60, "big_stake": (0.005, 0.015), "big_k": 0.06,
}
SITE = "https://nadzhh.github.io/sports-picks/"
LEVELS = (1.0, 1.2, 1.5, 1.75, 2.0)      # paliers, en multiple du depart du defi
FLOOR0 = 0.70                            # avant le 1er palier : plancher a 70 % du depart (30 % en jeu au plus)
STUCK = 0.05                             # coince au plancher : une mise de 5 % si rien n'est en cours
CFG = {
    "foot": {"path": PATH, "sport": "foot", "label": "foot", "ico": "⚽", "first_hour": 9, "horizon_h": 16, "lead_min": 25,
             "night": False, "prefix": "f", "key": "fb", "combo_players": False},
    "nba": {"path": Path("data/nba_bankroll.json"), "sport": "nba", "label": "NBA", "ico": "🏀", "first_hour": 0,
            "horizon_h": 2.5, "lead_min": 15, "night": True, "prefix": "n", "key": "nb", "combo_players": True,
            "sports": ("nba",)},   # NHL : ajoutee puis retiree le 07/12/2026 (Wilson : « pas dans les bankroll pour l'instant »)
    # 🏒 Bankroll IA hockey (Wilson, 08/12/2026 : « rajoute une bankroll Hockey, comme ca plus de quiproquo ») : meme
    # moteur et memes regles de defi, 100 EUR de depart ; matchs NHL seulement (vainqueur prolongation et tirs au but
    # compris, total de buts ; DraftKings via ESPN, marge retiree, pas de simulation hockey), nuit US, decision dans
    # les 6 h avant le match.
    "nhl": {"path": Path("data/nhl_bankroll.json"), "sport": "nhl", "label": "hockey", "ico": "🏒", "first_hour": 0,
            "horizon_h": 6, "lead_min": 15, "night": True, "prefix": "h", "key": "hb", "combo_players": False,
            "sports": ("nhl",)},
}

try:
    from zoneinfo import ZoneInfo
    TZ = ZoneInfo("Europe/Paris")
except Exception:
    TZ = timezone(timedelta(hours=1))


def _t(iso):
    return datetime.fromisoformat(iso.replace("Z", "+00:00"))


def day_of(iso, sp="foot"):
    if CFG[sp]["night"]:
        from nba_sim_bilan import night_of
        return night_of(iso)
    return _t(iso).astimezone(TZ).strftime("%Y-%m-%d")


def _round(x):
    return math.floor(round(x * 10, 6)) / 10


def load(path=None, sp="foot"):
    path = path or CFG[sp]["path"]
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"start": START, "created": datetime.now(timezone.utc).isoformat(timespec="minutes"),
                "bets": [], "challenges": [], "topups": []}


def save(state, path=None, sp="foot"):
    path = path or CFG[sp]["path"]
    state["updated"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    tmp = Path(str(path) + ".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=0), encoding="utf-8")
    tmp.replace(path)


def equity(state):
    return (state["start"] + sum(x["amount"] for x in state.get("topups") or [])
            + sum(b.get("pnl", 0.0) for b in state["bets"] if b["status"] != "open"))


def cash(state):
    return equity(state) - sum(b["stake"] for b in state["bets"] if b["status"] == "open")


RESET = Path("data/defi_reset.json")   # {"foot": iso, "nba": iso} : relance demandee par Wilson (appliquee par la veille)


def _reset_at(sp):
    try:
        return json.loads(RESET.read_text(encoding="utf-8")).get(sp)
    except (OSError, ValueError, AttributeError):
        return None


def challenge(state, now=None, sp=None):
    """Défi en cours (créé / clôturé / déclaré gagné au passage). Renvoie le défi actif."""
    now = now or datetime.now(timezone.utc)
    chs = state.setdefault("challenges", [])
    ch = chs[-1] if chs else None
    eq = equity(state)
    # 07/12/2026 (Wilson : « nouveau defi pour les 2 : x2 en 10 j, on passe le premier defi en echec ») : un defi commence
    # avant la relance demandee -> clos en « échec » tout de suite (paris en cours compris), nouveau defi depuis le capital
    rs = _reset_at(sp) if sp else None
    if ch and rs and ch.get("status") == "en cours" and ch["start_at"] < rs and now >= _t(rs):
        ch.update(status="gagné" if ch.get("won_at") else "échec", end_eq=round(eq, 2), closed_at=now.isoformat(timespec="minutes"))
        for c in chs:
            if c.get("status") == "terminé": c["status"] = "échec"
        ch = None
    if ch and now >= _t(ch["end_at"]) and not any(b["status"] == "open" for b in state["bets"]):
        ch.update(status="gagné" if ch.get("won_at") else "échec", end_eq=round(eq, 2))
        ch = None
    if ch is None or ch.get("status") != "en cours":
        if eq < 1.0:   # bankroll a sec : recharge a 100 EUR, notee a part (le defi suivant repart de la)
            state.setdefault("topups", []).append({"at": now.isoformat(timespec="minutes"), "amount": round(START - eq, 2)})
            eq = equity(state)
        ch = {"n": len(chs) + 1, "start_at": now.isoformat(timespec="minutes"),
              "end_at": (now + timedelta(days=DAYS)).isoformat(timespec="minutes"),
              "start_eq": round(eq, 2), "target": round(2 * eq, 2), "status": "en cours", "best": round(eq, 2)}
        chs.append(ch)
    ch["best"] = round(max(ch.get("best", eq), eq), 2)
    if not ch.get("won_at") and eq >= ch["target"]:
        ch["won_at"] = now.isoformat(timespec="minutes")
    return ch


MOVES = Path("data/bankroll_move.json")   # {"from": "nba", "to": "nhl", "bets": [ids]} : deplacement demande par Wilson


def move_in(state, sp, now=None):
    """Paris deplaces d'une autre bankroll vers celle-ci (Wilson, 08/12/2026 : « deplace les paris hockey d'hier dans la
    bankroll hockey »). Applique par la VEILLE (jamais l'etat reel en local). Idempotent : les ids deja recus sont notes
    dans state["moved_in"] ; un pari recu mais encore present a la source y est retire au passage suivant.
    Renvoie (nombre de paris recus, etat source modifie ou None, sp source)."""
    try:
        mv = json.loads(MOVES.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0, None, None
    if mv.get("to") != sp or mv.get("from") not in CFG or mv["from"] == sp: return 0, None, None
    src_sp, ids = mv["from"], [str(i) for i in mv.get("bets") or []]
    got = set(state.setdefault("moved_in", []))
    src = load(sp=src_sp)
    n = 0
    todo = [b for b in src["bets"] if b["id"] in ids and b["id"] not in got]
    if todo:
        ch = challenge(state, now, sp)
        for b in todo:
            nb = json.loads(json.dumps(b))
            nb.update(id=f'{b["day"]}-{CFG[sp]["prefix"]}m{len(state["moved_in"]) + 1}', challenge=ch["n"], moved_from=src_sp,
                      moved_id=b["id"])
            for l in nb["legs"]:
                l["sport"] = CFG[sp]["sport"]
                for k in ("key", "ev_key"):
                    if l.get(k, "").startswith(CFG[src_sp]["key"] + "|"):
                        l[k] = CFG[sp]["key"] + l[k][len(CFG[src_sp]["key"]):]
            state["bets"].append(nb); state["moved_in"].append(b["id"]); n += 1
        challenge(state, now, sp)   # capital et plus haut du defi avec les paris recus
    left = [b for b in src["bets"] if b["id"] in set(state["moved_in"])]
    if not left: return n, None, src_sp
    src["bets"] = [b for b in src["bets"] if b["id"] not in set(state["moved_in"])]
    return n, src, src_sp


def floor(ch, eq=None):
    """Plancher securise du defi : le palier precedant le plus haut palier atteint (70 % du depart avant le 1er).
    Deja passe dessous (perte d'avant la regle, 27/11/2026 : 88,68 EUR pour un palier de 100) : le plus haut palier
    securise encore sous le capital (sinon le defi serait bloque a une mise de 5 %)."""
    s = ch["start_eq"]
    reached = [s * k for k in LEVELS if ch.get("best", s) >= s * k - 1e-6]
    secured = [s * FLOOR0] + reached[:-1]
    if eq is not None:
        secured = [x for x in secured if x <= eq + 1e-6] or [min(s * FLOOR0, eq)]
    return round(max(secured), 2)


def odds_factor(d):
    """Mise reduite au-dela d'une cote de 2,50 (meme gain vise, moins de capital expose) : 1 jusqu'a 2,50,
    0,71 a 3,10, 0,5 a 4,00."""
    return min(1.0, (RULES["odds_ref"] - 1) / max(d - 1, 0.01))


# 07/12/2026 (Wilson : « les bankrolls IA sont en tres mauvaise posture [...] ChatGPT sans contexte me donne des matchs,
# des combines a 2/3/4 et ca gagne ; il faut changer ca ») : la confiance ne vient plus de l'esperance (= de l'ECART
# entre ma simulation et le marche) mais de l'ACCORD des deux et de la probabilite.
# Mesure : quand ma simulation depasse le marche de plus de 10-12 pts, c'est le marche qui a raison (defis : 25 % de
# reussite pour 27 % annonces par le marche, ROI -14 % ; buteurs / passeurs joues 2 sur 14, -50,40 EUR ; labo :
# « simu_recale », qui joue ces ecarts, -10 % sur 319 paris). Quand ils sont d'accord et que c'est probable, ca passe
# (defis : ecart -3..+7 pts et marche >= 45 % -> 56 % de reussite, +6 % sur 57 ; labo « consensus » 63 %, +4,8 % sur 314).
# 07/12/2026, 2e temps (Wilson : « 3 matchs avec 1 vainqueur a 1,25, je m'en fous, en combine ca fait une tres belle cote ;
# Sengun -35,5 PRA finit a 55, Getafe-Valencia nul -> Valencia gagne 3-0 : mauvaises analyses ; tu te fies trop a la marge
# bookmaker, je m'en branle de la marge, je veux des paris gagnants ») : on joue ce qui PASSE. Probabilite du marche
# d'abord (la plus juste mesuree) ; ma simulation ne sert plus que de veto (elle voit un danger -> pas de pari) ; la
# marge n'entre plus dans le choix. Combines faits de gros favoris (>= 65 %, cote 1,10-1,60), 2 a 4 matchs.
ACCORD = (-0.10, 1.0)         # paris JOUEUR : simulation pas plus de 10 pts sous le marche (veto)
# Paris SIMPLES (audit du 09/12/2026, Wilson : « soigner la plaie ») : la simulation doit voir au moins 3 pts DE PLUS
# que le marche. Historique de la simu (249 matchs, 1N2 cote 1,25-3) : simu >= marche + 3 pts -> 33 paris, 58 % gagnes,
# ROI +18,5 % (positif avant ET depuis le 20/11) ; simu sous le marche (autorise jusque-la) -> 113 paris, ROI -11 %.
# Bankroll : 7/8 quand la simu etait au-dessus, 2/7 sinon.
ACCORD_SINGLE = (0.03, 1.0)
# Jambes de combines (favoris >= 65 %) : PAS de veto. Mesure (69 favoris de l'historique, clôture Pinnacle) : la simulation
# ne repere pas ceux qui tombent (11 sur 11 gagnes quand elle etait 10 pts et plus SOUS le marche).
LEG_ACCORD = (-1.0, 1.0)
P_TIER = (("forte", 0.70), ("moyenne", 0.62), ("correcte", 0.55))   # probabilite du marche (sans marge) mini par niveau
COMBO_WINDOWS = ((2.0, 3.0), (3.0, 4.5))   # cotes totales des 2 combines du jour
COMBO_STAKES = (0.10, 0.05)                # mise de chacun (part du capital)
# buteur / passeur (probabilite du marche) : 5 % au plus, toujours sous les paris simples
SCORER_TIER = (("forte", 0.40, 0.05), ("moyenne", 0.30, 0.035), ("correcte", 0.18, 0.02))


PTAG = {"goal": "buteur", "ast": "passeur", "dec": "décisif"}   # marche joueur -> etiquette du pari


def _conf(x):
    """(niveau, part du capital) ou None : accord simulation / marche, puis probabilite du marche."""
    ps, pm = x.get("p_sim"), x.get("p_fair") or x["p"]
    single_foot = x.get("sport", "foot") == "foot" and not (x.get("market") in ("goal", "ast", "dec") or x.get("kind") == "player")
    if single_foot:       # seuil remesure chaque nuit (foot_player_lab.single_edge_min, 3 pts au depart)
        try:
            import foot_player_lab as FPL
            acc = (FPL.single_edge_min(), ACCORD_SINGLE[1])
        except Exception:
            acc = ACCORD_SINGLE
    else:
        acc = ACCORD      # NBA / NHL : regle inchangee (la preuve ne porte que sur le foot)
    if single_foot and ps is None: return None         # pas de simulation : pas d'avantage mesurable
    if ps is not None and not acc[0] <= ps - pm <= acc[1]: return None
    if x.get("market") in ("goal", "ast", "dec"):   # dec : joueur decisif (08/12/2026), meme plafond de 5 %
        # buteur / passeur : jamais ecartes, mise adaptee (Wilson 07/12 : « je ne veux pas que tu ecartes les buteurs /
        # passeurs, il faut juste adapter la mise, max 5 % ») ; les plus probables d'abord (rows trie par p_fair)
        for lvl, pmin, frac in SCORER_TIER:
            if pm >= pmin: return lvl, frac
        return None
    if x["ev"] < RULES["cost"]["correcte"]: return None
    for lvl, pmin in P_TIER:
        if pm >= pmin: return lvl, RULES["stake"][lvl]
    return None


def _is_total(x):
    """Plus / moins de buts. 09/12/2026 : sur 337 matchs relies a la ligne de cloture DraftKings (ESPN), la simulation
    ne bat pas le marche sur le nombre de buts (Brier 0,2534 contre 0,2459 ; simu >= marche + 3 pts : 73/160, -13 % ;
    les deux moities negatives a tous les seuils). Ces paris simples restent SUIVIS sans mise (fantomes) ; ils
    reviendront si le suivi montre un avantage. Le 1N2 garde sa regle (simu >= marche + 3 pts : +5 % a la cloture)."""
    k = ((x.get("res") or {}).get("key") or [None])[0]
    lab = str(x.get("label") or "")
    return k == "totals" or lab.startswith(("Plus de", "Moins de"))


def _player_odds_ok(x):
    """Fourchette de cote d'un pari joueur. Buteurs : plafond remesure chaque nuit (foot_player_lab, 09/12/2026 :
    entre 2,5 et 5 le bookmaker prend une marge enorme, 11-19 % de buteurs reels pour 28 % annonces ; 2,50 au depart)."""
    lo, hi = RULES["player_odds"]
    if x.get("market") in ("goal", "dec"):    # decisif (buteur ou passeur) : meme plafond que les buteurs (09/12)
        try:
            import foot_player_lab as FPL
            hi = min(hi, FPL.scorer_odds_max())
        except Exception:
            hi = min(hi, 2.50)
    return lo <= x["price"] <= hi


def nhl_candidates(now, hours):
    """Lignes NHL (DraftKings via ESPN, marge retiree) pour la Bankroll IA hockey (CFG["nhl"], 08/12/2026 ; d'abord
    dans la bankroll basket le 07/12, retiree le meme jour). Pas de simulation NHL : probabilite du marche seule, comme les favoris.
    Meme liste que le palier 🏒 Hockey des picks du jour (picks_du_jour.nhl_candidates)."""
    import picks_du_jour as PJ
    return PJ.nhl_candidates(now, hours)


def candidates(now, sp="foot"):
    import picks_du_jour as PJ
    c = CFG[sp]
    pool = (PJ.value_candidates(now, max(c["horizon_h"], 1), min_ev=-0.15) if sp != "nhl"
            else nhl_candidates(now, max(c["horizon_h"], 1)))
    if sp == "nba":   # props NBA = paris joueurs du defi
        pool += [dict(x, kind="player", market="prop") for x in PJ.prop_candidates(now, max(c["horizon_h"], 1), min_ev=-0.15)]
        # NHL retiree le 07/12/2026 (Wilson : picks Telegram + branche Hockey du site, « pas dans les bankroll pour
        # l'instant ») ; pour la remettre : decommenter et ajouter "nhl" a CFG["nba"]["sports"]
        # pool += nhl_candidates(now, max(c["horizon_h"], 1))
    out = []
    for x in pool:
        if x.get("sport") not in c.get("sports", (c["sport"],)): continue
        if not timedelta(minutes=c["lead_min"]) <= _t(x["ko"]) - now <= timedelta(hours=c["horizon_h"]): continue
        out.append(x)
    return out


def _leg(x, tag, sp="foot"):
    import picks_du_jour as PJ
    pj = {k: x.get(k) for k in ("kind", "src", "sport", "match_id", "match", "label", "price", "ko", "res", "book", "fair_src")}
    key = f'{CFG[sp]["key"]}|{x["match_id"]}|{x["label"]}'
    return {"key": key, "ev_key": key, "pj": pj, "name": x["match"], "team": x.get("league", ""), "opp": x.get("book", ""),
            "stat": x["label"], "side": "", "line": 0, "dec": x["price"], "am": None, "price_fr": round(x["price"] * PJ.FR_US, 2),
            "p_sim": x.get("p_sim") if x.get("p_sim") is not None else x["p"], "p_mkt": x.get("p_fair") or x["p"],
            "date": x["ko"], "gid": "", "pid": "", "sport": CFG[sp]["sport"], "tag": tag}


def decide(state, now=None, sp="foot"):
    """Place les paris du défi pour les matchs des prochaines heures. Renvoie la liste des paris placés."""
    now = now or datetime.now(timezone.utc)
    cf = CFG[sp]
    ch = challenge(state, now, sp)
    if ch.get("won_at"): return []                       # objectif atteint : on fige jusqu'a la fin du defi
    if now.astimezone(TZ).hour < cf["first_hour"]: return []
    eq = equity(state)
    brake = RULES["brake"] if eq < 0.5 * ch["start_eq"] else 1.0
    fl = floor(ch, eq)
    # 27/11/2026, precise par Wilson : « je dis pas que le gain ne doit pas gonfler la mise, il faut que ca se base sur
    # une logique de confiance ; 19 EUR sur 2 buteurs, il aurait fallu rester a 5 % max (6,40 EUR sur 128) » :
    # mises en % du capital du moment selon la confiance ; au-dela de 2,50 la mise baisse avec la cote ;
    # buteur / passeur : le tiers du bareme (forte 5 %, moyenne 3,3 %, correcte 2,7 %), jamais plus de 5 %.
    base = eq
    dfi = [b for b in state["bets"] if b.get("mode") == "défi"]
    taken = {l["pj"]["match_id"] for b in dfi if b["kind"] != "player" for l in b["legs"]}
    taken_pl = {l["pj"]["match_id"] for b in dfi if b["kind"] == "player" for l in b["legs"]}
    cands = [x for x in candidates(now, sp) if x["match_id"] not in (taken_pl if x.get("kind") == "player" else taken)]
    if sp == "foot":
        try:   # buteurs / passeurs titulaires (cotes DraftKings via ESPN, compositions officielles)
            import foot_player_props as FP
            cands += [x for x in FP.scan(now) if x["match_id"] not in taken_pl]
        except Exception as e:
            print(f"  [!] bankroll foot, paris joueurs : {type(e).__name__}: {e}")
    placed = []
    for day in sorted({day_of(x["ko"], sp) for x in cands}):
        mine = [b for b in dfi if b.get("day") == day]
        n_single = sum(1 for b in mine if b["kind"] == "single")
        n_combo = sum(1 for b in mine if b["kind"] == "combine" and b.get("conf") != "gros")
        n_big = sum(1 for b in mine if b["kind"] == "combine" and b.get("conf") == "gros")
        engaged = sum(b["stake"] for b in mine if b["status"] == "open") + sum(b["stake"] for b in placed if b["day"] == day)
        used = set()
        cs = [x for x in cands if day_of(x["ko"], sp) == day and x.get("kind") != "player"]
        ps = [x for x in cands if day_of(x["ko"], sp) == day and x.get("kind") == "player"]
        n_player = sum(1 for b in mine if b["kind"] == "player")

        rank = {"forte": 0, "moyenne": 1, "correcte": 2}
        top = min([rank[c[0]] for x in cs if (c := _conf(x)) and RULES["single_odds"][0] <= x["price"] <= RULES["single_odds"][1]]
                  + [rank[c[0]] for x in ps if (c := _conf(x)) and _player_odds_ok(x)]
                  + [3])

        def room(stake, odds, rk=3):
            # pire cas : toutes les mises en cours perdues -> jamais sous le plancher securise (paliers, 27/11/2026)
            opn = [b for b in state["bets"] if b["status"] == "open"] + placed
            open_all = sum(b["stake"] for b in opn)
            lim = min(stake, RULES["day_max"] * eq - engaged, cash(state) - sum(b["stake"] for b in placed), eq - open_all - fl)
            if lim < RULES["min_stake"] and open_all == 0:   # coince au plancher : une petite mise
                lim = min(stake, STUCK * eq)
            # objectif a portee (Wilson 04/12/2026 : « les mises 5/10/15 %, mais faut le gerer bien mieux ») : le 03/12,
            # a 209,12 EUR pour un objectif de 221,70, il manquait 12,58 EUR et 2 x 20,90 EUR ont ete mises (-42,80, retour
            # au palier). Les gains possibles des paris en cours + de celui-ci ne depassent plus ce qui manque a l'objectif.
            # Quand l'objectif limite la mise, la place revient au pari de la meilleure confiance du jour (pas au premier
            # examine : les simples « correcte » passaient avant les props « moyenne »).
            need = max(ch["target"] - eq - sum(b["stake"] * (b["odds"] - 1) for b in opn), 0.0) / max(odds - 1, 0.01)
            if need < lim and rk > top: return 0.0
            return min(lim, need)

        # 1. simples : la meilleure confiance d'abord, puis l'esperance
        singles = []
        for x in cs:
            lo, hi = RULES["single_odds"]
            c = _conf(x)
            if c and lo <= x["price"] <= hi: singles.append((rank[c[0]], -(x.get("p_fair") or x["p"]), x, c))
        for _, _, x, (conf, frac) in sorted(singles, key=lambda r: (r[0], r[1])):
            if n_single >= RULES["per_day_single"]: break
            if x["match_id"] in used: continue
            if sp == "foot" and _is_total(x): continue    # suivi sans mise (fantome) : voir _is_total
            stake = _round(room(frac * brake * base * odds_factor(x["price"]), x["price"], rank[conf]))
            if stake < RULES["min_stake"]: continue
            placed.append(_bet(state, placed, [_leg(x, "simple", sp)], stake, x["price"], x["p"], x["ev"], "single", conf, day, now, sp))
            used.add(x["match_id"]); n_single += 1; engaged += stake
        for _, _, x, (conf, _f) in singles:   # ecartes : suivis sans mise (« pourquoi celui-la ? », 01/12/2026)
            _shadow(state, placed, x, "simple", "single", conf, day, now, sp)
        # 2. paris joueurs : buteur / passeur titulaire, meme bareme de confiance
        used_pl = set()
        rows = []
        for x in ps:
            c = _conf(x)
            if c and _player_odds_ok(x): rows.append((rank[c[0]], -(x.get("p_fair") or x["p"]), x, c))
        # 09/12/2026 (Wilson : « a toi de jauger ») : buteurs et joueurs decisifs (stars, cote <= plafond) d'abord ;
        # les passeurs seulement s'il reste une place, mise / 2 (suivi des titulaires : passeurs perdants a tout plafond,
        # -29 % a -73 %, cote annoncant ~25 % pour 16 % reels ; decisif sur stars 11/16, buteur <= 2,50 8/13)
        prio = lambda x: 1 if x.get("market") == "ast" else 0
        for _, _, x, (conf, frac) in sorted(rows, key=lambda r: (prio(r[2]), r[0], r[1])):
            if n_player >= RULES["per_day_player"]: break
            if x["match_id"] in used_pl: continue
            tag = PTAG.get(x.get("market"), "prop")
            if tag != "prop":
                half = 0.5 if x.get("market") == "ast" else 1.0
                stake = _round(room(min(frac, RULES["player_max"]) * half * brake * base, x["price"], rank[conf]))
            else:
                stake = _round(room(frac * brake * base * odds_factor(x["price"]), x["price"], rank[conf]))
            if stake < RULES["min_stake"]: continue
            placed.append(_bet(state, placed, [_leg(x, tag, sp)], stake, x["price"], x["p"], x["ev"], "player", conf, day, now, sp))
            used_pl.add(x["match_id"]); n_player += 1; engaged += stake
        for _, _, x, (conf, _f) in rows:
            _shadow(state, placed, x, PTAG.get(x.get("market"), "prop"), "player", conf, day, now, sp)
        # 3. combines (07/12/2026, Wilson : « des combines a 2/3/4 et ca gagne ») : jusqu'a 2 par jour, un a cote 2-3 et un
        # a cote 3-4, faits des jambes les plus probables ou simulation et marche sont d'accord (ACCORD), un match par jambe
        lo, hi = RULES["leg_odds"]
        for k_c, (c_lo, c_hi) in enumerate(COMBO_WINDOWS):
            if n_combo >= RULES["per_day_combo"]: break
            if k_c < n_combo: continue      # fenetre deja jouee plus tot dans la journee
            pool = sorted((x for x in cs + (ps if cf["combo_players"] else []) if x["match_id"] not in used | used_pl
                           and lo <= x["price"] <= hi and (x.get("p_fair") or x["p"]) >= RULES["leg_p"]
                           and x["ev"] >= RULES["leg_ev"]
                           and (x.get("p_sim") is None
                                or LEG_ACCORD[0] <= x["p_sim"] - (x.get("p_fair") or x["p"]) <= LEG_ACCORD[1])),
                          key=lambda x: -x["p"])
            best_per_match = {}
            for x in pool: best_per_match.setdefault(x["match_id"], x)
            pool = list(best_per_match.values())[:10]
            best = None
            for k in (2, 3, 4):
                for legs in combinations(pool, k):
                    d = math.prod(x["price"] for x in legs)
                    if not c_lo <= d <= c_hi: continue
                    p = math.prod(x.get("p_fair") or x["p"] for x in legs)
                    if p * d - 1 < RULES["combo_cost"]: continue   # la marge se multiplie a chaque match ajoute
                    if best is None or (p, p * d) > (best[0], best[0] * best[1]): best = (p, d, legs)
            if best:
                p, d, legs = best
                stake = _round(room(COMBO_STAKES[k_c] * brake * base, d))
                if stake >= RULES["min_stake"]:
                    placed.append(_bet(state, placed, [_leg(x, "combiné", sp) for x in legs], stake, round(d, 3), round(p, 4),
                                       round(p * d - 1, 4), "combine", "combiné", day, now, sp))
                    used |= {x["match_id"] for x in legs}
                    n_combo += 1
        # 4. gros combine (30/11/2026) : les jambes les plus probables, une par match, jusqu'a 10 matchs ; on garde le plus
        # long qui reste dans la cote 5-30 et le cout <= 25 %
        if n_big < RULES["per_day_big"]:
            big = pick_big(x for x in cs + (ps if cf["combo_players"] else []) if x["match_id"] not in used | used_pl)
            if big:
                p, d, legs = big
                frac = min(max(RULES["big_k"] / d, RULES["big_stake"][0]), RULES["big_stake"][1])
                stake = _round(room(frac * brake * base, d))
                if stake >= RULES["min_stake"]:
                    placed.append(_bet(state, placed, [_leg(x, "combiné", sp) for x in legs], stake, round(d, 3), round(p, 4),
                                       round(p * d - 1, 4), "combine", "gros", day, now, sp))
    state["bets"] += placed
    return placed


SHADOW_DAY, SHADOW_KEEP = 12, 90   # ecartes suivis : au plus 12 par jour, gardes 90 jours


def _shadow(state, placed, x, tag, kind, conf, day, now, sp):
    """Pari ecarte (eligible, pas joue) : suivi sans mise pour comparer mes choix aux autres (Wilson, 01/12/2026 :
    « si tu m'as donne 2 paris dont 1 perdant, pourquoi celui-la plutot qu'un autre pick qui est passe »)."""
    key = f'{CFG[sp]["key"]}|{x["match_id"]}|{x["label"]}'
    sh = state.setdefault("shadow", [])
    if any(l["key"] == key for b in state["bets"] + placed + sh for l in b["legs"]): return
    if sum(1 for s in sh if s["day"] == day) >= SHADOW_DAY: return
    b = _bet(state, placed, [_leg(x, tag, sp)], 0.0, x["price"], x["p"], x["ev"], kind, conf, day, now, sp)
    b["id"] = "s" + b["id"]; b["shadow"] = True
    sh.append(b)


def pick_big(cands):
    """(p, cote, jambes) du gros combine ou None : jambes probables (>= 60 %, cote 1,12-1,80, simulation pas contre),
    une par match, ajoutees de la plus probable a la moins probable ; le plus long prefixe valide."""
    lo, hi = RULES["big_leg_odds"]
    pool = sorted((x for x in cands if lo <= x["price"] <= hi and x["p"] >= RULES["big_leg_p"] and x["ev"] >= RULES["leg_ev"]
                   and (x.get("p_sim") is None or LEG_ACCORD[0] <= x["p_sim"] - (x.get("p_fair") or x["p"]) <= LEG_ACCORD[1])),
                  key=lambda x: -x["p"])
    legs, seen, best = [], set(), None
    for x in pool:
        if x["match_id"] in seen: continue
        seen.add(x["match_id"]); legs.append(x)
        if len(legs) > RULES["big_legs"][1]: break
        d, p = math.prod(l["price"] for l in legs), math.prod(l["p"] for l in legs)
        if d > RULES["big_odds"][1] or p * d - 1 < RULES["big_cost"]: break
        if len(legs) >= RULES["big_legs"][0] and d >= RULES["big_odds"][0]: best = (p, d, list(legs))
    return best


def _bet(state, placed, legs, stake, odds, p, ev, kind, conf, day, now, sp="foot"):
    return {"legs": legs, "stake": stake, "odds": round(odds, 3), "p": round(p, 4), "ev": round(ev, 4), "kind": kind,
            "mode": "défi", "conf": conf, "id": f'{day}-{CFG[sp]["prefix"]}{len(state["bets"]) + len(placed) + 1}', "day": day, "night": day,
            "challenge": (state.get("challenges") or [{}])[-1].get("n"), "placed_at": now.isoformat(timespec="minutes"),
            "status": "open", "news": []}


def settle(state, box=None, now=None, sp="foot"):
    """Règle les paris terminés (score ESPN, comme les picks du jour). Renvoie les paris réglés."""
    import picks_du_jour as PJ
    import nba_bankroll as BK
    now = now or datetime.now(timezone.utc)
    done = []
    cut = (now - timedelta(days=SHADOW_KEEP)).isoformat()
    state["shadow"] = [s for s in state.get("shadow") or [] if s["placed_at"] >= cut]
    for b in state["bets"] + state["shadow"]:
        if b["status"] != "open" or b.get("mode") != "défi": continue
        res = []
        for l in b["legs"]:
            if l.get("result") in ("win", "loss", "void"):
                res.append(l["result"]); continue
            if now - _t(l["date"]) < timedelta(hours=2):
                res.append(None); continue
            try:
                if l["pj"].get("kind") == "player" and l["pj"].get("sport") == "nba":
                    # props NBA : feuille de match NBA (30/11/2026 : elles partaient vers le reglement foot, restaient
                    # ouvertes et bloquaient le pire cas au plancher -> plus aucun pari NBA depuis le 28/11)
                    if box is None: r = None
                    else:
                        res_ = dict(l["pj"]["res"])
                        r = BK.leg_result(res_, box)
                        if res_.get("actual") is not None: l["actual"] = res_["actual"]
                elif l["pj"].get("kind") == "player":
                    import foot_player_props as FP
                    r = FP.settle(l["pj"]["res"])
                else:
                    r = PJ.settle_pick(l["pj"], box)
            except Exception as e:
                print(f"  [!] bankroll {CFG[sp]['label']}, reglement {l['stat']} : {type(e).__name__}: {e}")
                r = None
            res.append({"push": "void"}.get(r, r))
        if BK.settle_bet(b, res) and not b.get("shadow"): done.append(b)
    challenge(state, now, sp)
    return done


# ── Telegram (canal « Bankroll IA ») ─────────────────────────────────────────

def _fr(x, d=2):
    return f"{x:.{d}f}".replace(".", ",")


def _head(state):
    ch = (state.get("challenges") or [{}])[-1]
    eq = equity(state)
    if not ch: return f"Capital {_fr(eq)} €"
    left = min(DAYS, max(0, math.ceil((_t(ch["end_at"]) - datetime.now(timezone.utc)).total_seconds() / 86400 - 0.01)))
    return (f'Défi x2 n°{ch["n"]} : <b>{_fr(eq)} €</b> / objectif {_fr(ch["target"])} € '
            f'({_fr(100 * (eq - ch["start_eq"]) / max(ch["target"] - ch["start_eq"], 0.01), 0)} % du chemin) · J-{left} · '
            f'plancher sécurisé {_fr(floor(ch, eq))} €')


def telegram_placed(placed, state, sp="foot"):
    eq = equity(state)
    c = CFG[sp]
    out = [f'{c["ico"]} <b>Bankroll IA {c["label"]} · défi x2 : paris à prendre</b>']
    for b in placed:
        when = _t(b["legs"][0]["date"]).astimezone(TZ).strftime("%d/%m %H:%M")
        if b["kind"] == "player":
            l = b["legs"][0]
            out.append(f'\n{ {"buteur": "⚽", "passeur": "🅰️", "décisif": "⭐"}.get(l["tag"], "🏀") } <b>{l["stat"]}</b> · {l["name"]} ({when})'
                       + (", titulaire" if l["tag"] in ("buteur", "passeur", "décisif") else ""))
            if l["tag"] == "décisif":   # pas de cote publiee (08/12/2026) : le dire, pour Winamax
                out.append("But ou passe décisive · cote non publiée, calculée depuis les cotes buteur et passeur DraftKings")
            out.append(f'Cote {l["opp"]} <b>{_fr(b["odds"])}</b> (FR estimée {_fr(l["price_fr"])}) · ma estimation {round(100 * b["p"])} % '
                       f'(modèle {round(100 * l["p_sim"])} %) · confiance {b["conf"]} · '
                       + (f'espérance +{round(100 * b["ev"])} %' if b["ev"] >= 0 else f'coût ≈ {round(-100 * b["ev"])} %')
                       + (" · modèle passeur pas encore vérifié" if l["tag"] == "passeur" else ""))
        elif b["kind"] == "combine":
            out.append(f'\n🔗 <b>{"Gros combiné · " + str(len(b["legs"])) + " matchs" if b.get("conf") == "gros" else "Combiné"}</b> · cote <b>{_fr(b["odds"])}</b> · gagné {round(100 * b["p"])} %')
            out += [f'• {l["name"]} ({_t(l["date"]).astimezone(TZ).strftime("%d/%m %H:%M")}) : <b>{l["stat"]}</b> @ {_fr(l["dec"])}'
                    for l in b["legs"]]
        else:
            l = b["legs"][0]
            out.append(f'\n🎯 <b>{l["name"]}</b> ({l["team"]}, {when}) : <b>{l["stat"]}</b>')
            out.append(f'Cote {l["opp"]} <b>{_fr(b["odds"])}</b> (FR estimée {_fr(l["price_fr"])}) · gagné {round(100 * b["p"])} % · '
                       f'confiance {b["conf"]} · ' + (f'espérance +{round(100 * b["ev"])} %' if b["ev"] >= 0 else f'coût ≈ {round(-100 * b["ev"])} %'))
        out.append(f'Mise <b>{_fr(b["stake"])} €</b> ({_fr(100 * b["stake"] / eq, 0 if b["stake"] >= 0.01 * eq else 1)} % de la bankroll)')
    risk = sum(b["stake"] for b in state["bets"] if b["status"] == "open")
    out.append(f'\nPire cas si tout ce qui est en cours perd : <b>{_fr(eq - risk)} €</b> (plancher {_fr(floor(state["challenges"][-1], eq))} €)')
    out.append(f'{_head(state)} · <a href="{SITE}">détails sur le site</a>')
    return "\n".join(out)


def telegram_settled(bets, state, sp="foot"):
    lab = {"won": "✅", "lost": "❌", "void": "↩️"}
    out = [f'{CFG[sp]["ico"]} <b>Bankroll IA {CFG[sp]["label"]} : paris réglés</b>']
    for b in bets:
        legs = " + ".join(f'{l["name"]} : {l["stat"]}' for l in b["legs"])
        out.append(f'{lab.get(b["status"], "")} {legs} : {"+" if b["pnl"] > 0 else ""}{_fr(b["pnl"])} €')
    ch = (state.get("challenges") or [{}])[-1]
    if ch.get("won_at") and ch.get("status") == "en cours":
        out.append("\n🏆 <b>Objectif x2 atteint !</b> Plus aucun pari jusqu’à la fin du défi.")
    out.append(f'\n{_head(state)}')
    return "\n".join(out)
