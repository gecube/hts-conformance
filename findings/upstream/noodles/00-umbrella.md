Title: Findings from porting samtools to Rust on top of noodles

Hi,

My name is Georg. I'm a user of this kind of software somewhat indirectly: I research my family tree and use DNA tests for it, so I need to process the files they come as. samtools and htslib are the de facto standard for that, and they are inside tools like [WGS Extract](https://wgsextract.github.io) and [GenACGT](https://github.com/Okungurov/GenACGT).

I wanted to see how hard it would be to port samtools to Rust on top of noodles, and to Go on top of bíogo/hts, and what would come up along the way. It is only an experiment and I'm not claiming anything with it. Most of the work (the ports, a harness that compares their output with samtools 1.25 command by command, and the analysis) was done by Claude Opus 5.5 on my Mac; I directed it and checked the results myself. I'm filing these mainly to record what was found. I'm not asking for fixes, and I know noodles follows the specifications rather than htslib, so each issue says what the spec says.

Each finding is its own issue with a minimal reproducer, run against the current releases and against master (ad0c2e85):

ISSUE_LIST

Already reported here by others, so not filed again: #516 and #474 (CRAM decoding differences from htslib) and #464 (a file cut inside a BGZF block header reads as a clean end of file).

Environment: macOS 27.0.1 on a Mac16,7 (Apple M4 Pro, 14 cores, 24 GB), rustc 1.100.1.

One more thought to close with. I believe that with the tools we have now, people and projects working together can make software better: find new, sometimes unusual ways to use it, and fix problems that have only now become practical to find. That matters more than it used to, because behaviour nobody documented or tested is also what attackers look for. None of the issues above is a security report, but a panic or a silently wrong result on unusual input is better found by us than by someone else.
