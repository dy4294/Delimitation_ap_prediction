# Data sources

| Dataset | Source | Grain | Layer | Risk | Task |
|---|---|---|---|---|---|
| Census 2011 PCA + Village Directory | Census of India (censusindia.gov.in) | Village / ward | bronze → silver | Low | T1.1 |
| LGD codes (28 districts, mandals, villages) | lgdirectory.gov.in | Village → mandal → district | bronze → silver | Medium (critical for remap) | T1.2 |
| Village / ward boundaries | Survey of India, Bhuvan (ISRO), AP Space Applications Centre; DataMeet (community) fallback | Polygon | bronze → silver | High (licence, accuracy) | T1.4 |
| 2008 AC / PC boundaries | ECI, DataMeet | Polygon | silver | Medium | T1.5 |
| Form-20 booth results 2014 / 2019 / 2024 | ECI / CEO Andhra Pradesh | Booth | bronze → silver | High (PDF OCR, Telugu names) | T1.6 |
| Polling stations + roll part localities | CEO Andhra Pradesh | Booth / part | silver | Medium — **aggregates only** | T1.7 |
| SRS fertility / growth | Registrar General of India | State / district | silver | Low | T2.3 |
| Census 2027 | Registrar General of India | Village / ward | bronze → silver | Not yet published | W4 |
| Legal / Commission events | Gazette of India, PRS Legislative Research, ECI press notes, news | Event | stream | Low | T6.4 |

**Personal data rule:** never ingest names, EPIC numbers, ages, or house addresses from electoral rolls. Counts per part/booth only (DPDP Act 2023).
