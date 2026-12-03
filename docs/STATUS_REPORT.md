# Enterprise Opportunity Copilot status report

2 December 2026 · Group 2 · Academic exercise, fictional data

The local MVP works as a decision aid. Both offline demos and a third upload produced all nine required output sections, and all 155 tests passed. The third upload used fixed OpenAI responses. Live OpenAI generation and an evaluator-accessible Streamlit Cloud deployment remain unverified. Pink Papaya is a qualification case with pending prices and an incomplete opportunity score. Two audit probes found that the strategy validator accepted unsupported statements about weight and service coverage.

The audit compares the current workspace against [CODEX_PROMPTS.md](../CODEX_PROMPTS.md), [PRD.md](../PRD.md), [CONTEXT.md](../CONTEXT.md), [TRAP_LOG.md](../TRAP_LOG.md) and [DECK_SUMMARY.md](../DECK_SUMMARY.md). It checks the current implementation and makes no fixes.

## 1. Status of the 21 steps

**Done** means the core step is built and has local evidence. **Partly done** means a material requirement is incomplete or its intended execution remains unverified. Every step has some implementation. The step-by-step commit history could not be audited because this checkout has no Git metadata.

| Step | Status | What was built and what remains |
|---|---|---|
| 0 · Setup | Done | Python 3.11 virtual environment and dependency file, deck summary in the required reading, T16–T18 in the trap log. The current environment runs the full suite. |
| 1 · EDA | Done | Executed notebook, six figures and findings. Frequency and outcome tests, distribution and normality tests, tests across multiple groups, scatter plots and the feature-count rationale are present. |
| 2 · LLM client | Partly done | Pydantic response parsing, temperature zero, SDK retries, request-hash cache, lock and atomic cache writes, and environment/Streamlit secrets support. Live model compatibility, access, retry behavior and deployment persistence are unverified. The cache key identifies an exact request. Different prompts and schemas for the same document can still generate API requests. |
| 3 · App skeleton | Done | Streamlit sidebar, multi-file upload, two demo buttons and all requested tabs, plus About. |
| 4 · Ingest | Done | Reads DOCX, PPTX, XLSX, CSV, PDF, TXT, MD and EML into source-labelled chunks. Preserves extracted tables. Image-only files produce a readable error, and attachments and visually embedded material have limited coverage. |
| 5 · Extract | Partly done | Typed profile, normalized daily volume, industry and pain mappings, quote and source checks, table-total checks and missing-data questions. Live extraction accuracy and the semantic match of every field to its quote remain unverified. |
| 6 · Reconcile | Partly done | Structured conflicts with source statements, selections and questions. Deterministic volume, peak, table and deadline checks cover key demo examples. Novel conflicts still depend on the LLM, and the date checks lack comprehensive timestamp coverage. |
| 7 · Feasibility, pricing and rate card | Partly done | Waterfall, conservative serviceable tiering, USD-to-EUR conversion, three scenarios, wrong-tier margin check, rate card and surcharges policy. Pink Papaya's case-specific counterfactual is absent from its normal UI, and draft rate-card regions can exceed the current opportunity's confirmed lot. Volume discounts were optional and are absent. |
| 8 · Win probability | Done | Conditional probability ranges, price sensitivity, drivers, warning and ten analogs. The backtest includes AUC, accuracy, calibration and EDA. Pink Papaya legitimately drops volume from its matching dimensions. |
| 9 · Opportunity score | Done | Weighted breakdown and score range using revenue, win probability, margin headroom and service fit. Missing price inputs produce a pending total. |
| 10 · Risk score | Done | Operational, commercial and financial components, rule reasons, sources and an overall range and level. The scoring thresholds are heuristic. |
| 11 · Decision and strategy | Partly done | Verdict, executive summary, reasons, risk and commercial narratives, negotiation guidance, follow-ups and draft email. Code enforces mandatory verdicts and validates shape, links and numeric tokens. It accepts some unsupported narrative claims. Fresh model drafts are unverified. |
| 12 · Human in the loop | Partly done | Supported fields can be edited in Profile, with a BD badge and session change log. Numerical outputs and the provisional verdict refresh. The editor covers a fixed set of fields, and a fresh narrative requires another generation request. |
| 13 · Sources | Partly done | Source register includes documents, sections, quotes, assumptions, comparables and model evidence. Tabs can link to their filtered evidence. The register does not establish semantic support for every generated claim or a complete link from every score and commercial statement to the underlying fact. |
| 14 · Client deck | Done | Eleven-slide tailored proposal, with PPTX and PDF exports, scope, next steps and an academic footer. Internal margins, risk scores and win probability stay out of the generated slides. Missing pricing inputs switch the deck to a qualification proposal. |
| 15 · Trap tests and third case | Partly done | Tests cover trap checks and a renamed Bruma & Sal upload from ingest through strategy, Sources and exports. The test substitutes structured model responses. Some individual traps are tested as catalogue text, pattern matches or isolated calculations. |
| 16 · Pipeline | Partly done | Session ranking by expected annual contribution, with verdict, score, revenue, margin, win range, main risk and next action. Explanation has a separate LLM button. Live generation was unavailable, and opportunities without confirmed pricing stay unranked. |
| 17 · Demo mode and deploy prep | Partly done | Two offline snapshots, progress stages, relative paths, secrets support and deployment instructions. A local Streamlit health check passed. Repository, hosted build, evaluator access and hosted uploads/exports are unverified. |
| 18 · Polish | Done | Consistent styling and units, tab help, safe empty/cleared upload states, a narrow-screen navigation control and architecture diagram. This audit exercised the app controls, with no browser viewport or device layout retest. |
| 19 · Submission materials | Partly done | Project document in Markdown and PDF, Group 2 submission-form draft, and 30-second pitch script. Full member names and the URL are pending. The workspace contains no recorded pitch or evidence of submission. |
| 20 · Final QA | Partly done | All three paths exercised locally, nine-output checks and benchmark comparison recorded in [FINAL_QA.md](FINAL_QA.md). Live model and Cloud paths remain open, and expected Pink Papaya price points cannot be justified with the supplied inputs. |

## 2. Test results

`python -m pytest -q -rA` under Python 3.11.9 returned **155 passed, 0 failed, 0 skipped**, in **103.91 seconds**. Streamlit emitted `missing ScriptRunContext` warnings in bare-mode tests. The local Streamlit `/_stcore/health` endpoint returned `ok`. The audit also ran independent calculation replays and in-memory probes, reported below.

| Test module | Passed | Test module | Passed |
|---|---:|---|---:|
| `test_assumptions.py` | 6 | `test_audit.py` | 3 |
| `test_core.py` | 7 | `test_deck.py` | 2 |
| `test_demo.py` | 3 | `test_extract.py` | 4 |
| `test_historical_and_deck.py` | 4 | `test_ingest.py` | 2 |
| `test_pipeline.py` | 3 | `test_reconcile.py` | 4 |
| `test_risk.py` | 7 | `test_scoring.py` | 2 |
| `test_sources.py` | 2 | `test_step7.py` | 5 |
| `test_strategist.py` | 19 | `test_traps.py` | 77 |
| `test_ui.py` | 3 | `test_win_probability.py` | 2 |

There were no pytest failures. Several tests use structured fixtures or check individual rules and text. A green run leaves open live model behavior, real deployment, atypical inputs, and the distinction between a matching quote and evidence that supports a claim.

## 3. End-to-end results versus expected

**How they ran.** Both demo buttons ran in Streamlit AppTest with the raw demo packs and OpenAI deliberately unavailable. The app loaded the supplied curated citations, reconciliation and strategy. An independent replay used the current feasibility, pricing, win, scoring and risk functions to check the displayed results, with dates refreshed on 2 December. Bruma & Sal ran as a renamed TXT upload through ingest, extraction, reconciliation, calculations, strategy validation, app rendering and exports. Fixed structured responses replaced the OpenAI transport for that run. No API key was configured. The third case's expected behavior comes from Step 15, since `EXPECTED RESULTS` gives numeric comparisons only for the two demos.

Prices below are EUR per parcel at **1.16 USD per EUR**, in aggressive / balanced / conservative order. Probability and risk intervals reflect uncertain inputs. The benchmarks supply no numeric opportunity or risk targets.

### Tecnomania

| Metric | Expected | Actual | Match or explanation |
|---|---|---|---|
| Declared and geographic fit | 84.0% covered geography | 8,000 parcels/day declared from 2,920,000 parcels/year. 84.0% geographic fit, including 80.0% Peninsula and 4.0% Balearics | Matches. Portugal 14.0% and Canary Islands, Ceuta and Melilla 2.0% are outside coverage. |
| Serviceable volume | About 5,050–5,700 parcels/day, 1,850,000–2,070,000 parcels/year, 63.0%–71.0% | **5,111–5,685 parcels/day**, about 1,870,000–2,080,000 parcels/year and 63.9%–71.1% | Daily endpoints are +61 and −15 against the rough reference. The implementation normalizes the 110.0% weight table, applies bounded weight/size overlap and B2B deductions, and separates the reverse flow. Annualizing the rounded result at 365 days takes the upper bound to 2,080,000 parcels/year. |
| Tier | `4000+` | **`4000+`** | Matches at both bounds. |
| Blended cost and three prices | About €1.17 cost and €1.35 / €1.41 / €1.49 | €1.17 cost. **€1.35 / €1.41 / €1.49**. Actual pricing-basis margins 13.0% / 17.0% / 21.1% | All prices match at the expected two-decimal precision. The actual margins reflect upward price rounding. |
| Annual revenue | At 5,400 parcels/day, about €2.66M / €2.79M / €2.93M | At 5,400 parcels/day, €2,658,879 / €2,786,994 / €2,928,906. App ranges €2,516,580–€2,799,209 / €2,637,838–€2,934,085 / €2,772,155–€3,083,487 | The common 5,400 parcels/day reference matches after rounding. The app uses the full serviceable range. |
| Win probability | ~58.0% as requested and ~70.0% for an eligible lot | **28.2%–69.7%** as requested. **50.9%–85.8%** under a separate eligible-lot assumption | Both benchmark points fall within the corresponding ranges. Severity, competition and incumbent premium vary. The baseline uses the cited weekend need. The what-if removes locker and B2B requirements and models covered destinations, conditional on buyer acceptance. |
| Opportunity score | Unspecified | **52–65/100** | The weighted range reflects serviceable revenue, win range, balanced margin headroom and service fit. |
| Risk score | Unspecified | **44–72/100 · Medium–High** | The risk assessment includes out-of-scope share, capacity evidence, tender dates, 60-day payment and liability. |
| Verdict and offered scope | GO PARTIAL for eligible Peninsula and Balearics B2C | **GO PARTIAL**, balanced opening scenario, subject to the tender still being open | Matches the partial-bid posture. Submission on 11 September and award on 6 November have passed. Planned start is 1 January 2027. Excess weight/size, palletised B2B, roughly 680 return parcels/day (8.5%) and pickup-point fallback sit outside the lot. The product limit includes parcels through 15 kg. |

### Pink Papaya

| Metric | Expected | Actual | Match or explanation |
|---|---|---|---|
| Declared and geographic fit | About 76.0% Spain. France 18.0%, Italy 5.0%, Portugal 1.0% excluded | 3,800 parcels/day selected, with the earlier 3,500–4,000 parcels/day statement in evidence. **0.0%–76.0% covered geographic fit** | The stated 76.0% includes Spain as a whole. A postcode split is needed to isolate eligible regions. The alternate volume range is retained as evidence and the selected daily volume drives the calculation. All three foreign exclusions match. |
| Serviceable volume | About 2,830 parcels/day | **0–2,888 parcels/day** | The upper bound is 76.0% of 3,800. The lower bound is zero because covered postcodes and eligible weight, size and B2B mix are unconfirmed. The indicative 2,830 lies within the interval without a verified point estimate. |
| Tier | `2001–3000`, with declared-volume tier `3001–4000` | **Pending** | The positive confirmed serviceable basis required for pricing is missing. Using 3,800 parcels/day would treat unqualified parcels as served. |
| Blended cost and three prices | About €1.12 cost and €1.28 / €1.34 / €1.41 | **Pending / Pending / Pending**. App shows the 13.0% / 17.0% / 21.0% targets and each scenario's negotiation use | The benchmark assumes a parcel mix. Missing covered destinations and verified weights prevent a cost and a price. |
| Annual revenue | At 2,830 parcels/day, about €1.32M / €1.39M / €1.46M | **Pending** | Requires a qualified serviceable basis and blended quotes. |
| Wrong-tier check | About 8.3% real margin at up to 1 kg, automatic NO-GO | **8.3%, AUTO NO-GO** in a separate replay, using the 0.75–1.00 kg workbook band, 21.0% target, €1.22 quote sized at 3,800 parcels/day and cost at 2,830 parcels/day | Matches the specific workbook counterfactual. Default Pricing shows a pending warning and omits the counterfactual until it has enough inputs. The real margin for the whole opportunity is unknown. |
| Win probability | About 60.0%–68.0% | **3.5%–75.6%** | The expected interval is contained within a much wider model range. Covered geographic fit, B2B, weekend need, severity, competition and price premium are unresolved. Lockers are treated as a workaround. With no verified volume match, the ten analogs use industry, geography and pain. |
| Opportunity score | Unspecified | **Pending** | Revenue and balanced-margin inputs are missing. The component breakdown still shows available inputs. |
| Risk score | Unspecified | **34–89/100 · Medium–High** | The broad interval reflects unconfirmed service fit, capacity, commercial terms and pricing. |
| Verdict and follow-up | GO for Spain, no France commitment, returns as top question, weekend likely | **GO** to qualify a Spain-first offer. No recommended price. First action bundles the postcode/carton split and returns. Weekend need is a cited **ASSUMPTION · likely**, with a question about weekend requirements. | The strategic posture matches. Returns share the first action with data needed for eligibility. France, Italy and Portugal stay outside scope. |

### Bruma & Sal Cosmetics

| Metric | Expected from Step 15 | Actual | Match or explanation |
|---|---|---|---|
| Declared and serviceable volume | About 1,500 parcels/day, with conflicting statements, 10.0% Portugal and 5.0% Canary Islands | Reconciled 1,200 vs 1,500 to the dated dispatch estimate of 1,500 parcels/day. **1,275 parcels/day**, 85.0% covered Peninsula geography | 1,275 is the geographic calculation before aerosol classification. It is conditional on the eligible parcel mix and provides no aerosol clearance. |
| Tier | Unspecified | **`1201–1500`** | Uses the 1,275 parcels/day serviceable basis. |
| Three prices | Unspecified | **€1.77 / €1.85 / €1.95**. Pricing-basis margins 13.0% / 17.0% / 21.0% | Calculated from the supplied structured parcel mix and modeled tier. All prices are indicative pending aerosol classification and parcel-mix confirmation. |
| Win probability | Flag primary price pain | **17.1%–40.0%** as requested. **30.9%–59.0%** for an eligible-only lot | The app flags the cited price pain. Weekend, competition and incumbent premium are left unresolved. The eligible-lot what-if assumes buyer acceptance. There is no numeric benchmark. |
| Opportunity score | Unspecified | **37–43/100** | Uses the modeled economics and conditional win range. |
| Risk score | Unspecified | **13–68/100 · Low–High** | Commercial unknowns drive much of the range. Aerosol classification is a source follow-up and does not change the calculation. |
| Verdict and flags | Flag Portugal, Canary Islands, PUDO, disputed volume and price pain. The thread mentions aerosols. | **GO PARTIAL** for Peninsula B2C, with balanced as the illustrative scenario. All five named issues surfaced and T35 raised an aerosol follow-up. | The requested checks match. No final verdict benchmark was specified. The verdict came from a fixed structured strategy response that passed the current validator. |

### Pipeline comparison

The two-demo benchmark expects Tecnomania first and Pink Papaya as a growth opportunity. Tecnomania ranked **1st**, with estimated annual contribution of **€126,654–€348,198**. Pink Papaya remained visible for qualification with pricing and rank pending. A direct ranking replay with the third case added put Bruma & Sal **2nd**, at **€25,073–€58,650**. The formula multiplies balanced annual revenue, model win probability and actual balanced margin, then orders by the interval midpoint. Pink Papaya's growth case has no dedicated ranking metric.

## 4. The nine required outputs in the app

**Present** means checked through the app or its export path. Status reflects the actual evidence supplied in each run, including the fixed responses for Bruma & Sal.

| Required output | App location | Tecnomania | Pink Papaya | Bruma & Sal |
|---|---|---|---|---|
| 1 · Executive summary | Decision, under the verdict and reasons | Present | Present, qualification | Present, fixture-backed |
| 2 · Opportunity score and visible formula | Decision, score metric and breakdown | Present | Formula and components present. Total pending. | Present |
| 3 · Operational, commercial and financial risk assessment | Risk, gauges and rule details. Strategy & Follow-ups, narrative. | Present | Present, broad range | Present, broad range |
| 4 · Three pricing scenarios and negotiation use | Pricing, scenarios table. Strategy & Follow-ups, negotiation. | Three calculated prices | Three targets and intended uses. Prices and specific negotiation figures pending. | Three calculated prices, indicative |
| 5 · Commercial strategy | Strategy & Follow-ups | Present | Present, Spain-first | Present, fixture-backed |
| 6 · Ranked actions and client questions | Strategy & Follow-ups, ranked actions and email draft. Profile & Contradictions, source-triggered questions. | Present | Present | Present |
| 7 · Client-ready proposal deck | Client Deck, PowerPoint and PDF downloads | Both formats | Both formats, qualification version without rates | Both formats, indicative scope |
| 8 · Win probability and comparables | Win Probability, estimate, sensitivity, drivers and analogs | Present, 10 analogs | Present, 10 analogs without volume matching | Present, 10 analogs |
| 9 · Evidence and citations | Sources, with links from individual outputs | Present | Present | Present, includes dated email sections |

## 5. Trap coverage

The audit covers all 75 entries in [TRAP_LOG.md](../TRAP_LOG.md). **Rule** means the app automatically applies a calculation, guardrail or check. **Prompt** means a text/date trigger surfaced a follow-up. **Partial** means a requirement is only partly covered, uses curated/model-supplied reconciliation, or has a gap between the rule and what a user sees. **Manual** means the specific check lacks an automatic case warning or testable app rule. The static audit catalogue lists T19–T50 in Sources and carries no evidence that a specific opportunity triggered an item.

The raw packs and their offline snapshots returned the same source-triggered flags for both demos. Tecnomania returned 21 flags, including T5, T11, T14 and T15. Pink Papaya returned nine, including P2, P6 and P12. The Bruma & Sal upload triggered T35. Other rules fire through feasibility, pricing, historical import, risk or reconciliation. Live LLM detection of new contradictions remains unverified.

### Original opportunity traps

| ID | Coverage | What surfaces and what is missed |
|---|---|---|
| T1 | Rule | Feasibility sizes eligible volume on the covered geographic share of the 2,920,000-parcel forecast and flags the excluded regions. |
| T2 | Rule | Profile flags the 110.0% table. Feasibility shows the normalization assumption and asks for a clean mix. |
| T3 | Rule | Excess weight is sized out and the rate card excludes above-15 kg bands. |
| T4 | Rule | The fit range accounts for uncertain overlap between excess weight and excess dimensions. The tool asks for the joint parcel mix. |
| T5 | Prompt | Paired text signals flag dimensional/volumetric weight and ask for measured cartons. This checks for wording, so equivalent wording can escape it. |
| T6 | Partial | B2B affects fit and pallets are excluded. Mixed B2B service remains unresolved without evidence separating palletised and otherwise eligible flow. |
| T7 | Rule | Returns sit in a separate reverse flow, with the size shown when known. The lot excludes returns and asks how the client will handle them. |
| T8 | Rule | Pickup-point and locker fallback is excluded. The app can position up to five home-delivery attempts. |
| T9 | Rule | Forecast-growth check finds the 27-point inconsistency. The cached reconciliation also cites and compares the two forecast years. |
| T10 | Rule | Peak check compares 6.0% stated with 8.2% implied for Black Friday and asks for a peak curve. |
| T11 | Partial | A paired trigger asks about the 15- and 20-day targets. The auto flag contains one matched excerpt and does not resolve or validate either end-to-end clock. |
| T12 | Rule | Risk flags commercial-value liability against LOTT-based terms and routes the question for review. |
| T13 | Rule | Rate-card cells block unsupported regions and overweight bands. The third-case region issue below concerns a portfolio-covered region outside that specific lot. |
| T14 | Partial | A paired trigger asks Procurement about mandatory compliance and split award. The demo recommends the eligible specialist lot, with acceptance unresolved. |
| T15 | Partial | 60-day payment is a financial risk. A text trigger asks for ESG evidence. The copilot has no supporting sustainability data for the tender. |
| T16 | Partial | The demo refreshes the parsed submission, award and start dates and flags past/near dates against server `date.today()`. Full coverage of every mention and time-zone handling are missing. |
| T17 | Rule | Volume conversion exposes the cited period and uses daily equivalents, including a 365-day year. |
| T18 | Rule | An unknown incumbent premium is labelled as an assumption and the 0.0%, 5.0%, 10.0%, 15.0% and 20.0% sensitivity is visible. |
| P1 | Partial | The offline profile has both volume statements. The app sizes on 3,800 parcels/day and does not propagate 3,500–4,000 as a volume sensitivity. |
| P2 | Prompt | Provisional Spain split triggers a three-month postcode request. The geography calculation leaves covered share unresolved. |
| P3 | Partial | The offline reconciliation shows both France positions. Code excludes France, and the strategy proposes a separate carrier. Novel stakeholder disputes depend on model reconciliation. |
| P4 | Partial | Serviceable-tier logic and the workbook-level 8.3% counterfactual work. The default Pink Papaya view omits that specific no-go example while pricing is pending. |
| P5 | Partial | The offline profile uses the later locker-workaround statement and the service alternative. There is no dedicated side-by-side locker disagreement in its contradiction panel. |
| P6 | Prompt | Basket wording triggers a measured-carton and shipment-split question. No SKU or bundled-order volume is automatically classified. |
| P7 | Rule | Missing returns stay unknown and appear in the first qualification action. Returns remain outside the supported offer. |
| P8 | Partial | The cited 6× peak raises capacity questions. Drops prompt an orders-versus-parcels question. No growth-clause assessment or automatic sizing from the 4× growth statement. |
| P9 | Rule | Italy and Portugal are outside the offer. The changing priority for Italy has no dedicated contradiction. |
| P10 | Partial | The cited cash concern feeds financial review and the strategy can discuss the published claims process. Credit and submission-to-credit performance remain unverified. |
| P11 | Rule | Unresolved Spanish geography triggers a postcode request. No Canary share is inferred. |
| P12 | Partial | Date comparison flags a stale CRM summary. The earlier BD statement about strong fit has no independent promise check. |

### Workbook, historical and cross-document traps

| ID | Coverage | What surfaces and what is missed |
|---|---|---|
| W1 | Rule | The flattened workbook includes all four cost components and prices convert from USD. The app does not import and reconcile the raw cost workbook during analysis. |
| W2 | Rule | Pricing applies the 1.35 Balearic cost multiplier before margin. |
| W3 | Rule | The workbook's overweight bands cannot produce sellable rows above the 15 kg limit. |
| W4 | Rule | Targets start at 13.0%. Pricing flags below-floor cases and strategy enforces NO-GO below 9.0% for actual margin. A wrong-tier counterfactual is kept hypothetical. |
| H1 | Rule | `lost_reason` and final `margin` are excluded from model features. Lost reason can appear as historical evidence after matching. |
| H2 | Partial | EDA documents weak standalone evidence for incumbent premium. The app shows multivariable sensitivity and the above-15.0% warning, without a specific warning that a discount alone has no demonstrated causal win effect. |
| H3 | Rule | Live quote tiers use serviceable volume. Historical volume comparisons skip suspect rows when matching on volume. |
| H4 | Partial | The score reference rebuilds eligible historical revenue at workbook prices. The source revenue-potential inconsistency receives no dedicated per-row app warning. |
| H5 | Partial | Current quoting enforces the floor. The four historical below-floor wins are documented in EDA, without a specific app alert. |
| H6 | Manual | EDA documents sparse groups. Win Probability shows no small-sample warning for a given group or analogue set. |
| H7 | Partial | The eight-feature logistic regression and five-fold evaluation are implemented. The app does not rerun or verify the historical gradient-boosting comparison. |
| X1 | Partial | Portugal is excluded by current coverage regardless of expansion wording. The project brief and service description are not automatically compared in each analysis. |
| X2 | Manual | The platform countdown remains a user check. The app does not verify submission timing or the summary deck's July dates. |

### Accepted independent audit findings

| ID | Coverage | What surfaces and what is missed |
|---|---|---|
| T19 | Rule | Pricing applies 1.16 USD per EUR to all four components and identifies the undated Finance assumption. The 1.10/1.16/1.20 UI sensitivity is a selected Peninsula band at 17.0%, without a case-wide blend. |
| T20 | Rule | The higher-cost tier wins at 4,000 parcels/day. Pricing states its lower-bound/floor basis and the audit catalogue records the ambiguity. |
| T21 | Prompt | Pickup/Cube phrases prompt deal/site/route aggregation questions. Costs still use the deal-level lookup. |
| T22 | Partial | Finance pass-through assumption displayed with OTP/SOD amounts. The app does not reconcile the workbook cost and customer charge as two separately verified values. |
| T23 | Rule | Black Friday computation uses the cited Q1–Q3 reference, with a follow-up on how long the multiplier applies. |
| T24 | Prompt | Christmas wording triggers a daily-curve request. The app does not calculate the relationship between the Christmas and December forecasts. |
| T25 | Prompt | The phrase flags a procurement question. No automatic check compares narrative priority with the weighted evaluation table. |
| T26 | Partial | Peak proof wording and capacity risk both surface. There is no site-level capacity model, evidence verification or approval workflow. |
| T27 | Prompt | A submission-to-resolution phrase triggers questions about both claims clocks. There is no end-to-end SLA assessment. |
| T28 | Prompt | First-attempt and within-three-attempt wording trigger a comparison request. Actual service KPI equivalence remains unverified. |
| T29 | Prompt | Tracking/event text triggers requests on latency, claims API and embedding. No integration capability check runs. |
| T30 | Prompt | Support audience wording triggers separate SLA questions. No verification of callback hours, audience or clock. |
| T31 | Prompt | Lane wording triggers a cutoff and transit-time question. The rule only establishes geographical service coverage. |
| T32 | Partial | Text and pricing assumptions flag year-two forecast and indexation. The displayed contract value extrapolates year one at constant terms. |
| T33 | Prompt | Template/penalty wording makes the draft status and questions visible. The app does not check document completeness or model penalties. |
| T34 | Prompt | Click & Collect wording asks whether the denominator excludes it. The model makes no unsupported volume deduction. |
| T35 | Partial | Electronics or aerosol wording prompts classification and packaging checks. Unknown hazardous share leaves volume and pricing unchanged, and the draft can still be exported. ADR class 2 (gases) is explicitly excluded. |
| T36 | Prompt | Claims wording prompts a choice between safe-place evidence and recipient verification. No per-parcel eligibility or need is inferred. |
| T37 | Prompt | CET clock wording triggers the confirmation question. The code does not systematically select between both tender IDs or resolve the time zone. |
| T38 | Rule | Pink Papaya has the cited **ASSUMPTION · likely**, with a question. Exact phrase matching supplies that fallback, so differently worded signals may remain unknown. |
| T39 | Prompt | A source phrase raises orders-versus-parcels. This provides a follow-up without independent order/carton reconciliation. |
| T40 | Prompt | The refund phrase raises a baseline, denominator and reason-code request. No savings estimate is generated automatically. |
| T41 | Prompt | CRM/discovery language raises pilot, decision and migration questions. No firm timing or committed volume is inferred. |
| T42 | Rule | Import identifies **90/360** rows more than two parcels over the non-oversize ceiling. Backtest & EDA shows affected IDs and source rows. |
| T43 | Rule | Import preserves fraction units for geography, oversize and international share, and percentage points for premium and margin. Units are visible in Backtest & EDA. |
| T44 | Rule | The win model excludes touches and decision days. Premium is a known value or an explicit sensitivity. |
| T45 | Partial | Service rules govern live eligibility independent of historical outcome. An analogue marked Won carries no per-deal warning about requested versus awarded scope. |
| T46 | Partial | Year granularity is documented. The displayed validation still lacks a year holdout or entry-time event-date evaluation. |
| T47 | Partial | Multiple cited pains survive extraction, and a text prompt asks for prioritization. The model still uses one price-pain feature and keyword-based detection can miss paraphrases. |
| T48 | Rule | Historical categorical labels are stripped during import. The raw workbook remains the provenance. No separate whitespace warning is displayed. |
| T49 | Partial | App and deck have the academic footer and source phrasing can raise the confidentiality follow-up. Access restrictions, runtime caching and download handling depend on deployment practices. |
| T50 | Manual | The ambiguity is listed in the catalogue and a project PDF exists. No platform submission requirement was verified. |

## 6. Bugs, weak spots and live-demo risks

### Confirmed gaps

| Finding | Evidence and consequence |
|---|---|
| Strategy can reuse a correct number with the wrong entity or unit, or assert unsupported service coverage. | The same valid cited strategy fixture passed `validate_strategy` after replacing a reason with “The shipment weighs 2,800 kg.” The source says 2,800 parcels/day. It also passed with “We can also serve France.” The structured lot stayed valid in both tests. A human must review generated text before forwarding a strategy or email. [Validator](../copilot/strategist.py) |
| Aerosol follow-up does not gate indicative Bruma & Sal pricing. | The renamed upload returned 1,275 parcels/day, three prices and a draft export with T35 active. Unknown hazardous share is left in the modeled volume. The status of those SKUs needs to be explicit at the quote/export decision. [Pricing](../copilot/pricing.py) · [Audit triggers](../copilot/audit.py) |
| Draft rate-card CSV can imply broader coverage than the offered lot. | Pricing always inserts Peninsula and Balearics rows. A Peninsula-only case with a confirmed tier can download rows priced as served for the Balearics. The deck filters to the lot's regions. [Pricing](../copilot/pricing.py) · [App](../app.py) · [Deck](../copilot/deck.py) |
| Scan-only materials fail the ingest path. | The supplied image-only reference PPTX and an image-only PDF both raised `no readable text or tables found` in direct probes. The app accepts the formats and needs selectable text or tables. A set of uploads can continue with warnings when one source is unreadable, which can leave the recommendation based on an incomplete pack. [Ingest](../copilot/ingest.py) |
| Pink Papaya's GO can appear more definite than the economics. | The Decision tab shows GO while pricing, tier and overall score are pending. “Qualify Spain-first” is the meaning supplied by the narrative. The wrong-tier no-go example is absent from the default demo even though the workbook calculation is reproducible. |

### Shortcuts and assumptions that affect results

- **Demo coverage.** The app's two baseline buttons use curated source chunks, profiles, reconciliations, figures and strategy snapshots. Deadline flags and risk refresh. Cached baseline metrics can lag a later code/workbook change until snapshots are rebuilt. The audit independently replayed the current metrics. The third case establishes generic plumbing under one structured fixture, and tests provide limited evidence for unseen wording or document layouts.
- **Catalogues and service policy.** Many trap follow-ups match exact wording or a short regex. Coverage, weight and size limits, the Balearic factor, margin bands, add-ons, some opportunity risk thresholds, industry/pain mappings and deck product claims are maintained in code or versioned files. Policy changes need coordinated edits. There is no authoritative postcode operating calendar, per-site capacity feed or SKU classification feed.
- **Economics.** Tiering uses the lower serviceable basis, wide customer weight bands may be allocated across finer cost bands uniformly, and the geographic and weight mix is held across bounds. Costs use an undated FX rate. Pickup costs use a deal-level lookup. Add-ons assume pass-through. Contract value repeats first-year volume and prices across the term, leaving penalties, implementation cost, true seasonality and indexation outside the model.
- **Statistical limits.** The data has 360 fictional deals, including 191 wins. The current five-fold AUC is **68.3%** and accuracy **64.4%**. The starter reference is 69.0%. Five-fold stratification does not validate future cohorts. The 90 flagged volumes remain in the historical dataset and in backtest rows, while serviceable volume is excluded from predictor features. Invalid volumes are omitted from revenue benchmark and volume-matched analogs. Calibration is only historical. The probability ranges are input scenarios, with no quantified likelihood attached to the bounds.
- **Scoring and portfolio limits.** Opportunity weights are 30.0% / 25.0% / 25.0% / 20.0%. Risk aggregates heuristic operational, commercial and financial rules. Broad intervals such as Pink Papaya's 34–89/100 and Bruma & Sal's Low–High give limited prioritization. Ranking a product of range endpoints by midpoint has no estimated joint probability distribution. The pipeline and intervention history are session-local and can be lost on refresh/reconnection or restart.
- **Workflow and evidence.** Live upload takes separate Extract, Reconcile and Generate actions. Overrides refresh numbers and a provisional verdict, and reset the applicable generated narrative. Evidence IDs and verbatim excerpts can look authoritative without establishing that the claim follows from the quote. The formal scope and risk checks cannot establish service, timing or pricing for packages whose real data is missing.

### Local demo and Streamlit Cloud

- **Live model risk.** A first-time upload needs a valid key and access to the configured model `gpt-5.4-mini-2026-03-17`. Model parameters, refusals, rate limits, large documents, retry delays and malformed outputs were unverified over the network. The code sets a 60-second timeout and two SDK retries, and intake serializes the extracted pack into the extraction prompt. A live run can stall or fail between steps. The offline demo path is available independently. [LLM wrapper](../copilot/llm.py)
- **Build and access.** This is a local workspace with no Git metadata or evaluator URL. An actual Linux Cloud build, Python 3.11 selection, secrets, private viewer access and a fresh evaluator session remain unverified. The requirements file pins Streamlit only, leaving fresh dependency resolution variable. The two curated JSON files, historical and cost CSVs, model JSON, trap log and EDA figures must be present in the checkout for those surfaces. [Community Cloud dependencies](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/app-dependencies) · [Secrets management](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/secrets-management) · [App sharing](https://docs.streamlit.io/deploy/streamlit-community-cloud/manage-your-app/share-your-app)
- **Data handling.** Gitignore excludes the local key, raw packs and runtime caches, while allowing both demo snapshots. The snapshots include source excerpts. Live responses are stored as plaintext JSON in a process-wide filesystem cache, with exact-request reuse and no retention control. Client files are sent in the extraction request. The current app needs exercise-authorized access, and cache retention, isolation, expiry and restart behavior have no deployment evidence. [README](../README.md) · [LLM wrapper](../copilot/llm.py)
- **Live presentation.** AppTest verifies emitted UI elements. Hosted browser layout, upload limits, cold-start time, time to first output, large files, narrow-screen readability and PPTX/PDF appearance after download remain open checks. Tecnomania's tender dates already show a passed submission and award, so the case demonstrates a conditional bid and a timing escalation.

## 7. Gaps against the top-score rubric

The weights are from the challenge summary. These are evidence gaps, with no predicted judge score. [Rubric](../DECK_SUMMARY.md) · [Product requirements](../PRD.md)

| Criterion | What the project demonstrates | What is missing for a top score |
|---|---|---|
| AI solution quality · 20 | Typed extraction, reconciliation and strategy. Deterministic calculations, source quotes, guardrails and some retries. | Live runs on varied, unseen packs with independently checked field and conflict accuracy. Claim-to-quote support, correct units and entity association, scope constraints across all generated prose, prompt-injection testing and measured behavior on refusals/timeouts. The current architecture is a sequenced set of model calls and Python calculators. |
| MVP functionality · 20 | Three local paths, nine sections, scope and pricing math, session ranking and generated files. | An evaluator-accessible deployment with a fresh-user hosted smoke test, live upload, override and re-generation, working downloads, responsive layout and a failure/recovery rehearsal. The form still needs the URL and all member names. |
| Amazon challenge relevance · 20 | Uses the Spanish service footprint and exclusions, workbook contribution rules, partial bids and client-oriented proposal. | Show the intake-to-bid workflow with actual BD/Operations/Finance evidence and approvals. Demonstrate where service KPIs and claims clocks differ, verify or escalate pickup capacity, and scope the dangerous-goods and region-specific rate card before forwarding it. |
| Business problem understanding · 15 | Declared versus serviceable sizing, floor-aware scenarios, cost/volume trade-offs, conditional verdicts, and qualification questions. | Surface Pink Papaya's wrong-tier loss as a clear what-if with its precise assumptions, connect information requests to changes in the decision, and validate site capacity, tender status, penalties and year-two terms. No measured improvement in BD preparation time or decision quality is available. |
| Innovation · 15 | Combines contradiction evidence, volume waterfall, margin at risk, win sensitivity, analogs and BD edits. | Prove end-to-end recalculation with a new opportunity and show what changed in the decision and citations. Validate the model on a later cohort and improve the usefulness of broad ranges. Add evidence that this workflow delivers more usable decisions than manual reconciliation. |
| Pitch clarity · 10 | A 30-second written pitch uses a single Tecnomania proof number. | Rehearse and record the video, test playback in the submission flow, and tell the bid decision in plain language. The Group 2 form is a draft and the platform handoff is unverified. |

## 8. Tech stack and file structure

| Area | Stack and files |
|---|---|
| App | Python 3.11.9 locally, Streamlit 1.68.0, Plotly and CSS. `app.py` is the entry point, `copilot/ui.py` holds workspace styling and the architecture diagram, and `.streamlit/config.toml` sets the theme. |
| Ingest | `copilot/ingest.py`, python-docx, python-pptx, openpyxl, pdfplumber, and standard-library text, CSV and email parsing. |
| AI and evidence | `copilot/llm.py` uses OpenAI Responses structured outputs with Pydantic and a FileLock-protected JSON cache. `extract.py`, `reconcile.py` and `strategist.py` implement the staged prompts and validators. `demo.py` loads snapshots, `audit.py` handles trigger questions, `sources.py` builds the claim register, and `assumptions.py` applies scenario edits. |
| Service, finance and scoring | `copilot/feasibility.py`, `pricing.py`, `win_model.py`, `scoring.py`, `risk.py` and `pipeline.py` calculate decisions and ranking. `historical.py` imports and checks historical records. The service and pricing reference lives in `CONTEXT.md`. |
| Data and model | `data/cost_table.csv` has converted and USD component data used for quoting, `data/historical_clean.csv` has model/comparable rows, and `data/win_model.json` stores the fitted model parameters and starter benchmark. `data/raw/` holds challenge packs, `data/reference/` holds the reference presentation, `data/cache/` holds curated demos and any local runtime model cache, and `data/samples/opportunity3_beauty.txt` holds the third case. |
| Analysis and exports | pandas, SciPy, scikit-learn and Matplotlib for EDA/backtest. `analysis/eda.ipynb`, `analysis/EDA_FINDINGS.md` and `analysis/figures/` are the analysis artifacts. `copilot/deck.py` generates the client PPTX with python-pptx and the PDF with Matplotlib. |
| Tests and setup | `tests/` contains pytest and Streamlit AppTest coverage. `requirements.txt` lists dependencies, `.gitignore` covers raw data, cache and secrets, and `.venv/` is the local Python environment. Cloud or reading the app locally uses `OPENAI_API_KEY` from the environment or `.streamlit/secrets.toml` for live generation. |
| Project and submission | `AGENTS.md`, `PRD.md`, `CONTEXT.md`, `TRAP_LOG.md`, `DECK_SUMMARY.md` and `CODEX_PROMPTS.md` define the build and guardrails. `docs/` contains the project document and PDF, submission form, 30-second script, final QA and this report. |

