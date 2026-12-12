Title: fastq/io/reader: A record whose quality line is shorter than its sequence is read without an error

Part of #528.

**Summary:** `fastq::io::Reader` reads one quality line and does not compare its length with the sequence. A record like

```
@bad
ACGTACGT
+
IIII
```

comes back as `Ok` with 8 bases and 4 quality scores, and a FASTQ file cut inside its last quality line reads to the end without an error, so a truncated download looks complete.

```toml
[dependencies]
noodles = { version = "=0.121.0", features = ["fastq"] }
```

```rust
use std::io::Cursor;
use noodles::fastq;

fn main() {
    let data = b"@bad\nACGTACGT\n+\nIIII\n";
    let mut reader = fastq::io::Reader::new(Cursor::new(&data[..]));
    for result in reader.records() {
        let record = result.unwrap();
        println!("{} {}", record.sequence().len(), record.quality_scores().len());
    }
}
```

```
8 4
```

The same with a file cut inside its last quality line (`@r1\nACGTACGT\n+\nIIIIIIII\n@r2\nACGTACGT\n+\nIII`, no newline at the end) prints `8 8` and `8 3`.

htslib's `fastq_parse1` reads quality lines until they add up to the sequence length and fails otherwise (`samtools import` exits 1, "truncated file"). The FASTQ format paper (Cock et al. 2010, NAR 38:1767, [PMC2847217](https://pmc.ncbi.nlm.nih.gov/articles/PMC2847217/)) gives the quality string the same length as the sequence.

A possible fix: after reading the quality line, return `InvalidData` when its length differs from the sequence's (or, if wrapped records get supported as in #535, read quality lines until the lengths match and fail at EOF).
