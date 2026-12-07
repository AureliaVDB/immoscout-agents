# Stuttgart apartment agents

A local AI agent pipeline (Ollama + LangChain) that helps us find an apartment in Stuttgart.

1. Reads unread ImmoScout24 alert emails from Gmail and fetches each exposé.
2. Rejects listings outside our districts or with a dealbreaker (WBS, Tauschwohnung, befristet, WG-Zimmer).
3. **Agent 1 (Analyst)** checks build year / renovation and kitchen, and calls the tool `save_filter_decision`.
4. **Agent 2 (Outreach)** writes 1-2 personal German sentences, calls `save_personalized_inquiry`
   (which builds the full application letter) and `send_apartment_email` (one digest email to ourselves).

Everything runs locally with the model `qwen3:1.7b`; results are stored in `apartments.db` (SQLite).

## Setup

```
ollama pull qwen3:1.7b
python -m venv venv
venv\Scripts\activate
pip install langchain langchain-ollama langgraph immoscout python-dotenv
```

Create a `.env` file (never commit it):

```
GMAIL_USER=you@gmail.com
GMAIL_APP_PASSWORD=your-app-password
```

## Run

Double-click `run_manual.bat`, or run `python main.py`.

## Files

| File | What it does |
|---|---|
| `main.py` | Runs the steps in order |
| `agents.py` | The two agents (model, system prompts); retries once if an agent forgets its tool |
| `tools.py` | The agent tools plus helpers (email reading, district check, facts for the agents) |
| `database.py` | SQLite storage of all listings and their status |
| `profile.json` | Our districts, minimum build year and the text about us used in the letter |
