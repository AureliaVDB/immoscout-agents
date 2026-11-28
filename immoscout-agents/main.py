import database
import agents
import tools

def main():
    print("=== Initializing Database ===")
    database.init_db()

    print("\n=== AGENT 1: Checking Gmail & Scraping Exposés ===")
    print(agents.run_scraper_agent())

    print("\n=== AGENT 2: Translating New Listings ===")
    for item in database.get_listings_by_status("new"):
        print(f"Translating Exposé {item['expose_id']}...")
        translated, flags = agents.run_translator_agent(item["raw_text"])
        database.update_translation(item["expose_id"], translated, flags)

    print("\n=== AGENT 3 & 4: Filtering, Checking Photos & Drafting ===")
    for item in database.get_listings_by_status("translated"):
        print(f"Evaluating Exposé {item['expose_id']}...")
        status, draft, photo_verdict = agents.run_selector_and_drafter(item)
        database.update_decision(item["expose_id"], status, draft, photo_verdict)
        print(f" -> {status.upper()} | {photo_verdict}")

    print("\n=== SENDING EMAIL DIGEST ===")
    new_matches = database.get_unnotified_shortlisted()
    if new_matches:
        result = tools.send_digest_email(new_matches)
        print(result)
        database.mark_as_notified([m["expose_id"] for m in new_matches])
    else:
        print("No new shortlisted apartments to email.")

if __name__ == "__main__":
    main()
