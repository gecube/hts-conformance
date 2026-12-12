# samtools fixmate: trimming a read at the end of a contig turns an N (or D) into soft clips, and the BAM it writes cannot be read back

- Tool: samtools 1.25 `fixmate` (bam_mate.c `bam_trim`, called by the default sanitizer, `-z all`).
- Found by: the slice-3 harness (`fixmate_m` on `synth/unsorted.bam`): the oracle's own output failed to decode.

## Minimal input

`data/fixmate-trim-skip.sam`: one 100-base read on a 200-base contig, `50M500N50M` at position 101 (a spliced
read whose second block runs past the end of the contig).

```sh
samtools fixmate -O sam --no-PG fixmate-trim-skip.sam - | cut -f1-9
#  r1  1  c1  101  60  50M50N500S  *  0  0
samtools fixmate --no-PG fixmate-trim-skip.sam out.bam; echo $?
#  0
samtools view out.bam; echo $?
#  [E::bam_read1] CIGAR and query sequence lengths differ for r1
#  samtools view: error reading file "out.bam"
#  1
```

## Cause

`bam_trim` walks the CIGAR to the operation that crosses the contig end, keeps the part of it that fits and turns
the rest of the read into a soft clip. The length of that clip is `pos - end`, a reference length. For M, = and X
it equals the query length; for N and D (which consume reference only) it does not, and the trailing operations
are added to it with their own lengths whatever kind they are. Here 50 bases of SEQ remain, but the CIGAR now
claims 50 + 500: `50M` kept, `450N` past the end counted as 450 clipped bases, `50M` added on top.

## How confirmed

Confirmed by the lead on the minimal input with samtools 1.25 (oracle build) and with samtools develop 9683f68 (2026-11-26) built against htslib develop c01ee6b: same output.

## Verdict

Bug in samtools. fixmate exits 0 and writes records that htslib rejects on reading,
so the next step of a pipeline (sort, markdup, index) fails, or silently stops at that record.

## Who writes such data

Spliced aligners (STAR, HISAT2, minimap2 -x splice) report N operations; alignments that run past the end of a
short contig (decoys, alt and unplaced contigs, circular chrM) appear when a reference is changed or merged.
fixmate's sanitizer is on by default, so any such record in a `samtools fixmate` step triggers it.

## Possible fix

In `bam_trim`, count only query-consuming operations into the soft clip: the clipped length of the crossing
operation is its query length beyond `end` (0 for N/D), and later N/D/P operations are dropped instead of being
added. The read keeps its SEQ length and the CIGAR stays consistent.

## In the ports

Both ports reproduce samtools' output byte for byte (the harness counts a BAM that neither the oracle nor the
port's output can be read back as equal when both fail at the same record).
