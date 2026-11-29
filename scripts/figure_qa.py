"""Programmatic figure QA for scripts/make_figures.py output (Phase E). Read-only on the analysis CSVs.

For every SVG in <analysis_dir>/figures/:
  - interval figures: each marker's <title> value equals the CSV value it claims (recomputed here from the CSV, independently of
    make_figures.py), the marker x equals left + width * value, lo <= point <= hi, whiskers within the [0, 1] axis, n labels match;
  - outcome figure: per row, segment counts equal the CSV, sum to n, and the segments fill exactly the bar width;
  - clipping: the rendered PNG has no ink within 2 px of any image edge (text or marks cut off by the canvas);
  - renders a PNG (cairosvg from $CAIROSVG or PATH) into figures/png/ for visual inspection.
Writes figures/figure_qa.json. Exit 1 if any check fails. Visual inspection is recorded separately (docs), not by this script.
Usage: python3 -I scripts/figure_qa.py results/analysis/<dir>
"""
import csv
import json
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET

NS = {"s": "http://www.w3.org/2000/svg"}
CAIROSVG = os.environ.get("CAIROSVG", "cairosvg")
INTERVAL = {"left": 330, "width": 400}
OUTCOME = {"left": 190, "width": 520}
SHORT = {"OpenGVLab/InternVL3-14B": "InternVL3-14B", "Qwen/Qwen2-VL-7B-Instruct": "Qwen2-VL-7B", "Qwen/Qwen3-VL-4B-Instruct": "Qwen3-VL-4B",
         "llava-hf/llava-onevision-qwen2-7b-ov-hf": "LLaVA-OV-7B"}
PRIMARY = {"concepts": "term", "triples": "spo"}


def rd(adir, name):
    return list(csv.DictReader(open(os.path.join(adir, name))))


def f(x):
    return None if x in ("", None) else float(x)


def expected_dispersion(adir):
    exp = {}
    for r in rd(adir, "agreement_summary.csv"):
        if r["identity"] == PRIMARY.get(r["task"]) and r["itemset"] in ("primary", "S1") and (
                r["statistic"] == "slide_macro_dispersion_npairs6" or r["statistic"].startswith("pair_distance[")):
            lab = r["statistic"].replace("slide_macro_dispersion_npairs6", "all pairs (slide-macro, n_pairs=6)").replace("pair_distance", "")
            exp[f"{r['task']}/{r['itemset']} {lab} (n={r['n_units']})"] = (f(r["point"]), f(r["ci_low"]), f(r["ci_high"]))
    return exp


def expected_omission(adir):
    return {f'{r["task"]}/{r["itemset"]} B={SHORT[r["baseline"]]} (n={r["n_defined"]})': (f(r["macro"]), f(r["macro_ci_low"]), f(r["macro_ci_high"]))
            for r in rd(adir, "omission.csv") if r["identity"] == PRIMARY[r["task"]] and r["itemset"] in ("primary", "S1")}


def check_interval(root, exp, probs):
    lines = root.findall(".//s:line", NS)
    whiskers = [l for l in lines if l.get("stroke") == "#333"]
    circles = root.findall(".//s:circle", NS)
    seen = set()
    for c in circles:
        title = c.find("s:title", NS).text
        m = re.match(r"^(.*): (-?[\d.]+) \[(.*), (.*)\]$", title)
        label, p = m.group(1), float(m.group(2))
        seen.add(label)
        if label not in exp:
            probs.append(f"marker '{label}' has no CSV row")
            continue
        ep, lo, hi = exp[label]
        if ep is None or abs(ep - p) > 5e-4:
            probs.append(f"'{label}': figure {p} != CSV {ep}")
        if abs(float(c.get("cx")) - (INTERVAL["left"] + INTERVAL["width"] * ep)) > 0.11:
            probs.append(f"'{label}': marker x off")
        if not 0 <= ep <= 1:
            probs.append(f"'{label}': value {ep} outside [0,1] axis (clipped)")
        if lo is not None and hi is not None and not (lo - 1e-9 <= ep <= hi + 1e-9):
            probs.append(f"'{label}': point {ep} outside CI [{lo}, {hi}]")
    for w in whiskers:
        for k in ("x1", "x2"):
            if not INTERVAL["left"] - 0.1 <= float(w.get(k)) <= INTERVAL["left"] + INTERVAL["width"] + 0.1:
                probs.append("whisker outside axis")
    missing = [k for k, v in exp.items() if v[0] is not None and k not in seen]
    probs += [f"CSV row '{k}' not plotted" for k in missing]
    n_ci = sum(1 for v in exp.values() if v[1] is not None and v[2] is not None)
    if len(whiskers) != n_ci:
        probs.append(f"{len(whiskers)} whiskers drawn, {n_ci} CSV rows have CIs")
    return {"markers": len(circles), "csv_rows": len(exp), "whiskers": len(whiskers), "rows_with_ci": n_ci,
            "degenerate_ci_rows": sum(1 for v in exp.values() if v[1] is not None and v[1] == v[2])}


def check_outcomes(root, adir, probs):
    rows = [r for r in rd(adir, "outcomes_by_model_task.csv") if r["scope"] == "all_final"]
    rects = [r for r in root.findall(".//s:rect", NS) if r.find("s:title", NS) is not None]
    by_y = {}
    for r in rects:
        by_y.setdefault(r.get("y"), []).append(r)
    if len(by_y) != len(rows):
        probs.append(f"{len(by_y)} bars vs {len(rows)} CSV rows")
    for (y, segs), row in zip(sorted(by_y.items(), key=lambda kv: float(kv[0])), rows):
        n = int(row["n_records"])
        tot, wsum = 0, 0.0
        for s in segs:
            key, v, nn = re.match(r"^(\w+): (\d+)/(\d+)$", s.find("s:title", NS).text).groups()
            if int(row[key]) != int(v) or int(nn) != n:
                probs.append(f"{row['model']}/{row['task']} {key}: figure {v}/{nn} != CSV {row[key]}/{n}")
            tot += int(v)
            wsum += float(s.get("width"))
        if tot != n:
            probs.append(f"{row['model']}/{row['task']}: segments sum {tot} != n {n}")
        if abs(wsum - OUTCOME["width"]) > 0.6:
            probs.append(f"{row['model']}/{row['task']}: bar width {wsum:.1f} != {OUTCOME['width']}")
    return {"bars": len(by_y), "csv_rows": len(rows)}


EDGE_CHECK = """
import sys
from PIL import Image
im = Image.open(sys.argv[1]).convert("L"); w, h = im.size; px = im.load()
ink = lambda xs, ys: sum(1 for x in xs for y in ys if px[x, y] < 128)
print(ink(range(0, 4), range(h)), ink(range(w - 4, w), range(h)), ink(range(w), range(0, 4)), ink(range(w), range(h - 4, h)))
"""


def edge_ink(png, probs):
    r = subprocess.run([CAIROSVG.replace("cairosvg", "python"), "-I", "-c", EDGE_CHECK, png], capture_output=True, text=True)
    left, right, top, bottom = map(int, r.stdout.split())
    if left or right or top or bottom:
        probs.append(f"ink at image edge (left/right/top/bottom px: {left}/{right}/{top}/{bottom}): possible clipping")
    return {"left": left, "right": right, "top": top, "bottom": bottom}


def main(adir):
    fdir = os.path.join(adir, "figures")
    os.makedirs(os.path.join(fdir, "png"), exist_ok=True)
    report, ok = {}, True
    for name in sorted(x for x in os.listdir(fdir) if x.endswith(".svg")):
        probs = []
        root = ET.parse(os.path.join(fdir, name)).getroot()
        if name == "fig_outcomes.svg":
            det = check_outcomes(root, adir, probs)
        else:
            exp = expected_dispersion(adir) if name == "fig_dispersion.svg" else expected_omission(adir)
            det = check_interval(root, exp, probs)
        png = os.path.join(fdir, "png", name[:-4] + ".png")
        r = subprocess.run([CAIROSVG, os.path.join(fdir, name), "-o", png, "-s", "2"], capture_output=True, text=True)
        if r.returncode:
            probs.append(f"render failed: {r.stderr[-200:]}")
        else:
            det["edge_ink_px"] = edge_ink(png, probs)
        report[name] = {"ok": not probs, "problems": probs, "details": det, "png": os.path.relpath(png, adir),
                        "width_px": root.get("width"), "height_px": root.get("height")}
        ok &= not probs
    json.dump({"automated_checks_ok": ok, "visual_inspection": "recorded separately in the figure audit doc", "figures": report},
              open(os.path.join(fdir, "figure_qa.json"), "w"), indent=1)
    print(json.dumps(report, indent=1))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
