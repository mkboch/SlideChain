// Verifier-held registrar policy (verifier-2.2.0) on LOCAL, PRIVATE Hardhat EDR chains; synthetic records only.
// Without `trustedRegistrars` the verifier only checks that events and storage agree on the registrar, so authorization rests on the
// contract's own allowlist, which the owner/operator controls. With it, every audited version must come from an address the verifier
// pinned independently. Unauthorized registrar substitution must be flagged in full and range mode, without affecting `complete`.
import { describe, it, before } from "node:test";
import assert from "node:assert/strict";
import { network } from "hardhat";
import { recordHash, slideKey, versionKeyOf, syntheticRecord, sha256Hex, ZERO32 } from "../lib/canonical.js";
import { verifyRegistry, VERIFIER_VERSION } from "../lib/verifier.js";

const D = (s) => sha256Hex(Buffer.from(s));
const DIG = { inputsDigest: D("inputs"), modelDigest: D("model"), promptDigest: D("prompt"), codeDigest: D("code") };
const types = (rep) => rep.findings.map((f) => f.type);
const S1 = slideKey("synthetic-course", 9, 1, "synthetic/model");
const S2 = slideKey("synthetic-course", 9, 2, "synthetic/model");

// Register a version of `r` under subject S after `parent`; returns [versionKey, record].
async function reg(c, pc, who, S, parent, r) {
  const g = { slideKey: S, parentKey: parent, recordHash: recordHash(r), ...DIG, kind: parent === ZERO32 ? 0 : 1, uri: `synthetic://${S.slice(2, 10)}` };
  await pc.waitForTransactionReceipt({ hash: await c.write.register([g], { account: who.account }) });
  return versionKeyOf(g);
}
const rec = (slide, v, kind) => ({ ...syntheticRecord(9, slide, v), commitments: DIG, kind });

describe(`verifier-held registrar policy (${VERIFIER_VERSION}, local only)`, async () => {
  let pc, c, owner, registrar, outsider, store, pinned, keys;
  before(async () => {
    const { viem } = await network.connect();
    [owner, registrar, outsider] = await viem.getWalletClients();
    pc = await viem.getPublicClient();
    c = await viem.deployContract("VersionedProvenanceRegistry", [[registrar.account.address]]);
    store = new Map(); keys = [];
    let p = ZERO32;
    for (const v of [1, 2]) { const r = rec(1, v, v === 1 ? "Initial" : "Revision"); p = await reg(c, pc, registrar, S1, p, r); store.set(p, r); keys.push(p); }
    const r = rec(2, 1, "Initial"); const k = await reg(c, pc, registrar, S2, ZERO32, r); store.set(k, r); keys.push(k);
    pinned = { chainId: await pc.getChainId() };
  });
  const audit = (extra = {}) => verifyRegistry({ publicClient: pc, address: c.address, abi: c.abi, pinned, store, ...extra });

  it("backward compatible: no policy behaves as 2.1.0 and says registrar trust rests on the contract allowlist", async () => {
    const rep = await audit();
    assert.ok(rep.ok && rep.complete, JSON.stringify(rep.findings));
    assert.equal(rep.trust.registrarPolicy, "contract_allowlist_only");
    assert.equal(rep.trust.trustedRegistrars, null);
    assert.deepEqual(rep.trust.registrarsObserved, [registrar.account.address.toLowerCase()]);
    // the pinned registrar (any letter case) passes under a verifier-held policy
    const pol = await audit({ trustedRegistrars: [registrar.account.address.toUpperCase().replace("0X", "0x")] });
    assert.ok(pol.ok && pol.complete, JSON.stringify(pol.findings));
    assert.equal(pol.trust.registrarPolicy, "verifier_held");
    assert.equal(pol.trust.trustedRegistrars, 1);
  });

  it("policy input: invalid addresses are rejected; an explicit empty policy trusts no registrar", async () => {
    await assert.rejects(audit({ trustedRegistrars: ["0x1234"] }), /invalid address/);
    await assert.rejects(audit({ trustedRegistrars: [42] }), /invalid address/);
    const rep = await audit({ trustedRegistrars: [] });
    assert.ok(!rep.ok && rep.complete);
    assert.deepEqual(types(rep), Array(keys.length).fill("registrar_not_trusted"));
  });

  it("operator allowlists a substitute registrar on-chain: accepted without a policy, flagged with one (full and range mode)", async () => {
    await pc.waitForTransactionReceipt({ hash: await c.write.setRegistrar([outsider.account.address, true], { account: owner.account }) });
    const r = rec(1, 3, "Revision");
    const k = await reg(c, pc, outsider, S1, keys[1], r);
    store.set(k, r);
    const none = await audit();
    assert.ok(none.ok && none.complete, "contract-allowlisted substitute passes when the verifier pins no registrar");
    assert.equal(none.trust.registrarsObserved.length, 2);
    const pol = await audit({ trustedRegistrars: [registrar.account.address] });
    assert.ok(!pol.ok && pol.complete, "authorization finding must not mark the history incomplete");
    assert.deepEqual(pol.findings.map((f) => [f.type, f.versionKey, f.registrar.toLowerCase()]),
      [["registrar_not_trusted", k, outsider.account.address.toLowerCase()]]);
    const snap = await pc.getBlockNumber();
    const rng = await audit({ mode: "range", pinned: { ...pinned, fromBlock: snap, toBlock: snap }, trustedRegistrars: [registrar.account.address] });
    assert.ok(!rng.ok && !rng.complete);
    assert.deepEqual(types(rng), ["registrar_not_trusted"]);
  });

  it("A6-style reset: same address and chainId, substituted registrar (A6a) flagged at K0; A6c and A6b distinguished", async () => {
    const pinnedRegistrar = registrar.account.address;
    // receipt held from the original chain (K1)
    const receipt = { versionKey: keys[1], recordHash: recordHash(store.get(keys[1])) };
    for (const variant of ["A6a", "A6b", "A6c"]) {
      const { viem } = await network.connect();   // the operator restarts the private chain
      const [, reg2, outsider2] = await viem.getWalletClients();
      const pc2 = await viem.getPublicClient();
      const who = variant === "A6b" ? reg2 : outsider2;
      const c2 = await viem.deployContract("VersionedProvenanceRegistry", [[who.account.address]]);
      assert.equal(c2.address.toLowerCase(), c.address.toLowerCase());   // same deployer nonce => same address
      assert.equal(await pc2.getChainId(), pinned.chainId);
      const st = new Map(); let p = ZERO32;
      for (const v of [1, 2]) { const r = { ...rec(1, v, v === 1 ? "Initial" : "Revision"), altered: true }; p = await reg(c2, pc2, who, S1, p, r); st.set(p, r); }
      const k0 = (policy) => verifyRegistry({ publicClient: pc2, address: c2.address, abi: c2.abi, pinned, store: st, trustedRegistrars: policy });
      const none = await k0(null);
      assert.ok(none.ok && none.complete, `${variant}: without a registrar policy the replacement history is internally consistent`);
      if (variant === "A6a") {
        const rep = await k0([pinnedRegistrar]);
        assert.ok(!rep.ok && rep.complete);
        assert.deepEqual(types(rep), ["registrar_not_trusted", "registrar_not_trusted"]);
      } else if (variant === "A6c") {   // verifier accepts the substituted registrar out-of-band: a trust-anchor failure, not detectable at K0
        assert.ok((await k0([pinnedRegistrar, outsider2.account.address])).ok);
      } else {                          // A6b: legitimate registrar key; only a prior receipt (K1) exposes the reset
        assert.ok((await k0([pinnedRegistrar])).ok);
        const k1 = await verifyRegistry({ publicClient: pc2, address: c2.address, abi: c2.abi, pinned, store: st, trustedRegistrars: [pinnedRegistrar], receipts: [receipt] });
        assert.deepEqual(types(k1), ["receipt_missing"]);
      }
    }
  });
});
