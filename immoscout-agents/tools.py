import os
import re
import json
import sqlite3
import imaplib
import smtplib
import email
from email.message import EmailMessage
from dotenv import load_dotenv
from langchain.tools import tool
import immoscout
import database

load_dotenv(override=True)

RENOVATION_PATTERN = re.compile(
    r"\b(renoviert\w*|saniert\w*|kernsaniert\w*|modernisiert\w*|neuwertig\w*|umgebaut\w*|renovated|rebuilt|refurbished)\b",
    re.IGNORECASE,
)

def load_user_profile() -> dict:
    with open("profile.json", "r", encoding="utf-8-sig") as f:
        return json.load(f)

def get_listing_by_id(expose_id: str) -> dict | None:
    conn = sqlite3.connect(database.DB_PATH)
    conn.row_factory = sqlite3.Row
    c = conn.cursor()
    c.execute("SELECT * FROM listings WHERE expose_id = ?", (str(expose_id),))
    row = c.fetchone()
    conn.close()
    return dict(row) if row else None

def matches_allowed_region(text: str, allowed_regions: list[str]) -> bool:
    lower_text = text.lower()
    return any(region.lower() in lower_text for region in allowed_regions)

def check_instant_dealbreakers(text: str) -> str | None:
    patterns = {
        "Tauschwohnung": r"\btauschwohnung\b",
        "WBS erforderlich": r"\b(wbs|wohnberechtigungsschein)\b",
        "WG-Zimmer": r"\bwg[-\s]?zimmer\b",
        "Befristet": r"(?<!un)\bbefristet",
    }
    for label, pattern in patterns.items():
        if re.search(pattern, text, re.IGNORECASE):
            return label
    return None

def extract_listing_facts(expose_id: str) -> str:
    """Pre-extract key facts and a compact snippet so Agent 1 only needs one tool call."""
    item = get_listing_by_id(expose_id)
    if not item:
        return f"Exposé {expose_id} not found."

    text = f"{item['title']} {item['raw_text']}"

    epc_match = re.search(
        r"(?:energieeffizienzklasse|efficiency[_\s]?class|energy[_\s]?class)[\"'=:\s]{1,10}([A-H]\+?)",
        text,
        re.IGNORECASE,
    )
    year_match = re.search(
        r"(?:baujahr|construction[_\s]?year|year[_\s]?built)[\"'=:\s]{1,10}(\d{4})",
        text,
        re.IGNORECASE,
    )
    renov_hits = sorted(set(m.lower() for m in RENOVATION_PATTERN.findall(text)))
    has_kitchen_word = bool(re.search(r"(einbauküche|ebk|küche|kitchen|ablöse|übernahme)", text, re.IGNORECASE))
    has_modern = bool(re.search(r"\bmodern\w*", text, re.IGNORECASE))

    facts = {
        "expose_id": str(expose_id),
        "title": item["title"],
        "detected_epc": epc_match.group(1).upper() if epc_match else "Not given",
        "detected_build_year": int(year_match.group(1)) if year_match else "Not given",
        "renovation_or_rebuild_words_found": renov_hits if renov_hits else "None",
        "kitchen_or_takeover_mentioned": has_kitchen_word,
        "mentions_modern_bonus": has_modern,
        "text_snippet": item["raw_text"][:1200],
    }
    return json.dumps(facts, ensure_ascii=False)

def get_approved_listing_details(expose_id: str) -> str:
    """Compact details for Agent 2."""
    item = get_listing_by_id(expose_id)
    if not item:
        return f"Exposé {expose_id} not found."
    return json.dumps(
        {
            "expose_id": str(expose_id),
            "title": item["title"],
            "snippet": item["raw_text"][:1000],
        },
        ensure_ascii=False,
    )

def scrape_all_unread_emails() -> list[str]:
    """Fetch ALL unread ImmoScout24 emails and save text-only exposés (no images)."""
    user = os.getenv("GMAIL_USER")
    password = os.getenv("GMAIL_APP_PASSWORD")
    if not user or not password:
        print("Error: GMAIL_USER or GMAIL_APP_PASSWORD missing in .env.")
        return []

    found_ids = set()
    try:
        mail = imaplib.IMAP4_SSL("imap.gmail.com")
        mail.login(user, password)
        mail.select("INBOX", readonly=False)
        _, messages = mail.search(None, '(UNSEEN OR FROM "immoscout24" FROM "immobilienscout24")')
        email_ids = messages[0].split()

        for eid in email_ids:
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

            found_ids.update(re.findall(r"expose/(\d+)", body))

        mail.logout()
    except Exception as e:
        print(f"Gmail error: {e}")
        return []

    if not found_ids:
        print("No unread ImmoScout24 emails found.")
        return []

    client = immoscout.ImmoscoutClient()
    saved = []
    for expose_id in sorted(found_ids):
        try:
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

            clean_str = re.sub(r"https?://\S+", "", raw_str)
            clean_str = re.sub(r"\s+", " ", clean_str)[:5000]

            database.save_new_listing(
                expose_id=str(expose_id),
                title=str(title),
                url=f"https://www.immobilienscout24.de/expose/{expose_id}",
                raw_text=clean_str,
                image_urls="[]",
            )
            saved.append(expose_id)
            print(f"Saved exposé {expose_id}")
        except Exception as e:
            print(f"Error fetching exposé {expose_id}: {e}")

    return saved

# ================= AGENT 1 TOOL =================

@tool(return_direct=True)
def save_filter_decision(expose_id: str, decision: str, reason: str) -> str:
    """Save Agent 1's verdict for an exposé. decision must be 'approve' or 'reject'. reason is a 1-sentence explanation."""
    item = get_listing_by_id(expose_id)
    passed = str(decision).strip().lower() in ("approve", "approved", "pass", "passed", "true", "yes")
    has_modern = bool(item and re.search(r"\bmodern\w*", f"{item['title']} {item['raw_text']}", re.IGNORECASE))
    note = f"[Modern] {reason}" if (passed and has_modern) else reason
    status = "approved" if passed else "rejected"
    database.update_decision(str(expose_id), status, "", note)
    return f"Saved decision for {expose_id}: {status.upper()} | {note}"

# ================= AGENT 2 TOOLS =================

@tool(return_direct=True)
def save_personalized_inquiry(expose_id: str, custom_german_sentences: str) -> str:
    """Save Agent 2's 1-2 tailored German sentences merged into the base applicant message and shortlist the apartment."""
    item = get_listing_by_id(expose_id)
    if not item:
        return f"Exposé {expose_id} not found."

    raw_text = item.get("raw_text", "")
    title = item.get("title", "")
    clean_title = title.strip() if title and not title.startswith("Exposé") else "Ihre Wohnung in Stuttgart"
    hook = custom_german_sentences.strip().strip('"').strip("'")

    mentions_takeover = bool(re.search(r"(ablöse|übernahme|vormieter)", raw_text, re.IGNORECASE))
    kitchen_line = (
        "Eine Übernahme der Einbauküche vom Vormieter ist für uns selbstverständlich möglich. "
        if mentions_takeover
        else ""
    )

    full_message = (
        f"Sehr geehrte Damen und Herren,\n\n"
        f"mit großem Interesse haben wir Ihre Anzeige „{clean_title}“ auf ImmoScout24 gesehen. "
        f"{hook}\n\n"
        f"Wir sind ein ruhiges, zuverlässiges Paar (21 und 19 Jahre alt), beide berufstätige Studierende mit einem gemeinsamen Nettoeinkommen von 3.000 € im Monat. "
        f"Wir sind Nichtraucher, haben keine Haustiere und suchen eine gepflegte Wohnung für ein langfristiges Mietverhältnis. "
        f"{kitchen_line}Einkommensnachweise und weitere Unterlagen lassen wir Ihnen bei Interesse gerne zukommen.\n\n"
        f"Über eine Einladung zu einem Besichtigungstermin würden wir uns sehr freuen.\n\n"
        f"Mit freundlichen Grüßen\n"
        f"[Eure Namen]"
    )

    database.update_decision(str(expose_id), "shortlisted", full_message, item.get("photo_verdict") or "")
    return f"Shortlisted exposé {expose_id} with personalized German message."

def send_digest_email_now() -> str:
    """Send a clean email containing ONLY links to newly shortlisted apartments and their copy-paste German messages."""
    apartments = database.get_unnotified_shortlisted()
    if not apartments:
        return "No new shortlisted apartments to email."

    user = os.getenv("GMAIL_USER")
    password = os.getenv("GMAIL_APP_PASSWORD")
    if not user or not password:
        return "Skipped email: GMAIL_USER or GMAIL_APP_PASSWORD missing."

    msg = EmailMessage()
    msg["Subject"] = f"Stuttgart Apartments ({len(apartments)} new)"
    msg["From"] = user
    msg["To"] = user

    blocks = []
    for idx, apt in enumerate(apartments, 1):
        modern_tag = " [Modern]" if "[Modern]" in (apt.get("photo_verdict") or "") else ""
        blocks.append(
            f"{idx}. {apt['title']}{modern_tag}\n"
            f"Link: {apt['url']}\n\n"
            f"{apt.get('draft_message', '')}\n"
            f"--------------------------------------------------"
        )

    msg.set_content("\n\n".join(blocks))

    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as smtp:
        smtp.login(user, password)
        smtp.send_message(msg)

    database.mark_as_notified([a["expose_id"] for a in apartments])
    return f"Sent email with {len(apartments)} apartment(s) to {user}."

@tool(return_direct=True)
def send_apartment_email() -> str:
    """Send an email to the user containing links and ready-to-send German messages for all newly shortlisted apartments."""
    return send_digest_email_now()
