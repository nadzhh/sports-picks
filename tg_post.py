"""
tg_post.py — Publie une image (+ legende) sur un canal Telegram depuis le CI (workflow telegram-post.yml).

Wilson, 03/12/2026 : « poste ça sur le canal telegram bankroll » (capture du calendrier jour par jour). Telegram ne
part jamais du PC : on pousse un fichier tg_post/<id>.json ({"canal": "bankroll"|"picks", "photo": chemin, "legende":
texte HTML} ; ou {"ancien_canal": true, "canal": ..., "texte": HTML} pour un texte dans un ancien canal) et le CI envoie SEULEMENT les fichiers .json ajoutes par ce push (aucun renvoi des anciens).
Usage (CI) : python tg_post.py tg_post/a.json [tg_post/b.json ...]
"""
import json, os, sys

import requests

import notify


def send_old_channel(post):
    """Texte seul vers un des 2 ANCIENS canaux (« ancien_canal »: true), sans passer par le groupe a onglets :
    annonce du demenagement vers « Pronos IA » (Wilson, 08/12/2026)."""
    chat = notify.TELEGRAM_CHAT_ID_BANKROLL if post.get("canal") == "bankroll" else notify.TELEGRAM_CHAT_ID
    if not (notify.TELEGRAM_BOT_TOKEN and chat): sys.exit("secrets Telegram absents")
    r = requests.post(f"https://api.telegram.org/bot{notify.TELEGRAM_BOT_TOKEN}/sendMessage",
                      data={"chat_id": chat, "text": post["texte"], "parse_mode": "HTML",
                            "disable_web_page_preview": "true"}, timeout=60)
    return r


def send(path):
    post = json.load(open(path, encoding="utf-8"))
    if post.get("ancien_canal"):
        r = send_old_channel(post)
        ok = r.ok and r.json().get("ok")
        print(f"{os.path.basename(path)} -> ancien canal {post.get('canal')} :", "OK" if ok else f"ECHEC {r.status_code}")
        return ok
    bank = post.get("canal") == "bankroll"
    chat, thread = notify.tg_target(notify.TELEGRAM_CHAT_ID_BANKROLL if bank else notify.TELEGRAM_CHAT_ID,
                                    "bankroll" if bank else (post.get("onglet") or "picks"))
    if not (notify.TELEGRAM_BOT_TOKEN and chat): sys.exit("secrets Telegram absents")
    data = {"chat_id": chat, "caption": post.get("legende", ""), "parse_mode": "HTML"}
    if thread:
        data["message_thread_id"] = thread      # onglet du groupe « Pronos IA » (08/12/2026)
    with open(post["photo"], "rb") as f:
        r = requests.post(f"https://api.telegram.org/bot{notify.TELEGRAM_BOT_TOKEN}/sendPhoto",
                          data=data,
                          files={"photo": f}, timeout=60)
    ok = r.ok and r.json().get("ok")
    # jamais l'URL (elle contient le jeton) : seulement le statut et la description de l'erreur
    print(f"{os.path.basename(path)} -> canal {post.get('canal')} :", "OK" if ok else f"ECHEC {r.status_code} "
          f"{(r.json().get('description') if r.headers.get('content-type', '').startswith('application/json') else '')}")
    return ok


if __name__ == "__main__":
    res = [send(p) for p in sys.argv[1:] if p.endswith(".json")]
    print(f"{sum(res)}/{len(res)} post(s) envoye(s)")
    sys.exit(0 if all(res) else 1)
