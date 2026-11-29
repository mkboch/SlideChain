// End-to-end registration (Task 5, LOCAL private Hardhat EDR only). Registers EVERY record built by scripts/e2e_provenance.py from the
// frozen primary run (4 models x 1,117 slides = 4,468 subjects, one Initial version each) on VersionedProvenanceRegistry v1.1, then:
//   py/js    each stored record's JS canonical hash equals the Python hash in the manifest; its embedded commitments equal the manifest's
//   identity slideKey recomputed from (course, lecture, slide, model) of the manifest AND of the record body
//   counts   totalVersions == subjects; versionCount == 1 and head == off-chain versionKey for every subject
//   retrieval for every subject: head -> event URI -> off-chain bytes -> SHA-256 == on-chain recordHash
//   verifier verifier-2.1.0 full mode, explicit inventory (every subject, count 1, strict), store, receipts, chunked logs
//   controls verifier on real data with one tampered record and with one subject's events withheld (must fail / be incomplete)
// Gas and wall clock per batch. Writes results/e2e/e2e_registration_report.json (content-free). Records never leave the server.
// Run: npx hardhat run bench/e2e_registration.js
import { network } from "hardhat";
import { performance } from "node:perf_hooks";
import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import os from "node:os";
import { recordHash, slideKey, versionKeyOf, sha256Hex, canonicalize, ZERO32 } from "../lib/canonical.js";
import { verifyRegistry, VERIFIER_VERSION } from "../lib/verifier.js";

const ROOT = join(import.meta.dirname, "..", "..");
const BATCH = 50;
const lines = readFileSync(join(ROOT, "results", "e2e", "manifest.tsv"), "utf8").trimEnd().split(/\r?\n/);
const head = lines[0].split("\t");
const rows = lines.slice(1).map((l) => Object.fromEntries(l.split("\t").map((v, i) => [head[i], v])));
const KIND = { Initial: 0 };

const { viem } = await network.connect();
const [, registrar] = await viem.getWalletClients();
const pc = await viem.getPublicClient();
const tDeploy = performance.now();
const c = await viem.deployContract("VersionedProvenanceRegistry", [[registrar.account.address]]);
const deployMs = performance.now() - tDeploy;
const ev0 = (await pc.getContractEvents({ address: c.address, abi: c.abi, eventName: "OwnerTransferred", fromBlock: 0n }))[0];

const counts = { pyJsHashMismatch: 0, commitmentMismatch: 0, identityMismatch: 0 };
const regs = [], store = new Map(), receipts = [], inventory = new Map(), subjectOf = [];
const tBuild = performance.now();
for (const r of rows) {
  const bytes = readFileSync(join(ROOT, r.store_path), "utf8");
  const rec = JSON.parse(bytes);
  if (canonicalize(rec) !== bytes || recordHash(rec) !== r.record_hash || sha256Hex(Buffer.from(bytes, "utf8")) !== r.record_hash) counts.pyJsHashMismatch++;
  for (const f of ["inputsDigest", "modelDigest", "promptDigest", "codeDigest"]) if (rec.commitments[f] !== r[f]) counts.commitmentMismatch++;
  const S = slideKey(r.course, Number(r.lecture), Number(r.slide), r.model);
  if (slideKey(rec.course, rec.lecture, rec.slide, rec.stream) !== S) counts.identityMismatch++;
  const g = { slideKey: S, parentKey: ZERO32, recordHash: r.record_hash, inputsDigest: r.inputsDigest, modelDigest: r.modelDigest,
    promptDigest: r.promptDigest, codeDigest: r.codeDigest, kind: KIND[r.kind], uri: `store://${r.store_path}` };
  const k = versionKeyOf(g);
  regs.push(g); store.set(k, rec); receipts.push({ versionKey: k, recordHash: r.record_hash }); inventory.set(S, 1); subjectOf.push([S, k]);
}
const buildMs = performance.now() - tBuild;

// register in batches of BATCH (registerBatch: all-or-nothing per batch)
const batches = [];
const tReg = performance.now();
for (let i = 0; i < regs.length; i += BATCH) {
  const items = regs.slice(i, i + BATCH);
  const t0 = performance.now();
  const hash = await c.write.registerBatch([items], { account: registrar.account });
  const rc = await pc.waitForTransactionReceipt({ hash });
  batches.push({ n: items.length, gasUsed: Number(rc.gasUsed), ms: performance.now() - t0, status: rc.status, block: Number(rc.blockNumber) });
}
const registerMs = performance.now() - tReg;

// counts, heads, histories
const total = Number(await c.read.totalVersions());
let headOk = 0, headBad = 0, countBad = 0;
for (const [S, k] of subjectOf) {
  if (Number(await c.read.versionCount([S])) !== 1) countBad++;
  (await c.read.head([S])) === k ? headOk++ : headBad++;
}

// off-chain retrieval through the on-chain pointer (event URI) and hash comparison against the chain
const tRet = performance.now();
const evs = await pc.getContractEvents({ address: c.address, abi: c.abi, eventName: "VersionRegistered", fromBlock: 0n });
const uriOf = new Map(evs.map((e) => [e.args.versionKey, e.args.uri]));
let retOk = 0, retBad = 0;
for (const [S] of subjectOf) {
  const k = await c.read.head([S]);
  const v = await c.read.getVersion([k]);
  const uri = uriOf.get(k);
  const bytes = uri?.startsWith("store://") ? readFileSync(join(ROOT, uri.slice("store://".length))) : null;
  bytes && sha256Hex(bytes) === v.recordHash ? retOk++ : retBad++;
}
const retrievalMs = performance.now() - tRet;

// independent verifier: full history, explicit inventory, chunked log queries
const pinned = { chainId: await pc.getChainId(), deployTxHash: ev0.transactionHash, deployBlockHash: ev0.blockHash, fromBlock: ev0.blockNumber };
const tVer = performance.now();
const ver = await verifyRegistry({ publicClient: pc, address: c.address, abi: c.abi, pinned, store, receipts, expectedSubjects: inventory,
  strictInventory: true, logChunk: 25n });
const verifyMs = performance.now() - tVer;

// negative controls on the real registry
const tampered = new Map(store);
const [k0] = [...tampered.keys()];
tampered.set(k0, { ...tampered.get(k0), semantic_correctness: "tampered" });
const ctlTamper = await verifyRegistry({ publicClient: pc, address: c.address, abi: c.abi, pinned, store: tampered, expectedSubjects: inventory });
const hideS = subjectOf[subjectOf.length - 1][0];
const hiding = new Proxy(pc, { get(t, p) {
  if (p === "getContractEvents") return async (a) => (await t.getContractEvents(a)).filter((e) => e.args.slideKey !== hideS);
  const v = t[p]; return typeof v === "function" ? v.bind(t) : v; } });
const ctlHide = await verifyRegistry({ publicClient: hiding, address: c.address, abi: c.abi, pinned, store });

const gas = batches.map((b) => b.gasUsed), ms = batches.map((b) => b.ms);
const q = (xs, p) => { const s = [...xs].sort((a, b) => a - b); return s[Math.min(s.length - 1, Math.floor(p * s.length))]; };
const byModel = rows.reduce((m, r) => ((m[r.model] = (m[r.model] ?? 0) + 1), m), {});
const report = {
  kind: "LOCAL_PRIVATE_HARDHAT_EDR", contract: "VersionedProvenanceRegistry v1.1", verifier: VERIFIER_VERSION, generated_utc: new Date().toISOString(),
  host: { cpu: os.cpus()[0].model, logical_cpus: os.cpus().length, node: process.version, loadavg_start: os.loadavg() },
  source: { manifest: "results/e2e/manifest.tsv", subjects: rows.length, by_model: byModel, versions_per_subject: 1 },
  checks: { py_js_record_hash_mismatches: counts.pyJsHashMismatch, commitment_mismatches: counts.commitmentMismatch,
    identity_mismatches: counts.identityMismatch, total_versions: total, version_count_not_1: countBad, head_ok: headOk, head_bad: headBad,
    retrieval_ok: retOk, retrieval_bad: retBad },
  verifier_full: { ok: ver.ok, complete: ver.complete, eventsObserved: ver.eventsObserved, totalVersions: ver.totalVersions,
    storageVersions: ver.storageVersions, versionsChecked: ver.versionsChecked, expectedSubjects: ver.expectedSubjects,
    receiptsChecked: ver.receiptsChecked, logChunks: ver.coverage.logChunks, findings: ver.findings.length,
    finding_types: [...new Set(ver.findings.map((f) => f.type))] },
  negative_controls: {
    tampered_record: { ok: ctlTamper.ok, complete: ctlTamper.complete, finding_types: [...new Set(ctlTamper.findings.map((f) => f.type))] },
    withheld_subject_events: { ok: ctlHide.ok, complete: ctlHide.complete, finding_types: [...new Set(ctlHide.findings.map((f) => f.type))] } },
  gas: { batch_size: BATCH, batches: batches.length, total: gas.reduce((a, b) => a + b, 0), per_item_mean: gas.reduce((a, b) => a + b, 0) / rows.length,
    per_batch_min: Math.min(...gas), per_batch_max: Math.max(...gas), all_status_success: batches.every((b) => b.status === "success") },
  wall_ms: { deploy: deployMs, build_and_check_records: buildMs, register_total: registerMs, batch_p50: q(ms, 0.5), batch_p95: q(ms, 0.95),
    retrieval_all: retrievalMs, verifier_full: verifyMs },
  notes: ["Local private chain: no public-network latency, fees, finality or independent operation is measured.",
    "Records stay on the server (gitignored store); only hashes are on-chain; the URI is a local store hint.",
    "Byte integrity and identity only; semantic correctness is not assessed (record field semantic_correctness = not_assessed)."],
};
writeFileSync(join(ROOT, "results", "e2e", "e2e_registration_report.json"), JSON.stringify(report, null, 1));
console.log(JSON.stringify(report, null, 1));
