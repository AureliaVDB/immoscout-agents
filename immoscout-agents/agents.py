import re
import json
import base64
import urllib.request
from langchain_ollama import ChatOllama
from langchain_core.messages import HumanMessage
from langchain.agents import create_agent
import tools

FAST_MODEL = "qwen3:1.7b"
DRAFT_MODEL = "qwen3:4b"
VISION_MODEL = "gemma3:4b"

def get_llm(model: str = FAST_MODEL, temperature: float = 0.0):
    return ChatOllama(model=model, temperature=temperature, reasoning=False)

def clean_raw_text(raw_text: str) -> str:
    # Remove long URLs and truncate so CPU prompt processing stays fast
    cleaned = re.sub(r"https?://\S+", "", raw_text)
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned[:3000]

# --- AGENT 1: SCRAPER AGENT ---
def run_scraper_agent() -> str:
    llm = get_llm(model=FAST_MODEL, temperature=0.0)
    agent = create_agent(
        model=llm,
        tools=[tools.check_immoscout_emails, tools.fetch_and_save_expose],
        system_prompt=(
            "You are a Scraper Agent. "
            "Step 1: Call check_immoscout_emails. "
            "Step 2: For every Exposé ID returned (up to 5), call fetch_and_save_expose. "
            "Summarize what was saved."
        ),
    )
    result = agent.invoke({
        "messages": [{"role": "user", "content": "Check Gmail for unread ImmoScout24 listings and save them."}]
    })
    return result["messages"][-1].content

# --- AGENT 2: TRANSLATOR & FACT EXTRACTOR ---
def run_translator_agent(raw_text: str) -> tuple[str, str]:
    llm = get_llm(model=FAST_MODEL, temperature=0.0)
    short_text = clean_raw_text(raw_text)
    prompt = f"""You are a German real estate analyst.
Extract the exact facts from this ImmobilienScout24 listing and summarize in clear English.
Include:
- Exact Stuttgart district / neighborhood
- Exact Warmmiete (total rent) and Kaltmiete (1.150 € = 1150 EUR)
- Number of rooms and size in m²
- Whether it has an Einbauküche (fitted kitchen / EBK)
- Red flags: WBS erforderlich, Tauschwohnung, Befristet, WG-Zimmer, or missing kitchen.

Return ONLY valid JSON:
{{
  "english_summary": "...",
  "red_flags": ["flag1", "flag2"]
}}

Listing data:
{short_text}
"""
    response = llm.invoke(prompt).content.strip()
    try:
        start, end = response.find("{"), response.rfind("}") + 1
        data = json.loads(response[start:end])
        summary = data.get("english_summary", response)
        flags = ", ".join(data.get("red_flags", [])) or "None"
        return summary, flags
    except Exception:
        return response, "Could not parse flags"

# --- AGENT 3: VISION AGENT (MODERN INTERIOR CHECK) ---
def run_vision_agent(image_urls: list[str]) -> tuple[bool, str]:
    if not image_urls:
        return True, "No photos available to inspect (passed by default)."

    content = [{
        "type": "text",
        "text": (
            "You are inspecting apartment listing photos for a young couple who want a MODERN, bright, "
            "well-maintained apartment. Look at the kitchen, bathroom, floors, and walls. "
            "Reject if it looks dated (old floral tiles, dark 1970s wood, worn carpet, dingy/messy). "
            "Return ONLY valid JSON: {\"modern\": true/false, \"score\": 1-10, \"reason\": \"short explanation\"}"
        ),
    }]

    loaded = 0
    for url in image_urls[:3]:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                b64 = base64.b64encode(resp.read()).decode("utf-8")
            content.append({"type": "image_url", "image_url": f"data:image/jpeg;base64,{b64}"})
            loaded += 1
        except Exception:
            continue

    if loaded == 0:
        return True, "Could not download photos (passed by default)."

    print("   -> Inspecting photos with vision model...")
    llm = ChatOllama(model=VISION_MODEL, temperature=0.0)
    response = llm.invoke([HumanMessage(content=content)]).content.strip()
    try:
        start, end = response.find("{"), response.rfind("}") + 1
        data = json.loads(response[start:end])
        is_modern = bool(data.get("modern", True)) and int(data.get("score", 7)) >= 6
        verdict = f"Score {data.get('score', '?')}/10 - {data.get('reason', '')}"
        return is_modern, verdict
    except Exception:
        return True, response[:200]

# --- AGENT 4: SELECTOR & NATIVE GERMAN DRAFTER ---
def run_selector_and_drafter(listing: dict) -> tuple[str, str, str]:
    profile = tools.load_user_profile()
    llm = get_llm(model=FAST_MODEL, temperature=0.1)

    # Step 1: Text & Criteria Filter
    filter_prompt = f"""You are a strict apartment filter for Stuttgart.
User Profile:
{json.dumps(profile, ensure_ascii=False, indent=2)}

Apartment:
Title: {listing['title']}
Red Flags: {listing['red_flags']}
Summary: {listing['translated_text']}

Rules:
- Must be inside allowed_districts (reject if clearly in excluded_districts).
- Warmmiete must be <= {profile['max_warmmiete_eur']} EUR.
- Must have at least {profile['min_rooms']} rooms.
- Must have a kitchen (Einbauküche / EBK) unless not mentioned at all.
- Reject if any dealbreaker applies (WBS, Tauschwohnung, Befristet, WG-Zimmer).

Return ONLY valid JSON:
{{"pass": true/false, "reason": "short explanation"}}
"""
    res = llm.invoke(filter_prompt).content.strip()
    try:
        start, end = res.find("{"), res.rfind("}") + 1
        decision = json.loads(res[start:end])
        passed_text = bool(decision.get("pass", False))
        reason = decision.get("reason", "")
    except Exception:
        passed_text, reason = False, "Could not parse filter decision."

    if not passed_text:
        return "rejected", "", f"Text filter rejected: {reason}"

    # Step 2: Vision Check (only runs if text filter passed!)
    image_urls = json.loads(listing.get("image_urls") or "[]")
    is_modern, photo_verdict = run_vision_agent(image_urls)
    if not is_modern:
        return "rejected", "", f"Photo filter rejected: {photo_verdict}"

    # Step 3: Draft Natural German Inquiry (uses stronger 4b model)
    print("   -> Passed! Drafting German message...")
    drafter = get_llm(model=DRAFT_MODEL, temperature=0.4)
    draft_prompt = f"""Schreibe eine höfliche, natürliche und sympathische deutsche Anfrage für eine Wohnung auf ImmobilienScout24.
Nutze diese Angaben über die Bewerber:
{profile['bio']}

Wohnung:
Titel: {listing['title']}
Zusammenfassung: {listing['translated_text']}

Regeln:
- Schreibe in fehlerfreiem, natürlichem Deutsch (Sie-Form).
- Erwähne 1–2 konkrete Details der Wohnung (z. B. Lage, Schnitt oder Einbauküche).
- Nenne keine falschen Zahlen oder Preise.
- Bitte höflich um einen Besichtigungstermin.
- Maximal 130 Wörter. Gib NUR den fertigen Nachrichtentext aus.
"""
    draft_message = drafter.invoke(draft_prompt).content.strip()
    return "shortlisted", draft_message, photo_verdict
