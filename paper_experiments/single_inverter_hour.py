#!/usr/bin/env python3
"""
Single-inverter, one-hour (3,600 s) gas comparison behind the paper's Table II
(Table \\ref{tab:gas1}).

Two input sources, selected with --source:

  python    (default) iot-simulation/mock_data/realistic_sunny.csv, from
            the repository's Python single-diode PV generator
            (iot-simulation/generate_mock_data.py, 350 W x 14-panel
            string, ~5 kW). Its native resolution is 5 minutes (12
            rows/hour); this script holds each row for 300 consecutive
            1 Hz samples (zero-order hold) to build exactly 3,600 samples.

  modelica  iot-simulation/mock_data/modelica_pv.csv, from the real
            OpenModelica single-diode model (modelica/PVInverter.mo,
            run via modelica/run_pv.py). This file is native 1 Hz, so
            the chosen hour's 3,600 rows are used directly, no
            zero-order hold.

Run modelica/run_pv.py first to (re)generate modelica_pv.csv.

Policies (same constants as the Table III / Fig. 3 reference simulator,
paper_experiments/ard_reference.py: T_tgt=60 s, D_min=1 kJ, D_max=500 kJ,
D_0=10 kJ, m in [0.6, 1.4]):
  direct        mint every reading with P > 0 kW
  static100     mint every 100 readings (count-based batch)
  ard_interval  Eq. (4) with the market signal switched off (m = 1)
  ard_dual      full dual-signal Eq. (4), OU price ratio (same process as
                ard_reference.py, independent seed)

Gas is the assumed constant 70,000/mint used throughout the paper's
Table II (not an on-chain measurement; the measured 110,281-146,849
gas/tx figures come from the separate testbed campaign, Section VI-D).

Usage: python single_inverter_hour.py --hour 11 --seed 0
       python single_inverter_hour.py --hour 11 --seeds 0,1,2,3,4 --source both
"""
import argparse
import csv
import json
import os

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
MOCK_DATA_DIR = os.path.join(os.path.dirname(HERE), "iot-simulation", "mock_data")
CSV_PATHS = {
    "python": os.path.join(MOCK_DATA_DIR, "realistic_sunny.csv"),
    "modelica": os.path.join(MOCK_DATA_DIR, "modelica_pv.csv"),
}
OUT = os.path.join(HERE, "results")

T_TGT = 60.0
D_MIN, D_MAX, D_0 = 1.0, 500.0, 10.0
M_MIN, M_MAX = 0.6, 1.4
OU_THETA, OU_STD = 0.02, 0.03
GAS_PER_MINT = 70_000
N = 3600
HOLD_S = 300  # 5 min of CSV resolution -> 300 x 1 Hz samples


def load_hour_trace(hour, source):
    csv_path = CSV_PATHS[source]
    if not os.path.exists(csv_path):
        raise FileNotFoundError(
            f"{csv_path} not found. Run modelica/run_pv.py first." if source == "modelica" else csv_path
        )
    with open(csv_path) as f:
        rows = list(csv.DictReader(f))
    hour_rows = [r for r in rows if int(r["Timestamp"][11:13]) == hour]
    if not hour_rows:
        raise ValueError(f"no rows for hour {hour:02d} in {csv_path}")
    vals = [float(r["Power_kW"]) for r in hour_rows]
    if source == "modelica":
        # native 1 Hz: use the hour's samples directly, no zero-order hold
        if len(vals) < N:
            raise ValueError(f"hour {hour:02d} has only {len(vals)} rows in {csv_path}, need {N}")
        trace = vals[:N]
    else:
        trace = []
        for v in vals:
            trace.extend([v] * HOLD_S)
        trace = (trace * ((N // len(trace)) + 1))[:N]
    return np.array(trace), hour_rows


def price_ratio(rng, n):
    sigma = OU_STD * np.sqrt(2 * OU_THETA)
    y = np.zeros(n)
    for i in range(1, n):
        y[i] = y[i - 1] * (1 - OU_THETA) + sigma * rng.standard_normal()
    return np.clip(1.0 + y, M_MIN, M_MAX)


def run_ard(p, m, use_market):
    D = D_0
    E = 0.0
    t_last = 0.0
    mint_t = []
    for i, pw in enumerate(p):
        t = i + 1.0
        E += pw
        if E >= D:
            dt = t - t_last
            mk = m[i] if use_market else 1.0
            D = float(np.clip(D * (1.0 + (T_TGT - dt) / T_TGT) * mk, D_MIN, D_MAX))
            mint_t.append(t)
            E = 0.0
            t_last = t
    return np.array(mint_t)


def run_direct(p):
    return np.array([i + 1.0 for i, pw in enumerate(p) if pw > 0])


def run_static_count(n_readings, batch=100):
    return np.array([float(i + 1) for i in range(batch - 1, n_readings, batch)])


def intervals_of(mint_t):
    if len(mint_t) == 0:
        return np.array([])
    prev = np.concatenate(([0.0], mint_t[:-1]))
    return mint_t - prev


def row(name, mint_t, direct_gas=None):
    iv = intervals_of(mint_t)
    gas = int(len(mint_t) * GAS_PER_MINT)
    r = {
        "strategy": name,
        "mints": int(len(mint_t)),
        "gas": gas,
        "interval_min_s": float(iv.min()) if iv.size else None,
        "interval_max_s": float(iv.max()) if iv.size else None,
        "interval_mean_s": float(iv.mean()) if iv.size else None,
    }
    if direct_gas:
        r["reduction_vs_direct"] = 1.0 - gas / direct_gas
    return r


def run_one(hour, seed, source):
    p, hour_rows = load_hour_trace(hour, source)
    rng = np.random.default_rng(seed)
    m = price_ratio(rng, len(p))

    direct_t = run_direct(p)
    static_t = run_static_count(len(p), 100)
    ard_int_t = run_ard(p, m, use_market=False)
    ard_dual_t = run_ard(p, m, use_market=True)

    direct_row = row("Direct Push", direct_t)
    direct_row["reduction_vs_direct"] = 0.0
    rows = [
        direct_row,
        row("Static Batch (x100)", static_t, direct_row["gas"]),
        row("ARD, interval only", ard_int_t, direct_row["gas"]),
        row("ARD, dual-signal", ard_dual_t, direct_row["gas"]),
    ]

    results = {
        "input": {
            "source": CSV_PATHS[source],
            "source_label": source,
            "generator": (
                "iot-simulation/generate_mock_data.py (single-diode PV approximation, 350 W x 14 panels)"
                if source == "python" else
                "modelica/PVInverter.mo (real single-diode SDM, Rs/Rp fitted, 350 W x 14 panels), via modelica/run_pv.py"
            ),
            "simulated_day": "2026-02-24",
            "hour_window": f"{hour:02d}:00-{hour + 1:02d}:00",
            "raw_power_kw": [float(r["Power_kW"]) for r in hour_rows][:12],
            "raw_rows_in_hour": len(hour_rows),
            "upsampling": (
                f"each 5-min CSV row held for {HOLD_S} consecutive 1 Hz samples (zero-order hold) to build {N} samples"
                if source == "python" else
                "none: modelica_pv.csv is native 1 Hz, this hour's 3,600 rows used directly"
            ),
            "seed": seed,
        },
        "ard_constants": {"T_tgt_s": T_TGT, "D_min_kJ": D_MIN, "D_max_kJ": D_MAX, "D_0_kJ": D_0, "m_bounds": [M_MIN, M_MAX]},
        "gas_per_mint_assumed": GAS_PER_MINT,
        "rows": rows,
    }
    return results


def print_table(all_results):
    hdr = f"{'source':9s} {'seed':4s} {'strategy':22s} {'mints':>6s} {'gas':>12s} {'interval (s)':>22s} {'reduction':>10s}"
    print(hdr)
    print("-" * len(hdr))
    for res in all_results:
        src = res["input"]["source_label"]
        seed = res["input"]["seed"]
        for r in res["rows"]:
            iv = (f"{r['interval_min_s']:.1f}-{r['interval_max_s']:.1f} (mean {r['interval_mean_s']:.1f})"
                  if r["interval_min_s"] is not None else "n/a")
            red = f"{r['reduction_vs_direct'] * 100:.2f}%" if r.get("reduction_vs_direct") is not None else "n/a"
            print(f"{src:9s} {seed:<4d} {r['strategy']:22s} {r['mints']:>6d} {r['gas']:>12,d} {iv:>22s} {red:>10s}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hour", type=int, default=11)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--seeds", type=str, default=None,
                     help="comma-separated list of seeds to run, e.g. 0,1,2,3,4 (overrides --seed)")
    ap.add_argument("--source", choices=["python", "modelica", "both"], default="python")
    args = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)

    seeds = [int(s) for s in args.seeds.split(",")] if args.seeds else [args.seed]
    sources = ["python", "modelica"] if args.source == "both" else [args.source]

    all_results = []
    for source in sources:
        for seed in seeds:
            res = run_one(args.hour, seed, source)
            all_results.append(res)
            out_path = os.path.join(OUT, f"single_inverter_hour_{source}_{args.hour:02d}_seed{seed}.json")
            with open(out_path, "w") as f:
                json.dump(res, f, indent=2)

    print_table(all_results)


if __name__ == "__main__":
    main()
