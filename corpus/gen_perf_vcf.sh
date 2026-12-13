#!/bin/zsh
# The VCF part of the performance set, corpus/perf/vcf (gitignored), for the bcftools rows of spec/perf.tsv:
# `corpus/gen.sh --perf-vcf` (gen_perf.sh runs it too). Needs corpus/perf/ref.fa.
#   part.<contig>.g.vcf.gz   a single-sample gVCF as bcftools mpileup -a AD | call -m -g writes it, one file per contig
#   parts.txt                their paths, for concat -f (absolute: made on this machine)
#   genome.g.vcf.gz (+ .tbi) concat --naive of the parts: the whole-genome gVCF GenACGT builds
#   nonref.u.bcf             view -e 'ALT="<*>"' -Ou of it: what GenACGT pipes into view -a -v
#   variants.vcf.gz (+ .tbi) view -a -v snps,indels,mnps,other of that: the call set
#   variants.bcf (+ .csi)    the same as BCF
#   unsorted.vcf.gz          the call set in shuffled 1,000-record runs (sort's input)
#   sites.tsv                300,000 CHROM<TAB>POS sites, half of them variants (view -T, as for ClinVar sites)
#   spans.tsv                5,000 CHROM<TAB>BEG<TAB>END spans of 200-2,000 bp (view -R)
# Everything is made by the oracle from synth_perf_vcf.py, which is deterministic.
set -euo pipefail
here=${0:A:h}
root=${here:h}
B=$root/oracle/prefix/bin/bcftools
Z=$root/oracle/prefix/bin/bgzip
ref=$here/perf/ref.fa
out=$here/perf/vcf
t0=$SECONDS
[[ -f $ref ]] || { print -u2 "$ref missing: corpus/gen.sh --perf first"; exit 1; }
rm -rf "$out" && mkdir -p "$out"
: > "$out/parts.txt"
for c in chr1 chr2 chr3 chr4 chr5 chrM; do
  python3 -I "$here/synth_perf_vcf.py" gvcf "$ref" $c | "$Z" -@4 -c > "$out/part.$c.g.vcf.gz"
  print -r -- "$out/part.$c.g.vcf.gz" >> "$out/parts.txt"
done
"$B" concat --no-version --naive -f "$out/parts.txt" -Oz -o "$out/genome.g.vcf.gz"
"$B" index -t "$out/genome.g.vcf.gz"
"$B" view --no-version -e 'ALT="<*>"' -Ou -o "$out/nonref.u.bcf" "$out/genome.g.vcf.gz"
"$B" view --no-version -a -v snps,indels,mnps,other -Oz -o "$out/variants.vcf.gz" "$out/nonref.u.bcf"
"$B" index -t "$out/variants.vcf.gz"
"$B" view --no-version -Ob -o "$out/variants.bcf" "$out/variants.vcf.gz"
"$B" index "$out/variants.bcf"
python3 -I "$here/synth_perf_vcf.py" shuffle "$out/variants.vcf.gz" | "$Z" -@4 -c > "$out/unsorted.vcf.gz"
python3 -I "$here/synth_perf_vcf.py" sites "$out/variants.vcf.gz" 300000 > "$out/sites.tsv"
python3 -I "$here/synth_perf_vcf.py" spans "$ref" 5000 > "$out/spans.tsv"
print "perf vcf set: $(du -sh "$out" | cut -f1) in $((SECONDS - t0)) s; gVCF records: $("$B" index -n "$out/genome.g.vcf.gz"), variants: $("$B" index -n "$out/variants.vcf.gz")"
ls -l "$out"
