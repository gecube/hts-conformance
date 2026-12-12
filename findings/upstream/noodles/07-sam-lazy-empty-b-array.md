Title: sam/record/data: The lazy record cannot read an empty B array that another field follows

Part of #528 (porting samtools to Rust on top of noodles; reference: samtools/htslib 1.25).

The lazy `sam::Record` returns "invalid delimiter" for a B array with no values (`ML:B:C`) when another field comes after it. `RecordBuf` reads the same line, and so does samtools; an empty array as the last field reads fine. SAMv1 §1.5 allows an empty array: the B regex is `[cCsSiIf](,...)*` ([SAMv1.tex#L681](https://github.com/samtools/hts-specs/blob/510c107ba89aa13113818c9e4fa3071283cb7f7b/SAMv1.tex#L681)). samtools' own test data has this exact case: `test/fixmate/mod_ML_only.sam` line 6, `ML:B:C` followed by `co:Z:secondary-H` (base-modification tags with no calls).

```toml
[dependencies]
noodles-sam = "=0.95.0"
```

```rust
use std::io;

use noodles_sam::{self as sam, alignment::record::data::field::Value};

const SRC: &[u8] = b"@HD\tVN:1.6
r1\t4\t*\t0\t0\t*\t*\t0\t0\tACGT\tIIII\tML:B:C\tMN:i:4
r2\t4\t*\t0\t0\t*\t*\t0\t0\tACGT\tIIII\tMN:i:4\tML:B:C
";

fn main() -> io::Result<()> {
    let mut reader = sam::io::Reader::new(SRC);
    let header = reader.read_header()?;

    for result in reader.records() {
        let record = result?;
        let name = record.name().map(|n| n.to_string()).unwrap_or_default();
        for field in record.data().iter().take(5) /* 0.95.0 repeats the error forever without take */ {
            match field {
                Ok((tag, value)) => {
                    let v = match value {
                        Value::Array(_) => "array".to_string(),
                        other => format!("{other:?}"),
                    };
                    println!("lazy {name}: {:?} = {v}", tag);
                }
                Err(e) => println!("lazy {name}: error: {e}"),
            }
        }
        let _ = &header;
    }

    let mut reader = sam::io::Reader::new(SRC);
    let header = reader.read_header()?;
    for result in reader.record_bufs(&header) {
        let record = result?;
        println!("record_buf: {} fields", record.data().len());
    }

    Ok(())
}
```

```
$ cargo run --release
lazy r1: error: invalid delimiter
lazy r1: error: invalid delimiter
lazy r1: error: invalid delimiter
lazy r1: error: invalid delimiter
lazy r1: error: unexpected end of file
lazy r2: Tag("MN") = Int32(4)
lazy r2: Tag("ML") = array
record_buf: 2 fields
record_buf: 2 fields
```

On 0.95.0 the iterator then returns errors forever (hence the `take(5)`); f9560944 on master stops it after the first error, which is still there: on master (ad0c2e85) r1 gives one `invalid delimiter` and no fields. `samtools view` prints both records with their tags.
