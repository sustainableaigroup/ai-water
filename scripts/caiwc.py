#!/usr/bin/env python3
"""CAIWC data tables: checks and calculations.

    python scripts/caiwc.py           # recalculate, write data/results.csv, run the checks
    python scripts/caiwc.py check     # the same without writing; fails if results.csv is stale (CI)
    python scripts/caiwc.py review REF   # report sections and data rows changed since REF

The tables in data/ hold every value the calculation uses. Each row names the
report sections (by their {#id}) where the value is set out or quoted. The
first section listed is where the value is defined, and its text must show the
value as written in `shown_as`.

data/caiec-inputs.csv holds the CAIEC factors the worked example and the
reference inventory need. They are copies from sustainableaigroup/ai-emissions;
CLEER Manager reads them from there, never from here.

Standard library only. Python 3.9 or later.
"""
import copy
import csv
import io
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TABLES = {
    "parameters": "data/parameters.csv",
    "caiec": "data/caiec-inputs.csv",
    "providers": "data/providers.csv",
    "zones": "data/zones.csv",
    "examples": "data/examples.csv",
    "scenarios": "data/scenarios.csv",
}
RESULTS = "data/results.csv"
HOURS = 8760
MINUS = "−"


# ---------------------------------------------------------------------------
# Reading

def read(path, ref=None):
    if ref is None:
        full = os.path.join(ROOT, path)
        if not os.path.exists(full):
            return None
        with open(full, encoding="utf-8") as f:
            return f.read()
    r = subprocess.run(["git", "show", f"{ref}:{path}"], cwd=ROOT, capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else None


def load(ref=None):
    d = {}
    for name, path in TABLES.items():
        text = read(path, ref)
        if text is None:
            raise SystemExit(f"{path} is missing.")
        d[name] = list(csv.DictReader(io.StringIO(text)))
    d["P"] = {r["parameter"]: float(r["value"]) for r in d["parameters"]}
    d["P"].update({r["parameter"]: float(r["value"]) for r in d["caiec"]})
    return d


HEADING = re.compile(r"^#{1,6}\s+.*?\{#([^\s}]+)[^}]*\}\s*$")


def report_sections(ref=None):
    """Each section's own text (to the next heading of any level), keyed by its {#id}."""
    text = read("index.qmd", ref) or ""
    text = text.replace("{{< include _changelog.qmd >}}", read("_changelog.qmd", ref) or "")
    out, cur, buf = {}, None, []
    for line in text.splitlines():
        m = HEADING.match(line)
        if m:
            if cur:
                out[cur] = "\n".join(buf)
            cur, buf = m.group(1), []
        elif cur:
            buf.append(line)
    if cur:
        out[cur] = "\n".join(buf)
    return out


def norm(s):
    return re.sub(r"\s+", " ", s.replace(" ", " ").replace(" ", " ").replace("**", ""))


def sections_of(row):
    return [s.strip() for s in (row.get("sections") or row.get("section") or "").split(";") if s.strip()]


# ---------------------------------------------------------------------------
# Calculation

def lifetime_kwh(P):
    """Lifetime accelerator energy per GPU (CAIEC §7.3 basis)."""
    return P["service_life_years"] * HOURS * P["h100_tdp_w"] * P["gpu_avg_power_share"] / 1000


def derived(P):
    """Values the report derives from other parameters, unrounded."""
    life = lifetime_kwh(P)
    per_wafer_m3 = P["tsmc_water_consumed_2024_thousand_m3"] * 1000 / (P["tsmc_wafers_2024_million"] * 1e6)
    emb_vol = per_wafer_m3 * P["h100_wafer_equivalents"] * 1000 / life
    emb_aware = P["ademe_h100_manufacturing_m3eq"] * 1000 / life
    ratio = P["embodied_gco2e_per_kwh_tpu"] / P["embodied_gco2e_per_kwh_gpu"]
    it_twh = P["lbnl_dc_electricity_2023_twh"] * (1 - P["lbnl_infrastructure_share_2023"])
    return {
        "lifetime_accelerator_kwh_gpu": life,
        "tsmc_water_per_wafer_m3": per_wafer_m3,
        "h100_fab_water_l": per_wafer_m3 * P["h100_wafer_equivalents"] * 1000,
        "lbnl_it_electricity_2023_twh": it_twh,
        "wue_site_l_per_kwh_it": P["lbnl_direct_water_2023_billion_l"] / it_twh,
        "emb_water_l_per_kwh_gpu": emb_vol,
        "emb_water_aware_l_eq_per_kwh_gpu": emb_aware,
        "caiec_embodied_ratio_tpu_gpu": ratio,
        "emb_water_l_per_kwh_tpu": emb_vol * ratio,
        "emb_water_aware_l_eq_per_kwh_tpu": emb_aware * ratio,
    }


DERIVED_CHECKS = {   # adopted value: decimals it is rounded to from its derivation
    "wue_site_l_per_kwh_it": 2, "emb_water_l_per_kwh_gpu": 2, "emb_water_aware_l_eq_per_kwh_gpu": 1,
    "caiec_embodied_ratio_tpu_gpu": 2, "emb_water_l_per_kwh_tpu": 2, "emb_water_aware_l_eq_per_kwh_tpu": 1,
}


def factor_set(P, hw, central=None):
    """Factors for one hardware class. With `central`, the adopted embodied factors are
    scaled by the change in their derivation, so scenarios on derivation inputs flow through."""
    gpu = hw == "gpu-served"
    f = {
        "h": P["host_uplift_gpu" if gpu else "host_uplift_tpu"], "i": P["idle_uplift"], "p": P["pue"],
        "d": P["dev_ratio"], "wue": P["wue_site_l_per_kwh_it"], "ewif": P["ewif_l_per_kwh"],
        "cf_site": P["aware_cf_us_nonag"], "cf_gen": P["aware_cf_us_nonag"],
        "emb": P["emb_water_l_per_kwh_gpu" if gpu else "emb_water_l_per_kwh_tpu"],
        "emb_aware": P["emb_water_aware_l_eq_per_kwh_gpu" if gpu else "emb_water_aware_l_eq_per_kwh_tpu"],
    }
    host = P.get("emb_host_multiplier", 1.0)
    if central is not None:
        now, base = derived(P), derived(central)
        f["emb"] *= now["emb_water_l_per_kwh_gpu"] / base["emb_water_l_per_kwh_gpu"]
        f["emb_aware"] *= now["emb_water_aware_l_eq_per_kwh_gpu"] / base["emb_water_aware_l_eq_per_kwh_gpu"]
    f["emb"] *= host
    f["emb_aware"] *= host
    return f


def water(e_acc_kwh, hw, P, central=None):
    """Water for one block of serving accelerator energy, in litres (§8.1)."""
    f = factor_set(P, hw, central)
    e_dev = f["d"] * e_acc_kwh
    legs = {}
    for leg, acc, idle in (("inference", e_acc_kwh, f["i"]), ("development", e_dev, 1.0)):
        it = acc * f["h"] * idle
        fac = it * f["p"]
        w1, w2, w3 = it * f["wue"], fac * f["ewif"], acc * f["emb"]
        w4 = w1 * f["cf_site"] + w2 * f["cf_gen"] + acc * f["emb_aware"]
        legs[leg] = {"accelerator_kwh": acc, "it_kwh": it, "facility_kwh": fac,
                     "onsite_l": w1, "generation_l": w2, "embodied_l": w3, "total_l": w1 + w2 + w3,
                     "scarcity_l_eq": w4, "embodied_scarcity_l_eq": acc * f["emb_aware"],
                     "withdrawal_onsite_l": w1}
    inv = {k: legs["inference"][k] + legs["development"][k] for k in legs["inference"]}
    return {"inference": legs["inference"], "development": legs["development"], "inventory": inv}


def reference_inventory(d, P=None, central=None):
    P = P or d["P"]
    tot = None
    for r in d["examples"]:
        if r["example"] != "reference-inventory":
            continue
        w = water(float(r["serving_accelerator_kwh"]), r["hardware_class"], P, central)["inventory"]
        tot = w if tot is None else {k: tot[k] + w[k] for k in tot}
    return tot


def apply_changes(P, changes):
    P = copy.copy(P)
    for c in changes.split(";"):
        c = c.strip()
        if c:
            k, v = c.split("=")
            P[k.strip()] = float(v)
    return P


def pct(x):
    s = f"{x * 100:+.0f}%"
    return s.replace("-", MINUS) if x < 0 else s


# ---------------------------------------------------------------------------
# Results

def fmt(v, dp):
    return f"{v:,.{dp}f}"


def results(d):
    P = d["P"]
    rows = []
    der = derived(P)
    rows += [
        ("lbnl_it_electricity_2023_twh", der["lbnl_it_electricity_2023_twh"], f"{der['lbnl_it_electricity_2023_twh']:.0f} TWh", "default-wue"),
        ("tsmc_water_per_wafer_m3", der["tsmc_water_per_wafer_m3"], f"{der['tsmc_water_per_wafer_m3']:.1f} m³", "embodied-volume"),
        ("h100_fab_water_l", der["h100_fab_water_l"], f"{round(der['h100_fab_water_l'], -2):,.0f} L", "embodied-volume"),
        ("lifetime_accelerator_kwh_gpu", der["lifetime_accelerator_kwh_gpu"], f"{der['lifetime_accelerator_kwh_gpu']:,.0f} kWh", "amortization"),
    ]
    we = next(r for r in d["examples"] if r["example"] == "worked-example")
    w = water(float(we["serving_accelerator_kwh"]), we["hardware_class"], P)
    for leg in ("inventory", "inference"):
        for k in ("onsite_l", "generation_l", "embodied_l", "total_l", "scarcity_l_eq"):
            v = w[leg][k] / 1000
            dp = 0 if k == "scarcity_l_eq" else 1
            rows.append((f"worked_{leg}_{k.replace('_l_eq', '').replace('_l', '')}_m3", v, f"{v:,.{dp}f}", "worked-example"))
    v = w["development"]["total_l"] / 1000
    rows.append(("worked_development_total_m3", v, f"{v:,.1f}", "worked-example"))
    s = next(r for r in d["examples"] if r["example"] == "session-illustration")
    ws = water(float(s["serving_accelerator_kwh"]), s["hardware_class"], P)["inference"]
    for k in ("onsite_l", "generation_l", "embodied_l", "total_l", "scarcity_l_eq"):
        v = ws[k] * 1000
        dp = 1 if k == "scarcity_l_eq" else 2
        rows.append((f"session_{k.replace('_l_eq', '').replace('_l', '')}_ml", v, f"{v:.{dp}f}", "per-session-illustration"))
    ref = reference_inventory(d)
    for k in ("total_l", "scarcity_l_eq", "onsite_l", "generation_l", "embodied_l"):
        v = ref[k] / 1000
        rows.append((f"reference_inventory_{k.replace('_l_eq', '').replace('_l', '')}_m3", v, f"{v:,.0f}", "e.3-reference-inventory"))
    for k, base in (("onsite_l", "total_l"), ("generation_l", "total_l"), ("embodied_l", "total_l"),
                    ("embodied_scarcity_l_eq", "scarcity_l_eq")):
        v = w["inventory"][k] / w["inventory"][base]
        rows.append((f"worked_share_{k.replace('_l_eq', '').replace('_l', '')}", v, f"{v * 100:.0f}%", "worked-example"))
    return rows


def scenario_values(d):
    P = d["P"]
    base = reference_inventory(d)
    out = []
    for r in d["scenarios"]:
        Pn = apply_changes(P, r["changes"])
        new = reference_inventory(d, Pn, central=P)
        key = "total_l" if r["measure"] == "inventory_water_change" else "scarcity_l_eq"
        v = new[key] / base[key] - 1
        out.append((r, v, pct(v)))
    return out


def write_results(rows):
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["result", "value", "shown", "section", "in_text"])
    secs = report_sections()
    for name, v, shown, sec in rows:
        w.writerow([name, f"{v:.6g}", shown, sec, "yes" if norm(shown) in norm(secs.get(sec, "")) else "no"])
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Checks

def checks(d):
    fails, warns = [], []
    secs = {k: norm(v) for k, v in report_sections().items()}
    P = d["P"]
    for r in d["parameters"]:
        ss = sections_of(r)
        if not ss:
            fails.append(f"{r['parameter']}: no sections listed")
            continue
        for s in ss:
            if s not in secs:
                fails.append(f"{r['parameter']}: section {{#{s}}} not found in index.qmd")
        if ss[0] in secs and norm(r["shown_as"]) not in secs[ss[0]]:
            fails.append(f"{r['parameter']}: {{#{ss[0]}}} does not show {r['shown_as']!r}")
    der = derived(P)
    for k, dp in DERIVED_CHECKS.items():
        if round(der[k], dp) != round(P[k], dp):
            fails.append(f"{k}: adopted {P[k]} but the derivation gives {der[k]:.4f}")
    for r, v, shown in scenario_values(d):
        if r["shown_as"] != shown:
            fails.append(f"scenario {r['scenario']}: shown_as {r['shown_as']!r}, calculation gives {shown}")
        if r["section"] in secs and norm(r["shown_as"]) not in secs[r["section"]]:
            fails.append(f"scenario {r['scenario']}: {{#{r['section']}}} does not show {r['shown_as']!r}")
    for r in d["zones"] + d["providers"] + d["examples"]:
        for s in sections_of(r):
            if s not in secs:
                fails.append(f"{r.get('zone') or r.get('provider') or r.get('example')}: section {{#{s}}} not found")
    return fails, warns


def review(ref):
    old, new = report_sections(ref), report_sections()
    changed = sorted(s for s in set(old) | set(new) if old.get(s) != new.get(s))
    print(f"## Sections changed since {ref}\n")
    print("\n".join(f"- `{s}`" for s in changed) or "None")
    print(f"\n## Data rows that cite them\n")
    d = load()
    for name in ("parameters", "providers", "zones", "examples", "scenarios"):
        for r in d[name]:
            hit = [s for s in sections_of(r) if s in changed]
            if hit:
                print(f"- {name}: `{next(iter(r.values()))}` ({', '.join(hit)})")


def main(argv):
    mode = argv[1] if len(argv) > 1 else "write"
    if mode == "review":
        review(argv[2])
        return 0
    d = load()
    text = write_results(results(d))
    fails, warns = checks(d)
    if mode == "check":
        if (read(RESULTS) or "") != text:
            fails.append(f"{RESULTS} is stale: run python scripts/caiwc.py")
    else:
        with open(os.path.join(ROOT, RESULTS), "w", encoding="utf-8") as f:
            f.write(text)
        print(f"wrote {RESULTS}")
    for r, v, shown in scenario_values(d):
        print(f"scenario {r['scenario']:28s} {shown:>6s}")
    for w in warns:
        print(f"WARN {w}")
    for f in fails:
        print(f"FAIL {f}")
    print("checks passed" if not fails else f"{len(fails)} checks failed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
