Title: bgzf/gzi: No way to build an index from a BGZF stream

Part of #UMBRELLA (porting samtools to Rust on top of noodles; reference: samtools/htslib 1.25).

noodles-bgzf can read, write and query a `gzi::Index` (`gzi::fs::read`/`write`, `Index::query`, `From<Vec<(u64, u64)>>`), but nothing builds one from a BGZF file, as `bgzip -r` and `samtools faidx` on a `.fa.gz` do (htslib `bgzf_index_build_init` / `bgzf_index_dump`), and noodles-fasta's indexer writes only the `.fai`. A port of `samtools faidx` for bgzipped FASTA has to walk the blocks itself; `bgzf::io::Reader` exposes enough for that (one block per `fill_buf`, then `virtual_position()`), and the result matches the `.gzi` that `samtools faidx` writes, byte for byte, on our test files.

The GZI layout is htslib's (bgzip(1), "GZI FORMAT"); there is no hts-specs section for it, so this may be out of scope. Is a builder something you would want in noodles-bgzf? Checked on 0.54.0 and master (ad0c2e85).
