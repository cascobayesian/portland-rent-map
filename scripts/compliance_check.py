"""Check every registered unit-year against Portland's rent stabilization ordinance.

Reads combined/portland_rent_registration_2021_2025.csv and writes to combined/compliance/:
  unit_year_flags.csv   one row per unit-year: every check, its flag, and the excess $/month
  unit_profiles.csv     one row per unit: years flagged per check, worst excess, cluster
  cluster_profiles.csv  share of units in each cluster carrying each flag
  summary.json          counts used in the write-up

Rules (City Code Ch. 6 Art. XII as amended 11-8-2022; City FAQ v2025.10.24):
  - License year L reports rent as of Nov 1 of year L-1, so its increase happened in calendar year L-1.
    Allowable Increase Percentage (AIP) by calendar year: none before 2022; 2022 4.3%, 2023 7.0%, 2024 2.0%.
  - (a) AIP is a percent of the rent charged. (b) new tenancy is 5% of BASE rent, only if the previous tenant
    left voluntarily, at most once per 12 months; the registry cannot show whether that happened.
    (c) banked rent is earlier unused entitlement, in dollars. (d) needs a Rent Board order.
  - No single increase may exceed 10%; the excess must be banked (6-234(c)).
  - 6-235.1 (from 11-8-2022): rent may never exceed base rent plus accrued allowed increases.
  - Security deposit: at most 2 months' rent (14 M.R.S. 6032); at most 1 month (6-223.2) from 11-8-2022. Checked
    for exempt units too, except hospital/religious/care-facility accommodations.

How the registry is read:
  - Landlords use columns (a)-(d) for what they were ENTITLED to and "total increase" variously for the
    increase taken or the amount banked, so (a)-(d) are tested as calculations, and the rent actually charged
    is tested against everything the ordinance could have allowed.
  - The year's increase runs from the rent the unit registered last year (falling back to the reported
    previous rent), because many 2022 forms put the June 2020 base rent in "previous rent".
  - Ceilings are deliberately generous: "generous" assumes a 5%-of-base new-tenancy increase every year;
    "strict" assumes none. Rent above generous is a violation under any facts; rent between the two is legal
    only if voluntary turnovers happened, which the registry cannot show.

Units are clustered on which flags they ever carry, with an EM Bernoulli mixture; K is the largest value at
which every cluster holds at least 3% of flagged units.

Usage: python -I compliance_check.py <Portland_Rent_Records dir>
"""
import json, sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(sys.argv[1])
OUT = ROOT / "combined" / "compliance"
OUT.mkdir(parents=True, exist_ok=True)

AIP = {2021: 0.0, 2022: 0.0, 2023: 0.043, 2024: 0.070, 2025: 0.020}  # by license year (increase in year L-1)
NEW_TENANCY = 0.05
CAP = 0.10
TOL = 1.0  # $/month slack for rounding
PLAUSIBLE = (100, 15000)  # $/month; amounts outside are treated as data-entry errors
COVERED = "None of the above"
CARE = "In hospital, religious facility or care facility"
MIN_SHARE, K_RANGE, STARTS = 0.03, range(2, 21), 10

d = pd.read_csv(ROOT / "combined" / "portland_rent_registration_2021_2025.csv", low_memory=False)
money = ["base_rent", "previous_rent", "a_allowable_increase", "tax_rate_increase", "b_new_tenancy_increase",
         "c_banked_rent_used", "d_rent_board_increase", "total_increase", "current_rent",
         "banked_rent_remaining", "security_deposit"]
d[money] = d[money].fillna(0.0)
d["covered"] = d.exemption_status.eq(COVERED)
d["has_rent"] = d.current_rent > 0
# a unit is followed across years only when its key is unique within each license year
d["dup_key"] = d.duplicated(["license_year", "unit_match_key"], keep=False)
d["unit"] = d.unit_match_key.where(~d.dup_key, d.record_id)

prior = d.loc[~d.dup_key, ["unit", "license_year", "current_rent", "base_rent", "banked_rent_remaining",
                           "exemption_status"]].copy()
prior["license_year"] += 1
prior.columns = ["unit", "license_year", "py_current", "py_base", "py_banked", "py_exemption"]
d = d.merge(prior, on=["unit", "license_year"], how="left").sort_values(["unit", "license_year"])
d = d.reset_index(drop=True)

L = d.license_year
inr = lambda s: s.between(*PLAUSIBLE)
r = L.map(AIP)

# ---- rent ceilings carried forward from base rent; reported tax-rate and Rent Board increases are added
d["cum_extra"] = (d.tax_rate_increase + d.d_rent_board_increase).groupby(d.unit).cumsum()
growth = L.map({y: np.prod([1 + AIP[k] for k in range(2022, y + 1)]) for y in AIP})
nt_sum = L.map({y: sum(np.prod([1 + AIP[k] for k in range(j + 1, y + 1)]) for j in range(2022, y + 1))
                for y in AIP})  # each year's 5%-of-base step, compounded by later AIPs
d["ceiling_strict"] = d.base_rent * growth + d.cum_extra
d["ceiling_generous"] = d.ceiling_strict + NEW_TENANCY * d.base_rent * nt_sum

# ---- the year's actual increase, and the most the ordinance could allow for it
linked = inr(d.py_current)
# when last year's registered rent and this year's "previous rent" disagree, start from the higher one, so a
# violation must hold under either reading of the record
d["start_rent"] = np.maximum(d.py_current.where(linked, 0), d.previous_rent.where(inr(d.previous_rent), 0))
# 2022 forms that cannot be linked to 2021 and repeat the base rent as previous rent cannot say whether the
# increase came in 2021 or before January 2021
pre2021_unknown = (L == 2022) & ~linked & ((d.previous_rent - d.base_rent).abs() <= TOL)
d["actual_increase"] = d.current_rent - d.start_rent
bank_avail = d.py_banked.where(linked & (d.py_banked > 0), d.c_banked_rent_used).clip(lower=0)
d["allowed_strict"] = r * d.start_rent + bank_avail + d.d_rent_board_increase + d.tax_rate_increase
d["allowed_generous"] = d.allowed_strict + NEW_TENANCY * d.base_rent.where(inr(d.base_rent), 0)

ok = d.covered & d.has_rent
clean = ok & inr(d.current_rent) & (inr(d.previous_rent) | (d.previous_rent == 0)) \
    & ((d.banked_rent_remaining <= PLAUSIBLE[1]) & (d.security_deposit <= 3 * PLAUSIBLE[1]))
yr = clean & (L >= 2022) & inr(d.start_rent) & ~pre2021_unknown  # unit-years whose increase can be tested
hasbase = clean & inr(d.base_rent)
F, X = {}, {}

def flag(name, mask, excess=None):
    F[name] = mask.fillna(False).astype(bool)
    if excess is not None:
        X[name] = excess.where(F[name], 0.0).clip(lower=0)

inc, start = d.actual_increase, d.start_rent
no_board = d.d_rent_board_increase == 0

# -- violations on the face of the record
flag("V_increase_over_10pct", yr & no_board & (inc > CAP * start + TOL), inc - CAP * start)
flag("V_increase_over_entitlement", yr & no_board & ~F["V_increase_over_10pct"] & hasbase
     & (inc > d.allowed_generous + TOL), inc - d.allowed_generous)
flag("V_rent_over_ceiling", hasbase & (L >= 2024) & (d.current_rent > d.ceiling_generous + TOL),
     d.current_rent - d.ceiling_generous)
flag("V_banked_rent_overstated", hasbase & (L >= 2022) & (d.banked_rent_remaining > TOL)
     & (d.current_rent + d.banked_rent_remaining > d.ceiling_generous + TOL),
     np.minimum(d.banked_rent_remaining, d.current_rent + d.banked_rent_remaining - d.ceiling_generous))
flag("V_aip_miscalculated", clean & (L >= 2022) & inr(d.previous_rent)
     & (d.a_allowable_increase > r * d.previous_rent + TOL), d.a_allowable_increase - r * d.previous_rent)
flag("V_new_tenancy_miscalculated", hasbase & (L >= 2022)
     & (d.b_new_tenancy_increase > NEW_TENANCY * d.base_rent + TOL),
     d.b_new_tenancy_increase - NEW_TENANCY * d.base_rent)
flag("V_increase_not_reported", yr & (inc > TOL) & (inc > d.total_increase + d.tax_rate_increase + TOL)
     & (inc > d.a_allowable_increase + d.b_new_tenancy_increase + d.c_banked_rent_used
        + d.d_rent_board_increase + d.tax_rate_increase + TOL),
     inc - np.maximum(d.total_increase + d.tax_rate_increase, d.a_allowable_increase + d.b_new_tenancy_increase
                      + d.c_banked_rent_used + d.d_rent_board_increase + d.tax_rate_increase))
# deposit limits apply to exempt units too (6-223.2 is in Art. XI, outside the Art. XII exemptions), but not to
# hospital, religious or care-facility accommodations, which aren't leased dwellings
dep = d.has_rent & inr(d.current_rent) & (d.security_deposit <= 3 * PLAUSIBLE[1]) & ~d.exemption_status.eq(CARE)
flag("V_deposit_over_2_months", dep & (d.security_deposit > 2 * d.current_rent + TOL),
     d.security_deposit - 2 * d.current_rent)
flag("V_deposit_over_1_month", dep & (L >= 2024) & ~F["V_deposit_over_2_months"]
     & (d.security_deposit > d.current_rent + TOL), d.security_deposit - d.current_rent)

# -- compliance unclear: legality turns on facts the registry lacks, or the record contradicts itself
flag("U_no_rent_reported", d.covered & ~d.has_rent)
flag("U_implausible_amounts", ok & ~clean)
flag("U_base_rent_missing", clean & ~inr(d.base_rent))
flag("U_base_rent_changed", hasbase & inr(d.py_base) & ((d.base_rent - d.py_base).abs() > TOL),
     (d.base_rent - d.py_base).abs())
flag("U_above_base_at_start", hasbase & ((L == 2021) | pre2021_unknown) & (d.current_rent > d.base_rent + TOL),
     d.current_rent - d.base_rent)
turn_year = yr & hasbase & no_board & ~F["V_increase_over_10pct"] & ~F["V_increase_over_entitlement"] \
    & (inc > d.allowed_strict + TOL)
turn_ceiling = hasbase & (L >= 2024) & ~F["V_rent_over_ceiling"] & (d.current_rent > d.ceiling_strict + TOL)
flag("U_legal_only_with_voluntary_turnover", turn_year | turn_ceiling,
     np.maximum((inc - d.allowed_strict).where(turn_year, 0), (d.current_rent - d.ceiling_strict).where(turn_ceiling, 0)))
flag("U_rent_board_increase_claimed", clean & (d.d_rent_board_increase > 0))
flag("U_tax_rate_increase_claimed", clean & (d.tax_rate_increase > 0))
flag("U_banked_rent_used_without_record", clean & (d.c_banked_rent_used > TOL) & d.py_banked.notna()
     & (d.c_banked_rent_used > d.py_banked + TOL), d.c_banked_rent_used - d.py_banked.fillna(0))
flag("U_previous_rent_contradicts_last_report", clean & linked & (d.previous_rent > 0)
     & ((d.previous_rent - d.py_current).abs() > TOL), (d.previous_rent - d.py_current).abs())
parts = d.a_allowable_increase + d.b_new_tenancy_increase + d.c_banked_rent_used + d.d_rent_board_increase
reported_change = d.current_rent - d.previous_rent
flag("U_increase_columns_inconsistent", clean & (L >= 2022) & (
    (((parts - d.total_increase).abs() > TOL) & ((parts + d.tax_rate_increase - d.total_increase).abs() > TOL))
    | ((d.total_increase > TOL) & (reported_change < d.total_increase - TOL))))
flag("U_left_coverage_with_big_increase", ~d.covered & d.has_rent & d.py_exemption.eq(COVERED)
     & inr(d.py_current) & (d.current_rent > (1 + CAP) * d.py_current + TOL),
     d.current_rent - (1 + CAP) * d.py_current)
flag("U_unit_not_identifiable", ok & d.dup_key)

flags = pd.DataFrame(F)
excess = pd.DataFrame(X).reindex(columns=flags.columns).fillna(0.0).round(2)
keep = ["record_id", "unit", "license_year", "license_number", "address", "parcel_id", "unit_number",
        "exemption_status", "base_rent", "previous_rent", "a_allowable_increase", "tax_rate_increase",
        "b_new_tenancy_increase", "c_banked_rent_used", "d_rent_board_increase", "total_increase", "current_rent",
        "banked_rent_remaining", "security_deposit", "py_current", "py_base", "py_banked", "start_rent",
        "actual_increase", "allowed_strict", "allowed_generous", "ceiling_strict", "ceiling_generous",
        "source_file", "source_pdf_page"]
uy = pd.concat([d[keep].round(2), flags.astype(int), excess.add_prefix("excess_")], axis=1)
uy.to_csv(OUT / "unit_year_flags.csv", index=False)

# ---- unit profiles
V = [c for c in flags if c.startswith("V_")]
g = pd.concat([d[["unit", "license_number", "address", "unit_number", "covered"]], flags,
               excess.add_prefix("x_")], axis=1).groupby("unit", sort=False)
prof = g[list(flags)].sum()
prof["address"] = g.address.last()
prof["unit_number"] = g.unit_number.last()
prof["license_number"] = g.license_number.last()
prof["years_covered"] = g.covered.sum()
prof["years_registered"] = g.size()
prof["worst_violation_excess"] = g[[f"x_{c}" for c in V if c not in
                                    ("V_banked_rent_overstated", "V_aip_miscalculated",
                                     "V_new_tenancy_miscalculated")]].max().max(axis=1).round(2)
prof = prof[(prof.years_covered > 0) | (prof[list(flags)].sum(axis=1) > 0)]
prof["any_flag"] = prof[list(flags)].sum(axis=1) > 0

# ---- cluster flagged units: EM Bernoulli mixture on ever-flagged indicators
fl = prof[prof.any_flag]
B = (fl[list(flags)] > 0).astype(float).values

def bmm(B, K, seed, iters=400):
    rng = np.random.default_rng(seed)
    resp = rng.dirichlet(np.ones(K), len(B))
    prev = -np.inf
    for _ in range(iters):
        w = resp.mean(0)
        th = np.clip((resp.T @ B + 0.5) / (resp.sum(0)[:, None] + 1.0), 1e-4, 1 - 1e-4)
        lp = np.log(w) + B @ np.log(th).T + (1 - B) @ np.log(1 - th).T
        m = lp.max(1, keepdims=True)
        ll = float((m[:, 0] + np.log(np.exp(lp - m).sum(1))).sum())
        resp = np.exp(lp - m)
        resp /= resp.sum(1, keepdims=True)
        if ll - prev < 1e-6 * abs(ll):
            break
        prev = ll
    return ll, resp, th

fits, ksel = {}, []
for K in K_RANGE:
    runs = [bmm(B, K, s) for s in range(STARTS)]
    best = max(runs, key=lambda f: f[0])
    sizes = np.bincount(best[1].argmax(1), minlength=K) / len(B)
    n_best = sum(abs(f[0] - best[0]) < 1e-5 * abs(best[0]) for f in runs)
    fits[K] = best
    ksel.append({"K": K, "loglik": round(best[0], 1),
                 "bic": round(-2 * best[0] + (K * B.shape[1] + K - 1) * np.log(len(B)), 1),
                 "min_cluster_share": round(float(sizes.min()), 4), "starts_at_best": int(n_best)})
ksel = pd.DataFrame(ksel)
Kbest = int(ksel.K[ksel.min_cluster_share >= MIN_SHARE].max())
first_fail = ksel.K[ksel.min_cluster_share < MIN_SHARE]
K_strict = int(first_fail.min() - 1) if len(first_fail) else Kbest
ksel.to_csv(OUT / "k_selection.csv", index=False)

resp = fits[Kbest][1]
lab = pd.Series(resp.argmax(1), index=fl.index)
order = lab.value_counts().index
prof["cluster"] = 0  # 0 = no flags in any year
prof.loc[fl.index, "cluster"] = lab.map({c: i + 1 for i, c in enumerate(order)})
prof["cluster_prob"] = 1.0
prof.loc[fl.index, "cluster_prob"] = resp.max(1).round(3)
prof.to_csv(OUT / "unit_profiles.csv")

cp = (prof[list(flags)] > 0).groupby(prof.cluster).mean().round(3)
cp.insert(0, "n_units", prof.groupby("cluster").size())
cp.insert(1, "n_licenses", prof.groupby("cluster").license_number.nunique())
cp.insert(2, "share_with_violation", (prof[V] > 0).any(axis=1).groupby(prof.cluster).mean().round(3))
cp.insert(3, "median_worst_excess_if_violating",
          prof.worst_violation_excess.where(prof.worst_violation_excess > 0).groupby(prof.cluster).median())
cp.T.to_csv(OUT / "cluster_profiles.csv")

# ---- summary numbers
bins = [0, 5, 25, 100, 250, np.inf]
labels = ["<$5", "$5-25", "$25-100", "$100-250", ">$250"]
summ = {"K": Kbest, "K_first_failure": K_strict, "k_selection": ksel.to_dict("records"),
        "covered_unit_years_2022_2025": int((d.covered & (L >= 2022)).sum()),
        "testable_increase_unit_years": int(yr.sum()),
        "units_profiled": int(len(prof)), "units_flagged": int(prof.any_flag.sum()),
        "units_with_violation": int((prof[V] > 0).any(axis=1).sum()), "flags": {}}
for c in flags:
    f = F[c]
    e = X[c][f] if c in X else pd.Series(dtype=float)
    summ["flags"][c] = {
        "unit_years": int(f.sum()), "by_year": {int(k): int(v) for k, v in f.groupby(L).sum().items()},
        "units": int(d.unit[f].nunique()), "licenses": int(d.license_number[f].nunique()),
        "excess_median": round(float(e.median()), 2) if len(e) else None,
        "excess_p90": round(float(e.quantile(.9)), 2) if len(e) else None,
        "excess_total_monthly": round(float(e.sum()), 2) if len(e) else None,
        "severity": {k: int(v) for k, v in pd.cut(e, bins, labels=labels).value_counts().sort_index().items()}
        if len(e) else None}
json.dump(summ, open(OUT / "summary.json", "w"), indent=1)
print(ksel.to_string(index=False))
print("K =", Kbest, "(first failure reading:", K_strict, ")")
print(cp.T.to_string())
