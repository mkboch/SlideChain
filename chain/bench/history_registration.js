// Real multi-version histories (B2/B3, LOCAL private Hardhat EDR only, NEW instance). Registers the 9,102 versions of
// results/provenance_v2/histories/manifest.tsv (v1 Initial = the 4,468 frozen-derived records; v2 metadata Correction; v3 real B2_low
// Revision) in version order, then audits them twice:
//   direct audit   subject keys, parent keys, version counts, heads, event and storage totals, registrars, off-chain content hashes
//   verifier       verifier-2.2.0, full mode, verifier-held trustedRegistrars, pinned chainId + address + codeHash + deployment tx/block,
//                  explicit inventory with per-subject version counts (strict), the whole store, receipts for every head, chunked logs
// Negative controls (each from a snapshot or a separate instance, so the controls never alter the audited history):
//   untrusted_writer        owner allowlists an outsider on-chain, which appends a version -> registrar_not_trusted
//   omitted_event           the RPC proxy drops one VersionRegistered event -> event_missing / total_events_mismatch
//   altered_payload         one v3 record altered in the store -> record_hash_mismatch
//   substituted_registrar   operator replays the whole history on a fresh chain at the same address with another registrar
//   substituted_endpoint    verifier pointed at a replacement chain (legitimate registrar, one subject's head altered)
//   coherent_lying_rpc      single-RPC limit: a proxy that hides one subject from logs AND storage reads AND totalVersions
// Writes results/provenance_v2/history_registration_report.json (content-free).
// Run: npx hardhat run bench/history_registration.js
import { network } from "hardhat";
import { performance } from "node:perf_hooks";
import { readFileSync, writeFileSync, mkdirSync } from "node:fs";
import { join } from "node:path";
import os from "node:os";
import { keccak256 } from "viem";
import { recordHash, slideKey, versionKeyOf, sha256Hex, canonicalize, ZERO32 } from "../lib/canonical.js";
import { verifyRegistry, VERIFIER_VERSION } from "../lib/verifier.js";

const ROOT = join(import.meta.dirname, "..", "..");
const OUT = join(ROOT, "results", "provenance_v2");
const BATCH = 50;
const KIND = { Initial: 0, Revision: 1, Correction: 2 };
const lines = readFileSync(join(OUT, "histories", "manifest.tsv"), "utf8").trimEnd().split(/\r?\n/);
const hdr = lines[0].split("\t");
const rows = lines.slice(1).map((l) => Object.fromEntries(l.split("\t").map((v, i) => [hdr[i], v])));
const COURSE = JSON.parse(readFileSync(join(ROOT, rows[0].store_path), "utf8")).course;

// registrations in version order; parent = previous version of the same subject
const regs = [], store = new Map(), lastKey = new Map(), inventory = new Map(), bySubject = new Map();
let pyJs = 0;
for (const r of rows) {
  const bytes = readFileSync(join(ROOT, r.store_path), "utf8");
  const rec = JSON.parse(bytes);
  if (canonicalize(rec) !== bytes || recordHash(rec) !== r.record_hash) pyJs++;
  const S = slideKey(COURSE, Number(r.lecture), Number(r.slide), r.model);
  const parent = lastKey.get(S) ?? ZERO32;
  const g = { slideKey: S, parentKey: parent, recordHash: r.record_hash, inputsDigest: r.inputsDigest, modelDigest: r.modelDigest,
    promptDigest: r.promptDigest, codeDigest: r.codeDigest, kind: KIND[r.kind], uri: `store://${r.store_path}` };
  const k = versionKeyOf(g);
  regs.push({ g, k, version: Number(r.version) });
  store.set(k, rec); lastKey.set(S, k); inventory.set(S, Number(r.version));
  (bySubject.get(S) ?? bySubject.set(S, []).get(S)).push(k);
}
const receipts = [...lastKey.values()].map((k) => ({ versionKey: k, recordHash: recordHash(store.get(k)) }));

async function deployAndRegister(conn, who, items, alter = null) {
  const { viem } = conn;
  const pc = await viem.getPublicClient();
  const t0 = performance.now();
  const c = await viem.deployContract("VersionedProvenanceRegistry", [[who.account.address]]);
  const deployMs = performance.now() - t0;
  const ev0 = (await pc.getContractEvents({ address: c.address, abi: c.abi, eventName: "OwnerTransferred", fromBlock: 0n }))[0];
  const batches = [];
  const tReg = performance.now();
  for (const v of [1, 2, 3]) {            // a version's parent must be the head: register version by version
    const lvl = items.filter((x) => x.version === v).map((x) => (alter ? alter(x) : x).g);
    for (let i = 0; i < lvl.length; i += BATCH) {
      const b = lvl.slice(i, i + BATCH); const s = performance.now();
      const rc = await pc.waitForTransactionReceipt({ hash: await c.write.registerBatch([b], { account: who.account }) });
      batches.push({ v, n: b.length, gas: Number(rc.gasUsed), ms: performance.now() - s, ok: rc.status === "success" });
    }
  }
  return { c, pc, ev0, deployMs, registerMs: performance.now() - tReg, batches };
}

const summarize = (rep) => ({ ok: rep.ok, complete: rep.complete, eventsObserved: rep.eventsObserved, totalVersions: rep.totalVersions,
  storageVersions: rep.storageVersions, versionsChecked: rep.versionsChecked, receiptsChecked: rep.receiptsChecked, trust: rep.trust,
  findings: rep.findings.length, finding_types: Object.fromEntries([...new Set(rep.findings.map((f) => f.type))].map((t) => [t, rep.findings.filter((f) => f.type === t).length])) });

// ------------------------------------------------------------------ main instance
const conn = await network.connect();
const [owner, registrar, outsider] = await conn.viem.getWalletClients();
const main = await deployAndRegister(conn, registrar, regs);
const { c, pc } = main;
const code = await pc.getCode({ address: c.address });
const pinned = { chainId: await pc.getChainId(), codeHash: keccak256(code), deployTxHash: main.ev0.transactionHash,
  deployBlockHash: main.ev0.blockHash, fromBlock: main.ev0.blockNumber };
const TRUSTED = [registrar.account.address];

// direct audit (code path separate from the verifier)
const tAud = performance.now();
const audit = { subjects: bySubject.size, versions_expected: regs.length, total_versions: Number(await c.read.totalVersions()),
  count_mismatch: 0, head_mismatch: 0, parent_mismatch: 0, key_mismatch: 0, registrar_other: 0, content_hash_mismatch: 0, kind_counts: {} };
const evs = await pc.getContractEvents({ address: c.address, abi: c.abi, eventName: "VersionRegistered", fromBlock: 0n });
audit.events = evs.length;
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
    const rec = store.get(k);
    const uri = evs.find((e) => e.args.versionKey === k)?.args.uri;
    const bytes = uri?.startsWith("store://") ? readFileSync(join(ROOT, uri.slice(8))) : null;
    if (!bytes || sha256Hex(bytes) !== v.recordHash || recordHash(rec) !== v.recordHash) audit.content_hash_mismatch++;
    parent = k;
  }
}
audit.storage_sum = storageSum;
audit.py_js_hash_mismatch = pyJs;
audit.ms = performance.now() - tAud;

// verifier 2.2.0, full history, independent policy
const tVer = performance.now();
const ver = await verifyRegistry({ publicClient: pc, address: c.address, abi: c.abi, pinned, store, receipts, expectedSubjects: inventory,
  strictInventory: true, logChunk: 25n, trustedRegistrars: TRUSTED });
const verifyMs = performance.now() - tVer;
const V = (extra = {}) => verifyRegistry({ publicClient: pc, address: c.address, abi: c.abi, pinned, store, receipts, expectedSubjects: inventory,
  strictInventory: true, logChunk: 25n, trustedRegistrars: TRUSTED, ...extra });
const controls = {};

// untrusted writer (from a snapshot; reverted afterwards)
{
  const snap = await conn.networkHelpers.takeSnapshot();
  const S = [...bySubject.keys()][0], head = lastKey.get(S), parent = store.get(head);
  const rec = { ...structuredClone(parent), kind: "Correction", correction: { type: "control", note: "negative control: untrusted writer" } };
  const g = { slideKey: S, parentKey: head, recordHash: recordHash(rec), inputsDigest: rec.commitments.inputsDigest, modelDigest: rec.commitments.modelDigest,
    promptDigest: rec.commitments.promptDigest, codeDigest: rec.commitments.codeDigest, kind: 2, uri: "store://control" };
  await pc.waitForTransactionReceipt({ hash: await c.write.setRegistrar([outsider.account.address, true], { account: owner.account }) });
  await pc.waitForTransactionReceipt({ hash: await c.write.register([g], { account: outsider.account }) });
  const st = new Map(store); st.set(versionKeyOf(g), rec);
  controls.untrusted_writer = { policy: summarize(await V({ store: st })), no_policy: summarize(await V({ store: st, trustedRegistrars: null })) };
  await snap.restore();
}
// omitted event
{
  const drop = regs.find((x) => x.version === 3).k;
  const hiding = new Proxy(pc, { get(t, p) {
    if (p === "getContractEvents") return async (a) => (await t.getContractEvents(a)).filter((e) => e.args.versionKey !== drop);
    const v = t[p]; return typeof v === "function" ? v.bind(t) : v; } });
  controls.omitted_event = summarize(await V({ publicClient: hiding }));
}
// altered payload
{
  const k = regs.find((x) => x.version === 3).k;
  const st = new Map(store); const rec = structuredClone(st.get(k));
  rec.tasks.concepts.items = [...rec.tasks.concepts.items, { term: "altered" }];
  st.set(k, rec);
  controls.altered_payload = summarize(await V({ store: st }));
}
// coherent lying RPC (single-endpoint limit): hide one subject from logs, versionCount, totalVersions
{
  const S = [...bySubject.keys()].at(-1), n = bySubject.get(S).length;
  const lying = new Proxy(pc, { get(t, p) {
    if (p === "getContractEvents") return async (a) => (await t.getContractEvents(a)).filter((e) => e.args.slideKey !== S);
    if (p === "readContract") return async (a) => {
      if (a.functionName === "versionCount" && a.args[0] === S) return 0n;
      if (a.functionName === "head" && a.args[0] === S) return ZERO32;
      const r = await t.readContract(a);
      return a.functionName === "totalVersions" ? r - BigInt(n) : r; };
    const v = t[p]; return typeof v === "function" ? v.bind(t) : v; } });
  const inv2 = new Map(inventory); inv2.delete(S);
  const rc2 = receipts.filter((r) => !bySubject.get(S).includes(r.versionKey));
  controls.coherent_lying_rpc = {
    verifier_without_inventory_or_receipt_for_subject: summarize(await V({ publicClient: lying, expectedSubjects: inv2, receipts: rc2 })),
    verifier_with_inventory: summarize(await V({ publicClient: lying })),
  };
}
// substituted registrar: same address, fresh chain, outsider registrar replays the whole history
{
  const conn2 = await network.connect();
  const [, , out2] = await conn2.viem.getWalletClients();
  const rep = await deployAndRegister(conn2, out2, regs);
  const args = { publicClient: rep.pc, address: rep.c.address, abi: rep.c.abi, store, receipts, expectedSubjects: inventory, strictInventory: true, logChunk: 25n };
  controls.substituted_registrar = {
    same_address: rep.c.address.toLowerCase() === c.address.toLowerCase(), same_chainId: (await rep.pc.getChainId()) === pinned.chainId,
    pinned_chainId_address_policy: summarize(await verifyRegistry({ ...args, pinned: { chainId: pinned.chainId }, trustedRegistrars: TRUSTED })),
    pinned_full_identity_policy: summarize(await verifyRegistry({ ...args, pinned, trustedRegistrars: TRUSTED })),
    pinned_chainId_no_policy: summarize(await verifyRegistry({ ...args, pinned: { chainId: pinned.chainId } })),
  };
}
// substituted endpoint: replacement chain, LEGITIMATE registrar key, one subject's latest version altered
{
  const conn3 = await network.connect();
  const [, reg3] = await conn3.viem.getWalletClients();
  const target = regs.find((x) => x.version === 3);
  const alt = structuredClone(store.get(target.k)); alt.tasks.triples.items = [];
  const alter = (x) => (x.k !== target.k ? x : { ...x, g: { ...x.g, recordHash: recordHash(alt) } });
  const rep = await deployAndRegister(conn3, reg3, regs, alter);
  const st = new Map(store); st.set(versionKeyOf(alter(target).g), alt);
  const args = { publicClient: rep.pc, address: rep.c.address, abi: rep.c.abi, store: st, expectedSubjects: inventory, strictInventory: true,
    logChunk: 25n, trustedRegistrars: TRUSTED };
  controls.substituted_endpoint = {
    same_address: rep.c.address.toLowerCase() === c.address.toLowerCase(),
    K0_chainId_address_policy: summarize(await verifyRegistry({ ...args, pinned: { chainId: pinned.chainId } })),
    K0_full_identity_pin: summarize(await verifyRegistry({ ...args, pinned })),
    K1_receipts: summarize(await verifyRegistry({ ...args, pinned: { chainId: pinned.chainId }, receipts })),
  };
}

const gas = main.batches.map((b) => b.gas), ms = main.batches.map((b) => b.ms);
const q = (xs, p) => { const s = [...xs].sort((a, b) => a - b); return s[Math.min(s.length - 1, Math.floor(p * s.length))]; };
const report = {
  kind: "LOCAL_PRIVATE_HARDHAT_EDR (new instance; real multi-version histories)", contract: "VersionedProvenanceRegistry v1.1",
  verifier: VERIFIER_VERSION, generated_utc: new Date().toISOString(),
  host: { cpu: os.cpus()[0].model, logical_cpus: os.cpus().length, node: process.version, loadavg_start: os.loadavg() },
  source: { manifest: "results/provenance_v2/histories/manifest.tsv", manifest_sha256: sha256Hex(readFileSync(join(OUT, "histories", "manifest.tsv"))),
    subjects: bySubject.size, versions: regs.length,
    by_kind: rows.reduce((m, r) => ((m[r.kind] = (m[r.kind] ?? 0) + 1), m), {}),
    by_history_length: [...bySubject.values()].reduce((m, k) => ((m[k.length] = (m[k.length] ?? 0) + 1), m), {}) },
  pinned_identity: { chainId: pinned.chainId, address: c.address, codeHash: pinned.codeHash, deployTxHash: pinned.deployTxHash, deployBlockHash: pinned.deployBlockHash,
    trustedRegistrars: TRUSTED, note: "pinned at deployment by the verifier (trust on first use); private chain, single RPC" },
  direct_audit: audit,
  verifier_full: summarize(ver),
  negative_controls: controls,
  gas: { batch_size: BATCH, batches: main.batches.length, total: gas.reduce((a, b) => a + b, 0), all_success: main.batches.every((b) => b.ok),
    per_item_mean_by_version: Object.fromEntries([1, 2, 3].map((v) => { const bs = main.batches.filter((b) => b.v === v);
      return [v, bs.reduce((a, b) => a + b.gas, 0) / bs.reduce((a, b) => a + b.n, 0)]; })) },
  wall_ms: { deploy: main.deployMs, register_total: main.registerMs, batch_p50: q(ms, 0.5), batch_p95: q(ms, 0.95), direct_audit: audit.ms, verifier_full: verifyMs },
  notes: ["v1 records are the frozen-derived records of results/e2e/store, unchanged; v2 is a metadata correction (no new inference); v3 are real B2_low generations.",
    "The original 2026-10-31 instance (verifier-2.1.0 report) no longer exists; this is a new, separately reported run. That report is not rewritten.",
    "Local private chain: no public-network latency, fees, finality or independent operation is measured."],
};
mkdirSync(OUT, { recursive: true });
writeFileSync(join(OUT, "history_registration_report.json"), JSON.stringify(report, null, 1));
console.log(JSON.stringify({ direct_audit: audit, verifier_full: report.verifier_full, controls: Object.fromEntries(Object.entries(controls).map(([k, v]) => [k, v])) }, null, 1));
