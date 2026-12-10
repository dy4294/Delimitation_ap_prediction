# Formulas F1–F15 — plain-language guide

Template for each: **Question → Formula → Plain words → Example → Code**.
Big picture: F1–F8 make the seats fair · F9–F12 predict who wins · F13–F14 explain who gains or loses from the lines · F15 updates population.

| ID | Question | Formula | Plain words | Example | Code |
|---|---|---|---|---|---|
| F1 | How many seats does AP get? | `round_half_up(1.5 × current)` | 50% more seats, rounded normally | LS 25→38, AC 175→263 | `allocation.new_seats` |
| F2 | Fair people per seat? | `population ÷ seats` | The "fair share" each seat should hold | ≈1,88,506 per AC; ≈13,04,661 per PC (2011) | `allocation.quota` |
| F3 | Seats per district? | Largest remainder: floor of `pop ÷ quota`, leftovers to biggest decimals, min 1 | Sharing sweets: full sweets first, extras to whoever was closest | 10.61 → 10 seats, high in queue for 11th | `allocation.allocate_seats` |
| F4 | Can a district's seats be fair? | `(district pop ÷ district seats − quota) ÷ quota` | Warns before drawing maps if a district is squeezed | 11 seats → −3.5% GREEN | `allocation.district_deviation`, `feasibility_status` |
| F5 | How unequal is a seat / map? | `(seat pop − quota) ÷ quota`; `MAL = ½ Σ |seat share − pop share|` | +8% = voters count slightly less; MAL 0 = perfect | ±10% rule | `allocation.seat_deviation`, `malapportionment` |
| F6 | How many ACs per PC? | `x×7 + (38−x)×6 = 263` | Doesn't divide evenly, so 3 PCs hold 6 | 35×7 + 3×6 | `allocation.pc_composition` |
| F7 | Which seats are SC/ST? | `round(seats × share)`; highest share first, SC spread across districts | Reservation follows population | 45 SC, 15 ST of 263 ACs; 6 SC, 2 ST of 38 PCs (2011, present-day AP incl. the 2014 Khammam transfer: SC 17.08%, ST 5.53%) | `reservation.assign_reservation` |
| F8 | Which seats for women? | `round(n ÷ 3)` inside SC, ST, GEN; chance 1/3 per seat | One in three, method not yet known | 88 of 263 ACs (15 SC + 5 ST + 68 GEN); 13 of 38 PCs | `reservation.women_seat_counts` |
| F9 | How would a new seat have voted? | `Σ weight × booth votes`, weight = electors share | Booths are buckets; pour them into new seats | 60/40 split of 500 → 300/200 | `crosswalk.reaggregate` |
| F10 | Do alliance votes add up? | `lead + efficiency × partners` | Not every supporter follows the alliance | 40+0.9×11 = 49.9% | `votes.alliance_vote` |
| F11 | Change support safely? | Log-odds → add swing → softmax | Dimmer switch: never below 0, always 100% | 55/40/5 → 52.5/42.2/5.3 | `votes.apply_swing` |
| F12 | Who wins, how sure? | 10,000 simulated elections | Roll dice many times, report range | mean, 5–95%, P(≥132) | `simulate.monte_carlo` |
| F13 | Does the draft map favour anyone? | `draft seats − median ensemble seats` | Same votes, only the lines change | 160 − 150 = +10 | `effects.map_effect`, `ensemble_percentile` |
| F14 | Which MLAs are hit? | `shared ÷ (old + new − shared)` | 1 = same seat, 0 = new seat; flag < 0.5 or reservation flip | 1.5/(2+1.9−1.5) = 0.63 | `effects.overlap_score` |
| F15 | Population today? | `P0 × (1 + g)^years` | Compound interest for people | 20L at 1% × 16y ≈ 23.5L | `projection.project` |

## Seed map (T3.1) in plain words
Draw a random tree linking every building block of a district to a neighbour. Cutting one branch leaves two connected pieces, so cut off a branch holding a seat's worth of people (within ±10% of the state quota) whose leftover can still be shared into the remaining seats; repeat until the district has its seats. Every seat is contiguous by construction. `seed.seed_district`, stage `seed_maps`.

## Map simulator (ReCom) in plain words
Start with the legal seed map → pick a random border between two seats → merge those two seats → draw a random tree over the merged area and cut it where both halves are within ±10% of the state quota → repeat (config `model.ensemble`: 4 chains × 10,000 steps, keep every 10th after a 10% burn-in, store 1,000 maps per district). Seats never cross district lines; statewide map m = map m of every district. If the chains agree (R-hat < 1.05 on cut edges, population spread, highest SC / ST seat share) we have explored enough. Pure Python (`ensemble.recom_chain`), no GerryChain needed; stage `ensemble`, benchmark `delim --benchmark-ensemble`.

## Lok Sabha seats from assembly seats (T3.3) in plain words
Each simulated map has 263 assembly seats (ACs). F6 says 35 Lok Sabha seats (PCs) get 7 ACs and 3 get 6. `pc.group_pcs` treats each AC as one dot, joins dots whose ACs touch (also across district lines), draws a random spanning tree and cuts off one PC at a time: a piece whose AC count is still needed and whose population is within ±10% of the PC quota (state population ÷ 38, rule `pc_tolerance`). It keeps going until every PC is cut, and retries with a new tree when no cut works. An AC is never split. Note: 263 ÷ 38 = 6.92 ACs per PC on average, so 6 average-sized ACs fall about 13% short of the quota. A 6-AC PC is legal only if its ACs average at least ~4% above the AC quota, which the ACs' own ±10% spread allows. With exactly equal ACs (toy tests) it is impossible, and `group_pcs` raises an error.

## Reservation on every map (T3.5) in plain words
For each simulated map, `stage_reservation` adds up the 2011 SC and ST population of every assembly seat (AC) and Lok Sabha seat (PC), then applies F7.
- **Counts** come from the state's own shares: 17.08% SC gives 45 SC ACs and 6 SC PCs; 5.53% ST gives 15 ST ACs and 2 ST PCs. The count is the same on every map; which seats get it is not.
- **ACs:** ST seats are the 15 with the highest ST share (`reservation_order: ST_first`). SC seats are then spread across districts in proportion to each district's SC population (`sc_district_spread`, 2008 practice), taking the highest-SC-share seats inside each district. So an SC seat in a low-SC district can have a lower SC share than a general seat in a high-SC district. That is the spread rule working, not a bug.
- **PCs:** same order, but no district cap, because PCs cross district lines (`pc_sc_district_spread: false`).
- **Women (F8):** the selection method is not yet known, so no seat is named. Each seat carries its category's chance (SC 15/45, ST 5/15, GEN 68/203; PCs 2/6, 1/2, 10/30).
- **Ranges:** across maps, each district's number of SC and ST seats is stored as mean, p05 and p95 (`reservation_district_range`).

## Two rules juniors must remember
1. Never use Python `round()` for seats (262.5 → 262). Use `round_half_up`.
2. Boundaries use **population**; votes use **electors**.
