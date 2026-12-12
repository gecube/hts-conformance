Title: fixmate: trimming a read at the end of a contig turns an N into soft clips, and the BAM cannot be read back

Found in the same experiment as samtools/htslib#2234 (porting samtools to Rust and Go and comparing the ports with samtools 1.25 command by command); as there, most of the work was done by Claude Opus 5.5 on my Mac, and I directed it and checked the results myself.

**Summary:** fixmate's default sanitizer (`bam_trim`, for an alignment that runs past the end of its contig) makes the part past the end a soft clip whose length is the reference length, not the query length. When the operation that crosses the end is an N (or D), the new CIGAR claims more query bases than SEQ has. fixmate exits 0, and htslib then refuses the record: `samtools view`, `sort` or `index` of fixmate's output fails at it.

```
$ printf '@SQ\tSN:c1\tLN:200\nr1\t3\tc1\t101\t60\t50M500N50M\t=\t101\t0\t%s\t%s\n' \
    $(printf 'A%.0s' {1..100}) $(printf 'I%.0s' {1..100}) > trim.sam
$ samtools fixmate -O sam --no-PG trim.sam - | cut -f1-9
r1	1	c1	101	60	50M50N500S	*	0	0
$ samtools fixmate --no-PG trim.sam out.bam; echo $?
0
$ samtools view out.bam
[E::bam_read1] CIGAR and query sequence lengths differ for r1
samtools view: error reading file "out.bam"
```

The read has 100 bases; `50M50N500S` claims 550. `bam_trim` keeps `50M` and `50N` (up to position 200), then sets the soft clip to `pos - end` = 450 (the rest of the `500N`, which consumes no query) and adds the trailing `50M` to it.

A possible fix: when building the trailing soft clip, count only query-consuming operations (the part of the crossing operation past `end` only for M/=/X/I, nothing for N/D, and later N/D/P dropped rather than added), so the CIGAR keeps SEQ's length.

Such records come from spliced aligners (STAR, HISAT2, minimap2 -x splice) on short contigs (decoys, alt and unplaced contigs, chrM). samtools 1.25 from the release tarball and samtools develop at 9683f68 (with htslib develop at c01ee6b) give the same; macOS 27.0.1 arm64.
