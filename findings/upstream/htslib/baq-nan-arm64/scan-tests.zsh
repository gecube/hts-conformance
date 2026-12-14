#!/bin/zsh
# Runs the traced bcftools mpileup over the BAMs in bcftools' and samtools' test directories, with a FASTA found by name.
setopt null_glob
T=$1; root=$2
for bam in $root/bcftools-1.25/test/**/*.bam $root/samtools-1.25/test/**/*.bam; do
  d=${bam:h}; s=${bam:t:r}; fa=
  for c in $d/$s.fa $d/${s%%.*}.fa $d/${s%%.*}.ref.fa $d/${s%%#*}.fa $d/mpileup.ref.fa; do [[ -f $c ]] && { fa=$c; break }; done
  [[ -n $fa ]] || continue
  PROBALN_TRACE=1 $T mpileup --no-version -a AD -f $fa $bam 2>$root/../../scan.err >/dev/null
  h=$(grep -c '^PROBALN Pr1' $root/../../scan.err)
  print "$h ${bam#$root/} ${fa:t}"
done
