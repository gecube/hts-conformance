# samtools: `flagstat -@ N` hangs on a BAM cut inside its first BGZF block

- Tool: samtools 1.25 with htslib 1.25 (the oracle, built from the release tarballs, macOS 27.0.1 arm64). Not yet
  checked against samtools/htslib develop.
- Verdict: **bug** (a hang where the same tool without `-@`, and `view -c -@ 2`, exit 1).
- Found by: the Go port agent's damaged-file tests; reproduced by the lead.
- Upstream: filed as https://github.com/samtools/htslib/issues/2234 (12 Dec 2026, from gecube; text in upstream/htslib-mt-header-hang.md). Before that nothing found (`search/issues?q=repo:samtools/samtools+flagstat+hang`, `+deadlock`,
  `+threads+truncated`; htslib `truncated+header+hang+threads`).

## Minimal input

`data/samtools-flagstat-trunc-header.bam`: the first 200 bytes of `corpus/data/synth/small.bam`, whose first BGZF block
(the BAM header) is 307 bytes long.

## What happens

```
$ samtools flagstat data/samtools-flagstat-trunc-header.bam;            echo $?   # 1
$ samtools view -c -@ 2 data/samtools-flagstat-trunc-header.bam;       echo $?   # 1
$ samtools flagstat -@ 1 data/samtools-flagstat-trunc-header.bam                 # never returns
$ samtools flagstat -@ 4 data/samtools-flagstat-trunc-header.bam                 # never returns
```

Cutting the same file at 40, 200 or 306 bytes hangs `flagstat -@ 1` and `-@ 4`; at 10 or 18 bytes (inside the BGZF
block header) and at 310 bytes or more it exits 1; at exactly 307 (the header block whole, no EOF block) every
command exits 0 with a warning.

## How real data gets there

A BAM whose writer stopped inside the header block: a full disk or a killed process while the header is written, or a
copy or download cut off in its first kilobytes (the header block holds every @SQ line, up to 64 KiB, so on a
reference with thousands of contigs the window is not tiny). GenACGT runs `samtools flagstat -@ <threads>` on files it
has just written (Sources/GenACGTKit), so such a file stalls that step with no timeout.

## In the ports

Both ports exit 1 here, like `flagstat` without `-@`. The contract has no case with a damaged header block and `-@`
(the harness would wait for its 300 s timeout and count the oracle's timeout).
