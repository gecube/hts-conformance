# noodles-bgzf: no way to build a .gzi index from a BGZF file

- Crates: noodles-bgzf 0.54.0 (`gzi::Index`, `gzi::fs::read/write`), noodles-fasta 0.70.0.
- Found by: the Rust port's `samtools faidx` (case `faidx_index` compares the `.gzi` written beside a bgzipped
  FASTA byte for byte).

## Minimal input

Any BGZF file with more than one data block, e.g. the corpus `fasta/big.fa.gz` (bgzip of a 20 MB FASTA):

```sh
samtools faidx big.fa.gz        # writes big.fa.gz.fai and big.fa.gz.gzi (htslib bgzf_index_dump)
bgzip -r big.fa.gz              # the same .gzi
```

noodles-bgzf can read and write a `gzi::Index` (a list of (compressed, uncompressed) offsets), and
`gzi::Index::query` uses one, but nothing builds it from a BGZF stream: there is no counterpart of htslib's
`bgzf_index_build_init` / `bgzf_index_dump` or of `bgzip -r`, and noodles-fasta's indexer writes only the `.fai`.

## htslib vs noodles

htslib records, for every non-empty block it reads, the block's compressed offset and the running
uncompressed offset, and dumps the count followed by all pairs but the first (0, 0). A noodles user has to
walk the blocks themselves; `bgzf::io::Reader` exposes enough for that (`fill_buf` hands out one block's data,
and `virtual_position()` then gives that block's compressed offset).

## Verdict

Gap. The GZI layout is defined by htslib (bgzip(1), "GZI FORMAT"); there is no SAM/BGZF spec section for it.

## Who writes such data

`bgzip -i`/`-r`, `samtools faidx` and `bcftools` on every bgzipped FASTA; tools that serve random access to
`.fa.gz` references (htsget servers, aligners loading bgzipped genomes) need the `.gzi`.

## Workaround in the port

[`samtools-rs/src/faidx.rs`](https://github.com/gecube/samtools-rs/blob/main/src/faidx.rs) (`load_bytes`, `gzi_bytes`) collects the (compressed, uncompressed) start of each non-empty
block while decompressing with `bgzf::io::Reader` and writes the count and the pairs after the first; the
result is byte-identical to samtools' on the corpus. Marked `// findings/noodles-bgzf-no-gzi-builder.md`.

## Upstream

No issue asks for a builder (`search/issues?q=repo:zaeleus/noodles+is:issue+gzi`, `gzi+index+build`,
`bgzip+index`); #103 (closed) added reading `.gzi` files.

## Checked by the lead (12 Dec 2026)

Public API of noodles-bgzf 0.54 `gzi`: `fs::read`, `fs::write`, `io::Reader::read_index`, `io::Writer::write_index`, async variants, `Index::query`, `From<Vec<(u64, u64)>>`, and `bgzf::fs::read_associated_index`; nothing builds an index from a BGZF stream. No commits to noodles-bgzf/src/gzi on master since 3 Dec.
