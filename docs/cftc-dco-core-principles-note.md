# Mapping these controls to CFTC clearing-organization principles (one page)

Not legal advice. This is a working-level mapping written for a finance-operations audience. Check the exact wording in
Section 5b(c)(2) of the Commodity Exchange Act and 17 CFR Part 39 before relying on it.

A designated clearing organization (DCO) must meet the Core Principles in CEA Section 5b(c)(2), implemented in 17 CFR Part 39.
This project is a payments back office, not a clearinghouse, but the same daily discipline applies to any entity that holds
and moves other people's money. The mapping below shows where each control in `CONTROLS.md` supports a Core Principle.

| Core Principle (CEA 5b(c)(2)) | Plain meaning | Controls here |
|---|---|---|
| B. Financial resources | Know liquidity needs every day and have enough cash to meet them | Treasury module: daily cash position by account, 13-week forecast with prediction intervals, backtest (`ptd.treasury`); C13 |
| D. Risk management | Measure and manage the risks the entity bears | Cash ranges (95% worst-case low point over 13 weeks), exception aging (C14), duplicate payment detection (C08) |
| E. Settlement procedures | Settle accurately and on time; know when money should arrive | Three-way reconciliation of processor, ACH and wire settlement against the bank (C08 to C11) |
| F. Treatment of funds | Keep customer money separate and account for it exactly | Separate settlement and operating accounts; daily book-to-bank cash tie (C13); suspense ageing limit (C06) |
| I. System safeguards | Reliable, secure systems with sound operating processes | File integrity checks on load (C12); automated tests on every build (C01, C07) |
| K. Recordkeeping | Keep complete, retrievable records | Every journal entry kept with its source event; sign-off log (C02 to C05); exception table with reason codes |
| O. Governance (and P. Conflicts of interest) | Clear responsibilities, no one marks their own homework | Segregation of duties tests (C04, C05) |

What is not covered: default management (G), participant and product eligibility (C), rule enforcement (H), public
disclosure (L) and the legal and governance items. None of these has an analogue in this synthetic back office.

Why it matters for a prediction-market exchange: a regulated exchange with its own clearing function has to show that
customer cash reconciles to the bank every day, that unexplained items do not sit in suspense, and that two people are
involved in anything that moves money. Those are exactly the daily tests in this project.
