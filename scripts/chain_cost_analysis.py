"""Gas summary and cost-sensitivity tables (docs/04 §10, docs/11 S7). Arithmetic on explicit assumptions only.

Inputs: a local benchmark JSON (chain/bench/registration_bench.js). Outputs in <out>/:
  gas_measured_local.csv      measured gas per registration on the LOCAL private Hardhat EDR chain (revised contract v1.1)
  cost_scenarios_l1.csv       HYPOTHETICAL L1 fee scenarios: gas x gas price x ETH/USD (not executed on any public network)
  legacy_reconciliation.csv   legacy contract's reported 231,430 gas at 30/5/1 gwei; kept separate from the revised contract
  run_provenance.json
Gas prices and ETH/USD values are scenario parameters, not dated market quotes. L2 costs are not projected numerically: an L2 fee is
the L2 execution fee plus an L1 data-availability fee whose value depends on the rollup and on blob prices at the time; we report the
calldata size that drives it instead. Usage: python3 -I scripts/chain_cost_analysis.py <bench.json> <out_dir>
"""
import csv
import hashlib
import json
import os
import sys
import time

GWEI = (0.1, 0.5, 1, 5, 10, 30)
ETH_USD = (2000, 3000, 4000)
N_CORPUS = 1117
LEGACY_GAS = 231430          # legacy manuscript value (unverified until the Windows artifacts arrive, docs/08)
LEGACY_REPORTED_USD = 780    # legacy manuscript total for the corpus


def usd(gas, gwei, eth_usd):
    return gas * gwei * 1e-9 * eth_usd


def main(bench, out):
    os.makedirs(out, exist_ok=True)
    b = json.load(open(bench))
    gas = {}
    with open(os.path.join(out, "gas_measured_local.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["mode", "trials", "n_per_trial", "gas_per_registration_mean", "gas_per_registration_sd_within_trial_mean", "gas_min_mean", "gas_max",
                    "evidence_class"])
        for mode in dict.fromkeys(r["mode"] for r in b["runs"] if r["mode"] != "version_chain_audit"):
            rs = [r for r in b["runs"] if r["mode"] == mode]
            g = [r.get("gas") or r.get("gas_per_item") for r in rs]
            mean = sum(x["mean"] for x in g) / len(g)
            gas[mode] = mean
            w.writerow([mode, len(rs), rs[0]["n"], round(mean, 1), round(sum(x["sd"] for x in g) / len(g), 1),
                        round(sum(x["p50"] for x in g) / len(g), 1), max(x["max"] for x in g), "LOCAL-MEASURED (private Hardhat EDR)"])
    with open(os.path.join(out, "cost_scenarios_l1.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["contract", "mode", "gas_per_registration", "gas_price_gwei", "eth_usd", "eth_per_registration", "usd_per_registration",
                    f"usd_per_{N_CORPUS}_registrations", "evidence_class"])
        for mode in ("sequential", "batched_b10", "batched_b50"):
            for gw in GWEI:
                for e in ETH_USD:
                    g = gas[mode]
                    w.writerow(["revised v1.1", mode, round(g, 1), gw, e, f"{g * gw * 1e-9:.8f}", f"{usd(g, gw, e):.4f}",
                                f"{usd(g, gw, e) * N_CORPUS:.2f}", "PROJECTION (hypothetical gas price and exchange rate)"])
    with open(os.path.join(out, "legacy_reconciliation.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["contract", "gas_per_registration", "gas_price_gwei", "eth_usd", "eth_per_registration", "usd_per_registration",
                    f"eth_per_{N_CORPUS}", f"usd_per_{N_CORPUS}", "note"])
        for gw in (30, 5, 1):
            for e in ETH_USD:
                w.writerow(["legacy (as reported, unverified)", LEGACY_GAS, gw, e, f"{LEGACY_GAS * gw * 1e-9:.8f}", f"{usd(LEGACY_GAS, gw, e):.4f}",
                            f"{LEGACY_GAS * gw * 1e-9 * N_CORPUS:.6f}", f"{usd(LEGACY_GAS, gw, e) * N_CORPUS:.2f}", ""])
        for e in ETH_USD:
            implied = LEGACY_REPORTED_USD / (LEGACY_GAS * N_CORPUS * 1e-9 * e)
            w.writerow(["legacy (as reported, unverified)", LEGACY_GAS, round(implied, 4), e, "", "", "", LEGACY_REPORTED_USD,
                        f"gas price implied by the reported ${LEGACY_REPORTED_USD} total at ETH/USD {e}"])
    prov = {"script": "scripts/chain_cost_analysis.py",
            "script_sha256": hashlib.sha256(open(__file__, "rb").read()).hexdigest(),
            "bench": os.path.relpath(bench), "bench_sha256": hashlib.sha256(open(bench, "rb").read()).hexdigest(),
            "bench_kind": b["kind"], "gwei_scenarios": GWEI, "eth_usd_scenarios": ETH_USD, "n_corpus": N_CORPUS,
            "legacy_gas": LEGACY_GAS, "legacy_reported_usd": LEGACY_REPORTED_USD,
            "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    json.dump(prov, open(os.path.join(out, "run_provenance.json"), "w"), indent=1)
    print(json.dumps({k: round(v, 1) for k, v in gas.items()}))


if __name__ == "__main__":
    main(*sys.argv[1:3])
