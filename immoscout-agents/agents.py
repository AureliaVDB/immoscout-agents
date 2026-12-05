from langchain_ollama import ChatOllama
from langchain.agents import create_agent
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
        "- Warmmiete <= 1300 EUR (note: 1.150 EUR = 1150 EUR) and >= 2 rooms.\n"
        "- EPC: if given, must be A+, A, B, C, D, or E. Reject ONLY if F, G, or H. If 'Not given', KEEP.\n"
        "- Build year: if >= 2010 or 'Not given', KEEP. If < 2010, KEEP if renovation_or_rebuild_words_found is NOT 'None' (renoviert, saniert, modernisiert, kernsaniert, neuwertig, rebuilt). Reject ONLY if < 2010 AND no renovation words.\n"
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
        "When asked to send the email, IMMEDIATELY call send_apartment_email()."
    ),
)

def run_agent_1(expose_id: str, facts_json: str) -> str:
    try:
        res = analyst_agent.invoke(
            {"messages": [{"role": "user", "content": f"Evaluate expose_id {expose_id} and call save_filter_decision:\n{facts_json}"}]},
            config={"recursion_limit": 12},
        )
        return res["messages"][-1].content
    except Exception as e:
        return f"Agent 1 error: {e}"

def run_agent_2_draft(expose_id: str, details_json: str) -> str:
    try:
        res = outreach_agent.invoke(
            {"messages": [{"role": "user", "content": f"Write 1-2 custom German sentences for expose_id {expose_id} and call save_personalized_inquiry:\n{details_json}"}]},
            config={"recursion_limit": 12},
        )
        return res["messages"][-1].content
    except Exception as e:
        return f"Agent 2 draft error: {e}"

def run_agent_2_email() -> str:
    try:
        res = outreach_agent.invoke(
            {"messages": [{"role": "user", "content": "Call send_apartment_email now."}]},
            config={"recursion_limit": 8},
        )
        return res["messages"][-1].content
    except Exception as e:
        return f"Agent 2 email error: {e}"
