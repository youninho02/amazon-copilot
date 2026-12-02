# Final QA

2 December 2026  
Academic exercise, fictional data

## What ran

Tecnomania and Pink Papaya ran through the app’s offline demo flow. Their calculations were also replayed from the cited snapshots using the current Python pipeline. Bruma & Sal Cosmetics ran through the TXT upload, extraction, reconciliation, calculation, strategy and export flow with structured responses supplied at the OpenAI boundary. Citation checking, calculations, UI rendering and exports ran normally. An OpenAI key was unavailable, so live generation remains unverified.

## Comparison with the expected results

| Check | Expected | Verified |
|---|---|---|
| Tecnomania scope | 84.0% geographic fit, about 5,050–5,700 serviceable parcels/day, tier 4000+ | 84.0% fit. 5,111–5,685 parcels/day, roughly 1.87–2.08 million/year and 63.9%–71.1% of declared volume. The workbook tier is 4000+. |
| Tecnomania exclusions and decision | Eligible Peninsula and Balearics lot, GO PARTIAL | GO PARTIAL, conditional on the tender still being open. Portugal, Canary Islands, Ceuta and Melilla are excluded. Excess weight and dimensions, palletised B2B, returns and pickup-point fallback sit outside the proposed lot. |
| Tecnomania prices and reference revenue | About €1.35 / €1.41 / €1.49 and €2.66M / €2.79M / €2.93M at 5,400 parcels/day | Cost €1.17 per parcel. Prices €1.35 / €1.41 / €1.49. At the 5,400 parcels/day QA reference, annual revenue rounds to €2.66M / €2.79M / €2.93M. |
| Tecnomania win probability | About 58.0% as requested and 70.0% for an eligible-only lot | 28.2%–69.7% as requested. The eligible-lot what-if is 50.9%–85.8%, conditional on buyer acceptance. The cited weekend objective is now included. Severity, competition and incumbent price remain unconfirmed. |
| Pink Papaya scope and pricing | About 76.0% Spain and 2,830 serviceable parcels/day, with an indicative 2001–3000 tier and €1.28 / €1.34 / €1.41 prices | The 76.0% share is reported for Spain as a whole. Covered geographic fit is 0.0%–76.0%, with 0–2,888 possible serviceable parcels/day. The covered postcode and parcel mixes need confirmation. Tier, quoted prices, revenue and overall score remain pending. The app shows all three scenario targets and their intended use. |
| Pink Papaya wrong-tier check | About 8.3% actual margin at the up-to-1-kg workbook band, automatic NO-GO | 8.3% using the 0.75–1 kg band, a 21.0% target, a quote sized at 3,800 parcels/day and a cost based on 2,830 parcels/day. This is a counterfactual for the specified band. |
| Pink Papaya decision and win estimate | GO for Spain. Confirm returns, keep France with another carrier and treat weekend need as likely. Win estimate around 60.0%–68.0%. | GO to qualify a Spain-first offer. Confirm returns and the measured parcel mix before quoting. France, Italy and Portugal remain outside scope. Weekend need is a cited assumption. The win model gives a conditional range of 3.5%–75.6%. |
| Third case | Reconcile conflicting volume, flag Portugal, Canary Islands, lockers and price pressure | Reconciled 1,200 versus 1,500 to the cited dispatch estimate of 1,500 parcels/day. Modeled 1,275 parcels/day in the 1201–1500 tier before aerosol classification. Flagged Portugal, the Canary Islands, lockers, aerosol classification and price pressure. The tested verdict is GO PARTIAL. |
| Pipeline | Tecnomania first on expected contribution, Pink Papaya as a growth opportunity | Tecnomania ranks first across the two demos, with expected annual contribution of about €127,000–€348,000. Pink Papaya stays visible for qualification while its pricing inputs are pending. |

The point win benchmarks lie within the model’s conditional ranges. The eligible-lot comparison keeps the same unknown severity, competition and incumbent-price inputs as the as-requested estimate. 

## Nine app outputs

| Required output | Tecnomania | Pink Papaya | Bruma & Sal |
|---|---|---|---|
| Executive summary | Verified | Verified | Verified |
| Opportunity score and formula | Verified | Formula and breakdown shown. Overall score pending pricing. | Verified |
| Operational, commercial and financial risks | Verified | Verified | Verified |
| Aggressive, balanced and conservative pricing scenarios | Verified | Targets shown. Prices pending evidence. | Verified |
| Commercial strategy | Verified | Verified | Verified |
| Ranked follow-ups and client questions | Verified | Verified | Verified |
| PowerPoint deck and PDF | Verified | Verified | Verified |
| Win probability and historical comparables | Verified | Verified | Verified |
| Claim-level sources | Verified | Verified | Verified |

The pricing and feasibility rules were preserved. The evaluator-facing MVP URL and full member names remain pending in the submission form.
