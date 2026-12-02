# CODEX PROMPTS (final version, replaces the old file)

How to use: in Codex, send `Do step N from CODEX_PROMPTS.md.` one step at a time.
After each step: run the tests, run `streamlit run app.py`, check the result, then `commit this with a short message`.
Every step starts by re-reading AGENTS.md, PRD.md, CONTEXT.md, TRAP_LOG.md and DECK_SUMMARY.md.

Effort: L = low, M = medium, H = high.

---

## PHASE A: FOUNDATION

### Step 0: Setup (M)
Add DECK_SUMMARY.md to the reading list in AGENTS.md. Set up a Python virtual environment, create requirements.txt (streamlit, pandas, openpyxl, python-docx, python-pptx, pdfplumber, openai, pydantic, pytest, scikit-learn, scipy, matplotlib, plotly), install it and run `python -m pytest -q`. Append these traps to TRAP_LOG.md:
- T16: Tecnomania RFQ dates (submission 11 Sep 2026, award 6 Nov 2026, start 1 Jan 2027) may already be in the past relative to today. The copilot must compare every document date with today's date and flag deadlines that have passed or are close.
- T17: Volumes arrive in different units (per year for Tecnomania, per day for Pink Papaya). Always normalise to daily serviceable volume using 365 days (7/7 delivery) and show the conversion.
- T18: No incumbent price is given in either case, so "price vs incumbent" is an assumption. Win probability must be shown as a sensitivity across premiums of 0.0%, 5.0%, 10.0%, 15.0% and 20.0%.
Confirm the 5 tests pass. Change nothing else.

### Step 1: EDA, professor's framework (M)
Create analysis/eda.ipynb on data/raw/Historical_Opportunities.xlsx (sheet "Historical Opportunities"):
- Categorical columns: value_counts(normalize=True), then chi-square vs Outcome.
- Numerical columns: describe(), histogram and box plot by Outcome, Shapiro normality test, then t-test if normal or Mann-Whitney if not.
- Kruskal-Wallis for variables with 3+ groups (e.g. price vs incumbent by lost reason, margin by industry).
- Two scatter plots coloured by Outcome: geo fit vs price vs incumbent; serviceable volume vs margin.
- Check the 20-rows-per-column rule and explain the choice of classification (logistic regression).
Save plots to analysis/figures/ and write findings to analysis/EDA_FINDINGS.md.

### Step 2: LLM client (M)
Create .streamlit/secrets.toml with OPENAI_API_KEY = "PASTE_KEY_HERE" and add it to .gitignore. Create copilot/llm.py: one function that calls the OpenAI API with a Pydantic schema (structured outputs), temperature 0, retries on error, and caches every response to data/cache/ keyed by a hash of the input, so the same document never costs twice and demos are repeatable. Read the key from st.secrets or the environment.

### Step 3: App skeleton (M)
Streamlit app.py with a sidebar (upload files, or "Load demo: Tecnomania" / "Load demo: Pink Papaya") and tabs: Decision, Profile & Contradictions, Feasibility, Pricing, Win Probability, Risk, Strategy & Follow-ups, Client Deck, Sources, Pipeline, Backtest & EDA. Clean Amazon-style look (white, dark navy, orange accents). Each tab shows a placeholder until its step is built.

---

## PHASE B: UNDERSTAND THE OPPORTUNITY

### Step 4: Ingest (M)
copilot/ingest.py turns docx, pptx, xlsx, csv, pdf, txt, md and eml into chunks {doc, section, text, date_if_any}. Keep tables as tables. Multiple files can make up one opportunity. Test on both opportunity files.

### Step 5: Extract (H)
copilot/extract.py: one LLM call with a strict OpportunityProfile schema: company, industry, sector match to the historical dataset's 12 industries, daily_volume_total (normalised, show conversion), geo_split by region, weight_mix, dimension_mix, b2b_share, returns_share, needs_returns, needs_pudo, needs_weekend, needs_international, peak_multiplier, pain_points (mapped to the dataset's 8 pain categories) with severity 1 to 5, decision makers and their positions, deadlines and dates, contract length, payment terms, liability terms, premium needs (proof of delivery, high value). Every field has value, source_doc, source_section, quote, confidence, and status in {stated, derived, assumption, missing}. Tables that do not sum to 100.0% are reported, not silently fixed.

### Step 6: Reconcile (H)
copilot/reconcile.py: a second LLM pass that lists contradictions between sources (who said what, where, when), chooses a position with a reason, and turns each one into a follow-up question. Also, in code: check tables that do not sum to 100.0%, compare all dates with today (T16), and flag figures that look internally inconsistent (e.g. Black Friday 6.0% vs 5x baseline). Tests: must find the France disagreement (Lucia vs Marta), the 110.0% weight table, the FY2025 vs 2027 volume conflict and the passed RFQ dates.

---

## PHASE C: THE NUMBERS (code, not LLM)

### Step 7: Feasibility, pricing and rate card (H)
Wire copilot/feasibility.py and copilot/pricing.py to the profile.
- Declared-to-serviceable waterfall chart (geography, over 15 kg, over 80x80x60, B2B, returns), with low/high range where overlap is unknown.
- Three scenarios (aggressive 13.0%, balanced 17.0%, conservative 21.0%) with guardrail status, annual revenue, contribution and total contract value over the contract length.
- Margin-at-risk check: the real margin if someone prices on declared instead of serviceable volume.
- Client rate card: price per weight band (the client's bands where given, else the workbook's), for Peninsula and Balearics (x1.35), excluded cells marked "not served" with the reason. Premium add-ons OTP +€0.35 and SOD +€0.10 as separate lines. Optional volume discount tiers that never break the 13.0% floor.
- Pricing message: "all included, no fuel, peak or weekend surcharges".

### Step 8: Win probability (M)
Wire copilot/win_model.py. Show the probability, a sensitivity table across price premiums 0.0% to 20.0% (T18), a "price premium above 15.0%" warning, the top drivers with their direction, and the 10 most similar historical deals (by industry, geo fit, pain, volume) with outcomes and lost reasons. Backtest tab: 5-fold cross-validated AUC and accuracy, calibration table, and the EDA figures from step 1. State plainly that AUC is about 69.0%.

### Step 9: Opportunity score (M)
copilot/scoring.py: 0 to 100 = 30.0% serviceable revenue (log-scaled vs the historical distribution) + 25.0% win probability + 25.0% margin headroom above 13.0% + 20.0% service fit (share of requested scope we can serve). Show the breakdown as a bar.

### Step 10: Risk score (H)
copilot/risk.py: rule-based risk score 0 to 100 (higher = riskier) with three sub-scores. Operational: out-of-scope share, peak multiplier, oversized share, no capacity data. Commercial: competitive intensity, price premium above 15.0%, conflicting stakeholders, number of contradictions, passed deadlines. Financial: margin headroom vs 13.0% and 9.0%, payment terms over 30 days, liability above LOTT, client cash risk, share of profile fields that are assumptions. Every rule shows its reason and source. Gauge with Low / Medium / High. Tests for both cases.

---

## PHASE D: THE DECISION AND THE DELIVERABLES

### Step 11: Decision and strategy (H)
copilot/strategist.py. The LLM receives ONLY the JSON from steps 5 to 10 and writes:
- Verdict: GO / GO PARTIAL (name the lot) / NURTURE / NO-GO, with the three main reasons. Code enforces: margin below 9.0% is always NO-GO.
- Executive summary (5 lines max), risk assessment narrative, commercial strategy and positioning, negotiation plan per pricing scenario (when to use it, what to concede, walk-away point).
- Follow-up actions ranked by importance, plus a ready-to-send client email with the open questions.
- A validator rejects any number in the text that is not in the input JSON; on failure, regenerate.
The Decision tab shows the verdict card at the top: verdict, opportunity score, win probability, risk level, recommended scenario.

### Step 12: Human in the loop (M)
In the Profile tab, every assumption is editable (volume, geo split, weight mix, price premium, etc.). Editing recalculates feasibility, pricing, win probability, scores and the verdict instantly. Show a "changed by BD" badge and keep a change log.

### Step 13: Sources (M)
Sources tab listing: each challenge document used and which sections; every claim with its quote; the historical deal IDs used as comparables; every assumption; the model and its accuracy; any external reference. Each output in other tabs links to its sources.

### Step 14: Client deck (H)
copilot/deck.py with python-pptx, 10 to 12 slides tailored to the opportunity: title, their challenge in their own words, what success looks like for them, proposed solution and scope (clearly stating what is excluded and the alternative), why Amazon Shipping (98.7% accuracy, 7/7, up to 5 attempts, 7-day claims, OTP/SOD/POUD, all-included pricing, peak performance), how we fix their pain points one by one, pricing approach and rate card summary, implementation plan (integration, pilot, ramp-up, peak readiness), service governance and KPIs, next steps. Professional design, charts where useful. NEVER include internal margins, win probability or risk score. Also export a PDF version if possible.

---

## PHASE E: PROVE IT AND SHIP IT

### Step 15: Trap tests and a third case (H)
tests/test_traps.py: one test per trap in TRAP_LOG.md that can be tested automatically. Create data/samples/opportunity3_beauty.txt: a made-up email thread from a cosmetics brand (about 1,500 parcels/day, 10.0% Portugal, 5.0% Canary Islands, wants lockers, some aerosols, price is their main pain, two contacts disagree on volume). Run the full pipeline on it and test that it flags Portugal, Canary Islands, PUDO, the volume conflict and the price-pain risk, with nothing hard-coded.

### Step 16: Pipeline (M)
Pipeline tab: every analysed opportunity in session state, ranked by expected contribution = serviceable annual revenue x win probability x balanced margin. Table with verdict, opportunity score, risk level, revenue, win probability, main risk and next action, plus a short LLM explanation of the ranking using only those numbers.

### Step 17: Demo mode and deploy prep (M)
Pre-compute and save full results for both demo cases in data/cache so the demo buttons work instantly even if the API is slow or down. Add a loading progress bar showing each agent step. Make sure the app runs on Streamlit Community Cloud (requirements, no local paths, secrets from st.secrets).

### Step 18: Polish (M)
Consistent design, readable numbers (EUR, thousands separators, %), short help text on each tab, no errors on empty uploads, mobile-friendly layout check. Add an "About / How it works" section with the architecture diagram (ingest, extract, reconcile, feasibility, pricing, win model, scoring, risk, strategist, deck).

### Step 19: Submission materials (H)
Write docs/PROJECT_DOCUMENT.md and export to PDF: problem, users, value proposition, solution, architecture and AI stack, EDA and model (with figures and accuracy), how traps are handled, results for both cases, limitations and responsible AI, next steps. Write docs/SUBMISSION_FORM.md with short answers for: value proposition, Amazon problem solved, description, AI solution, AI stack, MVP link, group number and members. Write docs/PITCH_30S.md: a 30-second script (about 75 words) with problem, solution, one proof number, impact.

### Step 20: Final QA (H)
Run both demo cases and the third case end to end. Compare against the expected results below and list any differences. Check all 9 required outputs appear for each case. Run all tests. Fix anything that fails without changing the pricing or feasibility rules.

---

## EXPECTED RESULTS (for tests and QA)

Lead with one base-case win probability, opportunity score and risk score per case. Show low/high figures underneath as sensitivity. Use cited inputs first. For unconfirmed win inputs use the historical median for numeric inputs and the most frequent response for binary inputs, except when the source supports a specific planning assumption such as a likely weekend need. State the inputs and follow-up questions. Risk uses the corresponding base-case inputs or the midpoint of unresolved rule points. An opportunity score can still display when pricing evidence is absent, with zero base points for unsupported financial components and their full point scale in sensitivity.

Tecnomania
- Geo fit 84.0% (80.0% Peninsula and 4.0% Balearics). Not served: Portugal 14.0%, Canary/Ceuta/Melilla 2.0%.
- Base-case serviceable volume 5,398 parcels/day, with sensitivity 5,111–5,685 parcels/day, or about 63.9%–71.1% of declared. Tier 4000+.
- Excluded: over 15 kg, XL above 80x80x60, B2B pallets, returns 8.5%, pickup-point fallback.
- At 1.16 USD per EUR, blended cost €1.17 and prices €1.35 / €1.41 / €1.49. At the base volume, annual revenue is about €2.66M / €2.79M / €2.93M.
- Base-case win probability 49.3% (sensitivity 28.2%–69.7%). Eligible-lot what-if 71.9% (50.9%–85.8%), conditional on split-award acceptance.
- Base-case opportunity score 59/100 (52–65/100). As of 2 December 2026, base risk 55/100, Medium (44–72/100). Verdict GO PARTIAL for eligible Peninsula and Balearics B2C if the tender remains open. Deadline-driven risk changes with the evaluation date.

Pink Papaya
- Start from 3,800 parcels/day and 76.0% reported Spain. France 18.0%, Italy 5.0% and Portugal 1.0% remain outside the offer. Canary share is unknown. The base case reserves 2.0% of Spanish volume for unverified postcodes and models the remainder as Peninsula for costing. Covered geography is 74.5% (sensitivity 0.0%–76.0%).
- The 11 June email reports “90% of what we ship is apparel and accessories” and “most of it well under 2kg.” The indicative mix assumes 80.0% at 0–1 kg, 10.0% at 1–2 kg and 10.0% heavier home parcels at 2–15 kg. It assumes eligible carton sizes and forward B2C for modeled parcels. Ask for the measured postcode, weight and dimension split, B2B share and returns requirements before giving a client rate.
- **INDICATIVE, based on assumptions.** Base-case serviceable volume 2,830 parcels/day (0–2,888 parcels/day sensitivity). Use tier `2001-3000`, blended cost €1.16 and scenario prices €1.33 / €1.39 / €1.47. Base-case annual revenue €1,373,824 / €1,439,932 / €1,513,272. Firm client rates remain pending verification.
- Pricing displays the 0.75–1 kg wrong-tier example by default. A 21.0% target on 3,800 parcels/day (`3001-4000`) produces a €1.22 quote. The unit cost at 2,830 parcels/day (`2001-3000`) leaves 8.4% real margin, **AUTO NO-GO** for that example. The example uses one band and leaves the Spain qualification verdict unchanged.
- Base-case win probability 55.6% (3.5%–75.6%), including the cited likely weekend need. Ask which weekend pickups, parcel handovers or deliveries are required. Base opportunity score 53/100 (1–71/100). Base risk 50/100, Medium (34–89/100). Verdict GO to qualify a Spain-first offer.

Bruma & Sal Cosmetics (third case)
- Reconcile 1,200 vs 1,500 to the dispatch estimate of 1,500 parcels/day. Base case 1,275 serviceable parcels/day, tier `1201-1500`, and €1.77 / €1.85 / €1.95 per parcel. Exclude Portugal, Canary Islands and lockers. Aerosol classification remains a follow-up.
- Base-case win probability 23.8% (17.1%–40.0%), opportunity score 39/100 (37–43/100), and risk 38/100, Medium (13–68/100). Verdict GO PARTIAL for eligible Peninsula B2C in the structured QA fixture. Price pain remains flagged.

Pipeline ranks by base-case expected annual contribution. With both demos, Tecnomania ranks first at €233,853 and Pink Papaya second at €136,173, marked indicative. Adding the third QA case puts it third at €34,897.
