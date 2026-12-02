# PRD: Enterprise Opportunity Copilot

## User
Amazon Shipping Enterprise Business Developer who spends 30.0% to 40.0% of their time reconciling information before a recommendation can reach leadership.

## Job to be done
Upload any opportunity (RFQ, CRM notes, emails, spreadsheets). In minutes, get a decision pack a BD can defend to leadership and a deck they can show the client.

## The 9 required outputs (all must appear in the app)
1. Executive summary
2. Opportunity score (0 to 100, with the formula visible)
3. Risk assessment (operational, commercial, financial)
4. Three pricing scenarios: aggressive 13.0%, balanced 17.0%, conservative 21.0% margin, each with rationale, trade-off and negotiation use
5. Commercial strategy
6. Follow-up actions and open questions for the client
7. Client-ready proposal deck (pptx download)
8. Win probability (model + comparable historical deals)
9. Sources used (per claim)

## Differentiators (Innovation, 15 pts)
- "Declared vs serviceable" waterfall: shows how the client's headline volume shrinks to what Amazon can really carry.
- Contradiction panel: side-by-side conflicting statements with the copilot's position.
- Margin-at-risk check: shows what happens if you price on declared volume instead of serviceable volume.
- Backtest tab: model run on the 360 historical deals, with honest accuracy.
- Human in the loop: BD can edit any assumption and everything recalculates.

## Rubric mapping
Relevance 20: all 9 outputs, both test cases. Business understanding 15: waterfall, partial-bid logic. AI quality 20: agents call tools, citations, guardrails. MVP 20: deployed URL, works on upload. Innovation 15: see above. Pitch 10: 30 seconds, one case, one number.

## Out of scope
Login, database, CRM integration, sending emails.
