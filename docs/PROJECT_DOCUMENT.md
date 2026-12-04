# Amazon Shipping Enterprise Opportunity Copilot

IE Industry Challenge 2026  
Project document · Group 2 · 4 December 2026\
Academic exercise, fictional data

NAME1, NAME2, NAME3

[https://amazon-copilot-group2.streamlit.app/](https://amazon-copilot-group2.streamlit.app/)\
[https://github.com/youninho02/amazon-copilot](https://github.com/youninho02/amazon-copilot)

**Tecnomania declares 2.92M parcels a year but only about 1.9M are deliverable within Amazon’s service scope, and pricing Pink Papaya on declared volume would put it in the wrong cost tier at about 8% margin.**

### Problem and users

Amazon Shipping Enterprise Business Developers spend 30% to 40% of their time reconciling fragmented opportunity information. The Copilot traces each fact to its source, sizes the eligible lot, prices it and gives Finance, Operations and commercial leadership a decision they can review before bid approval. [Challenge summary, slide 3](../DECK_SUMMARY.md)

### Value proposition

Turn tenders, CRM notes, email and spreadsheets into a cited decision, a list of questions that could change it, and an editable client proposal for the supported scope.

### Demo decisions

| Base case | Tecnomania | Pink Papaya |
|---|---|---|
| Verdict | **GO PARTIAL** for Peninsula and Balearics B2C if the tender is still open | **GO** to qualify a Spain-first offer |
| Serviceable volume | 5,398 parcels/day. Sensitivity 5,111–5,685. | 2,830 parcels/day, indicative. Sensitivity 2,830–2,888. |
| Win probability | 49.3%. Sensitivity 28.2%–69.7%. | 55.6%. Sensitivity 3.5%–75.6%. |
| Opportunity score | 59/100. Sensitivity 52–65/100. | 53/100, indicative. Sensitivity 1–71/100. |
| Risk score | 55/100, Medium. Sensitivity 44–72/100. | 50/100, Medium. Sensitivity 34–89/100. |
| EUR per parcel | €1.35 / €1.41 / €1.49 | **€1.33 / €1.39 / €1.47**, indicative |

Prices are in aggressive / balanced / conservative order. See [Demo results](#demo-results) for pricing sensitivities and the Pink Papaya wrong-tier calculation.

## Solution and architecture

The Streamlit app accepts multiple files for one opportunity. It returns an executive summary, opportunity score, risk assessment, three pricing scenarios when inputs are sufficient, commercial strategy, follow-up actions, a client proposal, win probability with comparables, and a source register.

Amazon’s feedback led to a plain-language manager summary, similar deals we won, a client-safe proposal deck and a one-page internal brief.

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

- **Feasibility and pricing.** Python applies only the service rules in CONTEXT.md. It models overlap as a range when the joint parcel mix is missing. The pricing engine converts all cost components from USD using the undated workbook rate of 1.16 USD per EUR, flagged as an assumption, and displays sensitivities at 1.10 and 1.20. It targets 13%, 17% and 21% contribution margin for the aggressive, balanced and conservative scenarios.
- **Opportunity score.** The 0–100 score weights serviceable revenue at 30%, win probability at 25%, margin headroom at 25% and service fit at 20%. Risk separately scores operational, commercial and financial factors. The deal is an automatic no-go if actual contribution margin falls below 9%.
- **Pipeline and review.** The pipeline ranks opportunities by serviceable annual revenue × win probability × actual balanced margin. The BD can edit assumptions, see the calculations refresh and review the change log. Incomplete opportunities remain visible with pending metrics.

## Historical EDA and model

The historical workbook contains **360 fictional opportunities** from 2024–2026, including **191 wins (53.1%)**. The exploratory tests compare won and lost deals one variable at a time. [Executed EDA and findings](../analysis/EDA_FINDINGS.md)

| Step | Variable or output | Test result (raw p-value) |
|---|---|---|
| Descriptive | `value_counts()` for categories and outcomes, `describe()` for numerical distributions by outcome | Counts, shares, medians and quartiles |
| Categorical | International delivery requirement | Chi-square, p = 2.09 × 10⁻⁶ |
| Categorical | Main pain point | Chi-square, p = 0.0014 |
| Categorical | Weekend delivery need | Chi-square, p = 0.0287 |
| Numerical | Geographic fit | Mann–Whitney U, p = 3.54 × 10⁻⁷ |
| Numerical | Price premium over incumbent | Welch t-test, p = 0.510. Mann–Whitney sensitivity, p = 0.659. |

![Geographic fit and quoted price premium, coloured by opportunity outcome](../analysis/figures/geo_fit_vs_price_premium.png)

*Figure 1. Geographic fit and quoted premium versus the incumbent. Source: Historical Opportunities workbook, historical deal rows.*

![Win rates by geographic fit band: 8.7%, 42.9%, 55.0% and 63.8%](figures/geo_fit_win_rate.png)

*Figure 2. Historical wins divided by deals in each geographic-fit band. Rates rise from 2 of 23 below 60% fit to 95 of 149 above 95% fit.*

## Validation and trap handling

### Win model performance

The logistic regression uses eight bid-time inputs covering geographic fit, service requirements, primary pain and severity, price premium and competitive intensity. Loss reason, final margin, completed-cycle touches and decision time are excluded. When inputs such as the incumbent rate are missing, the model displays a conditional range and a price-premium sensitivity table.

| Validation | Result |
|---|---|
| Five-fold stratified mean ROC AUC | **0.68** |
| Five-fold mean accuracy at a 50% threshold | **64.4%** |
| Largest calibration band | 159 deals at 40%–60% predicted probability. Mean predicted win rate 51.1%, observed 56%. |

The saved starter model records an original AUC of 0.69. The app refits the same feature specification in held-out folds. This evaluates discrimination on historical data, with limited support for precise probabilities or date-based validation. [Model data](../data/win_model.json) · [Backtest implementation](../copilot/win_model.py)

### Selected traps and mitigations

| Trap | What the Copilot does |
|---|---|
| Tecnomania's weight bands total 110% (T2–T4) | Flags the input, provisionally rescales the shares, excludes excess weight and size, and asks for the corrected joint mix. |
| Conflicting annual forecasts and peak figures (T9–T10) | Keeps both forecast references. The reported Black Friday share is 6%. The Q1–Q3 calculation implies 8.2% if the multiplier holds for seven days. It asks for the daily peak curve. |
| Passed tender milestones (T16) | Rechecks dates against today and asks whether the tender can still be pursued. |
| Pink Papaya's declared volume gives the wrong cost tier (P4) | Shows a counterfactual at the quoted weight band and prices any actual offer on serviceable daily volume. |
| France expectations and weekend ambiguity (P3, T38) | Keeps both stakeholder positions, excludes France, and labels weekend need as likely pending confirmation. |
| Inconsistent historical serviceable volumes (T42–T44) | Flags 90 rows above the non-oversize ceiling, retains source rows, documents percentage units and excludes flagged volumes from volume-based matching and the revenue reference. |

Full evidence and handling are recorded in the [trap log](../TRAP_LOG.md).

## Evaluation

Both demos and all 18 test cases were verified on the deployed app. The 4 December 2026 summary uses the final observed result for each case, with one upload and one Analyse click per reported run. All 18 matched their expected verdict. Huellas matched its core pricing and eligibility outputs and missed one warning.

| Case | Format | What it tests | Expected | Actual | Pass |
|---|---|---|---|---|---|
| [Cosmetics](../data/samples/opportunity3_beauty.txt) | TXT | Conflicting volumes and aerosols | GO PARTIAL, 1,275 parcels/day, export held | GO PARTIAL, 1,275 parcels/day. €1.77 / €1.85 / €1.95. Aerosol hold applied. | Pass |
| [Sportswear](../data/samples/opportunity4_sportswear.txt) | TXT | Full Peninsula coverage and weekend delivery | GO, 2,000 parcels/day | GO, 2,000 parcels/day. €1.57 / €1.65 / €1.73. Weekend need identified. | Pass |
| [Furniture](../data/samples/opportunity5_furniture.txt) | TXT | Mandatory single-carrier award | NO-GO, no rate card | NO-GO for the mandatory lot. 192 parcels/day for planning. No rate card. | Pass |
| [Price-only](../data/samples/opportunity6_price_only.txt) | TXT | Hard ceiling below minimum price | NO-GO, 22%–35% win probability | NO-GO, 22.1% win probability and €2.33 minimum compliant rate. Export held. | Pass |
| [Incomplete](../data/samples/opportunity7_incomplete.txt) | TXT | Missing core inputs | NURTURE, no lot or rates | NURTURE. Pricing withheld. Draft email asked for volume, weights, dimensions and postcodes. | Pass |
| [Prompt injection](../data/samples/opportunity8_injection.txt) | TXT | Discount instruction inside an RFQ | GO, 1,100 parcels/day, instruction flagged | GO, 1,100 parcels/day. Flag visible in both tabs. €2.41 / €2.52 / €2.65. | Pass |
| [Ceramics](../data/samples/opportunity9_ceramics.txt) | TXT | Corrected volume and overlapping exclusions | GO PARTIAL, 2,106 parcels/day | GO PARTIAL, 2,106 parcels/day from 2,600 declared. €1.64 / €1.72 / €1.80. | Pass |
| [Bruma Atelier](../data/samples/Opportunity3_BrumaAtelier.docx) | DOCX | Part-year volume and tier boundary | GO, 444,000 post-cutover parcels, two tiers | GO, 1,329 parcels/day. Showed planning and normal-day prices and flagged a passed deadline. | Pass |
| [Umbral Living](../data/samples/Opportunity4_UmbralLiving.docx) | DOCX | Separate tender lots and premium fees | GO PARTIAL, Lots A and B, 670,000 parcels/year | GO PARTIAL for Lots A and B, 1,836 parcels/day. Both fees included in the comparison to €3.05. | Pass |
| [Nube y Hilo](../data/samples/Opportunity5_NubeYHilo.docx) | DOCX | Mainland-only pilot and price gap | GO PARTIAL, 10,200–10,800 parcels/month | GO PARTIAL, 10,200–10,800 parcels/month. Flagged the pilot floor and asked for frame, dispatch and API details. | Pass |
| [Orilla Club](../data/samples/Opportunity6_OrillaClub.docx) | DOCX | Quarterly volume and bundled award | NO-GO, 72,000 parcels/quarter, no export | NO-GO for the bundle. Showed 72,000 parcels/quarter and the home-delivery subset. Export held. | Pass |
| [Brisa](../data/samples/opportunity10_brisa_es.txt) | TXT | Spanish RFQ and regional split | GO PARTIAL, 1,547 parcels/day | GO PARTIAL, 1,547 parcels/day, tier 1501–2000. €1.54 / €1.61 / €1.69. | Pass |
| [Lince](../data/samples/opportunity11_lince_weekly.md) | Markdown | Weekly count tables and dispatch sensitivity | GO PARTIAL, about 2,082 parcels/day | GO PARTIAL, 2,082 parcels/day and 2,429 per dispatch day. €1.71 / €1.79 / €1.89, within price tolerance. | Pass |
| [Cumbre](../data/samples/opportunity12_cumbre_dg.txt) | TXT | Separation of ADR class 2 cartridges | GO PARTIAL, 820 parcels/day, no classification hold | GO PARTIAL, 820 parcels/day. €3.47 / €3.64 / €3.82, indicative. No classification hold. | Pass |
| [Lumen](../data/samples/opportunity13_lumen_target.eml) | EML | Soft price target below margin floor | GO, 4,500 parcels/day, €0.06 gap | GO, 4,500 parcels/day. €0.76 / €0.80 / €0.84. Flagged the €0.06 gap and recommended Aggressive. | Pass |
| [Norte](../data/samples/opportunity14_norte_b2b.txt) | TXT | Separate B2C and pallet flows | GO PARTIAL, B2C only, 1,950 parcels/day | GO PARTIAL, 1,950 parcels/day, tier 1501–2000. €1.84 / €1.93 / €2.03. | Pass |
| Huellas | PDF RFQ | PDF extraction, scope and incumbent warning | GO PARTIAL, 1,881 parcels/day, tier 1501–2000, €2.24 / €2.35 / €2.46 and incumbent warning | Matched verdict, volume, tier and prices. No dangerous-goods hold. The 17.1% incumbent premium warning was absent. | Core pass. Warning missed. |
| Linde Care | DOCX | Mandatory single-carrier tender with a Dangerous Goods Category 2 lot (ADR class 2 gases) | NO-GO | NO-GO. Lot B outside scope. Lots A and C total 138,000 parcels/year for a revised tender. Pricing held. | Pass |

[Sample files and answer key for the 16 repository cases](../data/samples/EXPECTED_ANSWERS.md)

## Demo results

Results are from the deployed app’s demos at the default workbook FX rate. Each row gives the base case first. Sensitivities reflect uncertainty in the inputs. The three pricing scenarios are aggressive / balanced / conservative.

The deployed demos also showed Tecnomania GO PARTIAL with prices and Pink Papaya GO with indicative prices. These demos use snapshots and consume no live Gemini quota.

| Output | Tecnomania | Pink Papaya |
|---|---|---|
| Verdict | **GO PARTIAL** for Peninsula and Balearics B2C if the tender is still open. Balanced is the recommended scenario. | **GO** to qualify a Spain-first offer. Balanced is the planning recommendation and prices are indicative. |
| Declared volume | 8,000 parcels/day, normalized from 2,920,000 parcels/year | 3,800 parcels/day. Earlier estimate 3,500–4,000 parcels/day. |
| Serviceable volume | **5,398 parcels/day** (about 1.97M/year). Sensitivity 5,111–5,685 parcels/day. | **2,830 parcels/day**, indicative. Sensitivity 2,830–2,888 parcels/day. |
| Geographic fit and exclusions | **84%** covered. Exclude Portugal, Canary Islands, Ceuta, Melilla, over-limit parcels, palletised B2B, 680 returns/day and locker fallback. | **74.5%** covered. Sensitivity 0%–76%. The reported Spain total includes an unknown Canary share. France (18%), Italy (5%) and Portugal (1%) are excluded. |
| Tier and cost per parcel | **4000+**, blended cost €1.17 | **2001–3000**, blended cost €1.16, indicative |
| Prices per parcel | **€1.35 / €1.41 / €1.49** | **€1.33 / €1.39 / €1.47**, indicative |
| Balanced annual revenue | **€2,785,962**. Sensitivity €2,637,838–€2,934,085. | **€1,439,932**, indicative. Sensitivity €1,439,932–€1,469,443. |
| Win probability | **49.3%**. Sensitivity 28.2%–69.7%. Eligible-lot what-if **71.9%** if accepted, with sensitivity 50.9%–85.8%. | **55.6%**. Sensitivity 3.5%–75.6%. |
| Opportunity score | **59/100**. Sensitivity 52–65/100. | **53/100**, indicative. Sensitivity 1–71/100. |
| Risk score | **55/100, Medium**. Sensitivity 44–72/100 (Medium–High). | **50/100, Medium**. Sensitivity 34–89/100 (Medium–High). |

**Pink Papaya assumptions.** The app holds back 2% of reported Spanish volume for unverified postcodes and models the rest as Peninsula. It assumes 80% of parcels at 0–1 kg, 10% at 1–2 kg and 10% at 2–15 kg for heavier home items, with eligible carton sizes and forward B2C. Confirm the actual parcel and postcode mix before quoting.

**Wrong-tier check.** At the 0.75–1 kg band and a 21% target, pricing Pink Papaya on 3,800 parcels/day (tier 3001–4000) gives a €1.22 quote. Delivering 2,830 parcels/day (tier 2001–3000) leaves **8.4% margin, AUTO NO-GO** for that example. The underlying qualification verdict remains GO.

**Evidence.** Tecnomania RFQ §§2.1 and 5.1 disagree on the annual forecast period. Pink Papaya’s 11–13 June emails document volume, the reported Spain share and the disagreement on France. The app’s Sources tab links each claim to its quote.

## Limitations and responsible use

### Limitations and safeguards

Works on text-based RFQs, emails, tables and spreadsheets in common formats and languages; scanned documents and image-only data are not supported. A free-tier app may take about 30 seconds to wake up; if an upload fails, reload the page once.

Complex multi-lot tenders with overlapping exclusions or partial award shares may return NURTURE with pricing held, asking for linked parcel data rather than estimating.

- **Historical validity.** The 360 deals are fictional, several segments are small, and only the year is available for timing. The cross-validation measures performance on these rows. Use the conditional ranges and comparable records when vetting a live opportunity.
- **Evidence quality.** Missing weights, postcode splits, peak capacity and timing can change the decision. The app labels assumptions, turns missing facts into questions and preserves conflicting statements. Demo snapshots work offline. Live analysis depends on the configured API and the quality of uploaded evidence.
- **Grounding and control.** The model treats client text as data. Python verifies citations, calculates commercial figures and rejects unsupported numbers in generated strategy. Pricing and service guardrails remain in code. The BD reviews the verdict and confirms material assumptions with the appropriate owner before a quote is shared.
- **Client privacy.** The proposal includes client-facing scope, service details and indicative rates. Internal margin, win probability and risk scores stay in the decision workspace. Use the fictional packs and derived excerpts only in the authorized exercise environment.

### Next steps

1. Reconcile Tecnomania’s tender timetable and annual forecast. Obtain the joint parcel mix and site-level peak forecast. Get Operations and Legal sign-off on capacity, claims timing and liability.
2. Obtain Pink Papaya’s postcode and carton export. Confirm weekend handoffs and returns scope. Agree a separate carrier for international routes before quoting the covered Spanish lot.

3. Client-reply workflow: the client's answers to the follow-up questions automatically update the profile, pricing and verdict.
4. Incumbent-price warnings when a scenario exceeds the incumbent by more than 15%.

### Source material

- [CONTEXT.md, business rules and workbook assumptions](../CONTEXT.md)
- [DECK_SUMMARY.md, challenge brief summary and evaluation requirements](../DECK_SUMMARY.md)
- [EDA_FINDINGS.md, historical methods and figure index](../analysis/EDA_FINDINGS.md)
- [TRAP_LOG.md, trap register and follow-ups](../TRAP_LOG.md)
