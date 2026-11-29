// SlideChain synthetic end-to-end demo (LOCAL, in-process Hardhat EDR chain; synthetic records only, no lecture content).
//
// Shows, with the same contract and verifier used in the experiments:
//   1. registration of parent-linked versions (Initial -> Correction -> Revision) for one subject, plus a second subject;
//   2. history retrieval (versionCount, versionAt, getVersion, head) and on-chain key == off-chain key;
//   3. rejection of a stale parent, of an unauthorized registrar and of a duplicate registration;
//   4. a full-history audit with verifier-2.2.0 (pinned deployment identity, trusted registrars, expected-subject inventory);
//   5. detection of an altered off-chain record and of an omitted subject.
// Run from chain/:   npx hardhat run examples/synthetic_history_demo.js
// Exit code is non-zero if any expectation fails.
import { network } from "hardhat";
import assert from "node:assert/strict";
import { recordHash, slideKey, versionKeyOf, syntheticRecord, sha256Hex, ZERO32 } from "../lib/canonical.js";
import { verifyRegistry, VERIFIER_VERSION } from "../lib/verifier.js";

const D = (s) => sha256Hex(Buffer.from(s));
const KIND = { Initial: 0, Revision: 1, Correction: 2 };
const COURSE = "course:synthetic-demo", MODEL = "synthetic/model";

const conn = await network.connect();
const { viem } = conn;
const [, registrar, outsider] = await viem.getWalletClients();
const pc = await viem.getPublicClient();
const c = await viem.deployContract("VersionedProvenanceRegistry", [[registrar.account.address]]);
const ev0 = (await pc.getContractEvents({ address: c.address, abi: c.abi, eventName: "OwnerTransferred", fromBlock: 0n }))[0];
const send = async (g, account = registrar.account) => pc.waitForTransactionReceipt({ hash: await c.write.register([g], { account }) });
const reverts = async (p, name) => { try { await p; } catch (e) { assert.match(String(e.message), new RegExp(name)); return true; } throw new Error(`expected revert ${name}`); };

const store = new Map(), inventory = new Map(), heads = new Map();
async function append(slide, version, kind, extra = {}) {
  const S = slideKey(COURSE, 1, slide, MODEL);
  const commitments = { inputsDigest: D(`inputs-${slide}`), modelDigest: D("model"), promptDigest: D("prompt"), codeDigest: D(`code-${version}`) };
  const rec = { ...syntheticRecord(1, slide, version), course: COURSE, stream: MODEL, kind, commitments, ...extra };
  const g = { slideKey: S, parentKey: heads.get(S) ?? ZERO32, recordHash: recordHash(rec), ...commitments, kind: KIND[kind], uri: `synthetic://1/${slide}/v${version}` };
  await send(g);
  const k = versionKeyOf(g);
  store.set(k, rec); heads.set(S, k); inventory.set(S, version);
  return { S, k, g };
}

// 1. parent-linked versions
const a1 = await append(1, 1, "Initial");
const a2 = await append(1, 2, "Correction", { correction: { type: "metadata_correction", statement: "synthetic" } });
const a3 = await append(1, 3, "Revision", { derivation: { condition: "synthetic-alternative-generation" } });
const b1 = await append(2, 1, "Initial");

// 2. history retrieval
const S = a1.S;
assert.equal(Number(await c.read.versionCount([S])), 3);
assert.equal(await c.read.head([S]), a3.k);
const chain = [];
for (let i = 0; i < 3; i++) {
  const k = await c.read.versionAt([S, BigInt(i)]);
  const v = await c.read.getVersion([k]);
  chain.push({ versionNumber: v.versionNumber, kind: ["Initial", "Revision", "Correction", "Retraction", "Migrated"][v.kind], versionKey: k, parentKey: v.parentKey });
}
assert.deepEqual(chain.map((x) => x.versionKey), [a1.k, a2.k, a3.k]);          // on-chain key == off-chain key
assert.deepEqual(chain.map((x) => x.parentKey), [ZERO32, a1.k, a2.k]);          // parent links
assert.equal(await c.read.verify([a1.k, a1.g.recordHash]), true);               // historical version still verifiable

// 3. rule enforcement
const stale = { ...a2.g, recordHash: D("another"), parentKey: a1.k };           // parent is no longer the head
await reverts(send(stale), "StaleParent");
await reverts(send({ ...a1.g, slideKey: slideKey(COURSE, 1, 3, MODEL) }, outsider.account), "NotRegistrar");
await reverts(send(a3.g), "StaleParent");                                       // re-submitting an old registration

// 4. full-history audit
const pinned = { chainId: await pc.getChainId(), deployTxHash: ev0.transactionHash, deployBlockHash: ev0.blockHash };
const base = { publicClient: pc, address: c.address, abi: c.abi, pinned, store, expectedSubjects: inventory, strictInventory: true,
  trustedRegistrars: [registrar.account.address] };
const honest = await verifyRegistry(base);
assert.ok(honest.ok && honest.complete, JSON.stringify(honest.findings));

// 5. tampering and omission
const tampered = new Map(store);
tampered.set(a2.k, { ...store.get(a2.k), concepts: [{ term: "edited after registration", category: "physics" }] });
const t = await verifyRegistry({ ...base, store: tampered });
assert.ok(!t.ok && t.findings.some((f) => f.type === "record_hash_mismatch"));
const missing = new Map(inventory); missing.set(slideKey(COURSE, 1, 99, MODEL), 1);
const m = await verifyRegistry({ ...base, expectedSubjects: missing });
assert.ok(!m.ok && m.findings.some((f) => f.type === "expected_subject_missing"));

console.log(JSON.stringify({
  verifier: VERIFIER_VERSION, chain: "local in-process Hardhat EDR (private, single operator)",
  subject_history: chain, second_subject_head: b1.k, totalVersions: Number(await c.read.totalVersions()),
  rejected: ["StaleParent (stale head)", "NotRegistrar (unauthorized)", "StaleParent (duplicate/replayed registration)"],
  honest_audit: { ok: honest.ok, complete: honest.complete, versionsChecked: honest.versionsChecked, findings: honest.findings.length },
  tampered_record_findings: [...new Set(t.findings.map((f) => f.type))],
  omitted_subject_findings: [...new Set(m.findings.map((f) => f.type))],
  note: "A hash match proves the bytes are the registered bytes, not that their semantic content is correct.",
}, null, 1));
