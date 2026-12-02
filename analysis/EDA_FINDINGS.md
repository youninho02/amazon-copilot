# Historical opportunities EDA

The workbook contains **360 opportunities** across 2024–2026. **191 were won (53.1%)** and 169 lost. Geographic fit and international delivery requirements had the clearest associations with outcome. The standalone comparison of quoted price premiums showed little evidence of a difference between wins and losses.

The analysis uses [the historical workbook](../data/raw/Historical_Opportunities.xlsx), sheet “Historical Opportunities”, cells A1:AA361. The workbook’s “Data Dictionary” defines `Outcome` as “Whether we won or lost the opportunity.” Full frequency tables, descriptive statistics, group sizes and test results are in the [executed notebook](eda.ipynb).

## What differed between wins and losses

| Workbook field | Observed pattern | Outcome test |
|---|---|---|
| Geo Fit % | Median 95.0% for wins and 92.3% for losses. Win rates were 2 of 23 (8.7%) below 60.0% fit and 95 of 149 (63.8%) above 95.0% fit. | Mann–Whitney p = 3.54 × 10⁻⁷, adjusted p = 2.48 × 10⁻⁶ |
| Requires Intl? | 42 of 119 (35.3%) won with international need and 149 of 241 (61.8%) won without it. | Chi-square p = 2.09 × 10⁻⁶, adjusted p = 1.88 × 10⁻⁵ |
| Main Pain Point | Price or cost was associated with 9 of 37 wins (24.3%). Severe peak collapse was associated with 9 of 10 wins in a small subgroup. | Omnibus chi-square p = 0.0014, adjusted p = 0.0064 |
| Weekend Need? | 100 of 169 (59.2%) won when the prospect needed weekends and 91 of 191 (47.6%) won otherwise. | Chi-square p = 0.0287, adjusted p = 0.0862 |
| Intl Volume Share | Both outcome groups had a median of zero. The full rank distributions differed. | Mann–Whitney p = 9.30 × 10⁻⁸, adjusted p = 1.30 × 10⁻⁶ |
| Price vs Incumbent % | Both groups passed the Shapiro–Wilk check at 0.05. The Welch test and a separate rank-test sensitivity gave similar conclusions. | Welch p = 0.510, adjusted p = 0.789. Rank test p = 0.659. |

These are exploratory univariate associations. The adjustment uses Benjamini–Hochberg separately for the categorical and numerical comparisons. Geographic fit and international requirements can capture overlapping information. Industry results warrant particular care for Pet Care (7 opportunities) and Books & Media (9).

## Loss reasons and closed margins

- **Price premium by loss reason.** Among 169 losses, the five groups differed in the Kruskal–Wallis test (H = 45.77, p = 2.75 × 10⁻⁹). The 45 losses attributed to price had a median premium of 16.5%. Removing the one-deal “Timing / no decision” group gave H = 45.37 and p = 7.74 × 10⁻¹⁰. This concerns the reasons recorded for lost deals.
- **Final margin by industry.** Among 191 wins, the omnibus Kruskal–Wallis result across 12 industries was H = 27.06 and p = 0.0045. Excluding Pet Care, which had three wins, gave H = 27.20 and p = 0.0024. The notebook shows the counts and medians for every industry.
- **Missingness follows the outcome.** The dictionary describes `Lost Reason` as “blank if won” and `Final Margin %` as “only if won.” The margin scatter plot therefore contains 191 wins. Four historical wins closed below 13.0%, between 10.3% and 12.7%. The current quoting floor is 13.0%, per [CONTEXT.md, Pricing](../CONTEXT.md#pricing-pricing-workbook).

## Win-model choice

Logistic regression suits the binary Won/Lost target and provides estimated win probabilities and interpretable coefficient directions in log-odds. Use a compact set of features available at bid time and exclude lost reason and final margin. Related geography features should be evaluated together before selecting the model inputs.

At 20 rows per feature column, the full workbook supports up to 18 columns. A five-fold training split has 288 opportunities and supports up to 14 columns by the same heuristic. The eight existing features use 45 rows per feature overall, or 36 per feature in a training fold. Count each encoded column and interaction separately. The starter model records a five-fold AUC of 69.0% in [data/win_model.json](../data/win_model.json). A fresh backtest is scheduled for Step 8.

## Figures

- Outcome histograms and box plots for [volume and fit](figures/outcome_distributions_volume_and_fit.png), [parcel and financial fields](figures/outcome_distributions_parcel_and_financials.png), [commercial terms](figures/outcome_distributions_commercial_terms.png), and [deal activity](figures/outcome_distributions_deal_activity.png).
- Outcome scatter plots for [geographic fit and price premium](figures/geo_fit_vs_price_premium.png) and [serviceable volume and final margin](figures/serviceable_volume_vs_margin.png).
