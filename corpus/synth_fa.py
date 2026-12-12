"""Synthetic FASTA files for faidx, each with a shape that has tripped readers: line widths, lowercase and IUPAC,
descriptions after the name, CRLF, blank lines between records, one unwrapped line, a short last line, empty records.

Usage: python3 -I corpus/synth_fa.py OUTDIR [big_bases]
"""
import os
import random
import sys

out = sys.argv[1]
big = int(sys.argv[2]) if len(sys.argv) > 2 else 20_000_000
rng = random.Random(11)
os.makedirs(out, exist_ok=True)


def seq(n, alphabet="ACGT"):
    return "".join(rng.choice(alphabet) for _ in range(n))


def wrap(s, w):
    return [s[i:i + w] for i in range(0, len(s), w)] if w else [s]


def write(name, records, width=60, eol="\n", blank_between=False):
    with open(os.path.join(out, name), "w", newline="") as f:
        for i, (header, s) in enumerate(records):
            if blank_between and i:
                f.write(eol)
            f.write(">" + header + eol)
            for line in wrap(s, width):
                f.write(line + eol)


plain = [(f"chr{i}", seq(rng.randrange(1, 5000))) for i in range(1, 6)] + [("chrM", seq(16569))]
write("w60.fa", plain)
write("w70_exact.fa", [("a", seq(700)), ("b", seq(140)), ("c", seq(70))], width=70)
write("w1.fa", [("tiny", seq(37)), ("one", "A")], width=1)
write("unwrapped.fa", [("long", seq(100000)), ("short", seq(10))], width=0)
write("iupac_lower.fa", [("mixed", seq(3000, "ACGTacgtNnRYKMSWBDHVryk")), ("Ns", "N" * 1234)], width=50)
write("descriptions.fa", [("chr1 Homo sapiens chromosome 1, GRCh38", seq(500)),
                          ("HLA-A*01:01:01:01 HLA:HLA00001 3503 bp", seq(3503)),
                          ("name\twith\ttabs", seq(80))])
write("crlf.fa", [("x", seq(250)), ("y", seq(61))], eol="\r\n")
write("blank_lines.fa", [("1", "CGGGACAC"), ("2", "CGGGACAC"), ("3", seq(150))], width=60, blank_between=True)
write("empty_record.fa", [("full", seq(120)), ("empty", ""), ("after", seq(30))])
write("dup_names.fa", [("same", seq(40)), ("same", seq(50))])
write("big.fa", [(f"big{i}", seq(big // 4)) for i in range(4)], width=60)
