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
