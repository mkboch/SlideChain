// Multi-writer concurrent-append test (paper Section VI) on a LOCAL, PRIVATE, in-process Hardhat EDR chain; synthetic records only.
// All accounts are development accounts controlled by one operator: this tests CONTRACT ENFORCEMENT, not independent governance.
// The 11 checks run in order on one registry and one subject:
//   setup  r1 registers the Initial version
//   W1     two authorized registrars append to the same parent IN THE SAME BLOCK (automine off): exactly one succeeds
//   W2     the losing writer re-reads head() and appends correctly
//   W3     an unauthorized account is rejected (NotRegistrar)
//   W4     the owner revokes r2; the revoked r2 is rejected and the history is unchanged
//   W7     a non-owner cannot add a registrar (NotOwner)
//   W5     the owner adds r3; r3 appends; the verifier passes without a policy and flags r3 with a verifier-held trusted list
//   W6     a batch mixing a valid and a stale registration reverts atomically
// Set SLIDECHAIN_MW_OUT=<dir> to also write multiwriter_results.json (as in results/section6/).
import { describe, it, before, after } from "node:test";
import assert from "node:assert/strict";
import { mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { network } from "hardhat";
import { recordHash, slideKey, versionKeyOf, syntheticRecord, sha256Hex, ZERO32 } from "../lib/canonical.js";
import { verifyRegistry } from "../lib/verifier.js";

const D = (s) => sha256Hex(Buffer.from(s));
const COURSE = "course:synthetic-multiwriter";
const S = slideKey(COURSE, 1, 1, "synthetic/model");

describe("multi-writer concurrent append (local, single operator)", async () => {
  let conn, pc, c, owner, r1, r2, r3, outsider, ev0;
  let n = 0;
  const store = new Map();
  const res = [];
  const reg = (parentKey, kind, tag) => {
    const commitments = { inputsDigest: D("i"), modelDigest: D("m"), promptDigest: D("p"), codeDigest: D(tag) };
    const rec = { ...syntheticRecord(1, 1, ++n), course: COURSE, stream: "synthetic/model", tag, commitments };
    const g = { slideKey: S, parentKey, recordHash: recordHash(rec), ...commitments, kind, uri: `synthetic://${tag}` };
    return { g, k: versionKeyOf(g), rec };
  };
  const send = async (acct, fn, args) => {
    try {
      const rc = await pc.waitForTransactionReceipt({ hash: await c.write[fn](args, { account: acct.account }) });
      return { ok: rc.status === "success" };
    } catch (e) {
      return { ok: false, err: (String(e.message).match(/(StaleParent|NotRegistrar|NotOwner|DuplicateVersion|InvalidKind)/) ?? ["other"])[0] };
    }
  };
  const count = () => c.read.versionCount([S]);
  const record = (scenario, step, ok, detail = "") => { res.push({ scenario, step, ok, ...(detail ? { detail } : {}) }); assert.ok(ok, `${scenario}: ${step} ${detail}`); };
  let v1, winner, loserAcct, c2, v4;

  before(async () => {
    conn = await network.connect();
    [owner, r1, r2, r3, outsider] = await conn.viem.getWalletClients();
    pc = await conn.viem.getPublicClient();
    c = await conn.viem.deployContract("VersionedProvenanceRegistry", [[r1.account.address, r2.account.address]]);
    ev0 = (await pc.getContractEvents({ address: c.address, abi: c.abi, eventName: "OwnerTransferred", fromBlock: 0n }))[0];
  });

  after(() => {
    if (!process.env.SLIDECHAIN_MW_OUT) return;
    mkdirSync(process.env.SLIDECHAIN_MW_OUT, { recursive: true });
    const summary = { chain: "fresh in-process Hardhat EDR; all accounts are development accounts controlled by one operator",
      source: "chain/test/multiwriter.test.js", results: res, passed: res.filter((r) => r.ok).length, total: res.length };
    writeFileSync(join(process.env.SLIDECHAIN_MW_OUT, "multiwriter_results.json"), JSON.stringify(summary, null, 1) + "\n");
  });

  it("setup: r1 registers the Initial version", async () => {
    v1 = reg(ZERO32, 0, "v1-by-r1");
    record("setup", "r1 registers Initial", (await send(r1, "register", [v1.g])).ok);
    store.set(v1.k, v1.rec);
  });

  it("W1: two authorized writers with the same parent in the same block -> exactly one succeeds (StaleParent), no fork", async () => {
    await conn.provider.request({ method: "evm_setAutomine", params: [false] });
    const a = reg(v1.k, 1, "v2-by-r1"), b = reg(v1.k, 1, "v2-by-r2");
    const ha = await c.write.register([a.g], { account: r1.account, gas: 1_000_000n });
    const hb = await c.write.register([b.g], { account: r2.account, gas: 1_000_000n });
    await conn.provider.request({ method: "evm_mine", params: [] });
    await conn.provider.request({ method: "evm_setAutomine", params: [true] });
    const ra = await pc.getTransactionReceipt({ hash: ha }), rb = await pc.getTransactionReceipt({ hash: hb });
    [winner, loserAcct] = ra.status === "success" ? [a, r2] : [b, r1];
    store.set(winner.k, winner.rec);
    const head = await c.read.head([S]), cnt = await count();
    record("W1", "two authorized writers, same parent, same block",
      ra.blockNumber === rb.blockNumber && [ra.status, rb.status].sort().join(",") === "reverted,success" && head === winner.k && cnt === 2n,
      `same block ${ra.blockNumber === rb.blockNumber}; r1 ${ra.status}; r2 ${rb.status}; head==winner ${head === winner.k}; count ${cnt}`);
  });

  it("W2: the losing writer re-reads head() and appends", async () => {
    c2 = reg(await c.read.head([S]), 1, "v3-rebased");
    const w2 = await send(loserAcct, "register", [c2.g]);
    store.set(c2.k, c2.rec);
    record("W2", "losing writer re-reads head() and appends", w2.ok && (await count()) === 3n);
  });

  it("W3: an unauthorized account is rejected", async () => {
    const u = await send(outsider, "register", [reg(c2.k, 1, "by-outsider").g]);
    record("W3", "unauthorized account appends", !u.ok && u.err === "NotRegistrar", u.err);
  });

  it("W4: the owner revokes r2", async () => {
    record("W4", "owner revokes r2", (await send(owner, "setRegistrar", [r2.account.address, false])).ok);
  });

  it("W4: the revoked registrar is rejected and the history is unchanged", async () => {
    const w4 = await send(r2, "register", [reg(c2.k, 1, "by-revoked-r2").g]);
    record("W4", "revoked r2 appends", !w4.ok && w4.err === "NotRegistrar" && (await count()) === 3n, w4.err);
  });

  it("W7: a non-owner cannot add a registrar", async () => {
    const w7 = await send(r1, "setRegistrar", [outsider.account.address, true]);
    record("W7", "non-owner adds a registrar", !w7.ok && w7.err === "NotOwner", w7.err);
  });

  it("W5: the owner adds r3", async () => {
    record("W5", "owner adds r3", (await send(owner, "setRegistrar", [r3.account.address, true])).ok);
  });

  let base;
  it("W5: r3 (added by the operator) appends; the verifier without a registrar policy accepts it", async () => {
    v4 = reg(c2.k, 1, "v4-by-r3");
    const w5 = await send(r3, "register", [v4.g]);
    store.set(v4.k, v4.rec);
    const pinned = { chainId: await pc.getChainId(), deployTxHash: ev0.transactionHash, deployBlockHash: ev0.blockHash };
    base = { publicClient: pc, address: c.address, abi: c.abi, pinned, store, expectedSubjects: new Map([[S, 4]]), strictInventory: true };
    const rep = await verifyRegistry(base);
    record("W5", "r3 (added by the operator) appends; verifier without policy", w5.ok && rep.ok && rep.complete, `findings ${rep.findings.length}`);
  });

  it("W5: a verifier-held trusted-registrar list {r1, r2} flags the version appended by r3", async () => {
    const rep = await verifyRegistry({ ...base, trustedRegistrars: [r1.account.address, r2.account.address] });
    const t = [...new Set(rep.findings.map((f) => f.type))].join(";");
    record("W5", "verifier with verifier-held trusted registrars {r1,r2}", !rep.ok && t === "registrar_not_trusted", t);
  });

  it("W6: a batch with one valid and one stale registration reverts atomically", async () => {
    const good = reg(v4.k, 1, "v5-good"), stale = reg(v1.k, 1, "v5-stale");
    const w6 = await send(r1, "registerBatch", [[good.g, stale.g]]);
    record("W6", "batch with one valid and one stale registration", !w6.ok && w6.err === "StaleParent" && (await count()) === 4n, w6.err);
  });
});
