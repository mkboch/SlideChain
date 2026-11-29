// One throughput trial for chain/bench/throughput_reconcile.py (B4). LOCAL private Hardhat EDR (automine), fresh process per trial.
// Env: TP_PAYLOAD = synthetic | real, TP_N, TP_PRIOR = none | bench_sequence, TP_BATCH (default 50).
//   synthetic  registration_bench.js makeReg (uri file:///synthetic/..., digests of "i","m","p","c")
//   real       the first TP_N Initial registrations of results/e2e/manifest.tsv, exactly as e2e_registration.js builds them
//   bench_sequence  before the measured run, repeat in the SAME process the work registration_bench.js did before its b50 run in each
//              trial: sequential N, concurrent k4, concurrent k16, batched b10 (each on its own fresh chain, receipts awaited)
// Timed scope (identical in all conditions, as in both original scripts): from just before the first registerBatch call to the
// receipt of the last batch; deployment, record building, process start and prior work are excluded and reported separately.
// Every batch awaits waitForTransactionReceipt. Prints one JSON line.
import { network } from "hardhat";
import { performance } from "node:perf_hooks";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import os from "node:os";
import { recordHash, slideKey, syntheticRecord, sha256Hex, ZERO32 } from "../lib/canonical.js";

const tProc = performance.now();
const ROOT = join(import.meta.dirname, "..", "..");
const PAYLOAD = process.env.TP_PAYLOAD ?? "synthetic", N = +(process.env.TP_N ?? 1117), PRIOR = process.env.TP_PRIOR ?? "none";
const BATCH = +(process.env.TP_BATCH ?? 50);
const D = { inputsDigest: sha256Hex("i"), modelDigest: sha256Hex("m"), promptDigest: sha256Hex("p"), codeDigest: sha256Hex("c") };
const makeReg = (i) => { const lecture = 1 + (i % 23), slide = 1 + Math.floor(i / 23); const r = syntheticRecord(lecture, slide, 1);
  return { slideKey: slideKey("synthetic-course", lecture, slide), parentKey: ZERO32, recordHash: recordHash(r), ...D, kind: 0,
    uri: `file:///synthetic/L${lecture}_S${slide}_v1.json` }; };

const tBuild = performance.now();
let regs;
if (PAYLOAD === "synthetic") regs = Array.from({ length: N }, (_, i) => makeReg(i));
else {
  const lines = readFileSync(join(ROOT, "results", "e2e", "manifest.tsv"), "utf8").trimEnd().split(/\r?\n/);
  const h = lines[0].split("\t");
  regs = lines.slice(1, 1 + N).map((l) => Object.fromEntries(l.split("\t").map((v, i) => [h[i], v]))).map((r) => ({
    slideKey: slideKey(r.course, Number(r.lecture), Number(r.slide), r.model), parentKey: ZERO32, recordHash: r.record_hash,
    inputsDigest: r.inputsDigest, modelDigest: r.modelDigest, promptDigest: r.promptDigest, codeDigest: r.codeDigest, kind: 0, uri: `store://${r.store_path}` }));
}
const buildMs = performance.now() - tBuild;

async function fresh(n = 1) {
  const { viem } = await network.connect();
  const w = await viem.getWalletClients(); const pc = await viem.getPublicClient();
  const c = await viem.deployContract("VersionedProvenanceRegistry", [w.slice(1, 1 + n).map((x) => x.account.address)]);
  return { c, pc, regs: w.slice(1, 1 + n) };
}
// prior work of registration_bench.js (sequential, concurrent k4/k16, batched b10), synthetic, receipts awaited, no stale injection
const tPrior = performance.now();
if (PRIOR === "bench_sequence") {
  const syn = Array.from({ length: 1117 }, (_, i) => makeReg(i));
  { const ch = await fresh(1); for (const g of syn) await ch.pc.waitForTransactionReceipt({ hash: await ch.c.write.register([g], { account: ch.regs[0].account }) }); }
  for (const k of [4, 16]) { const ch = await fresh(k); let next = 0;
    await Promise.all(ch.regs.map(async (w) => { while (next < syn.length) { const g = syn[next++];
      await ch.pc.waitForTransactionReceipt({ hash: await ch.c.write.register([g], { account: w.account }) }); } })); }
  { const ch = await fresh(1); for (let i = 0; i < syn.length; i += 10)
    await ch.pc.waitForTransactionReceipt({ hash: await ch.c.write.registerBatch([syn.slice(i, i + 10)], { account: ch.regs[0].account }) }); }
}
const priorMs = performance.now() - tPrior;

const tDeploy = performance.now();
const ch = await fresh(1);
const deployMs = performance.now() - tDeploy;
const batches = [];
const mem0 = process.memoryUsage().rss;
const t0 = performance.now();
for (let i = 0; i < regs.length; i += BATCH) {
  const items = regs.slice(i, i + BATCH); const s = performance.now();
  const hash = await ch.c.write.registerBatch([items], { account: ch.regs[0].account });
  const s1 = performance.now();
  const rc = await ch.pc.waitForTransactionReceipt({ hash });
  const s2 = performance.now();
  batches.push({ hash, n: items.length, ms: s2 - s, send_ms: s1 - s, receipt_ms: s2 - s1, gas: Number(rc.gasUsed), ok: rc.status === "success" });
}
const wall = performance.now() - t0;
for (const b of batches) b.calldata_bytes = ((await ch.pc.getTransaction({ hash: b.hash })).input.length - 2) / 2;   // outside the timed scope
const q = (xs, p) => { const s = [...xs].sort((a, b) => a - b); return s[Math.min(s.length - 1, Math.floor(p * (s.length - 1)))]; };
const ms = batches.map((b) => b.ms);
const regWall = ms.reduce((a, b) => a + b, 0);
console.log("TRIAL_JSON " + JSON.stringify({ payload: PAYLOAD, n: N, prior: PRIOR, batch: BATCH,
  throughput_wall_per_s: N / (wall / 1000), throughput_batch_sum_per_s: N / (regWall / 1000), wall_ms: wall, batch_sum_ms: regWall,
  batch_p50_ms: q(ms, 0.5), batch_p95_ms: q(ms, 0.95), send_p50_ms: q(batches.map((b) => b.send_ms), 0.5), receipt_p50_ms: q(batches.map((b) => b.receipt_ms), 0.5),
  gas_per_item: batches.reduce((a, b) => a + b.gas, 0) / N, calldata_bytes_per_item: batches.reduce((a, b) => a + b.calldata_bytes, 0) / N,
  all_ok: batches.every((b) => b.ok), deploy_ms: deployMs, build_ms: buildMs, prior_ms: priorMs, process_to_start_ms: t0 - tProc,
  rss_mb_before: mem0 / 2 ** 20, rss_mb_after: process.memoryUsage().rss / 2 ** 20, loadavg: os.loadavg() }));
