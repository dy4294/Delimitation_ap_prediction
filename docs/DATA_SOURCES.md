# Data sources

| Dataset | Source | Grain | Layer | Risk | Task |
|---|---|---|---|---|---|
| Census 2011 — **mandal population + district SC/ST (received 2026-12-06)** | `censusindia` R package data (github.com/saketlab/censusindia, commit a94fce8), from Jolad & Singh (2026), Harvard Dataverse doi:10.7910/DVN/ON8CP8, CC BY 4.0. In `data/bronze/census2011/` | Mandal (names only) / district | bronze → silver (`delim --ingest-reference`) | Medium — secondary source, mandal names have no codes | T1.1 |
| Census 2011 PCA — **mandal level with new-district mapping (received 2026-12-06)** | User workbook `Cencus_for_projections_with_new_district.xlsx` (Sheet1: full PCA by mandal × Rural/Urban, 13 districts, each tagged with its new district). In `data/bronze/census2011/AP_2011_PCA_mandal_new_district.xlsx` | Mandal (with census codes) | bronze → silver (`delim --ingest-census-mandal`) | Low — totals equal the official 4,93,86,799 | T1.3 |
| Census 2011 PCA TV — **town, village and ward level (received 2026-12-10)** | Census of India, censusindia.gov.in, PC11_PCA-TV-2810 … 2823 (catalog 6732–6745): 13 residual districts + Khammam. Originals `DDW_PCA28xx_2011_MDDS with UI.xlsx` (URL + sha256 in `pca_tv_source_files.json`) or the extracts `PCA_TV_28xx.csv` / `PCA_TV_WARDS_28xx.csv`, in `data/bronze/census2011/pca_tv/`. Cross-checked against the CD-block files PCA_CDB-28xx (identical for all villages) | Village / town / ward | bronze → silver (`delim --ingest-census-village`) | Low — all district, mandal and SC/ST totals reconcile exactly | T1.1 |
| Census 2011 C-13 single-year age by district and residence | censusindia.gov.in PC11_C13-28 (catalog 1438), `DDW-2800C-13.xls` in `data/bronze/census2011/` | District × rural/urban | used for the 18+ estimate | Low | T1.1 |
| LGD codes (28 districts, mandals, villages) + village/ward → AC mapping — **received 2026-12-06** | Daily Parquet mirror of lgdirectory.gov.in at github.com/ramSeraph/opendata (release `lgd-parquet-latest`, snapshot 2026-12-05); publisher sha256 verified, recorded in `data/bronze/lgd/_source.json` | Village → mandal → district; village/ward → AC | bronze → silver (`delim --ingest-reference`) | Low | T1.2 |
| Village / town / mandal boundaries + 28 districts — **received 2026-12-10** | `datta07/INDIAN-SHAPEFILES` (GitHub, MIT), folder `STATES/ANDHRA PRADESH`: Survey of India village polygons with Census 2011 codes (`vilcode11`, `sdtcode11`) and LGD codes; mandals; current districts. Copy the GeoJSON files to `data/bronze/boundaries/ap/` (`delim --ingest-boundaries <folder>`). **Attribute Survey of India.** Official alternative: SOI Village Boundary Database (onlinemaps.surveyofindia.gov.in, OVSF/-/10, free after sign-in) | Polygon | bronze → silver | Medium — 83% of villages / 95% of population have their own polygon; rest pooled per mandal | T1.4 |
| Census 2011 ward boundaries | **Not available** as open data (wards of 2011 ≠ today's municipal wards). Ward populations exist (T1.1 `census2011_ward_pca`); polygons only for GVMC's current 91 wards | Polygon | — | High — 14 cities are bigger than one seat; needs a decision | T1.4 |
| 2008 AC / PC boundaries — **received 2026-12-10** | Same repo: `ANDHRA PRADESH_ASSEMBLY.geojson` (175 ACs, united-AP numbers 120–294, type GEN/SC/ST) and `ANDHRA PRADESH_parliament.geojson` (25 PCs) | Polygon | silver `ac_2008`, `pc_2008`; each graph node gets its 2008 AC/PC by a point inside it | Medium — cities sit in one AC (split needs wards) | T1.5 |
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

## Census 2011 villages for present-day AP — what the import found (2026-12-10)

`delim --ingest-census-village` writes `census2011_village_pca` (17,582 rows: 17,366 villages + 216 town parts, key `unit_id` = mandal code + census code), `census2011_ward_pca` (2,582 town wards, key `ward_id`, linked by `parent_unit_id`) and **replaces** `district_population` (now complete: Bhadrachalam / Burgampadu villages and SC/ST of the transferred mandals included).

| Check | Result |
|---|---|
| Total population | 4,95,77,103 = official Census 2011 population of present-day AP (13 districts 4,93,86,799 + Khammam transfer 1,90,304) |
| 13 districts × Total/Rural/Urban, 669 whole mandals, district SC/ST | equal to the census totals exactly |
| Khammam transfer (config `khammam_transfer_2014`, CONFIRMED, Act 19 of 2014) | 5 whole mandals; Bhadrachalam 73 villages (Bhadrachalam CT stays in Telangana); Burgampadu 6 villages (11 villages + Sarapaka CT stay) |
| Town rows | 'X (M Corp. + OG)' and 'X (M Corp.)' both appear in a mandal: larger kept; every town = sum of its wards |
| Outgrowths | 101 ward rows are village outgrowths with their own village code; 49 villages flagged `has_urban_outgrowth_part`, 52 have no rural row |
| Current district | LGD village record where matched (needs silver `lgd_villages`); else 2011 mandal → district (T1.3 workbook); mandal mapping differs from published district totals by ≤53 people (Polavaram −40) |
| 18+ (config `adult_18plus_method`, ASSUMED) | ESTIMATE, not electors: (TOT_P − P_06) × C-13 18+/7+ share of the same 2011 district and rural/urban; range 3.41–3.46 crore (est. 3,43,43,355). Never used for boundaries or quotas |
| Census oddities | 124 rows flagged in `anomaly_flag` (extreme sex ratio, household size, child share); values kept as published |

Independent red-team and peer reviews were run before release; no critical findings.

## Boundaries and adjacency graph — what the import found (2026-12-10)

`delim --ingest-boundaries <folder>` (needs T1.1's `census2011_village_pca`) writes `boundary_polygons`, `census_unit_node`, `graph_nodes`, `graph_edges`, `ac_2008`, `pc_2008`. No GIS library needed: neighbouring polygons share exact border points (93% of edges shared).

| Check | Result |
|---|---|
| Source polygons | 15,443 (864 unnamed / forest) |
| Census villages with their own polygon | 82.9% of villages, 95.1% of population (56 recovered by name inside the mandal) |
| Remainder nodes | 405 (one per mandal with gaps; 4.9% of population) — mostly agency mandals (Peda Bayalu, Munchingi Puttu, Gummalakshmipuram…) where SOI draws few village polygons; Kadapa and Kakinada cities have no town polygon |
| Graph | 15,244 nodes, 43,672 edges; all 4,95,77,103 people placed; every district connected after 21 BRIDGE edges |
| Bridges worth a look | Chittoor: Nagari–Nindra–Vijayapuram (1.55 lakh) and Pulicherla–Rompicherla (63k) touch only Tirupati / Annamayya → check the mandal → district mapping against LGD; the rest are islands / enclaves of a few hundred people |
| Big nodes | 33 nodes were larger than half a seat (14 larger than one seat: GVMC 16.98 lakh, Vijayawada 11.2 lakh…). **Split into their 2011 census wards** (rule `split_nodes_above_seat_share` 0.5): 1,282 ward nodes, 19.2% of the population; largest node now 92,942. No 2011 ward polygons exist, so the wards of a city all touch each other and the city's outside neighbours (`CITY`, `CITY_EXT` edges, `ward_adjacency: city_cluster`, ASSUMED): seats inside cities are population-correct but not guaranteed compact. Upgrade path: today's ward polygons with 2011 populations spread onto them |
| Graph after split | 16,496 nodes, 88,966 edges (34,638 CITY, 10,894 CITY_EXT) |
| 2008 AC per node | point-in-polygon; 8 edge nodes have none; city ACs inside one big node get 0 until cities are split |


## Past votes by 2011 mandal (built 2026-12-10)
`delim --mandal-votes` writes silver `booth_mandal` (booth → 2011 mandal, weight, method) and `mandal_votes`
(year × mandal: party votes, valid votes, shares). Inputs: silver booth_votes_5party (T1.6), booth_place (T1.7),
lgd_villages / lgd_mandals (T1.2), census2011_village_pca (T1.1), graph_nodes (T1.4). Aggregates only.
The command prints, per year, the % of valid votes placed by each method; check that `unplaced` is small.

Graph note: detached pieces of a mandal are linked to its main body (`graph_edges.kind = MANDAL_LINK`, rule
`boundary_rules.link_detached_mandal_pieces`): 171 pieces, 1.1% of people, median 1.5 km. Re-run
`--ingest-boundaries` to add them.

## Poll results workbook (received 2026-12-11)
`Total_Results.xlsx` (sheets: Party totals, Booth votes, Constituency Profile, Profile Summary, Status Rules), kept
unchanged in `data/bronze/results/`. 148,156 booth rows: 2014 Assembly (156 ACs) + Lok Sabha, 2019 Assembly
(150 ACs) + Lok Sabha, 2024 Lok Sabha; booth votes cover about 60-70% of official valid votes. Party totals: every
AC / PC for 2014, 2019, 2024 Assembly and Lok Sabha (incl. postal votes). `delim --ingest-results <xlsx>` writes
silver results_booths, results_totals, results_qa, results_qa_ls_segments, booth_mandal, mandal_votes; the
manifest lists every constituency and segment left out and why. Known source issues: party columns swapped in some
constituencies' booth rows; Kaikalur 2014 total has YSRCP under "All other parties"; 2019/2024 rows mostly lack a
verified village or mandal.
