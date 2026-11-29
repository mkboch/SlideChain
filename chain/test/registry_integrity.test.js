// G1 integrity gaps for VersionedProvenanceRegistry v1.1 (LOCAL, PRIVATE Hardhat EDR chain; synthetic records only).
// Covers: per-commitment key sensitivity (on-chain == off-chain), historical retrieval of every version, verify() semantics,
// subject-stream independence, batch atomicity with a stale item, and prior-version immutability after later appends.
// None of these show that a committed record is semantically true.
import { describe, it, before } from "node:test";
import assert from "node:assert/strict";
import { network } from "hardhat";
import { recordHash, slideKey, versionKeyOf, syntheticRecord, sha256Hex, ZERO32 } from "../lib/canonical.js";

const D = (s) => sha256Hex(Buffer.from(s));
const DIG = { inputsDigest: D("inputs"), modelDigest: D("model"), promptDigest: D("prompt"), codeDigest: D("code") };
const reg = (sKey, parentKey, r, kind = 0, digests = DIG, uri = "synthetic://r") =>
  ({ slideKey: sKey, parentKey, recordHash: recordHash(r), ...digests, kind, uri });

describe("registry integrity (G1 gaps, local only)", async () => {
  const conn = await network.connect();
  let c, pc, asReg, send;
  before(async () => {
    const { viem } = conn;
    const [, registrar] = await viem.getWalletClients();
    pc = await viem.getPublicClient();
    c = await viem.deployContract("VersionedProvenanceRegistry", [[registrar.account.address]]);
    asReg = { account: registrar.account };
    send = async (fn, args) => pc.waitForTransactionReceipt({ hash: await c.write[fn](args, asReg) });
  });

  it("every commitment field changes the version key, and the on-chain key equals the off-chain key", async () => {
    const base = reg(slideKey("c", 9, 9, "m"), ZERO32, syntheticRecord(9, 9, 1));
    const k0 = await c.read.versionKeyOf([base]);
    assert.equal(k0, versionKeyOf(base));
    const variants = { slideKey: slideKey("c", 9, 10, "m"), recordHash: D("other record"), parentKey: D("p"), inputsDigest: D("i2"),
      modelDigest: D("m2"), promptDigest: D("p2"), codeDigest: D("c2"), kind: 1 };
    for (const [f, v] of Object.entries(variants)) {
      const r = { ...base, [f]: v };
      const k = await c.read.versionKeyOf([r]);
      assert.notEqual(k, k0, `key insensitive to ${f}`);
      assert.equal(k, versionKeyOf(r), `off-chain key mismatch for ${f}`);
    }
    // the URI is a location hint only: it is not part of the key (it is bound via locationCommitment in storage)
    assert.equal(await c.read.versionKeyOf([{ ...base, uri: "synthetic://elsewhere" }]), k0);
  });

  it("historical retrieval: every prior version stays retrievable and unchanged after later appends", async () => {
    const S = slideKey("c", 1, 1, "hist");
    let parent = ZERO32; const keys = [], snaps = [];
    for (let v = 1; v <= 4; v++) {
      const g = reg(S, parent, syntheticRecord(1, 1, v), v === 1 ? 0 : 1, DIG, `synthetic://h/${v}`);
      await send("register", [g]);
      parent = versionKeyOf(g); keys.push(parent);
      snaps.push(await c.read.getVersion([parent]));
    }
    for (let i = 0; i < 4; i++) {
      assert.equal(await c.read.versionAt([S, BigInt(i)]), keys[i]);
      assert.deepEqual(await c.read.getVersion([keys[i]]), snaps[i], `version ${i + 1} changed after later appends`);
    }
    await assert.rejects(c.read.versionAt([S, 4n]));
    await assert.rejects(c.read.getVersion([D("no such version")]), /UnknownVersion/);
  });

  it("verify(): true only for an existing key with exactly the committed record hash", async () => {
    const S = slideKey("c", 2, 1, "verify");
    const r = syntheticRecord(2, 1, 1);
    const g = reg(S, ZERO32, r);
    await send("register", [g]);
    const k = versionKeyOf(g);
    assert.equal(await c.read.verify([k, recordHash(r)]), true);
    assert.equal(await c.read.verify([k, recordHash({ ...r, concepts: [] })]), false);
    assert.equal(await c.read.verify([D("unknown"), recordHash(r)]), false);
  });

  it("separate subjects (slide or model stream) have independent histories; heads do not interfere", async () => {
    const A = slideKey("c", 3, 1, "modelA"), B = slideKey("c", 3, 1, "modelB");
    const ga = reg(A, ZERO32, syntheticRecord(3, 1, 1, { stream: "A" }));
    const gb = reg(B, ZERO32, syntheticRecord(3, 1, 1, { stream: "B" }));
    await send("register", [ga]); await send("register", [gb]);
    assert.equal(await c.read.head([A]), versionKeyOf(ga));
    assert.equal(await c.read.head([B]), versionKeyOf(gb));
    // a revision of A cannot be chained onto B's head
    await assert.rejects(send("register", [reg(A, versionKeyOf(gb), syntheticRecord(3, 1, 2), 1)]), /StaleParent/);
    assert.equal(await c.read.versionCount([A]), 1n);
  });

  it("batch with one stale item reverts entirely; no partial state, totalVersions unchanged", async () => {
    const before = await c.read.totalVersions();
    const items = [1, 2, 3].map((s) => reg(slideKey("c", 4, s, "batch"), ZERO32, syntheticRecord(4, s, 1)));
    items[1] = { ...items[1], parentKey: D("stale") };
    await assert.rejects(send("registerBatch", [items]), /StaleParent/);
    assert.equal(await c.read.totalVersions(), before);
    for (const it of items) assert.equal(await c.read.versionCount([it.slideKey]), 0n);
  });
});
