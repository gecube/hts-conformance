# Inside the arm64 container: cut the reads around the read whose likelihood is NaN to a 1.6 kb contig, then drop read
# pairs one by one while the traced bcftools still realigns that read with a NaN likelihood. Writes mini.sam, mini.fa.
import subprocess, sys
T = "/p/arm64/oracle/src/bcftools-trace/bcftools"; S = "/p/arm64/oracle/prefix/bin/samtools"
OFF, LEN = 177600, 1600          # contig = chr1:177601-179200
READ = "SYN:6:1101:23882:5943"
sam = subprocess.run([S, "view", "/data/synth_M.bam", "chr1:178150-178450"], capture_output=True, text=True, check=True).stdout
recs = [l.split("\t") for l in sam.splitlines()]
seq = "".join(subprocess.run([S, "faidx", "/data/synth.fa", f"chr1:{OFF+1}-{OFF+LEN}"], capture_output=True, text=True, check=True).stdout.splitlines()[1:])
open("/p/mini/mini.fa", "w").write(">ctg\n" + "\n".join(seq[i:i+60] for i in range(0, len(seq), 60)) + "\n")
subprocess.run([S, "faidx", "/p/mini/mini.fa"], check=True)
# whole pairs only, both mates inside the contig
from collections import Counter
n = Counter(r[0] for r in recs)
def inside(r): return OFF < int(r[3]) and int(r[3]) + 300 < OFF + LEN and OFF < int(r[7]) and int(r[7]) + 300 < OFF + LEN and r[6] == "="
pairs = sorted({r[0] for r in recs if n[r[0]] == 2 and all(inside(x) for x in recs if x[0] == r[0])})
def write(keep, path):
    out = ["@HD\tVN:1.6\tSO:coordinate", f"@SQ\tSN:ctg\tLN:{LEN}", "@RG\tID:rg\tSM:s"]
    for r in recs:
        if r[0] in keep:
            x = list(r); x[2] = "ctg"; x[3] = str(int(x[3]) - OFF); x[7] = str(int(x[7]) - OFF)
            x = x[:11] + ["RG:Z:rg"]
            out.append("\t".join(x))
    open(path, "w").write("\n".join(out) + "\n")
def hit(keep):
    write(keep, "/p/mini/try.sam")
    e = subprocess.run([T, "mpileup", "--no-version", "-a", "AD", "-f", "/p/mini/mini.fa", "/p/mini/try.sam"], capture_output=True, text=True,
                       env={"PROBALN_TRACE": "1"}).stderr
    return f"REALN read={READ}" in e
keep = set(pairs)
assert READ in keep and hit(keep), "no hit with all pairs"
for p in pairs:
    if p == READ: continue
    if hit(keep - {p}): keep.discard(p)
write(keep, "/p/mini/mini.sam")
print(len(pairs), "pairs ->", len(keep), "pairs:", " ".join(sorted(keep)))
