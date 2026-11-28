import os
import re
import json
import imaplib
import smtplib
import email
from email.message import EmailMessage
from dotenv import load_dotenv
from langchain_core.tools import tool
import immoscout
import database

load_dotenv(override=True)

@tool
def check_immoscout_emails(limit: int = 5) -> str:
    """Check Gmail for unread ImmobilienScout24 alert emails and extract Exposé IDs."""
    user = os.getenv("GMAIL_USER")
    password = os.getenv("GMAIL_APP_PASSWORD")
    if not user or not password:
        return "Error: GMAIL_USER or GMAIL_APP_PASSWORD is missing in .env."

    try:
        mail = imaplib.IMAP4_SSL("imap.gmail.com")
        mail.login(user, password)
        mail.select("INBOX", readonly=False)
        status, messages = mail.search(None, '(UNSEEN OR FROM "immoscout24" FROM "immobilienscout24")')
        email_ids = messages[0].split()
        if not email_ids:
            mail.logout()
            return "No unread ImmobilienScout24 emails found."

        found_ids = set()
        for eid in email_ids[-limit:]:
            _, msg_data = mail.fetch(eid, "(RFC822)")
            msg = email.message_from_bytes(msg_data[0][1])
            body = ""
            if msg.is_multipart():
                for part in msg.walk():
                    if part.get_content_type() in ("text/plain", "text/html"):
                        payload = part.get_payload(decode=True)
                        if payload:
                            body += payload.decode(errors="ignore")
            else:
                payload = msg.get_payload(decode=True)
                if payload:
                    body = payload.decode(errors="ignore")

            matches = re.findall(r"expose/(\d+)", body)
            found_ids.update(matches)

        mail.logout()
        if not found_ids:
            return "Unread ImmoScout emails found, but no Exposé IDs extracted."
        return f"Found Exposé IDs: {', '.join(sorted(found_ids))}"
    except Exception as e:
        return f"Gmail error: {e}"

@tool
def fetch_and_save_expose(expose_id: str) -> str:
    """Fetch full details and image URLs for an ImmobilienScout24 Exposé ID and save to database."""
    try:
        client = immoscout.ImmoscoutClient()
        data = client.get_expose(str(expose_id))

        if hasattr(data, "model_dump"):
            raw_dict = data.model_dump(mode="json")
            raw_str = json.dumps(raw_dict, ensure_ascii=False)
            title = raw_dict.get("title") or f"Exposé {expose_id}"
        elif isinstance(data, dict):
            raw_str = json.dumps(data, ensure_ascii=False)
            title = data.get("title") or f"Exposé {expose_id}"
        else:
            raw_str = str(data)
            title = getattr(data, "title", None) or f"Exposé {expose_id}"

        img_urls = list(dict.fromkeys(
            re.findall(r"https://pictures\.immobilienscout24\.de/[^\s\"'\\]+?\.(?:jpg|jpeg|png)", raw_str, re.IGNORECASE)
        ))[:4]

        url = f"https://www.immobilienscout24.de/expose/{expose_id}"

        database.save_new_listing(
            expose_id=str(expose_id),
            title=str(title),
            url=url,
            raw_text=raw_str[:12000],
            image_urls=json.dumps(img_urls),
        )
        return f"Saved exposé {expose_id} ({len(img_urls)} photos found)."
    except Exception as e:
        return f"Error fetching exposé {expose_id}: {e}"

def load_user_profile() -> dict:
    with open("profile.json", "r", encoding="utf-8-sig") as f:
        return json.load(f)

def send_digest_email(apartments: list[dict]) -> str:
    """Send an email digest of shortlisted apartments to GMAIL_USER."""
    user = os.getenv("GMAIL_USER")
    password = os.getenv("GMAIL_APP_PASSWORD")
    if not user or not password:
        return "Skipped email: GMAIL_USER or GMAIL_APP_PASSWORD missing."
    if not apartments:
        return "No new shortlisted apartments to email."

    msg = EmailMessage()
    msg["Subject"] = f"Stuttgart Apartment Match ({len(apartments)} new)"
    msg["From"] = user
    msg["To"] = user

    blocks = []
    for apt in apartments:
        blocks.append(
            f"==================================================\n"
            f"TITLE: {apt['title']}\n"
            f"LINK:  {apt['url']}\n"
            f"PHOTO CHECK: {apt.get('photo_verdict') or 'N/A'}\n"
            f"RED FLAGS:   {apt.get('red_flags') or 'None'}\n\n"
            f"--- SUMMARY ---\n{apt.get('translated_text', '')}\n\n"
            f"--- COPY-PASTE GERMAN MESSAGE ---\n{apt.get('draft_message', '')}\n"
        )

    msg.set_content("\n\n".join(blocks))

    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as smtp:
        smtp.login(user, password)
        smtp.send_message(msg)

    return f"Sent email digest with {len(apartments)} apartment(s) to {user}."
