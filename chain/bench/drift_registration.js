// Drift experiment I3, chain side (LOCAL private Hardhat EDR). Registers every version of results/drift/records/versions.json
// (built by scripts/drift_experiment.py), then: independent verification (lib/verifier.js), historical retrieval of every version,
// and a stale-latest check (serving v1 as current must fail against head()). Writes results/drift/chain_report.json (content-free).
// Run: npx hardhat run bench/drift_registration.js
import { network } from "hardhat";
import { performance } from "node:perf_hooks";
import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { recordHash, slideKey, versionKeyOf, ZERO32 } from "../lib/canonical.js";
import { verifyRegistry, VERIFIER_VERSION } from "../lib/verifier.js";

const DIR = join(import.meta.dirname, "..", "..", "results", "drift");
const { course, subjects } = JSON.parse(readFileSync(join(DIR, "records", "versions.json"), "utf8"));
const KIND = { Initial: 0, Revision: 1 };

const { viem } = await network.connect();
const [, registrar] = await viem.getWalletClients();
const pc = await viem.getPublicClient();
const c = await viem.deployContract("VersionedProvenanceRegistry", [[registrar.account.address]]);
const ev0 = (await pc.getContractEvents({ address: c.address, abi: c.abi, eventName: "OwnerTransferred", fromBlock: 0n }))[0];

const store = new Map(), receipts = [], gas = { Initial: [], Revision: [] };
let hashMismatchPyJs = 0;
const t0 = performance.now();
for (const [i, s] of subjects.entries()) {
  const S = slideKey(course, s.lecture, s.slide, s.stream);
  let parent = ZERO32;
  s.keys = [];
  for (const [n, v] of s.versions.entries()) {
    const h = recordHash(v.record);
    if (h !== v.record_hash_py) hashMismatchPyJs++;
    const r = { slideKey: S, parentKey: parent, recordHash: h, ...v.record.commitments, kind: KIND[v.kind], uri: `file:///drift/${i}/v${n + 1}` };
    const rc = await pc.waitForTransactionReceipt({ hash: await c.write.register([r], { account: registrar.account }) });
    gas[v.kind].push(Number(rc.gasUsed));
    parent = versionKeyOf(r);
    s.keys.push(parent);
    store.set(parent, v.record);
    receipts.push({ versionKey: parent, recordHash: h });
  }
}
const registerMs = performance.now() - t0;

const t1 = performance.now();
const verification = await verifyRegistry({ publicClient: pc, address: c.address, abi: c.abi,
  pinned: { chainId: await pc.getChainId(), deployTxHash: ev0.transactionHash, deployBlockHash: ev0.blockHash }, store, receipts });
const verifyMs = performance.now() - t1;

// historical retrieval + stale-latest detection for every multi-version subject
let histOk = 0, histBad = 0, staleDetected = 0, staleMissed = 0, revertNewKey = 0;
for (const s of subjects.filter((x) => x.versions.length > 1)) {
  const S = slideKey(course, s.lecture, s.slide, s.stream);
  for (const [n, k] of s.keys.entries()) {
    const ok = (await c.read.versionAt([S, BigInt(n)])) === k && (await c.read.verify([k, recordHash(s.versions[n].record)]));
    ok ? histOk++ : histBad++;
  }
  (await c.read.head([S])) !== s.keys[0] ? staleDetected++ : staleMissed++;   // a server claiming v1 is latest is contradicted by head()
  if (s.versions.length === 3 && s.keys[2] !== s.keys[0] && recordHash(s.versions[2].record) === recordHash(s.versions[0].record)) revertNewKey++;
}
const mean = (xs) => (xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : null);
const report = { kind: "LOCAL_PRIVATE_HARDHAT_EDR", verifier: VERIFIER_VERSION, generated_utc: new Date().toISOString(),
  subjects: subjects.length, versions: receipts.length, py_js_record_hash_mismatches: hashMismatchPyJs,
  register_wall_ms: registerMs, verify_wall_ms: verifyMs,
  gas_mean: { Initial: mean(gas.Initial), Revision: mean(gas.Revision) }, n_gas: { Initial: gas.Initial.length, Revision: gas.Revision.length },
  verification: { ok: verification.ok, versionsChecked: verification.versionsChecked, receiptsChecked: verification.receiptsChecked,
    findings: verification.findings.length, finding_types: [...new Set(verification.findings.map((f) => f.type))] },
  historical_retrieval: { ok: histOk, bad: histBad }, stale_latest: { detected: staleDetected, missed: staleMissed },
  revert_registered_as_new_version_with_same_record_hash: revertNewKey };
writeFileSync(join(DIR, "chain_report.json"), JSON.stringify(report, null, 1));
console.log(JSON.stringify(report, null, 1));
