"""Statistics for the matched B4/B5 performance trials (configs/matched_perf_trials_v1.json), computed from the raw per-trial files only.
Writes results/bench/matched_perf_v1/{trials.csv, summary.json}. Means and SDs are computed twice (statistics module and an explicit
formula) and must agree; the earlier B5 trials (results/tlog/perf_report.json) and the original 541/s and 755/s sources are re-read for
the traceability table. Read-only with respect to every input.
Usage: python3 -I scripts/check_matched_perf.py
"""
import csv
import json
import math
import os
import statistics
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "results/bench/matched_perf_v1")
RAW = os.path.join(OUT, "raw")


def describe(xs):
    n = len(xs)
    m = sum(xs) / n
    sd = math.sqrt(sum((x - m) ** 2 for x in xs) / (n - 1)) if n > 1 else None
    s = sorted(xs)
    med = (s[(n - 1) // 2] + s[n // 2]) / 2
    if abs(m - statistics.mean(xs)) > 1e-9 * max(1, abs(m)) or (sd is not None and abs(sd - statistics.stdev(xs)) > 1e-9 * max(1, sd)) \
            or abs(med - statistics.median(xs)) > 1e-12:
        sys.exit("statistics mismatch between implementations")
    return {"n": n, "mean": m, "sd": sd, "median": med, "min": s[0], "max": s[-1]}


def main():
    proc = {r["trial"]: r for r in csv.DictReader(open(os.path.join(OUT, "process_trials.csv")))}
    rows = []
    for name, p in sorted(proc.items(), key=lambda kv: (kv[1]["backend"], int(kv[1]["index"]))):
        d = json.load(open(os.path.join(RAW, f"{name}.json")))
        row = {"trial": name, "backend": p["backend"], "start_utc": p["start_utc"], "end_utc": p["end_utc"], "exit_code": int(p["exit_code"]),
               "load1_at_start": float(p["load1_at_start"]), "tree_peak_rss_mb": int(p["tree_peak_rss_bytes"]) / 2**20,
               "cpu_s": float(p["cpu_user_s"]) + float(p["cpu_system_s"]), "process_wall_s": float(p["process_wall_s"])}
        if p["backend"] == "B4":
            r, v, a = d["registration"], d["verification"], d["direct_audit"]
            row.update(subjects=a["subjects"], versions=d["input"]["versions"], registration_s=r["ms"] / 1000,
                       throughput_per_s=d["input"]["versions"] / (r["ms"] / 1000), confirmation="receipt (automine)",
                       verification_s=v["ms"] / 1000, verification_ok=v["ok"] and v["complete"] and v["findings"] == 0,
                       verification_rpc_s=v["rpc_ms_sum"] / 1000, verification_rpc_calls=v["rpc_calls"],
                       audit_mismatches=sum(a[k] for k in ("count_mismatch", "head_mismatch", "parent_mismatch", "key_mismatch", "registrar_other",
                                                            "content_hash_mismatch", "py_js_hash_mismatch")),
                       gas_total=r["gas_total"], gas_per_version=r["gas_total"] / d["input"]["versions"], errors=r["errors"], retries=r["retries"],
                       batches_failed=0 if r["all_success"] else None, storage_bytes=None)
        else:
            c = d["configs"]["lowlat_batch50"]
            t = c["trials"][0]
            ver = d["verification"]["repeats"]
            row.update(subjects=ver[0]["subjects"], versions=t["n"], registration_s=t["wall_ms"] / 1000, throughput_per_s=t["throughput_per_s"],
                       confirmation="witness-cosigned checkpoint published", verification_s=statistics.median(x["process_ms"] for x in ver) / 1000,
                       verification_ok=all(x["ok"] and x["complete"] and not x["findings"] for x in ver), verification_rpc_s=None,
                       verification_rpc_calls=None, audit_mismatches=None, gas_total=None, gas_per_version=None,
                       errors=0 if t["error"] is None else 1, retries=None, batches_failed=None, storage_bytes=t["log_bytes"],
                       published_p50_ms=t["published_ms"]["median"], published_p95_ms=t["published_ms"]["p95"],
                       verify_inclusion_proofs_s=statistics.median(x["timings_ms"]["inclusion_proofs"] for x in ver) / 1000)
        rows.append(row)
    keys = list(dict.fromkeys(k for r in rows for k in r))
    with open(os.path.join(OUT, "trials.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)
    measures = ["throughput_per_s", "registration_s", "verification_s", "tree_peak_rss_mb", "cpu_s", "load1_at_start", "verification_rpc_s",
                "published_p50_ms", "storage_bytes"]
    summary = {b: {m: describe([r[m] for r in rows if r["backend"] == b]) for m in measures
                   if all(r.get(m) is not None for r in rows if r["backend"] == b)} for b in ("B4", "B5")}
    for b in ("B4", "B5"):
        rs = [r for r in rows if r["backend"] == b]
        summary[b]["all_exit_zero"] = all(r["exit_code"] == 0 for r in rs)
        summary[b]["all_verification_ok"] = all(r["verification_ok"] for r in rs)
        summary[b]["versions"] = sorted({r["versions"] for r in rs})
        summary[b]["subjects"] = sorted({r["subjects"] for r in rs})
    b4 = [r for r in rows if r["backend"] == "B4"]
    summary["B4"]["audit_mismatches_total"] = sum(r["audit_mismatches"] for r in b4)
    summary["B4"]["gas_total_values"] = sorted({r["gas_total"] for r in b4})
    summary["B4"]["errors_total"] = sum(r["errors"] for r in b4)
    summary["B4"]["retries_total"] = sum(r["retries"] for r in b4)
    summary["B4"]["verification_rpc_share_mean"] = statistics.mean(r["verification_rpc_s"] / r["verification_s"] for r in b4)
    # traceability of the earlier figures (re-read, unchanged)
    tl = json.load(open(os.path.join(ROOT, "results/tlog/perf_report.json")))["configs"]["lowlat_batch50"]["trials"]
    bench = json.load(open(os.path.join(ROOT, "results/bench/local_full_v1_1_2026-10-29.json")))
    e2e = json.load(open(os.path.join(ROOT, "results/e2e/e2e_registration_report.json")))
    hist = json.load(open(os.path.join(ROOT, "results/provenance_v2/history_registration_report.json")))
    summary["earlier_runs_unchanged"] = {
        "B5_existing_5_trials_throughput": describe([t["throughput_per_s"] for t in tl]),
        "bench_b50_541": {"per_trial": [r["throughput_per_s"] for r in bench["runs"] if r["mode"] == "batched_b50"],
                          "mean": statistics.mean(r["throughput_per_s"] for r in bench["runs"] if r["mode"] == "batched_b50"),
                          "conditions": "1,117 synthetic records, batch 50, receipt per batch, 5 trials in ONE process after sequential, k4, k16 and b10 workloads"},
        "e2e_755": {"per_s": 4468 / (e2e["wall_ms"]["register_total"] / 1000), "conditions": "4,468 real Initial records, batch 50, receipt per batch, 1 run"},
        "history_single_run": {"per_s": 9102 / (hist["wall_ms"]["register_total"] / 1000), "verifier_s": hist["wall_ms"]["verifier_full"] / 1000,
                               "conditions": "9,102 real versions, batch 50, receipt per batch, 1 run followed by negative controls"},
    }
    json.dump(summary, open(os.path.join(OUT, "summary.json"), "w"), indent=1)
    for b in ("B4", "B5"):
        s = summary[b]
        print(b, {m: (round(s[m]["mean"], 2), round(s[m]["sd"], 2), round(s[m]["median"], 2), round(s[m]["min"], 2), round(s[m]["max"], 2))
                  for m in measures if m in s})


if __name__ == "__main__":
    main()
