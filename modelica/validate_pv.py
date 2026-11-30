#!/usr/bin/env python3
"""
Validate modelica/PVInverter.mo before it is used for any paper result:

  1. STC peak power check: evaluate the model's own singleDiodeCurrent
     function directly through omc at G=1000 W/m2, Tc=25 degC, and assert
     the result lands in [4.7, 5.1] kW (target: "peak near 5 kW").
  2. I-V / P-V curve: trace the fitted single-diode model's I-V and P-V
     curves at STC in Python (same parameters as fitted_params.json) and
     save modelica/pv_iv_curve.png with the MPP marked.
  3. Bounds test: read iot-simulation/mock_data/modelica_pv.csv (written
     by modelica/run_pv.py) and assert 0 <= Power_kW <= 5.5 and
     Voltage, Current >= 0 for every row.

Usage: python validate_pv.py
"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
CSV_PATH = os.path.join(REPO, "iot-simulation", "mock_data", "modelica_pv.csv")
PARAMS_PATH = os.path.join(HERE, "fitted_params.json")

with open(PARAMS_PATH) as f:
    PARAMS = json.load(f)

RS = PARAMS["fitted"]["Rs_ohm"]
RP = PARAMS["fitted"]["Rp_ohm"]
I0 = PARAMS["fitted"]["I0_A"]
VT = PARAMS["fitted"]["Vt_V"]
ISC_REF = PARAMS["panel"]["Isc_ref_A"]
VOC_REF = PARAMS["panel"]["Voc_ref_V"]
NP = 14
MPPT_RATIO = PARAMS["mpp_target"]["Vmp_V"] / VOC_REF


def step1_stc_check(omc_bin):
    mos = f"""
loadModel(Modelica);
getErrorString();
loadFile("{os.path.join(HERE, 'PVInverter.mo')}");
getErrorString();
Isc_ref := {ISC_REF}; Voc_ref := {VOC_REF}; Ns := 72; aIdeal := 1.2; Eg := 1.12;
Tref := 298.15; kB := 1.3806503e-23; qE := 1.60217646e-19;
Rs_panel := {RS}; Rp_panel := {RP}; Np := {NP};
Irs := Isc_ref / (exp(qE*Voc_ref/(Ns*aIdeal*kB*Tref)) - 1);
I0v := Irs * (Tref/Tref)^3 * exp((qE*Eg/(aIdeal*kB)) * (1/Tref - 1/Tref));
Vt := aIdeal*Ns*kB*Tref/qE;
Iph := Isc_ref;
Vstring_ref := ({MPPT_RATIO}) * Np * Voc_ref;
Vpanel_op := Vstring_ref/Np;
Ipanel := PVInverter.singleDiodeCurrent(Vpanel_op, Iph, I0v, Vt, Rs_panel, Rp_panel, Iph);
Pdc_kW := Vstring_ref * Ipanel / 1000.0;
print("PDC_KW=" + String(Pdc_kW) + "\\n");
"""
    mos_path = os.path.join(HERE, "_stc_check.mos")
    with open(mos_path, "w") as f:
        f.write(mos)
    proc = subprocess.run([omc_bin, mos_path], capture_output=True, text=True)
    out = proc.stdout
    pdc_kw = None
    for line in out.splitlines():
        if line.startswith("PDC_KW="):
            pdc_kw = float(line.split("=", 1)[1])
    if pdc_kw is None:
        raise RuntimeError(f"could not parse STC check output:\n{out}\n{proc.stderr}")
    print(f"[1/3] STC peak power: {pdc_kw:.6f} kW (target 4.7-5.1 kW)")
    assert 4.7 <= pdc_kw <= 5.1, f"STC peak power {pdc_kw} kW outside [4.7, 5.1]"
    print("      PASS")
    return pdc_kw


def current_at_v(v, ipv, i0, vt, rs, rp, iguess):
    import math
    i = iguess
    for _ in range(100):
        f = ipv - i0 * (math.exp((v + i * rs) / vt) - 1) - (v + i * rs) / rp - i
        fp = -i0 * math.exp((v + i * rs) / vt) * (rs / vt) - rs / rp - 1
        i = i - f / fp
    return i


def step2_iv_curve():
    import numpy as np
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    vs = np.linspace(0.01, VOC_REF * 0.999, 400)
    iph = ISC_REF
    is_ = np.array([current_at_v(v, iph, I0, VT, RS, RP, iph) for v in vs])
    is_ = np.clip(is_, 0, None)
    ps = vs * is_
    k = int(np.argmax(ps))
    vmp, imp, pmp = vs[k], is_[k], ps[k]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(9, 4))
    ax1.plot(vs, is_, color="#0072B2")
    ax1.plot([vmp], [imp], "rx", ms=8, label=f"MPP ({vmp:.2f} V, {imp:.3f} A)")
    ax1.set_xlabel("Panel voltage (V)")
    ax1.set_ylabel("Panel current (A)")
    ax1.set_title("I-V curve (per panel, STC)")
    ax1.legend()
    ax1.grid(alpha=0.3)

    ax2.plot(vs, ps, color="#D97706")
    ax2.plot([vmp], [pmp], "rx", ms=8, label=f"MPP ({vmp:.2f} V, {pmp:.2f} W)")
    ax2.set_xlabel("Panel voltage (V)")
    ax2.set_ylabel("Panel power (W)")
    ax2.set_title("P-V curve (per panel, STC)")
    ax2.legend()
    ax2.grid(alpha=0.3)

    fig.tight_layout()
    out_path = os.path.join(HERE, "pv_iv_curve.png")
    fig.savefig(out_path, dpi=150)
    print(f"[2/3] I-V/P-V curve saved to {out_path}")
    print(f"      MPP at V={vmp:.3f} V, I={imp:.4f} A, P={pmp:.4f} W (per panel)")
    print("      PASS")


def step3_bounds_test():
    import csv
    if not os.path.exists(CSV_PATH):
        raise FileNotFoundError(f"{CSV_PATH} not found. Run modelica/run_pv.py first.")
    n = 0
    violations = 0
    peak = 0.0
    with open(CSV_PATH) as f:
        for row in csv.DictReader(f):
            n += 1
            v, i, p = float(row["Voltage"]), float(row["Current"]), float(row["Power_kW"])
            peak = max(peak, p)
            if not (0 <= p <= 5.5) or v < 0 or i < 0:
                violations += 1
    print(f"[3/3] Bounds test: {n} rows, {violations} violations, peak={peak:.4f} kW")
    assert violations == 0, f"{violations} rows violated bounds"
    assert n > 0, "no rows found"
    print("      PASS")


def main():
    omc_bin = os.path.join(REPO, ".miniforge", "bin", "omc")
    if not os.path.exists(omc_bin):
        omc_bin = "omc"
    step1_stc_check(omc_bin)
    step2_iv_curve()
    step3_bounds_test()
    print("\nAll validations passed.")


if __name__ == "__main__":
    main()
