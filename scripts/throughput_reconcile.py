"""B4: reconcile the two LOCAL registration throughputs without discarding either.

  e2e (results/e2e/e2e_registration_report.json):        4,468 real Initial registrations, b = 50, 5.92 s  => ~755 records/s (1 run)
  bench (results/bench/local_full_v1_1_2026-10-29.json):  1,117 synthetic registrations,   b = 50, mean 541 records/s (5 trials)
Both await waitForTransactionReceipt for every batch; both time from the first registerBatch to the last receipt (deployment excluded).
Paired benchmark: each trial is a fresh process running chain/bench/throughput_trial.js; conditions are interleaved round-robin
(trial 1 of every condition, then trial 2, ...) so slow drift of the host affects all conditions alike.

  C1 synthetic, N 1117, no prior work           (bench payload and N, fresh process)
  C2 synthetic, N 4468, no prior work           (e2e N)
  C3 real,      N 1117, no prior work           (e2e payload, bench N)
  C4 real,      N 4468, no prior work           (= e2e)
  C5 synthetic, N 1117, bench_sequence prior    (= the original bench: b50 ran after sequential, k4, k16 and b10 runs in one process)

Reports medians and ranges; both original measurements are kept verbatim. Usage: python3 -I scripts/throughput_reconcile.py [--trials 5]
"""
import argparse
import json
import os
import statistics
import subprocess
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
OUT = os.path.join(ROOT, "results/bench/throughput_reconcile_v1.json")
CONDS = {"C1_synthetic_1117": ("synthetic", 1117, "none"), "C2_synthetic_4468": ("synthetic", 4468, "none"),
         "C3_real_1117": ("real", 1117, "none"), "C4_real_4468": ("real", 4468, "none"),
         "C5_synthetic_1117_after_bench_sequence": ("synthetic", 1117, "bench_sequence")}


def trial(payload, n, prior):
    env = dict(os.environ, TP_PAYLOAD=payload, TP_N=str(n), TP_PRIOR=prior, HARDHAT_DISABLE_TELEMETRY_PROMPT="true",
               PATH=os.environ.get("PATH", ""))
    t0 = time.monotonic()
    p = subprocess.run(["npx", "hardhat", "run", "bench/throughput_trial.js"], cwd=os.path.join(ROOT, "chain"), env=env, capture_output=True, text=True)
    line = next((l for l in p.stdout.splitlines() if l.startswith("TRIAL_JSON ")), None)
    if p.returncode or not line:
        raise SystemExit(f"trial failed rc={p.returncode}: {p.stderr[-800:]}")
    r = json.loads(line[len("TRIAL_JSON "):])
    r["process_total_s"] = time.monotonic() - t0
    return r


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--trials", type=int, default=5)
    a = ap.parse_args()
    e2e = json.load(open(os.path.join(ROOT, "results/e2e/e2e_registration_report.json")))
    bench = json.load(open(os.path.join(ROOT, "results/bench/local_full_v1_1_2026-10-29.json")))
    b50 = [r for r in bench["runs"] if r["mode"] == "batched_b50"]
    runs = {k: [] for k in CONDS}
    started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    for t in range(a.trials):
        for k, (payload, n, prior) in CONDS.items():
            r = trial(payload, n, prior)
            r["trial"] = t + 1
            runs[k].append(r)
            print(k, t + 1, round(r["throughput_wall_per_s"], 1), "rec/s", "batch p50", round(r["batch_p50_ms"], 1), flush=True)
    summ = {}
    for k, rs in runs.items():
        x = [r["throughput_wall_per_s"] for r in rs]
        summ[k] = {"median_per_s": statistics.median(x), "min": min(x), "max": max(x), "n_trials": len(x),
                   "batch_p50_ms_median": statistics.median(r["batch_p50_ms"] for r in rs),
                   "gas_per_item": statistics.median(r["gas_per_item"] for r in rs),
                   "calldata_bytes_per_item": statistics.median(r["calldata_bytes_per_item"] for r in rs),
                   "prior_ms_median": statistics.median(r["prior_ms"] for r in rs), "rss_mb_after_median": statistics.median(r["rss_mb_after"] for r in rs)}
    rep = {"kind": "LOCAL_PRIVATE_HARDHAT_EDR_AUTOMINE paired throughput benchmark", "started_utc": started,
           "finished_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "design": __doc__,
           "originals_kept": {
               "e2e": {"file": "results/e2e/e2e_registration_report.json", "n": e2e["source"]["subjects"], "register_total_ms": e2e["wall_ms"]["register_total"],
                       "per_s": e2e["source"]["subjects"] / (e2e["wall_ms"]["register_total"] / 1000), "batch_p50_ms": e2e["wall_ms"]["batch_p50"],
                       "loadavg_start": e2e["host"]["loadavg_start"], "generated_utc": e2e["generated_utc"]},
               "bench_b50": {"file": "results/bench/local_full_v1_1_2026-10-29.json", "n": bench["params"]["N"],
                             "per_s_trials": [r["throughput_per_s"] for r in b50], "per_s_mean": statistics.mean(r["throughput_per_s"] for r in b50),
                             "batch_p50_ms_trials": [r["batch_latency_ms"]["p50"] for r in b50], "loadavg_start": bench["loadavg_start"],
                             "trial_order_within_process": "sequential, concurrent_k4, concurrent_k16, batched_b10, batched_b50, version_chain_audit (x5 trials, one process)"}},
           "summary": summ, "runs": runs}
    json.dump(rep, open(OUT, "w"), indent=1)
    print(json.dumps(summ, indent=1))


if __name__ == "__main__":
    main()
