Title: fastq/io/reader: Wrapped (multi-line) records are rejected with "invalid description prefix"

Part of #528 (porting samtools to Rust on top of noodles; reference: samtools/htslib 1.25).

A FASTQ record whose sequence and quality are wrapped over several lines fails with "invalid description prefix". The crate documentation describes records of four lines, so this may be intended. If so, could it be stated as a limitation in the docs, and could the error say that wrapped records are not supported? The message now points at the description line, which is not where the problem is.

For reference: the paper that describes the format, Cock et al. 2010, "The Sanger FASTQ file format for sequences with quality scores, and the Solexa/Illumina FASTQ variants" ([NAR 38:1767](https://pmc.ncbi.nlm.nih.gov/articles/PMC2847217/)), says the sequence "as in the FASTA format can be line wrapped" and the quality "again can be wrapped", while noting that most tools write records without wrapping. htslib reads such records: `samtools fqidx` indexes them and `samtools view` prints them.

```
$ printf '@r1\nACGTACGT\nACGT\n+\nIIIIIIII\nIIII\n@r2\nACGT\n+\nIIII\n' > wrapped.fq
$ samtools view wrapped.fq | cut -f1,10
r1	ACGTACGTACGT
r2	ACGT
```

```toml
[dependencies]
noodles-fastq = "=0.24.0"
```

```rust
use std::io;

use noodles_fastq as fastq;

const SRC: &[u8] = b"@r1
ACGTACGT
ACGT
+
IIIIIIII
IIII
@r2
ACGT
+
IIII
";

fn main() -> io::Result<()> {
    let mut reader = fastq::io::Reader::new(SRC);

    for result in reader.records() {
        match result {
            Ok(record) => println!("{} {} bases", record.name(), record.sequence().len()),
            Err(e) => {
                println!("error: {e}");
                break;
            }
        }
    }

    Ok(())
}
```

```
$ cargo run --release
error: invalid description prefix
```

Checked on 0.24.0; master has no changes to noodles-fastq since.
