Title: bam/fs/index: A coordinate-sorted BAM without @HD SO:coordinate cannot be indexed

Part of #528 (porting samtools to Rust on top of noodles; reference: samtools/htslib 1.25).

`bam::fs::index` refuses a BAM whose header does not say `SO:coordinate` ("invalid sort order: expected Some(\"coordinate\"), got None"), even when its records are in coordinate order. SAMv1 asks for the order of the records, not for the header tag: §5 "BAM must be sorted by the reference ID and then the leftmost coordinate before indexing" ([SAMv1.tex#L1203-L1207](https://github.com/samtools/hts-specs/blob/510c107ba89aa13113818c9e4fa3071283cb7f7b/SAMv1.tex#L1203-L1207)). In §1.3, `unknown` is the default value of `SO` ([#L263](https://github.com/samtools/hts-specs/blob/510c107ba89aa13113818c9e4fa3071283cb7f7b/SAMv1.tex#L263)), and an `@HD` line with `SO` is in "Recommended Practice", which "are not required in general" ([#L711-L721](https://github.com/samtools/hts-specs/blob/510c107ba89aa13113818c9e4fa3071283cb7f7b/SAMv1.tex#L711-L721)). samtools indexes all four files below.

```
$ for hd in '' '@HD\tVN:1.6\n' '@HD\tVN:1.6\tSO:unknown\n' '@HD\tVN:1.6\tSO:coordinate\n'; do
    printf "$hd"'@SQ\tSN:a\tLN:1000\nr1\t0\ta\t10\t60\t4M\t*\t0\t0\tACGT\tIIII\nr2\t0\ta\t20\t60\t4M\t*\t0\t0\tACGT\tIIII\n' |
      samtools view -b --no-PG -o so.bam - && samtools index so.bam && cargo run --release -q -- so.bam
  done
error: invalid sort order: expected Some("coordinate"), got None
error: invalid sort order: expected Some("coordinate"), got None
error: invalid sort order: expected Some("coordinate"), got Some("unknown")
indexed
```

```toml
[dependencies]
noodles-bam = "=0.100.0"
```

```rust
use std::{env, io};

use noodles_bam as bam;

fn main() -> io::Result<()> {
    let src = env::args().nth(1).expect("missing src");
    match bam::fs::index(&src) {
        Ok(_) => println!("indexed"),
        Err(e) => println!("error: {e}"),
    }
    Ok(())
}
```

Checking the order of the records as they are indexed, as htslib does, would accept these files and still refuse unsorted ones. If the header check is deliberate, a note in the documentation of `bam::fs::index` would help. Same on master (ad0c2e85).
