// G3 operating/verification cost of the non-chain baselines on the same synthetic workload as the registry benchmark
// (N records, one version each). LOCAL only; wall clock via performance.now(). B4 numbers come from registration_bench.js and
// drift_registration.js. Run: BASE_N=1117 BASE_TRIALS=3 node bench/baseline_costs.js  (writes ../results/baselines/costs_local.json)
import { performance } from "node:perf_hooks";
import { execFileSync } from "node:child_process";
import { writeFileSync, rmSync } from "node:fs";
import { join } from "node:path";
import { cpus, hostname } from "node:os";
import { unsignedManifest, makeSignedLog, makeSignedGit } from "../baselines/backends.js";
import { canonicalize, syntheticRecord } from "../lib/canonical.js";

const N = +(process.env.BASE_N ?? 100), TRIALS = +(process.env.BASE_TRIALS ?? 1);
const OUT = join(import.meta.dirname, "..", "..", "results", "baselines", "costs_local.json");
const records = Array.from({ length: N }, (_, i) => syntheticRecord(1 + (i % 23), 1 + Math.floor(i / 23), 1));
const recordBytes = records.reduce((s, r) => s + Buffer.byteLength(canonicalize(r)), 0);
const time = (fn) => { const t = performance.now(); const r = fn(); return [performance.now() - t, r]; };
const runs = [];

for (let t = 1; t <= TRIALS; t++) {
  const [pm, st1] = time(() => unsignedManifest.publish(records));
  const [vm] = time(() => { for (const r of records) unsignedManifest.verify(st1, `${r.lecture}:${r.slide}`, {}); });
  runs.push({ backend: "B1_unsigned_hash_manifest", trial: t, publish_ms: pm, verify_all_ms: vm,
    metadata_bytes: Buffer.byteLength(JSON.stringify(st1.manifest)) });

  const L = makeSignedLog();
  const [pl, st2] = time(() => L.publish(records));
  const [vl] = time(() => L.verify(st2, `${records[0].lecture}:${records[0].slide}`, { publisherKey: L.publicKey }));  // walks every entry
  runs.push({ backend: "B2_signed_hash_chained_log", trial: t, publish_ms: pl, verify_all_ms: vl,
    metadata_bytes: Buffer.byteLength(JSON.stringify(st2.entries)) });

  const G = makeSignedGit();
  try {
    const [pg, st3] = time(() => G.publish(records));
    const [vg] = time(() => G.verify(st3, `${records[0].lecture}:${records[0].slide}`, {}));  // verify-commit on every commit + fsck
    const kb = +execFileSync("du", ["-sk", join(st3.repo, ".git")], { encoding: "utf8" }).split("\t")[0];
    runs.push({ backend: "B3_ssh_signed_git", trial: t, publish_ms: pg, verify_all_ms: vg, metadata_bytes: kb * 1024, metadata_note: "du -sk of .git (includes record blobs)" });
  } finally { rmSync(G.dir, { recursive: true, force: true }); }
}
const agg = {};
for (const r of runs) (agg[r.backend] ??= []).push(r);
const summary = Object.fromEntries(Object.entries(agg).map(([b, rs]) => [b, {
  trials: rs.length, publish_ms_mean: rs.reduce((s, r) => s + r.publish_ms, 0) / rs.length,
  verify_all_ms_mean: rs.reduce((s, r) => s + r.verify_all_ms, 0) / rs.length, metadata_bytes: rs[0].metadata_bytes }]));
const doc = { kind: "LOCAL_WALL_CLOCK", host: hostname(), cpu: cpus()[0].model, node: process.version, n_records: N, record_bytes_total: recordBytes,
  git: execFileSync("git", ["--version"], { encoding: "utf8" }).trim(), generated_utc: new Date().toISOString(), summary, runs,
  note: "Synthetic records. Excludes key management, hosting and checkpoint distribution costs; B4 measured separately (bench/)." };
writeFileSync(OUT, JSON.stringify(doc, null, 1));
console.log(JSON.stringify(summary, null, 1));
