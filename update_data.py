#!/usr/bin/env python3
"""
Update data for the interactive version of Table 1 of
Alvaredo, Chancel, Piketty, Saez & Zucman (2018),
"The Elephant Curve of Global Inequality and Growth", AEA P&P 108.
https://gabriel-zucman.eu/files/ACPSZ2018.pdf

Downloads pretax national income distribution series (equal-split adults,
992j concept — the same concept as the paper) from WID.world and writes:

  data.json  — machine-readable data
  data.js    — same payload as `window.WID_DATA = {...}` so index.html
               works when opened directly from disk (file://)

Usage:  python3 update_data.py            (no dependencies, stdlib only)

The API endpoint + key are the ones used publicly by wid.world itself and
by the official `wid` R package (CRAN).
"""

import json
import time
import urllib.request
import urllib.parse
from datetime import date, datetime, timezone
from pathlib import Path

API_BASE = "https://rfap9nitz6.execute-api.eu-west-1.amazonaws.com/prod/"
API_KEY = "rYFByOB0ioaPATwHtllMI71zLOZSK0Ic5veQonJP"  # public key of the wid.world site / wid R package

# Areas — same columns as Table 1 in the paper.
# QP = North America (USA + Canada) = "US-Canada" in the paper.
# -PPP variants: regional aggregates using purchasing-power-parity exchange
# rates, which is what the paper uses.
AREAS = {
    "CN":     "China",
    "QE-PPP": "Europe",
    "IN":     "India",
    "RU":     "Russia",
    "QP-PPP": "US-Canada",
    "WO-PPP": "World",
}

# Income groups — same rows as Table 1.
GROUPS = [
    ("p0p100",     "Full population"),
    ("p0p50",      "Bottom 50%"),
    ("p50p90",     "Middle 40%"),
    ("p90p100",    "Top 10%"),
    ("p99p100",    "Incl. Top 1%"),
    ("p99.9p100",  "Incl. Top 0.1%"),
    ("p99.99p100", "Incl. Top 0.01%"),
    ("p99.999p100","Incl. Top 0.001%"),
]

# Extra indicators (beyond the paper): Gini, top10/bottom50 shares etc.
# gptinc = Gini of pretax income; shares come from sptinc.
SHARE_GROUPS = ["p0p50", "p50p90", "p90p100", "p99p100", "p99.9p100"]

# Elephant-curve percentile groups for the World (as in Figure 2 of the paper:
# 99 percentiles + the top percentile split into finer and finer groups).
def elephant_groups():
    gs = [f"p{i}p{i+1}" for i in range(99)]                       # p0p1 .. p98p99
    gs += [f"p99.{i}p99.{i+1}" for i in range(9)]                 # p99.0p99.1 .. p99.8p99.9
    gs[-9] = "p99p99.1"                                           # fix p99.0 -> p99
    gs += [f"p99.9{i}p99.9{i+1}" for i in range(9)]               # p99.90 .. p99.98p99.99
    gs[-9] = "p99.9p99.91"
    gs += [f"p99.99{i}p99.99{i+1}" for i in range(9)]             # p99.990 ..
    gs[-9] = "p99.99p99.991"
    gs += ["p99.999p100"]
    return gs


def api_get(path, params):
    url = API_BASE + path + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"x-api-key": API_KEY})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                payload = json.loads(r.read().decode("utf-8"))
            # Large results are returned via a pre-signed download URL
            if isinstance(payload, dict) and payload.get("status") == "payload_too_large":
                with urllib.request.urlopen(payload["download_url"], timeout=300) as r:
                    payload = json.loads(r.read().decode("utf-8"))
            return payload
        except Exception as e:
            if attempt == 3:
                raise
            time.sleep(2 * (attempt + 1))
            print(f"  retry ({e}) ...")


def fetch_variables(area, variables):
    """Fetch a list of WID variable codes for one area -> {var: {year: value}}"""
    out, meta = {}, {}
    CHUNK = 25
    for i in range(0, len(variables), CHUNK):
        chunk = variables[i:i + CHUNK]
        payload = api_get("countries-variables", {
            "countries": area, "variables": ",".join(chunk), "years": "all"})
        if not isinstance(payload, dict):
            continue
        for var, entries in payload.items():
            for entry in entries:
                for _area, content in entry.items():
                    vals = {int(p["y"]): p["v"] for p in content.get("values", [])
                            if p.get("v") is not None}
                    out[var] = dict(sorted(vals.items()))
                    m = content.get("meta") or {}
                    meta[var] = {k: m.get(k) for k in
                                 ("unit", "extrapolation", "imputation", "data_quality")}
    return out, meta


def main():
    here = Path(__file__).resolve().parent
    data = {
        "meta": {
            "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "source": "WID.world (World Inequality Database)",
            "paper": "Alvaredo, Chancel, Piketty, Saez, Zucman (2018), AEA P&P 108:103-108",
            "concept": ("Pretax national income per adult, equal-split couples "
                        "(WID code ptinc, 992j). Values in constant prices; regional "
                        "aggregates (-PPP) in PPP euros; countries converted to PPP "
                        "euros with WID xlceup (PPP LCU per EUR, reference year)."),
        },
        "groups": [{"code": c, "label": l} for c, l in GROUPS],
        "areas": {},
        "elephant": {},
        "catalog": [],
    }

    # Catalog of all WID areas (for the "add a country" picker in index.html).
    # -MER variants (market exchange rates) are dropped to keep the list tidy;
    # the paper and this page use PPP throughout.
    print("Fetching area catalog ...")
    clist = api_get("countries-list", {})
    if isinstance(clist, list) and len(clist) == 1 and isinstance(clist[0], list):
        clist = clist[0]
    seen = set()
    for c in clist:
        code, name = c.get("a2"), c.get("s")
        if not code or not name or code.endswith("-MER") or code in seen:
            continue
        seen.add(code)
        data["catalog"].append({"c": code, "n": name})
    data["catalog"].sort(key=lambda x: x["n"])
    print(f"  {len(data['catalog'])} areas")

    for area, name in AREAS.items():
        print(f"Fetching {name} ({area}) ...")
        variables = []
        variables += [f"aptinc_{g}_992_j" for g, _ in GROUPS]         # average income
        variables += [f"sptinc_{g}_992_j" for g in SHARE_GROUPS]      # income shares
        variables += ["gptinc_p0p100_992_j"]                          # Gini
        if "-" not in area:  # real countries: PPP conversion rate to EUR
            variables += ["xlceup_p0p100_999_i"]
        series, meta = fetch_variables(area, variables)

        # PPP factor: constant-price series are expressed in the prices of the
        # reference (latest) year, so a single PPP rate (latest year) converts
        # the whole series to PPP euros.
        ppp = 1.0
        ppp_series = series.pop("xlceup_p0p100_999_i", None)
        if ppp_series:
            ppp = ppp_series[max(ppp_series)]

        a = {"name": name, "pppEur": ppp,
             "avg": {}, "share": {}, "gini": {}, "meta": {}}
        for g, _ in GROUPS:
            a["avg"][g] = series.get(f"aptinc_{g}_992_j", {})
        for g in SHARE_GROUPS:
            a["share"][g] = series.get(f"sptinc_{g}_992_j", {})
        a["gini"] = series.get("gptinc_p0p100_992_j", {})
        a["meta"] = {v: m for v, m in meta.items()
                     if v.startswith(("aptinc_p0p100", "gptinc"))}
        data["areas"][area] = a
        yrs = sorted(a["avg"]["p0p100"])
        if yrs:
            print(f"  avg income: {yrs[0]}–{yrs[-1]}  ({len(yrs)} years)")

    print("Fetching World elephant-curve percentiles (127 groups) ...")
    egroups = elephant_groups()
    evars = [f"aptinc_{g}_992_j" for g in egroups]
    eseries, _ = fetch_variables("WO-PPP", evars)
    data["elephant"] = {
        "area": "WO-PPP",
        "groups": egroups,
        "avg": {g: eseries.get(f"aptinc_{g}_992_j", {}) for g in egroups},
    }
    got = sum(1 for g in egroups if data["elephant"]["avg"][g])
    print(f"  got data for {got}/{len(egroups)} percentile groups")

    (here / "data.json").write_text(json.dumps(data), encoding="utf-8")
    (here / "data.js").write_text("window.WID_DATA = " + json.dumps(data) + ";",
                                  encoding="utf-8")
    print(f"Wrote data.json and data.js ({(here/'data.json').stat().st_size/1e6:.1f} MB)")


if __name__ == "__main__":
    main()
