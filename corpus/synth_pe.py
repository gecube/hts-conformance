"""Synthetic paired-end SAM for slice 3 (collate, fixmate, markdup, fastq): real templates in the order an aligner
writes them (each name's records together, R1 then R2 mostly), with duplicates (optical ones close on the same tile,
others anywhere), supplementary and secondary alignments, unmapped mates, single-end reads, QC failures, reads
already flagged as duplicates, read groups in two libraries and barcodes. Deterministic for a seed.

Usage: python3 -I corpus/synth_pe.py N_TEMPLATES SEED [binned] > out.sam
       python3 -I corpus/synth_pe.py edge > out.sam      # hand-made corner cases for fixmate's sanitizer and mates
"""
import random
import sys

CONTIGS = [("chr1", 248956422), ("chr2", 242193529), ("chrX", 156040895), ("chrM", 16569),
           ("chrUn_KI270302v1", 2274), ("chrY", 57227415)]
BASES = "ACGT"


def header(out, extra=()):
    out.write("@HD\tVN:1.6\tSO:unsorted\tGO:query\n")
    for name, length in CONTIGS:
        out.write(f"@SQ\tSN:{name}\tLN:{length}\n")
    out.write("@RG\tID:rg1\tSM:S1\tLB:lib1\tPL:ILLUMINA\n@RG\tID:rg2\tSM:S1\tLB:lib2\tPL:ILLUMINA\n"
              "@RG\tID:rg3\tSM:S1\tLB:lib1\tPL:ILLUMINA\n")
    out.write("@PG\tID:bwa\tPN:bwa\tVN:0.7.17\tCL:bwa mem ref.fa r1.fq r2.fq\n")
    for line in extra:
        out.write(line + "\n")


def edge(out):
    """Corner cases written by hand: each line is one record (fields after the name), grouped by name."""
    header(out)
    q = "I" * 20
    s = "ACGTACGTAC" * 2
    recs = [
        # A plain FR pair with stale mate fields, MQ/MC/ms/ct tags to be replaced.
        ("p1", 67, "chr1", 1000, 60, "20M", "chr2", 5, 999, s, q, "MC:Z:5M\tMQ:i:3\tms:i:1\tct:Z:x\tRG:Z:rg1"),
        ("p1", 147, "chr1", 1200, 30, "10M2I8M", "=", 1000, -220, s, q, "RG:Z:rg1"),
        # Read 2 first; mate on another contig.
        ("p2", 145, "chr2", 500, 20, "20M", "chr1", 3000, 0, s, q, ""),
        ("p2", 97, "chr1", 3000, 25, "5S15M", "chr2", 500, 0, s, q, ""),
        # One mate unmapped with a CIGAR, MD and NM still on it (sanitize clears them), placed at its mate.
        ("p3", 73, "chrX", 777, 60, "20M", "=", 777, 0, s, q, "NM:i:0\tMD:Z:20\tAS:i:20"),
        ("p3", 133, "chrX", 777, 40, "20M", "=", 777, 0, s, q, "NM:i:1\tMD:Z:5A14\tCG:Z:x\tSM:i:3"),
        # Both unmapped, no position.
        ("p4", 77, "*", 0, 0, "*", "*", 0, 0, s, q, ""),
        ("p4", 141, "*", 0, 0, "*", "*", 0, 0, s, q, ""),
        # RNAME * but a position (pos fix), and a mapped read past the end of chrM (trimmed to soft clips).
        ("p5", 65, "*", 50, 60, "20M", "chrM", 16560, 0, s, q, ""),
        ("p5", 129, "chrM", 16560, 60, "20M", "*", 50, 0, s, q, ""),
        # Entirely past the end of a contig (becomes unmapped), with = and X ops to collapse.
        ("p6", 99, "chrUn_KI270302v1", 2280, 60, "10=1X9=", "=", 2200, 0, s, q, ""),
        ("p6", 147, "chrUn_KI270302v1", 2200, 60, "10M10M", "=", 2280, 0, s, q, ""),
        # Three primaries under one name; secondary and supplementary alignments with SA tags and hard clips.
        ("p7", 99, "chr1", 9000, 60, "20M", "=", 9100, 120, s, q, "SA:Z:chr2,700,+,10H10M,30,0;"),
        ("p7", 2147, "chr2", 700, 30, "10H10M", "=", 9100, 0, s[10:], q[10:], "SA:Z:chr1,9000,+,20M,60,0;"),
        ("p7", 355, "chrX", 4000, 0, "20M", "=", 9100, 0, "*", "*", ""),
        ("p7", 147, "chr1", 9100, 60, "20M", "=", 9000, -120, s, q, ""),
        ("p7", 65, "chr1", 9300, 60, "20M", "=", 9000, 0, s, q, ""),
        # An orphan: paired flag, no mate in the file.
        ("p8", 89, "chr2", 800, 60, "20M", "=", 900, 0, s, q, ""),
        # Single-end reads, and one with a stale mate position.
        ("s1", 0, "chr1", 50000, 60, "20M", "*", 0, 0, s, q, ""),
        ("s2", 16, "chr1", 50000, 60, "20M", "chr2", 10, 100, s, q, "MQ:i:9"),
        # RF and FF orientations (proper-pair flag cleared unless -p), overlapping mates.
        ("p9", 83, "chr1", 60000, 60, "20M", "=", 60030, 50, s, q, ""),
        ("p9", 163, "chr1", 60030, 60, "20M", "=", 60000, -50, s, q, ""),
        ("pa", 67, "chr1", 61000, 60, "20M", "=", 61010, 30, s, q, ""),
        ("pa", 131, "chr1", 61010, 60, "20M", "=", 61000, -30, s, q, ""),
        # Low qualities (ms only counts >= 15), SEQ/QUAL '*'.
        ("pb", 99, "chr1", 62000, 60, "20M", "=", 62100, 120, s, "#" * 10 + "5" * 10, ""),
        ("pb", 147, "chr1", 62100, 60, "20M", "=", 62000, -120, s, "*", ""),
        # Already a duplicate, QC fail.
        ("pc", 1635, "chr1", 63000, 60, "20M", "=", 63100, 120, s, q, ""),
        ("pc", 1683, "chr1", 63100, 60, "20M", "=", 63000, -120, s, q, ""),
        # Unmapped read whose mate is mapped, but unmapped placed elsewhere.
        ("pd", 105, "chr1", 64000, 60, "20M", "chr2", 1, 0, s, q, ""),
        ("pd", 165, "chr2", 1, 0, "*", "chr1", 64000, 0, s, q, ""),
    ]
    for r in recs:
        f = [r[0]] + [str(x) for x in r[1:11]]
        out.write("\t".join(f) + ("\t" + r[11] if r[11] else "") + "\n")


def main():
    if sys.argv[1] == "edge":
        return edge(sys.stdout)
    n = int(sys.argv[1])
    rng = random.Random(int(sys.argv[2]))
    binned = len(sys.argv) > 3 and sys.argv[3] == "binned"
    out = sys.stdout
    header(out)
    windows = []
    for name, length in CONTIGS:
        for _ in range(2 if length > 100000 else 1):
            start = rng.randrange(1, max(2, length - 300000))
            windows.append((name, start, min(length, start + 300000)))
    tiles = [1101, 1102, 1103, 1201, 2101, 2102]

    def qual(length, low=False):
        if binned:
            return "".join(rng.choice("+5?FFFFF") for _ in range(length))
        return "".join(chr(33 + (rng.randrange(2, 14) if low else rng.randrange(2, 42))) for _ in range(length))

    def seq(length):
        return "".join(rng.choice(BASES) if rng.random() > 0.003 else "N" for _ in range(length))

    def name(tile, x, y, lane=1):
        return f"SIM:1:FC1:{lane}:{tile}:{x}:{y}"

    def cigar(length):
        r = rng.random()
        if r < 0.80:
            return [(length, "M")]
        if r < 0.90:
            s = rng.randrange(1, 30)
            return [(s, "S"), (length - s, "M")]
        if r < 0.95:
            s = rng.randrange(1, 30)
            return [(length - s, "M"), (s, "S")]
        if length <= 30:
            return [(length, "M")]
        a, ins = rng.randrange(10, length - 10), rng.randrange(1, 4)
        return [(a, "M"), (ins, "I"), (length - a - ins - 3, "M"), (3, "S")]

    def cstr(c):
        return "".join(f"{n}{op}" for n, op in c)

    def span(c):
        return sum(n for n, op in c if op in "MDN=X")

    templates = []
    for t in range(n):
        tile = rng.choice(tiles)
        x, y = rng.randrange(1000, 30000), rng.randrange(1000, 30000)
        length = rng.choice([100, 100, 100, 150]) if rng.random() > 0.03 else rng.randrange(40, 151)
        rg = rng.choice(["rg1", "rg1", "rg2", "rg3"])
        bc = "".join(rng.choice(BASES) for _ in range(8)) if rng.random() < 0.3 else None
        contig, wb, we = rng.choice(windows)
        clen = dict(CONTIGS)[contig]
        frag = max(length, int(rng.gauss(350, 80)))
        kind = rng.random()
        c1, c2 = cigar(length), cigar(length)
        pos1 = rng.randrange(wb, max(wb + 1, min(we, clen - frag - 1)))
        pos2 = pos1 + frag - span(c2)
        rev1 = rng.random() < 0.5
        layout = dict(kind="pair", contig=contig, pos1=pos1, pos2=max(1, pos2), c1=c1, c2=c2, rev1=rev1, rev2=not rev1)
        if kind < 0.04:
            layout["rev2"] = layout["rev1"]  # FF / RR
        elif kind < 0.06:  # RF: the reverse read on the left
            layout["rev1"], layout["rev2"] = True, False
        elif kind < 0.09:  # mate on another contig
            c2n, b2, e2 = rng.choice(windows)
            layout["contig2"], layout["pos2"] = c2n, rng.randrange(b2, max(b2 + 1, min(e2, dict(CONTIGS)[c2n] - 200)))
        elif kind < 0.13:
            layout["kind"] = "mate_unmapped"
        elif kind < 0.14:
            layout["kind"] = "both_unmapped"
        elif kind < 0.17:
            layout["kind"] = "single"
        extra = dict(supp=rng.random() < 0.03, sec=rng.random() < 0.02, qcfail=rng.random() < 0.01,
                     olddup=rng.random() < 0.02, r2first=rng.random() < 0.1, low=rng.random() < 0.05)
        copies = 1
        if layout["kind"] in ("pair", "single", "mate_unmapped") and rng.random() < 0.15:
            copies += rng.choice([1, 1, 1, 2, 3, 5])
        for k in range(copies):
            if k == 0:
                nm = name(tile, x, y)
            elif rng.random() < 0.5:  # optical: same tile, close
                nm = name(tile, x + rng.randrange(-120, 121), y + rng.randrange(-120, 121))
            else:
                nm = name(rng.choice(tiles), rng.randrange(1000, 30000), rng.randrange(1000, 30000), lane=rng.choice([1, 2]))
            lay = dict(layout)
            if k > 0 and rng.random() < 0.2:  # a duplicate whose left read is soft-clipped differently, same 5' end
                c = lay["c1"]
                if c[0][1] == "M" and c[0][0] > 20 and not lay["rev1"]:
                    lay["c1"] = [(5, "S"), (c[0][0] - 5, "M")] + c[1:]
                    lay["pos1"] = lay["pos1"] + 5
            templates.append((nm + (f"_{k}" if k and rng.random() < 0.02 else ""), lay, length, rg,
                              bc if (k == 0 or rng.random() < 0.9) else "AAAAAAAA", extra))
    rng.shuffle(templates)
    seen = set()
    for nm, lay, length, rg, bc, extra in templates:
        if nm in seen:
            continue
        seen.add(nm)
        tags = [f"RG:Z:{rg}", f"AS:i:{rng.randrange(0, length + 1)}", f"NM:i:{rng.randrange(0, 4)}"]
        if bc:
            tags.append(f"BC:Z:{bc}")
        common = (0x200 if extra["qcfail"] else 0) | (0x400 if extra["olddup"] else 0)
        s1, s2 = seq(length), seq(length)
        q1, q2 = qual(length, extra["low"]), qual(length, extra["low"])
        mq1, mq2 = rng.choice([60, 60, 60, 37, 20, 0]), rng.choice([60, 60, 60, 37, 20, 0])
        recs = []
        if lay["kind"] == "single":
            f = (0x10 if lay["rev1"] else 0) | common
            recs.append([nm, f, lay["contig"], lay["pos1"], mq1, cstr(lay["c1"]), "*", 0, 0, s1, q1] + tags)
        elif lay["kind"] == "both_unmapped":
            recs.append([nm, 0x4D | common, "*", 0, 0, "*", "*", 0, 0, s1, q1] + tags)
            recs.append([nm, 0x8D | common, "*", 0, 0, "*", "*", 0, 0, s2, q2] + tags)
        elif lay["kind"] == "mate_unmapped":
            f1 = 0x1 | 0x40 | 0x8 | (0x10 if lay["rev1"] else 0) | common
            f2 = 0x1 | 0x80 | 0x4 | (0x20 if lay["rev1"] else 0) | common
            recs.append([nm, f1, lay["contig"], lay["pos1"], mq1, cstr(lay["c1"]), "=", lay["pos1"], 0, s1, q1] + tags)
            recs.append([nm, f2, lay["contig"], lay["pos1"], 0, "*", "=", lay["pos1"], 0, s2, q2] + tags)
        else:
            c2n = lay.get("contig2", lay["contig"])
            same = c2n == lay["contig"]
            p1, p2 = lay["pos1"], lay["pos2"]
            e1, e2 = p1 + span(lay["c1"]) - 1, p2 + span(lay["c2"]) - 1
            tlen = (max(e1, e2) - min(p1, p2) + 1) if same else 0
            proper = 0x2 if same and lay["rev1"] != lay["rev2"] and rng.random() < 0.95 else 0
            f1 = 0x1 | 0x40 | proper | (0x10 if lay["rev1"] else 0) | (0x20 if lay["rev2"] else 0) | common
            f2 = 0x1 | 0x80 | proper | (0x10 if lay["rev2"] else 0) | (0x20 if lay["rev1"] else 0) | common
            stale = rng.random() < 0.1  # mate fields an aligner left wrong (fixmate fixes them)
            t1 = tlen if p1 <= p2 else -tlen
            recs.append([nm, f1, lay["contig"], p1, mq1, cstr(lay["c1"]), "=" if same else c2n, p2 if not stale else p2 + 7,
                         t1, s1, q1] + tags)
            recs.append([nm, f2, c2n, p2, mq2, cstr(lay["c2"]), "=" if same else lay["contig"], p1, -t1 if same else 0,
                         s2, q2] + tags)
            if extra["r2first"]:
                recs.reverse()
            if extra["supp"]:
                src = recs[0]
                hc = rng.randrange(10, length - 10)
                spos = rng.randrange(1000, 200000)
                sup = [nm, (src[1] & ~0x2) | 0x800, "chr2", spos, rng.choice([0, 20, 60]), f"{hc}H{length - hc}M",
                       src[6] if src[6] != "=" else src[2], src[7], 0, src[9][hc:], src[10][hc:]] + tags + \
                      [f"SA:Z:{src[2]},{src[3]},{'-' if src[1] & 0x10 else '+'},{src[5]},{src[4]},0;"]
                src.append(f"SA:Z:chr2,{spos},{'-' if src[1] & 0x10 else '+'},{hc}S{length - hc}M,{sup[4]},0;")
                recs.append(sup)
            if extra["sec"]:
                src = recs[1]
                recs.append([nm, src[1] | 0x100, "chrX", rng.randrange(1000, 100000), 0, src[5], "*", 0, 0, "*", "*"] + tags)
        for r in recs:
            out.write("\t".join(str(x) for x in r) + "\n")


if __name__ == "__main__":
    main()
