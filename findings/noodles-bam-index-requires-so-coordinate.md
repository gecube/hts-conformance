# noodles-bam: `bam::fs::index` refuses a sorted BAM whose header lacks `@HD SO:coordinate`

- Crate: noodles-bam 0.100.0 (`bam::fs::index`).
- Found by: the Rust port's `samtools index`, while checking whether noodles' indexer could replace the port of
  htslib's.

## Minimal input

`data/index-no-so.sam`: one `@SQ` line, no `@HD`, one mapped read.

```sh
samtools view -b --no-PG -o index-no-so.bam index-no-so.sam
samtools index -o htslib.bai index-no-so.bam          # exit 0, writes the index
# noodles: bam::fs::index("index-no-so.bam")
#   Err(InvalidData, "invalid sort order: expected Some(\"coordinate\"), got None")
```

## htslib vs noodles

htslib (`sam_index` in sam.c, `hts_idx_push` in hts.c) never reads the header's sort order: it indexes any BAM
whose records arrive in coordinate order and fails on the first record out of order ("Unsorted positions",
"Chromosome blocks not continuous"). noodles checks `@HD SO` first and refuses the file without looking at the
records, also when they are sorted.

## Verdict

Gap (noodles is stricter than the format needs). SAMv1 §1.3 makes `SO` optional ("Sorting order of
alignments"); an index depends on the records' order, which `SO` only declares. The reverse case (a header
claiming `SO:coordinate` over unsorted records) is caught by noodles' `Indexer` at the first out-of-order record,
as by htslib.

## Who writes such data

Sorted BAMs without `@HD SO:coordinate`: headers replaced with `samtools reheader` or hand-built headers, tools
that sort but write their own header (or none), concatenations of sorted parts. `samtools index` accepts them all.

## Workaround in the port

None needed: the port builds the index with its own port of htslib's algorithm (see
noodles-bai-bin-order.md), which checks only the record order.

## Upstream

No issue found (`search/issues?q=repo:zaeleus/noodles+is:issue+sort+order`, `SO+coordinate`, `fs::index`).
