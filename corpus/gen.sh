#!/bin/zsh
# Builds the test corpus in corpus/data (gitignored) with the oracle samtools:
#   up/      every upstream htslib/samtools test SAM/BAM that samtools 1.25 reads, as BAM (unsorted, as given)
#   sorted/  the same, coordinate-sorted and indexed (.bai), where sorting and BAI indexing succeed
#   synth/   synthetic BAMs (corpus/synth.py): small.bam (10k reads) and big.bam (SYNTH_N reads, default 1M), sorted + .bai
#   bad/     damaged files for quickcheck and error paths
#   noeof/   BAMs without their EOF block (and cram/noeof/: CRAMs cut at a container boundary), for htslib's warning
#   manifest.tsv  name, path, kind, indexed
#   pe/ md/  paired-end synthetic BAMs (synth_pe.py) as an aligner writes them, and markdup-ready (fixmate -m, sorted)
#   fastq/   FASTQ for import (synth_fq.py, and samtools' own test FASTQ)
# `corpus/gen.sh slice3` builds only pe/, md/ and fastq/ (and the manifest) into an existing corpus;
# `corpus/gen.sh slice4` only vcf/, vcfidx/, vcfpair/ and vcfbad/ (slice 4, bcftools).
# `corpus/gen.sh slice5` only mp/ (slice 5, bcftools mpileup and call).
# `corpus/gen.sh gvcf` only gvcf/ (gVCF pieces for concat --naive; needs mp/).
# `corpus/gen.sh smp` only smp/ (samtools mpileup edge cases).
# `corpus/gen.sh slice6` only cram/ (slice 6, CRAM input; needs mp/, pe/ and md/).
# `corpus/gen.sh slice7` only mb/ (slice 7, minibwa index and map).
# `corpus/gen.sh sam` only sam/ (SAM text input: needs sorted/, synth/ and mp/).
# `corpus/gen.sh cov` only cov/ (file lists for samtools coverage -b; needs mp/).
# `corpus/gen.sh g2v` only g2v/ (bcftools convert --gvcf2vcf inputs; needs mp/), and leaves the manifest as it is.
# `corpus/gen.sh consensus` only consensus/ (bcftools consensus inputs), and leaves the manifest as it is.
# `corpus/gen.sh staleidx` only staleidx/ (inputs whose index is older than the file; needs synth/, sam/, mp/, cram/
#   and consensus/), and leaves the manifest as it is.
# `corpus/gen.sh embed2` only embed2/ (CRAM output with embed_ref=2; needs mp/), and leaves the manifest as it is.
# `corpus/gen.sh catcram` only catcram/ (CRAM pieces for samtools cat; needs mp/), and leaves the manifest as it is.
# `corpus/gen.sh catreg` only catreg/ (indexed CRAM in small containers for samtools cat -r/-p/-q; needs mp/), and
# leaves the manifest as it is.
# `corpus/gen.sh sorttag` only sorttag/ (sort -t inputs), and leaves the manifest as it is.
# `corpus/gen.sh eof` only noeof/ and cram/noeof/ (inputs without their EOF block; needs synth/, bad/, mp/ and cram/).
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

if [[ $part == all || $part == slice3 ]]; then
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
# BGZF FASTQ damaged at its end (no EOF block, cut inside a block, junk after the EOF block), for import alone:
# not in fastq/ so the 800-input FASTQ cases do not take them.
mkdir -p "$data/fqbgzf"
z=$data/fastq/casava_bgzf_R1.fq.gz
head -c $(( $(wc -c < $z) - 28 )) $z > "$data/fqbgzf/noeof.fq.gz"
head -c 300000 $z > "$data/fqbgzf/cut.fq.gz"
{ cat $z; print junk } > "$data/fqbgzf/junk.fq.gz"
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

# gvcf/ (`corpus/gen.sh gvcf`; needs mp/): gVCF pieces as GenACGT's PipelineExport writes them, one
# `mpileup -r REGION | call -m --gvcf` per region of mp/synth_M.bam, as .vcf.gz and .bcf, for concat --naive (their
# headers differ in the command lines only); list.vcf.txt and list.bcf.txt name them in order. And pieces whose
# headers really differ: another sample name (other_sample), two samples (two_samples), an INFO line inserted before
# the others (info_order), one appended (info_extra), INFO/DP retyped in place (info_retyped), a contig missing
# (no_contig).
if [[ $part == all || $part == gvcf ]] && [[ -f $data/mp/synth_M.bam ]]; then
rm -rf "$data/gvcf" && mkdir -p "$data/gvcf"
g=$data/gvcf
i=0
for r in chr1:1-150000 chr1:150001-300000 chr2 chrX chrY chrM; do
  i=$((i + 1))
  for ot ext in z vcf.gz b bcf; do
    "$B" mpileup -f "$data/mp/synth.fa" -r $r -q 20 -Q 20 -d 500 -a FORMAT/AD,FORMAT/DP -Ou "$data/mp/synth_M.bam" 2> /dev/null \
      | "$B" call -m --gvcf 1,5,10 -O$ot -o "$g/piece.$i.$ext" 2> /dev/null
  done
done
for ext in vcf.gz bcf; do
  for k in 1 2 3 4 5 6; do print -r -- "${g:A}/piece.$k.$ext"; done > "$g/list.${ext%.gz}.txt"
  print -r -- OTHER > "$g/other.txt"
  "$B" reheader -s "$g/other.txt" -o "$g/other_sample.$ext" "$g/piece.2.$ext"
  "$B" view -h "$g/piece.2.$ext" > "$g/h.txt"
  awk '!d && /^##INFO/ {print "##INFO=<ID=XX,Number=1,Type=Integer,Description=\"Inserted\">"; d=1} {print}' "$g/h.txt" > "$g/h_order.txt"
  awk '/^#CHROM/ {print "##INFO=<ID=XX,Number=1,Type=Integer,Description=\"Appended\">"} {print}' "$g/h.txt" > "$g/h_extra.txt"
  sed 's/^##INFO=<ID=DP,Number=1,Type=Integer/##INFO=<ID=DP,Number=1,Type=Float/' "$g/h.txt" > "$g/h_retyped.txt"
  grep -v '^##contig=<ID=chrM,' "$g/h.txt" > "$g/h_noctg.txt"
  "$B" reheader -h "$g/h_order.txt" -o "$g/info_order.$ext" "$g/piece.2.$ext"
  "$B" reheader -h "$g/h_extra.txt" -o "$g/info_extra.$ext" "$g/piece.2.$ext"
  "$B" reheader -h "$g/h_retyped.txt" -o "$g/info_retyped.$ext" "$g/piece.2.$ext"
  "$B" reheader -h "$g/h_noctg.txt" -o "$g/no_contig.$ext" "$g/piece.2.$ext"
  rm -f "$g"/h*.txt "$g/other.txt"
done
"$B" mpileup -f "$data/mp/synth.fa" -r chr2 -q 20 -Q 20 -d 500 -a FORMAT/AD,FORMAT/DP -Ou "$data/mp/synth_M.bam" \
  "$data/mp/synth_F.bam" 2> /dev/null | "$B" call -m --gvcf 1,5,10 -Oz -o "$g/two_samples.vcf.gz" 2> /dev/null
"$B" view -Ov -o "$g/plain.vcf" "$g/piece.2.vcf.gz"
[[ $part == gvcf ]] && exit 0  # not in the manifest: the cases name these files ({data})
fi

# samtools mpileup (the text pileup, slices 5 and 6). smp/: synth_smp.py's reference (ref.fa, c2 shorter than its
# @SQ length) and edge-case reads as BAM (edge.bam, and edge2.bam with other read groups and names), edge.bam as
# CRAM 3.0 (edge.cram), each indexed; unsorted.bam, noidx.bam (no index); -l files (sites.txt: CHR<TAB>POS without
# a final newline as GenACGT writes it; sites.bed, also gzipped; bad.bed, bad2.bed; many.bed), -G rg.txt, -b list.txt and
# badlist.txt. Not in the manifest: the cases name these files ({data}/smp/...).
if [[ $part == all || $part == smp ]]; then
rm -rf "$data/smp" && mkdir -p "$data/smp"
d=$data/smp
python3 -I "$here/synth_smp.py" ref "$d/ref.fa" && "$S" faidx "$d/ref.fa"
python3 -I "$here/synth_smp.py" sam "$d/ref.fa" a 7 | "$S" sort --no-PG -o "$d/edge.bam" - 2>/dev/null
python3 -I "$here/synth_smp.py" sam "$d/ref.fa" b 9 | "$S" sort --no-PG -o "$d/edge2.bam" - 2>/dev/null
python3 -I "$here/synth_smp.py" sam "$d/ref.fa" a 7 | "$S" view -b --no-PG -o "$d/unsorted.bam" - 2>/dev/null
"$S" index "$d/edge.bam" && "$S" index "$d/edge2.bam" && clone "$d/edge.bam" "$d/noidx.bam"
"$S" view -C --no-PG -T "$d/ref.fa" --output-fmt-option version=3.0 -o "$d/edge.cram" "$d/edge.bam" 2>/dev/null
"$S" index "$d/edge.cram"
print -rn -- $'c1\t510\nc1\t1501\nc1\t1520\nc2\t1180\nc2\t1300\nc4\t20\nc3\t5\nc1\t2' > "$d/sites.txt"
print -r -- $'# comment\nbrowser x\nc1\t100\t200\nc1\t150\t160\nc1\t1490\t1530\nc2\t1100\t1400\nc4\t0\t50\nc3\t10\t20' > "$d/sites.bed"
gzip -c "$d/sites.bed" > "$d/sites.bed.gz"
print -r -- $'c1\tx' > "$d/bad.bed"
print -r -- $'c1\t20\t10' > "$d/bad2.bed"
# view -M -L: contigs no file has, which the iterator warns about in its hash table's order
for i in {1..23}; do print -r -- "ctg_$i"$'\t1\t10'; done > "$d/many.bed"
print -r -- $'c1\t1\t10\nscaffold_A\t5\t9\nHLA-B*07\t1\t2\nchrUn_X\t3\t4' >> "$d/many.bed"
print -r -- a2 > "$d/rg.txt"
print -r -- "$d/edge.bam"$'\n'"$d/edge2.bam" > "$d/list.txt"
print -r -- "$d/edge.bam"$'\n'"$d/missing.bam" > "$d/badlist.txt"
fi
# smp/ is not in the manifest: building it alone leaves manifest.tsv as it is.
[[ $part == smp ]] && { print "corpus: smp/ $(du -sh $data/smp | cut -f1)"; exit 0; }

# g2v/: inputs of `bcftools convert --gvcf2vcf` (slice 4; needs mp/). Real gVCFs of the synthetic sample as GenACGT
# makes them (mpileup | call -m --gvcf 1,4,10 with its read-group, sex and ploidy files: blocks with ALT "."), as
# .vcf.gz (.csi, .tbi) and .bcf (.csi): M.g.*, F.g.*; mpileup's own gVCF of F (blocks with <*>): F.mp.g.bcf; and
# synth_gvcf2vcf.py's GenACGT spans (spans_M.tsv, spans_F.tsv) and hand-made edge cases on edge.fa (edge.vcf, also
# as .vcf.gz and .bcf with .csi; edge_noctg.vcf, edge_endstr.vcf). The cases name them through {data}, so the
# manifest does not list them: `corpus/gen.sh g2v` builds them alone and leaves the manifest as it is.
if [[ $part == all || $part == g2v ]]; then
B=$root/oracle/prefix/bin/bcftools
g=$data/g2v
rm -rf "$g" && mkdir -p "$g"
python3 -I "$here/synth_gvcf2vcf.py" "$g" "$data/mp/synth.fa.fai"
"$S" faidx "$g/edge.fa"
print -r -- $'chrX\t10001\t80000\tM\t1\nchrY\t1\t40000\tM\t1\nchrY\t1\t40000\tF\t0\nchrM\t1\t16569\tM\t1\nchrM\t1\t16569\tF\t1\n*\t*\t*\tM\t2\n*\t*\t*\tF\t2' > "$g/ploidy.txt"
for sx in M F; do
  print -r -- "*"$'\t'"$data/mp/synth_$sx.bam"$'\t'"GX" > "$g/rg_$sx.txt"
  print -r -- "GX"$'\t'"$sx" > "$g/sex_$sx.txt"
  "$B" mpileup --no-version -f "$data/mp/synth.fa" -G "$g/rg_$sx.txt" -q 20 -Q 20 -d 500 -a FORMAT/AD,FORMAT/DP -Ou \
      "$data/mp/synth_$sx.bam" 2> /dev/null \
    | "$B" call --no-version -m --gvcf 1,4,10 --ploidy-file "$g/ploidy.txt" -S "$g/sex_$sx.txt" -Oz -o "$g/$sx.g.vcf.gz"
  "$B" index -f "$g/$sx.g.vcf.gz" && "$B" index -f -t "$g/$sx.g.vcf.gz"
  "$B" view --no-version -Ob -o "$g/$sx.g.bcf" "$g/$sx.g.vcf.gz" && "$B" index -f "$g/$sx.g.bcf"
done
"$B" mpileup --no-version -f "$data/mp/synth.fa" -g 0,4,10 -a FORMAT/AD,FORMAT/DP -Ob -o "$g/F.mp.g.bcf" \
  "$data/mp/synth_F.bam" 2> /dev/null
"$B" index -f "$g/F.mp.g.bcf"
"$B" view --no-version -Oz -o "$g/edge.vcf.gz" "$g/edge.vcf" 2> /dev/null && "$B" index -f "$g/edge.vcf.gz" 2> /dev/null
"$B" view --no-version -Ob -o "$g/edge.bcf" "$g/edge.vcf" 2> /dev/null && "$B" index -f "$g/edge.bcf"
[[ $part == g2v ]] && exit 0
fi

# consensus/: inputs of `bcftools consensus` (slice 4): corpus/synth_consensus.py's chrM reference and VCFs as GenACGT's
# mitochondrion step makes them (a sites-only majority-allele VCF, bgzipped and indexed; a BED of thin coverage), with
# one sample's GT, with the overlaps consensus.c resolves, on several sequences, and the ones it refuses. Each VCF as
# .vcf.gz with .csi; mt.vcf.gz also with a .tbi beside a copy (mt_tbi.vcf.gz), as BCF (.csi), without an index
# (mt_noidx.vcf.gz) and without its EOF block (mt_noeof.vcf.gz); mt.fa bgzipped (mt.fa.gz) and cut into regions by
# samtools faidx (mt_sub.fa: `>chrM:FROM-TO` headers, one starting inside a deletion of edge.vcf). The cases name them
# through {data}: `corpus/gen.sh consensus` builds them alone.
if [[ $part == all || $part == consensus ]]; then
B=$root/oracle/prefix/bin/bcftools
c=$data/consensus
rm -rf "$c" && mkdir -p "$c"
python3 -I "$here/synth_consensus.py" "$c"
for v in mt mt_gt edge edge_gt badref inv iupac_type ins ins_block two; do
  "$B" view --no-version -Oz -o "$c/$v.vcf.gz" "$c/$v.vcf" && "$B" index -f "$c/$v.vcf.gz"
done
clone "$c/mt.vcf.gz" "$c/mt_tbi.vcf.gz" && "$B" index -f -t "$c/mt_tbi.vcf.gz"
clone "$c/mt.vcf.gz" "$c/mt_noidx.vcf.gz"
head -c $(( $(size_of "$c/mt.vcf.gz") - 28 )) "$c/mt.vcf.gz" > "$c/mt_noeof.vcf.gz" && clone "$c/mt.vcf.gz.csi" "$c/mt_noeof.vcf.gz.csi"
# a clone keeps mt.vcf.gz.csi's time: a second older than the cut file and htslib warns that the index is older
touch "$c/mt_noeof.vcf.gz.csi"
"$B" view --no-version -Ob -o "$c/mt.bcf" "$c/mt.vcf" && "$B" index -f "$c/mt.bcf"
"$S" faidx "$c/mt.fa"
"$root/oracle/prefix/bin/bgzip" -c "$c/mt.fa" > "$c/mt.fa.gz"
"$S" faidx "$c/mt.fa" chrM:1-100 chrM:120-300 chrM:3050-3300 chrM:16400-16569 > "$c/mt_sub.fa"
[[ $part == consensus ]] && { print "corpus: consensus/ $(du -sh $c | cut -f1)"; exit 0; }
fi

# Slice 6: CRAM input (samtools 1.25 writes CRAM 3.1 by default). cram/:
#   htslib's own CRAM test SAMs (test/X#Y.sam with test/X.fa), each written by the oracle as CRAM 2.1, 3.0, 3.1 and
#   3.1 archive (ce#1000 also fast and small), 3.0 with seqs_per_slice=7 slices_per_container=5 (several slices and
#   containers), 3.0 with embed_ref=1 and with no_ref=1; htslib's multi-ref data (test.pl fake_multi_ref_data) with
#   seqs_per_slice=100 no_ref=1 and each multi_seq_per_slice; pe/small.bam without a reference (no_ref=1) in 3.0 and 3.1.
#   crampe, crammd: slice 3's pe/ and md/ BAMs as CRAM 3.1 without a reference (perefs.txt, mdrefs.txt).
#   Each CRAM the oracle can index has its .crai. cramrefs.txt lists NAME<TAB>CRAM<TAB>REFERENCE ("-": none needed).
# crammp: slice 5's BAMs with their references as CRAM 3.0 and 3.1, indexed (the _gz ones decode with synth.fa.gz).
if [[ $part == all || $part == slice6 ]]; then
rm -rf "$data/cram" && mkdir -p "$data/cram"
T=$src/htslib-1.25/test
cr() {  # cr NAME IN REF OPTIONS [LIST]: one CRAM, its .crai where the oracle indexes it, a line in LIST.txt (cramrefs)
  local n=$1 in=$2 ref=$3 opts=$4 out=$data/cram/$1.cram l=${5:-cramrefs}
  local -a t=(); [[ $ref == - ]] || t=(-T "$ref")
  "$S" view --no-PG $t -O "cram,$opts" -o "$out" "$in" 2>/dev/null || { rm -f "$out"; return 0; }
  "$S" index "$out" 2>/dev/null || rm -f "$out.crai"
  print -r -- "$n"$'\t'"$out"$'\t'"$ref" >> "$data/cram/$l.txt"
}
for f in $T/*\#*.sam; do
  b=${f:t:r} x=${f:t:r}; x=${x%%\#*}
  [[ -f $T/$x.fa ]] || continue
  ref=$data/cram/$x.fa
  [[ -f $ref ]] || { clone "$T/$x.fa" "$ref" && "$S" faidx "$ref"; }
  for v in 2.1 3.0 3.1; do cr "$b.v${v//./}" "$f" "$ref" "version=$v"; done
  cr "$b.v31archive" "$f" "$ref" "version=3.1,archive"
  cr "$b.ms" "$f" "$ref" "version=3.0,seqs_per_slice=7,slices_per_container=5"
  cr "$b.embed" "$f" "$ref" "version=3.0,embed_ref=1"
  cr "$b.noref" "$f" - "version=3.0,no_ref=1"
done
for p in fast small; do cr "ce#1000.v31$p" "$T/ce#1000.sam" "$data/cram/ce.fa" "version=3.1,$p"; done
{
  for r in {0..999}; do print -r -- $'@SQ\tSN:c'$r$'\tLN:10000'; done
  rec() { print -r -- $'X\t0\tc'$1$'\t'$2$'\t40\t10M\t*\t0\t0\tCCTAGCCCTA\tB?8B?BACCD'; }
  rnum=0
  for p in {1..999}; do rec $rnum $p; done
  for r in {1..299}; do rec $rnum 1; rnum=$((rnum + 1)); done
  for p in {1..999}; do rec $rnum $p; done
  for r in {1..299}; do rec $rnum 1; rnum=$((rnum + 1)); done
} > "$data/cram/multi_ref.sam"
for mf in -1 0 1; do cr "multi_ref.mf${mf/-/m}" "$data/cram/multi_ref.sam" - "seqs_per_slice=100,no_ref=1,multi_seq_per_slice=$mf"; done
rm -f "$data/cram/multi_ref.sam"
for v in 3.0 3.1; do cr "pe_small.noref.v${v//./}" "$data/pe/small.bam" - "version=$v,no_ref=1"; done
for k in pe md; do
  for f in $data/$k/*.bam; do cr "${k}_${f:t:r}" "$f" - "version=3.1,no_ref=1" ${k}refs; done
done
if [[ -f $data/mp/pairs.txt ]]; then
  while IFS=$'\t' read -r n fa; do
    [[ $n == *_gz ]] && continue
    for v in 3.0 3.1; do
      out=$data/cram/mp_$n.v${v//./}.cram
      # bcftools' mpileup.1-4 name an M5 that their mpileup.ref.fa does not have (a cut of chr17): written without it.
      "$S" view -C --no-PG -T "$data/mp/$fa" --output-fmt-option "version=$v" -o "$out" "$data/mp/$n.bam" 2>/dev/null ||
        "$S" view -h --no-PG "$data/mp/$n.bam" | sed $'s/\tM5:[0-9a-f]*//' |
          "$S" view -C --no-PG -T "$data/mp/$fa" --output-fmt-option "version=$v" -o "$out" -
      "$S" index "$out"
      print -r -- "$n.v${v//./}"$'\t'"$out"$'\t'"$data/mp/$fa" >> "$data/cram/mprefs.txt"
      [[ $n == synth_* ]] && print -r -- "${n}_gz.v${v//./}"$'\t'"$out"$'\t'"$data/mp/$fa.gz" >> "$data/cram/mprefs.txt"
    done
  done < "$data/mp/pairs.txt"
fi
fi

# Inputs without their EOF block, for the warnings htslib prints about it ("EOF marker is absent"; the eof_ cases).
# noeof/ (BAM, slices 1 and 5), each indexed by the oracle as it is:
#   small.bam, header_only.bam  synth/small.bam and bad/header_only.bam without their last 28 bytes, the BGZF EOF block
#   empty_block.bam             small.bam ending in an empty block that is not the EOF block (stored, 31 bytes):
#                               bgzf_check_EOF finds no EOF block, yet the data ends on an empty block
#   mp_synth_M.bam              mp/synth_M.bam without its EOF block; the manifest gives mp/synth.fa as its reference
# cram/noeof/ (CRAM, slice 6), cut exactly at a container boundary, each indexed by the oracle as it is
# (noeofrefs.txt, all with cram/ce.fa): ce#1000 with 7 records a slice and 5 slices a container cut where its 13th
# container starts (420 of 1000 records) and without its 38-byte EOF container; ce#1000 as CRAM 2.1 without its
# 30-byte EOF container; ce#1000 cut where its first container starts (the header only).
if [[ $part == all || $part == eof ]]; then
rm -rf "$data/noeof" && mkdir -p "$data/noeof"
cut_eof() { head -c $(($(size_of "$1") - $2)) "$1" > "$3"; }  # cut_eof IN BYTES OUT: IN without its last BYTES
cut_eof "$data/synth/small.bam" 28 "$data/noeof/small.bam"
cut_eof "$data/bad/header_only.bam" 28 "$data/noeof/header_only.bam"
{ cat "$data/noeof/small.bam"
  print -rn -- $'\x1f\x8b\x08\x04\0\0\0\0\0\xff\x06\0BC\x02\0\x1e\0\x01\0\0\xff\xff\0\0\0\0\0\0\0\0'
} > "$data/noeof/empty_block.bam"
[[ -f $data/mp/synth_M.bam ]] && cut_eof "$data/mp/synth_M.bam" 28 "$data/noeof/mp_synth_M.bam"
for f in $data/noeof/*.bam; do "$S" index "$f" 2>/dev/null; done
fi
if [[ $part == all || $part == slice6 || $part == eof ]] && [[ -f $data/cram/ce.fa ]]; then
n=$data/cram/noeof
rm -rf "$n" && mkdir -p "$n"
ms=$data/cram/ce#1000.ms.cram
head -c "$(gzip -dc "$ms.crai" | awk '{print $4}' | uniq | sed -n 13p)" "$ms" > "$n/ce#1000.ms.cut13.cram"
head -c "$(gzip -dc "$ms.crai" | awk '{print $4}' | uniq | sed -n 1p)" "$ms" > "$n/ce#1000.ms.header.cram"
head -c $(($(size_of "$ms") - 38)) "$ms" > "$n/ce#1000.ms.noeof.cram"
v21=$data/cram/ce#1000.v21.cram
head -c $(($(size_of "$v21") - 30)) "$v21" > "$n/ce#1000.v21.noeof.cram"
: > "$n/noeofrefs.txt"
for f in $n/*.cram; do
  "$S" index "$f" 2>/dev/null || rm -f "$f.crai"
  print -r -- "${f:t:r}"$'\t'"$f"$'\t'"$data/cram/ce.fa" >> "$n/noeofrefs.txt"
done
fi

# Slice 7: minibwa (mb/). corpus/synth_mb.py's genome (synth.fa, and gzipped) and minibwa's own test chrM with its
# reads, each indexed by the oracle with the FASTA's path as the prefix, as GenACGT indexes; synth_mb.py's read sets
# (paired 100/150/250 and trimmed, FASTA, single-end, interleaved, /1 /2 names, accurate long reads); references an
# indexer can trip on (edge_*.fa); malformed read files (bad/); kit.hdr, @CO lines as GenACGT's -H file has them.
if [[ $part == all || $part == slice7 ]]; then
rm -rf "$data/mb" && mkdir -p "$data/mb/bad" "$data/mb/edge"
MB=$root/oracle/prefix/bin/minibwa
T=$src/minibwa-18bd00aaa868529c9dc5357a59d767d17d5da44a/test
m=$data/mb
python3 -I "$here/synth_mb.py" ref 71 > "$m/synth.fa"
gzip -n -c "$m/synth.fa" > "$m/synth.fa.gz"
for f in chrM-human.fa.gz chrM-read_1.fa.gz chrM-read_2.fa.gz; do clone "$T/$f" "$m/$f"; done
for f in synth.fa chrM-human.fa.gz; do "$MB" index "$m/$f" "$m/$f" 2>/dev/null; done
python3 -I "$here/synth_mb.py" edgeref "$m/edge"
gzip -n -c "$m/edge/edge_basic.fa" > "$m/edge/edge_basic.fa.gz"
rd() { python3 -I "$here/synth_mb.py" reads "$m/synth.fa" "$@"; }
rd pe150 100000 1 "$m/pe150" && gzip -n "$m"/pe150_{1,2}.fq
rd pe100 20000 2 "$m/pe100"
rd pe250 10000 3 "$m/pe250" && gzip -n "$m"/pe250_{1,2}.fq
rd trim 20000 4 "$m/trim"
rd fa 10000 7 "$m/fa" && gzip -n "$m"/fa_{1,2}.fa
rd il 10000 5 "$m/il"
rd slash 5000 6 "$m/slash"
rd se 20000 8 "$m/se"
rd long 300 9 "$m/long"
python3 -I "$here/synth_mb.py" bad "$m/bad"
print -r -- $'@CO\tGenACGT kit card: lab=Synthetic Labs; kit=SYN-0001; assembly=synthetic\n@CO\tGenACGT read group: L1' > "$m/kit.hdr"
fi

# SAM text input (slices 1, 2 and 5): every sorted/ BAM and synth/small.bam as plain SAM (sam/plain) and as BGZF SAM
# (sam/gz, indexed by the oracle: a .bai with offsets into the compressed text); synth/unsorted.bam as plain SAM; the
# mp/ BAMs as BGZF SAM, indexed, with their reference (sam/mp); malformed SAM (sam/bad): no header where @SQ is
# needed, a bad POS in the 4th record (plain and BGZF), a header key of one letter, an unknown header type.
if [[ $part == all || $part == sam ]]; then
rm -rf "$data/sam" && mkdir -p "$data/sam"/{plain,gz,mp,bad}
for f in $data/sorted/*.bam $data/synth/small.bam $data/synth/unsorted.bam; do
  n=${f:t:r}; [[ $f == $data/synth/* ]] && n=synth_$n
  "$S" view -h --no-PG -o "$data/sam/plain/$n.sam" "$f" 2>/dev/null || { rm -f "$data/sam/plain/$n.sam"; continue; }
  [[ $n == synth_unsorted ]] && continue
  g=$data/sam/gz/$n.sam.gz
  "$S" view -h --no-PG -O sam.gz -o "$g" "$f" 2>/dev/null || { rm -f "$g"; continue; }
  "$S" index "$g" 2>/dev/null || rm -f "$g.bai"
done
if [[ -f $data/mp/pairs.txt ]]; then
  while IFS=$'\t' read -r n fa; do
    g=$data/sam/mp/$n.sam.gz
    if "$S" view -h --no-PG -O sam.gz -o "$g" "$data/mp/$n.bam" 2>/dev/null && "$S" index "$g" 2>/dev/null; then
      print -r -- "$n"$'\t'"$fa" >> "$data/sam/mp/pairs.txt"
    fi
  done < "$data/mp/pairs.txt"
fi
b=$data/sam/bad
small=$data/sam/plain/synth_small.sam
rec() { awk -v a=$1 -v b=$2 '!/^@/ && ++n >= a && n <= b' "$small"; }
rec 1 5 > "$b/no_header.sam"
{ grep '^@' "$small"; rec 1 3; rec 4 4 | awk -F'\t' 'BEGIN{OFS="\t"} {$4="x12"; print}'; rec 5 6; } > "$b/bad_pos.sam"
"$root/oracle/prefix/bin/bgzip" -c "$b/bad_pos.sam" > "$b/bad_pos.sam.gz"
{ print -r -- $'@HD\tVN:1.6'; print -r -- '@S'; rec 1 2; } > "$b/short_key.sam"
{ grep '^@' "$small"; print -r -- $'@XY\tfoo'; rec 1 2; } > "$b/bad_type.sam"
fi

# embed2/ (`corpus/gen.sh embed2`; needs mp/): CRAM output with a reference built from the reads (embed_ref=2).
# part.fa is mp/synth.fa without chrX, a reference that lacks one contig of synth_M.bam; synth_M5.bam is synth_M.bam
# with @SQ M5 tags (no UR) and MD/NM on its records, as a CRAM round trip gives them. The cases name them ({data}).
if [[ $part == all || $part == embed2 ]] && [[ -f $data/mp/synth_M.bam ]]; then
e=$data/embed2
rm -rf "$e" && mkdir -p "$e"
"$S" faidx "$data/mp/synth.fa" chr1 chr2 chrY chrM > "$e/part.fa" && "$S" faidx "$e/part.fa"
"$S" view --no-PG -C -T "$data/mp/synth.fa" "$data/mp/synth_M.bam" \
  | "$S" view --no-PG -b -T "$data/mp/synth.fa" -o "$e/m5.tmp.bam" -
"$S" view -H --no-PG "$e/m5.tmp.bam" | sed -E $'s/\tUR:[^\t]*//' > "$e/m5.hdr.sam"
"$S" reheader --no-PG "$e/m5.hdr.sam" "$e/m5.tmp.bam" > "$e/synth_M5.bam"
rm -f "$e/m5.tmp.bam" "$e/m5.hdr.sam"
[[ $part == embed2 ]] && exit 0
fi

# catcram/ (`corpus/gen.sh catcram`; needs mp/): CRAM pieces for samtools cat, as a build writes its CRAM side by side
# (view -C with the reference): mp/synth_M.bam (two @RG) by contigs, p1 chr1, p2 chr2 chrX, p3 chrY chrM, as CRAM 3.1
# (p*.v31) and 3.0 (p*.v30); list.txt names the 3.1 pieces for -b. Pieces with other @RG lines, CRAM 3.1: rgA (chrX,
# rgA its only @RG and every read's), rgB (chrY, likewise rgB), rgBA (chr2, both @RG in the other order), rgmix (chrM,
# rgB the only @RG, every other read without RG: RG is no constant in its containers), rgnone (chrY, rgB the only @RG,
# no read with RG); rgAn and rgBn are rgA and rgB written again with no_ref=1 (their compression headers hold RR=0).
# The cases name them ({data}).
if [[ $part == all || $part == catcram ]] && [[ -f $data/mp/synth_M.bam ]]; then
c=$data/catcram
rm -rf "$c" && mkdir -p "$c"
ref=$data/mp/synth.fa bam=$data/mp/synth_M.bam
for v in 3.1 3.0; do
  t=v${v//./}
  "$S" view -C --no-PG -T "$ref" --output-fmt-option version=$v -o "$c/p1.$t.cram" "$bam" chr1
  "$S" view -C --no-PG -T "$ref" --output-fmt-option version=$v -o "$c/p2.$t.cram" "$bam" chr2 chrX
  "$S" view -C --no-PG -T "$ref" --output-fmt-option version=$v -o "$c/p3.$t.cram" "$bam" chrY chrM
done
printf '%s\n' "$c/p1.v31.cram" "$c/p2.v31.cram" "$c/p3.v31.cram" > "$c/list.txt"
piece() {  # piece NAME REGION FILTER...: synth_M.bam's REGION as SAM through FILTER, written as CRAM 3.1
  local n=$1 r=$2; shift 2
  "$S" view -h --no-PG "$bam" "$r" | "$@" | "$S" view -C --no-PG -T "$ref" -o "$c/$n.cram" -
}
piece rgA chrX sed -e $'/^@RG\tID:rgB/d' -e $'s/\tRG:Z:rgB/\tRG:Z:rgA/'
piece rgB chrY sed -e $'/^@RG\tID:rgA/d' -e $'s/\tRG:Z:rgA/\tRG:Z:rgB/'
piece rgBA chr2 awk '/^@RG\tID:rgA/ { a = $0; next } /^@RG\tID:rgB/ { print; print a; next } { print }'
piece rgmix chrM awk '/^@RG\tID:rgA/ { next } /^@/ { print; next }
  { if (++n % 2) sub(/\tRG:Z:rg[AB]/, ""); else sub(/\tRG:Z:rgA/, "\tRG:Z:rgB"); print }'
piece rgnone chrY sed -e $'/^@RG\tID:rgA/d' -e $'s/\tRG:Z:rg[AB]//'
for x in A B; do "$S" view --no-PG -O cram,no_ref=1 -o "$c/rg${x}n.cram" "$c/rg$x.cram"; done
[[ $part == catcram ]] && exit 0
fi

# catreg/ (`corpus/gen.sh catreg`; needs mp/): CRAM for samtools cat -r/-p/-q/-f, sorted and indexed, its containers
# small so that a region starts and ends inside them. r.v31 and r.v30: mp/synth_M.bam as CRAM 3.1 and 3.0 in containers
# of 1,000 records; un: the same with 2,500 unmapped reads at the end ("*"); mr: un with multi_seq_per_slice=1
# (every container multi-reference, the last ones unmapped reads only); auto: 1,600 of chrM's reads over 40 contigs c1-c40 (small.fa: chrM's sequence under
# each name) in containers of 200, where htslib turns multi-reference on by itself; rgA and rgB: chrX with one @RG each
# (rgA, rgB), containers of 500 (rgB after rgA needs its RG renumbered); noidx: r.v31 without an index.
if [[ $part == all || $part == catreg ]] && [[ -f $data/mp/synth_M.bam ]]; then
c=$data/catreg
rm -rf "$c" && mkdir -p "$c"
ref=$data/mp/synth.fa bam=$data/mp/synth_M.bam
for v in 3.1 3.0; do
  "$S" view -C --no-PG -T "$ref" --output-fmt-option version=$v --output-fmt-option seqs_per_slice=1000 \
    -o "$c/r.v${v//./}.cram" "$bam"
done
{ "$S" view -h --no-PG "$bam"
  "$S" view --no-PG "$bam" chrY |  # awk reads it all: a pipe closed early fails the pipeline (pipefail)
    awk -F'\t' -v OFS='\t' 'NR <= 2500 { $1 = "u" NR; $2 = 4; $3 = "*"; $4 = 0; $5 = 0; $6 = "*"; $7 = "*"; $8 = 0; $9 = 0; print }'
} | "$S" view -C --no-PG -T "$ref" --output-fmt-option seqs_per_slice=1000 -o "$c/un.cram" -
"$S" view -C --no-PG -T "$ref" --output-fmt-option seqs_per_slice=1000 --output-fmt-option multi_seq_per_slice=1 \
  -o "$c/mr.cram" "$c/un.cram"
seq=$("$S" faidx "$ref" chrM | sed 1d)
for i in {1..40}; do print ">c$i"; print -r -- "$seq"; done > "$c/small.fa"
"$S" faidx "$c/small.fa"
"$S" view -h --no-PG "$bam" chrM | awk -F'\t' -v OFS='\t' '
  /^@HD/ { print; for (i = 1; i <= 40; i++) print "@SQ", "SN:c" i, "LN:16569"; next }
  /^@SQ/ { next }
  /^@/ { print; next }
  ++n <= 1600 { $3 = "c" (int((n - 1) / 40) + 1); if ($7 != "*") $7 = "="; print }' |
  "$S" view -C --no-PG -T "$c/small.fa" --output-fmt-option seqs_per_slice=200 -o "$c/auto.cram" -
for x in A B; do
  "$S" view -h --no-PG "$bam" chrX | awk -v id=rg$x '/^@RG/ { if ($2 == "ID:rgA") { sub(/ID:rgA/, "ID:" id); print } next }
    /^@/ { print; next } { sub(/\tRG:Z:rg[AB]/, "\tRG:Z:" id); print }' |
    "$S" view -C --no-PG -T "$ref" --output-fmt-option seqs_per_slice=500 -o "$c/rg$x.cram" -
done
for f in r.v31 r.v30 un mr auto rgA rgB; do "$S" index "$c/$f.cram"; done
clone "$c/r.v31.cram" "$c/noidx.cram"
[[ $part == catreg ]] && exit 0
fi

# samtools coverage -b (slice 8): file lists, one name a line, with the absolute paths read_file_list needs (it looks
# each name up from the run's own directory). list.txt: the two mp/ samples, a blank line and trailing blanks between
# them; broken.txt: one name that does not exist; empty.txt: blank lines only.
if [[ $part == all || $part == cov ]] && [[ -f $data/mp/synth_M.bam ]]; then
rm -rf "$data/cov" && mkdir -p "$data/cov"
printf '%s\n\n%s  \n' "$data/mp/synth_M.bam" "$data/mp/synth_F.bam" > "$data/cov/list.txt"
printf '%s\n%s\n' "$data/mp/synth_M.bam" "$data/mp/no_such.bam" > "$data/cov/broken.txt"
printf '\n  \n\n' > "$data/cov/empty.txt"
fi

# sorttag/ (`corpus/gen.sh sorttag`, not in the manifest: the cases name it): mixed.sam, a SAM whose XT tag has every
# type sort -t compares (integers of each width, f with nan/inf, Z, H, A, B), int against float and Z against H with
# equal values, the tag missing, unmapped reads and names that sort apart naturally and in ASCII; ties on the tag fall
# back to position or name.
if [[ $part == all || $part == sorttag ]]; then
rm -rf "$data/sorttag" && mkdir -p "$data/sorttag"
() {  # a function, so its integer i and n and the arrays stay local: the manifest below reads n and f as text
  local -a vals names t f; local v nm flag ref pos cig
  print -r -- $'@HD\tVN:1.6\tSO:unsorted\tGO:none'
  print -r -- $'@SQ\tSN:chr1\tLN:5000'
  print -r -- $'@SQ\tSN:chr2\tLN:5000'
  vals=(XT:i:5 XT:i:-3 XT:i:200 XT:i:-200 XT:i:40000 XT:i:-40000 XT:i:3000000000 XT:f:5 XT:f:-3.5 XT:f:nan XT:f:inf
        XT:f:-inf XT:Z:abc XT:Z:ab XT:Z: XT:H:0A1B XT:Z:0A1B XT:A:x XT:A:B XT:B:c,1,2 XT:B:f,1.5 - XT:i:5 XT:Z:abc
        XT:f:5.0 XT:A:x XT:i:0 XT:f:0 XT:Z:abd XT:H:FF - XT:i:-3)
  names=(r10 r9 r09 r1 r2 r100 a7b a12b r3 r3 r3 x)
  integer i=0 n=${#vals}
  for v in $vals $vals; do
    (( ++i ))
    nm=${names[$(( (i * 7) % ${#names} + 1 ))]}
    flag=$(( (i % 3 == 0) ? 16 : 0 )); [[ $(( i % 5 )) == 0 ]] && flag=$(( flag | 64 | 1 ))
    if (( i % 11 == 0 )); then ref='*'; pos=0; flag=$(( flag | 4 )); cig='*'
    else ref=chr$(( i % 2 + 1 )); pos=$(( (i * 37) % 300 + 1 )); cig=8M; fi
    t=(); [[ $v != - ]] && t=($v)
    f=($nm $flag $ref $pos 30 $cig '*' 0 0 ACGTACGT IIIIIIII $t)
    print -r -- ${(pj:\t:)f}
  done
} > "$data/sorttag/mixed.sam"
fi
[[ $part == sorttag ]] && exit 0

# staleidx/: inputs whose index is older than the file, for hts_idx_load3's "The index file is older than the data
# file" warning (BAM, BGZF SAM, VCF and BCF; a CRAM's .crai is loaded without the check). Copies of synth/small.bam
# with its .bai; with a .bai named small_stem.bai; with a fresh .bai and an old .csi (small_csi: htslib takes the
# .csi first) and the other way round (small_bai); sam/gz's synth_small.sam.gz with its .bai; mp/synth_M.bam with its
# .bai (with mp/synth.fa); cram/ce#1000.v30.cram with its .crai (with cram/ce.fa); consensus/mt.vcf.gz with its .csi,
# with a .tbi (mt_tbi), with a fresh .tbi and an old .csi (mt_csi) and the other way round (mt_tbi2), and mt.bcf with
# its .csi; small.bed for view -L. An old index is dated 1 January 2000. `corpus/gen.sh staleidx` builds them alone (needs synth/, sam/,
# mp/, cram/ and consensus/).
if [[ $part == all || $part == staleidx ]]; then
B=$root/oracle/prefix/bin/bcftools
st=$data/staleidx
rm -rf "$st" && mkdir -p "$st"
old() { touch -t 200001010000 "$@"; }
for n in small small_stem small_csi small_bai; do clone "$data/synth/small.bam" "$st/$n.bam"; done
clone "$data/synth/small.bam.bai" "$st/small.bam.bai" && old "$st/small.bam.bai"
clone "$data/synth/small.bam.bai" "$st/small_stem.bai" && old "$st/small_stem.bai"
for n in small_csi small_bai; do
  "$S" index -c "$st/$n.bam" && clone "$data/synth/small.bam.bai" "$st/$n.bam.bai" && touch "$st/$n.bam.bai"
done
old "$st/small_csi.bam.csi" "$st/small_bai.bam.bai"
clone "$data/sam/gz/synth_small.sam.gz" "$st/small.sam.gz" && clone "$data/sam/gz/synth_small.sam.gz.bai" "$st/small.sam.gz.bai"
clone "$data/mp/synth_M.bam" "$st/mp.bam" && clone "$data/mp/synth_M.bam.bai" "$st/mp.bam.bai"
clone "$data/cram/ce#1000.v30.cram" "$st/ce.cram" && clone "$data/cram/ce#1000.v30.cram.crai" "$st/ce.cram.crai"
old "$st/small.sam.gz.bai" "$st/mp.bam.bai" "$st/ce.cram.crai"
print -r -- $'chr1\t1000\t60000\nchr2\t0\t30000' > "$st/small.bed"
c=$data/consensus
for n in mt mt_tbi mt_csi mt_tbi2; do clone "$c/mt.vcf.gz" "$st/$n.vcf.gz"; done
clone "$c/mt.vcf.gz.csi" "$st/mt.vcf.gz.csi"
"$B" index -f -t "$st/mt_tbi.vcf.gz"
for n in mt_csi mt_tbi2; do "$B" index -f "$st/$n.vcf.gz" && "$B" index -f -t "$st/$n.vcf.gz"; done
clone "$c/mt.bcf" "$st/mt.bcf" && clone "$c/mt.bcf.csi" "$st/mt.bcf.csi"
old "$st/mt.vcf.gz.csi" "$st/mt_tbi.vcf.gz.tbi" "$st/mt_csi.vcf.gz.csi" "$st/mt_tbi2.vcf.gz.tbi" "$st/mt.bcf.csi"
[[ $part == staleidx ]] && { print "corpus: staleidx/ $(du -sh $st | cut -f1)"; exit 0; }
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
  # minibwa: path2 is the index prefix to map against ({ref}); a pair's R2 is {mate} (R1's name with _2).
  if [[ -d $data/mb ]]; then
    m=$data/mb
    for f in $m/synth.fa $m/synth.fa.gz $m/chrM-human.fa.gz $m/edge/*; do print -r -- "mbref_${f:t}"$'\t'"$f"$'\tmbref\t0\t'; done
    for f in $m/(pe150|pe100|pe250|trim|fa)_1.*; do print -r -- "mbpe_${f:t}"$'\t'"$f"$'\tmbpe\t0\t'"$m/synth.fa"; done
    print -r -- "mbpe_chrM-read_1.fa.gz"$'\t'"$m/chrM-read_1.fa.gz"$'\tmbpe\t0\t'"$m/chrM-human.fa.gz"
    for f in $m/(se|long).fq; do print -r -- "mbse_${f:t}"$'\t'"$f"$'\tmbse\t0\t'"$m/synth.fa"; done
    for f in $m/(il|slash).fq; do print -r -- "mbil_${f:t}"$'\t'"$f"$'\tmbil\t0\t'"$m/synth.fa"; done
    for f in $m/bad/*; do print -r -- "mbbad_${f:t}"$'\t'"$f"$'\tmbbad\t0\t'"$m/synth.fa"; done
  fi
  # SAM text: plain, BGZF (indexed where the oracle indexes it), the mp/ set as BGZF SAM with its reference, malformed.
  for f in $data/sam/plain/*.sam(N); do print -r -- "sam_${f:t:r}"$'\t'"$f"$'\tsam\t0\t'; done
  for f in $data/sam/gz/*.sam.gz(N); do i=0; [[ -f $f.bai ]] && i=1; print -r -- "samgz_${${f:t}%.sam.gz}"$'\t'"$f"$'\tsamgz\t'$i$'\t'; done
  if [[ -f $data/sam/mp/pairs.txt ]]; then
    while IFS=$'\t' read -r n fa; do print -r -- "mpsam_$n"$'\t'"$data/sam/mp/$n.sam.gz"$'\tmpsam\t1\t'"$data/mp/$fa"; done < "$data/sam/mp/pairs.txt"
  fi
  for f in $data/sam/bad/*(N); do print -r -- "sambad_${f:t}"$'\t'"$f"$'\tsambad\t0\t'; done
  # BAM without its EOF block: path2 is the reference of the mpileup input.
  for f in $data/noeof/*.bam(N); do
    ref=; [[ ${f:t} == mp_synth_M.bam ]] && ref=$data/mp/synth.fa
    print -r -- "noeof_${f:t:r}"$'\t'"$f"$'\tnoeof\t1\t'"$ref"
  done
  # CRAM: path2 is the reference to decode with, empty when the CRAM needs none (no_ref).
  for k l in cram cramrefs crammp mprefs crampe perefs crammd mdrefs cramnoeof noeof/noeofrefs; do
    l=$data/cram/$l.txt
    [[ -f $l ]] || continue
    while IFS=$'\t' read -r n f ref; do
      i=0; [[ -f $f.crai ]] && i=1; [[ $ref == - ]] && ref=
      print -r -- "${k}_$n"$'\t'"$f"$'\t'$k$'\t'$i$'\t'"$ref"
    done < "$l"
  done
} > "$data/manifest.tsv"
print "corpus: $(($(wc -l < $data/manifest.tsv) - 1)) files, $(du -sh $data | cut -f1)"
awk -F'\t' 'NR>1{k[$3]++; if($4==1)ix++} END{for(x in k) printf "  %s %d\n", x, k[x]; printf "  indexed %d\n", ix}' "$data/manifest.tsv"
