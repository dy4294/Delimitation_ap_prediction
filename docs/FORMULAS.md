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
| F7 | Which seats are SC/ST? | `round(seats × share)`; highest share first, SC spread across districts | Reservation follows population | 45 SC, 14 ST (2011: SC 17.10%, ST 5.33%; transferred Khammam mandals' SC/ST not yet included) | `reservation.assign_reservation` |
| F8 | Which seats for women? | `round(n ÷ 3)` inside SC, ST, GEN; chance 1/3 per seat | One in three, method not yet known | ≈88 of 263 | `reservation.women_seat_counts` |
| F9 | How would a new seat have voted? | `Σ weight × booth votes`, weight = electors share | Booths are buckets; pour them into new seats | 60/40 split of 500 → 300/200 | `crosswalk.reaggregate` |
| F10 | Do alliance votes add up? | `lead + efficiency × partners` | Not every supporter follows the alliance | 40+0.9×11 = 49.9% | `votes.alliance_vote`; e calibrated by `vote_calibration.estimate_transfer` (T4.4) |
| F11 | Change support safely? | Log-odds → add swing → softmax | Dimmer switch: never below 0, always 100% | 55/40/5 → 52.5/42.2/5.3 | `votes.apply_swing`; swing SDs calibrated by `vote_calibration.swing_parts` (T4.4) |
| F12 | Who wins, how sure? | 10,000 simulated elections | Roll dice many times, report range | mean, 5–95%, P(≥132) | `simulate.monte_carlo` |
| F13 | Does the draft map favour anyone? | `draft seats − median ensemble seats` | Same votes, only the lines change | 160 − 150 = +10 | `effects.map_effect`, `ensemble_percentile` |
| F14 | Which MLAs are hit? | `shared ÷ (old + new − shared)` | 1 = same seat, 0 = new seat; flag < 0.5 or reservation flip | 1.5/(2+1.9−1.5) = 0.63 | `effects.overlap_score` |
| F15 | Population today? | `P0 × (1 + g)^years` | Compound interest for people | 20L at 1% × 16y ≈ 23.5L | `projection.project` |

## Map simulator (ReCom) in plain words
Start with a legal map → merge two neighbouring seats → re-split randomly but legally → repeat 50,000 times → keep every 50th map. Run 4 chains; if they agree (R-hat < 1.05), we have explored enough. Seats never cross district lines; avoid splitting mandals.

## Two rules juniors must remember
1. Never use Python `round()` for seats (262.5 → 262). Use `round_half_up`.
2. Boundaries use **population**; votes use **electors**.

## Calibrating F10–F12 from past elections (T4.4)
- **Transfer efficiency e:** 2019 (TDP, JSP, BJP separate) vs 2024 (together). Per AC: alliance 2024 share − its candidate's own 2019 share, against the partners' 2019 share. Slope across ACs (one intercept per region, to absorb regional swing) = e. 95% interval by resampling ACs.
- **Swing sizes:** bloc shares → log-ratios vs OTHERS → change between elections, split into statewide + regional + seat parts. SDs of the parts → `national_swing_sd`, `regional_swing_sd`, `seat_noise_sd`. Only two transitions (2014→19, 2019→24), so the statewide value is weak.
- Results go to a gold run (`delim --calibrate-votes`); copy accepted values into `config.yaml` by hand.
