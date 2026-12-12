# noodles-bam: a BAI built by noodles lists bins in another order than htslib's

- Crates: noodles-bam 0.100.0 (`bam::fs::index`, `bai::fs::write`), noodles-csi 0.64.0 (`binning_index::Indexer`).
- Found by: the Rust port's `samtools index` (cases `index_o`, `index_threads`, `index_inplace` compare the BAI bytes).

## Minimal input

`data/bai-bin-order.sam`: two references, two reads on `c1` 20 kb apart (bins 4681 and 4682), one on `c2`, one
unplaced unmapped read. `data/bai-bin-order.bam` is it as BAM (`samtools view -b --no-PG`).

```sh
samtools index -o bai-bin-order.htslib.bai bai-bin-order.bam
# noodles: bam::fs::index("bai-bin-order.bam") then bai::fs::write(..)  -> bai-bin-order.noodles.bai
cmp bai-bin-order.htslib.bai bai-bin-order.noodles.bai   # differ: char 13
```

Both files are in `data/`. The content is the same (same bins, chunks, linear index, pseudo-bin, unplaced count);
only the order of the bins of reference 0 differs:

| | bins of `c1`, as written |
|---|---|
| htslib 1.25 | 4681, 4682, 37450 (pseudo-bin) |
| noodles | 4682, 4681, 37450 (pseudo-bin) |

## htslib vs noodles

htslib keeps the bins of a reference in a khash table (`KHASH_MAP_INIT_INT(bin, bins_t)`, hts.c) and
`idx_save_core` writes them in bucket order: the order depends on the table size, on the rehashes while bins were
added, and on the deletions `compress_binning` makes when it merges small bins into their parents. noodles-csi's
`ReferenceSequence::optimize` rebuilds the bin map by walking ids from the largest down, so a BAI from noodles lists
bins in descending id order with the pseudo-bin last.

Over the 392 coordinate-sorted BAMs of the corpus, the noodles BAI is byte-identical to samtools' for 361 (one bin
per reference or bucket order that happens to match), has the same content in another order for 28, and noodles
fails on 3 that htslib indexes (two with CIGAR op 9 `B`, one with `@HD VN:1`; read failures, outside this finding).
synth_small (10k reads) differs in order only.

## Verdict

Difference the spec allows. SAMv1 §5.2 defines the BAI layout but not the order of `bin` entries within a
reference; readers look bins up by id. Any reader accepts either file, but a tool held to byte-identical
indexes (as `samtools index` here) cannot use the noodles writer.

## Who writes such data

Every BAI: samtools/htslib, Picard and htsjdk each have their own order. Tools and pipelines that checksum
indexes, cache them by hash, or compare them to a reference output see the difference.

## Workaround in the port

[`samtools-rs/src/index.rs`](https://github.com/gecube/samtools-rs/blob/main/src/index.rs) ports `hts_idx_push`, `hts_idx_finish`, `update_loff`, `compress_binning` and `idx_save_core`,
and [`samtools-rs/src/khash.rs`](https://github.com/gecube/samtools-rs/blob/main/src/khash.rs) ports klib's khash (hash = key, quadratic probing, 0.77 load factor, kick-out rehash,
lazy deletion) so the bucket order is htslib's. The BAI bytes then match on all 394 indexed inputs, synth_big
(1M reads) included. Marked `// findings/noodles-bai-bin-order.md`.

## Upstream

No issue found (`gh api 'search/issues?q=repo:zaeleus/noodles+is:issue+bai+bin+order'`, also `bins+order`,
`bai+writer`). Related, closed: #213 (bins were in a `HashMap`, made deterministic by switching to `IndexMap`).
