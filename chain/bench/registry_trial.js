// One matched-performance trial of the versioned registry (LOCAL private Hardhat EDR, in-process). Run once per FRESH process by
// scripts/run_matched_perf_trials.py, which also samples the process tree's CPU and memory. Same 9,102 Registrations, same order and
// batch size (50) as chain/bench/history_registration.js; no negative controls (those are reported there).
// Per trial: deploy; register version by version in batches of 50, each batch waited to its receipt (automine: one block per
// transaction; a receipt is the confirmation point on this chain); direct audit (heads, parent links, version keys, registrars, kinds,
// content hashes); verifier-2.2.0 full mode with trustedRegistrars and pinned identity; time inside RPC calls is accumulated by a
// proxy around the public client (sum of awaited call durations).
// Writes the JSON report to $TRIAL_OUT. Run: TRIAL_OUT=... npx hardhat run bench/registry_trial.js
import { network } from "hardhat";
import { performance } from "node:perf_hooks";
import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { keccak256 } from "viem";
import { recordHash, slideKey, versionKeyOf, sha256Hex, canonicalize, ZERO32 } from "../lib/canonical.js";
import { verifyRegistry, VERIFIER_VERSION } from "../lib/verifier.js";

const ROOT = join(import.meta.dirname, "..", "..");
const OUTF = process.env.TRIAL_OUT;
if (!OUTF) throw new Error("TRIAL_OUT not set");
const BATCH = 50;
const KIND = { Initial: 0, Revision: 1, Correction: 2 };
const startUtc = new Date().toISOString();
const mem = () => { const m = process.memoryUsage(); return { rss: m.rss, heapUsed: m.heapUsed, external: m.external }; };
const mem0 = mem();

const tLoad = performance.now();
const manifest = readFileSync(join(ROOT, "results/provenance_v2/histories/manifest.tsv"), "utf8");
const lines = manifest.trimEnd().split(/\r?\n/);
const hdr = lines[0].split("\t");
const rows = lines.slice(1).map((l) => Object.fromEntries(l.split("\t").map((v, i) => [hdr[i], v])));
const COURSE = JSON.parse(readFileSync(join(ROOT, rows[0].store_path), "utf8")).course;
const regs = [], store = new Map(), bytesOf = new Map(), lastKey = new Map(), inventory = new Map(), bySubject = new Map();
let pyJs = 0;
for (const r of rows) {
  const bytes = readFileSync(join(ROOT, r.store_path), "utf8");
  const rec = JSON.parse(bytes);
  if (canonicalize(rec) !== bytes || recordHash(rec) !== r.record_hash) pyJs++;
  const S = slideKey(COURSE, Number(r.lecture), Number(r.slide), r.model);
  const g = { slideKey: S, parentKey: lastKey.get(S) ?? ZERO32, recordHash: r.record_hash, inputsDigest: r.inputsDigest, modelDigest: r.modelDigest,
    promptDigest: r.promptDigest, codeDigest: r.codeDigest, kind: KIND[r.kind], uri: `store://${r.store_path}` };
  const k = versionKeyOf(g);
  regs.push({ g, k, version: Number(r.version) });
  store.set(k, rec); bytesOf.set(k, bytes); lastKey.set(S, k); inventory.set(S, Number(r.version));
  (bySubject.get(S) ?? bySubject.set(S, []).get(S)).push(k);
}
const receipts = [...lastKey.values()].map((k) => ({ versionKey: k, recordHash: recordHash(store.get(k)) }));
const loadMs = performance.now() - tLoad;
const memLoaded = mem();

// ---- deploy + register (receipt awaited per batch)
const conn = await network.connect();
const [, registrar] = await conn.viem.getWalletClients();
const pc = await conn.viem.getPublicClient();
const tDeploy = performance.now();
const c = await conn.viem.deployContract("VersionedProvenanceRegistry", [[registrar.account.address]]);
const deployMs = performance.now() - tDeploy;
const ev0 = (await pc.getContractEvents({ address: c.address, abi: c.abi, eventName: "OwnerTransferred", fromBlock: 0n }))[0];
const deployRc = await pc.getTransactionReceipt({ hash: ev0.transactionHash });
const batches = [];
let errors = 0, retries = 0;
const regStartUtc = new Date().toISOString();
const tReg = performance.now();
for (const v of [1, 2, 3]) {
  const lvl = regs.filter((x) => x.version === v).map((x) => x.g);
  for (let i = 0; i < lvl.length; i += BATCH) {
    const b = lvl.slice(i, i + BATCH), s = performance.now();
    let rc = null;
    for (let attempt = 0; attempt < 3 && !rc; attempt++) {          // a retry is recorded, never hidden
      try { rc = await pc.waitForTransactionReceipt({ hash: await c.write.registerBatch([b], { account: registrar.account }) }); }
      catch (e) { errors++; if (attempt < 2) retries++; else throw e; }
    }
    batches.push({ v, n: b.length, gas: Number(rc.gasUsed), ms: performance.now() - s, ok: rc.status === "success", block: Number(rc.blockNumber) });
  }
}
const registerMs = performance.now() - tReg;
const regEndUtc = new Date().toISOString();
const memRegistered = mem();

// ---- direct audit (separate code path from the verifier)
const tAud = performance.now();
const evs = await pc.getContractEvents({ address: c.address, abi: c.abi, eventName: "VersionRegistered", fromBlock: 0n });
const uriOf = new Map(evs.map((e) => [e.args.versionKey, e.args.uri]));
const audit = { subjects: bySubject.size, versions_expected: regs.length, total_versions: Number(await c.read.totalVersions()), events: evs.length,
  count_mismatch: 0, head_mismatch: 0, parent_mismatch: 0, key_mismatch: 0, registrar_other: 0, content_hash_mismatch: 0, kind_counts: {}, py_js_hash_mismatch: pyJs };
let storageSum = 0;
for (const [S, keys] of bySubject) {
  const n = Number(await c.read.versionCount([S])); storageSum += n;
  if (n !== keys.length) audit.count_mismatch++;
  if ((await c.read.head([S])) !== keys.at(-1)) audit.head_mismatch++;
  let parent = ZERO32;
  for (let i = 0; i < n; i++) {
    const k = await c.read.versionAt([S, BigInt(i)]);
    if (k !== keys[i]) audit.key_mismatch++;
    const v = await c.read.getVersion([k]);
    if (v.parentKey !== parent) audit.parent_mismatch++;
    if (v.registrar.toLowerCase() !== registrar.account.address.toLowerCase()) audit.registrar_other++;
    const kn = ["Initial", "Revision", "Correction", "Retraction", "Migrated"][v.kind];
    audit.kind_counts[kn] = (audit.kind_counts[kn] ?? 0) + 1;
    const uri = uriOf.get(k);
    const bytes = uri?.startsWith("store://") ? readFileSync(join(ROOT, uri.slice(8))) : null;
    if (!bytes || sha256Hex(bytes) !== v.recordHash || recordHash(store.get(k)) !== v.recordHash) audit.content_hash_mismatch++;
    parent = k;
  }
}
audit.storage_sum = storageSum;
audit.ms = performance.now() - tAud;

// ---- verifier-2.2.0, full mode; RPC time accumulated by a proxy
const code = await pc.getCode({ address: c.address });
const pinned = { chainId: await pc.getChainId(), codeHash: keccak256(code), deployTxHash: ev0.transactionHash, deployBlockHash: ev0.blockHash, fromBlock: ev0.blockNumber };
const rpc = { calls: 0, ms: 0, by_method: {} };
const timed = new Proxy(pc, { get(t, p) {
  const v = t[p];
  if (typeof v !== "function") return v;
  return async (...a) => { const s = performance.now(); try { return await v.apply(t, a); } finally {
    const d = performance.now() - s; rpc.calls++; rpc.ms += d; const m = (rpc.by_method[p] ??= { calls: 0, ms: 0 }); m.calls++; m.ms += d; } };
} });
const verStartUtc = new Date().toISOString();
const tVer = performance.now();
const ver = await verifyRegistry({ publicClient: timed, address: c.address, abi: c.abi, pinned, store, receipts, expectedSubjects: inventory,
  strictInventory: true, logChunk: 25n, trustedRegistrars: [registrar.account.address] });
const verifyMs = performance.now() - tVer;
const memEnd = mem();

const gas = batches.map((b) => b.gas);
const sum = (xs) => xs.reduce((a, b) => a + b, 0);
const out = {
  backend: "B4 versioned EVM registry (VersionedProvenanceRegistry v1.1) on LOCAL Hardhat EDR (in-process, automine)",
  verifier: VERIFIER_VERSION, pid: process.pid, node: process.version, start_utc: startUtc, end_utc: new Date().toISOString(),
  input: { manifest_sha256: sha256Hex(Buffer.from(manifest)), subjects: bySubject.size, versions: regs.length,
    by_version: Object.fromEntries([1, 2, 3].map((v) => [v, regs.filter((x) => x.version === v).length])) },
  confirmation: "registerBatch transaction mined and its receipt returned with status success (automine: one block per transaction, no reorg possible on this single-node chain)",
  registration: { start_utc: regStartUtc, end_utc: regEndUtc, ms: registerMs, throughput_versions_per_s: regs.length / (registerMs / 1000),
    batch_size: BATCH, batches: batches.length, all_success: batches.every((b) => b.ok), errors, retries,
    gas_total: sum(gas), deploy_gas: Number(deployRc.gasUsed), deploy_ms: deployMs,
    gas_per_version_by_version: Object.fromEntries([1, 2, 3].map((v) => { const bs = batches.filter((b) => b.v === v); return [v, sum(bs.map((b) => b.gas)) / sum(bs.map((b) => b.n))]; })),
    batch_ms: batches.map((b) => +b.ms.toFixed(3)), blocks: [batches[0].block, batches.at(-1).block] },
  direct_audit: audit,
  verification: { start_utc: verStartUtc, ms: verifyMs, ok: ver.ok, complete: ver.complete, findings: ver.findings.length, versionsChecked: ver.versionsChecked,
    receiptsChecked: ver.receiptsChecked, eventsObserved: ver.eventsObserved, rpc_calls: rpc.calls, rpc_ms_sum: rpc.ms, rpc_by_method: rpc.by_method,
    note: "rpc_ms_sum is the summed duration of awaited public-client calls (in-process EDR, JSON-RPC encoding/decoding included); the rest is verifier computation and scheduling" },
  load_ms: loadMs,
  memory_bytes: { start: mem0, loaded: memLoaded, registered: memRegistered, end: memEnd },
};
writeFileSync(OUTF, JSON.stringify(out, null, 1));
console.log(JSON.stringify({ throughput: out.registration.throughput_versions_per_s, verify_ms: verifyMs, ok: ver.ok, complete: ver.complete, audit_bad:
  audit.count_mismatch + audit.head_mismatch + audit.parent_mismatch + audit.key_mismatch + audit.registrar_other + audit.content_hash_mismatch }));
