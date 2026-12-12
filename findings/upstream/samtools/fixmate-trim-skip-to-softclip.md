Title: fixmate: trimming a read at the end of a contig turns an N or D into soft clips, and the BAM cannot be read back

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

The read has 100 bases; `50M50N500S` claims 550. `bam_trim` keeps `50M` and `50N` (up to position 200), then sets the soft clip to `pos - end` = 450 (the rest of the `500N`, which consumes no query) and adds the trailing `50M` to it. With `50M500D50M` the result is `50M50D500S`, the same way.

A possible fix: count only query-consuming operations in the soft clip.

```diff
--- a/bam_mate.c
+++ b/bam_mate.c
@@ -299,14 +299,16 @@
     if (pos-oplen < end) {
         // Partial CIGAR op?  Split existing tag.
         cigar[old_i++] = bam_cigar_gen(end - (pos-oplen), op);
-        new_cigar[j++] = bam_cigar_gen(pos-end, BAM_CSOFT_CLIP);
+        new_cigar[j++] = bam_cigar_gen((bam_cigar_type(op) & 1) ? pos-end : 0,
+                                       BAM_CSOFT_CLIP);
     } else if (pos > end) {
         // entirely off the chromosome; this will trigger CIGAR *, MQUAL 0
         b->core.flag |= BAM_FUNMAP;
         b->core.flag &= ~BAM_FPROPER_PAIR;
     } else {
         // CIGAR op started on the trim junction
-        new_cigar[j++] = bam_cigar_gen(oplen, BAM_CSOFT_CLIP);
+        new_cigar[j++] = bam_cigar_gen((bam_cigar_type(op) & 1) ? oplen : 0,
+                                       BAM_CSOFT_CLIP);
     }
 
     // Replace trailing elements.
@@ -315,7 +317,7 @@
         oplen = bam_cigar_oplen(cigar[i]);
         if (op == BAM_CHARD_CLIP) {
             new_cigar[j++] = cigar[i];
-        } else if (j > 0) {
+        } else if (j > 0 && (bam_cigar_type(op) & 1)) {
             new_cigar[j-1] =
                 bam_cigar_gen(bam_cigar_oplen(new_cigar[j-1]) + oplen,
                               BAM_CSOFT_CLIP);
```

With this change to samtools 1.25, the read above becomes `50M50N50S` (and `50M50D50S`), and `samtools view` reads fixmate's output. An alignment trimmed inside an M keeps the same result as before (`100M` at 151 still gives `50M50S`), and `50M10I500N40M5H` gives `50M10I50N40S5H` instead of `50M10I50N490S5H`. If nothing that consumes query follows the N or D, this leaves a `0S`, which htslib reads; dropping it would be tidier. We did not run samtools' test suite with it.

We hit this with synthetic input in our harness, not with an aligner's output. An alignment past its contig end is what the sanitizer is for, and when the operation crossing the end is an N or a D the result is a record htslib cannot read back. samtools 1.25 from the release tarball and samtools develop at 9683f68 (with htslib develop at c01ee6b) give the same; macOS 27.0.1 arm64.
