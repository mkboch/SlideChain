// Wall-clock registration benchmark on a LOCAL private Hardhat EDR chain (automine). Synthetic records.
// Run: BENCH_N=1117 BENCH_TRIALS=5 BENCH_OUT=../results/bench/local_<id>.json npx hardhat run bench/registration_bench.js
// Timing basis: performance.now() (monotonic) for every latency; Date ISO for wall-clock labels; block.timestamp is
// recorded separately and NEVER used to compute throughput. Results describe this local simulator only.
import { network } from "hardhat";
import { performance } from "node:perf_hooks";
import { cpus, loadavg, hostname } from "node:os";
import { writeFileSync, mkdirSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { recordHash, slideKey, versionKeyOf, syntheticRecord, sha256Hex, ZERO32 } from "../lib/canonical.js";

const N = +(process.env.BENCH_N ?? 50);
const TRIALS = +(process.env.BENCH_TRIALS ?? 2);
const CONC = (process.env.BENCH_CONCURRENCY ?? "4,16").split(",").map(Number);
const BATCH = (process.env.BENCH_BATCH ?? "10,50").split(",").map(Number);
const STALE_FRACTION = +(process.env.BENCH_STALE_FRACTION ?? 0.05); // injected stale-parent submissions to exercise retries
const SEED = +(process.env.BENCH_SEED ?? 20261028);
let _s = SEED >>> 0; // mulberry32: deterministic fault-injection schedule
const rand = () => { _s = (_s + 0x6d2b79f5) >>> 0; let t = _s; t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
const OUT = process.env.BENCH_OUT ?? join(import.meta.dirname, "..", "..", "results", "bench", "local_smoke.json");
const D = { inputsDigest: sha256Hex("i"), modelDigest: sha256Hex("m"), promptDigest: sha256Hex("p"), codeDigest: sha256Hex("c") };

const q = (xs, p) => { const s = [...xs].sort((a, b) => a - b); return s.length ? s[Math.min(s.length - 1, Math.floor(p * (s.length - 1)))] : null; };
const summary = (xs) => xs.length ? { n: xs.length, mean: xs.reduce((a, b) => a + b, 0) / xs.length, p50: q(xs, 0.5), p95: q(xs, 0.95),
  max: Math.max(...xs), sd: Math.sqrt(xs.reduce((a, b) => a + (b - xs.reduce((c, d) => c + d, 0) / xs.length) ** 2, 0) / Math.max(1, xs.length - 1)) } : null;

async function freshChain(nRegistrars) {
  const conn = await network.connect();
  const { viem } = conn;
  const wallets = await viem.getWalletClients();
  const regs = wallets.slice(1, 1 + nRegistrars);
  const pc = await viem.getPublicClient();
  const c = await viem.deployContract("VersionedProvenanceRegistry", [regs.map((w) => w.account.address)]);
  return { c, pc, regs, conn };
}

function makeReg(lecture, slide, version, parent) {
  const r = syntheticRecord(lecture, slide, version);
  return { slideKey: slideKey("synthetic-course", lecture, slide), parentKey: parent, recordHash: recordHash(r), ...D, kind: version === 1 ? 0 : 1,
    uri: `file:///synthetic/L${lecture}_S${slide}_v${version}.json` };
}

// Submit with retry policy: on StaleParent, if the chain head already equals our key -> success (earlier attempt landed);
// otherwise refetch head and resubmit with the new parent (max 3 attempts). Every attempt is logged.
async function submit(ch, account, reg, injectStale) {
  const attempts = [];
  let r = injectStale ? { ...reg, parentKey: sha256Hex("bogus-parent") } : reg;
  for (let i = 0; i < 3; i++) {
    const t0 = performance.now();
    try {
      const hash = await ch.c.write.register([r], { account });
      const t1 = performance.now();
      const rc = await ch.pc.waitForTransactionReceipt({ hash });
      const t2 = performance.now();
      const blk = await ch.pc.getBlock({ blockNumber: rc.blockNumber });
      attempts.push({ ok: true, submit_ms: t1 - t0, confirm_ms: t2 - t1, total_ms: t2 - t0, gas: Number(rc.gasUsed),
        block: Number(rc.blockNumber), block_timestamp: Number(blk.timestamp) });
      return attempts;
    } catch (e) {
      attempts.push({ ok: false, error: String(e.shortMessage ?? e.message).slice(0, 120), total_ms: performance.now() - t0 });
      const head = await ch.c.read.head([reg.slideKey]);
      if (head === versionKeyOf(reg)) return attempts; // already registered
      r = { ...reg, parentKey: head };
    }
  }
  return attempts;
}

async function runSequential(trial) {
  const ch = await freshChain(1);
  const lat = [], gas = []; let retries = 0, failures = 0;
  const t0 = performance.now(); const wall0 = new Date().toISOString();
  for (let i = 0; i < N; i++) {
    const a = await submit(ch, ch.regs[0].account, makeReg(1 + (i % 23), 1 + Math.floor(i / 23), 1, ZERO32), rand() < STALE_FRACTION);
    retries += a.length - 1; const last = a.at(-1);
    if (last.ok) { lat.push(a.reduce((s, x) => s + x.total_ms, 0)); gas.push(last.gas); } else failures++;
  }
  const wall = performance.now() - t0;
  return { mode: "sequential", trial, wall_start: wall0, n: N, wall_ms: wall, throughput_per_s: (N - failures) / (wall / 1000),
    latency_ms: summary(lat), gas: summary(gas), retries, failures };
}

async function runConcurrent(trial, k) {
  const ch = await freshChain(k);
  const lat = [], gas = []; let retries = 0, failures = 0, next = 0;
  const t0 = performance.now(); const wall0 = new Date().toISOString();
  await Promise.all(ch.regs.map(async (w) => {
    while (next < N) {
      const i = next++;
      const a = await submit(ch, w.account, makeReg(1 + (i % 23), 1 + Math.floor(i / 23), 1, ZERO32), rand() < STALE_FRACTION);
      retries += a.length - 1; const last = a.at(-1);
      if (last.ok) { lat.push(a.reduce((s, x) => s + x.total_ms, 0)); gas.push(last.gas); } else failures++;
    }
  }));
  const wall = performance.now() - t0;
  return { mode: `concurrent_k${k}`, trial, wall_start: wall0, n: N, wall_ms: wall, throughput_per_s: (N - failures) / (wall / 1000),
    latency_ms: summary(lat), gas: summary(gas), retries, failures };
}

async function runBatched(trial, b) {
  const ch = await freshChain(1);
  const lat = [], gas = []; let failures = 0;
  const t0 = performance.now(); const wall0 = new Date().toISOString();
  for (let i = 0; i < N; i += b) {
    const items = Array.from({ length: Math.min(b, N - i) }, (_, j) => makeReg(1 + ((i + j) % 23), 1 + Math.floor((i + j) / 23), 1, ZERO32));
    const s = performance.now();
    try {
      const hash = await ch.c.write.registerBatch([items], { account: ch.regs[0].account });
      const rc = await ch.pc.waitForTransactionReceipt({ hash });
      lat.push(performance.now() - s); gas.push(Number(rc.gasUsed) / items.length);
    } catch { failures += items.length; }
  }
  const wall = performance.now() - t0;
  return { mode: `batched_b${b}`, trial, wall_start: wall0, n: N, wall_ms: wall, throughput_per_s: (N - failures) / (wall / 1000),
    batch_latency_ms: summary(lat), gas_per_item: summary(gas), failures };
}

async function runVersionChainAudit(trial, versionsPerSlide = 5, slides = 50) {
  const ch = await freshChain(1);
  const heads = {};
  for (let v = 1; v <= versionsPerSlide; v++) {
    for (let s = 1; s <= slides; s++) {
      const reg = makeReg(1, s, v, heads[s] ?? ZERO32);
      await ch.pc.waitForTransactionReceipt({ hash: await ch.c.write.register([reg], { account: ch.regs[0].account }) });
      heads[s] = versionKeyOf(reg);
    }
  }
  // Audit: for each slide, walk history, recompute every version key and parent link from off-chain records.
  const t0 = performance.now(); let checked = 0, broken = 0;
  for (let s = 1; s <= slides; s++) {
    const S = slideKey("synthetic-course", 1, s);
    const n = Number(await ch.c.read.versionCount([S]));
    let parent = ZERO32;
    for (let i = 0; i < n; i++) {
      const k = await ch.c.read.versionAt([S, BigInt(i)]);
      const v = await ch.c.read.getVersion([k]);
      const expect = makeReg(1, s, i + 1, parent);
      if (v.parentKey !== parent || v.recordHash !== expect.recordHash || versionKeyOf(expect) !== k) broken++;
      parent = k; checked++;
    }
  }
  return { mode: "version_chain_audit", trial, slides, versions_per_slide: versionsPerSlide, versions_checked: checked, broken_links: broken,
    audit_wall_ms: performance.now() - t0, per_version_ms: (performance.now() - t0) / checked };
}

const pkg = JSON.parse(readFileSync(join(import.meta.dirname, "..", "package.json"), "utf8"));
const results = { kind: "LOCAL_PRIVATE_HARDHAT_EDR_AUTOMINE", caveat: "Not representative of public L1/L2 confirmation, finality, fees or contention.",
  started: new Date().toISOString(), host: hostname(), cpu: cpus()[0].model, n_cpus: cpus().length, loadavg_start: loadavg(),
  node: process.version, deps: pkg.dependencies, params: { N, TRIALS, CONC, BATCH, STALE_FRACTION, SEED }, runs: [] };
for (let t = 1; t <= TRIALS; t++) {
  results.runs.push(await runSequential(t));
  for (const k of CONC) results.runs.push(await runConcurrent(t, k));
  for (const b of BATCH) results.runs.push(await runBatched(t, b));
  results.runs.push(await runVersionChainAudit(t));
}
results.loadavg_end = loadavg(); results.finished = new Date().toISOString();
mkdirSync(dirname(OUT), { recursive: true });
writeFileSync(OUT, JSON.stringify(results, null, 1));
for (const r of results.runs) console.log(r.mode.padEnd(22), `trial ${r.trial}`, r.throughput_per_s ? `${r.throughput_per_s.toFixed(1)}/s` : "",
  r.latency_ms ? `p50 ${r.latency_ms.p50.toFixed(1)}ms p95 ${r.latency_ms.p95.toFixed(1)}ms` : "", r.retries !== undefined ? `retries ${r.retries} fail ${r.failures}` : "",
  r.broken_links !== undefined ? `audit ${r.versions_checked} versions, broken ${r.broken_links}, ${r.per_version_ms.toFixed(2)} ms/version` : "");
