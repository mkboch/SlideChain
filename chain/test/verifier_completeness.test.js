// Completeness tests for the independent verifier (verifier-2.0.0) on a LOCAL, PRIVATE Hardhat EDR chain; synthetic records only.
// The RPC client is wrapped so it can omit, duplicate, truncate or falsify responses. A full-history audit must never report
// ok/complete when the event list is empty, partial or inconsistent with contract storage.
import { describe, it, before } from "node:test";
import assert from "node:assert/strict";
import { network } from "hardhat";
import { recordHash, slideKey, versionKeyOf, syntheticRecord, sha256Hex, ZERO32 } from "../lib/canonical.js";
import { verifyRegistry, VERIFIER_VERSION } from "../lib/verifier.js";

const D = (s) => sha256Hex(Buffer.from(s));
const DIG = { inputsDigest: D("inputs"), modelDigest: D("model"), promptDigest: D("prompt"), codeDigest: D("code") };
const KIND_NAME = ["Initial", "Revision"];

// Wrap a viem public client: `events(list, args)` rewrites log responses, `read(args, real)` rewrites contract reads.
function tamper(pc, { events, read } = {}) {
  return new Proxy(pc, { get(t, p) {
    if (p === "getContractEvents" && events) return async (args) => events(await t.getContractEvents(args), args);
    if (p === "readContract" && read) return async (args) => read(args, () => t.readContract(args));
    const v = t[p]; return typeof v === "function" ? v.bind(t) : v;
  } });
}
const types = (rep) => new Set(rep.findings.map((f) => f.type));
class VerifierProbe {  // registers a first version of a record under an explicit subject key
  constructor(pc, c, send) { Object.assign(this, { pc, c, send }); }
  async reg(S, r) {
    const g = { slideKey: S, parentKey: ZERO32, recordHash: recordHash(r), ...DIG, kind: 0, uri: "synthetic://identity" };
    await this.send(g); return versionKeyOf(g);
  }
}

describe(`independent verifier completeness (${VERIFIER_VERSION}, local only)`, async () => {
  const conn = await network.connect();
  let pc, c, base, store, inventory, subj, send, deployBlock;
  before(async () => {
    const { viem } = conn;
    const [, registrar] = await viem.getWalletClients();
    pc = await viem.getPublicClient();
    c = await viem.deployContract("VersionedProvenanceRegistry", [[registrar.account.address]]);
    const ev0 = (await pc.getContractEvents({ address: c.address, abi: c.abi, eventName: "OwnerTransferred", fromBlock: 0n }))[0];
    deployBlock = ev0.blockNumber;
    send = async (g) => pc.waitForTransactionReceipt({ hash: await c.write.register([g], { account: registrar.account }) });
    store = new Map(); inventory = new Map(); subj = [];
    // three subjects with 3, 2 and 1 versions (6 registrations, one block each)
    for (const [s, n] of [[1, 3], [2, 2], [3, 1]]) {
      const S = slideKey("synthetic-course", 7, s, "synthetic/model");
      let parent = ZERO32;
      for (let v = 1; v <= n; v++) {
        const r = { ...syntheticRecord(7, s, v), commitments: DIG, kind: KIND_NAME[v === 1 ? 0 : 1] };
        const g = { slideKey: S, parentKey: parent, recordHash: recordHash(r), ...DIG, kind: v === 1 ? 0 : 1, uri: `synthetic://${s}/${v}` };
        await send(g);
        parent = versionKeyOf(g); store.set(parent, r);
      }
      inventory.set(S, n); subj.push(S);
    }
    base = { address: c.address, abi: c.abi, pinned: { chainId: await pc.getChainId(), deployTxHash: ev0.transactionHash, deployBlockHash: ev0.blockHash }, store };
  });

  it("honest RPC: full history ok and complete; counts agree; range mode is never 'complete'", async () => {
    const rep = await verifyRegistry({ ...base, publicClient: pc, expectedSubjects: inventory, strictInventory: true });
    assert.deepEqual(rep.findings, []);
    assert.ok(rep.ok && rep.complete);
    assert.equal(rep.eventsObserved, 6); assert.equal(rep.totalVersions, 6); assert.equal(rep.storageVersions, 6); assert.equal(rep.versionsChecked, 6);
    assert.equal(rep.coverage.deployBlock, deployBlock);
    const chunked = await verifyRegistry({ ...base, publicClient: pc, logChunk: 2n });
    assert.ok(chunked.ok && chunked.complete && chunked.coverage.logChunks > 1);
    const rng = await verifyRegistry({ ...base, publicClient: pc, mode: "range", pinned: { ...base.pinned, fromBlock: deployBlock + 2n } });
    assert.ok(rng.ok); assert.equal(rng.complete, false); assert.equal(rng.totalVersions, null);
    assert.ok(rng.versionsChecked < 6);
  });

  it("empty event list: full mode fails (with and without inventory); range mode verifies nothing and is not complete", async () => {
    const empty = tamper(pc, { events: () => [] });
    let rep = await verifyRegistry({ ...base, publicClient: empty });
    assert.ok(!rep.ok && !rep.complete);
    assert.ok(types(rep).has("total_events_mismatch"), JSON.stringify(rep.findings));
    rep = await verifyRegistry({ ...base, publicClient: empty, expectedSubjects: inventory });
    assert.ok(!rep.ok && !rep.complete);
    assert.equal(rep.findings.filter((f) => f.type === "event_missing").length, 6);
    rep = await verifyRegistry({ ...base, publicClient: empty, mode: "range" });
    assert.ok(rep.ok && !rep.complete); assert.equal(rep.versionsChecked, 0);
  });

  it("omitted event in the middle of a history", async () => {
    const drop = tamper(pc, { events: (l) => l.filter((e) => !(e.args.slideKey === subj[0] && Number(e.args.versionNumber) === 2)) });
    const rep = await verifyRegistry({ ...base, publicClient: drop });
    assert.ok(!rep.ok && !rep.complete);
    const t = types(rep);
    assert.ok(t.has("event_order_mismatch") && t.has("event_missing") && t.has("total_events_mismatch"), JSON.stringify([...t]));
  });

  it("truncated history: the latest event of a subject is withheld", async () => {
    const trunc = tamper(pc, { events: (l) => l.filter((e) => !(e.args.slideKey === subj[0] && Number(e.args.versionNumber) === 3)) });
    const rep = await verifyRegistry({ ...base, publicClient: trunc });
    assert.ok(!rep.complete);
    assert.ok(rep.findings.some((f) => f.type === "event_missing" && f.slideKey === subj[0] && f.versionNumber === 3));
  });

  it("omitted subject: caught by the global count without an inventory, and per version with one", async () => {
    const hide = tamper(pc, { events: (l) => l.filter((e) => e.args.slideKey !== subj[2]) });
    let rep = await verifyRegistry({ ...base, publicClient: hide });
    assert.ok(!rep.complete);
    assert.ok(types(rep).has("subjects_missing_from_events") && types(rep).has("total_events_mismatch"));
    rep = await verifyRegistry({ ...base, publicClient: hide, expectedSubjects: inventory });
    assert.ok(rep.findings.some((f) => f.type === "event_missing" && f.slideKey === subj[2]));
  });

  it("inventory: unregistered expected subject, wrong expected count, and (strict) unexpected subject", async () => {
    const ghost = slideKey("synthetic-course", 7, 99, "synthetic/model");
    let rep = await verifyRegistry({ ...base, publicClient: pc, expectedSubjects: new Map([...inventory, [ghost, 1]]) });
    assert.ok(!rep.complete && rep.findings.some((f) => f.type === "expected_subject_missing" && f.slideKey === ghost));
    rep = await verifyRegistry({ ...base, publicClient: pc, expectedSubjects: new Map([...inventory, [subj[0], 2]]) });
    assert.ok(types(rep).has("expected_version_count_mismatch"));
    rep = await verifyRegistry({ ...base, publicClient: pc, expectedSubjects: [subj[0], subj[1]], strictInventory: true });
    assert.ok(rep.findings.some((f) => f.type === "unexpected_subject" && f.slideKey === subj[2]));
    rep = await verifyRegistry({ ...base, publicClient: pc, expectedSubjects: [subj[0], subj[1]] });  // non-strict: allowed
    assert.ok(rep.ok && rep.complete);
  });

  it("inconsistent RPC responses: lying totals, heads, counts, event fields; duplicated and out-of-range logs", async () => {
    const lie = (fn, val) => tamper(pc, { read: (a, real) => (a.functionName === fn ? val(a, real) : real()) });
    let rep = await verifyRegistry({ ...base, publicClient: lie("totalVersions", async () => 5n) });
    assert.ok(!rep.complete && types(rep).has("total_events_mismatch") && types(rep).has("subjects_missing_from_events"));
    rep = await verifyRegistry({ ...base, publicClient: lie("head", async (a, real) => (a.args[0] === subj[0] ? ZERO32 : real())) });
    assert.ok(!rep.complete && types(rep).has("head_mismatch"));
    rep = await verifyRegistry({ ...base, publicClient: lie("versionCount", async (a, real) => (a.args[0] === subj[0] ? 2n : real())) });
    assert.ok(!rep.complete && types(rep).has("event_without_storage"));
    const forged = tamper(pc, { events: (l) => l.map((e) => (e.args.slideKey === subj[1] ? { ...e, args: { ...e.args, recordHash: D("forged") } } : e)) });
    rep = await verifyRegistry({ ...base, publicClient: forged });
    assert.ok(!rep.ok && types(rep).has("event_storage_mismatch"));
    rep = await verifyRegistry({ ...base, publicClient: tamper(pc, { events: (l) => [...l, ...l.slice(0, 1)] }) });
    assert.ok(!rep.complete && types(rep).has("duplicate_log"));
    rep = await verifyRegistry({ ...base, publicClient: tamper(pc, { events: (l, a) => l.map((e) => ({ ...e, blockNumber: a.toBlock + 5n })) }) });
    assert.ok(!rep.complete && types(rep).has("log_outside_requested_range"));
    let calls = 0;
    const flaky = tamper(pc, { events: (l) => { if (++calls === 2) throw new Error("query returned more than 10000 results"); return l; } });
    rep = await verifyRegistry({ ...base, publicClient: flaky, logChunk: 2n });
    assert.ok(!rep.ok && !rep.complete && types(rep).has("log_range_failed") && rep.coverage.logChunksFailed === 1);
  });

  it("deployment boundary: a full audit starting after deployment (or with an unknown deployment block) is not complete", async () => {
    let rep = await verifyRegistry({ ...base, publicClient: pc, pinned: { ...base.pinned, fromBlock: deployBlock + 1n } });
    assert.ok(!rep.complete && types(rep).has("range_starts_after_deployment"));
    rep = await verifyRegistry({ ...base, publicClient: pc, pinned: { chainId: base.pinned.chainId, fromBlock: deployBlock } });
    assert.ok(!rep.complete && types(rep).has("deploy_block_unknown"));
    rep = await verifyRegistry({ ...base, publicClient: pc, pinned: { chainId: base.pinned.chainId, deployBlock, fromBlock: deployBlock } });
    assert.ok(rep.ok && rep.complete);
  });

  it("snapshot: a registration after the pinned snapshot block is neither required nor counted", async () => {
    const snap = await pc.getBlockNumber();
    const S = slideKey("synthetic-course", 7, 4, "synthetic/model");
    const r = { ...syntheticRecord(7, 4, 1), commitments: DIG, kind: "Initial" };
    await send({ slideKey: S, parentKey: ZERO32, recordHash: recordHash(r), ...DIG, kind: 0, uri: "synthetic://4/1" });
    const rep = await verifyRegistry({ ...base, publicClient: pc, pinned: { ...base.pinned, toBlock: snap }, expectedSubjects: inventory, strictInventory: true });
    assert.ok(rep.ok && rep.complete, JSON.stringify(rep.findings));
    assert.equal(rep.totalVersions, 6);
  });
  it("identity commitment: a record that names a different subject than its slideKey is flagged", async () => {
    const S = slideKey("synthetic-course", 8, 1, "model/A");
    const named = (slide) => ({ schema: "slidechain-record-v1", course: "synthetic-course", lecture: 8, slide, stream: "model/A",
      kind: "Initial", commitments: DIG, tasks: {} });
    const ghost = new VerifierProbe(pc, c, send);
    const okRec = named(1), badRec = named(2);   // badRec names slide 2 but is registered under slide 1's key in a second subject
    const k1 = await ghost.reg(S, okRec);
    const S2 = slideKey("synthetic-course", 8, 3, "model/A");
    const k2 = await ghost.reg(S2, badRec);
    const st = new Map([...store, [k1, okRec], [k2, badRec]]);
    const snap = await pc.getBlockNumber();
    const rep = await verifyRegistry({ ...base, store: st, publicClient: pc, mode: "range", pinned: { ...base.pinned, fromBlock: snap - 1n, toBlock: snap } });
    assert.deepEqual(rep.findings.map((f) => [f.type, f.versionKey]), [["subject_identity_mismatch", k2]]);
  });
});
