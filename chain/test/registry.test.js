// Behaviour/security tests for VersionedProvenanceRegistry v1.1 on a LOCAL, PRIVATE Hardhat EDR chain. Synthetic records only.
// Each test states what is detected/prevented and what is NOT guaranteed.
import { describe, it, before } from "node:test";
import assert from "node:assert/strict";
import { network } from "hardhat";
import { keccak256, toBytes, parseEther, encodeFunctionData } from "viem";
import { mnemonicToAccount } from "viem/accounts";
import { recordHash, slideKey, versionKeyOf, syntheticRecord, sha256Hex, canonicalize, ZERO32 } from "../lib/canonical.js";
import { verifyRegistry } from "../lib/verifier.js";

const KIND = { Initial: 0, Revision: 1, Correction: 2, Retraction: 3, Migrated: 4 };
const KIND_NAME = ["Initial", "Revision", "Correction", "Retraction", "Migrated"];
const D = (s) => sha256Hex(Buffer.from(s));
const DIG = { inputsDigest: D("inputs"), modelDigest: D("model"), promptDigest: D("prompt"), codeDigest: D("code") };
const URI = "file:///synthetic/record.json";

// A synthetic record that embeds its own commitments (as real records built by provenance_record.py do).
function rec(lecture, slide, version, extra = {}, digests = DIG, kind = version === 1 ? KIND.Initial : KIND.Revision) {
  return { ...syntheticRecord(lecture, slide, version, extra), commitments: { ...digests }, kind: KIND_NAME[kind] };
}
function reg(sKey, parentKey, record, kind = KIND.Initial, digests = DIG, uri = URI) {
  return { slideKey: sKey, parentKey, recordHash: recordHash(record), ...digests, kind, uri };
}

async function setup(conn) {
  const { viem } = conn;
  const [owner, registrar, attacker, newOwner] = await viem.getWalletClients();
  const pc = await viem.getPublicClient();
  const c = await viem.deployContract("VersionedProvenanceRegistry", [[registrar.account.address]]);
  const deployTx = (await pc.getContractEvents({ address: c.address, abi: c.abi, eventName: "OwnerTransferred", fromBlock: 0n }))[0];
  const asReg = { account: registrar.account };
  const send = async (fn, args, opts = asReg) => pc.waitForTransactionReceipt({ hash: await c.write[fn](args, opts) });
  const pinned = { chainId: await pc.getChainId(), codeHash: keccak256(await pc.getCode({ address: c.address })),
    deployTxHash: deployTx.transactionHash, deployBlockHash: deployTx.blockHash, fromBlock: 0n };
  return { viem, owner, registrar, attacker, newOwner, pc, c, asReg, send, pinned };
}

describe("VersionedProvenanceRegistry v1.1 (local Hardhat EDR only)", async () => {
  const conn = await network.connect();
  let t;
  const S = slideKey("synthetic-course", 1, 1, "synthetic/model");
  const store = new Map();
  const chain = [];             // [{key, record}]
  before(async () => { t = await setup(conn); });

  it("sequential version history: 5 versions, ordered, numbered, parent-linked, head = last; events emitted", async () => {
    let parent = ZERO32;
    for (let v = 1; v <= 5; v++) {
      const kind = v === 1 ? KIND.Initial : (v === 5 ? KIND.Correction : KIND.Revision);
      const r = rec(1, 1, v, {}, DIG, kind);
      const g = reg(S, parent, r, kind);
      const rc = await t.send("register", [g]);
      if (v === 1) console.log(`# gas v1.1: first version ${rc.gasUsed}`);
      if (v === 2) console.log(`# gas v1.1: revision ${rc.gasUsed}`);
      parent = versionKeyOf(g);
      chain.push({ key: parent, record: r });
      store.set(parent, r);
    }
    assert.equal(await t.c.read.versionCount([S]), 5n);
    for (let i = 0; i < 5; i++) {
      assert.equal(await t.c.read.versionAt([S, BigInt(i)]), chain[i].key);
      const v = await t.c.read.getVersion([chain[i].key]);
      assert.equal(v.versionNumber, i + 1);
      assert.equal(v.parentKey, i === 0 ? ZERO32 : chain[i - 1].key);
    }
    assert.equal(await t.c.read.head([S]), chain[4].key);
    const ev = await t.pc.getContractEvents({ address: t.c.address, abi: t.c.abi, eventName: "VersionRegistered", fromBlock: 0n });
    assert.equal(ev.length, 5);
    assert.equal(ev[4].args.kind, KIND.Correction);
  });

  it("parent-hash binding: the key commits to parent and every metadata digest; on-chain key == off-chain key", async () => {
    const r = rec(1, 1, 1);
    const base = reg(S, ZERO32, r);
    assert.equal(await t.c.read.versionKeyOf([base]), versionKeyOf(base));
    const variants = [{ parentKey: chain[0].key }, { inputsDigest: D("x") }, { modelDigest: D("x") }, { promptDigest: D("x") },
      { codeDigest: D("x") }, { kind: KIND.Migrated }, { recordHash: D("x") }];
    const keys = new Set([versionKeyOf(base), ...variants.map((v) => versionKeyOf({ ...base, ...v }))]);
    assert.equal(keys.size, variants.length + 1);
    assert.equal(versionKeyOf({ ...base, uri: "https://elsewhere" }), versionKeyOf(base)); // URI is a hint, not part of identity
  });

  it("authorization: unauthorized rejected; revoked registrar rejected; owner-only admin; ownership transfer", async () => {
    const S2 = slideKey("synthetic-course", 1, 2, "synthetic/model");
    await assert.rejects(t.send("register", [reg(S2, ZERO32, rec(1, 2, 1))], { account: t.attacker.account }), /NotRegistrar/);
    await assert.rejects(t.send("setRegistrar", [t.attacker.account.address, true], { account: t.attacker.account }), /NotOwner/);
    await t.send("setRegistrar", [t.attacker.account.address, true], { account: t.owner.account });
    await t.send("register", [reg(S2, ZERO32, rec(1, 2, 1))], { account: t.attacker.account });
    await t.send("setRegistrar", [t.attacker.account.address, false], { account: t.owner.account });
    const k = versionKeyOf(reg(S2, ZERO32, rec(1, 2, 1)));
    await assert.rejects(t.send("register", [reg(S2, k, rec(1, 2, 2), KIND.Revision)], { account: t.attacker.account }), /NotRegistrar/);
    await t.send("transferOwnership", [t.newOwner.account.address], { account: t.owner.account });
    await assert.rejects(t.send("setRegistrar", [t.attacker.account.address, true], { account: t.owner.account }), /NotOwner/);
    await t.send("transferOwnership", [t.owner.account.address], { account: t.newOwner.account });
    store.set(k, rec(1, 2, 1));
  });

  it("in-place mutation is impossible: no mutating function exists for versions; re-registration reverts; storage unchanged", async () => {
    const writes = t.c.abi.filter((x) => x.type === "function" && !["view", "pure"].includes(x.stateMutability)).map((x) => x.name).sort();
    assert.deepEqual(writes, ["register", "registerBatch", "setRegistrar", "transferOwnership"]);
    const before = await t.c.read.getVersion([chain[1].key]);
    const tamper = reg(S, chain[0].key, rec(1, 1, 2, { tampered: true }), KIND.Revision);
    await assert.rejects(t.send("register", [tamper]), /StaleParent/);
    assert.deepEqual(await t.c.read.getVersion([chain[1].key]), before);
  });

  it("kind rules: Initial/Migrated only first; later versions cannot claim Initial/Migrated", async () => {
    const S3 = slideKey("synthetic-course", 1, 3, "synthetic/model");
    await assert.rejects(t.send("register", [reg(S3, ZERO32, rec(1, 3, 1), KIND.Revision)]), /InvalidKind/);
    await t.send("register", [reg(S3, ZERO32, rec(1, 3, 1, {}, DIG, KIND.Migrated), KIND.Migrated)]);
    const k = versionKeyOf(reg(S3, ZERO32, rec(1, 3, 1, {}, DIG, KIND.Migrated), KIND.Migrated));
    store.set(k, rec(1, 3, 1, {}, DIG, KIND.Migrated));
    await assert.rejects(t.send("register", [reg(S3, k, rec(1, 3, 2, {}, DIG, KIND.Initial), KIND.Initial)]), /InvalidKind/);
    await assert.rejects(t.send("register", [reg(S3, k, rec(1, 3, 2, {}, DIG, KIND.Migrated), KIND.Migrated)]), /InvalidKind/);
  });

  it("rejects malformed metadata (zero subject, record or digests)", async () => {
    const S4 = slideKey("synthetic-course", 1, 4, "synthetic/model");
    const bad = reg(S4, ZERO32, rec(1, 4, 1));
    for (const f of ["slideKey", "recordHash", "inputsDigest", "modelDigest", "promptDigest", "codeDigest"])
      await assert.rejects(t.send("register", [{ ...bad, [f]: ZERO32 }]), /ZeroValue/, f);
  });

  it("replay: a re-broadcast signed raw tx is rejected (nonce); re-submitting the same registration reverts (StaleParent)", async () => {
    const acct = mnemonicToAccount("test test test test test test test test test test test junk", { addressIndex: 7 });
    assert.ok((await t.pc.getBalance({ address: acct.address })) > parseEther("1"));
    await t.send("setRegistrar", [acct.address, true], { account: t.owner.account });
    const S5 = slideKey("synthetic-course", 1, 5, "synthetic/model");
    const r = rec(1, 5, 1);
    const g = reg(S5, ZERO32, r);
    const req = { to: t.c.address, data: encodeFunctionData({ abi: t.c.abi, functionName: "register", args: [g] }),
      nonce: await t.pc.getTransactionCount({ address: acct.address }), gas: 500000n,
      maxFeePerGas: 10n ** 10n, maxPriorityFeePerGas: 10n ** 9n, chainId: t.pinned.chainId };
    const raw = await acct.signTransaction(req);
    await t.pc.waitForTransactionReceipt({ hash: await t.pc.sendRawTransaction({ serializedTransaction: raw }) });
    await assert.rejects(t.pc.sendRawTransaction({ serializedTransaction: raw }), /nonce|already|known/i);
    const raw2 = await acct.signTransaction({ ...req, nonce: req.nonce + 1 });
    const h2 = await t.pc.sendRawTransaction({ serializedTransaction: raw2 }).catch((e) => e);
    if (typeof h2 === "string") {
      const rc = await t.pc.waitForTransactionReceipt({ hash: h2 }).catch((e) => e);
      assert.ok(rc instanceof Error || rc.status === "reverted");
    } else assert.match(String(h2), /StaleParent|revert/i);
    assert.equal(await t.c.read.versionCount([S5]), 1n);
    store.set(versionKeyOf(g), r);
  });

  it("rollback: on-chain impossible (StaleParent); serving an older version as latest is caught by head()", async () => {
    await assert.rejects(t.send("register", [reg(S, chain[2].key, rec(1, 1, 9), KIND.Revision)]), /StaleParent/);
    assert.equal(await t.c.read.verify([chain[1].key, recordHash(chain[1].record)]), true); // old bytes still authentic
    assert.notEqual(await t.c.read.head([S]), chain[1].key);                               // but not current
  });

  it("independent verification passes on honest data, then flags contradiction, missing content and tampering", async () => {
    const base = { publicClient: t.pc, address: t.c.address, abi: t.c.abi, pinned: t.pinned };
    let rep = await verifyRegistry({ ...base, store, receipts: chain.map((x) => ({ versionKey: x.key, recordHash: recordHash(x.record) })) });
    assert.deepEqual(rep.findings, []);
    assert.ok(rep.ok); assert.equal(rep.versionsChecked, 8); assert.equal(rep.receiptsChecked, 5);
    // contradictory metadata: record says model A, registration commits model B -> contract cannot know; verifier flags it
    const S6 = slideKey("synthetic-course", 1, 6, "synthetic/model");
    const r6 = rec(1, 6, 1, {}, { ...DIG, modelDigest: D("model-A") });
    const g6 = reg(S6, ZERO32, r6, KIND.Initial, { ...DIG, modelDigest: D("model-B") });
    await t.send("register", [g6]);
    store.set(versionKeyOf(g6), r6);
    rep = await verifyRegistry({ ...base, store });
    assert.ok(rep.findings.some((f) => f.type === "metadata_contradiction" && f.field === "modelDigest"), JSON.stringify(rep.findings));
    // missing off-chain content
    const s2 = new Map(store); s2.delete(chain[3].key);
    rep = await verifyRegistry({ ...base, store: s2 });
    assert.ok(rep.findings.some((f) => f.type === "content_missing" && f.versionKey === chain[3].key));
    // tampered off-chain bytes
    const s3 = new Map(store); s3.set(chain[2].key, { ...chain[2].record, concepts: [{ term: "x", category: "physics" }] });
    rep = await verifyRegistry({ ...base, store: s3 });
    assert.ok(rep.findings.some((f) => f.type === "record_hash_mismatch"));
  });

  it("key compromise: stolen registrar key CAN append (limitation); revocation stops it; history intact; recovery is append-only", async () => {
    const S7 = slideKey("synthetic-course", 2, 1, "synthetic/model");
    const good = rec(2, 1, 1); const g1 = reg(S7, ZERO32, good); await t.send("register", [g1]);
    const kg = versionKeyOf(g1);
    const bad = rec(2, 1, 2, { concepts: [{ term: "injected", category: "physics" }] });
    const g2 = reg(S7, kg, bad, KIND.Revision); await t.send("register", [g2]);
    const km = versionKeyOf(g2);
    assert.equal(await t.c.read.head([S7]), km);
    await t.send("setRegistrar", [t.registrar.account.address, false], { account: t.owner.account });
    await assert.rejects(t.send("register", [reg(S7, km, rec(2, 1, 3), KIND.Correction)]), /NotRegistrar/);
    assert.equal((await t.c.read.getVersion([kg])).recordHash, recordHash(good));
    await t.send("setRegistrar", [t.newOwner.account.address, true], { account: t.owner.account });
    await t.send("register", [reg(S7, km, rec(2, 1, 3, {}, DIG, KIND.Correction), KIND.Correction)], { account: t.newOwner.account });
    assert.equal(await t.c.read.versionCount([S7]), 3n);
    await t.send("setRegistrar", [t.registrar.account.address, true], { account: t.owner.account });
  });

  it("batch registration is all-or-nothing; gas per item recorded", async () => {
    const items = Array.from({ length: 10 }, (_, i) => reg(slideKey("synthetic-course", 3, i + 1, "m"), ZERO32, rec(3, i + 1, 1)));
    const rc = await t.send("registerBatch", [items]);
    console.log(`# gas v1.1: batch of 10 = ${rc.gasUsed} (${rc.gasUsed / 10n} per item)`);
    const okItem = reg(slideKey("synthetic-course", 4, 1, "m"), ZERO32, rec(4, 1, 1));
    await assert.rejects(t.send("registerBatch", [[okItem, items[0]]]), /StaleParent/);
    assert.equal(await t.c.read.versionCount([okItem.slideKey]), 0n);
  });

  it("lost URI: commitment persists, content does not; any surviving copy still verifies", async () => {
    const v = await t.c.read.getVersion([chain[0].key]);
    assert.equal(v.locationCommitment, keccak256(toBytes(URI)));
    assert.equal(await t.c.read.verify([chain[0].key, recordHash(JSON.parse(canonicalize(chain[0].record)))]), true);
  });

  it("chain reset/replacement: same chainId, address and code; only pinned deployment block hash or receipts detect it", async () => {
    const receipts = chain.map((x) => ({ versionKey: x.key, recordHash: recordHash(x.record) }));
    const conn2 = await network.connect();
    const t2 = await setup(conn2);
    assert.equal(await t2.pc.getChainId(), t.pinned.chainId);
    assert.equal(t2.c.address.toLowerCase(), t.c.address.toLowerCase());
    assert.equal(keccak256(await t2.pc.getCode({ address: t2.c.address })), t.pinned.codeHash);
    // operator re-registers altered history on the replacement chain
    await t2.send("register", [reg(S, ZERO32, rec(1, 1, 1, { rewritten: true }))]);
    const rep = await verifyRegistry({ publicClient: t2.pc, address: t2.c.address, abi: t2.c.abi, pinned: t.pinned, store, receipts });
    const types = new Set(rep.findings.map((f) => f.type));
    console.log(`# reset detected by: ${[...types].join(", ")}`);
    assert.ok(types.has("receipt_missing"));
    assert.ok(!types.has("chain_id_mismatch") && !types.has("code_hash_mismatch"));
    // Without receipts AND without pinned deployment data, the replacement is indistinguishable:
    const blind = await verifyRegistry({ publicClient: t2.pc, address: t2.c.address, abi: t2.c.abi,
      pinned: { chainId: t.pinned.chainId, codeHash: t.pinned.codeHash }, store: new Map([[versionKeyOf(reg(S, ZERO32, rec(1, 1, 1, { rewritten: true }))), rec(1, 1, 1, { rewritten: true })]]) });
    assert.ok(blind.ok, JSON.stringify(blind.findings));
  });
});
