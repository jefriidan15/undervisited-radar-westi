#!/usr/bin/env python3
"""Undervisited Radar — Variant A (westi entry).

Ranks Roblox games under 25,000 visits most likely to break out past
100,000 visits in the next 30 days, from a single snapshot of daily
visits. Pure stdlib, fully deterministic: no randomness, no network,
no timestamps. Reads /input/<id>.in, writes /output/<id>.out.

Model: per-game logistic regression over 21 features (see FEATURES),
standardized with fixed mu/sd, plus two week-level gate features.
Decision rule: quiet-week gate, then a sum-of-probabilities gate,
then top-k by probability (ties by game id).
"""

import json
import math
import os
import sys

# --- Fitted model (Variant A: 21 features, fixed) -------------------------
WEIGHTS = [
    0.235056, 0.39955, 0.548428, -0.254287, -0.082319, 0.611353, 0.116951,
    0.353206, 0.204036, -0.297325, -0.230967, 0.314975, -0.063692, 0.115838,
    -0.611982, 0.185398, -0.185064, 0.131824, 0.369901, 0.267404, 0.216243,
]
BIAS = -4.57776
MU = [
    4.624823, 4.712229, 4.727516, 0.969832, 1.235262, 0.037264, 1.027543,
    0.052467, 1.389871, 3.651685, 1.594397, 1.331671, 40.056408, 0.852258,
    0.473953, -2.955848, 8.060291, 0.433299, 1.062459, 0.395794, 0.143656,
]
SD = [
    1.50224, 1.546112, 1.571009, 1.764427, 2.043192, 0.084014, 1.732146,
    0.029847, 0.774814, 1.480906, 2.104707, 1.16758, 195.984546, 0.287697,
    0.528077, 1.073713, 1.31499, 0.460345, 0.149187, 0.137174, 0.35074,
]

ELIGIBLE_MAX_VISITS = 25000
BREAKOUT_TARGET = 100000


def mean(xs):
    return sum(xs) / len(xs) if xs else 0.0


def median(xs):
    s = sorted(xs)
    n = len(s)
    if n == 0:
        return 0.0
    mid = n // 2
    if n % 2:
        return float(s[mid])
    return (s[mid - 1] + s[mid]) / 2.0


def pop_std(xs):
    if not xs:
        return 0.0
    m = mean(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / len(xs))


def ols_slope(values):
    """OLS slope of `values` against t = 0..n-1."""
    n = len(values)
    if n < 2:
        return 0.0
    tbar = (n - 1) / 2.0
    vbar = mean(values)
    num = sum((t - tbar) * (v - vbar) for t, v in enumerate(values))
    den = sum((t - tbar) ** 2 for t in range(n))
    return num / den if den else 0.0


def log_slope_of(d):
    return ols_slope([math.log(v + 1.0) for v in d])


def robust_log_slope(d, mx, med):
    """log_slope after replacing the FIRST max entry with int(median)."""
    dd = list(d)
    for i, v in enumerate(dd):
        if v == mx:
            dd[i] = int(med)
            break
    return log_slope_of(dd)


def week_features(games):
    """Week-level context over ALL games in the snapshot."""
    if not games:
        return 0.0, 0.0, 0.0
    nw = min(len(g["daily_visits"]) for g in games)
    tot = [0.0] * nw
    for g in games:
        d = g["daily_visits"]
        for t in range(nw):
            tot[t] += d[t]
    wk_drift = (tot[-1] - tot[0]) / max(tot[0], 1.0)
    h = nw // 2
    grows = []
    for g in games:
        d = g["daily_visits"]
        e = mean(d[:h]) if h else 0.0
        r = mean(d[-h:]) if h else 0.0
        if e > 0:
            grows.append(r / e)
        elif r > 0:
            grows.append(9.9)
        else:
            grows.append(0.0)
    wk_med_growth = median(grows)
    wk_frac_growing = (
        sum(1 for x in grows if x > 1.2) / len(grows) if grows else 0.0
    )
    return wk_drift, wk_med_growth, wk_frac_growing


def game_features(g, wk_drift, wk_med_growth, wk_frac_growing):
    """The 21 Variant A features, in model order."""
    d = [float(v) for v in g["daily_visits"]]
    n = len(d)
    visits = float(g["visits"])
    favs = float(g["favorites"])
    sess = float(g["avg_session_min"])
    age = float(g["days_since_release"])

    r3 = mean(d[-3:])
    r7 = mean(d[-7:])
    last = d[-1]
    mx = max(d)
    med = median(d)
    slope = ols_slope(d)
    ls = log_slope_of(d)
    lsr = robust_log_slope(d, mx, med)
    early = mean(d[:7]) if n >= 7 else mean(d)
    if early > 0:
        growth = r7 / early
    elif r7 > 0:
        growth = 99.0
    else:
        growth = 0.0
    spike_ratio = mx / (med + 1.0)
    nz = sum(1 for v in d if v > 0)
    last3 = mean(d[-3:])
    prev3 = mean(d[-6:-3])
    last3_growth = last3 / (prev3 + 1.0)
    tail7 = d[-7:]
    flat = pop_std(tail7) / (mean(tail7) + 1e-9)
    last_r7 = last / (r7 + 1.0)
    need = (BREAKOUT_TARGET - visits) / 30.0
    # Eligible games always have visits < 25000, so need > 0 in practice;
    # clamp anyway so a malformed snapshot can never crash the log below.
    need = max(need, 1e-9)
    fav = favs / visits if visits > 0 else 0.0
    launch = 1.0 if (age <= 5 and nz <= 5) else 0.0

    return [
        math.log(r7 + 1.0),
        math.log(r3 + 1.0),
        math.log(last + 1.0),
        lsr * 10.0,
        ls * 10.0,
        slope / (r7 + 1.0),
        math.log(growth + 0.01),
        fav,
        sess / 10.0,
        math.log(age + 1.0),
        math.log(spike_ratio + 0.01),
        last_r7,
        last3_growth,
        nz / 14.0,
        flat,
        math.log(r7 / need + 0.01),
        math.log(visits + 1.0),
        wk_drift,
        wk_med_growth,
        wk_frac_growing,
        launch,
    ]


def breakout_prob(feats):
    logit = BIAS
    for x, w, mu, sd in zip(feats, WEIGHTS, MU, SD):
        logit += ((x - mu) / sd) * w
    if logit >= 0:
        return 1.0 / (1.0 + math.exp(-logit))
    e = math.exp(logit)
    return e / (1.0 + e)


def rank_snapshot(data):
    games = data.get("games", [])
    wk_drift, wk_med_growth, wk_frac_growing = week_features(games)

    # Gate 1: quiet week — nothing is expected to break out.
    if wk_drift < 0.05 and wk_med_growth < 0.95:
        return []

    scored = []
    for g in games:
        if g["visits"] >= ELIGIBLE_MAX_VISITS:
            continue
        feats = game_features(g, wk_drift, wk_med_growth, wk_frac_growing)
        scored.append((breakout_prob(feats), g["id"]))

    # Gate 2: total expected breakouts too low to name any.
    total_p = sum(p for p, _ in scored)
    if total_p < 0.5:
        return []

    k = int(round(total_p))
    k = max(1, min(10, k))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [gid for _, gid in scored[:k]]


def process_file(in_path, out_path):
    with open(in_path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    answer = {"ranked": rank_snapshot(data)}
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(answer, fh, separators=(",", ":"))
        fh.write("\n")


def main(argv):
    # (a) explicit argv paths: main.py <input> [ <output> ]
    if len(argv) >= 2:
        in_path = argv[1]
        if len(argv) >= 3:
            out_path = argv[2]
        else:
            base = os.path.basename(in_path)
            stem = base[:-3] if base.endswith(".in") else base
            out_path = os.path.join(
                os.environ.get("MAKEFUN_OUTPUT_DIR", "/output"),
                stem + ".out",
            )
        process_file(in_path, out_path)
        return 0

    # (b) env-driven single case
    input_dir = os.environ.get("MAKEFUN_INPUT_DIR")
    case_id = os.environ.get("MAKEFUN_CASE_ID")
    if input_dir and case_id:
        process_file(
            os.path.join(input_dir, case_id + ".in"),
            os.path.join(
                os.environ.get("MAKEFUN_OUTPUT_DIR", "/output"),
                case_id + ".out",
            ),
        )
        return 0

    # (c) scan /input (or MAKEFUN_INPUT_DIR) for *.in, write each to
    #     MAKEFUN_OUTPUT_DIR (default /output).
    scan_dir = input_dir or "/input"
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    names = sorted(
        name for name in os.listdir(scan_dir) if name.endswith(".in")
    )
    if names:
        for name in names:
            stem = name[:-3]
            process_file(
                os.path.join(scan_dir, name),
                os.path.join(out_dir, stem + ".out"),
            )
        return 0

    # (d) piped stdin fallback: one snapshot on stdin, answer on stdout.
    if not sys.stdin.isatty():
        raw = sys.stdin.read()
        if raw.strip():
            data = json.loads(raw)
            json.dump(
                {"ranked": rank_snapshot(data)},
                sys.stdout,
                separators=(",", ":"),
            )
            sys.stdout.write("\n")
            return 0

    sys.stderr.write("no input found\n")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
