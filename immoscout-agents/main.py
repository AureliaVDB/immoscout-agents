import database
import agents
import tools

def main():
    print("=== Initializing Database ===")
    database.init_db()
    profile = tools.load_user_profile()

    print("\n=== STEP 1: Scraping All Unread ImmoScout Emails (Text Only) ===")
    tools.scrape_all_unread_emails()

    print("\n=== STEP 2: Region Pre-Filter + AGENT 1 (Analyst & Filter) ===")
    pending = database.get_listings_by_status("new") + database.get_listings_by_status("translated")
    for item in pending:
        expose_id = item["expose_id"]
        raw_combo = f"{item['title']} {item['raw_text']}"

        if not tools.matches_allowed_region(raw_combo, profile["allowed_regions"]):
            print(f"Skipping {expose_id} (outside target Stuttgart regions)")
            database.update_decision(expose_id, "rejected", "", "Outside allowed regions")
            continue

        dealbreaker = tools.check_instant_dealbreakers(raw_combo)
        if dealbreaker:
            print(f"Skipping {expose_id} (dealbreaker: {dealbreaker})")
            database.update_decision(expose_id, "rejected", "", f"Dealbreaker: {dealbreaker}")
            continue

        print(f"[Agent 1] Evaluating Exposé {expose_id}...")
        facts = tools.extract_listing_facts(expose_id)
        out = agents.run_agent_1(expose_id, facts)
        updated = tools.get_listing_by_id(expose_id)
        print(f" -> {updated['status'].upper()} | {updated.get('photo_verdict') or out[:140]}")

    print("\n=== STEP 3: AGENT 2 (Personalize German Texts & Send Email) ===")
    approved = database.get_listings_by_status("approved")
    for item in approved:
        expose_id = item["expose_id"]
        print(f"[Agent 2] Drafting personalized German message for Exposé {expose_id}...")
        details = tools.get_approved_listing_details(expose_id)
        print(" ->", agents.run_agent_2_draft(expose_id, details))

    if database.get_unnotified_shortlisted():
        print("[Agent 2] Sending email digest...")
        print(agents.run_agent_2_email())
        if database.get_unnotified_shortlisted():
            print(tools.send_digest_email_now())
    else:
        print("No new shortlisted apartments to email.")

if __name__ == "__main__":
    main()
