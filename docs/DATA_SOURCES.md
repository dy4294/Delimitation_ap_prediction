# Data sources

| Dataset | Source | Grain | Layer | Risk | Task |
|---|---|---|---|---|---|
| Census 2011 — **mandal population + district SC/ST (received 2026-12-06)** | `censusindia` R package data (github.com/saketlab/censusindia, commit a94fce8), from Jolad & Singh (2026), Harvard Dataverse doi:10.7910/DVN/ON8CP8, CC BY 4.0. In `data/bronze/census2011/` | Mandal (names only) / district | bronze → silver (`delim --ingest-reference`) | Medium — secondary source, mandal names have no codes | T1.1 |
| Census 2011 PCA — **mandal level with new-district mapping (received 2026-12-06)** | User workbook `Cencus_for_projections_with_new_district.xlsx` (Sheet1: full PCA by mandal × Rural/Urban, 13 districts, each tagged with its new district). In `data/bronze/census2011/AP_2011_PCA_mandal_new_district.xlsx` | Mandal (with census codes) | bronze → silver (`delim --ingest-census-mandal`) | Low — totals equal the official 4,93,86,799 | T1.3 |
| Census 2011 PCA — **village level (still needed)** | Census of India (censusindia.gov.in, 'PCA TV' tables for the 13 AP districts) — blocked from this workspace; download manually | Village / ward | bronze → silver | Needed for map building (T1.9) and exact 13→28 remap | T1.1 |
| LGD codes (28 districts, mandals, villages) + village/ward → AC mapping — **received 2026-12-06** | Daily Parquet mirror of lgdirectory.gov.in at github.com/ramSeraph/opendata (release `lgd-parquet-latest`, snapshot 2026-12-05); publisher sha256 verified, recorded in `data/bronze/lgd/_source.json` | Village → mandal → district; village/ward → AC | bronze → silver (`delim --ingest-reference`) | Low | T1.2 |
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

## Reference data — what the import found (2026-12-06)

`delim --ingest-reference` writes `lgd_districts`, `lgd_mandals`, `lgd_villages`, `lgd_acs`, `lgd_village_ac`, `lgd_ward_ac`, `census2011_districts`, `census2011_mandals`.

| Check | Result |
|---|---|
| Districts / mandals / villages (LGD, AP) | 28 / 688 / 17,957 |
| Mandals with a 2011 census code | 667 of 688 (21 are post-2011 urban splits, e.g. Vijayawada East/West/North) |
| Assembly constituencies numbered | 175 of 175, unique. LGD ECI code − 119 for 174; Mummidivaram by name (LGD code is wrong) |
| Reservation (from AC names) | 29 SC, 7 ST — matches AP |
| Villages mapped to an AC | 17,822, none to more than one AC |
| Urban wards mapped to an AC | 3,903 in 123 urban local bodies |
| Census 2011, 13 residual districts | population 4,93,86,799; SC 84,45,398 (17.1%); ST 26,31,145 (5.3%) |
| + 7 mandals moved from Khammam in 2014 | brings AP to 4,95,77,103 (the figure the model uses) |

**Known gap — mandal names, no codes.** The census mandal table has names only. Name matching to LGD covers 659 of 672 census mandals (94% of population) automatically; 13 need manual mapping (mostly city mandals split after 2011) and 52 names match more than one LGD mandal. Village-level 2011 population would make the 13→28 district remap exact, because every LGD village carries its 2011 census code.

## Census 2011 by mandal → 28 districts (2026-12-06)

`delim --ingest-census-mandal <xlsx>` writes `census2011_mandal_pca` and `district_population` (read by the allocation stage).

- Workbook: 815 rows (656 rural, 159 urban), 664 mandals, population **4,93,86,799** = official 13-district total; SC 84,45,398 (17.10%), ST 26,31,145 (5.33%).
- New-district mapping agrees with LGD's current district for **100%** of mandals that carry a census code (98% of population). The rest: Visakhapatnam (Urban), split after 2011, and Srisailam — both assigned correctly.
- **Added:** the 5 whole mandals moved from Khammam in 2014 (Kunavaram, Chinturu, VR Puram → Polavaram; Velairpadu, Kukunoor → Eluru), **1,43,841** people, population only (SC/ST unknown, left empty — not zero). Total used: **4,95,30,640**.
- **Not yet included:** villages of Bhadrachalam / Burgampadu transferred in 2014 (≈46,000, mostly in today's Yetapaka mandal, Polavaram district). Needs village-level data.

### First real allocation (263 seats, quota 1,88,329)
- **28-district map:** 27 districts GREEN. **Polavaram RED:** 3,10,952 people = 1.65 seats → 2 seats at −17.4% (or 1 seat at +65%). Adding the ≈46,000 missing villages would bring it to ≈−5% (GREEN), so the village gap decides this district.
- **13-district map:** all 13 GREEN (within ±3.7%).

## Booths → villages / towns (T1.7, 2026-12-06)

`delim --booth-places` writes silver `booth_place` (one row per booth: `unit_type` VILLAGE / TOWN / MANDAL / UNMATCHED, the matching code, `method`, `score`). Booths only match places inside their own AC (LGD village/ward → AC map). No personal data used.

| Year | Village | Town | Mandal only | Unmatched |  (% of valid votes) |
|---|---|---|---|---|---|
| 2014 | 65.9 | 15.6 | 16.9 | 1.5 | |
| 2019 | 56.0 | 16.0 | 24.6 | 3.4 | |
| 2024 | 59.7 | 17.5 | 20.7 | 2.2 | |

Steps: exact cleaned name → hamlet ("X H/O Y" → Y) → town name → fuzzy (≥0.85, clear winner) → neighbour (booths either side in the same place) → town via mandal name → mandal.
**Known limits:** `town_by_mandal` can put a rural booth of a same-named mandal into the town (check before ward-level work); MANDAL-only booths are spread across the mandal's villages later by population weight; village names that are hamlets not in LGD stay at mandal level.
