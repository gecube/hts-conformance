Title: cram/io/reader: A no_ref CRAM with a multi-reference slice cannot be read without a reference

Part of #UMBRELLA (porting samtools to Rust on top of noodles; reference: samtools/htslib 1.25).

A CRAM that samtools writes with `no_ref=1` stores its bases and needs no reference: samtools reads it with none available. When a slice holds reads of more than one reference sequence, noodles-cram 0.104.0 panics on it with an empty repository; on master the panic is gone (d38c3864, "Return error on missing reference sequence"), but the read still stops with "missing reference sequence" after two of the three records. A `no_ref=1` CRAM with a single reference reads fine.

```
$ printf '@SQ\tSN:a\tLN:20\n@SQ\tSN:b\tLN:20\nr1\t0\ta\t1\t0\t4M\t*\t0\t0\tACGT\tIIII\nr2\t0\tb\t1\t0\t4M\t*\t0\t0\tACGT\tIIII\nr3\t0\ta\t2\t0\t4M\t*\t0\t0\tCGTA\tIIII\n' > multi.sam
$ samtools view --no-PG -O cram,no_ref=1 -o multi.cram multi.sam
$ samtools view multi.cram | cut -f1
r1
r2
r3
```

```toml
[dependencies]
noodles-cram = "=0.104.0"
noodles-fasta = "=0.70.0"
```

```rust
use std::{env, io};

use noodles_cram as cram;
use noodles_fasta as fasta;

fn main() -> io::Result<()> {
    let src = env::args().nth(1).expect("missing src");

    let mut reader = cram::io::reader::Builder::default()
        .set_reference_sequence_repository(fasta::Repository::default())
        .build_from_path(src)?;
    let header = reader.read_header()?;

    for result in reader.records(&header) {
        let record = result?;
        println!("{:?}", record.name());
    }

    Ok(())
}
```

```
$ cargo run --release -- multi.cram
Some("r1")
Some("r2")
thread 'main' panicked at noodles-cram-0.104.0/src/io/reader/container/slice.rs:568:10:
invalid reference sequence name
```

On master the third record gives `Err(Custom { kind: NotFound, error: "missing reference sequence" })` ([slice.rs#L576](https://github.com/zaeleus/noodles/blob/ad0c2e854fe3681b08904998ff227d19f57ab82e/noodles-cram/src/io/reader/container/slice.rs#L576)). samtools puts reads of several references into one slice when they alternate, as in an unsorted CRAM.
