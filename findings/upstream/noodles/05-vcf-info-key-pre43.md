Title: vcf/io/writer: INFO keys allowed before VCF 4.3 cannot be written

Part of #UMBRELLA (porting samtools to Rust on top of noodles; reference: samtools/htslib 1.25).

The writer checks INFO keys against the VCF 4.3 rule `^([A-Za-z_][0-9A-Za-z_.]*|1000G)$` ([VCFv4.3.tex#L368](https://github.com/samtools/hts-specs/blob/510c107ba89aa13113818c9e4fa3071283cb7f7b/VCFv4.3.tex#L368), [key.rs#L44-L45](https://github.com/zaeleus/noodles/blob/ad0c2e854fe3681b08904998ff227d19f57ab82e/noodles-vcf/src/io/writer/record/info/field/key.rs#L44-L45)) for every file version. VCF 4.2 and earlier have no such rule, and ANNOVAR writes keys such as `1000g2012apr_all` and `LJB2_GERP++` (bcftools' test data has its output, `test/view.filter.annovar.vcf`, VCFv4.0). noodles reads such a file without error but cannot write a record back.

```toml
[dependencies]
noodles-vcf = "=0.98.0"
```

```rust
use std::io;

use noodles_vcf::{self as vcf, variant::io::Write};

const SRC: &[u8] = b"##fileformat=VCFv4.0
##INFO=<ID=1000g2012apr_all,Number=1,Type=Float,Description=\"1000 Genomes AF\">
##INFO=<ID=LJB2_GERP++,Number=1,Type=Float,Description=\"GERP++ score\">
#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO
1\t10\t.\tG\tT\t.\t.\t1000g2012apr_all=0.05;LJB2_GERP++=3.66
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
Error: Custom { kind: InvalidInput, error: InvalidInfo(InvalidField(InvalidKey(Invalid("1000g2012apr_all")))) }
1	10	.	G	T	.	.	
```

bcftools writes the line. The writer has written the first seven columns when the error comes, so the output ends in a partial line. Same on master (ad0c2e85).
