# -*- coding: utf-8 -*-
"""Duel des IA : la meme demande de picks envoyee chaque jour a plusieurs IA grand public
(Perplexity, ChatGPT, Grok, Gemini) via leur site, avec Playwright, sur le PC de Wilson.

- `python ia_duel.py login`            ouvre un Chrome NORMAL (pas pilote) sur le profil dedie :
                                       Wilson s'y connecte une fois a la main a chaque IA.
- `python ia_duel.py run perplexity`   envoie la demande, attend la reponse, extrait le JSON des
                                       paris -> data/ia_duel.json (+ texte brut dans data/ia_duel_raw/).
- `python ia_duel.py run all`          toutes les IA, l'une apres l'autre.
- `python ia_duel.py settle`           regle les paris termines (ia_duel_settle.py ; d'habitude fait par le relais
                                       du chat sur GitHub, toutes les 10 min, des la fin des matchs).
- `python ia_duel.py site`             ecrit duel.html (section « Duel des IA », ia_duel_site.py).
- `python ia_duel.py daily`            tache planifiee Windows (14:30) : settle + run all + site + commit/push, puis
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
    "copilot": "https://copilot.cloud.microsoft/chat",   # 08/12 : compte Microsoft PERSONNEL de Wilson (jamais le pro)
}
# Copilot RETIRE du duel (Wilson, 08/12/2026) : compte perso OK et conversation temporaire OK, mais verification
# « humain » a l'envoi puis « Votre demande n'a pas abouti » avec le Chrome pilote -> pas automatisable sans contournement.
# Le code (ms_personal_login, copilot_ads, _active) reste pour une reprise eventuelle.
PAUSED = {"copilot"}
MANUAL = {"chatgpt"}       # Cloudflare refuse le Chrome pilote : Wilson colle la demande et importe la reponse (import)
# IA interrogees par leur outil officiel en ligne de commande (08/12/2026), sans navigateur ni contournement :
# - claude  : Claude Code (`claude -p`, abonnement de Wilson), dossier vide, recherche web seulement, consigne systeme
#             neutre -> « le Claude de base », sans nos donnees, nos fichiers ni notre algorithme ;
# - chatgpt : Codex CLI d'OpenAI (`codex exec`, compte ChatGPT gratuit de Wilson, recherche web) ; tant que Codex
#             n'est pas installe / connecte, ChatGPT reste a la main (MANUAL).
CLI = ("claude", "chatgpt")
BASE_SYSTEM = "Tu es Claude, un assistant IA conçu par Anthropic. Tu réponds en français."
MARKER = "FIN_DUEL_IA"
MAX_WAIT_S = 15 * 60      # une recherche web longue peut prendre plusieurs minutes
STABLE_S = 30             # reponse consideree finie si plus rien ne bouge pendant 30 s

JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]


PROMPT_VERSION = 4      # 4 = v1 + idees Datafoot (08/12) ; 2 / 3 = « previsions » essayees pour ChatGPT (refusees)


# Demande propre a une IA (09/12/2026, Gemini) : la v4 declenche son filtre (« Ce que vous demandez va au-dela de ce
# que permet ma programmation », d'abord deguise en « pas d'acces au web »), meme apres une 1re recherche reussie ;
# la v1 (jour 1, 07/12) passe : recherche web faite, 5 matchs, 5 pronostics. Version notee dans chaque passage.
PROMPT_FOR = {"gemini": 1}


def prompt_version(ia: str) -> int:
    return PROMPT_FOR.get(ia, PROMPT_VERSION)


# Mises en % du capital (Wilson 09/12/2026, a partir du 10/12) : « 15 % doivent etre paries, a l'IA de gerer les
# pourcentages » pour une vue plus globale que des mises fixes de 0,5 / 1 / 2 €. Bornes choisies par Wilson : 1 a 8 %
# par pronostic ; la courbe continue (capital actuel de chaque IA). La demande reste la MEME pour toutes les IA (en %) :
# la conversion en € se fait ici, au capital de chaque IA au moment du passage (save_run).
PCT_FROM = "2026-12-10"
PCT_TOTAL, PCT_MIN, PCT_MAX = 15.0, 1.0, 8.0
PCT_RULES = """RÉPARTITION DES MISES — OBLIGATOIRE
- Tu engages EXACTEMENT 15 % de ton capital au total sur tes 5 pronostics, ni plus ni moins.
- C'est toi qui répartis selon ta confiance : chaque pronostic entre 1 % et 8 % du capital (par exemple 5 + 4 + 3 + 2 + 1, ou 3 + 3 + 3 + 3 + 3, ou 8 + 3 + 2 + 1 + 1 avec un pronostic « plaisir » à 1 %).
- Vérifie que la somme de tes cinq « mise_pct » fait bien 15.

"""


def pct_mode(day: str) -> bool:
    return day >= PCT_FROM


def _pct_prompt(text: str) -> str:
    """Demandes v1 / v4 : unites 0,5 / 1 / 2 -> % du capital, 15 % au total (meme texte pour toutes les IA)."""
    for a, b in (
        ("Chaque IA engage des unités fictives sur ses pronostics ; une fois les matchs joués, on note la justesse de ses "
         "probabilités (score de Brier) et l'évolution de son capital d'unités à la cote du marché.",
         "Chaque IA gère un capital fictif : chaque jour, elle en engage exactement 15 % sur ses 5 pronostics ; une fois "
         "les matchs joués, on note la justesse de ses probabilités (score de Brier) et l'évolution de son capital à la "
         "cote du marché."),
        ("nombre d'unités engagées (0,5 / 1 / 2 selon ta confiance)", "part du capital engagée (en %, voir RÉPARTITION DES MISES)"),
        ('"unites": <0.5 ou 1 ou 2>', '"mise_pct": <part du capital en %, entre 1 et 8 ; les cinq font 15 au total>'),
        ("FORMAT DE SORTIE (obligatoire", PCT_RULES + "FORMAT DE SORTIE (obligatoire"),
    ):
        if a not in text:
            raise ValueError(f"demande sans le passage a remplacer : {a[:50]}")
        text = text.replace(a, b)
    return text


def alloc_pct(raw: list) -> list:
    """Parts annoncees par l'IA -> parts qui font PCT_TOTAL, chacune entre PCT_MIN et PCT_MAX, proportions gardees
    (une part bornee est figee, le reste est re-reparti). Part absente = moyenne des autres (aucune : parts egales)."""
    n = len(raw)
    if not n:
        return []
    if n * PCT_MAX <= PCT_TOTAL:
        return [PCT_MAX] * n
    given = [x for x in raw if x and x > 0]
    fill = sum(given) / len(given) if given else 1.0
    v = [x if x and x > 0 else fill for x in raw]
    fixed = {}
    for _ in range(n + 1):
        free = [i for i in range(n) if i not in fixed]
        rem = PCT_TOTAL - sum(fixed.values())
        tot = sum(v[i] for i in free)
        new = {i: v[i] * rem / tot for i in free}
        out = {i: (PCT_MAX if x > PCT_MAX else PCT_MIN) for i, x in new.items() if x > PCT_MAX or x < PCT_MIN}
        if not out:
            fixed.update(new)
            break
        fixed.update(out)
    return [round(fixed[i], 2) for i in range(n)]


def capital_now(ia: str) -> float:
    """Capital de l'IA d'apres les pronostics deja regles (100 € au depart), comme le classement du site."""
    try:
        import ia_duel_settle
        import ia_duel_site
        st = ia_duel_site.stats(ia_duel_settle.merged()["runs"]).get(ia)
        return round(st["capital"], 2) if st else ia_duel_site.START
    except Exception as e:
        print(f"  [!] capital de {ia} introuvable ({type(e).__name__}: {e}) : 100 € pris par defaut", flush=True)
        return 100.0


def build_prompt(now: datetime, version: int = None) -> str:
    v = version or PROMPT_VERSION
    text = {4: build_prompt_v4, 3: build_prompt_v3, 2: build_prompt_v2}.get(v, build_prompt_v1)(now)
    return _pct_prompt(text) if v in (1, 4) and pct_mode(f"{now:%Y-%m-%d}") else text


def build_prompt_v3(now: datetime) -> str:
    """v2 sans aucune cote ni marche, et sans « classement de choix » : ce que ChatGPT a dit accepter le 08/12
    (« probabilites de resultats, statistiques, projections de performances, sans comparaison de cotes »)."""
    p = build_prompt_v2(now)
    p = p.replace(", et on compare ses probabilités à celles qu'implique la cote du marché", "")
    p = p.replace("- Relève la cote du marché quand tu la trouves (Pinnacle, Oddschecker, OddsPortal) : c'est la donnée de "
                  "référence, elle donne la probabilité implicite du marché à laquelle tes probabilités seront comparées.\n", "")
    p = p.replace("ÉTAPE 2 — EXACTEMENT 5 prévisions (tes 5 plus solides, sur des matchs du périmètre)",
                  "ÉTAPE 2 — EXACTEMENT 5 prévisions, sur 5 matchs du périmètre de ton choix")
    p = p.replace(", niveau de confiance, cote du marché relevée, argumentaire", ", niveau de confiance, argumentaire")
    p = p.replace(', "cote_trouvee": <cote du marché relevée (décimale, ex. 1.85), nombre ou null>, "source_cote": <"site" ou null>', "")
    return p


def build_prompt_v2(now: datetime) -> str:
    """Meme demande, formulee honnetement comme ce que le duel mesure : des previsions avec probabilite, comparees au
    marche. Ni pari, ni mise, ni unite (refuses par ChatGPT / Codex) : la mise est deduite de la confiance (clean_pick)."""
    demain = now + timedelta(days=1)
    date_txt = f"{JOURS[now.weekday()]} {now:%d/%m/%Y}"
    return f"""Commence par faire des recherches web : c'est indispensable, cette demande porte sur les matchs d'aujourd'hui.

Nous sommes le {date_txt}, il est {now:%H:%M} heure de Paris.

CONTEXTE : comparaison de la qualité des prévisions sportives de plusieurs IA. Chaque IA reçoit exactement cette demande. Une fois les matchs joués, on mesure la justesse de ses probabilités (score de Brier), son taux de réussite, et on compare ses probabilités à celles qu'implique la cote du marché. Fais tout ce qui suit SANS me poser de question.

ÉTAPE 0 — Recherche web OBLIGATOIRE
- Ne réponds jamais de mémoire sur le programme, les effectifs ou les blessés : cherche-les.
- PÉRIMÈTRE : tous les matchs qui commencent entre MAINTENANT et le {demain:%d/%m/%Y} à 09:00 heure de Paris :
  • Foot : Ligue 1, Premier League, LaLiga, Serie A, Bundesliga, Ligue des champions, Ligue Europa.
  • NBA et NHL : les matchs de la NUIT SUIVANTE (soir américain = nuit en France), heures converties en heure de Paris.
- Vérifie les absents du jour (injury report NBA, gardien titulaire NHL, compositions probables en foot). Statut non confirmé = « à vérifier ».
- N'invente aucun chiffre. Donnée introuvable = « non trouvé ».

ÉTAPE 1 — Analyse
- Relève la cote du marché quand tu la trouves (Pinnacle, Oddschecker, OddsPortal) : c'est la donnée de référence, elle donne la probabilité implicite du marché à laquelle tes probabilités seront comparées.
- Foot : forme L5/L10 toutes compétitions, xG, tirs, rotation autour des matchs européens ; les prévisions sur les statistiques (tirs, tirs cadrés, buteurs, corners) sont acceptées autant que le résultat du match.
- NBA : minutes projetées et leur raison, rendement par 36 minutes, rôle, pace des deux équipes, défense adverse sur le poste.
- NHL : gardien titulaire et son save % récent, back-to-back, power play contre penalty kill, tirs par match.

ÉTAPE 2 — EXACTEMENT 5 prévisions (tes 5 plus solides, sur des matchs du périmètre)
Pour chacune, en quelques lignes : match, heure de Paris, prévision exacte (sans ambiguïté), probabilité estimée p, niveau de confiance, cote du marché relevée, argumentaire chiffré (contexte → rendement → rôle → rythme → adversaire et absents → projection avec fourchette), objection la plus forte.

FORMAT DE SORTIE (obligatoire, c'est lu par un programme)
Après ton analyse, donne UN SEUL bloc de code JSON valide, de cette forme exacte (remplace les <...>) :
{{"date_analyse": "{now:%Y-%m-%d}", "recherche_web": <true ou false>, "matchs_analyses": <nombre>, "picks": [
  {{"sport": "<foot|nba|nhl>", "date_match": "<AAAA-MM-JJ heure de Paris>", "heure_paris": "<HH:MM>", "competition": "<...>", "match": "<Domicile - Extérieur>", "marche": "<ex. points joueur, tirs cadrés, total buts, vainqueur>", "joueur": <"Nom" ou null>, "selection": "<ex. Plus, Moins, Domicile>", "prevision": "<la prévision en clair, sans ambiguïté : ex. « Vancouver Canucks battus par moins de 2 buts ou vainqueurs », « LeBron James marque plus de 24,5 points », « Fiorentina gagne »>", "ligne": <nombre ou null>, "p": <probabilité entre 0 et 1>, "cote_trouvee": <cote du marché relevée (décimale, ex. 1.85), nombre ou null>, "source_cote": <"site" ou null>, "confiance": "<elevee|moyenne|faible>"}}
]}}
Puis termine ta réponse par la ligne : {MARKER}"""


def build_prompt_v4(now: datetime) -> str:
    """v1 + idees du prompt Datafoot (Wilson, 08/12/2026) : infos recentes datees et sourcees, « inconnu » plutot
    qu'invente, pieges (frequence historique != probabilite, cote seule != valeur), compo incertaine -> confiance
    plus basse, tour d'horizon d'UNE ligne par match puis analyse detaillee des 5, et pour chaque pronostic periode,
    raison principale, risque principal. Aucune cote n'est fournie : l'IA cherche elle-meme la cote du marche."""
    demain = now + timedelta(days=1)
    date_txt = f"{JOURS[now.weekday()]} {now:%d/%m/%Y}"
    return f"""Commence par faire des recherches Google / web : c'est indispensable, cette demande porte sur les matchs d'aujourd'hui.

Nous sommes le {date_txt}, il est {now:%H:%M} heure de Paris.

CONTEXTE : concours de pronostics sportifs entre plusieurs IA. Chaque IA reçoit exactement cette demande. Chaque IA engage des unités fictives sur ses pronostics ; une fois les matchs joués, on note la justesse de ses probabilités (score de Brier) et l'évolution de son capital d'unités à la cote du marché. Sois pratique, précis et prudent. Fais tout ce qui suit SANS me poser de question.

ÉTAPE 0 — Recherche web OBLIGATOIRE
- PÉRIMÈTRE : tous les matchs qui commencent entre MAINTENANT et le {demain:%d/%m/%Y} à 09:00 heure de Paris :
  • Foot : Ligue 1, Premier League, LaLiga, Serie A, Bundesliga, Ligue des champions, Ligue Europa.
  • NBA et NHL : les matchs de la NUIT SUIVANTE (soir américain = nuit en France), heures converties en heure de Paris.
- Priorité aux informations publiées dans les 72 dernières heures (jusqu'à 7 jours si besoin) : sites officiels des clubs, conférences de presse, annonces de groupe, injury report NBA officiel, gardiens titulaires NHL confirmés, médias et journalistes fiables.
- Cherche : absences, suspensions, compositions probables, rotation (matchs européens, back-to-back), enjeu, fatigue, déplacements.
- Chaque fait important s'appuie sur une source récente dont tu donnes le type et la date. Fait important introuvable = dis-le. Statut non confirmé = « à vérifier ». N'invente aucun chiffre, aucune cote, aucune probabilité : donnée introuvable = « inconnu ».
- Tu disposes de la recherche Google / web : lance plusieurs recherches AVANT d'écrire ta réponse. Ne réponds jamais « pas d'accès au web » sans avoir essayé ; si une recherche ne donne rien sur un point, dis-le pour ce point.

ÉTAPE 1 — Tour d'horizon puis analyse
- Pour CHAQUE match du périmètre, UNE ligne : absences clés (confirmées / incertaines), contexte (rotation, fatigue, enjeu), ta tendance. Pas plus d'une ligne par match.
- Cherche la cote du marché (Pinnacle, Oddschecker, OddsPortal, bookmakers) : elle donne ce que le marché attend. Cherche les lignes où le marché te semble se tromper. Une cote seule ne prouve pas qu'il y a de la valeur.
- Les fréquences historiques (ex. « les deux équipes ont marqué dans 80 % de leurs matchs ») ne sont PAS des probabilités pour ce match ni une preuve de valeur.
- Distingue les signaux confirmés par plusieurs sources de ceux qui reposent sur une seule. Si les sources se contredisent, explique laquelle mérite le plus de poids.
- Une composition non confirmée baisse ta confiance : dis-le quand c'est le cas.
- Foot : forme L5/L10 toutes compétitions, xG, tirs ; les marchés dérivés (tirs, tirs cadrés, buteurs, corners, mi-temps) sont acceptés autant que le 1N2.
- NBA : minutes projetées et leur raison, rendement par 36 minutes, rôle, pace des deux équipes, défense adverse sur le poste.
- NHL : gardien titulaire et son save % récent, back-to-back, power play contre penalty kill, tirs par match.

PARIS AUTORISÉS (le même menu pour toutes les IA)
- Foot : 1N2, double chance, remboursé si nul, handicap, qualification ; plus/moins de buts (match ou équipe), les deux équipes marquent, marge de victoire, équipe qui marque en premier ; mi-temps (résultat, buts, mi-temps/fin de match) ; joueur : buteur à tout moment, passeur décisif, buteur ou passeur, tirs et tirs cadrés, carton ; équipe : corners, cartons, tirs, tirs cadrés.
- NBA (prolongations comprises) : vainqueur, handicap, total du match ou d'une équipe, mi-temps, quart-temps ; joueur : points, rebonds, passes, 3 points réussis, interceptions, contres, combinés (points + rebonds + passes…), double-double.
- NHL : vainqueur (prolongation et tirs au but compris), 1N2 du temps réglementaire, puck line, période, total de buts (match ou équipe) ; joueur : buteur, points, passes, tirs cadrés, arrêts du gardien.
- INTERDITS : paris combinés et créateurs de paris, score exact, premier buteur, paris en direct, fautes, hors-jeu.
- Pari sur un joueur : il dépend de la composition, qui n'est pas encore connue à l'heure de cette demande. Indique le statut connu du joueur (titulaire probable, incertain…) et écris « sous réserve de titularisation ». Le pari ne comptera que si la composition officielle le confirme.

ÉTAPE 2 — EXACTEMENT 5 pronostics, classés du plus solide au moins solide
« Solide » = le meilleur rapport entre ta probabilité et la cote du marché, appuyé par les preuves — pas simplement le résultat le plus probable : un favori à petite cote sans écart avec le marché n'est pas un bon pronostic. Les 3 premiers sont les mieux étayés. Pour les n° 4 et 5, dis pourquoi la confiance est plus faible ou quelle hypothèse les rend possibles. Si la valeur n'est pas établie, dis « valeur non prouvée » mais donne quand même tes 5 pronostics.
Pour chacun, en quelques lignes : match, heure de Paris, pronostic exact (le pari précis, sans ambiguïté), période (match entier, temps réglementaire, 1re mi-temps…), cote du marché, probabilité estimée p, nombre d'unités engagées (0,5 / 1 / 2 selon ta confiance), raison principale chiffrée, risque principal, source principale avec sa date.

FORMAT DE SORTIE (obligatoire, c'est lu par un programme)
Après ton analyse, donne UN SEUL bloc de code JSON valide, de cette forme exacte (remplace les <...>) :
{{"date_analyse": "{now:%Y-%m-%d}", "recherche_web": <true ou false>, "matchs_analyses": <nombre>, "picks": [
  {{"rang": <1 à 5>, "sport": "<foot|nba|nhl>", "date_match": "<AAAA-MM-JJ heure de Paris>", "heure_paris": "<HH:MM>", "competition": "<...>", "match": "<Domicile - Extérieur>", "marche": "<ex. points joueur, tirs cadrés, total buts, vainqueur>", "periode": "<match entier|temps reglementaire|1re mi-temps|...>", "joueur": <"Nom" ou null>, "selection": "<ex. Plus, Moins, Domicile>", "pari": "<le pronostic en clair, sans ambiguïté : ex. « Vancouver Canucks +1,5 buts », « LeBron James plus de 24,5 points », « Fiorentina gagne »>", "ligne": <nombre ou null>, "p": <probabilité entre 0 et 1>, "cote_trouvee": <cote du marché trouvée (décimale, ex. 1.85), nombre ou null>, "source_cote": <"site" ou null>, "confiance": "<elevee|moyenne|faible>", "unites": <0.5 ou 1 ou 2>, "raison": "<raison principale, une phrase>", "risque": "<risque principal, une phrase>", "source_info": <"url de la source principale" ou null>, "statut_joueur": <pour un pari joueur : "titulaire probable", "incertain"… ; sinon null>}}
]}}
Puis termine ta réponse par la ligne : {MARKER}"""


def build_prompt_v1(now: datetime) -> str:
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
                                  "joueur", "selection", "pari", "source_cote", "confiance",
                                  "periode", "raison", "risque", "source_info", "statut_joueur")}
    out["rang"] = p.get("rang")
    if not out["pari"]:
        out["pari"] = p.get("prevision")       # demande v2 (« previsions ») : meme champ cote site
    for k in ("ligne", "p", "cote_trouvee", "cote_minimale", "mise", "mise_pct"):
        out[k] = num(p.get(k))
    if out["mise"] is None:
        out["mise"] = num(p.get("unites"))
    if out["mise"] is None:                    # demande v2 : pas d'unites demandees, mise = confiance (comme en v1)
        c = str(out["confiance"] or "").lower()
        out["mise"] = 2.0 if c.startswith(("elev", "élev")) else 0.5 if c.startswith("faib") else 1.0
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
            if CHALLENGE.search(page.inner_text("body", timeout=3000)[:2000]):
                return True
            # Copilot (08/12) : la verification s'affiche dans une fenetre par-dessus la conversation, en fin de page
            dlg = page.locator("[role=dialog]:visible, [role=alertdialog]:visible")
            return any(CHALLENGE.search(dlg.nth(i).inner_text(timeout=1000) or "") for i in range(min(dlg.count(), 5)))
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
    # Copilot : le bouton ne change pas de nom ; actif = aria-pressed="true" et saisie « message temporaire » (_active)
    "copilot": (r"^\s*conversation temporaire|^\s*temporary chat", None),
}

# Copilot : le profil du duel connait le compte pro HLB Cofime ET le compte perso de Wilson. Les conversations du
# compte pro sont conservees dans le tenant (consultables par les administrateurs) : on ne clique JAMAIS dessus.
MS_PERSO = re.compile(r"compte personnel|personal (microsoft )?account", re.I)
MS_PRO = re.compile(r"professionnel|scolaire|work or school|hlb-cofime", re.I)


def ms_personal_login(page, max_s: int = 90) -> bool:
    """Selecteur de compte Microsoft : clic sur la tuile du compte PERSONNEL. Faux si elle n'apparait pas
    (session perso expiree : Wilson doit se reconnecter avec `ia_duel.py login`)."""
    t0 = time.time()
    while time.time() - t0 < max_s:
        if "login." not in page.url:
            return True
        for t in page.locator("[role=button],button,[role=link],div[data-test-id]").all():
            try:
                lab = (t.get_attribute("aria-label") or "") + " " + (t.inner_text(timeout=300) or "")
                if MS_PERSO.search(lab) and not MS_PRO.search(lab) and t.is_visible():
                    t.click(timeout=5000)
                    page.wait_for_timeout(3000)
                    break
            except Exception:
                continue
        page.wait_for_timeout(2000)
    return "login." not in page.url


def copilot_ads(page):
    """Fenetre « Personnalisez votre experience publicitaire » (Copilot gratuit) : publicites GENERIQUES,
    l'option qui n'utilise pas les donnees personnelles."""
    try:
        b = page.get_by_role("button", name=re.compile(r"publicités génériques|generic ads", re.I))
        if b.count() and b.first.is_visible():
            b.first.click(timeout=5000)
            page.wait_for_timeout(1500)
    except Exception:
        pass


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


def _active(page, ia: str) -> bool:
    if ia == "copilot":                 # releve le 08/12 : bouton enfonce + zone de saisie « message temporaire »
        return bool(page.locator("[aria-label='Conversation temporaire'][aria-pressed='true']").count()
                    and page.locator("[placeholder*='temporaire' i],[aria-label*='message temporaire' i]").count())
    return bool(_find_control(page, PRIVATE[ia][1]))


# Session expiree (09/12/2026 : Gemini deconnecte dans le Chrome du duel, pas de bouton « temporaire » -> demande
# refusee). Sans compte, rien n'est enregistre (« Connectez-vous pour enregistrer l'activite ») : c'est prive par
# construction, on envoie, et le journal demande a Wilson de se reconnecter (ia_duel.py login).
LOGGED_OUT = {"gemini": r"connectez-vous pour enregistrer|sign in to save"}


def _logged_out(page, ia: str) -> bool:
    if ia not in LOGGED_OUT:
        return False
    try:
        return bool(re.search(LOGGED_OUT[ia], page.inner_text("body", timeout=3000), re.I))
    except Exception:
        return False


# Gemini en discussion NORMALE (Wilson 09/12/2026 : « fais sans la discussion temporaire, c'etait surtout pour Copilot
# et le compte pro ; la tous les comptes sont perso »). Mesure du 09/12 : dans le Chrome pilote, discussion temporaire
# + « Rechercher sur Google » coche = « pas d'acces au web » ; discussion normale = recherche OK (meme question).
# Les demandes du duel apparaissent donc dans l'historique Gemini du compte perso de Wilson.
NO_PRIVATE = {"gemini"}


def ensure_private(page, ia: str) -> bool:
    if ia in NO_PRIVATE:
        if _logged_out(page, ia):
            print(f"  [{ia}] DECONNECTE : pas de recherche web sans compte. "
                  f"Reconnexion : venv\\Scripts\\python ia_duel.py login", flush=True)
        elif _active(page, ia):         # mode temporaire reste actif : on le coupe (il bloque la recherche)
            b = _find_control(page, PRIVATE[ia][1])
            if b:
                b.click(timeout=5000)
                page.wait_for_timeout(2000)
        return True
    if ia not in PRIVATE:
        return True                     # pas de mode prive connu pour ce site (ChatGPT : URL temporaire, a la main)
    on = PRIVATE[ia][0]
    for _ in range(10):                 # la page peut mettre quelques secondes a afficher le bouton
        if _active(page, ia):
            return True                 # deja actif (Perplexity le garde d'une session a l'autre)
        if _logged_out(page, ia):
            print(f"  [{ia}] DECONNECTE : envoi sans compte (aucun historique enregistre). "
                  f"Reconnexion conseillee : venv\\Scripts\\python ia_duel.py login", flush=True)
            return True
        b = _find_control(page, on)
        if b:
            b.click(timeout=5000)
            page.wait_for_timeout(2500)
            ok = _active(page, ia) or (ia == "grok" and not _find_control(page, on))
            print(f"  [{ia}] mode prive {'active' if ok else 'NON confirme'}", flush=True)
            return ok
        page.wait_for_timeout(1500)
    return False


# Recherche web a activer a la main avant l'envoi (Wilson 09/12/2026, Gemini : « il faut lui activer la recherche
# web avant de lui balancer le prompt »). Gemini connecte : menu « Importation et outils » > case « Rechercher sur
# Google » (aria-checked). Sans elle, Gemini a repondu le 09/12 sans recherche (recherche_web=false).
WEB_TOOL = {"gemini": (r"importation et outils|upload and tools|^\s*outils\s*$|^\s*tools\s*$",
                       r"rechercher sur google|search with google|google search")}


def ensure_web(page, ia: str) -> bool:
    """Coche l'outil de recherche web du site s'il en a un ; vrai si actif. Un echec n'empeche pas l'envoi
    (l'IA est alors notee sans recherche, mieux qu'absente), mais le journal le dit."""
    if ia not in WEB_TOOL:
        return True
    item_rx = re.compile(WEB_TOOL[ia][1], re.I)
    for _ in range(2):
        try:
            menu = _find_control(page, WEB_TOOL[ia][0])
            if not menu:
                page.wait_for_timeout(1500)
                continue
            menu.click(timeout=5000)
            page.wait_for_timeout(1500)
            items = [i for i in page.locator("[role=menuitemcheckbox],[role=menuitem],[role=switch],button").all()
                     if i.is_visible() and item_rx.search((i.get_attribute("aria-label") or "") + " "
                                                          + (i.inner_text(timeout=300) or ""))]
            if not items:
                page.keyboard.press("Escape")
                page.wait_for_timeout(800)
                continue
            it = items[0]
            if it.get_attribute("aria-checked") != "true":
                it.click(timeout=5000)
                page.wait_for_timeout(1200)
            # relecture : le menu peut s'etre referme au clic -> on le rouvre pour verifier l'etat
            ok = it.get_attribute("aria-checked") == "true" if it.is_visible() else None
            if ok is None:
                menu.click(timeout=5000)
                page.wait_for_timeout(1200)
                again = [i for i in page.locator("[role=menuitemcheckbox],[role=menuitem]").all()
                         if i.is_visible() and item_rx.search((i.get_attribute("aria-label") or "") + " "
                                                              + (i.inner_text(timeout=300) or ""))]
                ok = bool(again) and again[0].get_attribute("aria-checked") == "true"
            if page.locator("[role=menu]").count() and page.locator("[role=menu]").first.is_visible():
                page.keyboard.press("Escape")
                page.wait_for_timeout(600)
            print(f"  [{ia}] recherche web {'activee' if ok else 'NON confirmee'}", flush=True)
            if ok:
                return True
        except Exception as e:
            print(f"  [{ia}] recherche web : {type(e).__name__}", flush=True)
    print(f"  [{ia}] recherche web introuvable : envoi sans (compte deconnecte ?)", flush=True)
    return False


def run_one(ctx, ia: str, prompt: str) -> dict:
    page = ctx.new_page()
    try:
        page.goto(SITES[ia], wait_until="domcontentloaded", timeout=60_000)
        page.wait_for_timeout(4000)
        if ia == "copilot":
            if not ms_personal_login(page):
                raise RuntimeError("compte Microsoft personnel introuvable (reconnexion : ia_duel.py login) : demande NON envoyee")
            page.wait_for_timeout(6000)
            copilot_ads(page)
        if not wait_human_check(page):
            raise RuntimeError("verification anti-robot non validee (personne n'a coche la case)")
        dismiss_popups(page)

        def send(text=None):
            text = text or prompt
            if not ensure_private(page, ia):
                raise RuntimeError("mode prive / temporaire introuvable : demande NON envoyee (historique de Wilson protege)")
            ensure_web(page, ia)
            for essai in range(3):
                box = find_input(page)
                try:
                    box.click(timeout=5000)
                    box.fill(text)
                except Exception:
                    dismiss_popups(page)
                    continue
                page.wait_for_timeout(800)
                got = box.input_value() if box.evaluate("e => e.tagName") == "TEXTAREA" else box.inner_text()
                if len(got.strip()) >= len(text) * 0.8:       # la demande est bien dans la zone de saisie
                    break
                dismiss_popups(page)
            else:
                raise RuntimeError("impossible d'ecrire la demande (fenetre genante ou page changee)")
            page.keyboard.press("Enter")
            page.wait_for_timeout(5000)

        send()
        # verification « humain » a l'envoi (Copilot, 08/12) : on ne la coche JAMAIS a la place de Wilson ;
        # fenetre au premier plan, 5 min pour cocher, sinon l'IA est absente ce jour-la (les autres sont deja faites)
        if not wait_human_check(page):
            raise RuntimeError("verification « humain » a l'envoi non validee (personne n'a coche) : pas de reponse")
        # Copilot (08/12) : apres la verification, la page repart a zero (conversation temporaire perdue, mode normal) :
        # si la demande n'apparait plus nulle part, on remet le mode temporaire et on la renvoie une fois
        page.wait_for_timeout(4000)
        try:
            body = page.inner_text("body", timeout=5000)
        except Exception:
            body = ""
        if prompt[:60] not in body:
            print(f"  [{ia}] demande perdue apres la verification : nouvel envoi", flush=True)
            send()
            if not wait_human_check(page):
                raise RuntimeError("verification « humain » redemandee et non validee : pas de reponse")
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

def _cli_dir() -> Path:
    """Dossier de travail vide, hors depot : l'IA n'y trouve ni nos fichiers, ni CLAUDE.md, ni memoire."""
    d = LOCAL / "cli-vide"
    d.mkdir(parents=True, exist_ok=True)
    for f in d.iterdir():
        if f.is_file():
            f.unlink()
    return d


# 08/12/2026 : Codex installe et connecte, recherche web OK, mais il REFUSE la demande (« je ne peux pas fournir des
# paris, des cotes ou des mises »), et meme une demande de simples pronostics sans cote ni mise. On n'insiste pas
# (pas de reformulation pour contourner la regle d'OpenAI) : ChatGPT reste a la main tant que ce n'est pas rouvert.
CODEX_ENABLED = False
CHATGPT_OPEN_DAILY = False


def codex_ready() -> bool:
    """Codex CLI active, installe ET connecte a un compte ChatGPT (fichier de session cree par `codex login`)."""
    import shutil
    return CODEX_ENABLED and bool(shutil.which("codex")) and (Path.home() / ".codex" / "auth.json").exists()


# 09/12/2026 : la tache de 14:30 a ete coupee au bout de 90 s (0xC000013A = fenetre console fermee). Elle tourne
# desormais sous pythonw.exe (aucune fenetre) ; ses sous-processus (claude.cmd, powershell) sans fenetre non plus.
NOWIN = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}


# 09/12/2026 : a 14:30 l'appel a Claude est reste bloque plus de 16 min (relance a la main : 2 min 44) et rien
# n'a ete collecte. subprocess.run(timeout=...) tuait claude.CMD (cmd.exe) mais pas claude.exe, son enfant, qui
# gardait les tuyaux ouverts : Python attendait sans fin. -> claude.exe appele directement, delai propre aux
# lignes de commande, arbre de processus tue (taskkill /T) en cas de depassement.
CLI_WAIT_S = 8 * 60


def _claude_exe() -> str:
    import shutil
    exe = shutil.which("claude") or "claude.cmd"
    if exe.lower().endswith(".cmd"):
        native = Path(exe).parent / "node_modules" / "@anthropic-ai" / "claude-code" / "bin" / "claude.exe"
        if native.exists():
            return str(native)
    return exe


def _run_proc(cmd, prompt: str, cwd: Path, timeout: int):
    """subprocess.run avec un vrai delai : au depassement, tout l'arbre de processus est tue."""
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         encoding="utf-8", cwd=str(cwd), **NOWIN)
    try:
        out, err = p.communicate(prompt, timeout=timeout)
    except subprocess.TimeoutExpired:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True, **NOWIN)
        else:
            p.kill()
        try:
            p.communicate(timeout=30)
        except subprocess.TimeoutExpired:
            pass
        raise TimeoutError(f"pas de reponse en {timeout // 60} min (processus arrete)")
    return subprocess.CompletedProcess(cmd, p.returncode, out, err)


def run_cli(ia: str, prompt: str) -> dict:
    import shutil
    work = _cli_dir()
    t0 = time.time()
    try:
        if ia == "claude":
            cmd = [_claude_exe(), "-p", "--output-format", "json", "--no-session-persistence",
                   "--system-prompt", BASE_SYSTEM,
                   "--tools", "WebSearch,WebFetch", "--allowedTools", "WebSearch", "WebFetch",
                   "--permission-mode", "dontAsk", "--setting-sources", "project"]
            cp = _run_proc(cmd, prompt, work, CLI_WAIT_S)
            d = json.loads(cp.stdout or "{}")
            if d.get("is_error") or not d.get("result"):
                raise RuntimeError(str(d.get("result") or d.get("subtype") or cp.stderr[-300:])[:300])
            text = d["result"]
            mu = d.get("modelUsage") or {}      # modele principal = celui qui a ecrit le plus (Haiku sert aux recherches)
            model = max(mu, key=lambda m: (mu[m] or {}).get("outputTokens", 0)) if mu else None
        else:
            exe = shutil.which("codex")
            out = work / "reponse.txt"
            # exec = non interactif ; bac a sable en lecture seule (aucune ecriture, aucune commande qui modifie) ;
            # recherche web activee ; --ephemeral : pas de session gardee sur le disque
            cmd = [exe, "exec", "--skip-git-repo-check", "--sandbox", "read-only", "--ephemeral", "--color", "never",
                   "-c", 'web_search="live"', "--output-last-message", str(out), "-"]
            cp = _run_proc(cmd, prompt, work, CLI_WAIT_S)
            text = out.read_text(encoding="utf-8") if out.exists() else ""
            if not text.strip():
                raise RuntimeError(f"codex code {cp.returncode} : {(cp.stderr or cp.stdout)[-300:]}")
            model = None
    except Exception as e:
        return {"status": "absente", "text": "", "payload": None, "error": f"{type(e).__name__}: {str(e)[:300]}"}
    payload = extract_payload(text)
    print(f"[{ia}] reponse en {time.time() - t0:.0f} s" + (f" ({model})" if model else ""), flush=True)
    return {"status": "ok" if payload else "sans_json", "text": text, "payload": payload,
            "error": None if payload else "pas de bloc JSON exploitable", "modele": model}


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
        "demande": prompt_version(ia),      # version de la demande (pour comparer avant / apres un changement)
        "status": res["status"],
        "recherche_web": payload.get("recherche_web"),
        "matchs_analyses": payload.get("matchs_analyses"),
        "picks": [clean_pick(p) for p in payload.get("picks", []) if isinstance(p, dict)],
        "raw": raw.relative_to(ROOT).as_posix(),
    }
    if pct_mode(entry["date"]) and entry["picks"]:     # mises en % du capital (depuis le 10/12) -> euros
        cap = capital_now(ia)
        raw = [p.get("mise_pct") for p in entry["picks"]]
        pcts = alloc_pct(raw)
        for p, x, y in zip(entry["picks"], raw, pcts):
            if x != y:
                p["mise_pct_ia"] = x                   # part annoncee par l'IA, avant ajustement a 15 % / bornes
            p["mise_pct"] = y
            p["mise"] = round(cap * y / 100, 2)
        entry["mises"] = {"mode": "pct", "total": PCT_TOTAL, "capital": cap,
                          "ajuste": any(abs((x or 0) - y) > 0.05 for x, y in zip(raw, pcts))}
    if res.get("error"):
        entry["error"] = res["error"]
    if res.get("modele"):
        entry["modele"] = res["modele"]
    # un seul run par IA et par jour : le dernier remplace le precedent
    db["runs"] = [r for r in db["runs"] if not (r["date"] == entry["date"] and r["ia"] == ia)]
    db["runs"].append(entry)
    db["updated_at"] = now.isoformat(timespec="minutes")
    DATA.write_text(json.dumps(db, ensure_ascii=False, indent=1), encoding="utf-8")
    return entry


# ---------------------------------------------------------------- reglement et publication : ia_duel_settle.py
# Le reglement tourne surtout sur GitHub (relais du chat, toutes les 10 min, des la fin des matchs) ; les verdicts
# sont dans data/ia_duel_results.json, ce fichier-ci ne garde que les pronostics.

def publish(now: datetime):
    import ia_duel_settle
    ia_duel_settle.git_publish(["data/ia_duel.json", "data/ia_duel_raw"], f"Duel des IA : {now:%d/%m %H:%M}")


# ---------------------------------------------------------------- commandes

PROMPT_FILE = LOCAL / "demande_du_jour.json"      # la demande envoyee aux IA ce jour-la (reutilisee pour ChatGPT)


def _ps(cmd: str, stdin: str = None) -> str:
    cp = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], input=stdin, capture_output=True,
                        text=True, encoding="utf-8", **NOWIN)
    return cp.stdout


def cmd_daily():
    """Tache planifiee (14:30) : regler les paris passes, interroger les IA automatiques, publier, puis preparer
    ChatGPT (demande dans le presse-papiers + chatgpt.com ouvert dans le Chrome habituel)."""
    import ia_duel_settle
    ia_duel_settle.settle_now()          # filet : d'habitude le relais GitHub a deja tout regle
    cmd_run("all")
    publish(datetime.now(PARIS))
    # 08/12 : chatgpt.com refuse la demande (v1, v2 et v3 essayees par Wilson) -> on n'ouvre plus ChatGPT a 16:00.
    # `ia_duel.py chatgpt` / `import chatgpt` restent disponibles a la main.
    if CHATGPT_OPEN_DAILY and not codex_ready():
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
    via_cli = ["claude"] + (["chatgpt"] if codex_ready() else [])
    if which == "all":
        cli = via_cli
        web = [k for k in SITES if k not in MANUAL | PAUSED and k not in cli]
    else:
        cli = [which] if which in via_cli else []
        web = [] if cli else [which]
    now = datetime.now(PARIS)
    prompt = build_prompt(now)
    if which == "all":
        PROMPT_FILE.write_text(json.dumps({"at": now.isoformat(timespec="minutes"), "prompt": prompt},
                                          ensure_ascii=False), encoding="utf-8")
    db = load_db()

    def show(ia, e):
        print(f"[{ia}] {e['status']} - {len(e['picks'])} pick(s) - web={e['recherche_web']}"
              + (f" - {e.get('error')}" if e.get("error") else ""), flush=True)

    # outils officiels en ligne de commande : pas de navigateur -> en parallele des sites (09/12/2026 : Claude bloque
    # en premier = aucune IA interrogee) ; reponses enregistrees dans ce fil-ci, a la fin.
    import threading
    cli_res = {}

    def _cli_all():
        for ia in cli:
            print(f"[{ia}] envoi (ligne de commande)...", flush=True)
            res = run_cli(ia, prompt)
            if res["status"] == "absente":       # 2e chance (panne reseau, limite passagere, delai depasse)
                print(f"[{ia}] 1er essai en echec ({res.get('error')}) : 2e essai dans 60 s", flush=True)
                time.sleep(60)
                res = run_cli(ia, prompt)
            cli_res[ia] = res

    th = threading.Thread(target=_cli_all, daemon=True)
    th.start()
    try:
        if web:
            _run_web(web, now, prompt, db, show, sync_playwright)
    finally:
        th.join(timeout=2 * CLI_WAIT_S + 120)
        for ia in cli:
            res = cli_res.get(ia) or {"status": "absente", "text": "", "payload": None,
                                      "error": "ligne de commande toujours sans reponse"}
            show(ia, save_run(db, ia, now, res))


def _run_web(web, now, prompt, db, show, sync_playwright):
    with sync_playwright() as pw:
        ctx = pw.chromium.launch_persistent_context(
            str(PROFILE), channel="chrome", headless=False, viewport={"width": 1280, "height": 900})
        try:
            failed = []
            for passe, liste in ((1, web), (2, None)):
                if passe == 2:                       # une 2e chance, apres les autres, pour celles qui ont echoue
                    liste = failed
                    if liste:
                        print(f"2e essai : {', '.join(liste)}", flush=True)
                for ia in liste:
                    print(f"[{ia}] envoi...", flush=True)
                    res = run_one(ctx, ia, prompt if ia not in PROMPT_FOR else build_prompt(now, PROMPT_FOR[ia]))
                    e = save_run(db, ia, now, res)
                    show(ia, e)
                    if passe == 1 and e["status"] == "absente":
                        failed.append(ia)
        finally:
            ctx.close()


if __name__ == "__main__":
    if "--log" in sys.argv:
        # tache planifiee : python.exe lance DIRECTEMENT (09/12/2026 : un .cmd comme action de la tache est bloque
        # par la politique de securite du poste, code 1 sans rien executer -> aucun duel le 08/12). Journal tenu ici.
        sys.argv.remove("--log")
        LOCAL.mkdir(parents=True, exist_ok=True)
        _log = open(LOCAL / "daily.log", "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stderr = _log
        print(f"===== {datetime.now(PARIS):%d/%m/%Y %H:%M:%S} : {' '.join(sys.argv[1:])}", flush=True)
    if len(sys.argv) >= 2 and sys.argv[1] == "login":
        cmd_login()
    elif len(sys.argv) >= 2 and sys.argv[1] == "daily":
        cmd_daily()
    elif len(sys.argv) >= 2 and sys.argv[1] == "settle":
        import ia_duel_settle
        ia_duel_settle.settle_now()
    elif len(sys.argv) >= 2 and sys.argv[1] == "site":
        import ia_duel_site
        ia_duel_site.write_fragment()
        print("duel.html ecrit")
    elif len(sys.argv) >= 2 and sys.argv[1] == "chatgpt":
        cmd_chatgpt_prompt()
    elif len(sys.argv) >= 3 and sys.argv[1] == "import" and sys.argv[2] in SITES:
        cmd_import(sys.argv[2])
    elif len(sys.argv) >= 3 and sys.argv[1] == "run" and (sys.argv[2] in SITES or sys.argv[2] in CLI or sys.argv[2] == "all"):
        cmd_run(sys.argv[2])
        # relance a la main (alerte de 15:15) : on publie tout de suite, sinon le relais ne voit rien (09/12)
        publish(datetime.now(PARIS))
    else:
        print(__doc__)
        sys.exit(1)
