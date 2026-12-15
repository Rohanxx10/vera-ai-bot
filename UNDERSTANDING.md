# UNDERSTANDING.md — magicpin "Vera" challenge (Step 0, read-only)

Sources: CB=challenge-brief.md, TB=challenge-testing-brief.md, AX=examples/api-call-examples.md, CS=case-studies.md, ED=engagement-design.md, ER=engagement-research.md, JS=judge_simulator.py, GD=dataset/generate_dataset.py. `file:N` = line. **V**=VERIFIED, **A**=ASSUMED, **U**=UNKNOWN.
Ran: `generate_dataset.py --seed-dir . --out <new folder>` → 5 categories, 50 merchants, 200 customers, 100 triggers, `test_pairs.json` (30). md5 of every original file identical before/after (V). Not run: judge_simulator.py (needs LLM key; none in this environment; FastAPI not installed yet).

## A. Requirements matrix
| Item | Requirement | Label |
|---|---|---|
| Deliverables | `bot.py` with `compose(category, merchant, trigger, customer)`→`{body,cta,send_as,suppression_key,rationale}`, <30s, temp 0 (CB:272-281); `submission.jsonl`, 30 lines `{test_id,body,cta,send_as,suppression_key,rationale}` (CB:283-287); README ≤1 page (CB:289); `conversation_handlers.respond()` optional tiebreaker (CB:293-303) | V |
| Hosting | Public URL serving `/v1/*`, submitted via portal (TB:341-352). Portal/host: not specified | V / U |
| `POST /v1/context` | In `{scope,context_id,version,payload,delivered_at}`; 200 `{accepted,ack_id,stored_at}`; 409 `{accepted:false,reason:"stale_version",current_version}`; 400 `{accepted:false,reason:"invalid_scope",details}`; ≤500 KB (TB:35-68,333) | V |
| `POST /v1/tick` | In `{now,available_triggers[]}`; out `{actions:[{conversation_id,merchant_id,customer_id,send_as,trigger_id,template_name,template_params,body,cta,suppression_key,rationale}]}`; empty list OK; ≤20 actions; one action per (merchant_id, conversation_id) per tick; new conversation_id each time (TB:70-109,333,536). Missing any of conversation_id/send_as/trigger_id/cta/suppression_key/rationale = malformed, -2 (AX:554) | V |
| `POST /v1/reply` | In `{conversation_id,merchant_id,customer_id,from_role,message,received_at,turn_number}`; out `{action:"send",body,cta,rationale}` / `{action:"wait",wait_seconds,rationale}` / `{action:"end",rationale}`; empty send body = malformed (TB:111-148,478) | V |
| `GET /v1/healthz`, `/v1/metadata` | `{status,uptime_seconds,contexts_loaded{category,merchant,customer,trigger}}`; `{team_name,team_members,model,approach,contact_email,version,submitted_at}`. 3 healthz fails = offline, -10 (TB:150-172,475) | V |
| `/v1/teardown` | "optional"; wipe state (TB:489) | V |
| Message rules | First outbound via template (CB:216); one CTA, last (CB:218,420); no fabrication (CB:223); match `identity.languages` (TB:541); no re-intro, no verbatim repeat (CB:424-426, TB:480) | V |
| `cta` / `send_as` values | `send_as`: `vera` / `merchant_on_behalf`. cta seen only in examples: `open_ended`, `binary_yes_no`, `multi_choice_slot`, `binary_confirm_cancel`, `none`. Full enum | V / U |
| Scoring | 5 dims ×10 (CB:311-317); adaptation bonus ≤+5/dim; replay ≤+30 (top 10 only); ops penalty ≤-20 (TB:314-320). Penalties: timeout -1, malformed -2, repeat -2, URL -3 (AX:570), fabrication -2 (JS:476) | V |
| Replays | auto-reply ×4 identical; intent switch ("ok let's do it"); hostile then off-topic (GST) (TB:304-312) | V |
| Limits | 10 req/s; 30 s/call; 20 actions/tick (TB:326-335) | V |

## B. Real dataset keys
- **Category**: `slug, display_name, voice{tone,register,code_mix,vocab_allowed,vocab_taboo,salutation_examples,tone_examples}, offer_catalog[{id,title,value,audience,type}], peer_stats{…avg_ctr, avg_rating…; extra keys differ per category}, digest[{id,kind,title,source,summary,actionable[,trial_n,patient_segment]}], patient_content_library, seasonal_beats[{month_range,note}], trend_signals[{query,delta_yoy,segment_age,skew}], regulatory_authorities, professional_journals`. Taboo key is **`vocab_taboo`** (data, AX:70, JS:509).
- **Merchant**: `merchant_id, category_slug, identity{name,city,locality,place_id,verified,languages,owner_first_name,established_year}, subscription{status,plan,days_remaining,renewed_at,days_since_expiry}, performance{window_days,views,calls,directions,ctr,leads,delta_7d{views_pct,calls_pct,ctr_pct}}, offers[{id,title,status,started|ended}], conversation_history[{ts,from,body,engagement}], customer_aggregate{varies}, signals[str], review_themes[…]` (`review_themes` is not in the briefs). Generated merchants: 43/50 have empty `offers`, 40/50 empty `signals` (GD:157-161).
- **Customer**: `customer_id, merchant_id, identity{name,phone_redacted,language_pref,age_band,senior_citizen}, relationship{first_visit,last_visit,visits_total,services_received,lifetime_value,…}, state∈{new,active,lapsed_soft,lapsed_hard,(churned in generator)}, preferences{channel,reminder_opt_in,preferred_slots,…}, consent{opted_in_at,scope[]}`. **No opt-out field**; closest is `preferences.reminder_opt_in` (false for 32/200). 17 distinct consent scopes; 186/200 customers have only `["promotional_offers"]`. `language_pref` values: `en, english, hi, hi-en mix, kn-en mix, ta-en mix, te-en mix`.
- **Trigger**: `id, scope, kind, source, merchant_id, customer_id, payload, urgency, suppression_key, expires_at`. 26 kinds: active_planning_intent, appointment_tomorrow, category_seasonal, cde_opportunity, chronic_refill_due, competitor_opened, curious_ask_due, customer_lapsed_hard, customer_lapsed_soft, dormant_with_vera, festival_upcoming, gbp_unverified, ipl_match_today, milestone_reached, perf_dip, perf_spike, recall_due, regulation_change, renewal_due, research_digest, review_theme_emerged, seasonal_perf_dip, supply_alert, trial_followup, wedding_package_followup, winback_eligible. **75/100 triggers carry only `payload:{placeholder:true,metric_or_topic:kind}`** (GD:239); only the 25 seeds have real payloads.
- **Test pairs**: `{test_id,trigger_id,merchant_id,customer_id}`; 18 kinds covered; **13/30 have placeholder payloads**; 8 kinds absent (renewal_due, research_digest, review_theme_emerged, seasonal_perf_dip, supply_alert, trial_followup, wedding_package_followup, winback_eligible) because the generator takes 2 per kind alphabetically and stops at 30 (GD:267-282).
- Data oddities (V): trigger slot labels disagree with their ISO dates ("Wed 5 Nov" = 2026-11-05 is a Thursday; "Sat 3 May" = 2026-05-03 is a Sunday); Priya `last_visit 2026-05-12` is after the example "now" of 2026-04-26.

## C. Contradictions and how the bot handles both
| # | Conflict | Handling |
|---|---|---|
| 1 | **What is submitted**: CB §7 = `bot.py`+jsonl+README; TB §6/§12 = live URL | Build both from one codebase (`bot.py` exposes `compose()` and `app`). Confirm (Q1) |
| 2 | **merchant_id location**: CB:259 `payload.merchant_id`; TB:249, AX:180 and 25/25 seed triggers: top level | Read top level, fall back to `payload`; same for customer_id |
| 3 | **Digest inline vs id**: CB:156-162 inline `top_item{}`; TB:253, AX, seeds: `top_item_id` (also `digest_item_id`, `alert_id`, all resolve to category digest ids) | Use inline dict if present; else resolve any of the 3 id keys in `category.digest`; unresolved = no anchor |
| 4 | **Same version re-pushed**: TB:51 "no-op"; AX:124-131 returns 409 stale_version | No state change, respond 409 with current_version (A: matches AX and TB skeleton `>=`, TB:399) |
| 5 | **How the 30 pairs are used**: CB:261 says all must produce a message; TB never mentions them; JS ignores `test_pairs.json`, loads seeds only, pushes 5 categories + 5 merchants + no customers, ticks first 3 seed triggers (JS:646,660-664) | Offline `compose()` for the 30; live bot driven only by `available_triggers`. Real use by judge: U |
| 6 | **URLs**: CB:219 allowed; AX:564-570 hard fail -3 | Emit no URLs |
| 7 | **Timeouts**: TB 30 s vs AX:607-613 table 10 s tick/reply, 5 s context, 2 s healthz; JS uses 15 s | Internal budget ≈8 s tick, ≈8 s reply |
| 8 | **Rubric**: CB "trigger relevance" vs JS "decision_quality" (parser accepts both, JS:555) | Optimize for both: explicit why-now, sensible decision |
| 9 | **Taboo key** `taboos` (TB:186) vs `vocab_taboo` (data) | Accept both |
| 10 | **Clock**: triggers expire 2026-04 to 2026-12; JS sends wall-clock `utcnow()` as `now` (JS:426). Verified: against today's clock 24/25 seed triggers are expired (99/100 overall); against 2026-04-26 0/100 | Gate uses tick `now`. Consequence: unmodified simulator would yield no actions (Q2) |
| 11 | Warmup counts: TB:270-276 says 255 contexts, 0 triggers; JS pushes fewer | Count by scope, no hard-coded totals |

## D. "Action needed?"
| Work item | Verdict | Reason |
|---|---|---|
| 5 endpoints, store, versioning, healthz counts | NEEDED | TB §2 |
| Selector (table-driven by kind + generic fallback, not 26 code paths) | NEEDED | CB:220 anchor rule; 26 kinds incl. unseen ones |
| Gate: expiry, suppression_key dedup, conversation opt-out | NEEDED | ED:94-95, AX:324 |
| Gate: consent-scope check | OPTIONAL | Docs define the field (CB:184) but no rule mapping scope to message type (Q3) |
| Composer (LLM) + deterministic fallback | NEEDED | CB:276 "any LLM"; 30 s limit, malformed penalties |
| Output cache by input hash | OPTIONAL | Docs ask only temp 0 (CB:276) |
| Validator: numbers/names/sources in context, no URLs, taboos, one CTA, language, no repeat, no re-intro | NEEDED | CB:223,420-426, TB:480, JS:476 |
| Validator: "neutral wording" rules beyond category taboos | OPTIONAL | Your rule; docs only mention no-guilt for gyms (CS:226) |
| Reply handling: auto-reply, intent, opt-out/hostile, not-interested, wait, off-topic; works for unseen conversation_ids (JS:694,727,765) | NEEDED | TB §2.3, §4 Phase 4, AX §2.5-2.7, §4 |
| LLM for open questions in replies | OPTIONAL | Rules cover all documented replay cases |
| Per-turn language switch (Hindi/English) | OPTIONAL | CB §12 extra credit; you asked for it; cheap |
| `template_name`/`template_params` in actions | NEEDED | In every documented action; CB:216 |
| `submission.jsonl`, README, `compose()` | NEEDED | CB §7 (pending Q1) |
| `conversation_handlers.py` wrapper | OPTIONAL | CB:293 tiebreaker; thin wrapper over reply module |
| `/v1/teardown` | OPTIONAL | TB:489 "optional" |
| Deploy files, curl smoke test, tests | NEEDED (deploy) / OPTIONAL (smoke) | Public URL required; smoke test is your request |
| DB/Redis/queues, embeddings/retrieval, multi-worker, auth, cadence planning, prompt A/B | NOT NEEDED | TB:368 in-memory fine; CB:449 optional; ER:134 no auth |

## E. Open questions (design-changing only)
1. **Submission form**: is the graded artifact the live URL, `bot.py`+`submission.jsonl`, or both? I plan both.
2. **Expiry clock**: gate on tick `now` (docs-consistent)? Then I test the simulator via a *copy* that sends simulated time, since the original sends wall-clock and would see 24/25 seed triggers expired.
3. **Consent rule**: docs give no scope→message-type map. 186/200 customers only have `promotional_offers`, so a strict check blocks 6 of the 9 customer-scope test pairs. Proposal: send if `consent.scope` is non-empty and `reminder_opt_in != false`, no per-kind map. OK, or give me the rule?
4. **Placeholder triggers (13/30 test pairs)**: "no verifiable anchor → no send" yields nothing, but `submission.jsonl` needs 30 lines. Proposal: `compose()` falls back to a merchant/category fact (e.g. CTR vs peer) and the rationale says the payload was empty; the live tick gate still returns no action. OK?
5. **LLM provider/model and key**: none present here. Which provider and env var name should I wire in? Until then I can only run the fallback path and cannot claim any judge score.

**STOPPED. No bot code written. Waiting for your "go" and answers to Q1-Q5.**
