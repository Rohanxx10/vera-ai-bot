# Vera bot: magicpin AI Challenge

**Approach.** One FastAPI process, in-memory state, one worker. Per trigger the bot runs a fixed pipeline:
`store` (versioned contexts) → `gate` (deterministic send rules) → `selector` (picks ONE anchor fact per trigger kind; unknown kinds use a generic playbook) → `composer` (Groq LLM writes from that anchor, temperature 0, strict JSON) → `validator` (deterministic; the LLM cannot override it) → one retry with the rejection reasons → deterministic template fallback. CTA type, `send_as`, `suppression_key` and `rationale` are built by code from the anchor, so the rationale is true by construction. Replies are rules first (opt-out, not-interested, auto-reply, asks-for-time, clear intent, off-topic, slot pick); the LLM is used only for open questions and is validated the same way.

**Gate (tick time).** Valid trigger; not expired against the tick's `now`; customer consent list non-empty and `reminder_opt_in` not false; recipient not opted out; `suppression_key` unused; a trigger-derived anchor fact exists. Otherwise no action; the reason goes to an internal skip log.

**Validator.** Every number, price, date, name and source in the body must exist in the supplied contexts; no URLs; category `vocab_taboo` absent; one CTA, last; language matches the merchant/customer preference; not a repeat; no re-introduction after the first message; neutral customer wording; the anchor fact (and digest source, if any) must appear.

**Run.** `pip install -r requirements.txt`, set `GROQ_API_KEY` (and optionally `GROQ_MODEL`), then `uvicorn bot:app --host 0.0.0.0 --port 8080 --workers 1`. Check with `./smoke_test.sh http://localhost:8080`. Tests: `pip install -r requirements-dev.txt && pytest`. Endpoints: healthz, metadata, context, tick, reply, plus optional teardown. Submission: `python tools/make_submission.py --data <folder written by generate_dataset.py>`. Offline contract: `from bot import compose`.

**Tradeoffs.** Restraint over volume: triggers whose payload carries no detail are skipped live (set `LIVE_PLACEHOLDER_FALLBACK=1` to send from merchant/customer facts instead). Strict validation sometimes discards a good LLM draft for the plainer template. Re-pushing an already-stored version returns 409 and changes nothing. Tick returns whatever finished inside the time budget (default 8 s); unfinished triggers are not consumed and are retried next tick. At most 20 actions per tick, highest urgency first.

**Limits (known).**
- The Groq call is written to the OpenAI-compatible API and tested only against a mock server; it has not been run against live Groq. The default model name is an assumption (override with `GROQ_MODEL`).
- Regional mixes other than Hindi-English (Kannada, Tamil, Telugu) are written in English.
- Consent: the docs give no scope-to-message-type map, so the gate checks "has consent and reminders not switched off", not per-kind scopes.
- Opt-out by a merchant suppresses all later triggers for that merchant for the life of the process; state is lost on restart (no database by design).
- Many seed and generated triggers carry only a placeholder payload; trigger slot labels in the data (for example "Wed 5 Nov") do not match their ISO dates, and the bot repeats the labels as given.
- Judge scores were not measured: no judge LLM key was available.
