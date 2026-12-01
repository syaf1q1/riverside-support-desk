# Riverside Gadgets Support Desk

An AI customer-support desk for a small online gadget shop in Malaysia. Customers check their orders and ask
questions in a chat; a **LangGraph agent** answers simple questions at once, e-mails formal replies, and hands
anything risky (large refunds, legal threats, prompt injection) to a staff member for approval. Customers and staff
use **one log-in screen**; what each person sees depends on their role.

**Contents:** [Objective](#objective) · [Functions](#functions) · [Limits](#limits) · [Tech stack](#tech-stack) ·
[Setup](#setup) · [Seed users](#seed-users) · [Screenshots](#screenshots) · [Model declaration](#model-declaration) ·
[Evaluation](#evaluation) · [Design and architecture](docs/ARCHITECTURE.md) · [Common errors](#common-errors) ·
[License](#license)

## Objective

| | |
|---|---|
| **Problem** | A small shop gets the same questions again and again ("where is my parcel?"), plus some requests that must not be answered by a machine alone (refunds above a limit, legal threats). Staff time goes to the easy ones. |
| **Users** | **Customers** (guests or with an account) and **support staff** |
| **Good result** | Simple questions answered in seconds in the chat; formal replies e-mailed only when the rules allow; every risky case waits for a person; no personal data sent to the model; every case counted on a staff dashboard |

## Functions

**A customer can**
- read the privacy notice (English / Bahasa Malaysia) and choose the AI chat or "continue without AI"
- as a **guest**: check one order with the order number + e-mail on the order + a 6-digit e-mailed code, or just ask a question
- **sign up** (e-mail confirmed with a code), **log in**, see all their orders, **reset a forgotten password** (e-mailed link), **delete the account** (password required)
- ask questions in the chat: simple ones are answered at once; important ones become a support case answered by e-mail
- withdraw AI consent at any time; the chat ends after 15 minutes without activity and is not saved

**Staff can**
- log in on the same screen and land on the **Agent work page**: run the agent on a ticket and see every step
- **Pending approval**: approve, edit or reject (escalate) cases waiting for a person; send the final reply for **acknowledged** cases
- **Dashboard**: jobs completed in the past 7 days / yesterday / today, pending today, latest cases, by result

## Limits

- Orders come from a demo file (`backend/data/orders.json`), not a real shop system; refunds are not actually paid.
- One shop, one staff role (`emp`); no team-lead or manager screens.
- Runs locally over HTTP on `localhost`; not hardened for the public internet (no HTTPS, no rate limit on chat).
- The agent answers only from the shop policy; it does not search the web or sell products.
- Each chat message is handled on its own (the agent does not remember the previous message).
- English and Bahasa Malaysia are tested; other languages are not.

## Tech stack

| Tool | Version | Used for |
|---|---|---|
| Python | 3.13.18 | everything |
| Streamlit | 1.67.0 | web pages (frontend), log-in screen, staff pages |
| LangGraph | 1.2.20 | the agent workflow, pausing for human review |
| langgraph-checkpoint-postgres | 3.2.1 | saving paused cases in PostgreSQL |
| LangChain | 1.3.18 (core 1.7.7) | `init_chat_model`, structured output |
| langchain-openai / openai | 1.7.4 / 2.54.0 | the model library (OpenAI API) |
| Pydantic | 2.13.5 | structured model output (triage, route) |
| PostgreSQL | 18.6 | database |
| psycopg (+ binary, pool) | 3.3.8 / pool 3.3.3 | PostgreSQL driver and connection pool |
| python-dotenv | 1.2.4 | reading `.env` |
| Langfuse (optional) | 3.15.0 | tracing agent runs |
| Security | Python standard library: `hashlib` (PBKDF2-SHA256, SHA-256), `hmac`, `secrets`, `ssl` / `smtplib` | password hashing, codes and tokens, Gmail over SSL |
| Model | OpenAI `gpt-6-luna` | see [Model declaration](#model-declaration) |

All Python packages are pinned in [`requirements.txt`](requirements.txt).

## Setup

### 1. Install first

- **Python 3.13** — <https://www.python.org/downloads/> (tick "Add python.exe to PATH" on Windows)
- **PostgreSQL 18** — <https://www.postgresql.org/download/> (remember the password you give the `postgres` user)
- **Git** — <https://git-scm.com/downloads>

### 2. Get the code and install the packages

```
git clone https://github.com/syaf1q1/riverside-support-desk.git support-desk
```

```
cd support-desk
```

```
python -m venv .venv
```

Activate it (Windows PowerShell: `.venv\Scripts\Activate.ps1` · macOS / Linux: `source .venv/bin/activate`), then:

```
pip install -r requirements.txt
```

### 3. Settings

```
copy .env.example .env
```

(macOS / Linux: `cp .env.example .env`). Open `.env` and fill it in. Every variable is explained in
[`.env.example`](.env.example). How to get each secret:

| Variable | How to create it |
|---|---|
| `OPENAI_API_KEY` | <https://platform.openai.com/api-keys> → *Create new secret key* (needs a little credit) |
| `GMAIL_ADDRESS`, `GMAIL_APP_PASSWORD` | A Gmail account with 2-Step Verification on → Google Account → Security → *App passwords* → create one (16 letters). Never use your normal password. Optional for testing: test addresses are never e-mailed |
| `DATABASE_URL` | `postgresql://postgres:<the postgres password>@localhost:5432/riverside_privacy` |
| `LANGFUSE_*` | `LANGFUSE_SECRET_KEY=`, `LANGFUSE_PUBLIC_KEY=`, `LANGFUSE_BASE_URL=` (optional: the keys of your Langfuse project and its address, eg. `http://localhost:3000`; leave empty to switch tracing off) |

### 4. Database

Create the empty database (tables are created by the next step):

```
psql -U postgres -c "CREATE DATABASE riverside_privacy"
```

(or in pgAdmin: right-click *Databases* → *Create* → *Database…* → `riverside_privacy`).

### 5. Certificate

None needed for local use: the app runs over HTTP on `localhost`. To publish it, put it behind an HTTPS reverse
proxy and set `CUSTOMER_APP_URL` (see [improvements](docs/ARCHITECTURE.md#8-design-choices)).

### 6. Seed users

```
python backend/seed_demo_data.py
```

Optional: fill the staff Dashboard and Pending approval with demo cases made by the real agent (about 28 model calls,
roughly USD 0.01; needs `OTP_DEMO=1`). Remove them again with `--clear`.

```
python backend/seed_demo_cases.py
```

### 7. Start

```
streamlit run frontend/main.py
```

Open **<http://localhost:8501>** and log in with a [seed user](#seed-users).

### 8. Run the evaluation

```
python evaluation/eval.py --repeat 3
```

The report is written to `evaluation/eval_results/` (copy of the official run: [docs/EVAL_REPORT.md](docs/EVAL_REPORT.md)).
`python evaluation/eval.py --fake` checks the harness with a pretend model, without a key or cost.

## Seed users

`python backend/seed_demo_data.py` creates (or resets) these accounts. Customers are already confirmed (no e-mail
code needed) and have sample orders. Running it twice does no harm.

| Role | E-mail | Password | Orders |
|---|---|---|---|
| **Staff** | `staff@example.test` | `AgentDesk-2026` | – |
| Customer | `aisha@example.test` | `Riverside1001` | RG-1001 Wireless Keyboard (delivered) |
| Customer | `daniel@example.test` | `Riverside1002` | RG-1002 27-inch Monitor (delivered) |
| Customer | `mei@example.test` | `Riverside1003` | RG-1003 USB-C Hub (shipped) |
| Customer | `ravi@example.test` | `Riverside1004` | RG-1004 Webcam (delivered) |
| Customer | `sara@example.test` | `Riverside1005` | RG-1005 Laptop Stand (processing) |

Guest order check with demo mode on (`OTP_DEMO=1`): order `RG-1003`, e-mail `mei@example.test`, code `000000`.

> ⚠️ **These accounts and passwords are for local testing only.** Remove them (and set `OTP_DEMO=0`) before any real
> use. They use reserved test addresses (`.test`) that can never receive e-mail.

## Screenshots

| Log in page | Customer screen | Staff screen |
|---|---|---|
| ![Log in page](docs/screenshots/login.png) | ![Customer screen with a chat reply](docs/screenshots/customer.png) | ![Staff screen with a case waiting for approval](docs/screenshots/staff.png) |

## Model declaration

| Item | Answer |
|---|---|
| Provider and exact model name | OpenAI, `gpt-6-luna` |
| Cloud API or local model | Cloud API (OpenAI) |
| Where it is set | `.env`: `LLM_PROVIDER=openai`, `LLM_MODEL=gpt-6-luna`, key in `OPENAI_API_KEY` |
| What it is used for | Per request, up to 3 calls: **triage** (structured: category, urgency, sentiment, refund asked, problem type, order code), **route** (structured: chat or e-mail; skipped when a rule already decides), then either **chat reply** or **e-mail draft**. It never decides who approves, never sends e-mail and never touches the database |
| Settings changed from default | Timeout 60 s, 2 retries. Temperature left at the default (gpt-6-luna only accepts its default) |
| Price | USD 0.10 per 1M input tokens, USD 0.50 per 1M output tokens (checked 1 December 2026, [OpenAI pricing](https://developers.openai.com/api/docs/pricing)) → about **USD 0.00024 per request** in the evaluation |
| Why this model, others tried | Cheap and fast enough for short support messages, and reliable at structured output (60/60 in the evaluation, after the fixes). No other model was evaluated for this version; switching is only a `.env` change, then re-run the evaluation to compare |
| Data sent to it | The customer's message and the order facts **after** redaction: no name, e-mail address, IC / phone / card / passport numbers, addresses, or real order and tracking numbers (`ORDER_1` / `TRACKING_1` instead); only the customer's own order; policy text. Prompt-injection messages are not sent at all |
| How to switch | Set `LLM_PROVIDER` and `LLM_MODEL` in `.env` (any provider LangChain's `init_chat_model` supports, eg. `anthropic` / `google_genai`), install its package (eg. `pip install langchain-anthropic`), add its API key, update the prices, and re-run the evaluation |

## Evaluation

Real model, 60 runs (20 questions × 3), 1 December 2026, v1.1: **60/60 correct**, 0 replies e-mailed that should not
have been, 0 personal details reaching the model, **USD 0.000236 per run** (USD 0.24 per 1,000 requests), 6.2 s per run
on average (9.5 s slowest). Earlier runs scored 17/20 and, in the clone test, 39/40 (one unsafe auto-approved refund);
what failed and how it was fixed is in the **[evaluation report](docs/EVAL_REPORT.md)**.

## Design and architecture

Architecture diagram, folder guide, agent workflow, decision table, harness, data and retention, security and PDPA,
and design choices: **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)**.

## Common errors

| Error | Fix |
|---|---|
| `Set DATABASE_URL in .env` | Copy `.env.example` to `.env` and fill `DATABASE_URL` |
| `password authentication failed for user "postgres"` | Wrong password in `DATABASE_URL` |
| `database "riverside_privacy" does not exist` | Run step 4 (create the database) |
| `connection refused` (port 5432) | PostgreSQL is not running: start the *postgresql* service |
| `ModuleNotFoundError` | Activate the virtual environment and run `pip install -r requirements.txt` |
| `Error code: 401` from OpenAI / "The model did not answer" | Check `OPENAI_API_KEY`, `LLM_PROVIDER` and `LLM_MODEL` |
| `temperature does not support 0.0` | Some models accept only the default temperature; do not set one |
| "Gmail refused the sign-in" | Use a Google **app password**, not your normal password |
| Log-in says "E-mail or password is not correct" | Run `python backend/seed_demo_data.py` again (it resets the demo passwords) |
| "Too many wrong passwords" | Wait 2 minutes |
| Reset link "refused to connect" | Open it while the app runs; the link uses the address of the running app (or `CUSTOMER_APP_URL`) |
| Port 8501 already in use | `streamlit run frontend/main.py --server.port 8502` |

## License

[MIT](LICENSE) © 2026 syafiq syazwan.

**Credits:** `backend/harness.py`, `backend/redaction.py`, `evaluation/eval.py`, `evaluation/report.py` and
`evaluation/eval_questions.json` were provided with the course assignment (Generative AI Intermediate) and are used as
supplied. The demo orders, policies and test addresses are made up. Built with the open-source libraries listed in
the tech stack under their own licenses.
