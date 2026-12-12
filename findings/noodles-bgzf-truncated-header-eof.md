# noodles-bgzf: a file cut inside a block header reads as a clean end of stream

- Crate: noodles-bgzf 0.54.0 (`bgzf::io::Reader`, `bgzf::io::MultithreadedReader`).
- Found by: the Rust port's `samtools view` (a drop-in must fail where samtools fails).

## Minimal input

`data/bgzf-truncated-header.bam` (135 bytes): a one-record BAM (153 bytes) cut 10 bytes into its 28-byte EOF
block, i.e. the stream ends inside an 18-byte BGZF block header.

```sh
samtools view bgzf-truncated-header.bam; echo $?
#  r1  0  c1  100  60  4M  *  0  0  ACGT  IIII
#  [E::bgzf_read_block] Failed to read BGZF header at offset 125
#  samtools view: error reading file "bgzf-truncated-header.bam"
#  1
# noodles: bgzf::io::Reader::new(File::open(..)).read_to_end(&mut buf)
#  Ok(90)   -- the 10 trailing bytes are dropped without an error
```

## htslib vs noodles

htslib's `bgzf_read_block` reads the 18-byte header with `hread`; fewer than 18 bytes (but more than 0) is
`BGZF_ERR_HEADER`, so `samtools view`, `flagstat`, `index` exit 1. noodles' `read_frame_into` reads the header
with `read_exact` and maps `UnexpectedEof` to `Ok(None)`, the same value as a clean end, whatever the number of
bytes it got. (A cut after the 18 header bytes is an error in both.)

## Verdict

Bug: truncated input is accepted as complete. SAMv1 §4.1 (BGZF) has no partial blocks; a stream ends at a block
boundary.

## Who writes such data

Interrupted transfers and writers killed mid-flush; the cut lands in a block header with probability about
18/size-of-block per truncation, so rarely, but silently.

## Workaround in the port

[`samtools-rs/src/hts.rs`](https://github.com/gecube/samtools-rs/blob/main/src/hts.rs): the compressed source counts the bytes it has handed to noodles (shared with the multithreaded
reader's thread); when noodles reports EOF but more bytes were consumed than the blocks it decoded
(`Reader::position()`), the port raises an error, as htslib does. Marked
`// findings/noodles-bgzf-truncated-header-eof.md`.

## Upstream

Already reported: zaeleus/noodles#464 (open), "bgzf: a file cut inside a block header reads as a clean end of
stream". Related: #463 (no way to check for the EOF marker block; the port reads the last 28 bytes itself for
`quickcheck`).
