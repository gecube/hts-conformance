#!/bin/zsh
# Builds the reference ("oracle") C tools every port is compared against: htslib, samtools and bcftools 1.25 with
# libdeflate 1.27 linked in, and minibwa at r429 (master 18bd00a, no tag yet), the way GenACGT builds the tools it ships
# (its docs/TOOLS.md, scripts/bundle_binaries.sh). Tarballs are checked against the SHA-256 digests GitHub publishes for
# the release assets; minibwa's commit archive against the digest it had on 14 December 2026.
#
# Result: oracle/prefix/bin/{samtools,bcftools,...}. Sources and build trees stay in oracle/src (gitignored).
set -euo pipefail
setopt pipefail
here=${0:A:h}
src=$here/src
P=$here/prefix
mkdir -p "$src" "$P/include" "$P/lib" "$P/bin"
# macOS: the minimum macOS GenACGT targets; CI sets the runner's own version (a newer minimum would not run there).
[[ $OSTYPE == darwin* ]] && export MACOSX_DEPLOYMENT_TARGET=${MACOSX_DEPLOYMENT_TARGET:-26.0}
jobs=$(getconf _NPROCESSORS_ONLN)

fetch() {
  local url=$1 sha=$2 out=$src/${1:t}
  [[ -f $out ]] || curl -fsSL -o "$out.part" "$url" && { [[ -f $out ]] || mv "$out.part" "$out"; }
  echo "$sha  $out" | shasum -a 256 -c - >/dev/null || { echo "checksum mismatch: $out"; rm -f "$out"; exit 1; }
}
fetch https://github.com/ebiggers/libdeflate/releases/download/v1.27/libdeflate-1.27.tar.gz fd87458fadf2cbac51d66762c81f41ed7c7a2bb42047f3c4e6cb74675bae9c72
fetch https://github.com/samtools/htslib/releases/download/1.25/htslib-1.25.tar.bz2 158c271e4e2986bb2dd11283b640edc10c56695b293df77a109ce99480303730
fetch https://github.com/samtools/samtools/releases/download/1.25/samtools-1.25.tar.bz2 8bbd2b3cb447953149a74ab0b00e3ec4e88a789a27b8373a31fa6b5b2dee02b1
fetch https://github.com/samtools/bcftools/releases/download/1.25/bcftools-1.25.tar.bz2 f96e583d2315998645bb56756f1c8f230c489512db2655b0f623198ebc8a2d99
mb=18bd00aaa868529c9dc5357a59d767d17d5da44a
fetch https://github.com/lh3/minibwa/archive/$mb.tar.gz 1862f72c910bf6a5ac8b2940fde9d58832adaa16f0f8cadfaacdce9c580672f3

cd "$src"
# libdeflate as a static library from its lib/ sources (no cmake), as GenACGT does. Both cpu_features.c files are
# compiled; each is empty on the other architecture.
if [[ ! -f $P/lib/libdeflate.a ]]; then
  rm -rf libdeflate-1.27 obj && tar xzf libdeflate-1.27.tar.gz && mkdir -p obj
  for f in libdeflate-1.27/lib/*.c libdeflate-1.27/lib/arm/cpu_features.c libdeflate-1.27/lib/x86/cpu_features.c; do
    cc -O2 -fPIC -fvisibility=hidden -Ilibdeflate-1.27 -c $f -o obj/${f:h:t}-${f:t:r}.o
  done
  ar rcs "$P/lib/libdeflate.a" obj/*.o && cp libdeflate-1.27/libdeflate.h "$P/include/"
fi
D=(CPPFLAGS=-I$P/include LDFLAGS=-L$P/lib)
# lzma.h is not in the macOS SDK (only the dylib is): CRAM's rarely used lzma codec is left out of the oracle (on Linux too,
# so both oracles are built alike).
if [[ ! -x $P/bin/htsfile ]]; then
  rm -rf htslib-1.25 && tar xjf htslib-1.25.tar.bz2
  (cd htslib-1.25 && ./configure --prefix="$P" --disable-libcurl --disable-lzma --with-libdeflate $D >configure.log 2>&1 \
     && grep -q -- '-ldeflate' config.mk && make -j$jobs >make.log 2>&1 && make install >install.log 2>&1)
fi
if [[ ! -x $P/bin/samtools ]]; then
  rm -rf samtools-1.25 && tar xjf samtools-1.25.tar.bz2
  (cd samtools-1.25 && ./configure --prefix="$P" --with-htslib="$src/htslib-1.25" --without-curses $D >configure.log 2>&1 \
     && make -j$jobs >make.log 2>&1 && make install >install.log 2>&1)
fi
if [[ ! -x $P/bin/bcftools ]]; then
  rm -rf bcftools-1.25 && tar xjf bcftools-1.25.tar.bz2
  (cd bcftools-1.25 && ./configure --prefix="$P" --with-htslib="$src/htslib-1.25" $D >configure.log 2>&1 \
     && make -j$jobs >make.log 2>&1 && make install >install.log 2>&1)
fi
# minibwa as GenACGT builds it: make with omp=0, the GPL'd bwtgen in (for `index -l`), its own mimalloc.
if [[ ! -x $P/bin/minibwa ]]; then
  rm -rf minibwa-$mb && tar xzf $mb.tar.gz
  (cd minibwa-$mb && make -j$jobs omp=0 >make.log 2>&1 && cp minibwa "$P/bin/")
fi
"$P/bin/samtools" --version | head -12
"$P/bin/bcftools" --version | head -3
echo "minibwa $("$P/bin/minibwa" map --version)"
