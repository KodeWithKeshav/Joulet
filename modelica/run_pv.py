#!/usr/bin/env python3
"""
Simulate modelica/PVInverter.mo with omc over an 8 h day at 1 Hz and write
iot-simulation/mock_data/modelica_pv.csv in the same column layout as
realistic_sunny.csv (Timestamp, Device_ID, Voltage, Current, Power_kW).

Simulation window: model time t_h in [0, 8) maps to clock hours
[6:00, 14:00) on simulated day 2026-02-24 (sunrise 6:00, solar noon at the
window's midpoint, 10:00, since the model's clear-sky peak sits at the
center of its own 8 h window). 28,800 samples at 1 Hz = exactly 8 h, no
upsampling needed downstream.

Usage: python run_pv.py [--omc PATH_TO_OMC]
"""
import argparse
import csv
import os
import subprocess
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
OUT_CSV = os.path.join(REPO, "iot-simulation", "mock_data", "modelica_pv.csv")
SIM_CSV = os.path.join(HERE, "PVInverter.PVArray8Hour_res.csv")
MOS_PATH = os.path.join(HERE, "_run_pv.mos")

STOP_TIME_S = 28800  # 8 h
CLOCK_START_HOUR = 6  # sunrise, same convention as generate_mock_data.py
SIM_DAY = "2026-02-24"


def simulate(omc_bin):
    mos = f"""
loadModel(Modelica);
getErrorString();
loadFile("{os.path.join(HERE, 'PVInverter.mo')}");
getErrorString();
simulate(PVInverter.PVArray8Hour, stopTime={STOP_TIME_S}, numberOfIntervals={STOP_TIME_S},
  outputFormat="csv",
  variableFilter="t_h|G|Tc|Pdc|Vgrid|Igrid|PkW|Ipanel|Vstring_ref|cloudFactor");
getErrorString();
"""
    with open(MOS_PATH, "w") as f:
        f.write(mos)
    env = dict(os.environ)
    env["PATH"] = os.path.join(REPO, ".miniforge", "bin") + ":" + env.get("PATH", "")
    proc = subprocess.run([omc_bin, MOS_PATH], capture_output=True, text=True, env=env, cwd=HERE)
    print(proc.stdout[-1500:])
    if "Error" in proc.stdout and "LOG_SUCCESS" not in proc.stdout:
        raise RuntimeError(f"omc simulation failed:\n{proc.stdout}\n{proc.stderr}")
    if not os.path.exists(SIM_CSV):
        raise RuntimeError(f"expected simulation output not found: {SIM_CSV}")


def write_csv():
    base_day = datetime.strptime(SIM_DAY, "%Y-%m-%d")
    with open(SIM_CSV) as f:
        rows = list(csv.DictReader(f))
    os.makedirs(os.path.dirname(OUT_CSV), exist_ok=True)
    peak_kw = 0.0
    energy_kwh = 0.0
    prev_t = None
    with open(OUT_CSV, "w", newline="") as out:
        w = csv.writer(out)
        w.writerow(["Timestamp", "Device_ID", "Voltage", "Current", "Power_kW"])
        for r in rows:
            t = float(r["time"])
            if prev_t is not None and t == prev_t:
                continue  # omc duplicates the first/event samples; keep one per second
            prev_t = t
            clock_time = base_day + timedelta(hours=CLOCK_START_HOUR, seconds=t)
            pkw = float(r["PkW"])
            v = float(r["Vgrid"])
            i = float(r["Igrid"])
            w.writerow([clock_time.isoformat(), "modelica_pv_array",
                        round(v, 2), round(i, 3), round(pkw, 4)])
            peak_kw = max(peak_kw, pkw)
            energy_kwh += pkw * (1.0 / 3600.0)
    print(f"wrote {OUT_CSV}")
    print(f"peak power: {peak_kw:.4f} kW")
    print(f"energy over window: {energy_kwh:.4f} kWh")
    print(f"hour window used: {CLOCK_START_HOUR:02d}:00-{CLOCK_START_HOUR + 8:02d}:00 on {SIM_DAY}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--omc", default=os.path.join(REPO, ".miniforge", "bin", "omc"))
    args = ap.parse_args()
    simulate(args.omc)
    write_csv()


if __name__ == "__main__":
    main()
