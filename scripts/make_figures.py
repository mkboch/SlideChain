"""Figures drawn directly from analysis CSVs (no plotting library is installed in the environments on axis1; plain SVG).

Writes <analysis>/figures/*.svg and <analysis>/figures/traceability.csv linking every figure to this script, the input CSVs and
their SHA-256, and the analysis run_provenance.json. Usage: python3 -I scripts/make_figures.py results/analysis/<name>
"""
import csv
import hashlib
import json
import os
import sys

SHORT = {"OpenGVLab/InternVL3-14B": "InternVL3-14B", "Qwen/Qwen2-VL-7B-Instruct": "Qwen2-VL-7B",
         "Qwen/Qwen3-VL-4B-Instruct": "Qwen3-VL-4B", "llava-hf/llava-onevision-qwen2-7b-ov-hf": "LLaVA-OV-7B"}
OUTCOMES = [("ok_nonempty", "valid, non-empty", "#2a7ab9"), ("ok_empty", "valid, empty", "#8cc3e8"),
            ("truncated", "truncated", "#d9822b"), ("invalid_json", "invalid JSON", "#c23b3b"),
            ("schema_invalid", "schema-invalid", "#8e44ad"), ("empty_answer", "empty answer", "#7f7f7f"),
            ("harness_error", "harness error", "#000000")]


def sha256(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def svg(w, h, body, title):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" font-family="Helvetica,Arial,sans-serif" '
            f'font-size="12"><title>{title}</title><rect width="{w}" height="{h}" fill="white"/>{body}</svg>\n')


def text(x, y, s, anchor="start", size=12, weight="normal"):
    s = str(s).replace("&", "&amp;").replace("<", "&lt;")
    return f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}" font-size="{size}" font-weight="{weight}">{s}</text>'


def outcome_figure(rows):
    rows = [r for r in rows if r["scope"] == "all_final"]
    labels = [f'{SHORT.get(r["model"], r["model"])} · {r["task"]} (n={int(r["n_records"])})' for r in rows]
    left, width, bar, gap, top = max(190, 7 * max(map(len, labels), default=0) + 24), 520, 20, 8, 40  # ~7 px/char at 12 px
    h = top + len(rows) * (bar + gap) + 70
    body = [text(10, 22, "Outcome layers per model and task (denominator = records)", weight="bold")]
    for i, r in enumerate(rows):
        y = top + i * (bar + gap)
        n = int(r["n_records"])
        body.append(text(left - 8, y + 14, labels[i], "end"))
        x = left
        for key, _, col in OUTCOMES:
            v = int(r[key])
            if v:
                wpx = width * v / n
                body.append(f'<rect x="{x:.1f}" y="{y}" width="{wpx:.1f}" height="{bar}" fill="{col}"><title>{key}: {v}/{n}</title></rect>')
                x += wpx
    ly = top + len(rows) * (bar + gap) + 20
    for j, (_, label, col) in enumerate(OUTCOMES):
        lx = left + (j % 4) * 140
        yy = ly + (j // 4) * 18
        body += [f'<rect x="{lx}" y="{yy - 10}" width="12" height="12" fill="{col}"/>', text(lx + 16, yy, label)]
    return svg(left + width + 20, h, "".join(body), "Outcome layers")


def interval_figure(items, title, xlabel):
    """items: list of (label, point, lo, hi). Dots with lecture-cluster CI whiskers on [0, 1]."""
    left, width, row, top = 330, 400, 22, 40
    h = top + len(items) * row + 50
    sx = lambda v: left + width * float(v)  # noqa: E731
    body = [text(10, 22, title, weight="bold")]
    for t in (0, 0.25, 0.5, 0.75, 1.0):
        body += [f'<line x1="{sx(t)}" y1="{top - 8}" x2="{sx(t)}" y2="{top + len(items) * row}" stroke="#ddd"/>',
                 text(sx(t), top + len(items) * row + 16, t, "middle")]
    body.append(text(left + width / 2, top + len(items) * row + 34, xlabel, "middle"))
    for i, (label, p, lo, hi) in enumerate(items):
        y = top + i * row + 6
        body.append(text(left - 8, y + 4, label, "end"))
        if lo not in ("", None) and hi not in ("", None):
            body.append(f'<line x1="{sx(lo):.1f}" y1="{y}" x2="{sx(hi):.1f}" y2="{y}" stroke="#333" stroke-width="1.5"/>')
        if p not in ("", None):
            body.append(f'<circle cx="{sx(p):.1f}" cy="{y}" r="4" fill="#2a7ab9"><title>{label}: {float(p):.3f} [{lo}, {hi}]</title></circle>')
    return svg(left + width + 30, h, "".join(body), title)


def main(adir):
    fdir = os.path.join(adir, "figures")
    os.makedirs(fdir, exist_ok=True)
    rd = lambda n: list(csv.DictReader(open(os.path.join(adir, n))))  # noqa: E731
    trace = []

    def emit(name, content, inputs, desc):
        p = os.path.join(fdir, name)
        open(p, "w").write(content)
        for i in inputs:
            trace.append({"figure": f"figures/{name}", "description": desc, "script": "scripts/make_figures.py",
                          "script_sha256": sha256(os.path.abspath(__file__)), "input_csv": i, "input_sha256": sha256(os.path.join(adir, i)),
                          "figure_sha256": sha256(p)})

    emit("fig_outcomes.svg", outcome_figure(rd("outcomes_by_model_task.csv")), ["outcomes_by_model_task.csv"],
         "parser-v2.1 outcome layers per model x task (all final records)")
    summ = rd("agreement_summary.csv")
    primary = {"concepts": "term", "triples": "spo"}
    items = []
    for task in ("concepts", "triples"):
        for iset in ("primary", "S1"):
            for r in summ:
                if r["task"] == task and r["identity"] == primary[task] and r["itemset"] == iset and (
                        r["statistic"] == "slide_macro_dispersion_npairs6" or r["statistic"].startswith("pair_distance[")):
                    lab = r["statistic"].replace("slide_macro_dispersion_npairs6", "all pairs (slide-macro, n_pairs=6)").replace("pair_distance", "")
                    items.append((f"{task}/{iset} {lab} (n={r['n_units']})", r["point"], r["ci_low"], r["ci_high"]))
    emit("fig_dispersion.svg", interval_figure(items, "Exact-match pairwise Jaccard distance (lecture-cluster 95% CI)",
                                               "Jaccard distance (0 = identical sets)"),
         ["agreement_summary.csv"], "spec §6 dispersion, primary identity, primary and S1 item sets")
    om = rd("omission.csv")
    items = [(f'{r["task"]}/{r["itemset"]} B={SHORT[r["baseline"]]} (n={r["n_defined"]})', r["macro"], r["macro_ci_low"], r["macro_ci_high"])
             for r in om if r["identity"] == primary[r["task"]] and r["itemset"] in ("primary", "S1")]
    emit("fig_union_relative_omission.svg", interval_figure(items, "Union-relative lexical omission, macro (not recall; union is not ground truth)",
                                                            "share of union items absent from model B"),
         ["omission.csv"], "spec §7, InternVL baseline primary, others supplementary")
    prov = json.load(open(os.path.join(adir, "run_provenance.json")))
    with open(os.path.join(fdir, "traceability.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(trace[0]) + ["analysis_inventory_sha256", "analysis_runs"])
        w.writeheader()
        for t in trace:
            w.writerow({**t, "analysis_inventory_sha256": prov["inventory_sha256"], "analysis_runs": ";".join(prov["runs"])})
    print(f"{len(set(t['figure'] for t in trace))} figures -> {fdir}")


if __name__ == "__main__":
    main(sys.argv[1])
