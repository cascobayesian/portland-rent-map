# Rent-control compliance check, license years 2021–2025 (built 2026-10-28)

`python -I scripts/compliance_check.py <this project folder>` (needs pandas, numpy). Reads
`combined/portland_rent_registration_2021_2025.csv`; writes the files below. Runs in about a minute.

| File | Contents |
|---|---|
| `unit_year_flags.csv` | 95,484 unit-years: reported figures, the rent the test starts from, allowed increase (strict/generous), rent ceilings, 0/1 for each check, `excess_*` in $/month, source PDF page |
| `unit_profiles.csv` | 19,371 units (ever covered, or ever flagged): number of years each flag fired, worst violation excess, cluster and its posterior probability |
| `cluster_profiles.csv` | per cluster: units, licenses, share with a violation, share carrying each flag |
| `k_selection.csv` | Bernoulli-mixture fits for K = 2–20: log-likelihood, BIC, smallest cluster share, starts reaching the best fit |
| `summary.json` | per flag: unit-years, units, licenses, counts by year, excess median/p90 and severity bins |

## Rules applied
Sources: City Code Ch. 6 Art. XII (§§6-230 to 6-243, as amended 11-8-2022), §6-151(f), §6-223.2. City rent-control FAQ v2025.10.24
(https://content.civicplus.com/api/assets/014c1dbc-bccc-47b6-b323-490ffd8e2b5e) and the city presentation of 11-6-2024
(https://content.civicplus.com/api/assets/78f22237-21c9-4ad5-9b67-56223c0b6e6c).

- **Timing.** License year L reports rent as of Nov 1 of year L-1, so its increase happened during calendar year L-1.
- **Allowable increase (AIP).** None before 2022. Then 2022: 4.3%, 2023: 7.0%, 2024: 2.0%, which apply to license years 2023, 2024 and 2025. The `a/previous rent` ratios in the data show the same values.
- **Increases.**
  - (a) AIP is a percentage of the rent charged.
  - (b) The new-tenancy increase is 5% of **base** rent. It applies only after a voluntary move-out, at most once every 12 months.
  - (c) Banked rent is earlier unused entitlement, in dollars and not compounded.
  - (d) A Rent Board increase needs a board order.
- **Caps.** No single increase above 10% (§6-234(c)). From 11-8-2022, rent may not exceed base rent plus the increases accrued since (§6-235.1).
- **Deposits.** At most 2 months' rent under state law (14 M.R.S. §6032). At most 1 month from 11-8-2022 (§6-223.2), tested from license year 2024 on.
  - §6-223.2 is in Article XI (Tenant Housing Rights), so the Article XII rent-control exemptions don't lift it. Deposits are checked for exempt units too.
  - Hospital, religious and care-facility accommodations are not checked, since they aren't leased dwellings.

## How the registry is read
- **Columns (a)–(d) record entitlement, not the increase taken.** Landlords often put what they were *entitled to* in (a)–(d). They use "total increase" sometimes for the increase they took and sometimes for the amount they banked: 15,277 unit-years don't add up. So (a)–(d) are tested only as calculations (`V_aip_miscalculated`, `V_new_tenancy_miscalculated`), and the **rent actually charged** is tested against everything the ordinance could have allowed.
- **Where the year's increase starts.** It is measured from the **higher** of last year's registered rent and this year's "previous rent". A violation must therefore hold under either reading of the record. Many 2022 forms repeat the June 2020 base rent as "previous rent". Unlinked 2022 forms like that go to `U_above_base_at_start`, not to a violation.
- **Two ceilings.**
  - *Strict*: AIP only.
  - *Generous*: AIP plus a 5%-of-base new-tenancy increase **every** year.
  - Both add any reported tax-rate and Rent Board increases.
  - Rent above the generous ceiling breaks the ordinance under any facts. Rent between the two ceilings is legal only if voluntary turnovers happened, which the registry can't show.
- **Tolerance and data errors.** Checks allow $1 for rounding. Monthly amounts outside $100–$15,000 are treated as data-entry errors (`U_implausible_amounts`).
- **Following units across years.** A unit is followed only when its license, parcel and unit key is unique within each year. Units with duplicate keys are `U_unit_not_identifiable`.

## Checks
**V: violation on the face of the registration**

| Flag | Test |
|---|---|
| V_increase_over_10pct | Actual increase is more than 10% of the starting rent, with no Rent Board increase |
| V_increase_over_entitlement | Under 10%, but more than AIP + 5% of base + available bank + (d) + tax |
| V_rent_over_ceiling | License years 2024–25: rent is above the generous ceiling (§6-235.1) |
| V_increase_not_reported | Rent rose by more than both the reported total and the sum of (a)–(d) |
| V_aip_miscalculated / V_new_tenancy_miscalculated | (a) is above AIP × previous rent; (b) is above 5% of base rent |
| V_banked_rent_overstated | Current rent + banked rent is above the generous ceiling: a bank the ordinance couldn't have produced |
| V_deposit_over_2_months / V_deposit_over_1_month | Deposit is above 2× rent (any year), or above 1× rent (license years 2024–25; tenancies that began before 11-8-2022 may be grandfathered) |

**U: compliance unclear**

| Flag | Meaning |
|---|---|
| U_legal_only_with_voluntary_turnover | Increase or rent is above what AIP + bank allow, but within the generous allowance, so it's legal only if the previous tenants left voluntarily |
| U_above_base_at_start | Rent was already above the June 2020 base in Jan 2021 (or in an unlinked 2022 form) |
| U_base_rent_changed / U_base_rent_missing | Base rent is meant to be fixed. A reset is allowed only after 60 months off the market, a Board-approved renovation or a consolidation |
| U_previous_rent_contradicts_last_report | This year's "previous rent" doesn't match last year's "current rent" |
| U_increase_columns_inconsistent | (a)–(d) don't sum to the total, or the total exceeds the change in rent |
| U_banked_rent_used_without_record | (c) is larger than the bank reported the year before |
| U_tax_rate_increase_claimed | Adjustment used in license years 2022–23 under the pre-2022 ordinance. The formula isn't recoverable |
| U_rent_board_increase_claimed | (d) is above 0. Check against Rent Board orders |
| U_no_rent_reported / U_implausible_amounts / U_unit_not_identifiable | No data, bad data, or a unit that can't be followed across years |
| U_left_coverage_with_big_increase | Unit was covered last year, now claims an exemption, and its rent rose more than 10% |

## Results
**Coverage**

| Measure | Count |
|---|---|
| Covered (non-exempt) units, ever | 19,234 |
| Units with no flag in any year | 1,618 |
| Units with a minor issue at least | 17,753 |
| Units with at least one V flag | 7,657 |

**Violations, by group**

| Group | Units | Licenses |
|---|---|---|
| Overcharge (over 10%, over entitlement, or over ceiling) | 2,055 | 952 |
| Reporting and calculation (miscalculated (a)/(b), overstated bank, unreported increase) | 6,230 | 2,099 |
| Deposit above the limit (includes exempt units) | 1,720 | 599 |

The top 10% of licenses with overcharges hold 42% of overcharged units.

**Overcharges in the two most recent years**

| | License year 2024 (rent as of Nov 2023) | License year 2025 (rent as of Nov 2024) |
|---|---|---|
| Covered units overcharged | 844 (7.5%) | 881 (7.6%) |
| Median excess | $85/month | $48/month |
| Mean excess | $216/month | $145/month |
| Units $100+/month over | 389 | 314 |
| Total excess, all units | ≈ $183k/month | ≈ $128k/month |

**Selected flags**

| Flag | Unit-years | Units | Licenses | Median excess | 90th pct | Notes |
|---|---|---|---|---|---|---|
| V_increase_over_10pct | 1,180 | 1,156 | 639 | $60 | $361 | 184 unit-years were over by more than $250 |
| V_increase_over_entitlement | 543 | 531 | 307 | $10 | $48 | Mostly small |
| V_rent_over_ceiling | 938 | 695 | 325 | $129 | $535 | 42% of these units were already above base in Jan 2021 |
| V_increase_not_reported | 1,173 | 1,086 | 596 | $75 | $300 | |
| V_banked_rent_overstated | 4,639 | 3,012 | 1,009 | $134 | $1,767 | Very large banks are probably annual or cumulative figures entered as monthly |
| V_aip_miscalculated | 3,006 | 2,643 | 1,060 | $26 | $160 | About 20% used another year's rate (11% used 7.0%) |
| V_new_tenancy_miscalculated | 1,613 | 1,391 | 698 | $9 | $98 | 58% are exactly 5% of previous rent, not of base rent |
| V_deposit_over_1_month | 2,172 | 1,546 | 539 | $451 | | |
| V_deposit_over_2_months | 383 | 244 | 115 | $200 | | |
| U_legal_only_with_voluntary_turnover | 10,373 | 6,723 | 1,780 | $58 | | The largest unclear category |
| U_increase_columns_inconsistent | 15,277 | 9,544 | 2,337 | | | |
| U_previous_rent_contradicts_last_report | 6,327 | 4,837 | 1,729 | | | |
| U_base_rent_missing | 5,064 | 3,010 | 990 | | | |
| U_no_rent_reported | 3,988 | 3,096 | 1,407 | | | |
| U_above_base_at_start | 3,018 | 3,018 | 931 | | | |
| U_base_rent_changed | 2,083 | 1,704 | 925 | | | |

## Clusters (EM Bernoulli mixture on ever-flagged indicators; 3% rule)
- **How K was chosen.** K = 11 is the largest value at which every cluster holds at least 3% of the 17,753 flagged units. K = 12 is the first to fail: its smallest cluster is 0.6%.
- **Uniqueness.** From K = 4 on, only 1–3 of the 10 starts reached the best fit, so the exact boundaries may not be unique. The broad groups are stable from run to run. Dropping the care-facility deposit flags (Oct 28) kept the same 11 groups, but their sizes shifted slightly and their numbers changed.
- **Numbering.** Cluster 0 holds the unflagged units.

| # | Units | Licenses | Draft name | Defining flags | Has an overcharge |
|---|---|---|---|---|---|
| 0 | 1,618 | 934 | No issues found | none | 0% |
| 1 | 3,954 | 1,196 | Turnover-dependent increases, messy form | columns inconsistent 84%, turnover-dependent 54%, tax claim 50% | 4% |
| 2 | 2,111 | 782 | No base rent on file | base missing 100%, no rent some year 28% | 4% |
| 3 | 1,792 | 1,060 | Rent not reported | no rent reported 100% | 0% |
| 4 | 1,782 | 571 | Above base from the start | above base at start 88%, columns inconsistent 86%, previous rent contradicts 83%, turnover 75%, tax 73% | 6% |
| 5 | 1,716 | 889 | Contradictory rent history | previous rent contradicts 45%, above base 40%, bank overstated 31%, base changed 19% | 3% |
| 6 | 1,552 | 758 | Miscalculated entitlements | columns inconsistent 100%, previous rent contradicts 77%, AIP miscalculated 43%, bank used without record 33% | 4% |
| 7 | 1,328 | 743 | **Direct overcharges, unreported** | turnover 71%, increase not reported 43%, base changed 41%, over 10% 38% | **66%** |
| 8 | 997 | 96 | Units can't be tracked | duplicate unit labels 100% | 1% |
| 9 | 929 | 413 | **Over the ceiling with inflated banks** | columns inconsistent 96%, bank overstated 91%, previous rent contradicts 71%, above base 56%, bank used without record 52% | **62%** |
| 10 | 883 | 327 | Turnover-dependent, unlabeled units | turnover 97%, unit not identifiable 38% | 13% |
| 11 | 709 | 217 | Large-building bookkeeping | columns inconsistent 100%, unit not identifiable 60%, tax 58%, AIP miscalculated 42%, bank overstated 32% | 4% |

## Caveats
- This tests what landlords **reported**. A flag is a lead for a records request or an audit, not a finding against anyone. Values come from PDF extraction, and the one known extraction error (portal_spotcheck sample #5) swapped addresses, not amounts.
- Banked rent, the start-of-2021 increases and the grandfathering of deposits are the places where the ordinance's own wording leaves room for argument. §6-235.1 says it does not "retroactively revoke any allowable increases accrued under previous versions."
- The generous ceiling compounds the AIP and assumes a new tenancy every year, so V_rent_over_ceiling understates excess, if anything.

## Current snapshot (license year 2025, rents as of Nov 2024), as used by the map filters
Counted once per unit (license + unit label). The 2025 PDF repeats rows: 21,365 rows describe 20,070 distinct units on the map, and one
building (license 20182069) lists 960 rows for 30 declared units.

| Category | Units | Buildings |
|---|---|---|
| Overcharged rent: clearly above the generous ceiling (rule below) | 129 | 52 |
| Possible overcharge: every other unit over 10%, over entitlement, or over ceiling | 741 | 397 |
| Any violation | 3,530 | 1,316 |
| Legal only if tenants left voluntarily | 5,093 | 1,379 |
| Any compliance issue | 10,481 | 2,676 |
| Claims an exemption | 7,854 (39% of units) | 1,658 |

- **Overcharged rent vs. possible overcharge.** The two are disjoint and together are the 870 units (429 buildings) that carry any overcharge flag. *Overcharged rent* (`clear`, per-record code `clr`, set in `scripts/build_compliance_layer.py`) requires rent above the generous ceiling by at least $100/month **and** 10% of the ceiling. 10% leaves room for an unreported 2023 tax-rate increase, worth up to about 9%. The numbers must also hang together: base rent at least $100, never changed and not already below the Jan 2021 rent, no implausible amounts, rent no more than 1.5× last year's, and an excess no larger than the ceiling. Those last tests drop typos such as a $11,728 rent or a $110 base rent on a $1,300 unit. 106 of the 129 were also above the generous ceiling in license year 2024. Median excess is 18% of the ceiling, and the smallest is $112/month.
- The first five categories count only units that don't claim an exemption. A unit the PDF lists twice with different exemption answers counts as exempt.
- Exempt units can still carry a deposit flag: 55 do in 2025. It shows in the unit's panel but not in these counts.

About 86% of non-exempt units carry some current flag, mostly because of two flags:
- **Legal only if tenants left voluntarily (5,099).** The registry can't show why a tenant left.
- **Increase columns don't add up (4,780).** This is form bookkeeping: (a)–(d) entitlements versus the increase actually taken.

**2025 exemption claims, by type (distinct units):**

| Exemption | Units | Rent reported |
|---|---|---|
| Publicly rent-controlled or subsidized | ~5,700 | 26% |
| Housing authority | ~1,330 | 4% |
| Owner-occupied 2–4 unit building | ~1,700 | |
| Care or religious facility | 244 | |
| ADU and dormitory | 11 | |

- 649 of the owner-occupied claims are filed under licenses declaring a single unit, which needs checking against the building's real size.
- From one year to the next, roughly 1,000 units switch between covered and exempt, in both directions.

## Overcharges by owner of record (2025)

`scripts/owner_overcharges.py` adds each building's 2025 unit counts from `site/data/compliance.json` to the assessor's owner of record, then writes two files:
- `owner_overcharges.csv`, grouped by owner name
- `owner_overcharges_by_mail.csv`, grouped by the owner's mailing address, which brings together LLCs run from the same office

Columns:
- `units` counts every 2025 registered unit, exempt units included
- `clear` and `possible` count the two overcharge categories
- `any_share` = (clear + possible) / units
- `any_share_covered` uses only non-exempt units as the denominator

Results:
- **Owners:** 404 of the 3,958 owners have at least one overcharged unit (clear or possible). 52 have a clear overcharge.
- **Concentration:** three owners hold 70 of the 129 clear overcharges: Bayview Court LLC, Seaforth Housing LLC and Eastern Promenade LLC.
- **Caveat:** several of the owners with the most flags run affordable or service-enriched housing. Examples are Bayview Court, which shares a mailing address with Community Housing of Maine; Spurwink Services; and Ventas Woods at Canco, a senior-living community. Their rents may be set by a subsidy program or include services, even though they didn't claim an exemption. Check these before treating them as overcharges.

## Reuse in the landlord portal prototype (2026-11-24)
`portal/index.html` (`check()`) applies these rules to a single new filing for license year 2027 (AIP 2026 = 2.2%,
2025 = 2.5%), with the same strict/generous ceilings and $1 tolerance. See `portal/README.md` for its check table.
