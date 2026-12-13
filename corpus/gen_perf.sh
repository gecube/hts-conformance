#!/bin/zsh
# The performance set in corpus/perf (gitignored), for harness/bench.py --set perf: `corpus/gen.sh --perf`.
#   ref.fa (+ .fai)        150 Mb random genome in five contigs and chrM (synth_perf.py ref)
#   regions.txt            200,000 regions on it, for faidx -r
#   pe.bam                 PERF_PAIRS pairs (default 5M: 10M reads), as an aligner writes them (mates adjacent)
#   sorted.bam (+ .bai)    the same, coordinate-sorted
#   md.bam (+ .bai)        fixmate -m, then sorted: markdup's input
#   lanes.L1/L2.bam        sorted.bam split by read group: merge's and cat's inputs
#   r1.fq.gz, r2.fq.gz     the pairs as FASTQ (BGZF), import's input
#   vcf/                   the VCF part (gen_perf_vcf.sh): a whole-genome gVCF and its call set, for bcftools
# Everything is made by the oracle; synth_perf.py is deterministic, so the set is the same on every machine.
set -euo pipefail
here=${0:A:h}
root=${here:h}
S=$root/oracle/prefix/bin/samtools
out=$here/perf
pairs=${PERF_PAIRS:-5000000}
t0=$SECONDS
rm -rf "$out" && mkdir -p "$out"
python3 -I "$here/synth_perf.py" ref "$out/ref.fa" 1
"$S" faidx "$out/ref.fa"
python3 -I "$here/synth_perf.py" regions "$out/ref.fa" 200000 3 > "$out/regions.txt"
python3 -I "$here/synth_perf.py" sam "$out/ref.fa" $pairs 2 | "$S" view -b -@4 --no-PG -o "$out/pe.bam" -
"$S" sort -@8 -m 1G --no-PG -T "$out/sort" -o "$out/sorted.bam" "$out/pe.bam"
"$S" index -@4 "$out/sorted.bam"
"$S" fixmate -m -u -@4 --no-PG "$out/pe.bam" - | "$S" sort -@8 -m 1G --no-PG -T "$out/sort" -o "$out/md.bam" -
"$S" index -@4 "$out/md.bam"
for l in L1 L2; do "$S" view -b -@4 --no-PG -r $l -o "$out/lanes.$l.bam" "$out/sorted.bam"; done
"$S" fastq -n -@4 -c 6 -1 "$out/r1.fq.gz" -2 "$out/r2.fq.gz" -0 /dev/null -s /dev/null "$out/pe.bam" 2>/dev/null
"$here/gen_perf_vcf.sh"
print "perf set: $(du -sh "$out" | cut -f1) in $((SECONDS - t0)) s ($pairs pairs)"
ls -l "$out"
