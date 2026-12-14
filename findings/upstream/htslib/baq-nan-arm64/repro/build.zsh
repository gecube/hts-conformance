#!/bin/zsh
# Builds and runs the repro with the local C compiler. $1: htslib 1.25 source directory (pristine).
set -eu
H=$1; here=${0:A:h}; out=${2:-$here/out-$(uname -s)-$(uname -m)}
mkdir -p $out
python3 -I $here/mkcopy.py $H/probaln.c $out/probaln_pr1.c
CF=(-Wall -g -O2 -fvisibility=hidden)   # htslib's own CFLAGS
cc $CF -I$here -I$H -c $H/probaln.c -o $out/probaln.o
cc $CF -I$here -I$H -c $out/probaln_pr1.c -o $out/probaln_pr1.o
cc $CF -I$here -I$H $here/main.c $out/probaln.o $out/probaln_pr1.o -lm -o $out/repro
print "$(uname -s) $(uname -m), $(cc --version | head -1)"
$out/repro
