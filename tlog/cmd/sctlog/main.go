// sctlog: SlideChain semantic-provenance records on a Tessera transparency log (C2SP tlog-tiles, RFC 6962 Merkle tree,
// C2SP signed-note checkpoints), optionally cosigned by a C2SP tlog-witness, plus an independent verifier. LOCAL ONLY.
//
// Each log entry (leaf) is the canonical JSON of the same Registration the versioned registry stores (slideKey, parentKey,
// recordHash, four digests, kind, uri) plus its versionKey (keccak256(abi.encode(...)), as VersionedProvenanceRegistry.versionKeyOf),
// so both backends commit to byte-identical record commitments.
//
//	sctlog keygen  -origin O -priv F -pub F
//	sctlog append  -log DIR -priv F [-policy F] -leaves F.jsonl [-mode each|batch -batch N] [-cpdir DIR] -out F.json
//	sctlog verify  -log DIR -log-vkey K [-witness-vkey K -max-age D] [-prior CP] [-store ROOT] [-inventory F] [-served F]
//	               [-inclusion all|none] -out F.json
//
// The verifier trusts only what it is given on the command line (pinned log key; optionally a pinned witness key and a prior
// checkpoint). Everything read from the log directory is untrusted.
package main

import (
	"bufio"
	"bytes"
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"encoding/binary"
	"encoding/hex"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"time"

	"github.com/transparency-dev/formats/log"
	f_note "github.com/transparency-dev/formats/note"
	"github.com/transparency-dev/merkle/compact"
	"github.com/transparency-dev/merkle/proof"
	"github.com/transparency-dev/merkle/rfc6962"
	"github.com/transparency-dev/tessera"
	"github.com/transparency-dev/tessera/api"
	"github.com/transparency-dev/tessera/client"
	"github.com/transparency-dev/tessera/storage/posix"
	"golang.org/x/crypto/sha3"
	"golang.org/x/mod/sumdb/note"
	"k8s.io/klog/v2"
)

const LeafSchema = "slidechain-tlog-leaf-v1"

type Leaf struct {
	Schema       string `json:"schema"`
	SlideKey     string `json:"slideKey"`
	ParentKey    string `json:"parentKey"`
	RecordHash   string `json:"recordHash"`
	InputsDigest string `json:"inputsDigest"`
	ModelDigest  string `json:"modelDigest"`
	PromptDigest string `json:"promptDigest"`
	CodeDigest   string `json:"codeDigest"`
	Kind         int    `json:"kind"`
	URI          string `json:"uri"`
	VersionKey   string `json:"versionKey"`
}

func b32(s string) ([]byte, error) {
	b, err := hex.DecodeString(strings.TrimPrefix(s, "0x"))
	if err != nil || len(b) != 32 {
		return nil, fmt.Errorf("not a bytes32: %q", s)
	}
	return b, nil
}

// VersionKeyOf mirrors VersionedProvenanceRegistry.versionKeyOf: keccak256(abi.encode(slideKey, recordHash, parentKey, inputs,
// model, prompt, code, uint8 kind)); every argument is one 32-byte ABI word.
func VersionKeyOf(l Leaf) (string, error) {
	h := sha3.NewLegacyKeccak256()
	for _, s := range []string{l.SlideKey, l.RecordHash, l.ParentKey, l.InputsDigest, l.ModelDigest, l.PromptDigest, l.CodeDigest} {
		b, err := b32(s)
		if err != nil {
			return "", err
		}
		h.Write(b)
	}
	var k [32]byte
	k[31] = byte(l.Kind)
	h.Write(k[:])
	return "0x" + hex.EncodeToString(h.Sum(nil)), nil
}

// ---------------------------------------------------------------- keygen

func cmdKeygen(args []string) {
	fs := flag.NewFlagSet("keygen", flag.ExitOnError)
	origin := fs.String("origin", "", "log origin (signed-note key name)")
	priv := fs.String("priv", "", "private key output file (mode 0600)")
	pub := fs.String("pub", "", "verifier key output file")
	fs.Parse(args)
	skey, vkey, err := note.GenerateKey(rand.Reader, *origin)
	must(err)
	must(os.WriteFile(*priv, []byte(skey), 0o600))
	must(os.WriteFile(*pub, []byte(vkey), 0o644))
	fmt.Println(vkey)
}

// ---------------------------------------------------------------- append

type appendReport struct {
	Mode            string    `json:"mode"`
	N               int       `json:"n"`
	Batch           int       `json:"batch"`
	WallMs          float64   `json:"wall_ms"`
	SequencedMs     []float64 `json:"sequenced_ms"`          // Add -> index assigned (durably sequenced)
	PublishedMs     []float64 `json:"published_ms"`          // Add -> a checkpoint covering the entry is published (witnessed if fail-closed)
	FirstIndex      uint64    `json:"first_index"`
	LastIndex       uint64    `json:"last_index"`
	FinalCheckpoint string    `json:"final_checkpoint"`
	Witnessed       bool      `json:"witness_policy"`
	FailOpen        bool      `json:"fail_open"`
	CheckpointMs    int64     `json:"checkpoint_interval_ms"`
	BatchAgeMs      int64     `json:"batch_max_age_ms"`
	Error           string    `json:"error,omitempty"`
}

func cmdAppend(args []string) {
	fs := flag.NewFlagSet("append", flag.ExitOnError)
	dir := fs.String("log", "", "log directory")
	priv := fs.String("priv", "", "log signing key file")
	policy := fs.String("policy", "", "witness policy file (optional)")
	failOpen := fs.Bool("fail-open", false, "publish even if the witness policy is not met")
	leaves := fs.String("leaves", "", "JSONL file of canonical leaves")
	mode := fs.String("mode", "each", "each: await publication of every entry before the next; batch: add -batch entries, await the last")
	batch := fs.Int("batch", 50, "batch size for -mode batch")
	cpInt := fs.Duration("cp-interval", 100*time.Millisecond, "checkpoint interval")
	batchAge := fs.Duration("batch-age", 50*time.Millisecond, "sequencing batch max age")
	cpdir := fs.String("cpdir", "", "save every distinct published checkpoint here (observer copies)")
	out := fs.String("out", "", "report JSON")
	timeout := fs.Duration("timeout", 10*time.Minute, "overall timeout")
	fs.Parse(args)
	ctx, cancel := context.WithTimeout(context.Background(), *timeout)
	defer cancel()

	sk, err := os.ReadFile(*priv)
	must(err)
	s, err := note.NewSigner(strings.TrimSpace(string(sk)))
	must(err)
	drv, err := posix.New(ctx, posix.Config{Path: *dir})
	must(err)
	bs := uint(*batch)
	if *mode == "each" {
		bs = 1
	}
	opts := tessera.NewAppendOptions().WithCheckpointSigner(s).WithBatching(bs, *batchAge).WithCheckpointInterval(*cpInt)
	rep := appendReport{Mode: *mode, Batch: int(bs), FailOpen: *failOpen, CheckpointMs: cpInt.Milliseconds(), BatchAgeMs: batchAge.Milliseconds()}
	if *policy != "" {
		p, err := os.ReadFile(*policy)
		must(err)
		wg, err := tessera.NewWitnessGroupFromPolicy(p)
		must(err)
		opts.WithWitnesses(wg, &tessera.WitnessOptions{FailOpen: *failOpen, Timeout: 5 * time.Second})
		rep.Witnessed = true
	}
	app, shutdown, reader, err := tessera.NewAppender(ctx, drv, opts)
	must(err)
	aw := tessera.NewPublicationAwaiter(ctx, reader.ReadCheckpoint, 5*time.Millisecond)

	var entries [][]byte
	f, err := os.Open(*leaves)
	must(err)
	sc := bufio.NewScanner(f)
	sc.Buffer(make([]byte, 1<<20), 1<<24)
	for sc.Scan() {
		if b := bytes.TrimSpace(sc.Bytes()); len(b) > 0 {
			entries = append(entries, append([]byte(nil), b...))
		}
	}
	f.Close()
	rep.N = len(entries)
	lastCP := ""
	saveCP := func(cp []byte) {
		if *cpdir == "" || string(cp) == lastCP {
			return
		}
		lastCP = string(cp)
		_, size, _, err := parseCPUnsafe(cp)
		if err == nil {
			os.MkdirAll(*cpdir, 0o755)
			os.WriteFile(filepath.Join(*cpdir, fmt.Sprintf("cp_%08d.txt", size)), cp, 0o644)
		}
	}
	t0 := time.Now()
	for i := 0; i < len(entries); i += int(bs) {
		j := min(i+int(bs), len(entries))
		starts := make([]time.Time, j-i)
		futs := make([]tessera.IndexFuture, j-i)
		for k := i; k < j; k++ {
			starts[k-i] = time.Now()
			futs[k-i] = app.Add(ctx, tessera.NewEntry(entries[k]))
		}
		for k := range futs {
			idx, err := futs[k]()
			if err != nil {
				rep.Error = err.Error()
				break
			}
			rep.SequencedMs = append(rep.SequencedMs, ms(time.Since(starts[k])))
			if i == 0 && k == 0 {
				rep.FirstIndex = idx.Index
			}
			rep.LastIndex = idx.Index
		}
		if rep.Error != "" {
			break
		}
		for k := range futs {
			_, cp, err := aw.Await(ctx, futs[k])
			if err != nil {
				rep.Error = err.Error()
				break
			}
			rep.PublishedMs = append(rep.PublishedMs, ms(time.Since(starts[k])))
			saveCP(cp)
		}
		if rep.Error != "" {
			break
		}
	}
	rep.WallMs = ms(time.Since(t0))
	if cp, err := reader.ReadCheckpoint(ctx); err == nil {
		rep.FinalCheckpoint = string(cp)
	}
	sctx, scancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer scancel()
	if err := shutdown(sctx); err != nil && rep.Error == "" {
		rep.Error = "shutdown: " + err.Error()
	}
	writeJSON(*out, rep)
	if rep.Error != "" {
		fmt.Fprintln(os.Stderr, rep.Error)
		os.Exit(2)
	}
}

func parseCPUnsafe(cp []byte) (string, uint64, []byte, error) {
	lines := strings.SplitN(string(cp), "\n", 4)
	if len(lines) < 4 {
		return "", 0, nil, errors.New("short checkpoint")
	}
	var size uint64
	if _, err := fmt.Sscanf(lines[1], "%d", &size); err != nil {
		return "", 0, nil, err
	}
	root, err := base64.StdEncoding.DecodeString(lines[2])
	return lines[0], size, root, err
}

// ---------------------------------------------------------------- verify

type finding struct {
	Type   string `json:"type"`
	Detail string `json:"detail,omitempty"`
}

type verifyReport struct {
	OK          bool               `json:"ok"`
	Complete    bool               `json:"complete"`
	Trust       map[string]any     `json:"trust"`
	Size        uint64             `json:"size"`
	Subjects    int                `json:"subjects"`
	Leaves      int                `json:"leaves"`
	Inclusion   int                `json:"inclusion_proofs_verified"`
	Consistency string             `json:"consistency_vs_prior"`
	WitnessAgeS float64            `json:"witness_cosignature_age_s"`
	TimingsMs   map[string]float64 `json:"timings_ms"`
	Findings    []finding          `json:"findings"`
	Heads       map[string]string  `json:"-"`
}

type served struct {
	SlideKey   string `json:"slideKey"`
	VersionKey string `json:"versionKey"`
	Path       string `json:"path"` // empty => content unavailable
}

func cmdVerify(args []string) {
	fs := flag.NewFlagSet("verify", flag.ExitOnError)
	dir := fs.String("log", "", "log directory (untrusted)")
	logVkey := fs.String("log-vkey", "", "pinned log verifier key (K0)")
	witVkey := fs.String("witness-vkey", "", "pinned witness cosignature/v1 verifier key (K_witness; optional)")
	maxAge := fs.Duration("max-age", 0, "maximum age of the witness cosignature (0 = no freshness check)")
	prior := fs.String("prior", "", "checkpoint held from before (K1; optional)")
	storeRoot := fs.String("store", "", "off-chain store root for store:// URIs (optional; content not checked if empty)")
	inventory := fs.String("inventory", "", "JSON {slideKey: expectedVersionCount} (optional)")
	servedF := fs.String("served", "", "JSON {slideKey, versionKey, path}: what the store serves as latest (optional)")
	inclusion := fs.String("inclusion", "all", "all: per-leaf inclusion proof from tiles; none")
	out := fs.String("out", "", "report JSON")
	fs.Parse(args)
	rep := verify(*dir, *logVkey, *witVkey, *maxAge, *prior, *storeRoot, *inventory, *servedF, *inclusion == "all")
	writeJSON(*out, rep)
}

func verify(dir, logVkey, witVkey string, maxAge time.Duration, priorF, storeRoot, inventoryF, servedF string, inclusion bool) (rep verifyReport) {
	ctx := context.Background()
	rep = verifyReport{TimingsMs: map[string]float64{}, Findings: []finding{}, Heads: map[string]string{}}
	add := func(t, d string) { rep.Findings = append(rep.Findings, finding{t, d}) }
	rep.Trust = map[string]any{"log_key": "pinned", "witness": "none", "prior_checkpoint": priorF != "", "freshness_max_age_s": maxAge.Seconds(),
		"note": "single source of log files; witness independence is an assumption, see report"}
	incomplete := false
	defer func() {
		rep.OK = len(rep.Findings) == 0
		rep.Complete = !incomplete
	}()
	t := time.Now()
	lv, err := note.NewVerifier(strings.TrimSpace(logVkey))
	if err != nil {
		add("bad_pinned_log_key", err.Error())
		incomplete = true
		return rep
	}
	ff := client.FileFetcher{Root: dir}
	raw, err := ff.ReadCheckpoint(ctx)
	if err != nil {
		add("checkpoint_unavailable", err.Error())
		incomplete = true
		return rep
	}
	verifiers := []note.Verifier{lv}
	var wv note.Verifier
	if witVkey != "" {
		wv, err = f_note.NewVerifierForCosignatureV1(strings.TrimSpace(witVkey))
		if err != nil {
			add("bad_pinned_witness_key", err.Error())
			incomplete = true
			return rep
		}
		verifiers = append(verifiers, wv)
		rep.Trust["witness"] = "pinned cosignature/v1 key"
	}
	n, err := note.Open(raw, note.VerifierList(verifiers...))
	if err != nil {
		add("bad_signature", "checkpoint not signed by the pinned log key: "+err.Error())
		incomplete = true
		return rep
	}
	logSigned := false
	var witSig *note.Signature
	for i := range n.Sigs {
		if n.Sigs[i].Name == lv.Name() && n.Sigs[i].Hash == lv.KeyHash() {
			logSigned = true
		}
		if wv != nil && n.Sigs[i].Name == wv.Name() && n.Sigs[i].Hash == wv.KeyHash() {
			witSig = &n.Sigs[i]
		}
	}
	if !logSigned {
		add("bad_signature", "no valid signature by the pinned log key")
		incomplete = true
		return rep
	}
	cp := &log.Checkpoint{}
	if _, err := cp.Unmarshal([]byte(n.Text)); err != nil {
		add("checkpoint_malformed", err.Error())
		incomplete = true
		return rep
	}
	if cp.Origin != lv.Name() {
		add("origin_mismatch", cp.Origin)
	}
	if wv != nil {
		if witSig == nil {
			add("witness_cosignature_missing", "checkpoint lacks a valid cosignature by the pinned witness")
		} else if b, err := base64.StdEncoding.DecodeString(witSig.Base64); err == nil && len(b) >= 12 {
			ts := time.Unix(int64(binary.BigEndian.Uint64(b[4:12])), 0)
			rep.WitnessAgeS = time.Since(ts).Seconds()
			if maxAge > 0 && time.Since(ts) > maxAge {
				add("stale_checkpoint", fmt.Sprintf("witness cosignature age %.0fs > %.0fs", time.Since(ts).Seconds(), maxAge.Seconds()))
			}
		}
	}
	rep.Size = cp.Size
	rep.TimingsMs["checkpoint"] = ms(time.Since(t))

	// all entries; recompute the root over the leaf hashes (RFC 6962) and compare with the signed root
	t = time.Now()
	var leaves [][]byte
	for i := uint64(0); i < cp.Size; i += 256 {
		b, err := client.GetEntryBundle(ctx, ff.ReadEntryBundle, i/256, cp.Size)
		if err != nil {
			add("log_data_unavailable", fmt.Sprintf("entry bundle %d: %v", i/256, err))
			incomplete = true
			return rep
		}
		leaves = append(leaves, b.Entries...)
	}
	if uint64(len(leaves)) != cp.Size {
		add("log_data_unavailable", fmt.Sprintf("entries %d != size %d", len(leaves), cp.Size))
		incomplete = true
		return rep
	}
	rf := compact.RangeFactory{Hash: rfc6962.DefaultHasher.HashChildren}
	cr := rf.NewEmptyRange(0)
	for _, l := range leaves {
		must(cr.Append(rfc6962.DefaultHasher.HashLeaf(l), nil))
	}
	root, err := cr.GetRootHash(nil)
	if cp.Size == 0 {
		root = rfc6962.DefaultHasher.EmptyRoot()
	} else {
		must(err)
	}
	if !bytes.Equal(root, cp.Hash) {
		add("root_mismatch", "entries do not hash to the signed root")
		incomplete = true
	}
	rep.Leaves = len(leaves)
	rep.TimingsMs["entries_and_root"] = ms(time.Since(t))

	// per-leaf inclusion proofs from the (untrusted) tiles
	t = time.Now()
	if inclusion && cp.Size > 0 {
		pb, err := client.NewProofBuilder(ctx, cp.Size, ff.ReadTile)
		if err != nil {
			add("log_data_unavailable", "tiles: "+err.Error())
			incomplete = true
		} else {
			bad := 0
			for i, l := range leaves {
				p, err := pb.InclusionProof(ctx, uint64(i))
				if err == nil {
					err = proof.VerifyInclusion(rfc6962.DefaultHasher, uint64(i), cp.Size, rfc6962.DefaultHasher.HashLeaf(l), p, cp.Hash)
				}
				if err != nil {
					bad++
					if bad <= 3 {
						add("inclusion_proof_failed", fmt.Sprintf("index %d: %v", i, err))
					}
				} else {
					rep.Inclusion++
				}
			}
			if bad > 3 {
				add("inclusion_proof_failed", fmt.Sprintf("%d more", bad-3))
			}
		}
	}
	rep.TimingsMs["inclusion_proofs"] = ms(time.Since(t))

	// K1: append-only consistency with the checkpoint the verifier held before
	t = time.Now()
	rep.Consistency = "not_checked"
	if priorF != "" {
		pr, err := os.ReadFile(priorF)
		must(err)
		po, psize, proot, err := parseCPUnsafe(pr)
		must(err)
		switch {
		case po != cp.Origin:
			rep.Consistency = "origin_differs"
			add("fork_vs_checkpoint", "prior checkpoint origin "+po)
		case psize > cp.Size:
			rep.Consistency = "rollback"
			add("rollback_vs_checkpoint", fmt.Sprintf("current size %d < prior size %d", cp.Size, psize))
		default:
			pb, err := client.NewProofBuilder(ctx, cp.Size, ff.ReadTile)
			var cproof [][]byte
			if err == nil {
				cproof, err = pb.ConsistencyProof(ctx, psize, cp.Size)
			}
			if err == nil {
				err = proof.VerifyConsistency(rfc6962.DefaultHasher, psize, cp.Size, cproof, proot, cp.Hash)
			}
			if err != nil {
				rep.Consistency = "inconsistent"
				add("fork_vs_checkpoint", err.Error())
			} else {
				rep.Consistency = "consistent"
			}
		}
	}
	rep.TimingsMs["consistency"] = ms(time.Since(t))

	// subject histories from the leaves: version keys, parent links, content
	t = time.Now()
	type ver struct {
		l   Leaf
		idx int
	}
	bySubj := map[string][]ver{}
	seen := map[string]bool{}
	for i, raw := range leaves {
		var l Leaf
		if err := json.Unmarshal(raw, &l); err != nil || l.Schema != LeafSchema {
			add("leaf_malformed", fmt.Sprintf("index %d", i))
			continue
		}
		k, err := VersionKeyOf(l)
		if err != nil || k != l.VersionKey {
			add("version_key_mismatch", fmt.Sprintf("index %d", i))
			continue
		}
		if seen[k] {
			add("duplicate_version", k)
		}
		seen[k] = true
		bySubj[l.SlideKey] = append(bySubj[l.SlideKey], ver{l, i})
	}
	zero := "0x" + strings.Repeat("00", 32)
	contentBad, contentMissing := 0, 0
	for s, vs := range bySubj {
		parent := zero
		for _, v := range vs {
			if v.l.ParentKey != parent {
				add("parent_link_broken", fmt.Sprintf("index %d: subject history forks or skips (a log does not prevent this; it records it)", v.idx))
			}
			if (parent == zero) != (v.l.Kind == 0 || v.l.Kind == 4) {
				add("invalid_kind", fmt.Sprintf("index %d", v.idx))
			}
			parent = v.l.VersionKey
			if storeRoot != "" {
				p, ok := strings.CutPrefix(v.l.URI, "store://")
				b, err := os.ReadFile(filepath.Join(storeRoot, p))
				switch {
				case !ok || err != nil:
					contentMissing++
				case "0x"+hex.EncodeToString(sha256sum(b)) != v.l.RecordHash:
					contentBad++
				}
			}
		}
		rep.Heads[s] = parent
	}
	if contentMissing > 0 {
		add("content_missing", fmt.Sprintf("%d versions", contentMissing))
	}
	if contentBad > 0 {
		add("record_hash_mismatch", fmt.Sprintf("%d versions", contentBad))
	}
	rep.Subjects = len(bySubj)
	if inventoryF != "" {
		var inv map[string]int
		b, err := os.ReadFile(inventoryF)
		must(err)
		must(json.Unmarshal(b, &inv))
		missing, wrong, extra := 0, 0, 0
		for s, c := range inv {
			if len(bySubj[s]) == 0 {
				missing++
			} else if len(bySubj[s]) != c {
				wrong++
			}
		}
		for s := range bySubj {
			if _, ok := inv[s]; !ok {
				extra++
			}
		}
		if missing > 0 {
			add("expected_subject_missing", fmt.Sprint(missing))
			incomplete = true
		}
		if wrong > 0 {
			add("expected_version_count_mismatch", fmt.Sprint(wrong))
			incomplete = true
		}
		if extra > 0 {
			add("unexpected_subject", fmt.Sprint(extra))
		}
	}
	// what the off-chain store serves as the latest version of one subject
	if servedF != "" {
		var sv served
		b, err := os.ReadFile(servedF)
		must(err)
		must(json.Unmarshal(b, &sv))
		var inLog *Leaf
		for _, v := range bySubj[sv.SlideKey] {
			if v.l.VersionKey == sv.VersionKey {
				l := v.l
				inLog = &l
			}
		}
		switch {
		case sv.Path == "":
			add("content_unavailable", "served latest version has no bytes")
		case inLog == nil:
			add("hash_not_committed", "served version is not in the log")
		default:
			c, err := os.ReadFile(sv.Path)
			if err != nil {
				add("content_unavailable", err.Error())
			} else if "0x"+hex.EncodeToString(sha256sum(c)) != inLog.RecordHash {
				add("hash_not_committed", "served bytes do not hash to the logged recordHash")
			} else if rep.Heads[sv.SlideKey] != sv.VersionKey {
				add("not_current_head", "a later version of this subject is in the log")
			}
		}
	}
	rep.TimingsMs["histories_and_content"] = ms(time.Since(t))
	sort.Slice(rep.Findings, func(i, j int) bool { return rep.Findings[i].Type < rep.Findings[j].Type })
	return rep
}

// ---------------------------------------------------------------- helpers

func sha256sum(b []byte) []byte { h := sha256.Sum256(b); return h[:] }
func ms(d time.Duration) float64 { return float64(d.Microseconds()) / 1000 }
func must(err error) {
	if err != nil {
		fmt.Fprintln(os.Stderr, "fatal:", err)
		os.Exit(1)
	}
}
func writeJSON(path string, v any) {
	b, err := json.MarshalIndent(v, "", " ")
	must(err)
	if path == "" || path == "-" {
		os.Stdout.Write(append(b, '\n'))
		return
	}
	must(os.WriteFile(path, b, 0o644))
}

var _ = api.EntryBundle{}

func main() {
	klog.InitFlags(nil)
	flag.Set("logtostderr", "true")
	flag.Set("v", "0")
	if len(os.Args) < 2 {
		fmt.Fprintln(os.Stderr, "usage: sctlog keygen|append|verify ...")
		os.Exit(2)
	}
	switch os.Args[1] {
	case "keygen":
		cmdKeygen(os.Args[2:])
	case "append":
		cmdAppend(os.Args[2:])
	case "verify":
		cmdVerify(os.Args[2:])
	default:
		fmt.Fprintln(os.Stderr, "unknown command", os.Args[1])
		os.Exit(2)
	}
}
