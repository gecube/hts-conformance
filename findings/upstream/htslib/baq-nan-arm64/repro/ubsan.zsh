#!/bin/zsh
# The same repro built with UBSan's float-cast-overflow check (unmodified probaln.c only). $1: htslib 1.25 source.
set -eu
H=$1; here=${0:A:h}; out=$here/ubsan-$(uname -s)-$(uname -m); mkdir -p $out
cat > $out/main.c <<'C'
#include <stdio.h>
#include <stdint.h>
#include "htslib/hts.h"
#include "case.h"
#define N(a) ((int)(sizeof(a) / sizeof((a)[0])))
int main(void) {
    probaln_par_t conf = { 0.001f, 0.1f, 7 };
    int state[N(query)]; uint8_t q[N(query)];
    printf("probaln_glocal() = %d\n", probaln_glocal(ref, N(ref), query, N(query), qual, &conf, state, q));
    return 0;
}
C
cc -g -O2 -fsanitize=float-cast-overflow -fno-sanitize-recover=all -I$here -I$H $out/main.c $H/probaln.c -lm -o $out/repro
$out/repro
