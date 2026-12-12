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
size=$(stat -f %z "$small")
head -c $((size - 28)) "$small" > "$data/bad/no_eof.bam"
head -c $((size / 2)) "$small" > "$data/bad/half.bam"
print -n "not a bam file" > "$data/bad/text.bam"
: > "$data/bad/empty.bam"
"$S" view -H -b --no-PG -o "$data/bad/header_only.bam" "$small"

{
  print -r -- $'name\tpath\tkind\tindexed'
  for f in $data/up/*.bam; do print -r -- "${f:t:r}"$'\t'"$f"$'\tup\t0'; done
  for f in $data/sorted/*.bam; do print -r -- "${f:t:r}"$'\t'"$f"$'\tsorted\t1'; done
  for f in $data/synth/*.bam; do i=0; [[ -f $f.bai ]] && i=1; print -r -- "synth_${f:t:r}"$'\t'"$f"$'\tsynth\t'$i; done
  for f in $data/bad/*.bam; do print -r -- "bad_${f:t:r}"$'\t'"$f"$'\tbad\t0'; done
} > "$data/manifest.tsv"
print "corpus: $(($(wc -l < $data/manifest.tsv) - 1)) files, $(du -sh $data | cut -f1)"
awk -F'\t' 'NR>1{k[$3]++; if($4==1)ix++} END{for(x in k) printf "  %s %d\n", x, k[x]; printf "  indexed %d\n", ix}' "$data/manifest.tsv"
