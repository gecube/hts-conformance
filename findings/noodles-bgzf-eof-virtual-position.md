# noodles-bgzf: after the read that meets EOF, `virtual_position()` is past the EOF block; `bgzf_tell` is not

- Crate: noodles-bgzf 0.54.0 (`bgzf::io::Reader::virtual_position`, same in `MultithreadedReader`).
- Found by: the Rust port's `samtools index` (the last chunk and pseudo-bin end of the BAI were off).

## Minimal input

`data/bgzf-eof-vpos.bam` (153 bytes): header block, one data block with one record (ends at byte 125), EOF block
(bytes 125..153).

| virtual offset | htslib `bgzf_tell` | noodles `virtual_position()` |
|---|---|---|
| after the header | 66<<16 | 66<<16 |
| after the record | 125<<16 | 125<<16 |
| after the next read returned EOF | 125<<16 | 153<<16 (end of file) |

The htslib value is visible in its index: `samtools index` ends the record's chunk and the pseudo-bin at
`0x7d0000` = 125<<16 (`hts_idx_finish(idx, bgzf_tell(fp))` is called after `sam_read1` returned -1).

## htslib vs noodles

When `bgzf_read_block` meets the EOF marker it updates only a local `block_address` and returns with
`block_length = 0`; `fp->block_address` keeps the start of the EOF block. noodles' reader steps over the empty
block (`position += size`) and then sets the block position to the end of the stream.

## Verdict

Difference without a spec rule: SAMv1 §4.1.1 defines virtual offsets of data, and after the last record both
values point at "no more data". It matters to code that takes the position after the read loop, as
`sam_index` does for the end of the last chunk: a port that copies htslib's call order writes
`file_size<<16` there instead of `eof_block<<16`. noodles' own indexer is not affected (it records each
record's end offset as it goes).

## Who writes such data

Every BGZF file with the EOF marker block (all of samtools', Picard's, noodles' output).

## Workaround in the port

[`samtools-rs/src/cmds.rs`](https://github.com/gecube/samtools-rs/blob/main/src/cmds.rs) (`build_index`) passes the offset taken after the last record to `IdxBuilder::finish`, not the
position after the EOF read. Marked `// findings/noodles-bgzf-eof-virtual-position.md`.

## Upstream

No issue found (`search/issues?q=repo:zaeleus/noodles+is:issue+virtual+position+EOF`). Related, closed: #435
(stale block data after the last frame).
