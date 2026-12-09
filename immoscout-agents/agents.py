from langchain_ollama import ChatOllama
from langchain.agents import create_agent
import database
import tools

MODEL = "qwen3:1.7b"

shared_llm = ChatOllama(
    model=MODEL,
    temperature=0.0,
    reasoning=False,
    num_ctx=4096,
    num_predict=250,
    keep_alive="10m",
)

# ================= AGENT 1: ANALYST & FILTER AGENT =================
analyst_agent = create_agent(
    model=shared_llm,
    tools=[tools.save_filter_decision],
    system_prompt=(
        "You are Agent 1 (Stuttgart Apartment Analyst). Read the listing facts and decide 'approve' or 'reject' using these rules:\n"
        "- Age: build_year_ok is already checked for you. If build_year_ok is false, REJECT (built before 2010 and not renovated). If it is true, never reject for age.\n"
        "- Kitchen: must have fitted kitchen (Einbauküche/EBK) or takeover from previous tenant (Ablöse/Vormieter). Reject ONLY if it clearly has NO kitchen.\n"
        "You MUST immediately call save_filter_decision(expose_id, decision, reason) ONCE."
    ),
)

# ================= AGENT 2: OUTREACH & EMAIL AGENT =================
outreach_agent = create_agent(
    model=shared_llm,
    tools=[tools.save_personalized_inquiry, tools.send_apartment_email],
    system_prompt=(
        "You are Agent 2 (German Outreach Assistant).\n"
        "When given an approved apartment, write 1 to 2 polite, natural German sentences (Wir-Form, no greeting/sign-off, no prices) "
        "highlighting 1-2 positives from the listing (district, Einbauküche, renovated/modern style, balcony), "
        "then IMMEDIATELY call save_personalized_inquiry(expose_id, custom_german_sentences).\n"
        "Strict rules: write at most 2 short sentences. Only use facts that are written in the given description or the district; "
        "take the words for a feature from the description. If you are unsure, only mention the district. "
        "Never invent places, streets, views or features.\n"
        "When asked to send the email, IMMEDIATELY call send_apartment_email()."
    ),
)

def _ask(agent, message: str, recursion_limit: int = 12) -> str:
    """Send one message to an agent and return its last answer."""
    try:
        res = agent.invoke(
            {"messages": [{"role": "user", "content": message}]},
            config={"recursion_limit": recursion_limit},
        )
        return res["messages"][-1].content
    except Exception as e:
        return f"Agent error: {e}"

def _status(expose_id: str) -> str:
    return database.get_listing(expose_id)["status"]

def run_agent_1(expose_id: str, facts_json: str) -> str:
    answer = _ask(analyst_agent, f"Evaluate expose_id {expose_id} and call save_filter_decision:\n{facts_json}")
    if _status(expose_id) != "new":
        return answer
    if answer.startswith("Agent error"):  # e.g. Ollama is not running: leave the listing for the next run
        return answer

    # The small model sometimes answers in text instead of calling the tool: ask once more.
    answer = _ask(analyst_agent, f"You did not call the tool. Call save_filter_decision for expose_id {expose_id} now:\n{facts_json}")
    if _status(expose_id) != "new" or answer.startswith("Agent error"):
        return answer

    # Still no decision: keep the listing so a good apartment is not lost.
    database.update_decision(expose_id, "approved", "", "Agent 1 gave no decision, please check yourself")
    return "Agent 1 did not call its tool, approved so you can check it yourself."

def run_agent_2_draft(expose_id: str, details_json: str) -> str:
    answer = _ask(outreach_agent, f"Write 1-2 custom German sentences for expose_id {expose_id} and call save_personalized_inquiry:\n{details_json}")
    if _status(expose_id) == "shortlisted":
        return answer

    # It often writes good sentences but forgets the tool call: ask it to save exactly those.
    if not answer.startswith("Agent error"):
        answer = _ask(outreach_agent, f"Call save_personalized_inquiry now with expose_id {expose_id} and these sentences: {answer}")
        if _status(expose_id) == "shortlisted":
            return answer

    return f"Not saved, will try again next run. Last answer: {answer[:100]}"

def run_agent_2_email() -> str:
    return _ask(outreach_agent, "Call send_apartment_email now.", recursion_limit=8)
