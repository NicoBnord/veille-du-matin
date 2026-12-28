"""Telegram et e-mail. Bibliothèque standard seulement : ce module doit marcher
même si l'installation des autres bibliothèques a échoué."""
import json
import os
import smtplib
import ssl
import sys
import urllib.error
import urllib.request
from email.message import EmailMessage


def telegram(texte: str, en_html: bool = False) -> str:
    jeton, chat = os.getenv("TELEGRAM_BOT_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
    if not jeton or not chat:
        return "non configuré"
    message = {"chat_id": chat, "text": texte[:4096], "link_preview_options": {"is_disabled": True}}
    if en_html:
        message["parse_mode"] = "HTML"
    corps = json.dumps(message).encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{jeton}/sendMessage", corps,
                                 {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20):
            return "envoyé"
    except urllib.error.HTTPError as e:      # ne jamais afficher l'adresse : elle contient le jeton
        return f"ERREUR HTTP {e.code}"
    except Exception as e:
        return f"ERREUR {type(e).__name__}"


def email(sujet: str, texte: str, corps_html: str = "") -> str:
    hote, util, mdp, dest = (os.getenv(k) for k in ("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD", "EMAIL_TO"))
    if not all((hote, util, mdp, dest)):
        return "non configuré"
    m = EmailMessage()
    m["Subject"], m["From"], m["To"] = sujet.replace("\n", " "), util, dest
    m.set_content(texte)
    if corps_html:
        m.add_alternative(corps_html, subtype="html")
    port, ctx = int(os.getenv("SMTP_PORT") or 465), ssl.create_default_context()
    try:
        if port == 465:
            s = smtplib.SMTP_SSL(hote, port, timeout=30, context=ctx)
        else:
            s = smtplib.SMTP(hote, port, timeout=30)
            s.starttls(context=ctx)
        with s:
            s.login(util, mdp)
            s.send_message(m)
        return "envoyé"
    except Exception as e:
        return f"ERREUR {type(e).__name__}"


def envoyer(sujet: str, texte: str) -> bool:
    t, m = telegram(f"{sujet}\n\n{texte}"), email(sujet, texte)
    print(f"Telegram : {t} | E-mail : {m}")
    return "envoyé" in (t, m)


if __name__ == "__main__":
    test = "--test" in sys.argv
    lien = os.getenv("LIEN_EXECUTION", "")
    if test:
        reussi = envoyer("✅ Veille du matin : test", "Si tu lis ceci, les messages fonctionnent.")
    else:
        detail = ""
        try:
            with open("sortie/echec.txt", encoding="utf-8") as f:
                detail = f.read()
        except OSError:
            detail = "Le programme s'est arrêté avant de pouvoir expliquer pourquoi."
        reussi = envoyer("❌ Veille du matin : échec", f"{detail}\n\nJournal complet : {lien}")
    sys.exit(0 if reussi else 1)
