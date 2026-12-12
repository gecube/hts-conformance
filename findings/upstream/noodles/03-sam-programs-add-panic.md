Title: sam/header/programs: Programs::add panics when a PP points to a missing program

Part of #UMBRELLA (porting samtools to Rust on top of noodles; reference: samtools/htslib 1.25).

`Programs::add` panics with "no entry found for key" when an existing @PG has a PP that names no @PG. The header parses without error, so the panic comes later, from the first tool that adds its own @PG. SAMv1 §1.3 ([SAMv1.tex#L345](https://github.com/samtools/hts-specs/blob/510c107ba89aa13113818c9e4fa3071283cb7f7b/SAMv1.tex#L345)) says PP "Must match another @PG header's ID tag", so the header is invalid, but `add` returns `io::Result`, and an error there would let a caller decide. samtools warns ("PG line with ID:samtools has a PP link to missing program 'gone'") and adds its line.

```toml
[dependencies]
noodles-sam = "=0.95.0"
```

```rust
use std::io;

use noodles_sam::{
    self as sam,
    header::record::value::{map::program::tag, map::Program, Map},
};

fn main() -> io::Result<()> {
    let src = "@HD\tVN:1.6\n@PG\tID:samtools\tPN:samtools\tPP:gone\n";
    let mut header: sam::Header = src
        .parse()
        .map_err(|e| io::Error::new(io::ErrorKind::InvalidData, e))?;
    println!("parsed");

    let mut map = Map::<Program>::default();
    map.other_fields_mut().insert(tag::NAME, "samtools".into());
    header.programs_mut().add("samtools", map)?;
    println!("added");

    Ok(())
}
```

```
$ cargo run --release
parsed
thread 'main' panicked at noodles-sam-0.95.0/src/header/programs.rs:198:26:
no entry found for key
```

The panic is in `has_cycle`, which indexes the map with the PP value ([programs.rs#L198](https://github.com/zaeleus/noodles/blob/ad0c2e854fe3681b08904998ff227d19f57ab82e/noodles-sam/src/header/programs.rs#L198)), called from `leaves` ([#L172](https://github.com/zaeleus/noodles/blob/ad0c2e854fe3681b08904998ff227d19f57ab82e/noodles-sam/src/header/programs.rs#L172)). Same on master (ad0c2e85).
