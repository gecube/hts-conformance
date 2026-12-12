#!/bin/zsh
# Builds the test corpus in corpus/data (gitignored) with the oracle samtools:
#   up/      every upstream htslib/samtools test SAM/BAM that samtools 1.25 reads, as BAM (unsorted, as given)
#   sorted/  the same, coordinate-sorted and indexed (.bai), where sorting and BAI indexing succeed
#   synth/   synthetic BAMs (corpus/synth.py): small.bam (10k reads) and big.bam (SYNTH_N reads, default 1M), sorted + .bai
#   bad/     damaged files for quickcheck and error paths
#   manifest.tsv  name, path, kind, indexed
set -euo pipefail
setopt pipefail null_glob
here=${0:A:h}
root=${here:h}
S=$root/oracle/prefix/bin/samtools
src=$root/oracle/src
data=$here/data
rm -rf "$data" && mkdir -p "$data"/{up,sorted,synth,bad}
# A copy that costs no space where the filesystem can clone (APFS; btrfs/XFS on Linux), a plain copy elsewhere.
if [[ $OSTYPE == darwin* ]]; then clone() { cp -c "$@"; } else clone() { cp --reflink=auto "$@"; } fi
size_of() { wc -c < "$1" | tr -d ' '; }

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

{
  print -r -- $'name\tpath\tkind\tindexed\tpath2'
  for f in $data/up/*.bam; do print -r -- "${f:t:r}"$'\t'"$f"$'\tup\t0\t'; done
  for f in $data/sorted/*.bam; do print -r -- "${f:t:r}"$'\t'"$f"$'\tsorted\t1\t'; done
  for f in $data/synth/*.bam; do i=0; [[ -f $f.bai ]] && i=1; print -r -- "synth_${f:t:r}"$'\t'"$f"$'\tsynth\t'$i$'\t'; done
  for f in $data/bad/*.bam; do print -r -- "bad_${f:t:r}"$'\t'"$f"$'\tbad\t0\t'; done
  for f in $data/lanes/*.l1.bam; do print -r -- "lanes_${${f:t}%.l1.bam}"$'\t'"$f"$'\tlanes\t0\t'"${f%.l1.bam}.l2.bam"; done
  for f in $data/fasta/*.(fa|fa.gz); do i=0; [[ -f $f.fai ]] && i=1; print -r -- "fa_${f:t}"$'\t'"$f"$'\tfasta\t'$i$'\t'; done
} > "$data/manifest.tsv"
print "corpus: $(($(wc -l < $data/manifest.tsv) - 1)) files, $(du -sh $data | cut -f1)"
awk -F'\t' 'NR>1{k[$3]++; if($4==1)ix++} END{for(x in k) printf "  %s %d\n", x, k[x]; printf "  indexed %d\n", ix}' "$data/manifest.tsv"
