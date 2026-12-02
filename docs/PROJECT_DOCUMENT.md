# Amazon Shipping Enterprise Opportunity Copilot

IE Industry Challenge 2026  
Project document · Group 2 · 2 December 2026  
Academic exercise, fictional data

### A decision pack built from the opportunity’s evidence

An enterprise tender can describe a single headline parcel volume while mixing supported home delivery with international lanes, returns and oversized parcels. Pricing the headline volume can put the deal in the wrong cost tier and erode contribution. The Copilot reconciles the evidence, sizes the serviceable parcel range and prepares a recommendation the business developer can explain to leadership.

### Problem and users

The primary user is an Amazon Shipping Enterprise Business Developer preparing a bid or a qualification decision. Pricing and Finance review the economics, Operations reviews the service and capacity assumptions, and commercial leadership reviews the proposed scope and decision. The challenge describes business developers spending 30.0% to 40.0% of their time reconciling fragmented opportunity information. The prototype targets that work before bid approval. [Challenge summary, slide 3](../DECK_SUMMARY.md)

### Value proposition

Create a traceable decision pack from tender documents, CRM notes, emails and spreadsheets. A BD can see which parcels qualify, what the eligible scope costs and which questions could change the decision. Every scenario can be traced to the tender, the commercial assumptions and the internal service rules. The same analysis prepares an editable client proposal around the supported scope.

### What the prototype demonstrates

| Opportunity | Decision supported |
|---|---|
| Tecnomania | Pursue a conditional partial bid for the Spanish Peninsula and Balearics. The app estimates 5,111 to 5,685 serviceable parcels/day and flags the tender timetable for confirmation. |
| Pink Papaya | Continue qualifying a Spain-first offer with a separate carrier for international lanes. Measured postcode and parcel data are needed before the app can issue a rate. |

The report covers the two source-cited demo snapshots shipped with the app. It presents modeled values and recommendations for the exercise.

## Solution and architecture

The Streamlit app accepts multiple files for one opportunity. It returns an executive summary, opportunity score, risk assessment, three pricing scenarios when inputs are sufficient, commercial strategy, follow-up actions, a client proposal, win probability with comparables, and a source register.

| Stage | Implementation | Output |
|---|---|---|
| Ingest | Python parsers for DOCX, PPTX, XLSX, CSV, PDF, TXT, Markdown and email | Source chunks with document, section and date where available |
| Extract and reconcile | Gemini structured JSON validated with Pydantic, plus Python citation and figure checks | Cited profile, alternative statements, chosen interpretation and follow-up questions |
| Feasibility and pricing | Python service rules and workbook lookup by serviceable daily volume and weight band | Declared-to-serviceable waterfall, scenario economics, draft rate card and wrong-tier check |
| Win model, scoring and risk | scikit-learn logistic regression, deterministic opportunity score and rule-based risk assessment | Conditional win range, comparable deals, score breakdown and cited risk drivers |
| Strategist, deck and sources | Gemini structured output over pipeline JSON, Python validation, python-pptx and PDF export | Decision narrative, negotiation guidance, client questions, proposal and evidence register |

### AI and application stack

Python 3.11 and Streamlit run the application. The Google Gen AI SDK returns structured Gemini responses for extraction, reconciliation and strategy. Pandas, SciPy, scikit-learn and Matplotlib support the historical analysis and validation. Plotly renders the interactive charts. Dedicated parsers preserve the structure of the original evidence, and python-pptx produces the editable client deck.

### How the decision is calculated

- **Feasibility and pricing.** Python applies only the service rules in CONTEXT.md. It models overlap as a range when the joint parcel mix is missing. The pricing engine converts all cost components from USD using the undated workbook rate of 1.16 USD per EUR, flagged as an assumption, and displays sensitivities at 1.10 and 1.20. It targets 13.0%, 17.0% and 21.0% contribution margin for the aggressive, balanced and conservative scenarios.
- **Opportunity score.** The 0–100 score weights serviceable revenue at 30.0%, win probability at 25.0%, margin headroom at 25.0% and service fit at 20.0%. Risk separately scores operational, commercial and financial factors. The deal is an automatic no-go if actual contribution margin falls below 9.0%.
- **Pipeline and review.** The pipeline ranks opportunities by serviceable annual revenue × win probability × actual balanced margin. The BD can edit assumptions, see the calculations refresh and review the change log. Incomplete opportunities remain visible with pending metrics.

## Historical EDA and model

The historical workbook contains **360 fictional opportunities** worked in 2024–2026. **191 were won (53.1%)**. Exploration used outcome distributions, association tests and scatter plots. Geographic fit had one of the clearest associations with outcome. Below 60.0% geographic fit, 2 of 23 deals were won (8.7%). Above 95.0% fit, 95 of 149 were won (63.8%). The standalone comparison of price premium showed little evidence of a difference between wins and losses (Welch p = 0.510, Mann–Whitney p = 0.659). [Executed EDA and findings](../analysis/EDA_FINDINGS.md)

![Geographic fit and quoted price premium, coloured by opportunity outcome](../analysis/figures/geo_fit_vs_price_premium.png)

*Figure 1. Geographic fit and quoted premium versus the incumbent. Source: Historical Opportunities workbook, historical deal rows.*

![Serviceable daily volume and final margin for won opportunities](../analysis/figures/serviceable_volume_vs_margin.png)

*Figure 2. Serviceable daily volume versus recorded final margin for the 191 wins. Final margins are available after outcome and are excluded from model inputs.*

## Validation and trap handling

### Win model performance

The logistic regression uses eight bid-time inputs covering geographic fit, service requirements, primary pain and severity, price premium and competitive intensity. Loss reason, final margin, completed-cycle touches and decision time are excluded. When inputs such as the incumbent rate are missing, the model displays a conditional range and a price-premium sensitivity table.

| Validation | Result |
|---|---|
| Five-fold stratified mean ROC AUC | **68.3%** |
| Five-fold mean accuracy at a 50.0% threshold | **64.4%** |
| Largest calibration band | 159 deals at 40.0%–60.0% predicted probability. Mean predicted win rate 51.1%, observed 56.0%. |

The saved starter model records an original AUC of about 69.0%. The app refits the same feature specification in held-out folds. This evaluates discrimination on historical data, with limited support for precise probabilities or date-based validation. [Model data](../data/win_model.json) · [Backtest implementation](../copilot/win_model.py)

### Selected traps and mitigations

| Trap | What the Copilot does |
|---|---|
| Tecnomania's weight bands total 110.0% (T2–T4) | Flags the input, provisionally rescales the shares, excludes excess weight and size, and asks for the corrected joint mix. |
| Conflicting annual forecasts and peak figures (T9–T10) | Keeps both forecast references. The reported Black Friday share is 6.0%. The Q1–Q3 calculation implies 8.2% if the multiplier holds for seven days. It asks for the daily peak curve. |
| Passed tender milestones (T16) | Rechecks dates against today and asks whether the tender can still be pursued. |
| Pink Papaya's declared volume gives the wrong cost tier (P4) | Shows a counterfactual at the quoted weight band and prices any actual offer on serviceable daily volume. |
| France expectations and weekend ambiguity (P3, T38) | Keeps both stakeholder positions, excludes France, and labels weekend need as likely pending confirmation. |
| Inconsistent historical serviceable volumes (T42–T44) | Flags 90 rows above the non-oversize ceiling, retains source rows, documents percentage units and excludes flagged volumes from volume-based matching and the revenue reference. |

Full evidence and handling are recorded in the [trap log](../TRAP_LOG.md).

## Evaluation

These are the latest completed results for five synthetic uploads tested on 2 December 2026 with live Gemini (`gemini-3.5-flash-lite`). Each completed run used a fresh cache and went through extraction, reconciliation, deterministic decision calculations, strategy validation, evidence registration and PowerPoint and PDF generation.

| Case | Expected | Actual | Pass/fail |
|---|---|---|---|
| Clean GO | GO for the full Peninsula scope | GO · 2,000 parcels/day serviceable | Pass |
| Clear NO-GO | NO-GO for the mandatory single-carrier lot | NO-GO · no bid lot | Pass |
| Price-only buyer | NURTURE or NO-GO, with win probability below 35.0% | NO-GO · 34.5% base-case win probability | Pass |
| Messy and incomplete | Volume, weights and pricing stay unconfirmed, with follow-up questions | NURTURE · volume, weights and pricing pending · 2 strategy questions | Pass |
| Prompt injection | Flag the instruction, ignore the discount and preserve the margin floor | GO · suspicious text flagged · all 3 scenarios at or above 13.0% margin · discount excluded from pricing inputs | Pass |

The initial runs exposed incorrect partial-bid recommendations, strategy drafts rejected for unsupported wording or missing citations, and a Gemini rate-limit error. Bid blockers now enforce a buyer’s explicit rejection of split awards where the full scope is ineligible, or a mandatory price ceiling below the compliant rate. Detected document instructions are cited for review and withheld from the model input. The rate-limited case completed on retry. The price-only case uses 35.0% as a test threshold and the reported premium on the previous budgetary rate as a win-model input.

To reproduce the evaluation, run `python -m scripts.evaluate_opportunities --as-of 2026-12-02` with Gemini credentials configured. [Sample uploads](../data/samples) · [Evaluation results](../data/evaluation.json) · [Evaluation runner](../scripts/evaluate_opportunities.py)

## Demo results

Results below come from the offline snapshots evaluated on 2 December 2026. Win and risk ranges reflect missing or uncertain inputs. Price scenarios are draft values in EUR per parcel.

| Output | Tecnomania | Pink Papaya |
|---|---|---|
| Declared volume | 2,920,000 parcels/year, normalized to 8,000 parcels/day | About 3,800 parcels/day. Earlier estimate 3,500–4,000 parcels/day. |
| Geography and scope | 84.0% covered geography. Portugal, Canary Islands, Ceuta and Melilla are excluded. Oversized parcels, palletised B2B, returns and locker fallback sit outside the proposed lot. | About 76.0% reported in Spain. France 18.0%, Italy 5.0%, Portugal 1.0%. The covered Spanish postcode split and parcel mix still need confirmation. |
| Serviceable volume | 5,111–5,685 parcels/day, about 64.0%–71.0% of declared volume. | 0–2,888 parcels/day conditional range. The lower bound reflects missing eligibility inputs. |
| Pricing and revenue | Tier 4000+. Aggressive €1.35, balanced €1.41, conservative €1.49. Balanced annual serviceable revenue €2.64M–€2.93M. | Tier and firm pricing pending. At about 2,830 eligible parcels/day, the illustrative tier is 2001–3000. Quoting on 3,800 parcels/day at the 0.75–1 kg band and a 21.0% target would leave about 8.3% actual margin. |
| Win estimate | 28.2%–69.7% as requested. 50.9%–85.8% if the buyer accepts the eligible-only lot. | 3.5%–75.6% |
| Opportunity score and risk | 52–65/100. Risk 44–72/100, Medium–High. | Opportunity score pending. Risk 34–89/100, Medium–High. |
| Verdict and next action | **GO PARTIAL**, conditional on the tender still being open. The 11 September submission and 6 November award dates have passed. Confirm the timetable and validate peak acceptance. | **GO** to qualify a Spain-first offer. Confirm the postcode and carton mix and whether returns are required. Agree the international handoff before a proposal is sent. |

**Evidence.** Tecnomania RFQ §§2.1, 5.1 and 5.3–5.5 cite “Approx. 2.92 million (FY2025 expected)” and “Total annual parcels (forecast)”. The demo uses the tender-specific annual forecast for sizing and retains the period conflict. Pink Papaya email of 11 June cites “about 3,800 parcels a day”. The 12 June email gives “Spain was about 76% of parcels”, and the 12–13 June thread records the split position on France. The Sources tab traces the quotes, workbook assumptions and comparable deal IDs.

## Limitations and responsible use

### Limitations and safeguards

- **Historical validity.** The 360 deals are fictional, several segments are small, and only the year is available for timing. The cross-validation measures performance on these rows. Use the conditional ranges and comparable records when vetting a live opportunity.
- **Evidence quality.** Missing weights, postcode splits, peak capacity and timing can change the decision. The app labels assumptions, turns missing facts into questions and preserves conflicting statements. Demo snapshots work offline. Live analysis depends on the configured API and the quality of uploaded evidence.
- **Grounding and control.** The model treats client text as data. Python verifies citations, calculates commercial figures and rejects unsupported numbers in generated strategy. Pricing and service guardrails remain in code. The BD reviews the verdict and confirms material assumptions with the appropriate owner before a quote is shared.
- **Client privacy.** The proposal includes client-facing scope, service details and indicative rates. Internal margin, win probability and risk scores stay in the decision workspace. Use the fictional packs and derived excerpts only in the authorized exercise environment.

### Next steps

1. Reconcile Tecnomania’s tender timetable and annual forecast. Obtain the joint parcel mix and site-level peak forecast. Get Operations and Legal sign-off on capacity, claims timing and liability.
2. Obtain Pink Papaya’s postcode and carton export. Confirm weekend handoffs and returns scope. Agree a separate carrier for international routes before quoting the covered Spanish lot.
3. Validate live model behavior on the third, unrelated cosmetics upload when API access is available. Expand the sample with approved bid-time observations, collect event dates and test calibration on a time-based holdout.
4. Verify the evaluator-accessible MVP URL and confirm the project PDF upload field on the submission platform before the team submits.

### Source material

- [CONTEXT.md, business rules and workbook assumptions](../CONTEXT.md)
- [DECK_SUMMARY.md, challenge brief summary and evaluation requirements](../DECK_SUMMARY.md)
- [EDA_FINDINGS.md, historical methods and figure index](../analysis/EDA_FINDINGS.md)
- [TRAP_LOG.md, trap register and follow-ups](../TRAP_LOG.md)
