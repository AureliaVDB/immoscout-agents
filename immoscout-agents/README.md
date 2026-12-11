# Stuttgart apartment agents

A local AI agent pipeline (Ollama + LangChain) that helps me find an apartment in Stuttgart.
It runs every day at 6:00 PM through Windows Task Scheduler (task `StuttgartApartmentAgents`, output in `last_run.log`).

1. Reads unread ImmoScout24 alert emails from Gmail and fetches each exposé.
2. Rejects listings outside my districts or with a dealbreaker (WBS, Tauschwohnung, befristet, WG-Zimmer).
3. **Agent 1 (Analyst)** checks build year / renovation and kitchen, and calls the tool `save_filter_decision`.
4. **Agent 2 (Outreach)** writes 1-2 personal German sentences, calls `save_personalized_inquiry`
   (which builds the full application letter) and `send_apartment_email` (one digest email to myself).

Everything runs locally with the model `qwen3:1.7b`; results are stored in `apartments.db` (SQLite).
Warmmiete and room count are not filtered here, because the ImmoScout alert emails already only contain listings in my range.

## Setup

```
ollama pull qwen3:1.7b
python -m venv venv
venv\Scripts\activate
pip install langchain==1.5.2 langchain-ollama==1.2.0 immoscout==0.2.0 python-dotenv==1.2.4
```

Create a `.env` file (never commit it):

```
GMAIL_USER=you@gmail.com
GMAIL_APP_PASSWORD=your-app-password
```

Create `profile_private.json` next to `profile.json` (it is in `.gitignore`):

```
{ "name": "Your Name", "bio": "German text about the applicants, used in the letter" }
```

## Run

Double-click `run_manual.bat`, or run `python main.py`.

## Files

| File                     | What it does                                                                       |
| ------------------------ | ---------------------------------------------------------------------------------- |
| `main.py`              | Runs the steps in order                                                            |
| `agents.py`            | The two agents (model, system prompts); retries once if an agent forgets its tool  |
| `tools.py`             | The agent tools plus helpers (email reading, district check, facts for the agents) |
| `database.py`          | SQLite storage of all listings and their status                                    |
| `profile.json`         | My districts and minimum build year                                                |
| `profile_private.json` | My name and the text about me for the letter (not in git, see Setup)               |

## Models and agents I tried

**Version 1** had 4 agents and 3 models: a scraper and translator (qwen3:1.7b), a vision agent that checked the photos
(gemma3:4b) and a drafter (qwen3:4b). **The final version** has 2 agents and one model (`qwen3:1.7b`), text only.

| What I changed                                                  | Why                                                                                                                          |
| --------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------- |
| Dropped the photo/vision agent                                  | Running a vision model on a laptop CPU was far too slow. Build year, renovation words and "modern" are a quick hint instead. |
| One model instead of qwen3:1.7b + qwen3:4b                      | Switching models made Ollama reload weights from disk, which caused long stalls.                                             |
| Email reading, district check and the letter template in Python | Faster, no missed exposé IDs, no invented numbers or German mistakes.                                                       |
| `create_agent` + qwen3 instead of the  ReAct + phi3          | New LangChain has no `AgentExecutor`/`hub`, and phi3 has no tool calling in Ollama.                                      |
| One tool call per listing (`return_direct=True`)              | qwen3:1.7b looped with several tool calls (`GraphRecursionError`).                                                         |

**Models installed** (`ollama show <model>`): qwen3 (1.7b, 4b, 8b) and llama3.2 support tool calling.
gemma3:4b (vision) and phi3 do not, so they cannot be used as agents here.

**Weaknesses of qwen3:1.7b** (seen in the database and logs): it copied the dealbreaker list from the prompt as its reason,
contradicted itself about districts, sometimes returned broken JSON, forgot to call its tool, and invented a place
("Stadt Lemberg"). So it only judges text (kitchen, renovation); facts like the district are checked in Python,
and `agents.py` asks again when a tool call is missing.
