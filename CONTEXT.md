# CONTEXT.md (business rules, source of truth)

## Service (Service Description)
- Coverage: Spanish Peninsula + Balearic Islands only. NOT supported: Portugal, Canary Islands, Ceuta, Melilla, any international (France, Italy).
- Home delivery only. NOT supported: PUDO/lockers, client returns, B2B palletised. (Historical data dictionary: "B2C only".)
- Limits: max 15 kg, max 80x80x60 cm. Forbidden: Dangerous Goods category 2.
- Speed: 24 to 48 h (D+1 / D+2). Balearics transit time is not stated: ASSUMPTION needed.
- 7/7 injection and delivery; Saturday and Sunday delivery included at no extra cost.
- Service reference wording used in citations is “Up to 5 delivery attempts. Delivery accuracy 98.7%. Tracking on 100% of shipments.”
- "All included" pricing: no fuel or peak surcharges.
- Premium: POUD photo (free), SOD signature (+€0.10), OTP one-time password (+€0.35).
- Claims: self-service, mostly automated approval, funds about 7 calendar days after approval. Liability per Spanish LOTT.
- Loss 0.1%, damage 0.2% (rounded for display). Customer service: 60-second callback, 7 days a week. Branded SMS/email notifications.
- Integration: API, 3P integrators, Shipper Central portal.
- Not stated anywhere: sustainability/ESG data, webhook latency, peak track record numbers. Treat as open questions, not as facts.

## Pricing (Pricing Workbook)
- Cost per parcel = first mile + middle mile + last mile + other fixed, looked up by DAILY VOLUME TIER x WEIGHT BAND. See data/cost_table.csv.
- Volume tier must use SERVICEABLE daily volume.
- All four workbook cost sheets use USD. Divide first mile, middle mile, last mile, and other fixed costs by 1.16 USD per EUR. The workbook rate is undated. **ASSUMPTION**: use it for the exercise and confirm with Finance. Show 1.10 and 1.20 as sensitivities. The other fixed cost is stored as text (USD 0.17, about €0.15). The costing CSV retains USD components and their EUR equivalents.
- **ASSUMPTION**: the overlapping 4,000 parcels/day boundary provisionally uses the higher-cost 3001–4000 tier. Confirm the boundary and fractional-average rule with Finance.
- Balearic Islands: cost x 1.35.
- Price = cost / (1 - margin).
- Guardrail wording used in citations is “target contribution margin 21%, minimum 13%, VP approval below 13%, automatic no-go below 9%”.
- SOD €0.10 and OTP €0.35 are listed as "additional cost" in the workbook and as customer price in the service deck. ASSUMPTION: pass-through at the same amount (zero margin) unless clarified.
- Exercise QA at 1.16, aggressive / balanced / conservative: Tecnomania approximately €1.35 / €1.41 / €1.49 per parcel. Pink Papaya approximately €1.28 / €1.34 / €1.41 per parcel, rebasing the prior indicative blended cost with its unvalidated weight-mix **ASSUMPTION**. Ask for the actual parcel weight distribution before quoting.

## Historical dataset (360 deals, 2024 to 2026, 53.0% won)
- Strongest win drivers: geo fit (below 60.0% fit: 8.0% win rate; above 95.0%: 64.0%), international need (35.0% vs 62.0%), main pain = price (24.0%), weekend need (59.0% vs 48.0%), number of service gaps (0 gaps 64.0%, 3 gaps 11.0%).
- Price premium vs incumbent barely matters on its own (p = 0.66) unless price is the client's main pain.
- Peak collapse pain at severity 4 to 5: 9 of 10 won (small sample).
- Exclude lost_reason, margin, sales-cycle touches, and decision time from win-model inputs. Price vs incumbent is available after quoting or as an explicit scenario.
- Import geo fit, oversized share, and international share as fractions. Import price vs incumbent and final margin as percentage points. Trim categorical whitespace and retain original source rows.
- Flag the 90 historical rows where reported serviceable volume exceeds total volume × (1 − oversized share) by more than two parcels. The records need source verification before volume calibration.
- Do NOT use "Annual Revenue Potential" to benchmark price: it implies about €3.50 per parcel, which does not reconcile with the cost workbook.
