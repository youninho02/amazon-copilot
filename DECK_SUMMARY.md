# Amazon Shipping AI Copilot (summary deck), slide by slide

Source: Amazon_Shipping_AI_Copilot.pptx (image-only slides, transcribed so Codex can read them).

1. **Title.** Amazon Shipping Industry Challenge 2026. Mission: build the AI-powered Enterprise Opportunity Copilot. (Dates on the slide are a template; follow the platform countdown.)
2. **Market.** Spain: 1,300,000,000 to 1,500,000,000 parcels/year, last-mile market over €4,000.00M. Amazon launched Amazon Supply Chain Services (ASCS) to open its logistics to external businesses. Ambition: become "the AWS of logistics".
3. **Bottleneck.** Enterprise BDs spend 30.0% to 40.0% of their time reconciling fragmented information (RFQs, CRM notes, emails, spreadsheets) across Sales, Pricing and Operations. Deal cycles take months. Vision: AI copilot turns these inputs into structured, instant recommendations.
4. **Directive.** Ingest multi-format opportunities (structured tenders to fragmented emails) and generate actionable, client-ready recommendations. Three jobs: (1) determine operational feasibility, (2) calculate commercial risk, (3) define pricing strategy.
5. **Architecture blueprint.** Inputs: formal RFQs, CRM records, call transcripts, operational spreadsheets. Processing core: RAG, multi-agent architecture, pricing engine core. Outputs: commercial strategy, client pitch deck, risk score.
6. **The 9 required outputs (every opportunity):** 1 Executive summary, 2 Opportunity score, 3 Risk assessment, 4 Three pricing scenarios (aggressive to conservative), 5 Commercial strategy, 6 Follow-up actions (missing data flags), 7 Client-ready pitch deck, 8 Win probability score, 9 Source tracing (evidence citations).
7. **Data inputs.** Service description; Pricing workbook (P&L model and mandatory margin guardrails); Historical opportunities (past won/lost tenders for predictive benchmarking); Opportunity discovery packs (Tecnomania, Pink Papaya).
8. **Diagnostic matrix.**
   - Tecnomania: structured formal RFQ; 2,920,000 parcels/year, B2C/B2B consumer electronics; strict SLAs (D+1/D+2), defined 5x peak multipliers, clear weight bands.
   - Pink Papaya: unstructured CRM notes and fragmented emails; 3,800 parcels/day, fast-growth D2C fashion; out-of-scope geographies (France), emotional pain points (social media backlash), ambiguous bulky items (home decor).
   - Takeaway: the AI must process both structured data constraints and human ambiguity.
9. **Operational guardrails ("laws of physics"): flag immediately anything outside capabilities.**
   - In scope: 1-2 day delivery in Peninsular Spain and Balearics; premium OTP (+€0.35) and SOD (+€0.10); max 15 kg; max 80x80x60 cm.
   - Out of scope: France, Portugal, Canary Islands; PUDO; client returns and heavy/bulky goods; dangerous or forbidden goods.
10. **Evaluation platform.** Time-gated release of documents. Submission: Project Document (PDF), MVP link (URL), 30-second pitch video. Only ONE submission per team; platform locks at the deadline.
11. **Timeline.** Kickoff and data unlock, 4 work sessions, submission deadline (platform locks), section winners present live to Amazon leadership.
12. **Rubric (100 pts, blind, professors + Amazon):** AI Solution Quality 20, MVP Functionality 20, Amazon Challenge Relevance 20, Business Problem Understanding 15, Innovation 15, Pitch Clarity 10.
13. **Pro-tips.** (1) Embrace inconsistencies: flag contradictions (e.g. Pink Papaya's France ambitions vs our territory) instead of hallucinating to make data fit. (2) Client-ready is key: the deck must look like a professional commercial document a BD could present to a CEO tomorrow, not an academic exercise. (3) Total traceability: always cite the exact source data; leadership only trusts auditable evidence rooted in the provided documents.
14. **Close.** "Build the future of decision-making."
