Title: bam: Index.Add panics or leaves linear index tiles unset when a record crosses a 16 kb tile

### What are you trying to do?

Hi bíogo developers,

My name is Georg. I'm a user of this kind of software somewhat indirectly: I research my family tree and use DNA tests for it, so I need to process the files they come as. samtools and htslib are the de facto standard for that, and they are inside tools like [WGS Extract](https://wgsextract.github.io) and [GenACGT](https://github.com/Okungurov/GenACGT).

I wanted to see how hard it would be to port samtools to Go on top of bíogo/hts, and to Rust on top of noodles, and what would come up along the way. It is only an experiment and I'm not claiming anything with it. Most of the work (the ports, a harness that compares their output with samtools 1.25 command by command, and the analysis below) was done by Claude Opus 5.5 on my Mac; I directed it and checked the results myself. I'm filing this mainly to record what was found. I'm not asking for a fix; a possible one is at the end.

Here: building a BAI with `bam.Index.Add`, the way the package documents it, for coordinate-sorted BAM files.

**Summary:** the linear-index part of `internal.(*Index).Add` mishandles records that cross a 16 kb tile boundary. If the record starts in a tile already in the index and ends in the next one, `Add` panics ("index: unexpected alignment length"). If the record is the first to reach new tiles, the last tile it overlaps is left unset; the next record fills it with a later offset, and region queries through the index then miss the first record. That includes samtools reading a `.bai` written by `bam.WriteIndex`.

### What did you do?

A self-contained program (the BAM is built in memory):

```go
// bam.Index.Add and records that cross a 16 kb linear-index tile.
package main

import (
	"bytes"
	"fmt"
	"io"

	"github.com/biogo/hts/bam"
	"github.com/biogo/hts/sam"
)

// bamOf writes the records as a BAM in memory.
func bamOf(h *sam.Header, recs ...*sam.Record) []byte {
	var buf bytes.Buffer
	w, err := bam.NewWriter(&buf, h, 1)
	if err != nil {
		panic(err)
	}
	for _, r := range recs {
		if err := w.Write(r); err != nil {
			panic(err)
		}
	}
	w.Close()
	return buf.Bytes()
}

func record(name string, ref *sam.Reference, pos int, cigar sam.Cigar) *sam.Record {
	_, n := cigar.Lengths()
	r, err := sam.NewRecord(name, ref, nil, pos, -1, 0, 60, cigar, bytes.Repeat([]byte("A"), n), nil, nil)
	if err != nil {
		panic(err)
	}
	return r
}

// index builds a bam.Index the way the package documents it.
func index(data []byte) *bam.Index {
	br, err := bam.NewReader(bytes.NewReader(data), 1)
	if err != nil {
		panic(err)
	}
	var idx bam.Index
	for {
		r, err := br.Read()
		if err == io.EOF {
			return &idx
		}
		if err != nil {
			panic(err)
		}
		if err := idx.Add(r, br.LastChunk()); err != nil {
			panic(err)
		}
	}
}

// query returns the names of the records overlapping [beg, end) found through the index.
func query(data []byte, idx *bam.Index, ref *sam.Reference, beg, end int) []string {
	br, err := bam.NewReader(bytes.NewReader(data), 1)
	if err != nil {
		panic(err)
	}
	chunks, err := idx.Chunks(ref, beg, end)
	if err != nil {
		panic(err)
	}
	it, err := bam.NewIterator(br, chunks)
	if err != nil {
		panic(err)
	}
	var names []string
	for it.Next() {
		if r := it.Record(); r.Start() < end && r.End() > beg {
			names = append(names, r.Name)
		}
	}
	return names
}

func main() {
	ref, err := sam.NewReference("chr1", "", "", 1000000, nil, nil)
	if err != nil {
		panic(err)
	}
	h, err := sam.NewHeader(nil, []*sam.Reference{ref})
	if err != nil {
		panic(err)
	}
	h.SortOrder = sam.Coordinate
	m := func(n int) sam.CigarOp { return sam.NewCigarOp(sam.CigarMatch, n) }
	skip := func(n int) sam.CigarOp { return sam.NewCigarOp(sam.CigarSkipped, n) }

	// 1. A record that starts in an indexed tile and ends in the next one.
	//    r2 covers [16379, 16389); tile 1 starts at 16384.
	one := bamOf(h, record("r1", ref, 99, sam.Cigar{m(10)}), record("r2", ref, 16379, sam.Cigar{m(10)}))
	func() {
		defer func() { fmt.Println("case 1, recovered:", recover()) }()
		index(one)
		fmt.Println("case 1: indexed")
	}()

	// 2. A record that is the first to reach tiles 3 to 5, then a record in tile 5.
	//    A covers [49252, 82152); B starts at 82120.
	two := bamOf(h,
		record("A", ref, 49252, sam.Cigar{m(100), skip(32700), m(100)}),
		record("B", ref, 82120, sam.Cigar{m(50)}))
	fmt.Println("case 2, records overlapping [82059, 82100) through the index:", query(two, index(two), ref, 82059, 82100), "(want [A])")
}
```

### What did you expect to happen?

```
case 1: indexed
case 1, recovered: <nil>
case 2, records overlapping [82059, 82100) through the index: [A] (want [A])
```

samtools indexes both files and `samtools view in.bam chr1:82060-82100` returns A.

### What actually happened?

```
case 1, recovered: index: unexpected alignment length
case 2, records overlapping [82059, 82100) through the index: [] (want [A])
```

Case 1 is what happens on ordinary dense data: the first record to reach a new tile usually starts in the previous one. On our synthetic test BAMs (10k and 1M reads) and on htslib's test file `test/embed_MD.bam`, `Add` panics. Case 2 needs a record that is the first to reach a tile it does not start in and spans past it, which long reads and spliced RNA-seq reads (`N` in the CIGAR) often are. When that `.bai` is written with `bam.WriteIndex` and given to samtools (`samtools view -X in.bam biogo.bai chr1:82060-82100`), samtools does not return A either.

Why, as far as we can tell ([internal/index.go#L129-L147](https://github.com/biogo/hts/blob/fca131c8aa8cf0f3dcc3fc86ece7543373a5d7b9/internal/index.go#L129-L147)): when `eiv == len(ref.Intervals)` and the record started in an earlier tile, the panic fires where appending the offset would be right. When `eiv > len(ref.Intervals)`, `make([]bgzf.Offset, eiv)` only covers tiles up to `eiv-1`, so the tile the record ends in is never set by it. htslib's `insert_to_l` sets every tile from `beg>>14` to `(end-1)>>14`, inclusive, that has no offset yet.

A possible fix, following htslib:

```diff
--- a/internal/index.go
+++ b/internal/index.go
@@ -126,24 +126,25 @@ found:
 		return errors.New("index: attempt to add record out of position sort order")
 	}
 	i.LastRecord = r.Start()
-	eiv := r.End() / TileWidth
-	if eiv == len(ref.Intervals) {
-		if eiv > biv {
-			panic("index: unexpected alignment length")
+	// The last tile the record overlaps: End is exclusive. A record with no
+	// reference length (End == Start) covers the tile it starts in.
+	eiv := (r.End() - 1) / TileWidth
+	if eiv < biv {
+		eiv = biv
+	}
+	// Every tile the record overlaps that has no offset yet gets the record's
+	// offset, as in htslib's insert_to_l. Records arrive in start order, so
+	// tiles below len(ref.Intervals) were handled by earlier records.
+	if eiv >= len(ref.Intervals) {
+		intvs := make([]bgzf.Offset, eiv+1)
+		copy(intvs, ref.Intervals)
+		from := len(ref.Intervals)
+		if from < biv {
+			from = biv
 		}
-		ref.Intervals = append(ref.Intervals, c.Begin)
-	} else if eiv > len(ref.Intervals) {
-		intvs := make([]bgzf.Offset, eiv)
-		if len(ref.Intervals) > biv {
-			biv = len(ref.Intervals)
+		for iv := from; iv <= eiv; iv++ {
+			intvs[iv] = c.Begin
 		}
-		for iv, offset := range intvs[biv:eiv] {
-			if !isZero(offset) {
-				panic("index: unexpected non-zero offset")
-			}
-			intvs[iv+biv] = c.Begin
-		}
-		copy(intvs, ref.Intervals)
 		ref.Intervals = intvs
 	}
```

With it, the program prints the expected output, `Add` no longer panics on our test BAMs, and region queries through the index return the same reads as samtools on 95 of 95 regions of them (leaving out the placed unmapped pairs mentioned below). `go test ./...` passes for `bam`, `csi`, `tabix`, `sam` and the rest; `bgzf` fails `TestEOF` and `ExampleReader_ReadByte` with and without the change (Go 1.27.5), so that looks unrelated. What it would change: the linear index gets an entry for every tile a record overlaps, so indexes from the same input can differ from those written before; a record ending exactly at a tile boundary no longer claims the next tile (`(End-1)/TileWidth`, as htslib). We did not compare whole `.bai` files with htslib's, only query results.

Unrelated to tiles, while checking this we also saw that `sam.Record.Bin()` returns 4680 for any record with both the unmapped and mate-unmapped flags, even when it has a position; htslib stores `reg2bin(pos, pos+1)` for those, so such placed records are not found by region queries through a bíogo index. That is rarer in real data and could be its own issue.

### What version of Go and bíogo/hts are you using?

```
go version go1.27.5 darwin/arm64
github.com/biogo/hts v1.4.5
```

macOS 27.0.1 on a Mac16,7 (Apple M4 Pro, 14 cores, 24 GB).

### Does this issue reproduce with the current master?

Yes: master is fca131c (v1.4.5).
