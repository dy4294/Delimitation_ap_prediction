# Formulas F1–F15 — plain-language guide

Template for each: **Question → Formula → Plain words → Example → Code**.
Big picture: F1–F8 make the seats fair · F9–F12 predict who wins · F13–F14 explain who gains or loses from the lines · F15 updates population.

| ID | Question | Formula | Plain words | Example | Code |
|---|---|---|---|---|---|
| F1 | How many seats does AP get? | `round_half_up(1.5 × current)` | 50% more seats, rounded normally | LS 25→38; AC 175 × 1.5 = 262.5 (then F1b → 266) | `allocation.new_seats` |
| F2 | Fair people per seat? | `population ÷ seats` | The "fair share" each seat should hold | ≈1,86,380 per AC (266); ≈13,04,661 per PC (2011) | `allocation.quota` |
| F3 | Seats per district? | Largest remainder: floor of `pop ÷ quota`, leftovers to biggest decimals, min 1 | Sharing sweets: full sweets first, extras to whoever was closest | 10.61 → 10 seats, high in queue for 11th | `allocation.allocate_seats` |
| F4 | Can a district's seats be fair? | `(district pop ÷ district seats − quota) ÷ quota` | Warns before drawing maps if a district is squeezed | 11 seats → −3.5% GREEN | `allocation.district_deviation`, `feasibility_status` |
| F5 | How unequal is a seat / map? | `(seat pop − quota) ÷ quota`; `MAL = ½ Σ |seat share − pop share|` | +8% = voters count slightly less; MAL 0 = perfect | ±10% rule | `allocation.seat_deviation`, `malapportionment` |
| F1b | Assembly total | nearest multiple of 38 to 1.5 × 175 | Delimitation Act 2026 s.8 first proviso read with s.10: Assembly seats an integral multiple of Lok Sabha seats | 262.5 → 266 | `allocation.assembly_total` (rule `ac_total_rule`; 263 in scenario alt_263) |
| F6 | How many ACs per PC? | `x×7 + (38−x)×6 = total` | With 266 every PC has 7; with 263, 3 PCs hold 6 | 38×7 (or 35×7 + 3×6) | `allocation.pc_composition` |
| F7 | Which seats are SC/ST? | `round(seats × share)`; highest share first, SC capped per district (DA 2026 s.9(1)(c), (d)) | Reservation follows population | 45 SC, 15 ST of 266 ACs; 6 SC, 2 ST of 38 PCs (2011, present-day AP incl. the 2014 Khammam transfer: SC 17.08%, ST 5.53%). Knife-edge: an SC share of 17.1053% or more (6.5 / 38) gives 46 SC ACs and 7 SC PCs. alt_37: 44 SC, 14 ST of 259; 6 SC, 2 ST of 37 | `reservation.assign_reservation` |
| F8 | Which seats for women? | total = `round(all seats ÷ 3)` (DA 2026 s.8(c): 'as nearly as may be, one-third'); SC, ST women = `round(n ÷ 3)` inside SC, ST; GEN = the rest | One in three of the total, rotated; method not yet known | 89 of 266 ACs (15 SC + 5 ST + 69 GEN); 13 of 38 PCs; alt_37: 86 of 259, 12 of 37 | `reservation.women_seat_counts` |
| F9 | How would a new seat have voted? | `Σ weight × booth votes`, weight = electors share | Booths are buckets; pour them into new seats | 60/40 split of 500 → 300/200 | `crosswalk.reaggregate` |
| F10 | Do alliance votes add up? | `lead + efficiency × partners` | Not every supporter follows the alliance | 40+0.9×11 = 49.9% | `votes.alliance_vote` |
| F11 | Change support safely? | Log-odds → add swing → softmax | Dimmer switch: never below 0, always 100% | 55/40/5 → 52.5/42.2/5.3 | `votes.apply_swing` |
| F12 | Who wins, how sure? | 10,000 simulated elections | Roll dice many times, report range | mean, 5–95%, P(≥132) | `simulate.monte_carlo` |
| F13 | Does the draft map favour anyone? | `draft seats − median ensemble seats` | Same votes, only the lines change | 160 − 150 = +10 | `effects.map_effect`, `ensemble_percentile` |
| F14 | Which MLAs are hit? | `shared ÷ (old + new − shared)` | 1 = same seat, 0 = new seat; flag < 0.5 or reservation flip | 1.5/(2+1.9−1.5) = 0.63 | `effects.overlap_score` |
| F16 | Does a reference plan agree with the model? | rules on both; `shared people ÷ ref seat people`; weighted share of maps drawing the same mandal set | Lay two maps over each other and count who lands in the same seat | Mangalagiri-1: 3 of 3 mandals shared, same set on 53% of maps | `benchmark.compare_plan` (stage `benchmark`) |
| F17 | How can a district's seats be formed? | share of maps with each mandal set per seat (guideline-weighted); share of statewide maps with each Lok Sabha shape and neighbour | Count how often each shape turns up in thousands of legal maps | Nellore: 1 whole Lok Sabha seat on 85% of maps; shares one with Tirupati on all maps | `mandals.seat_combos`, `district_probs.district_patterns` (stage `mandals`) |
| F18 | Fewest two-district Lok Sabha seats? | exact count over districts: each PC = 7 ACs from ≤ 2 neighbouring districts | List every way to pair districts' leftover Assembly seats, keep those with the fewest pairs | 19 shared seats; 1,008 plans; 420 within ±5%; 4 pairings in every plan | `pc_plans.summarise` (stage `mandals`) |
| F15 | Population today? | `P0 × (1 + g)^years` | Compound interest for people | 20L at 1% × 16y ≈ 23.5L | `projection.project` |

## Seed map (T3.1) in plain words
Draw a random tree linking every building block of a district to a neighbour. Cutting one branch leaves two connected pieces, so cut off a branch holding a seat's worth of people (within ±10% of the state quota) whose leftover can still be shared into the remaining seats; repeat until the district has its seats. Every seat is contiguous by construction. `seed.seed_district`, stage `seed_maps`.

## Size limit: state or district average (scenario alt_dtol, 2026-12-12) in plain words

Every Assembly seat must be within ±10% (rule `tolerance`) of an average seat. *Which* average is rule
`tolerance_basis` (ASSUMED), set per scenario:

- `state` (scenario **base**): the state average seat, population ÷ 266 = 186,380. Stricter.
- `district` (scenario **alt_dtol**): the district's own average seat, district population ÷ its seats, as the 2008
  Delimitation Commission Guidelines word the rule. `allocation.seat_quotas()` gives the number per district; the seed
  map and the map simulator use it for that district's limits.

Why it matters: Alluri S.R. has 604,047 people and 3 seats, 201,349 per seat, 8% above the state average. Under
`state` no division of its 11 whole mandals into 3 connected seats fits (every map must split a mandal by villages, so
only a couple of sets appear); under `district` 8 whole-mandal divisions fit, including the reference plan's (whose
Paderu seat is +13.8% of the state average but +5.4% of Alluri's). Seat sizes on the dashboard are still shown against
the state average; `ensemble_maps.deviation_basis` holds the size against the scenario's own limit, and seats are not
flagged red against the state average in alt_dtol.

## Map simulator (ReCom) in plain words
Start with the legal seed map → pick a random border between two seats → merge those two seats → draw a random tree over the merged area and cut it where both halves are within ±10% of the state quota → repeat (config `model.ensemble`: 4 chains × 10,000 steps, keep every 10th after a 10% burn-in, store 1,000 maps per district). Seats never cross district lines; statewide map m = map m of every district. If the chains agree (R-hat < 1.05 on cut edges, population spread, highest SC / ST seat share) we have explored enough. Pure Python (`ensemble.recom_chain`), no GerryChain needed; stage `ensemble`, benchmark `delim --benchmark-ensemble`.

## Lok Sabha seats from assembly seats (T3.3) in plain words
Each simulated map has 266 assembly seats (ACs), so F6 gives every Lok Sabha seat (PC) exactly 7 ACs (scenario alt_263: 35 PCs of 7 and 3 of 6). `pc.group_pcs` treats each AC as one dot, joins dots whose ACs touch (also across district lines), draws a random spanning tree and cuts off one PC at a time: a piece whose AC count is still needed and whose population is within ±10% of the PC quota (state population ÷ 38, rule `pc_tolerance`). It keeps going until every PC is cut, and retries with a new tree when no cut works. An AC is never split. Note (alt_263 only): 263 ÷ 38 = 6.92 ACs per PC on average, so 6 average-sized ACs fall about 13% short of the quota. A 6-AC PC is legal only if its ACs average at least ~4% above the AC quota, which the ACs' own ±10% spread allows. With exactly equal ACs (toy tests) it is impossible, and `group_pcs` raises an error. **Continuity with 2008 (rule `pc_continuity_2008`, ASSUMED):** links between ACs whose people mostly sat in different 2008 Lok Sabha seats cost extra, and ties go to the fewest 2008 seats mixed; no 2008 AP Lok Sabha seat crossed the Krishna, so this also avoids river-crossing seats. Seats are then numbered north to south in latitude bands, zig-zagging east-west (2008 practice). **District preference (rule `pc_district_preference`, ASSUMED, 2026-12-11):** as in the 2008 delimitation, a PC stays inside one district where practicable. Links between ACs of different districts cost extra in the random spanning tree, so a district's ACs are joined first, and among the legal cuts the ones whose PC lies in the fewest districts are taken. A district of 11 ACs then usually holds one whole PC of 7, and its other 4 ACs join a neighbour's PC. Set the rule to 0 to ignore districts.

## Reservation on every map (T3.5) in plain words
For each simulated map, `stage_reservation` adds up the 2011 SC and ST population of every assembly seat (AC) and Lok Sabha seat (PC), then applies F7.
- **Counts** come from the state's own shares: 17.08% SC gives 45 SC ACs and 6 SC PCs; 5.53% ST gives 15 ST ACs and 2 ST PCs. The count is the same on every map; which seats get it is not.
- **ACs:** ST seats are the 15 with the highest ST share (`reservation_order: ST_first`). SC seats are then spread across districts (`sc_district_spread`, DA 2026 s.9(1)(c), 2008 practice): going down the statewide SC-share ranking, a district takes a seat only while it is under its cap (its share of the State's SC population × the SC seats, at least 1); any places left are then filled statewide. So an SC seat in a low-SC district can have a lower SC share than a general seat in a high-SC district. That is the spread rule working, not a bug.
- **PCs:** same order and the same cap; a PC is based in its main district (the one holding most of its people), and a district's cap comes from the SC population of the PCs based in it (`pc_sc_district_spread: true` since 0.25.0; before that the top 6 statewide, with no spread).
- **Women (F8):** the selection method is not yet known, so no seat is named. Each seat carries its category's share reserved for women, not a probability (SC 15/45, ST 5/15, GEN 69/206 of 266; PCs 2/6, 1/2, 10/30). Women's seats are allotted by rotation (s.8 second and third provisos), so a seat's status can change between elections.
- **Ranges:** across maps, each district's number of SC and ST seats is stored as mean, p05 and p95 (`reservation_district_range`).

## Keeping mandals whole (map simulator) in plain words
The 2008 Delimitation Commission built assembly seats from whole mandals wherever population allowed. The simulator does the same in two steps (rule `mandal_surcharge`, ASSUMED):
1. **Trees follow mandal lines.** Every link between two villages of *different* mandals gets an extra weight (`mandal_surcharge`, 1.0) on top of its random weight, so the random tree links each mandal internally first (GerryChain's "region surcharge").
2. **Cut on a mandal line if possible.** Of the cuts that give two legal seats, one on a mandal line is taken if any of the step's trees offers one (`mandal_cut_search: all_trees`); a mandal is split only when none does.
Detached bits of a mandal (mostly census villages without their own polygon, 1.1% of people) are linked to the mandal's main body when the graph is built (`MANDAL_LINK`), so a mandal is one piece.
Result on the real graph (short run): mandals kept whole went from 183 to 594 of 671 (92% of those small enough to fit in one seat); a seat now holds about 3 mandals instead of 6. The 25 mandals bigger than a seat are always split. Cost: about 2.6× slower; `first_tree` is faster and keeps about 84%.

## Predicted seats and past votes in plain words
- **Predicted map:** of all simulated legal maps, the one that agrees most with the others. For every pair of mandals we know how often they share a seat (p). A map scores `2p − 1` for every pair it puts together; the highest total over the whole state wins. It is one statewide map, so its SC/ST seats and Lok Sabha seats are consistent. "Same grouping in X% of maps" says how settled each predicted seat is.
- **Past votes by mandal** (`delim --mandal-votes`): each 2014/2019/2024 booth goes to one 2011 mandal: via its village's census code, else its LGD mandal, else the mandal name printed on Form 20 in its district, else shared over its 2008 AC's mandals by estimated adults. Unplaceable booths are counted, never guessed. Weights per booth sum to 1 (golden rule 6).
- **Poll results workbook** (`delim --ingest-results Total_Results.xlsx`; preferred over Form-20 files). Booth votes 2014/2019 Assembly + Lok Sabha and 2024 Lok Sabha, plus official constituency totals for every election (2024 Assembly: totals only). Checks before use, the same for every party:
  - the workbook's "All other parties" already includes BJP, so BJP is taken out of it (checked: Total = All other + TDP + YSRCP + INC + JnP on every booth);
  - 2014 uses united-AP numbers (120–294 → 1–175); 2019/2024 already use 1–175;
  - a constituency's booths are dropped if any party's share differs from the official total by more than 10 points (`results_qa_max_share_diff`; found 36, mostly swapped party columns); a Lok Sabha segment is dropped if a party that stood nearly everywhere differs from that year's Assembly result by more than 20 points (`results_qa_ls_segment_max_gap`; 25 segments);
  - an official total with 0 for a party that stood nearly everywhere *and* a large "other" share is a filing error (`results_qa_other_share_for_missing_party`; found: Kaikalur 2014);
  - Assembly constituencies without usable booths use the official totals spread over their mandals by adults (shown as "located 0%": the constituency average).
  Booths are then placed: reported mandal → village name → same polling-station number in an earlier year (validated: 92–97% same mandal) → spread by adults. Check: adding up all mandals reproduces the official statewide shares within about 0.5 points.
- **Votes on a predicted seat:** the votes of its mandals; a mandal split between seats is shared by estimated adults (18+), the closest census figure to electors (rule `seat_vote_weights`, ASSUMED). The range (5–95%) is the same seat area across all simulated maps. These are past results on new lines, not a forecast (T4.5).

## Map page in plain words
- **Outlines** (`delim --map-shapes`): village, mandal and 2008 constituency boundaries, simplified (Douglas-Peucker, `model.map_shapes`) so a district draws quickly. Display only.
- **Where today's constituency goes:** every village block carries its 2008 constituency and its seat on the predicted map; the table adds up people per new seat. City wards have no 2008 constituency in the census, so constituencies lying wholly in a city (Guntur East/West, Visakhapatnam East/South/West, Rajahmundry Urban, Nellore Urban, Kurnool) show how the whole city is shared.
- **Party record by mandal:** for each of 2014, 2019, 2024 (Assembly or Lok Sabha), the party **led** a mandal if it had the most votes among the named parties there, and had a **majority** if it had over half of valid votes. Counts of 3, 2, 1 or 0 colour the mandals on one scale used for every party. Where a mandal's votes come from constituency totals, it shows the constituency average.

## Mandal sets per seat, weighted by the Commission's guidelines (review 2026-12-11) in plain words
A new seat is not fixed. Each seat of the map shown is followed through every simulated map by its **core node**,
its most populous village or city ward. A big mandal or city can be shared by several seats; a core node belongs to
exactly one. On each map, the seat's set is the mandals with at least 10% of their people in it ("part" when the
mandal is split). The map shown is the single statewide map whose seats' sets are the most common under the weights.
It is one map for the whole state, because reservation and Lok Sabha seats are decided per statewide map. So in some
seats the set on the map is not the most likely option, and the page marks which option is on the map. For each seat we list the sets and their **chance**.
The rules come from the Delimitation Act 2026 s.9(1)(a) (same wording as the repealed 2002 Act) and the 2008 Commission's Guidelines and Methodology:
- seats inside one district;
- contiguous;
- the lowest administrative unit is never broken;
- within ±10% of the average;
- sub-divisions and tehsils (here: mandals) intact where practicable;
- geographically compact, with regard to physical features, communication and public convenience.

The first four hold on every simulated map. The next ones are preferences, so each map gets a **weight**
(`sop_weighting`, ASSUMED). The weight halves for:
- each *avoidable* mandal split (pieces beyond what the mandal's population forces);
- every 20% more village-to-village links cut than the district's most compact map;
- every 5 points of extra mean population deviation.

Chance = sum of the weights of the maps where the seat has that set ÷ sum of all weights.

The page also shows how many maps the weighting is "worth" (effective number of maps). Not modelled yet:
- revenue divisions;
- rivers, hills and forests as barriers;
- roads (communication);
- the north-to-south drawing order.

## Past votes: guards before anything is shown (review 2026-12-11) in plain words
Past votes describe where support came from; these guards stop them from saying more than the data can
(`config.vote_quality`, status ASSUMED; they never change a seat count, boundary or reservation):
1. **Not on the ballot is not 0%.** A party with no votes in a mandal-year did not stand there (alliance seat-sharing,
   e.g. TDP in the 2024 Lok Sabha seats given to JSP or BJP). It is stored as missing and shown as "not on the
   ballot", and that year is not counted against the party.
2. **Too few votes counted.** Coverage = valid votes / estimated adults of the mandal. Below 30% the mandal-year is
   left out. A seat's share is shown only when at least 80% of its adults live in mandals with usable votes, and
   only over the votes where the party stood (at least 80% of them).
3. **First means first.** A party "came first" when it beat every other named party *and* all other parties
   combined; "close" = top two within 1 point. A pattern (every time / most / some / never) needs at least 2 elections.
4. **NDA bloc** = TDP + JSP + BJP, only in years they fought together (2014, 2024; `alliance_contested_together`).
5. **Reservation varies by map.** Each seat shows on how many simulated maps the area of the seat (the seat holding
   its largest mandal) is reserved SC or ST, e.g. "SC, 14/20 maps".

## Two rules juniors must remember
1. Never use Python `round()` for seats (262.5 → 262). Use `round_half_up`.
2. Boundaries use **population**; votes use **electors**.

## Possible mandals and Assembly seats per Lok Sabha seat (2026-12-11) in plain words
A Lok Sabha seat is not fixed either. Each Lok Sabha seat of the map shown is followed through every simulated map by
its **largest Assembly seat** (itself followed by its core node, see above): on map *m* it is the Lok Sabha seat that
holds that Assembly seat. On each map we list the mandals with at least 10% of their people in it ("part" when split)
and the Assembly seats of the map shown whose core node is in it. The **chance** of a mandal or Assembly seat is the
share of maps where it is in, with maps weighted by the anchor seat's district guideline weight (`sop_weighting`).
Output: `pc_mandal_odds` (pc_no, mandal_code, maps, p, p_sop, p_part) and `pc_ac_odds` (pc_no, ac_id, maps, p, p_sop).
Display only; the Lok Sabha grouping itself follows the rules of `pc_grouping` (F6).


## Benchmarking a reference plan (F16, 2026-12-12) in plain words

A *reference plan* is one finished map made elsewhere (for example a district-by-district plan of 38 Lok Sabha and
266 Assembly seats built from 2011 mandals). `delim --ingest-plan path/to/mapdata.json` keeps the file as received in
`data/bronze/reference_plans/` and writes its seats and mandals to silver. `delim --stage benchmark` then compares it
with the latest model run. The Benchmark page only shows the results.

1. **Mandal names.** Each reference mandal gets our 2011 mandal code: same name in the same district, else one name
   starting with the other, else a close spelling, else a unique name elsewhere in the state. Mandals created after
   2011 use the `mandal_name_aliases` rule (Nellipaka → Bhadrachalam). Every match and miss is kept in
   `benchmark_match`.
2. **Rule checks.** The same checks for both plans: seat totals, SC / ST seats, largest Lok Sabha deviation, Assembly
   seats beyond ±10% of the state average and of the district average (2008 guideline), Lok Sabha seats inside one
   district or over 3+ districts, Lok Sabha seats across the Krishna (rule `krishna_banks`), mandals split between
   Assembly seats. The reference plan is checked on its own population figures; ours on every simulated map (mean,
   5th / 95th percentile) and on the shown map. "Closer to the rule" = the reference value lies outside our 5–95%
   range on the better side.
3. **Same mandal set.** A mandal is in a seat's set if ≥ 10% of its people are in the seat or it gives ≥ 10% of the
   seat's people (rule `set_member_share`, as on the Seat explorer). For each reference seat: the weighted share of
   simulated maps where some seat of ours has exactly that set (weights = the Commission-guideline weights used for
   the other pages), the share with a close set (≥ 80% the same mandals, Jaccard), and the most common closest set.
4. **Same seat.** Each reference seat is matched to the seat on our shown map sharing most of its people. Inside a
   mandal split by either plan the villages of each piece are unknown, so shared people = the smaller of the two
   pieces (an upper bound). "People in the same Assembly seat" = shared people ÷ all people, over all seats.
5. **What it is not.** It does not say which plan is right. A reference plan that breaks a rule is shown as breaking
   it; one that differs from the model may still be legal.


## District probabilities (F17, 2026-12-12) in plain words

The Districts page's "Seat options & Lok Sabha" tab (formerly the District probabilities page) answers two questions for one district.

1. **Assembly seats.** The district's seats come from F3 (population ÷ ideal seat size, largest remainder). For each
   seat of the shown map, the simulator follows the seat's core across every simulated map and notes which mandals
   it holds (a mandal counts if ≥ 10% of its people are in the seat, or it gives ≥ 10% of the seat's people; rule
   `set_member_share`). Identical mandal lists are one *set*. A set's chance = the share of maps with that set,
   weighted towards maps that keep mandals whole, are compact and balanced (`sop_weighting`). Up to 10 sets per seat
   are stored; the rest are shown as "rarer sets".
2. **Lok Sabha seats.** Each Lok Sabha seat is 7 whole Assembly seats. On every simulated statewide map, a district's
   Lok Sabha seats are *whole* (all 7 in the district) or *shared* (some from a neighbour). The *shape* of a map for
   a district = number of whole seats + how many Assembly seats it gives to each shared one ("1 whole · 2 shared
   (4 + 2 Assembly seats here)"). Shape chance = share of maps with that shape (each map counts once). For every
   neighbour: the share of maps where they share a Lok Sabha seat, and the average Assembly seats each side gives.
   Written by the mandals stage as `district_pc_patterns`, `district_pc_partners`, `district_pc_counts`.


## What the "chances" are, and are not (red-team review 2026-12-12)

Every chance on the dashboard is a **share of simulated maps**: the simulator (ReCom with a whole-mandal preference)
draws legal maps, and a chance is how often something appears among them, weighted towards maps that keep mandals
whole, are compact and balanced. It is **not** the probability that the Commission draws it: the simulator's own
target distribution is not defined, the weights are relative to the best map in the sample, and a quick run has few
maps. Read the numbers as "how common this is among legal maps that follow the 2008 practice", and compare seats or
sets with each other rather than reading any one number as a forecast. Lok Sabha groupings are one greedy grouping per
statewide map (pc.py), so their shares describe that procedure. Known limits being worked on: convergence checks
shown on the dashboard, matching seats across maps by people overlap instead of a core village, and vote figures
with placement uncertainty (2024 Assembly mandal figures are constituency totals spread by adults).


## Exact district-level Lok Sabha plans (F18, 2026-12-12) in plain words

The shared reference plan grouped AP's districts into Lok Sabha seats by hand: every seat is 7 whole Assembly seats
from at most 2 districts, with as few two-district seats as possible. `pc_plans` does the same exhaustively. A
district with n Assembly seats fills whole seats of 7 and gives its other seats (its leftover, or leftover + 7, rule
`plan_extra`) to seats shared with touching districts. A dynamic programme over the districts in breadth-first order
finds the fewest shared seats, counts every plan that reaches it, and lists them (rule `plan_limit`). Balance uses
district-average Assembly seats (a seat of 4 from A and 3 from B holds 4 x avg(A) + 3 x avg(B) people); plans are
counted within ±10% (rule `tolerance`) and ±5% (rule `plan_tight`). On the reference plan's district counts it
reproduces its figures exactly: 19 two-district seats, 1,008 plans, 420 within ±5%, and four pairings in every plan
(Anakapalli + Kakinada, Chittoor + Tirupati, East + West Godavari, Eluru + Krishna). The page also shows each
district's options across the plans and the best-balanced plan, next to how our simulated maps group the same
districts (they keep 2008 cores and allow 3 districts, so they share more seats).


## District sets (F19, 2026-12-12) in plain words

The Districts page's "Divisions" tab (formerly the District sets page) shows whole divisions of a district instead of seat-by-seat chances. On every simulated map a
district's mandals are split among its Assembly seats; maps with exactly the same split form one *set*
(`mandals.district_sets`, written by the mandals stage as `district_sets`, top 20 per district). Seats are not named:
each is a group of mandals numbered north to south, lettered A, B, C… by their lowest number, e.g. "Set 1 · Seat A:
2, 3, 4 · Seat B: 1, 5–7". Membership uses the same 10% rule as elsewhere (`set_member_share`); a split mandal shows as
"part of" in each seat it touches. A set's percentage is the share of the district's maps with that split, weighted
towards whole mandals, compact and balanced seats (`sop_weighting`); seats that differ from Set 1 are highlighted.
Each set also keeps `example_map`, its highest-weighted map. Clicking a mandal zooms the map to its villages, coloured
by their seat on that example map, so a split mandal shows which villages go where. The page loads one district at a
time so village names can be drawn.

**SC / ST per set (2026-12-12).** Reservation is decided on each statewide map, so the same set can carry an SC or
ST seat on some maps and not others. The mandals stage stores, for every seat of every set (`district_sets` fields
"sc" / "st") and every per-seat set (`seat_combos.p_sc` / `p_st`), the guideline-weighted share of the maps with that
set on which the seat is SC / ST. Display rule, the same in every view: a seat counts as SC / ST in a set only when
that share is at least 50% (tag "SC · 74%"); below that it is General, with the share shown ("General · SC 20%"), so
the tags add up to the district's reserved-seat count. One colour scale everywhere (`dashboard.RES_SCALE`: SC purple,
ST orange, chosen to stay apart for colour-blind readers), in three shades: under 50%, 50–80% and 80%+ of maps. Views:
"Colour seats by: Reserved seats" and "Highlight: SC / ST" on Divisions, Seat options and Seat explorer, and mode
"Reserved seats" on Map & past votes. While Lok Sabha reservation is not computed, the Lok Sabha views show the
Assembly seats and say so.

## Urban / rural mix of the seats (F20, 2026-12-12) in plain words

Census 2011 marks every village Rural and every town (statutory and census towns) Urban. A building block's
**urban people** are the people in its towns; a city ward that became its own block is all urban, and a big town
split into wards is counted in its wards only, never twice (`urban.node_urban_population`). The stage checks that the
urban total on the graph matches the census (within 1%).

A seat's **urban share** = urban people in its blocks ÷ all people in its blocks. Population, not electors (golden
rule 2). Seat type, with cut-offs in config (`urban_rural_cut` 0.25, `urban_urban_cut` 0.50, both ASSUMED, display
only):

| Urban share | Type |
|---|---|
| under 25% | Rural |
| 25% to under 50% | Semi-urban (towns combined with villages) |
| 50% or more | Urban |

Example: a seat of 2,00,000 people, 70,000 of them in a town → 35% → Semi-urban.

Written by the `urban` stage (needs a mandals run; no new simulation):
- `urban_seats`: per seat of the shown map, its urban share and type there; across the maps that hold the same core
  block (as elsewhere, `mandals.seat_track`) the mean, 5th and 95th percentile of the share, and the share of maps on
  which it is Rural / Semi-urban / Urban.
- `urban_mix`: for the state and each district, per type: seats on the shown maps, and the mean and 5th–95th
  percentile across maps; the average people per seat of that type and its average deviation from the state average
  seat (are urban seats larger than rural ones, i.e. is an urban vote worth less?); SC and ST seats of that type
  (mean across maps). The scope's urban share of people is the same on every map.

Plain maps are counted equally here (no guideline weighting), like the other "middle 90% of maps" ranges.

## Towns kept whole and city seats (F21, 2026-12-17) in plain words

**What the law says.** No law asks for urban or rural seats, or for a number of urban seats in proportion to urban
people: not the Delimitation Act 2026, not Art 170, not the 2008 Guidelines. The Act's s.9(1)(a) asks for regard to
"existing boundaries of administrative units"; the 2008 Guidelines (Annexure IV) list AP's urban units as Municipal
Corporation / Municipality / Ward and its rural units as District / Mandal / Village. In 2008 the Commission kept every
town smaller than a seat whole (usually with its own and neighbouring rural mandals), formed big-city seats from blocks
of wards (Visakhapatnam East / South / North / West, Guntur East / West), and gave a city slightly over one seat a
"City" seat plus a "Rural" seat holding the leftover wards and the surrounding mandals (Rajahmundry, Kakinada, Nellore).
Towns and villages were mixed routinely, so the model never separates urban from rural.

**Blocks.** A town bigger than half an average seat is split into its Census 2011 wards (a "city"); any other town is
one block, which the simulator never splits. A block belongs to a town if at least `town_node_share` (half) of its
people live there; a ward always belongs to its town.

**The town rule (scenario alt_urban only).** Exactly like mandal integrity: every link between blocks of different
towns (town-village, city ward-outside) gets `town_surcharge` added to its random weight, and when a merged pair of
seats is re-split, a cut that splits no mandal and no town is taken first; otherwise the cheapest cut. Seats stay legal
(population, contiguity, districts) at every step. With the rule off (base, alt_dtol, alt_37) the simulator draws the
same random numbers and makes the same maps as before.

**Measures (every scenario, mean and 5th-95th percentile across maps):**
- *city seat*: a seat with at least `city_seat_share` (90%) of its people in one town;
- *mixed city seat*: holds some city wards but is not a city seat;
- *pieces* of a city: seats holding any of its people; *fewest possible* = its people / the largest legal seat,
  rounded up; *extra pieces* = pieces - fewest possible;
- *whole city seats possible* = sum over cities of (people / average seat), rounded down. Scenario alt_urban_now
  (F22) uses people / smallest legal seat instead (the most the ±10% limit allows: its merged cities are larger, and
  a city of 3.85 average seats can hold 4 city seats) and counts city seats over the same cities.

Example: Tirupati, 2,95,323 people = 1.58 average seats, can be cut into no fewer than 2 seats and can fill 1 whole
city seat. Limit: Census 2011 wards have no outlines, so a city's wards all count as touching; seats inside a city have
the right population but not a real shape.

## Today's towns and the corrected map data (F22, 2026-12-18) in plain words

Used only by scenario **alt_urban_now** and the page **Districts · today's towns**. Every other scenario and page
keeps the original map data and the Census 2011 town list, so the two can be compared.

**Corrected map data (geo2).** A red-team review compared the village outlines with the census codes. Five outlines
carried the wrong code (config `boundary_corrections`, ASSUMED, each with its reason): Sattenapalle town's outline
carried Tadepalle's code, so Tadepalle (64,149 people) was placed 50 km away and given Sattenapalli's constituency,
and Sattenapalle (56,721) had no outline; four village outlines sat 65-101 km from their mandal. The corrected
tables are rebuilt into `data/silver/geo2/`; the raw files are not edited. Town outlines without a code are also
matched by name (Mandapeta), Tirupati (NMA) gets its constituency from the official LGD list, and constituency 71
is spelled Gannavaram. Nobody is added or lost: the state total stays 4,95,77,103.

**Urban = inside an urban body today.** A place counts as urban if it lies in one of AP's municipal corporations,
municipalities or nagar panchayats today (LGD lists, mirror of 2026-12-05), in this order:
1. a 2011 town that is a body (Guntur, Vijayawada, ...);
2. a 2011 town that is not a body itself: the new body of the same name in its mandal (Kanigiri, Gooty), or, for a
   statutory town, the body covering its mandal (merged: Tadepalle into Mangalagiri-Tadepalli, Anakapalle and
   Bheemunipatnam into GVMC); a census town LGD lists as absorbed joins the body covering its mandal (Kanuru into
   YSR Tadigadapa); any other census town is governed as a village today and counts **rural** (rule
   `ct_without_body`);
3. a village LGD marks Unmapped / Urban (and Both, rule `both_counts_urban`) joins the body covering its mandal (the
   2011 or today's mandal), else the nearest body of its district within `max_km_outside_mandal` (5 km: farther
   away, LGD's 'Unmapped' villages were flooded or acquired land such as Pulichintala), else it stays rural; the
   namesake village of a new body (Vuyyuru, Pamidi) joins it;
4. mergers LGD has not recorded are listed in config `urban_now_rules.overrides` with their source: four villages
   merged into Guntur Municipal Corporation in 2012, and Vavveru, which holds Buchireddypalem town.
Towns merged into one body are one town for the town rule (F21), so Mangalagiri-Tadepalli is kept together where
population allows. Population figures stay Census 2011 (golden rule 2). Result: urban people 1,46,10,410 (Census
2011) -> 1,51,15,592 (today's bodies); all 124 bodies have their people.

**Past votes on the corrected data.** City ward blocks have no 2008 constituency of their own. The official LGD
ward lists say which constituency each of a city's wards is in, so each city constituency gets that share of the
city's adults (`city_ac_parts`; wards assumed equal-sized), and its votes go to the city's mandals instead of the one
village that carried its number (Gajuwaka's votes had gone to Sabbavaram). LGD rows that put a city's wards in a
constituency more than `city_ac_max_km` (40 km) away are dropped (8 GVMC wards are listed under Vijayawada Central).
2024 Assembly votes are now all placed; mandals showing more votes than 1.2 x adults fell from 47 to 9. A city
constituency's votes are spread over all of its city's mandals by adults, so every constituency of one city shows the
same mandal split.

**Source of past votes (2026-12-18): the data committed on git.** Assembly votes for 2014, 2019 and 2024 are the
booth-level tables in the committed dashboard data (deploy/delimitation.duckdb, commit fee612b): every Assembly booth
placed in its 2011 mandal by name, 2.88 / 3.10 / 3.34 crore votes. `scripts/git_data.py` exports that file and
compares it with the local tables; the five vote tables that differed (booth_mandal, mandal_votes, results_booths,
results_qa, results_totals) now come from git in every scenario, and the corrected-data copy (geo2) takes git's
Assembly votes too. Lok Sabha votes are the same in git and locally (booth sheet ~62% of the official totals); on the
corrected data their constituency-wide spread uses the city fix above.

Limits: LGD keeps no list of which 2011 villages each body absorbed; Unmapped / Urban is its village category, plus
the listed overrides. Census towns that are gram panchayats today count rural (about 10 lakh people). The results
for alt_urban_now are a quick run (50 maps per district), as for the other scenarios.

## The 13 districts before 2022 (alt_13d, 2026-12-18) in plain words

Scenario **alt_13d** uses the same rules (same SOP) as base: 266 Assembly and 38 Lok Sabha seats, seats shared
among districts by F3 (largest remainder), ±10% of the state average seat, whole villages, seats inside a district. The
one difference: the districts are the **13 districts AP had before April 2022** (Srikakulam ... Chittoor), not
today's 28. It answers "what would the seats look like if the Commission drew them inside the old districts?".

How the 13 districts are built (`old_districts.py`, `delim --old-districts --geo geo13`): every 2011 mandal goes back
to its Census 2011 district (the old district), with the seven mandals moved from Khammam in 2014 placed in East or
West Godavari (config `khammam_transfer_old_districts`). The corrected map data (geo2) is copied into
`data/silver/geo13/` with only the district columns changed; the raw files and geo2 are not edited. Checks: each old
district's people equal its Census 2011 total after the Khammam transfer, no mandal sits in two districts, every
district is one connected piece, and the state stays 4,95,77,103.

Seats by old district (F3, checked independently): Srikakulam 15, Vizianagaram 13, Visakhapatnam 23, East Godavari 28, West Godavari 21,
Krishna 24, Guntur 26, Prakasam 18, Nellore 16, Y.S.R. 16, Kurnool 22, Anantapur 22, Chittoor 22 (266). Bigger
districts leave more freedom inside each one, so district rounding moves fewer people across seats than with 28
districts. First run (2026-12-18, quick): the largest district gap from its exact share is 3.3% (base, 28 districts: 8.0%), and 500 of 671 mandals are whole on every map (base: 452). SC 45 and ST 15 seats, as in base. Limits: urban/rural uses the Census 2011 towns (as base); a quick run (50 maps per district).

## Urban / rural sets (TEST, 2026-12-18) in plain words

Asked for Mangalagiri: the district sets again, with a chosen mandal's **urban part and rural part** named (rule
`urban_rural_split_mandals`, ASSUMED, test; today `05055` Mangalagiri). Urban follows the scenario: Census 2011 towns
(base and the other Census-town scenarios), or today's urban local bodies in alt_urban_now (F22). Nothing else
changes: the same simulated maps, the same guideline weights (`sop_weighting`) and the same 10% rule. Which mandals a
seat lists is decided exactly as for the mandal sets; where a seat lists the chosen mandal it also says which pieces
it holds (urban, rural or both; a piece counts with 10% of its own people). So the urban / rural sets are a
**refinement**: each lies inside one mandal set, and they add up to that mandal set's percentage (checked in tests
and on the run). Each seat also shows how many of the mandal's urban and rural people it gets, averaged over the
set's maps (all people, also pieces too small to list).

Example (quick run, Guntur): base 12 mandal sets -> 16 urban / rural sets; alt_urban_now 4 -> 4, because
Mangalagiri's rural part today (Kuragallu, Krishnayapalem: 5,900 people) always goes with the Thullur seat.

Review (data-science agent, 2026-12-18): the arithmetic reproduces exactly; a first version that listed a small
piece in a seat where the mandal itself is not listed broke the refinement and was fixed. Caveats shown on the page:
finer sets rest on fewer maps (10 of 16 base sets on 3 maps or fewer); in this quick run the two simulation chains
find largely different sets (Guntur Set 1: 86% in one chain, 9% in the other), so all set percentages are rough
until a full run (at least 4 chains, longer burn-in, a set-level convergence check). Recommended before relying on
the finer view: a parent set on at least 10 maps, and a run of at least 200 maps per district from at least 4
converged chains. Code: `urban_sets.py`, stage `ur_sets`, table `district_sets_ur`; Divisions tab toggle
"Urban / rural sets (test)", urban part dotted on the map (also the town's outgrowths, which have no people of
their own: the town's ward blocks carry them).

**Extended 2026-12-19 to every mandal where it is possible.** Rule `urban_rural_split_mandals: auto` = every mandal with
both urban and rural people whose two parts some simulated map places differently (a seat holds 10%+ of one part but
under 10% of the other; `urban_sets.splittable`). Counts (quick runs): base 75, alt_dtol 60, alt_37 63, alt_urban 82,
alt_urban_now 84, alt_13d 55 mandals. Mixed mandals whose parts always share the same seats stay whole.
With many mandals split at once the combined urban / rural sets (district_sets_ur) become almost one set per map, so the
page follows **one mandal at a time** (`urban_sets.piece_variants`, table district_sets_urv): per mandal set and split
mandal, the placements of U and R (the seats holding 10%+ of each part, stored with each placement), their weighted
share of the district's maps (they add up to the set's percentage) and the average U / R people per seat. A seat can
show a small part of a mandal (under 10% of the mandal) that the set does not list there; the page marks it. U / R
totals on the page are counted from the map units, the same source as the seat figures. Data review 2026-12-19: shares
add up (1,426 / 1,309 set-mandal rows), U / R people match the Census totals, Mangalagiri as before.

## Seat combinations (2026-12-13) in plain words

A **combination** is the set of mandals that makes up one Assembly seat on a simulated map, written like
`05053;05054;05055*` (`*` = only part of that mandal). A mandal counts if at least `set_member_share` (10%) of its
people are in the seat, or it gives that share of the seat's people: the same rule as the Districts sets.

The `combos` stage (after `mandals`; no new simulation) writes three tables, keeping only combinations on at least
`combo_min_share` (1%, ASSUMED) of a district's maps:

- `mandal_combos`: for every mandal, each combination it is in, on what share of the district's maps (plain and
  weighted by the guidelines; a map counts once even when a split mandal gives the same combination to two of its
  seats), in how many different whole-district sets, and the combination's people
  (mean, smallest, largest over those maps).
- `combo_votes`: estimated past votes of each combination. On every map the seat's votes are built as for the Map
  page (each mandal's booth votes shared over its pieces by adults; mandal-years with too few votes dropped; a seat
  share only when 80% of its adults are covered). Over the maps with that combination: mean, 5th and 95th
  percentile per party, who came first on the mean shares and by how much. In years an alliance fought together
  (2014 TDP + BJP, 2024 TDP + JSP + BJP) the alliance (NDA) is ranked as one contestant and its members are not;
  "Others" (every other candidate lumped together) is shown but never ranked. Mandal-years with valid votes above
  `max_mandal_coverage` (1.30) x adults are dropped here too (votes placed into the mandal by mistake).
  **Estimates, not results**: no election was held on these lines. 2024 Assembly is built from constituency totals
  until booth results are imported.
- `combo_ac_overlap`: share of the combination's people in each present (2008) constituency, averaged over its maps.

Example: Thullur + Tadepalle + part of Mangalagiri is a seat on 56% of Guntur's maps (51% weighted), in 6 sets,
about 1,85,000 people; estimated 2024 votes NDA (TDP + JSP + BJP) 62.4%, YSRCP 35.5% (NDA first by 26.9 points);
no 2019 estimate, because too few 2019 booth results were placed in Thullur. Numbers are from the 50-map quick run.


## Past results on every district set, YSRCP view (2026-12-19) in plain words

Stage `set_votes` (`set_votes.py`, table `district_sets_votes`). For every simulated map, each new Assembly seat gets
the 2014, 2019 and 2024 Assembly votes of its mandals; a split mandal shares its votes by its adults (18+) in each
seat, so every vote is counted (the older Past results colours left out a split mandal's sliver under 10%). A seat is
won by the side with more votes: YSRCP against TDP, with JSP and BJP added in the years they fought together
(config `alliance_contested_together`); an exact tie counts for neither; close = within `vote_quality.close_margin`.
Per district SET (every set, not only the stored 20): each side's seats per year (mean, min, max over the set's maps),
close seats, seats YSRCP won in all three, seats it won in 2019 and lost in 2024, per seat the share of the set's maps
YSRCP wins (seat colours: a year counts as won at half or more), and the set's rank by YSRCP's seats over the three
years (ties: 2024 seats, then the set's chance). The Divisions tab's **YSRCP view** lists the 20 best sets for YSRCP;
each card keeps its chance under the rules, flags sets under 5% as rare, and shows the band of sets tied at the top.
Checks: votes preserved on every map; statewide on the most likely sets 97.6 / 232.7 / 18.0 seats against the real
results scaled to 266 seats 101.8 / 229.5 / 16.7. Review 2026-12-19: most "best" sets are tie-breaks inside the
margin of close seats, often rare under the rules; quick runs. Votes are not a criterion in the Act (s.9); this view
is a reading of past results, not a forecast or a rule.

## Full run of one district: how sure are the set chances? (`deep.py`, stages `deep`, `deep_report`)

`scripts/deep_district.sh LGD-519` runs many independent ReCom chains for one district (default 12 chains × 20,000
steps, a map kept every 40 steps) and `deep_report` measures how far the set chances can be trusted:

- **Coverage** (Good-Turing): 1 − (sets seen once) / (draws). Thinned maps of one chain often repeat the previous set,
  so a set repeated on consecutive maps of one chain counts as one draw (`run_counts`). Chao1 gives a rough estimate of
  how many sets exist; "maps still needed for 95%" is a rough Chao–Jost extrapolation.
- **Families**: a set joins the family of the most likely set it matches in all but two seats (one boundary moved
  between two neighbouring seats). Sets are compared with family heads only, so families do not chain.
- **Do the chains agree?** The largest gap (total variation) between two chains' family shares, set against the gap
  chance alone gives at these chain sizes (chain labels shuffled, `null_tv`).
- **R-hat**: split R-hat on the seat statistics and on "this map holds family / set X" for the five most likely of
  each (catches chains stuck in different modes).
- **Likely range** of a set's or family's chance: 90% interval from re-drawing the chains with replacement
  (`chain_bootstrap`; the chains are the independent units), SOP-weighted like the chance itself.
- **Settled** when family coverage ≥ 95%, the family gap is within 10 points of chance and every R-hat ≤ 1.05.
