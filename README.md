# Undervisited Radar — Variant A (westi)

Entry for the make.fun bounty
[Undervisited Radar: Rank the Next Roblox Breakout](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4).

`main.py` (Python 3.13, stdlib only, deterministic) reads one snapshot JSON
(`/input/<id>.in`) of Roblox games — visits, favorites, average session,
days since release, 14 daily visit counts — and writes a ranked shortlist
(`/output/<id>.out`) of the games under 25,000 visits most likely to pass
100,000 visits within 30 days.

Method: 21-feature logistic regression (fixed fitted weights) over recent
momentum (r3/r7/last, OLS slopes on raw and log daily visits with a
spike-robust variant), growth vs. launch baseline, favorites ratio, session
length, age, spike ratio, flatness, distance-to-target, plus week-level
drift/median-growth/fraction-growing context. A quiet-week gate and a
sum-of-probabilities gate return an empty list when nothing is expected to
break out; otherwise the top-k by probability (ties by game id).

Dev results (kit checker): ex1 exactly `["g114"]`; practice p01 0.00, p02
0.30, p03 0.47, p04 0.34, p05 0.47, p06 0.28, p07 0.23, p08 0.71, p09 0.33,
p10–p12 1.00 (empty) — 52/100.
