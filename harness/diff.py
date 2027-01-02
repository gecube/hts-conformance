"""Differential harness: runs every command of spec/commands.tsv on the corpus with the oracle (C samtools) and with
each port, and compares them as the spec says.

Usage: python3 -I harness/diff.py [--impl rs,go | --impl NAME=PATH,...] [--case REGEX] [--file REGEX] [--slice N]
                                  [--jobs N] [--timeout S] [--max-files N] [--shard I/N] [--list] [--bench] [--quiet]
Ports are found in sibling checkouts, ../samtools-rs/target/release/samtools (rs) and ../samtools-go/bin/samtools (go),
or at SAMTOOLS_RS / SAMTOOLS_GO. `--impl NAME=PATH` tests any other samtools-compatible binary under that name.
`--shard I/N` runs every N-th input from the I-th, so that N CI jobs split one run between them.
Failures go to harness/out/failures/<impl>/<case>/<kind>_<input>.txt (command, exit codes, a diff); a summary to harness/out/summary-<impls>.json.
Progress goes to stderr: on a terminal one line redrawn in place, elsewhere (a CI log) a line every 30 s; each
unexpected failure is named as it happens. The table at the end goes to stdout. `--quiet` drops the progress and
the table's passing rows, leaving the FAIL lines, the rows with unexpected failures and the total (for logs read
by an agent).
"""
import argparse
import concurrent.futures as cf
import difflib
import filecmp
import hashlib
import json
import os
import random
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# CRAM: htslib looks a reference up by its MD5 in REF_CACHE and REF_PATH, whose default is EBI's server. Every run
# looks only here (a folder that does not exist), so nothing is fetched and every implementation sees the same.
os.environ["REF_PATH"] = os.environ["REF_CACHE"] = os.path.join(ROOT, "corpus/no-ref-path/%s")
ORACLE = os.path.join(ROOT, "oracle/prefix/bin/samtools")
ORACLE_BCF = os.path.join(ROOT, "oracle/prefix/bin/bcftools")
# Tools a pipeline stage may name first (slice 4: bcftools, slice 7: minibwa); each implementation keeps them side by
# side.
TOOLS = ("samtools", "bcftools", "minibwa")
SIBLINGS = os.path.dirname(ROOT)
IMPLS = {
    "rs": os.environ.get("SAMTOOLS_RS", os.path.join(SIBLINGS, "samtools-rs/target/release/samtools")),
    "go": os.environ.get("SAMTOOLS_GO", os.path.join(SIBLINGS, "samtools-go/bin/samtools")),
}
OUT = os.path.join(ROOT, "harness/out")
# A copy that costs no space where the filesystem can clone it (APFS on macOS; btrfs/XFS on Linux).
CLONE = ["cp", "-c"] if sys.platform == "darwin" else ["cp", "--reflink=auto"]
# ru_maxrss is in bytes on macOS and in KiB on Linux.
RSS_UNIT = 1 if sys.platform == "darwin" else 1024


def load_spec():
    cases = []
    with open(os.path.join(ROOT, "spec/commands.tsv")) as f:
        for line in f:
            if line.startswith("#") or not line.strip():
                continue
            cid, sl, inputs, compare, args = line.rstrip("\n").split("\t")
            cases.append(dict(id=cid, slice=int(sl), inputs=inputs, compare=compare, args=args))
    return cases


def load_known():
    """spec/known.tsv: (case, input) pairs where the oracle's own output is not a reference (KNOWN_DISCREPANCIES.md).
    A mismatch there is counted as known, not as a failure; a match is counted as a pass."""
    known = {}
    path = os.path.join(ROOT, "spec/known.tsv")
    if os.path.exists(path):
        with open(path) as f:
            for line in f:
                if line.startswith("#") or not line.strip():
                    continue
                cid, iid, why = line.rstrip("\n").split("\t", 2)
                if why.startswith("expect "):  # an expected output, not a tolerated mismatch (EXPECT)
                    EXPECT[(cid, iid)] = why
                else:
                    known[(cid, iid)] = why
    return known


# spec/known.tsv rows whose reason starts "expect": the port must match the oracle's output as that rule rewrites it
# (expect_htslib_2240, expect_mb_map_usage, serial_args); input "*" stands for every input of the case. A match is a
# pass, a mismatch a failure.
EXPECT = {}


def load_manifest():
    rows = []
    with open(os.path.join(ROOT, "corpus/data/manifest.tsv")) as f:
        next(f)
        for line in f:
            name, path, kind, indexed, *rest = line.rstrip("\n").split("\t")
            rows.append(dict(name=name, path=path, kind=kind, indexed=indexed == "1", path2=(rest or [""])[0]))
    return rows


def inputs_for(case, manifest):
    if "," in case["inputs"]:  # a union of sets, in the order given
        seen, out = set(), []
        for sel in case["inputs"].split(","):
            for m in inputs_for(dict(case, inputs=sel), manifest):
                if m["path"] not in seen:
                    seen.add(m["path"])
                    out.append(m)
        return out
    sel = case["inputs"]
    bams = ("up", "sorted", "synth", "pe", "md")
    if sel == "once":  # one run; the command names its own inputs ({data})
        return [dict(name="once", path=os.devnull, kind="once", indexed=False, path2="")]
    if sel in ("pe", "md", "pebig", "mdbig", "fastq", "fqpair"):
        return [m for m in manifest if m["kind"] == sel]
    if sel == "all":
        return [m for m in manifest if m["kind"] in bams]
    if sel == "every":
        return [m for m in manifest if m["kind"] in bams + ("bad",)]
    if sel == "bad":
        return [m for m in manifest if m["kind"] == "bad"]
    if sel == "indexed":
        return [m for m in manifest if m["kind"] in bams and m["indexed"]]
    if sel == "synth":
        return [m for m in manifest if m["kind"] == "synth"]
    if sel == "lanes":
        return [m for m in manifest if m["kind"] == "lanes"]
    if sel in ("vcf", "vcfidx", "vcfbad", "vcfpair", "vcfsynth"):
        return [m for m in manifest if m["kind"] == sel]
    if sel == "vcfall":  # every VCF/BCF the oracle reads, indexed or not
        return [m for m in manifest if m["kind"] in ("vcf", "vcfidx", "vcfsynth")]
    if sel == "vcfevery":
        return [m for m in manifest if m["kind"] in ("vcf", "vcfidx", "vcfsynth", "vcfbad")]
    if sel == "mp":  # slice 5: a BAM with its reference (path2, {ref})
        return [m for m in manifest if m["kind"] == "mp"]
    if sel == "mpsynth":  # the synthetic sample (male and female) only
        return [m for m in manifest if m["kind"] == "mp" and m["name"].startswith("mp_synth_")]
    if sel == "cram":  # slice 6: each CRAM with the reference it was written against ({ref})
        return [m for m in manifest if m["kind"] == "cram" and m["path2"]]
    if sel == "cramself":  # CRAMs that decode without a reference: no_ref, embed_ref, the multi-ref set
        return [m for m in manifest if m["kind"] == "cram" and (not m["path2"] or ".embed" in m["name"])]
    if sel == "cramidx":  # indexed (.crai), with their reference
        return [m for m in manifest if m["kind"] in ("cram", "crammp") and m["indexed"] and m["path2"]]
    if sel == "crammp":  # slice 5's BAMs as CRAM, with their reference
        return [m for m in manifest if m["kind"] == "crammp"]
    if sel in ("crampe", "crammd"):  # slice 3's pe/ and md/ BAMs as CRAM without a reference
        return [m for m in manifest if m["kind"] == sel]
    if sel in ("mbref", "mbpe", "mbse", "mbil", "mbbad"):  # slice 7: FASTA to index; reads with the index ({ref})
        return [m for m in manifest if m["kind"] == sel]
    if sel in ("noeof", "cramnoeof"):  # BAM, and CRAM cut at a container boundary, without the EOF block; indexed
        return [m for m in manifest if m["kind"] == sel]
    if sel == "noeofref":  # the BAM without its EOF block that has a reference ({ref}), for mpileup
        return [m for m in manifest if m["kind"] == "noeof" and m["path2"]]
    if sel in ("sam", "samgz", "sambad", "mpsam"):  # SAM text: plain, BGZF, malformed; mp/ as BGZF SAM ({ref})
        return [m for m in manifest if m["kind"] == sel]
    if sel == "samall":  # every well-formed SAM, plain and BGZF
        return [m for m in manifest if m["kind"] in ("sam", "samgz")]
    if sel == "samidx":  # BGZF SAM with the oracle's .bai
        return [m for m in manifest if m["kind"] == "samgz" and m["indexed"]]
    if sel == "samsynth":  # synth/small.bam as plain and BGZF SAM
        return [m for m in manifest if m["kind"] in ("sam", "samgz") and m["name"].endswith("synth_small")]
    if sel == "cramhdr":  # CRAMs whose file definition or header container is damaged (cramhdr_inputs)
        return cramhdr_inputs(manifest)
    if sel == "cramcut":  # CRAMs cut inside a container: its header, compression header, a slice (cramcut_inputs)
        return cramcut_inputs(manifest)
    if sel == "hdrtext":  # damaged SAM header text as CRAM 2.1, CRAM 3.1, BAM and SAM (hdrtext_inputs)
        return hdrtext_inputs(manifest)
    if sel == "tidrange":  # BAMs with a record whose tid or mtid is past the targets or below -1 (tidrange_inputs)
        return tidrange_inputs(manifest)
    if sel == "samchunk":  # SAM over many of htslib's threaded-reader chunks: a bad line deep in, a last line cut
        return samchunk_inputs()  # at a chunk's end (samchunk_inputs)
    if sel == "samchunkbad":  # the bad-line ones only
        return [m for m in samchunk_inputs() if "_bad." in m["name"]]
    if sel in ("csi", "csimp", "csibad", "csitext"):  # BAMs whose only index is a CSI (csi_inputs)
        return csi_inputs(sel, manifest)
    if sel in IDXEDGE_SETS:  # what an index can refuse, and contigs past 2^29 and 2^32 (idxedge_inputs)
        return [m for m in idxedge_inputs() if re.search(IDXEDGE_SETS[sel], m["name"])]
    if sel in CUT:  # BGZF data cut inside a block, as found or derived (cut_inputs)
        return cut_inputs(sel, manifest)
    if sel == "fasta":
        return [m for m in manifest if m["kind"] == "fasta"]
    if sel == "fasta_indexed":
        return [m for m in manifest if m["kind"] == "fasta" and m["indexed"]]
    raise SystemExit(f"unknown input set {sel}")


# Inputs cut inside a BGZF block: (manifest name, how). None: the file as it is (already cut); "half": its first half,
# which ends inside a block's data; "header": ten bytes into the block that holds the middle, inside its header.
CUT = {
    "cut": [("bad_half", None), ("pe_small", "half"), ("md_small", "half"), ("md_small", "header")],
    "cutsam": [("samgz_synth_small", "half"), ("samgz_synth_small", "header")],
    "cutvcf": [("vcfbad_half.vcf.gz", None), ("vcfbad_half.bcf", None), ("vcfidx_synth_big.vcf.gz", "header"),
               ("vcfidx_synth_big.bcf", "header")],
}
CUT["cutvcfgz"] = [c for c in CUT["cutvcf"] if c[0].endswith(".vcf.gz")]


def cut_inputs(sel, manifest):
    """The rows of a CUT set; a derived file is written once under harness/out/cut and read by every implementation."""
    by_name = {m["name"]: m for m in manifest}
    out = []
    for name, how in CUT[sel]:
        m = by_name[name]
        if how is None:
            out.append(dict(m, kind=sel))
            continue
        base = os.path.basename(m["path"])
        path = os.path.join(OUT, "cut", f"{how}_{m['kind']}_{base}")
        if not os.path.exists(path):
            with open(m["path"], "rb") as f:
                data = f.read()
            end = len(data) // 2
            if how == "header":
                off = 0
                while off + 18 <= len(data) and off + int.from_bytes(data[off + 16:off + 18], "little") + 1 <= end:
                    off += int.from_bytes(data[off + 16:off + 18], "little") + 1
                end = off + 10
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path + ".part", "wb") as f:
                f.write(data[:end])
            os.replace(path + ".part", path)
        out.append(dict(name=f"{how}_{name}", path=path, kind=sel, indexed=False, path2=""))
    return out


# BAMs with a CSI and no BAI, written once under harness/out/csi: links to the corpus's indexed BAMs with an index of the
# oracle's, its bins of 2^14 bases or smaller or larger (more or fewer levels), and a BAM whose contig is too long for a
# BAI. The name does not decide the format: one BAI is named .csi and one CSI .bai. csimp: the BAMs with a reference
# ({ref}). csibad: a CSI cut inside its BGZF block, one cut and not compressed, and an empty one; csitext: one that is
# text. What htslib prints for csibad ends in whatever errno was left (as in htslib#2240), so only its stdout, files and
# exit status count.
CSI_SHIFTS = [14, 9, 14, 17, 5, 20]
# Reads past the contig's length in the header, which decides a CSI's levels: smaller bins cannot hold them.
CSI_PAST_END = ("htslib-1.25__test__embed_del",)


def _csi_big_sam():
    """5,000 reads over a 2 Gb contig, some of them spliced over 60 kb, and a few on a short one and unplaced."""
    seq, qual = "ACGT" * 10, "I" * 40
    out = ["@HD\tVN:1.6\tSO:coordinate", "@SQ\tSN:chr1\tLN:2000000000", "@SQ\tSN:chr2\tLN:1000", "@SQ\tSN:chr3\tLN:900000000"]
    for i in range(5000):
        cigar = "20M60000N20M" if i % 7 == 0 else "40M"
        out.append(f"r{i}\t{16 * (i % 2)}\tchr1\t{i * 399983 + 1}\t{i % 61}\t{cigar}\t*\t0\t0\t{seq}\t{qual}")
    out += [f"s{i}\t0\tchr2\t{i * 9 + 1}\t60\t40M\t*\t0\t0\t{seq}\t{qual}" for i in range(100)]
    out += [f"u{i}\t4\t*\t0\t0\t*\t*\t0\t0\t{seq}\t{qual}" for i in range(5)]
    return "\n".join(out) + "\n"


def csi_inputs(sel, manifest):
    import gzip
    d = os.path.join(OUT, "csi")
    os.makedirs(d, exist_ok=True)

    def make(name, src, index, ext=".csi"):
        """name.bam -> src, and name.bam + ext as index(path) writes it."""
        path = os.path.join(d, name + ".bam")
        if os.path.islink(path) and os.readlink(path) != src:
            os.remove(path)
        if not os.path.exists(path):
            os.symlink(src, path)
        if not os.path.exists(path + ext):
            index(path + ext + ".part")
            os.replace(path + ext + ".part", path + ext)
        return path

    def csi(src, shift):
        return lambda to: subprocess.run([ORACLE, "index", "-c", "-m", str(shift), "-o", to, src], check=True)

    def write(data):
        def w(to):
            with open(to, "wb") as f:
                f.write(data)
        return w

    def row(name, path, m):
        return dict(name=f"csi_{name}", path=path, kind=sel, indexed=True, path2=m["path2"])

    by_name = {m["name"]: m for m in manifest}
    small = by_name["synth_small"]
    if sel in ("csibad", "csitext"):
        good = make("good", small["path"], csi(small["path"], 14)) + ".csi"
        with open(good, "rb") as f:
            z = f.read()
        bad = {"text": b"not an index\n"} if sel == "csitext" else {
            "cut": z[:len(z) // 2], "cutplain": gzip.decompress(z)[:200], "empty": b""}
        return [row(k, make(k, small["path"], write(v)), small) for k, v in bad.items()]
    if sel == "csimp":
        rows = [m for m in manifest if m["kind"] == "mp" and m["indexed"]]
    else:
        rows = inputs_for(dict(inputs="indexed"), manifest)
    out = []
    for i, m in enumerate(rows):
        s = CSI_SHIFTS[i % len(CSI_SHIFTS)]
        if m["name"] in CSI_PAST_END:
            s = 20
        name = f"{m['kind']}_{m['name']}.m{s}"
        out.append(row(name, make(name, m["path"], csi(m["path"], s)), m))
    if sel == "csi":
        with open(small["path"] + ".bai", "rb") as f:
            bai = f.read()
        out.append(row("bai_as_csi", make("bai_as_csi", small["path"], write(bai)), small))
        out.append(row("csi_as_bai", make("csi_as_bai", small["path"], csi(small["path"], 14), ".bai"), small))
        big = os.path.join(d, "big.src.bam")
        if not os.path.exists(big):
            subprocess.run([ORACLE, "view", "-b", "--no-PG", "-o", big + ".part", "-"], input=_csi_big_sam().encode(), check=True)
            os.replace(big + ".part", big)
        for s in (14, 20):
            out.append(row(f"big.m{s}", make(f"big.m{s}", big, csi(big, s)), small))
    return out


# Small inputs for samtools index, each as BAM and BGZF SAM, written once under harness/out/idxedge by the oracle: a read
# past 2^29, where a BAI ends; one past its contig's end, which a CSI made for that length cannot hold; reads out of
# order, of a contig in two places, after the reads without a position; none at all; contigs of 1e11 bases (a length BAM
# has no room for), 3e9 and 3e14 (more than nine levels of 2^14); and the BAM in plain gzip and not compressed at all.
# The first five also as BCF and BGZF VCF, for bcftools index (without the reads that have no position).
IDXEDGE = {
    "past29": ([("c", 10**9), ("d", 1000)], ["c 600000000 5M", "d 7 5M"]),
    "pastend": ([("c", 100), ("d", 1000)], ["c 60000 5M"]),
    "unsorted": ([("c", 1000)], ["c 100 5M", "c 60 5M"]),
    "split": ([("c", 1000), ("d", 1000)], ["d 1 5M", "c 60 5M", "d 60 5M"]),
    "nocoor": ([("c", 1000)], ["* 0 *", "c 60 5M"]),
    "noreads": ([("c", 1000)], []),
    "unplaced": ([("c", 1000)], ["* 0 *", "* 0 *"]),
    "len1e11": ([("c", 10**11)], ["c 60 5M", "c 2000000000 5M"]),
    "len3e9": ([("c", 3 * 10**9)], ["c 60 5M", "c 2000000000 5M"]),
    "len3e14": ([("c", 3 * 10**14)], ["c 60 5M", "c 2000000000 5M"]),
    "ends": ([("c", 1 << 26), ("d", 16384)], ["c 1 5M", "c 16380 5M", "c 16384 5M", "c 16385 5M", "c 131070 5M100000N5M",
                                              "c 131073 5M", "c 67108860 5M", "d 1 5M", "d 16380 5M", "* 0 *"]),
}


IDXEDGE_SETS = {"idxedge": r"\.(bam|sam\.gz)$", "idxedgebam": r"\.bam$", "idxedgelen": r"^len.*\.(bam|sam\.gz)$",
                "idxedgevcf": r"\.(bcf|vcf\.gz)$"}


def idxedge_inputs():
    import gzip
    d = os.path.join(OUT, "idxedge")
    os.makedirs(d, exist_ok=True)
    out = []

    def write(name, data):
        path = os.path.join(d, name)
        if not os.path.exists(path):
            with open(path + ".part", "wb") as f:
                f.write(data())
            os.replace(path + ".part", path)
        out.append(dict(name=name, path=path, kind="idxedge", indexed=False, path2=""))
        return path

    for name, (refs, reads) in IDXEDGE.items():
        sam = ["@HD\tVN:1.6\tSO:coordinate"] + [f"@SQ\tSN:{n}\tLN:{l}" for n, l in refs]
        for i, r in enumerate(reads):
            ref, pos, cigar = r.split()
            n = 10 if "N" in cigar else 5
            sam.append(f"r{i}\t{4 if ref == '*' else 16 * (i % 2)}\t{ref}\t{pos}\t9\t{cigar}\t*\t0\t0\t{'ACGTA' * (n // 5)}\t*")
        sam = ("\n".join(sam) + "\n").encode()
        for ext, opts in ((".bam", ["-b"]), (".sam.gz", ["-h", "-O", "sam,level=6"])):
            write(name + ext, lambda: subprocess.run([ORACLE, "view", "--no-PG"] + opts + ["-"], input=sam,
                                                     stdout=subprocess.PIPE, check=True).stdout)
    for name, (refs, reads) in list(IDXEDGE.items())[:5]:
        vcf = ["##fileformat=VCFv4.2"] + [f"##contig=<ID={n},length={l}>" for n, l in refs]
        vcf += ["#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO"]
        vcf += ["\t".join(r.split()[:2] + [".", "A", "C", ".", ".", "."]) for r in reads if r[0] != "*"]
        vcf = ("\n".join(vcf) + "\n").encode()
        for ext, opt in ((".bcf", "-Ob"), (".vcf.gz", "-Oz")):
            write(name + ext, lambda: subprocess.run([ORACLE_BCF, "view", "--no-version", opt, "-"], input=vcf,
                                                     stdout=subprocess.PIPE, check=True).stdout)
    with open(os.path.join(d, "ends.bam"), "rb") as f:
        raw = gzip.decompress(f.read())
    write("ends.raw.bam", lambda: raw)
    write("ends.gzip.bam", lambda: gzip.compress(raw, mtime=0))
    return out


# CRAMs cut inside a container (KNOWN_DISCREPANCIES.md row 29), derived from ce#1000.ms (1,000 records, 7 a slice, 5
# slices a container, 29 containers; read with its reference). Without threads htslib returns every record before the
# cut, then an error. With -@ it reads containers ahead of its decoding threads: a cut inside a container header then
# ends as a clean end of file, exit 0 (htslib#2238), and a cut inside a compression header or a slice loses the
# slices already queued (htslib#2252), how many depending on the threads. The cuts: 6 bytes into the 13th container's
# header (hdr13), 10 bytes into its compression header block (comp13), half way into its third slice (slice13), and
# half way into the 2nd container's third slice (slice2), which the first read-ahead holds. A cut at a container
# boundary is cramnoeof's ce#1000.ms.cut13.
CRAMCUT = [("hdr13", 13, "hdr"), ("comp13", 13, "comp"), ("slice13", 13, "slice"), ("slice2", 2, "slice")]


def _cont_hdr_len(d, o, major):
    """The size of the container header at offset o, as cram_read_container reads it (CRAM 2.x/3.x)."""
    p = o + 4  # length
    for _ in range(4):  # ref_seq_id, ref_seq_start, ref_seq_span, num_records
        _, p = _itf8(d, p)
    if major >= 3:
        p = _ltf8_skip(d, _ltf8_skip(d, p))  # record_counter, num_bases
    else:
        _, p = _itf8(d, p)
        p = _ltf8_skip(d, p)
    _, p = _itf8(d, p)  # num_blocks
    n, p = _itf8(d, p)  # num_landmarks
    for _ in range(n):
        _, p = _itf8(d, p)
    return p - o + (4 if major >= 3 else 0)  # CRC32


def cramcut_inputs(manifest):
    """The CRAMCUT rows; the files are written once under harness/out/cramcut and read by every implementation. The
    containers and slices are found through the source's .crai (container offset; slice offset after the container
    header, and size)."""
    import gzip
    m = {r["name"]: r for r in manifest}["cram_ce#1000.ms"]
    with open(m["path"], "rb") as f:
        d = f.read()
    with gzip.open(m["path"] + ".crai", "rt") as f:
        rows = [line.split("\t") for line in f if line.strip()]
    conts = {}
    for r in rows:
        conts.setdefault(int(r[3]), []).append((int(r[4]), int(r[5])))
    offs = sorted(conts)
    out = []
    for name, k, how in CRAMCUT:
        o = offs[k - 1]
        data = o + _cont_hdr_len(d, o, d[4])
        if how == "hdr":
            end = o + 6
        elif how == "comp":
            end = data + 10
        else:
            s_off, s_len = conts[o][2]
            end = data + s_off + s_len // 2
        made = d[:end]
        path = os.path.join(OUT, "cramcut", f"ce#1000.ms.{name}.cram")
        if not os.path.exists(path) or open(path, "rb").read() != made:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path + ".part", "wb") as f:
                f.write(made)
            os.replace(path + ".part", path)
        out.append(dict(name=f"cramcut_ce#1000.ms.{name}", path=path, kind="cramcut", indexed=False, path2=m["path2"]))
    return out


# CRAMs with a damaged file definition or header container, derived from c1#bounds as CRAM 3.1, 3.0 and 2.1 (CRAM 2.1
# has no CRCs). The file definition: cut after 10 and 25 of its 26 bytes, nothing after it, major version 5 (refused
# by cram_read_file_def), major version 0 (not CRAM to hts_detect_format: an unknown binary format). The header
# container: cut inside its header and inside its block, length huge (the padding read fails), negative or too small
# (htslib reads on regardless and the file opens), header CRC, no blocks, block CRC, an unknown block compression
# method, the SAM header length past the block, a header line of an unknown type (@ZZ). The CRCs are recomputed
# after each change except the one under test.
CRAMHDR = {"v31": ["def10", "def25", "defonly", "major5", "major0", "cut_chdr", "cut_block", "len_huge", "len_neg",
                   "len_small", "chdr_crc", "nblocks0", "block_crc", "block_method", "hdr_len", "hdr_text"],
           "v30": ["defonly", "chdr_crc", "block_crc"],
           "v21": ["defonly", "cut_block", "len_huge", "nblocks0", "block_method", "hdr_len", "hdr_text"]}


def _itf8(b, o):
    x = b[o]
    if x < 0x80:
        return x, o + 1
    if x < 0xc0:
        return ((x & 0x3f) << 8) | b[o + 1], o + 2
    if x < 0xe0:
        return ((x & 0x1f) << 16) | (b[o + 1] << 8) | b[o + 2], o + 3
    if x < 0xf0:
        return ((x & 0x0f) << 24) | (b[o + 1] << 16) | (b[o + 2] << 8) | b[o + 3], o + 4
    return ((x & 0x0f) << 28) | (b[o + 1] << 20) | (b[o + 2] << 12) | (b[o + 3] << 4) | (b[o + 4] & 0x0f), o + 5


def _ltf8_skip(b, o):
    n = 0
    while n < 8 and b[o] & (0x80 >> n):
        n += 1
    return o + 1 + n


def cramhdr_variants(d):
    """{variant: bytes} for one CRAM 2.x/3.x file (its header container holding one raw block first)."""
    import zlib
    v3 = d[4] >= 3
    c0 = 26
    o = c0 + 4
    for _ in range(4):  # ref_seq_id, start, span, n_records
        _, o = _itf8(d, o)
    o = _ltf8_skip(d, _ltf8_skip(d, o))  # record_counter, bases
    nb_off = o
    _, o = _itf8(d, o)
    nl, o = _itf8(d, o)
    for _ in range(nl):
        _, o = _itf8(d, o)
    crc_off = o
    b0 = o + (4 if v3 else 0)
    bo = b0 + 2
    _, bo = _itf8(d, bo)
    csz, bo = _itf8(d, bo)
    usz, bo = _itf8(d, bo)
    bdata, bcrc = bo, bo + csz

    def fix_c(x):
        if v3:
            x[crc_off:crc_off + 4] = (zlib.crc32(bytes(x[c0:crc_off])) & 0xffffffff).to_bytes(4, "little")
        return bytes(x)

    def fix_b(x):
        if v3:
            x[bcrc:bcrc + 4] = (zlib.crc32(bytes(x[b0:bcrc])) & 0xffffffff).to_bytes(4, "little")
        return bytes(x)

    def edit(at, val, fix):
        x = bytearray(d)
        x[at:at + len(val)] = val
        return fix(x) if fix else bytes(x)

    return {
        "def10": d[:10], "def25": d[:25], "defonly": d[:26],
        "major5": edit(4, b"\x05", None), "major0": edit(4, b"\x00", None),
        "cut_chdr": d[:c0 + 6], "cut_block": d[:bdata + 5],
        "len_huge": edit(c0 + 3, b"\x7f", fix_c),
        "len_neg": edit(c0, (-5).to_bytes(4, "little", signed=True), fix_c),
        "len_small": edit(c0, (5).to_bytes(4, "little"), fix_c),
        "chdr_crc": edit(crc_off, bytes([d[crc_off] ^ 1]), None),
        "nblocks0": edit(nb_off, b"\x00", fix_c),
        "block_crc": edit(bcrc, bytes([d[bcrc] ^ 1]), None),
        "block_method": edit(b0, b"\x55", fix_b),
        "hdr_len": edit(bdata, usz.to_bytes(4, "little"), fix_b),
        "hdr_text": edit(bdata + 4, b"@ZZ\t", fix_b),
    }


def cramhdr_inputs(manifest):
    """The CRAMHDR rows; the files are written once under harness/out/cramhdr and read by every implementation."""
    by_name = {m["name"]: m for m in manifest}
    out = []
    for ver, variants in CRAMHDR.items():
        m = by_name[f"cram_c1#bounds.{ver}"]
        with open(m["path"], "rb") as f:
            made = cramhdr_variants(f.read())
        for v in variants:
            path = os.path.join(OUT, "cramhdr", f"{ver}_{v}.cram")
            if not os.path.exists(path) or open(path, "rb").read() != made[v]:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path + ".part", "wb") as f:
                    f.write(made[v])
                os.replace(path + ".part", path)
            out.append(dict(name=f"cramhdr_{ver}_{v}", path=path, kind="cramhdr", indexed=False, path2=m["path2"]))
    return out


# SAM header text with one fault each, the same text as SAM, BAM, CRAM 2.1 (no CRCs) and CRAM 3.1 (CRCs right), so
# htslib's header.c reports it (sam_hrecs_error: what, the line number, the line quoted up to 320 bytes and the
# first newline or NUL; sam_hrecs_update_hashes, sam_hdr_link_pg, sam_hdr_sanitise, warn_if_known_stderr) or reads on.
# The text is fixed here, not taken from a corpus file (a CRAM written with -T holds the reference's path in @SQ UR,
# which changes the header block's size and compression with where the corpus lives). The records are c1#bounds' (one
# @SQ, c1, 10 bases): taken from the corpus BAM after its header, and from the corpus CRAMs after their header
# container, whose bytes do not depend on that path.
_HD = b"@HD\tVN:1.6\tSO:coordinate\n"
_SQ = b"@SQ\tSN:c1\tLN:10\n"
HDRTEXT = {
    "noat": _HD + b"\x01\xffSQ\tSN:c1\tLN:10\n",  # not '@' (line 2, unprintable bytes)
    "key": _HD + b"@S1\tSN:c1\tLN:10\n",  # no two-letter key
    "tab": _HD + b"@SQ SN:c1 LN:10\n",  # missing tab
    "kv": _HD + b"@SQ\tSN:c1\tLN10\n",  # malformed key:value
    "long": _HD + b"@SQ\tSN:" + b"c" * 400 + b"\tLN\n",  # quoted line cut at 320 bytes
    "nul": _HD + b"@SQ\tSN:c1\tL\x00N:10\n" + _SQ,  # the quote stops at the NUL
    "known": _HD + b"@SQ [M::mem_pestat] # candidate unique pairs\n",  # missing tab + known_stderr's advice
    "empty": _HD + b"\n" + _SQ,  # an empty line
    "short": b"@H",  # too short (CRAM); no newline (BAM)
    "nosn": _HD + b"@SQ\tLN:10\n",
    "noln": _HD + b"@SQ\tSN:c1\tLN:0\n",
    "twoln": _HD + b"@SQ\tSN:c1\tLN:10\tLN:11\n",
    "dupsq": _HD + _SQ + _SQ,
    "anclash": _HD + b"@SQ\tSN:c1\tLN:10\tAN:c2\n@SQ\tSN:c2\tLN:10\n",  # SN: of an earlier AN: (a warning)
    "norg": _HD + _SQ + b"@RG\tSM:x\n",
    "duprg": _HD + _SQ + b"@RG\tID:g\tSM:x\n@RG\tID:g\tSM:y\n",  # a warning
    "pg": _HD + _SQ + b"@PG\tID:a\tPP:b\n@PG\tID:c\tID:d\tPP:c\n",  # multiple IDs; PP to a missing and to itself
    "crlf": b"@HD\tVN:1.6\r\n@SQ\tSN:c1\tLN:10\r\n",
}


def _bgzf(data):
    """BGZF blocks of `data` and the EOF block."""
    import zlib
    out = bytearray()
    for i in range(0, len(data), 0xff00):
        chunk = data[i:i + 0xff00]
        co = zlib.compressobj(6, zlib.DEFLATED, -15)
        cdata = co.compress(chunk) + co.flush()
        out += b"\x1f\x8b\x08\x04\0\0\0\0\0\xff\x06\0BC\x02\0" + (len(cdata) + 25).to_bytes(2, "little")
        out += cdata + (zlib.crc32(chunk) & 0xffffffff).to_bytes(4, "little") + len(chunk).to_bytes(4, "little")
    return bytes(out) + bytes.fromhex("1f8b08040000000000ff0600424302001b0003000000000000000000")


def _itf8_enc(x):
    if x < 0x80:
        return bytes([x])
    if x < 0x4000:
        return bytes([0x80 | x >> 8, x & 0xff])
    if x < 0x200000:
        return bytes([0xc0 | x >> 16, x >> 8 & 0xff, x & 0xff])
    return bytes([0xe0 | x >> 24, x >> 16 & 0xff, x >> 8 & 0xff, x & 0xff])


def hdrtext_cram(d, text):
    """CRAM `d` with its header container replaced by one raw block holding `text` (CRCs computed for 3.x), and a
    fixed file id."""
    import zlib
    v3 = d[4] >= 3
    c0 = 26
    o = c0 + 4
    for _ in range(4):
        _, o = _itf8(d, o)
    o = _ltf8_skip(d, _ltf8_skip(d, o))
    _, o = _itf8(d, o)
    nl, o = _itf8(d, o)
    for _ in range(nl):
        _, o = _itf8(d, o)
    end = o + (4 if v3 else 0) + int.from_bytes(d[c0:c0 + 4], "little", signed=True)
    data = len(text).to_bytes(4, "little") + text
    blk = b"\0\0" + _itf8_enc(0) + _itf8_enc(len(data)) + _itf8_enc(len(data)) + data
    if v3:
        blk += (zlib.crc32(blk) & 0xffffffff).to_bytes(4, "little")
    ch = len(blk).to_bytes(4, "little") + b"\0" * 6 + b"\x01\0"  # ref, start, span, n_rec, counter, bases; 1 block
    if v3:
        ch += (zlib.crc32(ch) & 0xffffffff).to_bytes(4, "little")
    return d[:6] + b"hdrtext".ljust(20, b"\0") + ch + blk + d[end:]


def hdrtext_inputs(manifest):
    """The HDRTEXT rows: each text as SAM, BAM, CRAM 2.1 and 3.1, written once under harness/out/hdrtext."""
    import zlib
    by_name = {m["name"]: m for m in manifest}
    with open(by_name["htslib-1.25__test__c1#bounds"]["path"], "rb") as f:
        z, raw = f.read(), b""
    while z:  # every BGZF block
        dz = zlib.decompressobj(31)
        raw += dz.decompress(z)
        z = dz.unused_data
    lt = int.from_bytes(raw[4:8], "little")
    o = 8 + lt + 4
    for _ in range(int.from_bytes(raw[8 + lt:12 + lt], "little")):
        o += 4 + int.from_bytes(raw[o:o + 4], "little") + 4
    bam_recs = raw[o:]
    with open(by_name["sam_htslib-1.25__test__c1#bounds"]["path"], "rb") as f:
        sam_recs = b"".join(l for l in f.read().splitlines(True) if not l.startswith(b"@"))
    crams = {}
    for ver in ("v21", "v31"):
        m = by_name[f"cram_c1#bounds.{ver}"]
        with open(m["path"], "rb") as f:
            crams[ver] = f.read()
        ref = m["path2"]
    out = []
    for v, text in HDRTEXT.items():
        made = {
            "sam": (text if text.endswith(b"\n") else text + b"\n") + sam_recs,
            "bam": _bgzf(b"BAM\1" + len(text).to_bytes(4, "little") + text + (1).to_bytes(4, "little")
                         + (3).to_bytes(4, "little") + b"c1\0" + (10).to_bytes(4, "little") + bam_recs),
            "v21.cram": hdrtext_cram(crams["v21"], text),
            "v31.cram": hdrtext_cram(crams["v31"], text),
        }
        for ext, data in made.items():
            path = os.path.join(OUT, "hdrtext", f"{v}.{ext}")
            if not os.path.exists(path) or open(path, "rb").read() != data:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path + ".part", "wb") as f:
                    f.write(data)
                os.replace(path + ".part", path)
            out.append(dict(name=f"hdrtext_{v}.{ext}", path=path, kind="hdrtext", indexed=False, path2=ref))
    return out


# BAMs whose second record has a tid or mtid past the header's targets (1, 9) or below -1 (-2): sam_read1_bam fails
# it with errno ERANGE. Each with the corpus c1#bounds header (@HD SO:coordinate) and with a header of its one @SQ
# only (no sort order: fixmate and fastq read on to the record). Built from the corpus BAM's decompressed bytes, which
# do not depend on where the corpus lives.
TIDRANGE = [("tid1", 4, 1), ("tid9", 4, 9), ("tidm2", 4, -2), ("mtid1", 24, 1), ("mtidm2", 24, -2)]


def tidrange_inputs(manifest):
    import zlib
    by_name = {m["name"]: m for m in manifest}
    with open(by_name["htslib-1.25__test__c1#bounds"]["path"], "rb") as f:
        z, raw = f.read(), b""
    while z:
        dz = zlib.decompressobj(31)
        raw += dz.decompress(z)
        z = dz.unused_data
    lt = int.from_bytes(raw[4:8], "little")
    o = 8 + lt + 4
    for _ in range(int.from_bytes(raw[8 + lt:12 + lt], "little")):
        o += 4 + int.from_bytes(raw[o:o + 4], "little") + 4
    refs, recs = raw[8 + lt:o], raw[o:]
    second = 4 + int.from_bytes(recs[:4], "little")
    sq = b"@SQ\tSN:c1\tLN:10\n"
    out = []
    for name, field, val in TIDRANGE:
        r = bytearray(recs)
        r[second + field:second + field + 4] = val.to_bytes(4, "little", signed=True)
        for hname, text in (("", raw[8:8 + lt]), ("_nohd", sq)):
            data = _bgzf(b"BAM\1" + len(text).to_bytes(4, "little") + text + refs + bytes(r))
            path = os.path.join(OUT, "tidrange", f"{name}{hname}.bam")
            if not os.path.exists(path) or open(path, "rb").read() != data:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path + ".part", "wb") as f:
                    f.write(data)
                os.replace(path + ".part", path)
            out.append(dict(name=f"tidrange_{name}{hname}", path=path, kind="tidrange", indexed=False,
                            path2=by_name["cram_c1#bounds.v31"]["path2"]))
    return out


# htslib#2240: cram_dopen fails without setting errno when the file definition or the header container cannot be
# read, so samtools 1.25 reports whatever errno was left (ENOENT from the loader on macOS, none on Linux, cleared by
# -@, ENOTTY in coverage...). The ports print what the proposed fix (errno = EINVAL) gives instead
# (KNOWN_DISCREPANCIES.md row 23). For the cases spec/known.tsv marks "expect htslib#2240", the oracle's stderr is
# rewritten to that before it is compared: hts_open_format's errno and the command's own line that follows it.
ERRNO_TEXTS = ("No such file or directory", "Inappropriate ioctl for device", "Success", "Undefined error: 0")


def expect_htslib_2240(err):
    lines = err.decode("latin-1").split("\n")
    if not any(l.startswith("[E::hts_hopen]") for l in lines) or any("Exec format error" in l for l in lines):
        return err
    out = []
    fix_next = False
    for l in lines:
        if l.startswith("[E::hts_open_format] Failed to open file"):
            l = l[:l.rindex('"') + 1] + " : Invalid argument"
            fix_next = True
        elif fix_next and l:
            fix_next = False
            if l.startswith("[mpileup] failed to open"):  # error_errno: strerror always, "Success" for 0 on glibc
                l = l[:l.rindex(": ")] + ": Invalid argument"
            elif l.startswith("[main_cat] ERROR: fail to read the header from"):  # a plain fprintf: no errno
                pass
            else:  # print_error_errno: ": strerror" only when errno is set
                for t in ERRNO_TEXTS:
                    if l.endswith(": " + t):
                        l = l[:-len(t)] + "Invalid argument"
                        break
                else:
                    l += ": Invalid argument"
        out.append(l)
    return "\n".join(out).encode("latin-1")


# minibwa map's usage (KNOWN_DISCREPANCIES.md row 25): a port lists its own options after r429's last line, the
# speed and memory settings that leave the SAM as r429's. For the cases spec/known.tsv marks "expect minibwa map
# usage", these lines are appended to the oracle's usage text (stderr without operands, stdout with --help) before it
# is compared, so r429's lines are still held byte for byte. The defaults are the port's own (--mem=2).
MB_MAP_USAGE_LAST = b"    --help           print this help message\n"
MB_MAP_USAGE_PORT = (
    b"  Speed and memory (this port only; the SAM is the same at every setting):\n"
    b"    --mem=INT        set all below, 0 (least memory) to 3; overrides --profile [2]\n"
    b"    --profile=STR    settings for a class of Mac: small, medium, large, max or auto []\n"
    b"    --kcache=INT     cache the SA intervals of INT-mers (4^INT*32 bytes), 0 to 12 [11]\n"
    b"    --read-ahead=NUM bytes per read file decompressed ahead on threads; 0: as r429 [8MiB]\n"
    b"    --fmt-chunk=INT  fragments per SAM chunk formatted while mapping; 0: as r429 [1024]\n"
    b"    --inflight=INT   batches in memory at once, 1 to 3 [3]\n"
    b"    --out-buf=NUM    bytes of SAM gathered before each write [1MiB]\n"
    b"    (spelled out in full; each of the last five overrides --mem and --profile)\n"
    b"  Output (this port only; the C refuses these):\n"
    b"    --rs-output-fmt=STR  sam, or bam[,level=INT]: the BAM `samtools view -O bam,level=INT` makes of the SAM [sam]\n"
    b"    --rs-fixmate     with bam: `samtools fixmate -m` first; the BAM of `fixmate -m -u - - | view -O bam,...`\n"
)


def expect_mb_map_usage(run):
    """The oracle's run with the port's lines after r429's usage, on whichever stream ends with it (stdout is a file:
    the expected one is written beside the run's directory, outside what `files` compares)."""
    out = dict(run)
    if run["stderr"].endswith(MB_MAP_USAGE_LAST):
        out["stderr"] = run["stderr"] + MB_MAP_USAGE_PORT
    with open(run["stdout"], "rb") as f:
        text = f.read()
    if text.endswith(MB_MAP_USAGE_LAST):
        out["stdout"] = os.path.join(os.path.dirname(run["work"]), "expect-stdout")
        with open(out["stdout"], "wb") as f:
            f.write(text + MB_MAP_USAGE_PORT)
    return out


# An expected output (KNOWN_DISCREPANCIES.md rows 27 and 29): with -@/--threads on SAM text, samtools 1.25 parses the text in
# chunks of 240,000 bytes on its threads (htslib's sam_dispatcher_read and sam_parse_worker). A line that does not
# parse loses its whole chunk (the records before it in that chunk are never returned), with no "Parse error at line"
# warning, an errno ("error reading file" with or without ": Input/output error") that depends on which thread met the
# error first (htslib#2241), and closing the file then fails with -5. The ports read SAM text as without threads. On
# CRAM (row 29) samtools 1.25 with -@ reads containers ahead of its decoding threads and then loses how the reading
# ended: a CRAM cut at a container boundary gives no "EOF marker is absent" (htslib#2251), one cut inside a container
# header ends as a clean EOF (htslib#2238), and one cut inside a compression header or a slice loses the slices queued
# before the cut (htslib#2252). The ports read it as without threads. For the cases spec/known.tsv marks "expect serial
# SAM" or "expect serial CRAM", the oracle runs the command again without its thread options and the port must match
# that run (stdout, files, stderr and exit code as the case's compare mode says).
THREAD_OPT = re.compile(r"(?<!\S)(?:-@ ?\d+|--threads[= ]\d+)(?: |$)")


def serial_args(args):
    """The command without its thread options (-@ N, -@N, --threads N, --threads=N), in every stage."""
    out = THREAD_OPT.sub("", args).rstrip()
    if out == args:
        raise SystemExit(f"expect serial on a command without a thread option: {args}")
    return out


# SAM text in many of htslib's 240,000-byte chunks (row 27), as plain text, gzip and BGZF, written once under
# harness/out/samchunk (the same bytes every run). bad: line 80,003 (after the header line and 80,001 records) is
# empty; about 4.5 MB, 19 chunks, so threaded samtools 1.25 loses the chunk that holds it. noeol: valid, its record
# text exactly 240,000 bytes with no newline after the last record, so threaded samtools 1.25 reads a full chunk, keeps
# the last line for the next one, meets the end of the file and drops it (exit 0, one record fewer).
SAMCHUNK_BAD = (100000, 80000)


def _samchunk_rec(i, name=None):
    return b"%s\t0\tc1\t%d\t60\t10M\t*\t0\t0\tACGTACGTAC\tIIIIIIIIII\n" % (name or b"r%d" % i, i % 99000 + 1)


def samchunk_inputs():
    import gzip
    head = b"@SQ\tSN:c1\tLN:100000\n"
    n, bad = SAMCHUNK_BAD
    bad_text = head + b"".join(_samchunk_rec(i) + (b"\n" if i == bad else b"") for i in range(n))
    recs, size = [], 0
    while size + 2 * len(_samchunk_rec(len(recs))) <= 240000:
        recs.append(_samchunk_rec(len(recs)))
        size += len(recs[-1])
    i = len(recs)
    last = _samchunk_rec(i)
    last = _samchunk_rec(i, b"r%d" % i + b"x" * (240000 - size - len(last) + 1))[:-1]  # the name pads it out
    noeol_text = head + b"".join(recs) + last
    assert len(noeol_text) - len(head) == 240000
    made = {"bad.sam": bad_text, "bad.gzip.sam.gz": gzip.compress(bad_text, 6, mtime=0),
            "bad.bgzf.sam.gz": _bgzf(bad_text), "noeol.sam": noeol_text, "noeol.bgzf.sam.gz": _bgzf(noeol_text)}
    out = []
    for name, data in made.items():
        path = os.path.join(OUT, "samchunk", name)
        if not os.path.exists(path) or open(path, "rb").read() != data:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path + ".part", "wb") as f:
                f.write(data)
            os.replace(path + ".part", path)
        out.append(dict(name=f"samchunk_{name}", path=path, kind="samchunk", indexed=False, path2=""))
    return out


_regions = {}


def regions_for(path):
    """Regions from the oracle's idxstats: a whole contig, half of it, a braced name with ':', unmapped '*'."""
    if path in _regions:
        return _regions[path]
    r = subprocess.run([ORACLE, "idxstats", path], capture_output=True, text=True)
    stats = [l.split("\t") for l in r.stdout.splitlines() if l]
    mapped = [(n, int(ln)) for n, ln, m, u in stats if n != "*" and int(m) > 0]
    regs = []
    if mapped:
        n, ln = mapped[0]
        regs.append(("whole", f"{{{n}}}" if ":" in n else n))
        q = f"{{{n}}}" if ":" in n else n
        regs.append(("half", f"{q}:1-{max(1, ln // 2)}"))
        regs.append(("from", f"{q}:{max(1, ln // 3)}"))
        if len(mapped) > 1:
            n2, ln2 = mapped[-1]
            q2 = f"{{{n2}}}" if ":" in n2 else n2
            regs.append(("last", f"{q2}:{max(1, ln2 // 4)}-{max(1, 3 * ln2 // 4)}"))
    regs.append(("unmapped", "*"))
    regs.append(("missing", "no_such_contig_xyz"))
    _regions[path] = regs
    return regs


def fasta_regions(path):
    """Regions from the oracle's .fai: a whole sequence, a range, an open end, past the end, a reversed range, a missing name."""
    rows = [l.split("\t") for l in open(path + ".fai").read().splitlines() if l]
    regs = []
    if rows:
        n, ln = rows[0][0], int(rows[0][1])
        q = f"{{{n}}}" if ":" in n else n
        regs += [("whole", q), ("range", f"{q}:2-{max(2, min(ln, 75))}"), ("open", f"{q}:{max(1, ln // 2)}"),
                 ("past", f"{q}:{ln + 10}-{ln + 20}"), ("reversed", f"{q}:20-10")]
        n2, ln2 = rows[-1][0], int(rows[-1][1])
        q2 = f"{{{n2}}}" if ":" in n2 else n2
        regs.append(("last", f"{q2}:{max(1, ln2 // 3)}-{max(1, 2 * ln2 // 3)}"))
    regs.append(("missing", "no_such_seq_xyz"))
    return regs


_vregions = {}


def vcf_sites(path):
    """(CHROM, POS) of every record, from the oracle."""
    r = subprocess.run([ORACLE_BCF, "query", "-f", "%CHROM\t%POS\n", path], capture_output=True, text=True)
    return [(c, int(p)) for c, p in (l.split("\t") for l in r.stdout.splitlines() if l.count("\t") == 1)]


def vcf_regions(path):
    """Regions from the records: a whole contig, from its middle record, a range, the last contig's range, a missing one."""
    if path in _vregions:
        return _vregions[path]
    sites = vcf_sites(path)
    regs = []
    if sites:
        by = {}
        for c, p in sites:
            by.setdefault(c, []).append(p)
        names = list(by)
        q = lambda n: f"{{{n}}}" if ":" in n else n
        c0, ps = names[0], sorted(by[names[0]])
        regs.append(("whole", q(c0)))
        regs.append(("from", f"{q(c0)}:{ps[len(ps) // 2]}"))
        regs.append(("range", f"{q(c0)}:{ps[len(ps) // 3]}-{ps[2 * len(ps) // 3]}"))
        if len(names) > 1:
            c1, p1 = names[-1], sorted(by[names[-1]])
            regs.append(("last", f"{q(c1)}:{p1[0]}-{p1[len(p1) // 2]}"))
    regs.append(("missing", "no_such_contig_xyz"))
    _vregions[path] = regs
    return regs


def expand(case, manifest, file_re):
    """(instance id, input row, argv template list, stdin path)."""
    out = []
    for m in inputs_for(case, manifest):
        key = f"{m['kind']}/{m['name']}"  # up/ and sorted/ share names
        if file_re and not re.search(file_re, key):
            continue
        args = case["args"]
        if "{region}" in args or "{mregion}" in args:
            src = fasta_regions(m["path"]) if m["kind"] == "fasta" else vcf_regions(m["path"]) if m["kind"].startswith("vcf") \
                else regions_for(m["path"])
            ph = "{region}" if "{region}" in args else "{mregion}"
            for rid, reg in src:
                if ph == "{mregion}" and rid == "unmapped":
                    continue
                out.append((f"{key}#{rid}", m, args.replace(ph, shlex.quote(reg))))
        elif "{regions2c}" in args:  # two regions joined by a comma (bcftools -r)
            regs = [r for rid, r in vcf_regions(m["path"]) if rid != "missing"]
            if len(regs) >= 2:
                out.append((f"{key}#2", m, args.replace("{regions2c}", shlex.quote(regs[-1] + "," + regs[0]))))
        elif "{regions2d}" in args:  # two disjoint regions in header order (two contigs): a sorted stream
            regs = dict(regions_for(m["path"]))
            if "whole" in regs and "last" in regs:
                out.append((f"{key}#2d", m, args.replace("{regions2d}", shlex.quote(regs["whole"]) + " " + shlex.quote(regs["last"]))))
        elif "{regions2}" in args:
            src = fasta_regions(m["path"]) if m["kind"] == "fasta" else vcf_regions(m["path"]) if m["kind"].startswith("vcf") \
                else regions_for(m["path"])
            regs = [r for rid, r in src if rid not in ("unmapped", "missing", "past", "reversed")]
            if len(regs) >= 2:
                out.append((f"{key}#2", m, args.replace("{regions2}", shlex.quote(regs[0]) + " " + shlex.quote(regs[1]))))
        else:
            out.append((key, m, args))
    return out


def mate_of(path):
    """A pair's second file: the first's name with _1. made _2. (pe150_1.fq.gz, chrM-read_1.fa.gz)."""
    d, b = os.path.split(path)
    return os.path.join(d, b.replace("_1.", "_2.", 1)) if "_1." in b else ""


def run(binary, args, m, work, timeout, shared, copy):
    """Runs one command in `work`; stdout goes to work/stdout (big outputs stay out of memory).
    `shared` holds files every implementation gets at the same path ({hdr}, {names}); `copy` gives the command a clone
    of its input (a clone where the filesystem can) when it writes beside or into it."""
    inp = m["path"]
    stdin_path = None
    stdin_pipe = False
    if " <|{in}" in args:  # the file through a pipe, which cannot seek, as `cat {in} |` gives it
        args = args.replace(" <|{in}", "")
        stdin_path, stdin_pipe = inp, True
    elif " <{in}" in args:
        args = args.replace(" <{in}", "")
        stdin_path = inp
    in_path = inp
    if copy or m["kind"] == "fasta":
        # faidx writes .fai/.gzi beside its input (even with --fai-idx, the .gzi of a BGZF FASTA): never in the corpus.
        # copy_* modes get the bare file, so the command builds its own sidecars; other FASTA cases keep the oracle's.
        in_path = os.path.join(work, os.path.basename(inp))
        subprocess.run(CLONE + [inp, in_path], check=True)
        if not copy:
            for ext in (".fai", ".gzi"):
                if os.path.exists(inp + ext):
                    subprocess.run(CLONE + [inp + ext, in_path + ext], check=True)
    out_path = os.path.join(work, "out.bin")
    stdout_path = os.path.join(work, "stdout")
    # {o:NAME} and {rtmp} are relative to the command's working directory (the run's own), so the paths in @PG CL
    # lines and in markdup's COMMAND line are the same for every implementation.
    subs = {"{in}": in_path, "{out}": out_path, "{in2}": m.get("path2", ""), "{tmp}": os.path.join(work, "sorttmp"),
            "{rtmp}": "tmpprefix", "{data}": os.path.join(ROOT, "corpus/data"), "{tab}": "\t", "{hdr}": shared.get("hdr", ""), "{names}": shared.get("names", ""), "{viewbed}": shared.get("viewbed", ""),
            "{reg2}": shared.get("reg2", ""), "{reg3}": shared.get("reg3", ""), "{regbed}": shared.get("regbed", ""),
            "{samples}": shared.get("samples", ""), "{flist}": shared.get("flist", ""), "{ref}": m.get("path2", ""),
            "{mate}": mate_of(inp)}
    subs.update({k: v for k, v in shared.items() if k.startswith("{gx_")})
    # A pipeline: stages split on a bare "|"; every stage runs the implementation under test. Pipelines split on a
    # bare "&&" run one after the other, as in a shell, until one fails; their stdout and stderr follow each other.
    chain = [[[]]]
    for a in shlex.split(args):
        if a == "&&":
            chain.append([[]])
            continue
        stages = chain[-1]
        if a == "|":
            stages.append([])
            continue
        a = re.sub(r"\{o:([^}]+)\}", lambda mo: mo.group(1), a)
        for k, v in subs.items():
            a = a.replace(k, v)
        stages[-1].append(a)
    t = time.monotonic()
    errs, codes, rss, killed = [], [], 0, []
    for n, stages in enumerate(chain):
        if n and (killed or any(codes)):
            break
        procs, readers = [], []
        feeder = None
        first = n == 0  # the input is the first pipeline's stdin
        with open(stdin_path, "rb") if stdin_path and first else open(os.devnull, "rb") as stdin, \
                open(stdout_path, "wb" if first else "ab") as so:
            prev = subprocess.PIPE if stdin_pipe and first else stdin
            for i, st in enumerate(stages):
                last = i == len(stages) - 1
                # argv[0] is the tool's own name for every implementation: samtools writes argv[0] into @PG CL.
                # A stage that starts with a tool name runs that tool of the implementation (its sibling binary).
                tool, exe = "samtools", binary
                if st and st[0] in TOOLS:
                    tool, st = st[0], st[1:]
                    exe = os.path.join(os.path.dirname(binary), tool)
                p = subprocess.Popen([tool] + st, executable=exe, stdin=prev, stdout=so if last else subprocess.PIPE,
                                     stderr=subprocess.PIPE, cwd=work)
                if i == 0 and stdin_pipe and first:
                    feeder = threading.Thread(target=feed, args=(stdin, p.stdin))
                    feeder.start()
                elif prev is not stdin:
                    prev.close()  # the next stage holds it now
                prev = p.stdout
                procs.append(p)
                e = []
                errs.append(e)
                r = threading.Thread(target=lambda p=p, e=e: e.append(p.stderr.read()))
                r.start()
                readers.append(r)
            timer = threading.Timer(timeout, lambda: (killed.append(1), [q.kill() for q in procs]))
            timer.start()
            for p in procs:
                _, status, usage = os.wait4(p.pid, 0)  # this child's own peak RSS
                p.returncode = os.waitstatus_to_exitcode(status)
                codes.append(p.returncode)
                rss = max(rss, usage.ru_maxrss * RSS_UNIT)
            timer.cancel()
            for r in readers:
                r.join()
            if feeder:
                feeder.join()
    code = "timeout" if killed else (codes[0] if len(codes) == 1 else tuple(codes))
    secs = time.monotonic() - t
    stderr = b"".join(e[0] if e else b"" for e in errs)
    return dict(code=code, stdout=stdout_path, stderr=stderr, out=out_path, in_path=in_path,
                argv=[binary] + [x for n, stages in enumerate(chain) for i, st in enumerate(stages)
                                 for x in (["|"] if i else ["&&"] if n else []) + st],
                secs=secs, rss=rss, work=work)


def feed(src, pipe):
    """Writes a file into a pipe to a command's stdin, until the end or until the command stops reading."""
    try:
        shutil.copyfileobj(src, pipe, 1 << 16)
    except OSError:  # BrokenPipeError: it exited without reading everything (view -H)
        pass
    finally:
        try:
            pipe.close()
        except OSError:
            pass


def first_difference(fa, fb, chunk=1 << 20):
    """Byte offset where two readable streams first differ, or None when they are equal."""
    pos = 0
    while True:
        a, b = fa.read(chunk), fb.read(chunk)
        if a != b:
            n = next((i for i in range(min(len(a), len(b))) if a[i] != b[i]), min(len(a), len(b)))
            return pos + n
        if not a:
            return None
        pos += len(a)


def window(path_or_bytes, off, span=3000):
    data = path_or_bytes
    if isinstance(path_or_bytes, str):
        with open(path_or_bytes, "rb") as f:
            f.seek(max(0, off - span))
            data = f.read(2 * span)
        off = min(off, span)
    lo = data.rfind(b"\n", 0, max(0, off - 1500)) + 1
    return data[lo:off + 1500]


def files_diff(pa, pb):
    """None when two files are equal, else a short diff around the first difference."""
    if not os.path.exists(pb):
        return "the port wrote no file\n"
    with open(pa, "rb") as fa, open(pb, "rb") as fb:
        off = first_difference(fa, fb)
    if off is None:
        return None
    wa, wb = window(pa, off), window(pb, off)
    if b"\0" in wa or b"\0" in wb:  # binary (an index): show bytes
        with open(pa, "rb") as fa, open(pb, "rb") as fb:
            return bytes_diff(fa.read(), fb.read())
    return f"first difference at byte {off}\n" + text_diff(wa, wb)


def decoded_diff(pa, pb, header=True):
    """None when the oracle decodes both BAMs (view -h --no-PG; without -h: the records) to the same text, else a diff;
    streams, never loads."""
    h = ["-h"] if header else []
    ca = subprocess.Popen([ORACLE, "view", *h, "--no-PG", pa], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    cb = subprocess.Popen([ORACLE, "view", *h, "--no-PG", pb], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        off = first_difference(ca.stdout, cb.stdout)
        if off is None:
            ca.wait()
            cb.wait()
            if cb.returncode != 0 and ca.returncode != 0:
                # samtools wrote a BAM it cannot read back itself (fixmate's trim, for one); the port wrote the same
                # records up to the same bad one.
                return None
            if cb.returncode != 0:
                return f"the oracle cannot read the port's BAM: {cb.stderr.read()[-1000:].decode('latin-1')}"
            if subprocess.run([ORACLE, "quickcheck", "-u", pb], capture_output=True).returncode != 0:
                return "the oracle's quickcheck fails on the port's BAM (EOF block?)\n"
            return None
    finally:
        for c in (ca, cb):
            c.kill()
            c.wait()
    # Decode again up to a little past the difference, for the diff.
    take = lambda path: subprocess.run(f"{shlex.quote(ORACLE)} view {' '.join(h)} --no-PG {shlex.quote(path)} 2>&1 | head -c {off + 3000}",
                                       shell=True, capture_output=True).stdout
    return f"decoded text differs at byte {off}\n" + text_diff(window(take(pa), off), window(take(pb), off))


def decoded_diff_nopg(pa, pb):
    """As decoded_diff, the @PG lines left out of both headers: a fuse_mb case's port writes one process's header, with
    minibwa's @PG line only (its CL naming the rs- options), where the oracle's chain adds a line per program."""
    def head(path):
        r = subprocess.run([ORACLE, "view", "-H", "--no-PG", path], capture_output=True)
        return r.returncode, b"".join(l for l in r.stdout.splitlines(True) if not l.startswith(b"@PG\t"))
    (ra, ha), (rb, hb) = head(pa), head(pb)
    if rb != 0 and ra == 0:
        return "the oracle cannot read the port's BAM header\n"
    if ha != hb:
        return "header differs (@PG lines aside)\n" + text_diff(ha, hb)
    return decoded_diff(pa, pb, header=False)


def idx_diff(pa, pb):
    """CSI/TBI files: compared decompressed (the BGZF container is the implementation's own deflate)."""
    if not os.path.exists(pb):
        return "the port wrote no file\n"
    def raw(p):
        with open(p, "rb") as f:
            d = f.read()
        if d[:2] == b"\x1f\x8b":
            return subprocess.run(["gzip", "-dc"], input=d, capture_output=True).stdout
        return d
    a, b = raw(pa), raw(pb)
    return None if a == b else bytes_diff(a, b)


def vcf_diff(pa, pb):
    """The same container kind, and the oracle's bcftools decodes both to the same text."""
    ka, kb = sniff(pa), sniff(pb)
    if ka != kb:
        return f"oracle wrote {ka}, port {kb}\n"
    da = subprocess.run([ORACLE_BCF, "view", "--no-version", pa], capture_output=True)
    db = subprocess.run([ORACLE_BCF, "view", "--no-version", pb], capture_output=True)
    if da.stdout == db.stdout:
        if db.returncode != 0 and da.returncode == 0:
            return f"the oracle cannot read the port's file: {db.stderr[-1000:].decode('latin-1')}"
        return None
    off = next((i for i in range(min(len(da.stdout), len(db.stdout))) if da.stdout[i] != db.stdout[i]),
               min(len(da.stdout), len(db.stdout)))
    return f"decoded text differs at byte {off}\n" + text_diff(window(da.stdout, off), window(db.stdout, off))


def decode(path):
    p = subprocess.run([ORACLE, "view", "-h", "--no-PG", path], capture_output=True)
    return p.returncode, p.stdout, p.stderr


def text_diff(a, b, limit=40):
    al = a.decode("latin-1").splitlines(keepends=True)
    bl = b.decode("latin-1").splitlines(keepends=True)
    d = list(difflib.unified_diff(al, bl, "oracle", "port", n=1))
    return "".join(d[:limit]) + (f"... ({len(d) - limit} more diff lines)\n" if len(d) > limit else "")


def bytes_diff(a, b):
    n = next((i for i in range(min(len(a), len(b))) if a[i] != b[i]), min(len(a), len(b)))
    return f"sizes oracle={len(a)} port={len(b)}; first difference at byte {n}\n" \
           f"oracle: {a[n:n + 32].hex()}\nport:   {b[n:n + 32].hex()}\n"


def compare(case, o, p):
    """None when the port matches the oracle, else a text saying how it differs."""
    mode = case["compare"]
    if o["code"] == "timeout":
        return None if p["code"] == "timeout" else "oracle timed out"
    if p["code"] == "timeout":
        return "port timed out"
    if mode == "exit":
        return None if o["code"] == p["code"] else f"exit oracle={o['code']} port={p['code']}\n"
    if o["code"] != p["code"]:
        return f"exit oracle={o['code']} port={p['code']}\n--- port stderr:\n{p['stderr'][-2000:].decode('latin-1')}"
    if o["code"] not in (0, (0,) * len(o["code"]) if isinstance(o["code"], tuple) else 0):
        if mode == "files_err":  # both failed alike: what they printed (quickcheck's report) must still agree
            why = files_diff(o["stdout"], p["stdout"])
            if why:
                return "stdout: " + why
            if o["stderr"] != p["stderr"]:
                return "stderr differs\n" + text_diff(o["stderr"], p["stderr"])
        return None  # both failed alike; nothing more to compare
    if mode == "stdout":
        return files_diff(o["stdout"], p["stdout"])
    if mode == "out_bam":
        return decoded_diff(o["out"], p["out"]) if os.path.exists(p["out"]) else "the port wrote no file\n"
    if mode == "out_bam_rss":  # as out_bam, and the port keeps to the memory the command asks for, as samtools does
        limit = 2 * o["rss"] + 64 * 2**20
        if p["rss"] > limit:
            return f"peak RSS oracle={o['rss'] / 2**20:.0f} MiB port={p['rss'] / 2**20:.0f} MiB (limit {limit / 2**20:.0f} MiB)\n"
        return decoded_diff(o["out"], p["out"]) if os.path.exists(p["out"]) else "the port wrote no file\n"
    if mode == "stdout_bam":
        return decoded_diff(o["stdout"], p["stdout"])
    if mode == "out_bam_nopg":  # fuse_mb cases: decoded, the @PG lines aside
        return decoded_diff_nopg(o["out"], p["out"]) if os.path.exists(p["out"]) else "the port wrote no file\n"
    if mode == "stdout_bam_nopg":
        return decoded_diff_nopg(o["stdout"], p["stdout"])
    if mode == "stdout_vcf":  # VCF/BCF in any container: the same container, and the same records decoded
        return vcf_diff(o["stdout"], p["stdout"])
    if mode == "out_vcf":
        return vcf_diff(o["out"], p["out"]) if os.path.exists(p["out"]) else "the port wrote no file\n"
    if mode == "copy_idx":  # an index (.csi/.tbi) written beside the cloned input must be byte-identical, stdout equal
        for ext in (".csi", ".tbi"):
            oa, pb = o["in_path"] + ext, p["in_path"] + ext
            if os.path.exists(oa) or os.path.exists(pb):
                why = idx_diff(oa, pb) if os.path.exists(oa) else "the port wrote a file the oracle did not\n"
                if why:
                    return ext + ": " + why
        return files_diff(o["stdout"], p["stdout"])
    if mode == "out_bytes":
        return files_diff(o["out"], p["out"])
    if mode == "copy_bai":
        return files_diff(o["in_path"] + ".bai", p["in_path"] + ".bai")
    if mode == "copy_crai":  # the .crai written beside the cloned CRAM (gzip text) must be byte-identical, stdout equal
        oa, pb = o["in_path"] + ".crai", p["in_path"] + ".crai"
        why = (files_diff(oa, pb) if os.path.exists(oa) else "the port wrote a file the oracle did not\n") \
            if os.path.exists(oa) or os.path.exists(pb) else None
        return ".crai: " + why if why else files_diff(o["stdout"], p["stdout"])
    if mode == "copy_fai":  # .fai (and .gzi for BGZF FASTA) written beside the clone must be byte-identical
        for ext in (".fai", ".gzi"):
            oa, pb = o["in_path"] + ext, p["in_path"] + ext
            if os.path.exists(oa) or os.path.exists(pb):
                why = files_diff(oa, pb) if os.path.exists(oa) else "the port wrote a file the oracle did not\n"
                if why:
                    return ext + ": " + why
        return files_diff(o["stdout"], p["stdout"])
    if mode == "copy_bam":  # the command rewrote its (cloned) input in place: compare it decoded
        return decoded_diff(o["in_path"], p["in_path"])
    if mode == "files_bytes":  # stdout, and every file the command left in its directory, byte for byte
        why = files_diff(o["stdout"], p["stdout"])
        if why:
            return "stdout: " + why
        return dir_bytes_diff(o, p)
    if mode in ("files", "files_err"):  # stdout, and every file the command left in its directory
        why = files_diff(o["stdout"], p["stdout"])
        if why:
            return "stdout: " + why
        if mode == "files_err" and o["stderr"] != p["stderr"]:
            return "stderr differs\n" + text_diff(o["stderr"], p["stderr"])
        return dir_diff(o, p)
    raise SystemExit(f"unknown compare mode {mode}")


def sniff(path):
    """'bgzf', 'gzip' or 'plain', and for a compressed file whether it holds BAM."""
    with open(path, "rb") as f:
        head = f.read(18)
    if head[:2] != b"\x1f\x8b":
        return "plain"
    return "bgzf" if len(head) >= 16 and head[3] & 4 and head[12:16] == b"BC\x02\x00" else "gzip"


def is_cram(path):
    with open(path, "rb") as f:
        return f.read(4) == b"CRAM"


def gunzip_to(path, dst):
    with open(dst, "wb") as f:
        subprocess.run(["gzip", "-dc", path], stdout=f, stderr=subprocess.DEVNULL)
    return dst


def dir_bytes_diff(o, p):
    """Every file the command left in its directory: the same names, each byte-identical (the BGZF blocks too, so the
    compression level and block layout count)."""
    skip = {"stdout", os.path.basename(o["in_path"])}
    lo = sorted(f for f in os.listdir(o["work"]) if f not in skip and not f.endswith("~"))
    lp = sorted(f for f in os.listdir(p["work"]) if f not in skip and not f.endswith("~"))
    if lo != lp:
        return f"files differ: oracle {lo} port {lp}\n"
    for name in lo:
        a, b = os.path.join(o["work"], name), os.path.join(p["work"], name)
        if os.path.isdir(a) or os.path.isdir(b):
            continue
        why = files_diff(a, b)
        if why:
            return f"{name}: " + why
    return None


def dir_diff(o, p):
    """Every file the command left in its directory (outputs, and temporary files it failed to remove): the same
    names, and each the same: BAM decoded, gzip/BGZF text decompressed (container kind must match), else bytes."""
    skip = {"stdout", os.path.basename(o["in_path"]), os.path.basename(o["in_path"]) + ".fai",
            os.path.basename(o["in_path"]) + ".gzi"}
    # Names ending in "~" are the harness's own scratch (decompressed copies, reference indexes), written next to the
    # outputs while comparing; with two ports in one run the oracle's directory already holds the first port's.
    lo = sorted(f for f in os.listdir(o["work"]) if f not in skip and not f.endswith("~"))
    lp = sorted(f for f in os.listdir(p["work"]) if f not in skip and not f.endswith("~"))
    if lo != lp:
        return f"files differ: oracle {lo} port {lp}\n"
    for name in lo:
        a, b = os.path.join(o["work"], name), os.path.join(p["work"], name)
        if os.path.isdir(a) or os.path.isdir(b):
            continue
        ka, kb = sniff(a), sniff(b)
        if ka != kb:
            return f"{name}: oracle wrote {ka}, port {kb}\n"
        if name.endswith((".bai", ".csi", ".tbi")) and name[:-4] in lo and filecmp.cmp(a[:-4], b[:-4], shallow=False):
            # An index written with its BAM/VCF whose data file is byte-identical to the oracle's: the oracle's own
            # index, byte for byte (CSI/TBI decompressed). htslib's on-the-fly index can differ from a re-index of
            # the same file (unthreaded BGZF SAM pushes a line that ends a block as that block's end).
            why = idx_diff(a, b) if name.endswith((".csi", ".tbi")) else files_diff(a, b)
        elif name.endswith((".bai", ".csi", ".tbi")) and name[:-4] in lo:
            # An index written with its BAM/VCF (--write-index, or index after view): offsets depend on the BGZF
            # blocks, which are the port's own, so it must equal the oracle's index of the port's file.
            ref = b + ".oracle~"
            target = os.path.join(p["work"], name[:-4])
            with open(target, "rb") as f:
                head = subprocess.run(["gzip", "-dc"], stdin=f, capture_output=True).stdout[:4]
            if head == b"BAM\x01" or name.endswith((".bam.bai", ".bam.csi")) or name[:-4].endswith(".sam.gz"):
                # BAM or BGZF SAM: samtools index, with -c for a .csi (--write-index's default).
                subprocess.run([ORACLE, "index"] + (["-c"] if name.endswith(".csi") else []) + ["-o", ref, target],
                               capture_output=True)
            else:
                subprocess.run([ORACLE_BCF, "index", "-f"] + (["-t"] if name.endswith(".tbi") else []) + ["-o", ref, target],
                               capture_output=True)
            why = idx_diff(ref, b) if name.endswith((".csi", ".tbi")) else files_diff(ref, b)
        elif name.endswith(".crai") and name[:-5] in lo:
            # A .crai written with its CRAM: the oracle's own when the CRAMs are byte-identical, else the oracle's
            # samtools index of the port's CRAM (htslib's threaded CRAM output differs from run to run).
            if filecmp.cmp(a[:-5], b[:-5], shallow=False):
                why = files_diff(a, b)
            else:
                ref = b + ".oracle~"
                subprocess.run([ORACLE, "index", "-o", ref, os.path.join(p["work"], name[:-5])], capture_output=True)
                why = files_diff(ref, b)
        elif name.endswith((".csi", ".tbi")):
            why = idx_diff(a, b)
        elif ka == "plain" and is_cram(a) and is_cram(b):
            # CRAM: decoded by the oracle (the reference found by the @SQ UR path, or embedded)
            why = decoded_diff(a, b)
        elif ka == "plain" or name.endswith(".bai"):
            why = files_diff(a, b)
        else:
            with open(a, "rb") as f:
                magic = subprocess.run(["gzip", "-dc"], stdin=f, capture_output=True).stdout[:4]
            if magic == b"BAM\x01":
                why = decoded_diff(a, b)
            elif magic[:3] == b"BCF" or name.endswith((".vcf.gz", ".bcf")):
                why = vcf_diff(a, b)
            else:
                why = files_diff(gunzip_to(a, a + ".txt~"), gunzip_to(b, b + ".txt~"))
        if why:
            return f"{name}: {why}"
    return None


def make_shared(args, m, tmp):
    """Inputs derived from the input by the oracle, at one path for every implementation (so @PG CL lines agree)."""
    shared = {}
    if "{hdr}" in args:  # the input's header with one more @CO line
        h = subprocess.run([ORACLE, "view", "-H", "--no-PG", m["path"]], capture_output=True).stdout
        shared["hdr"] = os.path.join(tmp, "new_header.sam")
        with open(shared["hdr"], "wb") as f:
            f.write(h + b"@CO\treheadered by the hts-conformance harness\n")
    if "{names}" in args:  # every 5th read name, and one that is in no file
        names = subprocess.run([ORACLE, "view", m["path"]], capture_output=True).stdout.split(b"\n")
        picked = list(dict.fromkeys(l.split(b"\t", 1)[0] for l in names if l))[::5]
        shared["names"] = os.path.join(tmp, "names.txt")
        with open(shared["names"], "wb") as f:
            f.write(b"".join(n + b"\n" for n in picked) + b"no_such_read_name\n")
    if "{viewbed}" in args:
        # view -L / -M: a BED from the input's reads, as GenACGT's lists of Y sites are made: every 7th placed read's
        # first base, every 13th one's window (overlapping and adjacent intervals), every 31st as a "CHROM POS" line
        # (1-based, bedidx's other format), a contig no file has, a comment and a track line.
        recs = subprocess.run([ORACLE, "view", m["path"]], capture_output=True).stdout.split(b"\n")
        lines = ["# sites", "track name=sites"]
        for i, l in enumerate(recs):
            f = l.split(b"\t")
            if len(f) < 4 or f[2] == b"*":
                continue
            c, p = f[2].decode(errors="replace"), int(f[3])
            if i % 7 == 0:
                lines.append(f"{c}\t{max(p - 1, 0)}\t{p}")
            if i % 13 == 0:
                lines.append(f"{c}\t{p + 5}\t{p + 300}")
            if i % 31 == 0 and p > 0:
                lines.append(f"{c} {p}")
        lines.append("no_such_contig_xyz\t10\t20")
        shared["viewbed"] = os.path.join(tmp, "view.bed")
        with open(shared["viewbed"], "w") as f:
            f.write("".join(l + "\n" for l in lines))
    if "{reg2}" in args or "{reg3}" in args or "{regbed}" in args:
        # Region/target files as GenACGT writes them: CHROM<TAB>POS (every 3rd record, one past the end, a missing
        # contig), CHROM<TAB>BEG<TAB>END (1-based, inclusive), and a 0-based BED by its extension.
        sites = vcf_sites(m["path"])
        pick = sites[::3]
        two = [f"{c}\t{p}" for c, p in pick] + ([f"{sites[-1][0]}\t{sites[-1][1] + 1000000}"] if sites else []) \
            + ["no_such_contig_xyz\t5"]
        three = [f"{c}\t{p}\t{p + 5}" for c, p in pick[::2]]
        bed = [f"{c}\t{p - 1}\t{p + 2}" for c, p in pick[1::2]]
        for k, lines, ext in (("reg2", two, ".tsv"), ("reg3", three, ".tsv"), ("regbed", bed, ".bed")):
            shared[k] = os.path.join(tmp, k + ext)
            with open(shared[k], "w") as f:
                f.write("".join(l + "\n" for l in lines))
    if "{samples}" in args:  # every other sample, and one that is in no file
        r = subprocess.run([ORACLE_BCF, "query", "-l", m["path"]], capture_output=True, text=True)
        shared["samples"] = os.path.join(tmp, "samples.txt")
        with open(shared["samples"], "w") as f:
            f.write("".join(s + "\n" for s in r.stdout.splitlines()[::2]))
    if "{gx_" in args:
        # The files GenACGT writes for mpileup and call (PipelineExport, MicroarrayExport.ploidyFile): -G maps every read
        # group of the input (by its path, as given to mpileup) to one sample; -S gives that sample's sex; the ploidy file
        # makes X haploid in males outside a pseudo-autosomal start (the first 10 kb here: the synthetic genome's PAR),
        # Y haploid in males and absent in females, the mitochondrion haploid; -R sites are covered positions.
        sq = subprocess.run([ORACLE, "view", "-H", m["path"]], capture_output=True, text=True).stdout
        contigs = []
        for line in sq.splitlines():
            if line.startswith("@SQ"):
                f = dict(x.split(":", 1) for x in line.split("\t")[1:] if ":" in x)
                contigs.append((f.get("SN", ""), int(f.get("LN", "0"))))
        names = {n for n, _ in contigs}
        ploidy = []
        for n, ln in contigs:
            if n in ("chrX", "X"):
                ploidy.append(f"{n}\t{10001 if ln > 10000 else 1}\t{ln}\tM\t1")
            elif n in ("chrY", "Y"):
                ploidy += [f"{n}\t1\t{ln}\tM\t1", f"{n}\t1\t{ln}\tF\t0"]
            elif n in ("chrM", "MT"):
                ploidy += [f"{n}\t1\t{ln}\tM\t1", f"{n}\t1\t{ln}\tF\t1"]
        ploidy += ["*\t*\t*\tM\t2", "*\t*\t*\tF\t2"]
        # AlphaMissense and the health reads name the sample by the BAM's own @RG SM (no -G): {gx_sm_m}. A file with
        # no @RG is named by its path, as mpileup names it.
        sm = next((x[3:] for line in sq.splitlines() if line.startswith("@RG")
                   for x in line.split("\t")[1:] if x.startswith("SM:")), m["path"])
        files = {"{gx_rg}": ("rg.txt", f"*\t{m['path']}\tGX\n"), "{gx_samples_m}": ("samples_m.txt", "GX\tM\n"),
                 "{gx_sm_m}": ("sm_m.txt", f"{sm}\tM\n"),
                 "{gx_samples_f}": ("samples_f.txt", "GX\tF\n"), "{gx_ploidy}": ("ploidy.txt", "\n".join(ploidy) + "\n")}
        if "{gx_sites}" in args:  # every k-th covered position (at most about 4,000), in the file's order
            d = subprocess.run([ORACLE, "depth", m["path"]], capture_output=True, text=True).stdout.splitlines()
            step = max(1, len(d) // 4000)
            pos = [l.split("\t")[:2] for l in d[::step]]
            files["{gx_sites}"] = ("sites.tsv", "".join(f"{c}\t{p}\n" for c, p in pos if c in names))
        for k, (fn, text) in files.items():
            shared[k] = os.path.join(tmp, fn)
            with open(shared[k], "w") as f:
                f.write(text)
    if "{flist}" in args:  # concat -f: the two halves
        shared["flist"] = os.path.join(tmp, "files.txt")
        with open(shared["flist"], "w") as f:
            f.write(m["path"] + "\n" + m.get("path2", "") + "\n")
    return shared


MB_VIEW = re.compile(r"view -O bam,level=(\d)(?: -o (\S+))? -")


def fuse_mb_args(stages):
    """A fuse_mb case's command for a port: `minibwa map A [| fixmate -m -u - -] [| view -O bam,level=N [-o OUT] -]` as
    the port's one process `minibwa map --rs-fixmate --rs-output-fmt bam,level=N [-o OUT] A` (fixmate -u to stdout:
    level 0, as samtools writes it)."""
    first, rest, opts = stages[0][len("minibwa map "):], stages[1:], []
    level, out = None, None
    if rest and rest[0] == "fixmate -m -u - -":
        opts.append("--rs-fixmate")
        rest, level = rest[1:], "0"
    m = MB_VIEW.fullmatch(rest[0]) if rest else None
    if m:
        level, out = m.group(1), m.group(2)
        rest = rest[1:]
    if level is None or rest:
        raise SystemExit(f"fuse_mb case not minibwa map | fixmate -m -u - - | view -O bam,level=N -o OUT -: {' | '.join(stages)}")
    opts += ["--rs-output-fmt", f"bam,level={level}"] + (["-o", out] if out else [])
    return "minibwa map " + " ".join(opts) + " " + first


def fuse_args(args):
    """A fuse_ case's command for a port: `bcftools mpileup A | bcftools call B [| rest]` as the port's one-process
    `bcftools mpileup-call A -- B [| rest]`, with the same arguments; fuse_mb ones as fuse_mb_args says."""
    stages = args.split(" | ")
    if stages[0].startswith("minibwa map "):
        return fuse_mb_args(stages)
    mp, ca = "bcftools mpileup ", "bcftools call "
    if not (stages[0].startswith(mp) and len(stages) > 1 and stages[1].startswith(ca)):
        raise SystemExit(f"fuse_ case without mpileup | call: {args}")
    first = "bcftools mpileup-call " + stages[0][len(mp):] + " -- " + stages[1][len(ca):]
    return " | ".join([first] + stages[2:])


ALSO_OPT = re.compile(r" --rs-also-output(?:-fmt)? (\S+)| --rs-also-output-optional")


def also_args(args):
    """An also_ case's commands for the oracle: (the command without the port's --rs-also-output options, the same
    command writing what the port writes as its second output: `-O FMT` after the command's name, FMT from
    --rs-also-output-fmt or the file's extension, and the second output in place of -o's value, or else of the last
    operand). Options and the output are those of the last stage."""
    stages = args.split(" | ")
    last = stages[-1]
    path = re.search(r" --rs-also-output (\S+)", last)
    if not path:
        raise SystemExit(f"also_ case without --rs-also-output: {args}")
    fmt = re.search(r" --rs-also-output-fmt (\S+)", last)
    fmt = fmt.group(1) if fmt else ("cram" if re.search(r"\.cram(?:\}|##|$)", path.group(1).lower()) else
                                    "sam" if re.search(r"\.sam(?:\}|##|$)", path.group(1).lower()) else "bam")
    plain = ALSO_OPT.sub("", last)
    cmd, rest = plain.split(" ", 1)
    if re.search(r" -o \S+", plain):  # the output as -o's value (sort), else the last operand (markdup)
        rest = re.sub(r"(^| )-o \S+", lambda m: f"{m.group(1)}-o {path.group(1)}", rest, count=1)
        second = f"{cmd} -O {fmt} {rest}"
    else:
        second = f"{cmd} -O {fmt} {rest.rsplit(' ', 1)[0]} {path.group(1)}"
    return " | ".join(stages[:-1] + [plain]), " | ".join(stages[:-1] + [second])


def fuse_code(code, whole=False):
    """The exit codes of the oracle's `mpileup | call [| rest]` as the fused command gives them: mpileup's when it
    failed (not by SIGPIPE, which means call stopped first), else call's; the codes of later stages kept. `whole` (a
    fuse_mb case, every stage in one process): the first stage's code that is a failure and not SIGPIPE, else 0."""
    if not isinstance(code, tuple) or len(code) < 2:
        return code
    if whole:
        return next((c for c in code if c not in (0, -13)), 0)
    m, c, *rest = code
    head = m if m not in (0, -13) else c
    return (head, *rest) if rest else head


def one(case, inst, impls, timeout):
    iid, m, args = inst
    results = {}
    fused = case["id"].startswith("fuse_")
    # also_ cases: the port writes a second output (--rs-also-output, this port only), the oracle two runs (also_args)
    also = case["id"].startswith("also_")
    with tempfile.TemporaryDirectory(prefix="hp-") as tmp:
        shared = make_shared(args, m, tmp)
        runs = {}
        for name, binary in [("c", ORACLE)] + [(k, IMPLS[k]) for k in impls]:
            work = os.path.join(tmp, name)
            os.makedirs(work)
            oracle = os.path.realpath(binary) == os.path.realpath(ORACLE)
            a = fuse_args(args) if fused and not oracle else args
            if also and oracle:
                # the oracle writes the port's two outputs in two runs; the second one's files join the first's
                a, second = also_args(args)
                work2 = os.path.join(tmp, name + "-also")
                os.makedirs(work2)
                run(binary, second, m, work2, timeout, shared, case["compare"].startswith("copy_"))
            runs[name] = run(binary, a, m, work, timeout, shared, case["compare"].startswith("copy_"))
            if also and oracle:
                for f in os.listdir(work2):
                    if f != "stdout" and not os.path.exists(os.path.join(work, f)):
                        shutil.move(os.path.join(work2, f), os.path.join(work, f))
            if fused and oracle:
                runs[name]["code"] = fuse_code(runs[name]["code"], whole=case["id"].startswith("fuse_mb"))
        expect = None  # the oracle's run as the port is to match it (expect htslib#2240, minibwa map usage, above)
        rule = EXPECT.get((case["id"], iid)) or EXPECT.get((case["id"], "*"), "")
        if rule.startswith("expect serial "):  # the oracle without threads (serial_args); htslib#2240 still applies
            work = os.path.join(tmp, "c-serial")
            os.makedirs(work)
            expect = run(ORACLE, serial_args(args), m, work, timeout, shared, case["compare"].startswith("copy_"))
            if EXPECT.get((case["id"], "*"), "").startswith("expect htslib#2240"):
                expect["stderr"] = expect_htslib_2240(expect["stderr"])
        elif rule.startswith("expect htslib#2240"):
            expect = dict(runs["c"], stderr=expect_htslib_2240(runs["c"]["stderr"]))
        elif rule.startswith("expect minibwa map usage"):
            expect = expect_mb_map_usage(runs["c"])
        serial = rule.startswith("expect serial ")
        for k in impls:
            oracle = os.path.realpath(IMPLS[k]) == os.path.realpath(ORACLE)
            # The oracle checked against itself is held to its own run, except under "expect serial": its threaded
            # run is what differs there (and differs from run to run), so it is compared with the run without threads
            # and a mismatch is counted as known.
            why = compare(case, expect if expect and (serial or not oracle) else runs["c"], runs[k])
            results[k] = dict(ok=why is None, why=why, secs=runs[k]["secs"], argv=runs[k]["argv"],
                              ocode=runs["c"]["code"], pcode=runs[k]["code"], known=serial and oracle)
        results["c"] = dict(secs=runs["c"]["secs"], code=runs["c"]["code"])
    return case["id"], iid, results


def clock(s):
    s = int(s)
    return f"{s // 3600}:{s // 60 % 60:02}:{s % 60:02}" if s >= 3600 else f"{s // 60}:{s % 60:02}"


class Progress:
    """Progress on stderr. On a terminal one line redrawn in place; anywhere else (a CI log, a file) a plain line every
    PERIOD seconds, which a log shows as it is. Inputs over 50 MB run one at a time after the others, so the time left
    is estimated from the pace of the part under way."""
    PERIOD = 30
    WIDTH = 24
    QUIET_FAILS = 20  # with --quiet, FAIL lines beyond this many are only counted

    def __init__(self, small, big, quiet=False):
        self.small, self.big, self.total = small, big, small + big
        self.done = self.failed = 0
        self.quiet = quiet
        self.tty = sys.stderr.isatty()
        self.started = self.part_started = self.shown = time.monotonic()

    def line(self, now):
        n, total = self.done, self.total
        fill = self.WIDTH * n // total if total else self.WIDTH
        text = f"[{'#' * fill}{'.' * (self.WIDTH - fill)}] {n:,}/{total:,} {100 * n // max(total, 1):3}%  {clock(now - self.started)}"
        if n == total:
            text += "  done"
        elif n < self.small:
            text += f"  about {clock((now - self.part_started) / n * (self.small - n)) if n else '?'} left"
            if self.big:
                text += f", then {self.big:,} over 50 MB"
        else:
            k = n - self.small
            text += f"  over 50 MB: {k}/{self.big}"
            if k:
                text += f", about {clock((now - self.part_started) / k * (self.big - k))} left"
        if self.failed:
            text += f"  {self.failed} failed"
        return text

    def show(self, now):
        if self.tty:
            cols = shutil.get_terminal_size((100, 24)).columns - 1
            sys.stderr.write("\r\033[K" + self.line(now)[:cols] + ("\n" if self.done == self.total else ""))
        else:
            sys.stderr.write(self.line(now) + "\n")
        sys.stderr.flush()

    def step(self, failures):
        """One input done; failures: lines naming its unexpected failures, printed at once."""
        now = time.monotonic()
        self.done += 1
        if self.done == self.small:
            self.part_started = now
        for f in failures:
            self.failed += 1
            if self.quiet and self.failed > self.QUIET_FAILS:
                continue
            sys.stderr.write(("\r\033[K" if self.tty else "") + "FAIL " + f + "\n")
        if self.quiet:
            if self.done == self.total and self.failed > self.QUIET_FAILS:
                sys.stderr.write(f"... {self.failed - self.QUIET_FAILS} more FAIL lines not shown (harness/out/failures)\n")
            return
        if self.done == self.total or now - self.shown >= (0.25 if self.tty else self.PERIOD):
            self.shown = now
            self.show(now)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--impl", default=",".join(k for k, v in IMPLS.items() if os.access(v, os.X_OK)))
    ap.add_argument("--case")
    ap.add_argument("--file")
    ap.add_argument("--slice", type=int)
    ap.add_argument("--skip-slice", default="", help="comma-separated slices to leave out (a port that lacks them yet)")
    ap.add_argument("--jobs", type=int, default=max(1, os.cpu_count() // 2))
    ap.add_argument("--timeout", type=float, default=300)
    ap.add_argument("--max-files", type=int, help="at most N inputs per case (quick runs)")
    ap.add_argument("--shard", help="I/N: every N-th input from the I-th (N CI jobs split one run)")
    ap.add_argument("--quiet", action="store_true",
                    help="no progress, and of the per-case table only the cases with unexpected failures; FAIL lines and the total as usual")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--bench", action="store_true", help="time each case on synth_big only, 3 runs, median")
    a = ap.parse_args()
    impls = []
    for i in a.impl.split(","):
        if "=" in i:  # NAME=PATH: any samtools-compatible binary
            i, path = i.split("=", 1)
            IMPLS[i] = os.path.abspath(os.path.expanduser(path))
        if i and i not in ("c",):
            impls.append(i)
    for i in impls:
        if i not in IMPLS:
            raise SystemExit(f"{i}: unknown implementation; give it as {i}=PATH")
        if not os.access(IMPLS[i], os.X_OK):
            raise SystemExit(f"{i}: no binary at {IMPLS[i]}")
    skip = {int(x) for x in a.skip_slice.split(",") if x}
    cases = [c for c in load_spec() if (not a.case or re.search(a.case, c["id"])) and (not a.slice or c["slice"] == a.slice)
             and c["slice"] not in skip]
    manifest = load_manifest()
    if a.bench:
        manifest = [m for m in manifest if m["name"] == "synth_big"]
    work = []
    for c in cases:
        insts = expand(c, manifest, a.file)
        if a.max_files:
            insts = insts[: a.max_files]
        work += [(c, i) for i in insts] * (3 if a.bench else 1)
    if a.shard:
        mo = re.fullmatch(r"(\d+)/(\d+)", a.shard)
        if not mo or not 1 <= int(mo[1]) <= int(mo[2]):
            raise SystemExit(f"--shard {a.shard}: give it as I/N, 1 <= I <= N")
        if a.bench:
            raise SystemExit("--shard does not go with --bench")
        work = work[int(mo[1]) - 1::int(mo[2])]
    if a.list:
        for c, (iid, m, args) in work:
            print(c["id"], iid, args)
        return
    if not impls:
        raise SystemExit("no port binaries built yet")
    for k in impls:  # only this run's ports: an rs run and a go run may go side by side
        shutil.rmtree(os.path.join(OUT, "failures", k), ignore_errors=True)
    known = load_known()
    tally = {}
    times = {}
    started = time.monotonic()
    big = lambda w: os.path.getsize(w[1][1]["path"]) > 50e6
    def guarded(w):
        free = shutil.disk_usage(tempfile.gettempdir()).free
        if free < 2 * 2**30:
            raise SystemExit(f"stopping: {free / 2**30:.1f} GiB free on the temp disk")
        return one(w[0], w[1], impls, a.timeout)
    small = [w for w in work if not big(w)]
    # In a fixed shuffled order: the spec lists quick cases first and mpileup last, so in its own order the pace, and
    # with it the time left, would be far off until the end.
    random.Random(0).shuffle(small)
    large = [w for w in work if big(w)]
    jobs = 1 if a.bench else a.jobs
    print((f"shard {a.shard}: " if a.shard else "") + f"{len(work):,} inputs, each run by C and by {', '.join(impls)}, "
          + f"{jobs} at a time" + (f"; the {len(large):,} over 50 MB one at a time at the end" if large else ""),
          file=sys.stderr, flush=True)
    progress = Progress(len(small), len(large), a.quiet)
    def results():
        # Small inputs side by side, taken as they finish; inputs over 50 MB one at a time (each run holds its outputs
        # on disk).
        ex = cf.ThreadPoolExecutor(jobs)
        try:
            for f in cf.as_completed([ex.submit(guarded, w) for w in small]):
                yield f.result()
        finally:
            ex.shutdown(cancel_futures=True)
        for w in large:
            yield guarded(w)
    if True:
        for cid, iid, res in results():
            unexpected = []
            for k in impls:
                t = tally.setdefault(cid, {}).setdefault(k, [0, 0, 0])
                t[1] += 1
                times.setdefault(cid, {}).setdefault(k, []).append(res[k]["secs"])
                if res[k]["ok"]:
                    t[0] += 1
                else:
                    is_known = (cid, iid) in known or res[k].get("known")
                    if is_known:
                        t[2] += 1
                    d = os.path.join(OUT, "failures", k, cid + ("-known" if is_known else ""))
                    os.makedirs(d, exist_ok=True)
                    path = os.path.join(d, re.sub(r"[^\w.#-]", "_", iid) + ".txt")
                    with open(path, "w") as f:
                        f.write("$ " + " ".join(shlex.quote(x) for x in res[k]["argv"]) + "\n" + res[k]["why"])
                    if not is_known:
                        unexpected.append(f"{k} {cid} {iid}: {os.path.relpath(path, ROOT)}")
            times.setdefault(cid, {}).setdefault("c", []).append(res["c"]["secs"])
            progress.step(unexpected)
    w = max([len(c) for c in tally] + [4])
    print(f"{'case':<{w}}  " + "  ".join(f"{k:>12}" for k in impls) + ("   time vs C" if a.bench else ""))
    for cid in [c["id"] for c in cases if c["id"] in tally]:
        cells = []
        for k in impls:
            ok, n, kn = tally[cid][k]
            cells.append(f"{ok:>5}/{n:<5}{'  ' if ok + kn == n else ' x'}" + (f" ({kn} known)" if kn else ""))
        extra = ""
        if a.bench:
            med = lambda xs: sorted(xs)[len(xs) // 2]
            c0 = med(times[cid]["c"])
            extra = f"   C {c0:.2f}s " + " ".join(f"{k} {med(times[cid][k]) / c0:.2f}x" for k in impls)
        if a.quiet and all(tally[cid][k][0] + tally[cid][k][2] == tally[cid][k][1] for k in impls):
            continue
        print(f"{cid:<{w}}  " + "  ".join(cells) + extra)
    totals = {k: [sum(tally[c][k][i] for c in tally) for i in range(3)] for k in impls}
    print("total  " + "  ".join(f"{k}: {ok}/{n}" + (f" ({kn} known)" if kn else "") for k, (ok, n, kn) in totals.items())
          + f"   ({time.monotonic() - started:.0f}s)")
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, f"summary-{'-'.join(impls)}.json"), "w") as f:
        json.dump(dict(tally=tally, totals=totals), f, indent=1)
    sys.exit(0 if all(ok + kn == n for ok, n, kn in totals.values()) else 1)


if __name__ == "__main__":
    main()
