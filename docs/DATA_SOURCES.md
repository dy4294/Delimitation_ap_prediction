# Data sources

| Dataset | Source | Grain | Layer | Risk | Task |
|---|---|---|---|---|---|
| Census 2011 PCA + Village Directory | Census of India (censusindia.gov.in) | Village / ward | bronze → silver | Low | T1.1 |
| LGD codes (28 districts, mandals, villages) | lgdirectory.gov.in | Village → mandal → district | bronze → silver | Medium (critical for remap) | T1.2 |
| Village / ward boundaries | Survey of India, Bhuvan (ISRO), AP Space Applications Centre; DataMeet (community) fallback | Polygon | bronze → silver | High (licence, accuracy) | T1.4 |
| 2008 AC / PC boundaries | ECI, DataMeet | Polygon | silver | Medium | T1.5 |
| Form-20 booth results 2014 / 2019 / 2024 | **Received 2026-12-06:** consolidated workbooks `AP_<year>_Assembly_*.xlsx` (sheet "Booth votes <year> Assembly"), built from ECI Form-20 PDFs with row-total checks. Stored as `data/bronze/form20/AP_<year>_Assembly_booths.xlsx` | Booth | bronze → silver (`delim --ingest-form20`) | Medium — see QA notes below | T1.6 |
| Polling stations + roll part localities | CEO Andhra Pradesh | Booth / part | silver | Medium — **aggregates only** | T1.7 |
| SRS fertility / growth | Registrar General of India | State / district | silver | Low | T2.3 |
| Census 2027 | Registrar General of India | Village / ward | bronze → silver | Not yet published | W4 |
| Legal / Commission events | Gazette of India, PRS Legislative Research, ECI press notes, news | Event | stream | Low | T6.4 |

**Personal data rule:** never ingest names, EPIC numbers, ages, or house addresses from electoral rolls. Counts per part/booth only (DPDP Act 2023).

## Form-20 booth results — what the import found (2026-12-06)

| Year | Booths | ACs with booths | ACs OK | ACs to check | Unallocated votes |
|---|---|---|---|---|---|
| 2014 | 40,352 | 174 of 175 | 166 | 8 | 0.78% |
| 2019 | 45,470 | 175 | 159 | 16 | 0.74% |
| 2024 | 46,280 | 175 | 160 | 15 | 0.57% |

Rules applied by `src/delimitation/ingest_form20.py`:
- **Numbering:** 2014 files print united-AP numbers (120–294). Current number = printed − 119 (checked for all 175 ACs).
- **Totals:** "Total valid" excludes NOTA; total votes = valid + rejected + NOTA (true in >99% of booths).
- **Unallocated votes:** party columns are on average 0.6–0.8% short of "Total valid" (minor candidates not captured). Kept as `unallocated_votes`, never dropped.
- **Postal ballots are not in booth data,** so booth sums sit ~1–2% below official AC totals. "Coverage" = booth votes ÷ official winner / runner-up totals; OK = 0.95–1.005.
- **Reservation** read from AC names: 29 SC, 7 ST, 139 GEN (matches AP).
- **2014 Kaikalur (AC 73) has no booth rows:** the source PDF was Gudivada's. Treat as missing; do not impute without a decision.
- **Party codes are kept as printed** (e.g. `CPI(M)` and `CPIM` stay separate; `JaSPa` 2014 is not JSP). Bloc mapping comes later (T0.7).
- The 2014 derived column "NDA (TDP+BJP)" is dropped to avoid double counting.

Silver tables: `booth_results`, `booth_party_votes`, `ac_official`, `booth_qa_by_ac` (with `likely_cause` for every AC to check).

### Five parties + OTHER_PARTIES (decision 2026-12-06)

Silver table `booth_votes_5party` keeps **TDP, YSRCP, JSP (Janasena), BJP, INC** as columns and puts every other party into **OTHER_PARTIES**.
- `OTHER_PARTIES = total valid − (TDP + YSRCP + JSP + BJP + INC)`, so each booth adds up to its printed total valid. This includes the small unallocated amount; `others_listed` and `others_adjustment` show the split.
- Only the column `JSP` counts as Janasena. `JJSP` (2024) and `JaSPa` (2014) are other parties → OTHER_PARTIES.
- `match_status`: `MATCHED` (adds to total valid, and valid + NOTA + rejected = total votes) · `MATCHED_VALID_ONLY` (adds to total valid; booth prints no NOTA/rejected/total) · `TOTAL_VOTES_MISMATCH` (adds to total valid, but printed total ≠ valid + NOTA + rejected) · `KEPT_PARTIES_EXCEED_VALID` (the five parties alone exceed total valid; OTHER_PARTIES = 0, votes left as printed — needs review).

| Year | Matched | Valid only | Total-votes mismatch | Five parties exceed valid |
|---|---|---|---|---|
| 2014 | 37,235 | 2,914 | 202 | 1 |
| 2019 | 42,785 | 2,596 | 8 | 81 |
| 2024 | 43,161 | 2,977 | 0 | 142 |

`ac_votes_5party` sums the same columns per year × constituency.
