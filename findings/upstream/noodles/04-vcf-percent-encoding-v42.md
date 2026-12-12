Title: vcf/io/writer: String values are percent-encoded in VCF 4.2 and earlier files

Part of #UMBRELLA (porting samtools to Rust on top of noodles; reference: samtools/htslib 1.25).

The writer percent-encodes `,` in INFO String values whatever the file's `##fileformat` is. Percent-encoding comes from VCF 4.3 §1.2 ([VCFv4.3.tex#L83](https://github.com/samtools/hts-specs/blob/510c107ba89aa13113818c9e4fa3071283cb7f7b/VCFv4.3.tex#L83)); VCF 4.2 has no percent-encoding, so a 4.2 reader such as htslib takes `%2C` literally and the value changes. For 4.3 and later the encoding is what the spec allows; this is only about earlier versions.

```toml
[dependencies]
noodles-vcf = "=0.98.0"
```

```rust
use std::io;

use noodles_vcf::{self as vcf, variant::io::Write};

const SRC: &[u8] = b"##fileformat=VCFv4.2
##INFO=<ID=EXP,Number=1,Type=String,Description=\"Expected consequence\">
#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO
1\t10\t.\tG\tT\t.\t.\tEXP=missense|A,synonymous|B
";

fn main() -> io::Result<()> {
    let mut reader = vcf::io::Reader::new(SRC);
    let header = reader.read_header()?;
    let mut writer = vcf::io::Writer::new(io::stdout().lock());

    for result in reader.record_bufs(&header) {
        writer.write_variant_record(&header, &result?)?;
    }

    Ok(())
}
```

```
$ cargo run --release | grep -v '^##'
1	10	.	G	T	.	.	EXP=missense|A%2Csynonymous|B
```

`bcftools view` writes `EXP=missense|A,synonymous|B`. noodles reads the value correctly as one string; only the writer changes it ([string.rs](https://github.com/zaeleus/noodles/blob/ad0c2e854fe3681b08904998ff227d19f57ab82e/noodles-vcf/src/io/writer/record/info/field/value/string.rs#L9)). Same on master (ad0c2e85).
