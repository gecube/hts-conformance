Title: all: findings from porting samtools to Go on top of bíogo/hts

Hi bíogo developers,

My name is Georg. I'm a user of this kind of software somewhat indirectly: I research my family tree and use DNA tests for it, so I need to process the files they come as. samtools and htslib are the de facto standard for that, and they are inside tools like [WGS Extract](https://wgsextract.github.io) and [GenACGT](https://github.com/Okungurov/GenACGT).

I wanted to see how hard it would be to port samtools to Go on top of bíogo/hts, and to Rust on top of noodles, and what would come up along the way. I expected an experiment like this to turn up some problems, and it did. It is only an experiment and I'm not claiming anything with it. Most of the work (the ports, a harness that compares their output with samtools 1.25 command by command, and the analysis) was done by Claude Opus 5.5 on my Mac; I directed it and checked the results myself. I'm filing these mainly to record what was found. I'm not asking for fixes; where we have a possible one, it is in the issue.

Each finding is its own issue with a minimal reproducer, run against bíogo/hts v1.4.5 (master, fca131c) with samtools/htslib 1.25 as the reference:

ISSUE_LIST

Already known here, so not filed again: `fai.NewIndex` fails on FASTA lines of 64 KiB or more (#169, closed), and BGZF decompression speed (#124). For the record on the second: `bgzf.NewReader(f, 1)` decompresses our 1M-read test BAM (282 MB of BAM data) in about 1.7 s, and htslib's `bgzip -dc` with libdeflate on one thread in about 0.5 s; in our Go port it was the bottleneck.

Differences from htslib that we did not file, because the SAM spec allows them: `bam.WriteIndex` writes bins in another order and does not merge adjacent chunks (queries are the same); float aux values are printed with the shortest round-trip digits rather than `%g`; at the end of a block the virtual offset is `(block, length)` where htslib gives `(next block, 0)`; `bgzf.Reader` checks ISIZE, which htslib does not; `fai.NewIndex` keeps a record with no sequence lines as length 0, where htslib leaves it out.

Environment: macOS 27.0.1 on a Mac16,7 (Apple M4 Pro, 14 cores, 24 GB), go1.27.5 darwin/arm64.
