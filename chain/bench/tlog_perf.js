// B5 cost and latency on the REAL history leaves (LOCAL ONLY). The same 9,102 Registrations as chain/bench/history_registration.js
// (results/provenance_v2/histories/manifest.tsv), as canonical tlog leaves, appended to a fresh Tessera log per trial with a litewitness
// cosigner (fail-closed: a checkpoint is published only once the witness has cosigned it). Measures, per configuration:
//   sequenced_ms   Add -> index assigned (durably sequenced; NOT yet published)
//   published_ms   Add -> a witnessed checkpoint covering the entry is published  (the analogue of a mined, receipted transaction)
//   throughput     entries / wall time to publication of the last entry
// then an independent full verification (signatures, cosignature, entries->root, 9,102 inclusion proofs, consistency with an earlier
// checkpoint, version chains, content hashes from the store, inventory) and the log's on-disk size.
// Configurations: lowlat (checkpoint interval 100 ms, batch age 50 ms) and tessera_defaults (10 s, 250 ms).
// Identities: as tlog_matrix.js (operator = signer = this process; witness = separate process/key, same person/host: NOT independent).
// Writes results/tlog/perf_report.json. Run: node bench/tlog_perf.js
// Optional (defaults unchanged): TLOG_CONFIGS=name[,name] runs only those configurations; TLOG_OUT=path writes the report there instead.
import { execFileSync, spawn } from "node:child_process";
import { mkdtempSync, mkdirSync, writeFileSync, readFileSync, rmSync, cpSync } from "node:fs";
import { join } from "node:path";
import os, { tmpdir } from "node:os";
import { setTimeout as sleep } from "node:timers/promises";
import { canonicalize, slideKey, versionKeyOf, ZERO32 } from "../lib/canonical.js";

const ROOT = join(import.meta.dirname, "..", "..");
const BIN = join(ROOT, "tlog", "bin");
const WORK = join(ROOT, "results", "tlog", "runs", "perf_" + new Date().toISOString().replace(/[:.]/g, "-") + "_" + process.pid);
mkdirSync(WORK, { recursive: true });
const TRIALS = +(process.env.TLOG_TRIALS ?? 5);
const run = (cmd, args, opts = {}) => execFileSync(cmd, args, { encoding: "utf8", stdio: ["ignore", "pipe", "pipe"], maxBuffer: 1 << 26, ...opts });
const sctlog = (...a) => run(join(BIN, "sctlog"), a);
const q = (xs, p) => { const s = [...xs].sort((a, b) => a - b); return s.length ? s[Math.min(s.length - 1, Math.floor(p * (s.length - 1)))] : null; };
const summ = (xs) => ({ n: xs.length, median: q(xs, 0.5), min: Math.min(...xs), max: Math.max(...xs), p95: q(xs, 0.95) });
const du = (p) => Number(run("du", ["-sb", p]).split("\t")[0]);

// ---- leaves: identical Registrations to the registry run
const KIND = { Initial: 0, Revision: 1, Correction: 2 };
const lines = readFileSync(join(ROOT, "results/provenance_v2/histories/manifest.tsv"), "utf8").trimEnd().split(/\r?\n/);
const hdr = lines[0].split("\t");
const rows = lines.slice(1).map((l) => Object.fromEntries(l.split("\t").map((v, i) => [hdr[i], v])));
const COURSE = JSON.parse(readFileSync(join(ROOT, rows[0].store_path), "utf8")).course;
const last = new Map(), inv = {};
const leaves = rows.map((r) => {
  const S = slideKey(COURSE, Number(r.lecture), Number(r.slide), r.model);
  const g = { slideKey: S, parentKey: last.get(S) ?? ZERO32, recordHash: r.record_hash, inputsDigest: r.inputsDigest, modelDigest: r.modelDigest,
    promptDigest: r.promptDigest, codeDigest: r.codeDigest, kind: KIND[r.kind], uri: `store://${r.store_path}` };
  const k = versionKeyOf(g); last.set(S, k); inv[S] = Number(r.version);
  return canonicalize({ ...g, versionKey: k, schema: "slidechain-tlog-leaf-v1" });
});
const ALL = join(WORK, "leaves_all.jsonl"), V1 = join(WORK, "leaves_v1_1117.jsonl"), INV = join(WORK, "inventory.json");
writeFileSync(ALL, leaves.join("\n") + "\n");
writeFileSync(V1, leaves.slice(0, 1117).join("\n") + "\n");
writeFileSync(INV, JSON.stringify(inv));
const leafBytes = leaves.map((l) => Buffer.byteLength(l));

// ---- witness (separate process and key; same operator)
const W = join(WORK, "witness"); mkdirSync(W, { recursive: true });
run("ssh-keygen", ["-q", "-t", "ed25519", "-N", "", "-C", "slidechain-witness-hypothetical", "-f", join(W, "witness_key")]);
const sockDir = mkdtempSync(join(tmpdir(), "scw-")), sock = join(sockDir, "a.sock");
const agentPid = Number(/SSH_AGENT_PID=(\d+)/.exec(run("ssh-agent", ["-a", sock]))[1]);
run("ssh-add", ["-q", join(W, "witness_key")], { env: { ...process.env, SSH_AUTH_SOCK: sock } });
const fp = run("ssh-keygen", ["-lf", join(W, "witness_key.pub"), "-E", "sha256"]).split(" ")[1];
const PORT = 18380 + Math.floor(Math.random() * 1000);
const wit = spawn(join(BIN, "litewitness"), ["-db", join(W, "litewitness.db"), "-name", "slidechain.local/witness-hypothetical", "-key", fp,
  "-ssh-agent", sock, "-listen", `127.0.0.1:${PORT}`], { stdio: ["ignore", "pipe", "pipe"] });
let witLog = ""; wit.stderr.on("data", (d) => { witLog += d; }); wit.stdout.on("data", (d) => { witLog += d; });
let WVKEY = null;
for (let i = 0; i < 100 && !WVKEY; i++) { await sleep(100); WVKEY = /vkey=(\S+)/.exec(witLog)?.[1] ?? null; }
const cleanup = () => { try { wit.kill(); } catch {} try { process.kill(agentPid); } catch {} try { rmSync(sockDir, { recursive: true, force: true }); } catch {} };
process.on("exit", cleanup);
const policy = join(W, "policy.txt");
writeFileSync(policy, `witness W1 ${WVKEY} http://127.0.0.1:${PORT}\nquorum W1\n`);
const wctl = (...a) => run(join(BIN, "witnessctl"), [a[0], "-db", join(W, "litewitness.db"), ...a.slice(1)]);

let nLog = 0;
function trial(cfg, leavesFile, extra = []) {
  const dir = join(WORK, `${cfg.name}_${++nLog}`), logdir = join(dir, "log"); mkdirSync(dir, { recursive: true });
  const origin = `slidechain.local/tlog-perf/${cfg.name}/${nLog}`;
  sctlog("keygen", "-origin", origin, "-priv", join(dir, "log.key"), "-pub", join(dir, "log.vkey"));
  const vkey = readFileSync(join(dir, "log.vkey"), "utf8").trim();
  wctl("add-log", "-origin", origin); wctl("add-key", "-origin", origin, "-key", vkey);
  const t0 = process.hrtime.bigint();
  sctlog("append", "-log", logdir, "-priv", join(dir, "log.key"), "-policy", policy, "-leaves", leavesFile, "-mode", cfg.mode, "-batch", String(cfg.batch),
    "-cp-interval", cfg.cp, "-batch-age", cfg.age, "-cpdir", join(dir, "cps"), "-out", join(dir, "append.json"), "-timeout", "60m", ...extra);
  const procMs = Number(process.hrtime.bigint() - t0) / 1e6;
  const r = JSON.parse(readFileSync(join(dir, "append.json"), "utf8"));
  return { dir, logdir, vkey, r, procMs };
}

const configs = {
  lowlat_batch50: { name: "lowlat_batch50", mode: "batch", batch: 50, cp: "100ms", age: "50ms", leaves: ALL, trials: TRIALS },
  lowlat_each_1117: { name: "lowlat_each_1117", mode: "each", batch: 1, cp: "100ms", age: "50ms", leaves: V1, trials: 3 },
  defaults_all: { name: "defaults_all", mode: "batch", batch: leaves.length, cp: "10s", age: "250ms", leaves: ALL, trials: 3 },
};
const report = { kind: "LOCAL transparency log (Tessera POSIX + litewitness), real history leaves", generated_utc: new Date().toISOString(),
  host: { cpu: os.cpus()[0].model, logical_cpus: os.cpus().length, loadavg_start: os.loadavg() },
  leaves: { n: leaves.length, bytes_total: leafBytes.reduce((a, b) => a + b, 0), bytes_mean: leafBytes.reduce((a, b) => a + b, 0) / leaves.length, max: Math.max(...leafBytes) },
  identities: { operator_and_signer: "this process", witness: "litewitness, separate process and key, same person and host: NOT independent" },
  configs: {}, verification: {}, notes: [] };
let keep = null;
const ONLY = process.env.TLOG_CONFIGS ? process.env.TLOG_CONFIGS.split(",") : null;
for (const [name, cfg] of Object.entries(configs).filter(([n]) => !ONLY || ONLY.includes(n))) {
  const trials = [];
  for (let t = 1; t <= cfg.trials; t++) {
    const x = trial(cfg, cfg.leaves);
    const n = x.r.n;
    trials.push({ trial: t, n, wall_ms: x.r.wall_ms, process_ms: x.procMs, throughput_per_s: n / (x.r.wall_ms / 1000),
      sequenced_ms: summ(x.r.sequenced_ms), published_ms: summ(x.r.published_ms), log_bytes: du(x.logdir), error: x.r.error ?? null });
    if (name === "lowlat_batch50" && t === 1) keep = x;
    console.log(name, t, `${(n / (x.r.wall_ms / 1000)).toFixed(1)}/s`, `published p50 ${q(x.r.published_ms, 0.5).toFixed(1)} ms`);
  }
  report.configs[name] = { mode: cfg.mode, batch: cfg.batch, checkpoint_interval: cfg.cp, batch_max_age: cfg.age, n_leaves: trials[0].n, trials,
    throughput_median: q(trials.map((t) => t.throughput_per_s), 0.5), throughput_range: [Math.min(...trials.map((t) => t.throughput_per_s)), Math.max(...trials.map((t) => t.throughput_per_s))],
    published_p50_median_ms: q(trials.map((t) => t.published_ms.median), 0.5) };
}
// ---- independent full verification of one 9,102-leaf log (3 repeats), K1 prior = the checkpoint saved mid-run, witness pinned
{
  const cps = run("ls", [join(keep.dir, "cps")]).trim().split("\n");
  const prior = join(keep.dir, "cps", cps[Math.floor(cps.length / 2)]);
  const reps = [];
  for (let i = 0; i < 3; i++) {
    const out = join(keep.dir, `verify_${i}.json`); const t0 = process.hrtime.bigint();
    sctlog("verify", "-log", keep.logdir, "-log-vkey", keep.vkey, "-witness-vkey", WVKEY, "-prior", prior, "-store", ROOT, "-inventory", INV, "-out", out);
    const v = JSON.parse(readFileSync(out, "utf8"));
    reps.push({ process_ms: Number(process.hrtime.bigint() - t0) / 1e6, ok: v.ok, complete: v.complete, size: v.size, subjects: v.subjects,
      inclusion_proofs_verified: v.inclusion_proofs_verified, consistency: v.consistency_vs_prior, timings_ms: v.timings_ms, findings: v.findings });
  }
  report.verification = { prior_checkpoint: cps[Math.floor(cps.length / 2)], repeats: reps, process_ms_median: q(reps.map((r) => r.process_ms), 0.5) };
  report.storage = { log_dir_bytes: du(keep.logdir), checkpoints_published: cps.length,
    per_entry_bytes: du(keep.logdir) / leaves.length, note: "tiles + entry bundles + checkpoint on local disk; off-chain record store excluded (same for every backend)" };
}
report.loadavg_end = os.loadavg();
report.notes = ["published_ms is the analogue of a confirmed transaction (entry covered by a signed, witness-cosigned checkpoint); sequenced_ms is NOT publication.",
  "Latency is set by the configured checkpoint interval and batch age; the low-latency setting (100 ms) is chosen to be comparable with automine, the defaults (10 s) show a production-like setting.",
  "Witness on the same host: the witness round trip is a loopback HTTP call; an independent remote witness adds network latency.",
  "No fees: operator cost is compute, storage and witness coordination; contrast with gas in the registry reports."];
mkdirSync(join(ROOT, "results", "tlog"), { recursive: true });
writeFileSync(process.env.TLOG_OUT ?? join(ROOT, "results", "tlog", "perf_report.json"), JSON.stringify(report, null, 1));
console.log(JSON.stringify({ configs: Object.fromEntries(Object.entries(report.configs).map(([k, v]) => [k, { throughput_median: v.throughput_median, range: v.throughput_range, published_p50_median_ms: v.published_p50_median_ms }])),
  verification: report.verification.process_ms_median, ok: report.verification.repeats.map((r) => [r.ok, r.complete, r.findings.length]), storage: report.storage }, null, 1));
cleanup();
