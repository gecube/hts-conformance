#!/bin/zsh
# Builds the test corpus in corpus/data (gitignored) with the oracle samtools:
#   up/      every upstream htslib/samtools test SAM/BAM that samtools 1.25 reads, as BAM (unsorted, as given)
#   sorted/  the same, coordinate-sorted and indexed (.bai), where sorting and BAI indexing succeed
#   synth/   synthetic BAMs (corpus/synth.py): small.bam (10k reads) and big.bam (SYNTH_N reads, default 1M), sorted + .bai
#   bad/     damaged files for quickcheck and error paths
#   manifest.tsv  name, path, kind, indexed
#   pe/ md/  paired-end synthetic BAMs (synth_pe.py) as an aligner writes them, and markdup-ready (fixmate -m, sorted)
#   fastq/   FASTQ for import (synth_fq.py, and samtools' own test FASTQ)
# `corpus/gen.sh slice3` builds only pe/, md/ and fastq/ (and the manifest) into an existing corpus;
# `corpus/gen.sh slice4` only vcf/, vcfidx/, vcfpair/ and vcfbad/ (slice 4, bcftools).
# `corpus/gen.sh slice5` only mp/ (slice 5, bcftools mpileup and call).
set -euo pipefail
setopt pipefail null_glob
here=${0:A:h}
root=${here:h}
S=$root/oracle/prefix/bin/samtools
src=$root/oracle/src
data=$here/data
part=${1:-all}
# The performance set (corpus/perf, for harness/bench.py) is separate: corpus/gen.sh --perf.
[[ $part == --perf ]] && exec "$here/gen_perf.sh"
[[ $part == --perf-vcf ]] && exec "$here/gen_perf_vcf.sh"  # only the VCF part (corpus/perf/vcf)
# A copy that costs no space where the filesystem can clone (APFS; btrfs/XFS on Linux), a plain copy elsewhere.
if [[ $OSTYPE == darwin* ]]; then clone() { cp -c "$@"; } else clone() { cp --reflink=auto "$@"; } fi
size_of() { wc -c < "$1" | tr -d ' '; }
if [[ $part == all ]]; then
rm -rf "$data" && mkdir -p "$data"/{up,sorted,synth,bad}

typeset -A seen
for f in $src/htslib-1.25/test/**/*.(sam|bam) $src/samtools-1.25/test/**/*.(sam|bam); do
  rel=${f#$src/}; name=${${rel//\//__}%.*}
  out=$data/up/$name.bam
  "$S" view -b --no-PG -o "$out" "$f" 2>/dev/null || { rm -f "$out"; continue; }
  # Drop duplicates (the same records under another name).
  sum=$("$S" view -h --no-PG "$out" 2>/dev/null | shasum | cut -c1-16)
  if [[ -n ${seen[$sum]:-} ]]; then rm -f "$out"; continue; fi
  seen[$sum]=$name
  if "$S" sort --no-PG -o "$data/sorted/$name.bam" "$out" 2>/dev/null && "$S" index "$data/sorted/$name.bam" 2>/dev/null; then :; else
    rm -f "$data/sorted/$name.bam" "$data/sorted/$name.bam.bai"
  fi
done

python3 -I "$here/synth.py" 10000 7 | "$S" sort --no-PG -o "$data/synth/small.bam" -
"$S" index "$data/synth/small.bam"
python3 -I "$here/synth.py" ${SYNTH_N:-1000000} 42 | "$S" sort --no-PG -@4 -m 512M -o "$data/synth/big.bam" -
"$S" index -@4 "$data/synth/big.bam"
# Unsorted synthetic, for commands that take any order.
python3 -I "$here/synth.py" 10000 9 | "$S" view -b --no-PG -o "$data/synth/unsorted.bam" -

# Damaged files: truncated (no EOF block), cut mid-block, not BGZF, empty, header only.
small=$data/synth/small.bam
size=$(size_of "$small")
head -c $((size - 28)) "$small" > "$data/bad/no_eof.bam"
head -c $((size / 2)) "$small" > "$data/bad/half.bam"
print -n "not a bam file" > "$data/bad/text.bam"
: > "$data/bad/empty.bam"
"$S" view -H -b --no-PG -o "$data/bad/header_only.bam" "$small"

# Lanes: each synthetic BAM split by read group into two sorted BAMs, for merge and cat (slice 2).
mkdir -p "$data/lanes"
for b in small big; do
  "$S" view -b --no-PG -r rg1 -o "$data/lanes/$b.l1.bam" "$data/synth/$b.bam"
  "$S" view -b --no-PG -r rg2 -o "$data/lanes/$b.l2.bam" "$data/synth/$b.bam"
done

# FASTA for faidx (slice 2): upstream test FASTAs (clones, no extra space where possible) and synthetic shapes (synth_fa.py),
# plus BGZF-compressed copies. Each gets the oracle's .fai (and .gzi) beside it, so region queries never write here;
# a file the oracle cannot index stays in, unindexed, for the error path of `faidx` itself.
mkdir -p "$data/fasta"
for f in $src/htslib-1.25/test/**/*.(fa|fasta) $src/samtools-1.25/test/**/*.(fa|fasta) $src/bcftools-1.25/test/**/*.(fa|fasta); do
  (( $(size_of "$f") < 5000000 )) || continue
  rel=${f#$src/}; clone "$f" "$data/fasta/up__${${rel//\//__}%.*}.fa"
done
python3 -I "$here/synth_fa.py" "$data/fasta" ${SYNTH_FA:-20000000}
for b in w60 big; do "$root/oracle/prefix/bin/bgzip" -c "$data/fasta/$b.fa" > "$data/fasta/$b.fa.gz"; done
for f in $data/fasta/*.(fa|fa.gz); do "$S" faidx "$f" 2>/dev/null || rm -f "$f.fai" "$f.gzi"; done
fi

if [[ $part != slice4 ]]; then
# Slice 3: paired-end data (collate, fixmate, markdup, fastq) and FASTQ (import).
rm -rf "$data"/{pe,md,pebig,mdbig,fastq}
mkdir -p "$data"/{pe,md,pebig,mdbig,fastq}
python3 -I "$here/synth_pe.py" 15000 11 | "$S" view -b --no-PG -o "$data/pe/small.bam" -
python3 -I "$here/synth_pe.py" 3000 12 binned | "$S" view -b --no-PG -o "$data/pe/binned.bam" -
python3 -I "$here/synth_pe.py" edge | "$S" view -b --no-PG -o "$data/pe/edge.bam" -
# Name-sorted (strnum order) rather than grouped as written.
"$S" sort -n --no-PG -o "$data/pe/namesorted.bam" "$data/pe/small.bam"
python3 -I "$here/synth_pe.py" ${SYNTH_PE_N:-480000} 13 binned | "$S" view -b -@4 --no-PG -o "$data/pebig/big.bam" -
for f in $data/pe/*.bam(N) $data/pebig/*.bam(N); do
  d=md; [[ $f == */pebig/* ]] && d=mdbig
  "$S" fixmate -m -u --no-PG "$f" - | "$S" sort -@4 --no-PG -o "$data/$d/${f:t}" -
  "$S" index "$data/$d/${f:t}"
done
# markdup's own test inputs (already sorted, with MC and ms) go with md/.
for f in $src/samtools-1.25/test/markdup/*.sam; do
  [[ $f == *expected* ]] && continue
  "$S" view -b --no-PG -o "$data/md/up__${f:t:r}.bam" "$f" 2>/dev/null || rm -f "$data/md/up__${f:t:r}.bam"
done
python3 -I "$here/synth_fq.py" "$data/fastq" 4000 21
"$root/oracle/prefix/bin/bgzip" -c "$data/fastq/casava_R1.fq" > "$data/fastq/casava_bgzf_R1.fq.gz"
"$root/oracle/prefix/bin/bgzip" -c "$data/fastq/casava_R2.fq" > "$data/fastq/casava_bgzf_R2.fq.gz"
for f in $src/samtools-1.25/test/bam2fq/*.fq.expected $src/samtools-1.25/test/import/*.fq; do
  clone "$f" "$data/fastq/up__${${f:t}%.expected}"
done

fi

# Slice 4: VCF/BCF for bcftools. vcf/: every upstream htslib/bcftools test VCF/BCF the oracle reads (as given) and
# the synthetic ones (synth_vcf.py); vcfidx/: each sorted one as .vcf.gz (with .csi and .tbi) and .bcf (with .csi);
# vcfpair/: indexed files split in two by contig, for concat; vcfbad/: what the oracle refuses, and damaged files.
B=$root/oracle/prefix/bin/bcftools
BGZ=$root/oracle/prefix/bin/bgzip
if [[ $part == all || $part == slice4 ]]; then
rm -rf "$data"/{vcf,vcfidx,vcfpair,vcfbad}
mkdir -p "$data"/{vcf,vcfidx,vcfpair,vcfbad}
python3 -I "$here/synth_vcf.py" "$data/vcf" ${SYNTH_VCF_N:-50000}
for f in $data/vcf/*.vcf; do mv "$f" "$data/vcf/synth_${f:t}"; done
typeset -A vseen
for f in $src/bcftools-1.25/test/**/*.(vcf|bcf|vcf.gz) $src/htslib-1.25/test/**/*.(vcf|bcf|vcf.gz); do
  (( $(size_of "$f") < 5000000 )) || continue
  rel=${f#$src/}; ext=${f:e}; [[ $f == *.vcf.gz ]] && ext=vcf.gz
  name=up__${${rel//\//__}%.$ext}
  sum=$(shasum < "$f" | cut -c1-16)
  [[ -n ${vseen[$sum]:-} ]] && continue
  vseen[$sum]=$name
  if "$B" view --no-version "$f" > /dev/null 2>&1; then clone "$f" "$data/vcf/$name.$ext"; else clone "$f" "$data/vcfbad/$name.$ext"; fi
done
for f in $data/vcf/*; do
  n=${f:t}; n=${n%.vcf.gz}; n=${n%.vcf}; n=${n%.bcf}
  (( $(size_of "$f") < 3000000 )) || [[ $n == synth_big ]] || continue
  # Indexed copies of the synthetic files and of the upstream ones with some content (the small ones stay plain).
  [[ $n == synth_* ]] || (( $(size_of "$f") >= 6000 )) || continue
  if "$B" view --no-version -Oz -o "$data/vcfidx/$n.vcf.gz" "$f" 2> /dev/null && "$B" index -f "$data/vcfidx/$n.vcf.gz" 2> /dev/null \
     && "$B" index -f -t "$data/vcfidx/$n.vcf.gz" 2> /dev/null; then
    "$B" view --no-version -Ob -o "$data/vcfidx/$n.bcf" "$f" 2> /dev/null && "$B" index -f "$data/vcfidx/$n.bcf" 2> /dev/null \
      || rm -f "$data/vcfidx/$n.bcf" "$data/vcfidx/$n.bcf.csi"
  else
    rm -f "$data/vcfidx/$n.vcf.gz" "$data/vcfidx/$n.vcf.gz.csi" "$data/vcfidx/$n.vcf.gz.tbi"
  fi
done
# Concat pairs: the first contig, and the rest, of each indexed synthetic file with two or more contigs.
for f in $data/vcfidx/synth_*.vcf.gz; do
  ctgs=($("$B" index -s "$f" | cut -f1))
  (( ${#ctgs} >= 2 )) || continue
  n=${${f:t}%.vcf.gz}
  "$B" view --no-version -Oz -o "$data/vcfpair/$n.1.vcf.gz" -r "${ctgs[1]}" "$f"
  "$B" view --no-version -Oz -o "$data/vcfpair/$n.2.vcf.gz" -t "^${ctgs[1]}" "$f"
  "$B" index -f "$data/vcfpair/$n.1.vcf.gz"; "$B" index -f "$data/vcfpair/$n.2.vcf.gz"
done
ms=$data/vcfidx/synth_ms.vcf.gz
size=$(size_of "$ms")
head -c $((size - 28)) "$ms" > "$data/vcfbad/no_eof.vcf.gz"
head -c $((size / 2)) "$ms" > "$data/vcfbad/half.vcf.gz"
msb=$data/vcfidx/synth_ms.bcf
head -c $(($(size_of "$msb") / 2)) "$msb" > "$data/vcfbad/half.bcf"
print -n "not a vcf file" > "$data/vcfbad/text.vcf"
: > "$data/vcfbad/empty.vcf"
"$B" view --no-version -h "$data/vcf/synth_ms.vcf" > "$data/vcfbad/header_only.vcf"
{ head -c 4000 "$data/vcf/synth_ms.vcf"; print; } > "$data/vcfbad/cut_line.vcf"
# FORMAT in the #CHROM line but no sample: htslib refuses the header.
print -r -- $'##fileformat=VCFv4.2\n##contig=<ID=1,length=1000>\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\n1\t5\t.\tA\tC\t.\t.\t.\tGT' > "$data/vcfbad/format_no_samples.vcf"
fi

# Slice 5: bcftools mpileup and call. mp/: each BAM (sorted, indexed) with the reference it was aligned to, which the
# manifest gives as path2 ({ref}): bcftools' own mpileup test data (1000 Genomes reads, indels, IUPAC codes in the
# reference, bias tests) with their FASTA, and synth_mp.py's sample (male and female) on its own small genome.
# pairs.txt lists NAME<TAB>FASTA.
if [[ $part == all || $part == slice5 ]]; then
rm -rf "$data/mp" && mkdir -p "$data/mp"
T=$src/bcftools-1.25/test/mpileup
for pair in mpileup.1:mpileup.ref.fa mpileup.2:mpileup.ref.fa mpileup.3:mpileup.ref.fa mpileup.4:mpileup.ref.fa \
            indel-AD.1:indel-AD.1.fa indel-AD.2:indel-AD.2.fa iupac:iupac.fa mpileup-SCR:mpileup-SCR.fa \
            mpileup-filter:mpileup-SCR.fa mwu-biasZ.1:mwu-biasZ.1.fa annot-NMBZ.1:annot-NMBZ.1.fa \
            annot-NMBZ.2:annot-NMBZ.2.fa annot-NMBZ.3.1:annot-NMBZ.3.fa annot-NMBZ.3.2:annot-NMBZ.3.fa; do
  n=${pair%%:*} fa=${pair#*:}
  f=$T/$n.bam; [[ -f $f ]] || f=$T/$n.sam
  "$S" sort --no-PG -o "$data/mp/$n.bam" "$f" && "$S" index "$data/mp/$n.bam"
  [[ -f $data/mp/$fa ]] || { clone "$T/$fa" "$data/mp/$fa" && "$S" faidx "$data/mp/$fa"; }
  print -r -- "$n"$'\t'"$fa" >> "$data/mp/pairs.txt"
done
python3 -I "$here/synth_mp.py" ref "$data/mp/synth.fa" && "$S" faidx "$data/mp/synth.fa"
for sx in M F; do
  python3 -I "$here/synth_mp.py" sam "$data/mp/synth.fa" $sx | "$S" sort --no-PG -o "$data/mp/synth_$sx.bam" -
  "$S" index "$data/mp/synth_$sx.bam"
  print -r -- "synth_$sx"$'\t'"synth.fa" >> "$data/mp/pairs.txt"
done
# The same reference compressed with bgzip (with .fai and .gzi), as GenACGT accepts one: the two samples again with
# it (synth_M_gz, synth_F_gz are the same BAMs; the manifest gives synth.fa.gz as their reference).
"$root/oracle/prefix/bin/bgzip" -c -i -I "$data/mp/synth.fa.gz.gzi" "$data/mp/synth.fa" > "$data/mp/synth.fa.gz"
"$S" faidx "$data/mp/synth.fa.gz"
for sx in M F; do
  clone "$data/mp/synth_$sx.bam" "$data/mp/synth_${sx}_gz.bam" && clone "$data/mp/synth_$sx.bam.bai" "$data/mp/synth_${sx}_gz.bam.bai"
  print -r -- "synth_${sx}_gz"$'\t'"synth.fa.gz" >> "$data/mp/pairs.txt"
done
fi

{
  print -r -- $'name\tpath\tkind\tindexed\tpath2'
  for f in $data/up/*.bam; do print -r -- "${f:t:r}"$'\t'"$f"$'\tup\t0\t'; done
  for f in $data/sorted/*.bam; do print -r -- "${f:t:r}"$'\t'"$f"$'\tsorted\t1\t'; done
  for f in $data/synth/*.bam; do i=0; [[ -f $f.bai ]] && i=1; print -r -- "synth_${f:t:r}"$'\t'"$f"$'\tsynth\t'$i$'\t'; done
  for f in $data/bad/*.bam; do print -r -- "bad_${f:t:r}"$'\t'"$f"$'\tbad\t0\t'; done
  for f in $data/lanes/*.l1.bam; do print -r -- "lanes_${${f:t}%.l1.bam}"$'\t'"$f"$'\tlanes\t0\t'"${f%.l1.bam}.l2.bam"; done
  for f in $data/fasta/*.(fa|fa.gz); do i=0; [[ -f $f.fai ]] && i=1; print -r -- "fa_${f:t}"$'\t'"$f"$'\tfasta\t'$i$'\t'; done
  for k in pe md pebig mdbig; do
    for f in $data/$k/*.bam; do i=0; [[ -f $f.bai ]] && i=1; print -r -- "${k}_${f:t:r}"$'\t'"$f"$'\t'$k$'\t'$i$'\t'; done
  done
  # FASTQ: each file alone; pairs (R1 with R2, N.1 with N.2) as fqpair with the mate in path2.
  for f in $data/fastq/*; do print -r -- "fq_${f:t}"$'\t'"$f"$'\tfastq\t0\t'; done
  for f in $data/fastq/*(_R1.*|.1.fq); do
    m=${f/_R1./_R2.}; [[ $f == *.1.fq ]] && m=${f%.1.fq}.2.fq
    [[ -f $m ]] && print -r -- "fqp_${f:t}"$'\t'"$f"$'\tfqpair\t0\t'"$m"
  done
  for f in $data/vcf/*(N); do print -r -- "vcf_${f:t}"$'\t'"$f"$'\tvcf\t0\t'; done
  for f in $data/vcfidx/*.(vcf.gz|bcf)(N); do print -r -- "vcfidx_${f:t}"$'\t'"$f"$'\tvcfidx\t1\t'; done
  for f in $data/vcfpair/*.1.vcf.gz(N); do print -r -- "vcfpair_${${f:t}%.1.vcf.gz}"$'\t'"$f"$'\tvcfpair\t1\t'"${f%.1.vcf.gz}.2.vcf.gz"; done
  for f in $data/vcfbad/*(N); do print -r -- "vcfbad_${f:t}"$'\t'"$f"$'\tvcfbad\t0\t'; done
  if [[ -f $data/mp/pairs.txt ]]; then
    while IFS=$'\t' read -r n fa; do print -r -- "mp_$n"$'\t'"$data/mp/$n.bam"$'\tmp\t1\t'"$data/mp/$fa"; done < "$data/mp/pairs.txt"
  fi
  print -r -- "fqp_slash_short"$'\t'"$data/fastq/slash_R1.fq"$'\tfqpair\t0\t'"$data/fastq/short_R2.fq"
} > "$data/manifest.tsv"
print "corpus: $(($(wc -l < $data/manifest.tsv) - 1)) files, $(du -sh $data | cut -f1)"
awk -F'\t' 'NR>1{k[$3]++; if($4==1)ix++} END{for(x in k) printf "  %s %d\n", x, k[x]; printf "  indexed %d\n", ix}' "$data/manifest.tsv"
