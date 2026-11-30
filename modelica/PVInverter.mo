package PVInverter
  "Single-diode PV array model for the Joulet paper's single-inverter gas
   experiment (paper_experiments/single_inverter_hour.py). Panel constants
   match iot-simulation/generate_mock_data.py's 350 W / 72-cell panel; the
   series/shunt resistance (Rs, Rp) that generate_mock_data.py approximates
   as 0/infinite come from modelica/fit_params.py's fit against an
   independent realistic 350 W nameplate MPP (see that script's docstring)."

  function singleDiodeCurrent
    "Solve I = Ipv - I0*(exp((V+I*Rs)/Vt)-1) - (V+I*Rs)/Rp for I by Newton-Raphson."
    input Real V "panel voltage, V";
    input Real Ipv "photocurrent, A";
    input Real I0 "diode saturation current, A";
    input Real Vt "thermal voltage, V";
    input Real Rs "series resistance, ohm";
    input Real Rp "shunt resistance, ohm";
    input Real Iguess "initial guess, A";
    output Real I "panel current, A";
  protected
    Real Ik;
    Real f;
    Real fprime;
  algorithm
    Ik := Iguess;
    for iter in 1:60 loop
      f := Ipv - I0 * (exp((V + Ik * Rs) / Vt) - 1) - (V + Ik * Rs) / Rp - Ik;
      fprime := -I0 * exp((V + Ik * Rs) / Vt) * (Rs / Vt) - Rs / Rp - 1;
      Ik := Ik - f / fprime;
    end for;
    I := Ik;
  end singleDiodeCurrent;

  model PVArray8Hour
    "14-panel string (~5 kW), 8 h clear-sky window with seeded cloud
     transients, fixed-ratio MPPT. Model time t in [0, 28800] s maps to an
     8 h day; see modelica/run_pv.py for the clock-time mapping."

    // panel constants, identical to iot-simulation/generate_mock_data.py
    parameter Real Isc_ref = 9.8 "A, STC short-circuit current";
    parameter Real Voc_ref = 46.5 "V, STC open-circuit voltage";
    parameter Integer Ns = 72 "cells in series per panel";
    parameter Real aIdeal = 1.2 "diode ideality factor";
    parameter Real Eg = 1.12 "eV, silicon bandgap";
    parameter Real Ki = 0.005 "A/K, Isc temperature coefficient";
    parameter Real Kv = -0.13 "V/K, Voc temperature coefficient";
    parameter Real Tref = 298.15 "K, 25 degC";
    parameter Real Gref = 1000 "W/m2, STC irradiance";
    parameter Real kB = 1.3806503e-23 "J/K, Boltzmann constant";
    parameter Real qE = 1.60217646e-19 "C, electron charge";

    // fitted series/shunt resistance, from modelica/fit_params.py
    // (Rs=0.2372 ohm, Rp=2040.193 ohm; see modelica/fitted_params.json)
    parameter Real Rs_panel = 0.2372 "ohm, fitted series resistance";
    parameter Real Rp_panel = 2040.193 "ohm, fitted shunt resistance";

    parameter Integer Np = 14 "panels in series (matches the ~5 kW string)";
    parameter Real mpptRatio = 38.0 / 46.5
      "fixed-ratio MPPT: Vstring_ref = mpptRatio * Np * Voc_T";

    // diurnal / cloud profile
    parameter Real dayLength_h = 8 "h, simulated window length";
    parameter Real Gpeak = 1000 "W/m2, clear-sky peak irradiance (true STC)";
    parameter Real cloudSigma = 0.18 "cloud-noise relative std dev";
    parameter Real cloudFloor = 0.15 "minimum cloud transmission factor";
    parameter Real NOCT = 45 "degC, nominal operating cell temperature";

    inner Modelica.Blocks.Noise.GlobalSeed globalSeed(
      enableNoise = true, fixedSeed = 20260224, useAutomaticSeed = false);
    Modelica.Blocks.Noise.NormalNoise cloudNoise(
      samplePeriod = 90, mu = 0, sigma = cloudSigma, enableNoise = true);

    Real t_h "model time in hours, for the diurnal profile";
    Real hourAngle "radians, 0 at window midpoint";
    Real Gclear "W/m2, clear-sky irradiance before clouds";
    Real cloudFactor "dimensionless, clipped to [cloudFloor, 1]";
    Real G "W/m2, irradiance actually used";
    Real Tamb_C "degC, ambient temperature";
    Real Tc "degC, cell temperature (NOCT-style heating)";
    Real Tc_K "K, cell temperature";
    Real Voc_T "V, temperature-corrected per-panel Voc";
    Real Irs "A, reverse saturation current at Tref";
    Real I0 "A, temperature-corrected diode saturation current";
    Real Vt "V, thermal voltage at Tc";
    Real Iph "A, per-panel photocurrent";
    Real Vstring_ref "V, string operating voltage from fixed-ratio MPPT";
    Real Vpanel_op "V, per-panel operating voltage";
    Real Ipanel "A, string/panel current (series string)";
    Real Pdc "W, DC array power";
    Real Vgrid "V, AC-equivalent voltage (matches generate_mock_data.py)";
    Real Igrid "A, AC-equivalent current";
    Real PkW "kW, AC-equivalent power";

  equation
    t_h = time / 3600.0;
    hourAngle = (t_h - dayLength_h / 2) * (Modelica.Constants.pi / dayLength_h);
    Gclear = max(0, Gpeak * cos(hourAngle));
    cloudFactor = max(cloudFloor, min(1.0, 1.0 + cloudNoise.y));
    G = Gclear * cloudFactor;

    Tamb_C = 15.0 + 15.0 * cos(hourAngle);
    Tc = Tamb_C + (NOCT - 20.0) / 800.0 * G;
    Tc_K = Tc + 273.15;

    Voc_T = Voc_ref + Kv * (Tc_K - Tref);
    Irs = Isc_ref / (exp(qE * Voc_ref / (Ns * aIdeal * kB * Tref)) - 1);
    I0 = Irs * (Tc_K / Tref) ^ 3 *
         exp((qE * Eg / (aIdeal * kB)) * (1 / Tref - 1 / Tc_K));
    Vt = aIdeal * Ns * kB * Tc_K / qE;
    Iph = (Isc_ref + Ki * (Tc_K - Tref)) * (G / Gref);

    Vstring_ref = mpptRatio * Np * Voc_T;
    Vpanel_op = Vstring_ref / Np;
    Ipanel = singleDiodeCurrent(Vpanel_op, Iph, I0, Vt, Rs_panel, Rp_panel, Iph);

    Pdc = Vstring_ref * Ipanel;
    Vgrid = 230.0;
    Igrid = if Pdc > 0 then Pdc / Vgrid else 0.0;
    PkW = (if Pdc > 0 then Pdc else 0.0) / 1000.0;

  end PVArray8Hour;

end PVInverter;
