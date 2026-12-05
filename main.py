#!/usr/bin/env python3
"""undervisited-radar — Variant A (westi entry).

Rank the next breakout among undervisited games (< 25,000 visits).
21-feature logistic ranker, fitted weights (fixed), deterministic,
stdlib only. Reads one snapshot JSON, writes {"ranked": [...]}.
"""
import json
import math
import os
import sys

W = [0.235056, 0.39955, 0.548428, -0.254287, -0.082319, 0.611353, 0.116951,
     0.353206, 0.204036, -0.297325, -0.230967, 0.314975, -0.063692, 0.115838,
     -0.611982, 0.185398, -0.185064, 0.131824, 0.369901, 0.267404, 0.216243]
B = -4.57776
MU = [4.624823, 4.712229, 4.727516, 0.969832, 1.235262, 0.037264, 1.027543,
      0.052467, 1.389871, 3.651685, 1.594397, 1.331671, 40.056408, 0.852258,
      0.473953, -2.955848, 8.060291, 0.433299, 1.062459, 0.395794, 0.143656]
SD = [1.50224, 1.546112, 1.571009, 1.764427, 2.043192, 0.084014, 1.732146,
      0.029847, 0.774814, 1.480906, 2.104707, 1.16758, 195.984546, 0.287697,
      0.528077, 1.073713, 1.31499, 0.460345, 0.149187, 0.137174, 0.35074]


def mean(xs):
    return sum(xs) / len(xs) if xs else 0.0


def median(xs):
    s = sorted(xs)
    n = len(s)
    if n == 0:
        return 0.0
    if n % 2 == 1:
        return float(s[n // 2])
    return (s[n // 2 - 1] + s[n // 2]) / 2.0


def ols_slope(ys):
    n = len(ys)
    if n < 2:
        return 0.0
    tbar = (n - 1) / 2.0
    ybar = mean(ys)
    num = sum((t - tbar) * (y - ybar) for t, y in enumerate(ys))
    den = sum((t - tbar) ** 2 for t in range(n))
    return num / den if den else 0.0


def log_slope_of(d):
    return ols_slope([math.log(v + 1) for v in d])


def week_features(games):
    """Week-level features shared by all games in the snapshot."""
    if not games:
        return 0.0, 0.0, 0.0
    nw = min(len(g.get("daily_visits") or []) for g in games)
    if nw == 0:
        return 0.0, 0.0, 0.0
    tot = [0.0] * nw
    for g in games:
        d = g.get("daily_visits") or []
        for t in range(nw):
            tot[t] += d[t]
    wk_drift = (tot[-1] - tot[0]) / max(tot[0], 1)
    h = nw // 2
    gws = []
    for g in games:
        d = g.get("daily_visits") or []
        if h == 0:
            gws.append(0.0)
            continue
        e = mean(d[:h])
        r = mean(d[-h:])
        if e > 0:
            gws.append(r / e)
        elif r > 0:
            gws.append(9.9)
        else:
            gws.append(0.0)
    wk_med_growth = median(gws)
    wk_frac_growing = (sum(1 for v in gws if v > 1.2) / len(gws)) if gws else 0.0
    return wk_drift, wk_med_growth, wk_frac_growing


def game_probability(g, wk_drift, wk_med_growth, wk_frac_growing):
    d = [float(v) for v in (g.get("daily_visits") or [])]
    if not d:
        return 0.0
    n = len(d)
    visits = float(g.get("visits", 0))
    favs = float(g.get("favorites", 0))
    sess = float(g.get("avg_session_min", 0))
    age = float(g.get("days_since_release", 0))
    r3 = mean(d[-3:])
    r7 = mean(d[-7:])
    last = d[-1]
    mx = max(d)
    med = median(d)
    slope = ols_slope(d)
    log_slope = log_slope_of(d)
    # Robust log slope: replace first occurrence of the max with int(median).
    d2 = list(d)
    for i, v in enumerate(d2):
        if v == mx:
            d2[i] = float(int(med))
            break
    log_slope_rob = log_slope_of(d2)
    early = mean(d[:7]) if n >= 7 else mean(d)
    if early > 0:
        growth = r7 / early
    elif r7 > 0:
        growth = 99.0
    else:
        growth = 0.0
    spike_ratio = mx / (med + 1)
    nz = sum(1 for v in d if v > 0)
    last3 = mean(d[-3:])
    prev3 = mean(d[-6:-3]) if n >= 6 else 0.0
    last3_growth = last3 / (prev3 + 1.0)
    tail7 = d[-7:]
    tail_mean = mean(tail7)
    var = sum((v - tail_mean) ** 2 for v in tail7) / len(tail7)
    flat = math.sqrt(var) / (tail_mean + 1e-9)
    last_r7 = last / (r7 + 1.0)
    need = (100000.0 - visits) / 30.0
    fav = favs / visits if visits > 0 else 0.0
    launch = 1.0 if (age <= 5 and nz <= 5) else 0.0
    feats = [
        math.log(r7 + 1),
        math.log(r3 + 1),
        math.log(last + 1),
        log_slope_rob * 10,
        log_slope * 10,
        slope / (r7 + 1),
        math.log(growth + 0.01),
        fav,
        sess / 10,
        math.log(age + 1),
        math.log(spike_ratio + 0.01),
        last_r7,
        last3_growth,
        nz / 14,
        flat,
        math.log(r7 / need + 0.01),
        math.log(visits + 1),
        wk_drift,
        wk_med_growth,
        wk_frac_growing,
        launch,
    ]
    logit = B + sum(((x - mu) / sd) * w for x, mu, sd, w in zip(feats, MU, SD, W))
    if logit >= 0:
        return 1.0 / (1.0 + math.exp(-logit))
    e = math.exp(logit)
    return e / (1.0 + e)


def rank_snapshot(data):
    games = data.get("games") or []
    wk_drift, wk_med_growth, wk_frac_growing = week_features(games)
    if wk_drift < 0.05 and wk_med_growth < 0.95:
        return []
    scored = []
    for g in games:
        if float(g.get("visits", 0)) >= 25000:
            continue
        p = game_probability(g, wk_drift, wk_med_growth, wk_frac_growing)
        scored.append((g.get("id"), p))
    sum_p = sum(p for _, p in scored)
    if sum_p < 0.5:
        return []
    k = int(round(sum_p))
    k = max(1, min(10, k))
    scored.sort(key=lambda t: (-t[1], t[0]))
    return [gid for gid, _ in scored[:k]]


def process_file(in_path, out_path):
    with open(in_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    ranked = rank_snapshot(data)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump({"ranked": ranked}, f)
        f.write("\n")


def main(argv):
    if len(argv) >= 3:
        process_file(argv[1], argv[2])
        return 0
    if len(argv) >= 2:
        process_file(argv[1], argv[1] + ".out")
        return 0
    in_dir = os.environ.get("MAKEFUN_INPUT_DIR", "/input")
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    case_id = os.environ.get("MAKEFUN_CASE_ID")
    if case_id:
        process_file(os.path.join(in_dir, case_id + ".in"),
                     os.path.join(out_dir, case_id + ".out"))
        return 0
    os.makedirs(out_dir, exist_ok=True)
    for name in sorted(os.listdir(in_dir)):
        if name.endswith(".in"):
            process_file(os.path.join(in_dir, name),
                         os.path.join(out_dir, name[:-3] + ".out"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
