package main

// Independent tests for the transparency-log verifier: version-key mirror of the registry, Merkle root and inclusion checks against
// tampered entry bundles, consistency against a held checkpoint (append, rollback, fork), witness cosignature presence, and
// incomplete/unavailable log data. Logs are built in-process with Tessera's POSIX driver (no witness unless stated).

import (
	"context"
	"crypto/rand"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	f_note "github.com/transparency-dev/formats/note"
	"github.com/transparency-dev/tessera"
	"github.com/transparency-dev/tessera/storage/posix"
	"golang.org/x/mod/sumdb/note"
)

func TestVersionKeyMatchesRegistry(t *testing.T) {
	// vector produced by chain/lib/canonical.js versionKeyOf (mirror of VersionedProvenanceRegistry.versionKeyOf)
	v := `{"slideKey":"0xd17c8cd27176fdbda7a68f2b9f52cba916c43cc7a9edb5330314b63351bca525","parentKey":"0x0000000000000000000000000000000000000000000000000000000000000000","recordHash":"0x454349e422f05297191ead13e21d3db520e5abef52055e4964b82fb213f593a1","inputsDigest":"0xde7d1b721a1e0632b7cf04edf5032c8ecffa9f9a08492152b926f1a5a7e765d7","modelDigest":"0x62c66a7a5dd70c3146618063c344e531e6d4b59e379808443ce962b3abd63c5a","promptDigest":"0x148de9c5a7a44d19e56cd9ae1a554bf67847afb0c58f6e12fa29ac7ddfca9940","codeDigest":"0x2e7d2c03a9507ae265ecf5b5356885a53393a2029d241394997265a1a25aefc6","kind":2,"uri":"x","versionKey":"0xb2b44560080c80d8fc38d46421712a3068b8bd48a33900d9b6540d46cec3a494"}`
	var l Leaf
	if err := json.Unmarshal([]byte(v), &l); err != nil {
		t.Fatal(err)
	}
	k, err := VersionKeyOf(l)
	if err != nil || k != l.VersionKey {
		t.Fatalf("versionKey %s != registry %s (%v)", k, l.VersionKey, err)
	}
	l.Kind = 1
	if k2, _ := VersionKeyOf(l); k2 == l.VersionKey {
		t.Fatal("kind must be bound into the key")
	}
}

// test fixture: a log of n synthetic leaves forming one subject history per 2 entries
type fixture struct {
	dir, vkey, skey string
	leaves          []Leaf
}

func leafAt(i int, parent string) Leaf {
	h := func(s string) string { return "0x" + strings.Repeat(s, 64)[:64] }
	l := Leaf{Schema: LeafSchema, SlideKey: "0x" + strings.Repeat("0", 62) + string("0123456789abcdef"[i/2%16]) + string("0123456789abcdef"[i/32%16]),
		ParentKey: parent, RecordHash: h(string("0123456789abcdef"[i%16])), InputsDigest: h("1"), ModelDigest: h("2"),
		PromptDigest: h("3"), CodeDigest: h("4"), URI: "synthetic://x"}
	if parent != "0x"+strings.Repeat("00", 32) {
		l.Kind = 1
	}
	l.VersionKey, _ = VersionKeyOf(l)
	return l
}

func appendLeaves(t *testing.T, dir, skey string, ls []Leaf) {
	t.Helper()
	ctx, cancel := context.WithTimeout(context.Background(), time.Minute)
	defer cancel()
	s, err := note.NewSigner(skey)
	if err != nil {
		t.Fatal(err)
	}
	drv, err := posix.New(ctx, posix.Config{Path: dir})
	if err != nil {
		t.Fatal(err)
	}
	app, shutdown, r, err := tessera.NewAppender(ctx, drv, tessera.NewAppendOptions().WithCheckpointSigner(s).
		WithBatching(uint(len(ls)), 20*time.Millisecond).WithCheckpointInterval(100*time.Millisecond))
	if err != nil {
		t.Fatal(err)
	}
	aw := tessera.NewPublicationAwaiter(ctx, r.ReadCheckpoint, 5*time.Millisecond)
	var fs []tessera.IndexFuture
	for _, l := range ls {
		b, _ := json.Marshal(l)
		fs = append(fs, app.Add(ctx, tessera.NewEntry(b)))
	}
	for _, f := range fs {
		if _, _, err := aw.Await(ctx, f); err != nil {
			t.Fatal(err)
		}
	}
	if err := shutdown(ctx); err != nil {
		t.Fatal(err)
	}
}

func newFixture(t *testing.T, n int) fixture {
	t.Helper()
	skey, vkey, err := note.GenerateKey(rand.Reader, "test.local/log")
	if err != nil {
		t.Fatal(err)
	}
	f := fixture{dir: t.TempDir(), vkey: vkey, skey: skey}
	zero := "0x" + strings.Repeat("00", 32)
	heads := map[string]string{}
	for i := 0; i < n; i++ {
		l := leafAt(i, zero)
		if p, ok := heads[l.SlideKey]; ok {
			l = leafAt(i, p)
		}
		heads[l.SlideKey] = l.VersionKey
		f.leaves = append(f.leaves, l)
	}
	appendLeaves(t, f.dir, skey, f.leaves)
	return f
}

func types(r verifyReport) map[string]bool {
	m := map[string]bool{}
	for _, f := range r.Findings {
		m[f.Type] = true
	}
	return m
}

func TestHonestLogVerifies(t *testing.T) {
	f := newFixture(t, 300) // > one 256-entry bundle: exercises full + partial bundles and tile proofs
	r := verify(f.dir, f.vkey, "", 0, "", "", "", "", true)
	if !r.OK || !r.Complete || r.Inclusion != 300 || r.Size != 300 {
		t.Fatalf("honest log: %+v", r)
	}
}

func TestWrongKeyIsBadSignature(t *testing.T) {
	f := newFixture(t, 4)
	_, other, _ := note.GenerateKey(rand.Reader, "test.local/log") // same origin name, different key
	if r := verify(f.dir, other, "", 0, "", "", "", "", true); !types(r)["bad_signature"] || r.Complete {
		t.Fatalf("want bad_signature: %+v", r.Findings)
	}
}

func TestTamperedEntryBundleBreaksRootAndInclusion(t *testing.T) {
	f := newFixture(t, 10)
	var p string
	filepath.Walk(filepath.Join(f.dir, "tile", "entries"), func(path string, info os.FileInfo, err error) error {
		if err == nil && !info.IsDir() {
			p = path
		}
		return nil
	})
	b, _ := os.ReadFile(p)
	i := strings.Index(string(b), f.leaves[3].RecordHash)
	if i < 0 {
		t.Fatal("leaf not found in bundle")
	}
	b[i+5] ^= 1 // flip one bit inside one leaf
	os.WriteFile(p, b, 0o644)
	r := verify(f.dir, f.vkey, "", 0, "", "", "", "", true)
	if !types(r)["root_mismatch"] || !types(r)["inclusion_proof_failed"] {
		t.Fatalf("want root_mismatch + inclusion_proof_failed: %+v", r.Findings)
	}
}

func TestConsistencyAppendRollbackFork(t *testing.T) {
	f := newFixture(t, 6)
	prior := filepath.Join(t.TempDir(), "cp.txt")
	cp, _ := os.ReadFile(filepath.Join(f.dir, "checkpoint"))
	os.WriteFile(prior, cp, 0o644)
	// honest append: consistent
	zero := "0x" + strings.Repeat("00", 32)
	appendLeaves(t, f.dir, f.skey, []Leaf{leafAt(100, zero), leafAt(102, zero)})
	if r := verify(f.dir, f.vkey, "", 0, prior, "", "", "", false); r.Consistency != "consistent" || !r.OK {
		t.Fatalf("append should be consistent: %s %+v", r.Consistency, r.Findings)
	}
	// rollback: a held checkpoint larger than what is served
	big := filepath.Join(t.TempDir(), "big.txt")
	cp2, _ := os.ReadFile(filepath.Join(f.dir, "checkpoint"))
	os.WriteFile(big, cp2, 0o644)
	g := newFixture(t, 6)
	os.RemoveAll(f.dir)
	os.Rename(g.dir, f.dir)
	if r := verify(f.dir, g.vkey, "", 0, big, "", "", "", false); !types(r)["rollback_vs_checkpoint"] && !types(r)["fork_vs_checkpoint"] {
		t.Fatalf("want rollback/fork: %+v", r.Findings)
	}
	// fork: same key and size, different content
	h := fixture{dir: t.TempDir(), vkey: f.vkey, skey: f.skey}
	alt := append([]Leaf{}, f.leaves...)
	alt[5] = leafAt(15, alt[5].ParentKey)
	appendLeaves(t, h.dir, f.skey, alt)
	if r := verify(h.dir, f.vkey, "", 0, prior, "", "", "", false); !types(r)["fork_vs_checkpoint"] {
		t.Fatalf("want fork_vs_checkpoint: %+v", r.Findings)
	}
}

func TestMissingWitnessCosignature(t *testing.T) {
	f := newFixture(t, 3)
	_, wvkey, err := generateCosignatureVkey()
	if err != nil {
		t.Skip("cannot build a cosignature/v1 key in-process:", err)
	}
	if r := verify(f.dir, f.vkey, wvkey, 0, "", "", "", "", false); !types(r)["witness_cosignature_missing"] {
		t.Fatalf("want witness_cosignature_missing: %+v", r.Findings)
	}
}

func TestIncompleteOrUnavailableLogData(t *testing.T) {
	f := newFixture(t, 300)
	// truncate the full first entry bundle (incomplete response)
	p := filepath.Join(f.dir, "tile", "entries", "000")
	b, err := os.ReadFile(p)
	if err != nil {
		t.Fatal(err)
	}
	os.WriteFile(p, b[:len(b)/2], 0o644)
	if r := verify(f.dir, f.vkey, "", 0, "", "", "", "", true); r.OK || r.Complete {
		t.Fatalf("truncated bundle must fail and be incomplete: %+v", r.Findings)
	}
	os.Remove(p)
	if r := verify(f.dir, f.vkey, "", 0, "", "", "", "", true); !types(r)["log_data_unavailable"] {
		t.Fatalf("want log_data_unavailable: %+v", r.Findings)
	}
}

func TestBrokenParentLinkRecorded(t *testing.T) {
	skey, vkey, _ := note.GenerateKey(rand.Reader, "test.local/log")
	dir := t.TempDir()
	zero := "0x" + strings.Repeat("00", 32)
	a := leafAt(0, zero)
	b := leafAt(2, zero) // different subject
	c := leafAt(1, b.VersionKey)
	c.SlideKey = a.SlideKey // claims subject a but links to b: a fork the log accepts and the verifier must report
	c.VersionKey, _ = VersionKeyOf(c)
	appendLeaves(t, dir, skey, []Leaf{a, b, c})
	if r := verify(dir, vkey, "", 0, "", "", "", "", true); !types(r)["parent_link_broken"] {
		t.Fatalf("want parent_link_broken: %+v", r.Findings)
	}
}

func generateCosignatureVkey() (string, string, error) { return note.GenerateKey(rand.Reader, "test.local/witness") }

func TestWitnessCosignaturePresentAndFreshness(t *testing.T) {
	f := newFixture(t, 3)
	wskey, wvkey, _ := generateCosignatureVkey()
	cs, err := f_note.NewSignerForCosignatureV1(wskey)
	if err != nil {
		t.Fatal(err)
	}
	ls, _ := note.NewSigner(f.skey)
	raw, _ := os.ReadFile(filepath.Join(f.dir, "checkpoint"))
	body := strings.SplitN(string(raw), "\n\n", 2)[0] + "\n"
	signed, err := note.Sign(&note.Note{Text: body}, ls, cs)
	if err != nil {
		t.Fatal(err)
	}
	os.WriteFile(filepath.Join(f.dir, "checkpoint"), signed, 0o644)
	if r := verify(f.dir, f.vkey, wvkey, 0, "", "", "", "", false); !r.OK {
		t.Fatalf("cosigned checkpoint should verify: %+v", r.Findings)
	}
	time.Sleep(2100 * time.Millisecond)
	if r := verify(f.dir, f.vkey, wvkey, time.Second, "", "", "", "", false); !types(r)["stale_checkpoint"] {
		t.Fatalf("want stale_checkpoint: %+v", r.Findings)
	}
}

func TestLeafWithWrongVersionKey(t *testing.T) {
	skey, vkey, _ := note.GenerateKey(rand.Reader, "test.local/log")
	dir := t.TempDir()
	a := leafAt(0, "0x"+strings.Repeat("00", 32))
	a.VersionKey = "0x" + strings.Repeat("ab", 32) // claims a key that does not bind its commitments
	appendLeaves(t, dir, skey, []Leaf{a})
	if r := verify(dir, vkey, "", 0, "", "", "", "", true); !types(r)["version_key_mismatch"] {
		t.Fatalf("want version_key_mismatch: %+v", r.Findings)
	}
}
