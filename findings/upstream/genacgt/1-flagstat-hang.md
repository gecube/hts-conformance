Title: "Count the BAM's reads" waits forever on a BAM cut inside its first BGZF block

Hi Oleg,

Georg here (I opened #1). While porting samtools to Rust and Go as an experiment, I also read GenACGT's pipeline engine, and a few things came up. Most of the work was done by Claude Opus 5.5 on my Mac; I directed it, checked the results, and reran every reproduction below myself. I'm filing this to record what was found; a possible fix is at the end.

**Summary:** the step "Count the BAM's reads" ([PipelineCRAM.swift#L221](https://github.com/Okungurov/GenACGT/blob/9d6567c9664c3372b80a806bf5eef31797fddd39/Sources/GenACGTKit/PipelineCRAM.swift#L221), used by Archive as CRAM and Check CRAM against BAM) runs `samtools flagstat -@ <threads> <bam>`. On a BAM that ends inside its first BGZF block, samtools 1.25 with any `-@` of 1 or more never exits, so the step and the run wait until the person cancels. This is an htslib bug, now reported as samtools/htslib#2234 with a patch; nothing in `PipelineRunner` times a tool out, so GenACGT inherits it. Without `-@` samtools exits 1 at once.

```
head -c 200 small.bam > cut.bam        # small.bam: any BAM whose first BGZF block is longer than 200 bytes
samtools flagstat cut.bam              # exits 1
samtools flagstat -@ 4 cut.bam         # never returns
```

Through GenACGT's own step (the test below builds it with `Pipelines.cramCheckSteps` and runs it with `PipelineRunner`, with a 20 s watchdog):

```
[1] step: Count the BAM's reads
[1] command: samtools flagstat -@ 4 …/cut.bam > bam.flagstat
[1] run 1: run() finished within 20.0 s: false; tools still running: … S    00:20 …/samtools flagstat -@ 4 …/cut.bam
[1] run 1: after cancel(): cancelled in 20.16 s
```

It hung in every run we made (7 through the engine, 20 with the bare command; `-@ 1`, `2`, `4` and `8` alike). A BAM gets like this when its writer stopped while writing the header (full disk, killed process) or a copy was cut off in its first kilobytes.

A possible workaround on GenACGT's side, until htslib is fixed: run `samtools quickcheck` on the BAM before the count. On this file it exits 56 at once ("caused an error whilst reading its header … missing EOF block"), and GenACGT already uses `quickcheck -v` elsewhere. "Count the CRAM's reads" ([#L222](https://github.com/Okungurov/GenACGT/blob/9d6567c9664c3372b80a806bf5eef31797fddd39/Sources/GenACGTKit/PipelineCRAM.swift#L222)) uses the same call; we did not try it with a cut CRAM.

<details><summary>The test (Swift Testing, in GenACGTKitTests; helpers included)</summary>

```swift
import Darwin
import Foundation
import os
import Testing
@testable import GenACGTKit

// Reproductions for PipelineRunner problems. Not gated on bundled tools: they use system tools and a samtools 1.25 given by
// REPRO_SAMTOOLS. Run one at a time with --filter; everything they write goes under REPRO_DIR.

private let env = ProcessInfo.processInfo.environment
private let reproDir = URL(fileURLWithPath: env["REPRO_DIR"] ?? FileManager.default.temporaryDirectory.path, isDirectory: true)

private func newFolder(_ name: String) -> URL {
    let url = reproDir.appending(path: "\(name)-\(UUID().uuidString.prefix(8))", directoryHint: .isDirectory)
    try? FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
    return url
}

private func plan(_ title: String, _ steps: [PipelineStep], in folder: URL) -> PipelinePlan {
    PipelinePlan(kind: .prepare, title: title, steps: steps, outputs: [], environment: ProcessInfo.processInfo.environment,
                 workingDirectory: folder, logURL: folder.appending(path: "log.txt"))
}

/// Output of a short command (ps, the PID helper), stdout only.
private func output(_ path: String, _ arguments: [String]) -> String {
    let process = Process()
    process.executableURL = URL(fileURLWithPath: path)
    process.arguments = arguments
    let pipe = Pipe()
    process.standardOutput = pipe
    process.standardError = FileHandle.nullDevice
    try? process.run()
    let data = pipe.fileHandleForReading.readDataToEndOfFile()
    process.waitUntilExit()
    return String(decoding: data, as: UTF8.self)
}

private func psLine(_ pid: Int32) -> String {
    output("/bin/ps", ["-o", "pid=,ppid=,stat=,etime=,command=", "-p", String(pid)]).trimmingCharacters(in: .whitespacesAndNewlines)
}

private func psStat(_ pid: Int32) -> String {
    output("/bin/ps", ["-o", "stat=", "-p", String(pid)]).trimmingCharacters(in: .whitespacesAndNewlines)
}

/// Live (not zombie) children of this test process whose command line contains `marker`.
private func liveChildren(marked marker: String) -> [(pid: Int32, line: String)] {
    let me = getpid()
    return output("/bin/ps", ["-A", "-o", "pid=,ppid=,stat=,command="]).split(separator: "\n").compactMap { row in
        let f = row.split(separator: " ", maxSplits: 3, omittingEmptySubsequences: true)
        guard f.count == 4, let pid = Int32(f[0]), let ppid = Int32(f[1]), ppid == me, !f[2].contains("Z"), f[3].contains(marker) else { return nil }
        return (pid, String(row))
    }
}

private func elapsed(since start: ContinuousClock.Instant) -> String {
    let d = ContinuousClock.now - start
    return String(format: "%.2f s", Double(d.components.seconds) + Double(d.components.attoseconds) / 1e18)
}

@Suite("Engine repros", .serialized)
struct EngineReproTests {
    @Test func flagstatOnBAMCutInFirstBlockHangsTheStep() async throws {
        let samtools = URL(fileURLWithPath: env["REPRO_SAMTOOLS"] ?? "")
        let source = URL(fileURLWithPath: env["REPRO_SMALL_BAM"] ?? "")
        try #require(FileManager.default.isExecutableFile(atPath: samtools.path), "REPRO_SAMTOOLS")
        let runs = Int(env["REPRO1_RUNS"] ?? "") ?? 1
        let watchdog = Double(env["REPRO1_WATCHDOG"] ?? "") ?? 20
        var hung = 0
        for attempt in 1...runs {
            let folder = newFolder("flagstat")
            let bam = folder.appending(path: "cut.bam")
            try Data(try Data(contentsOf: source).prefix(200)).write(to: bam)
            // The step GenACGT builds for Archive as CRAM / Check CRAM against BAM ("Count the BAM's reads").
            let reference = ReferenceStatus(fasta: folder.appending(path: "ref.fa"), compression: .none, contigs: nil, identity: nil,
                                            hasFAI: true, hasBWAIndex: false, bwaIndexBytes: 0, hasDict: false)
            let tools = ToolSet(samtools: samtools, bcftools: URL(fileURLWithPath: "/usr/bin/false"), bwa: URL(fileURLWithPath: "/usr/bin/false"),
                                environment: ProcessInfo.processInfo.environment)
            let steps = Pipelines.cramCheckSteps(bam: bam, output: folder.appending(path: "out.cram"), reference: reference,
                                                 threads: env["REPRO1_THREADS"] ?? "4", gb: 0.001, work: folder, tools: tools)
            let step = steps[0]
            guard case .chains(let chains, _) = step.work else { Issue.record("not a chain step"); return }
            if attempt == 1 { print("[1] step: \(step.title)\n[1] command: \(chains[0].display)") }
            let runner = PipelineRunner(plan: plan("flagstat", [step], in: folder))
            let done = OSAllocatedUnfairLock(initialState: false)
            let start = ContinuousClock.now
            let task = Task { let outcome = await runner.run(); done.withLock { $0 = true }; return outcome }
            while !done.withLock({ $0 }), ContinuousClock.now - start < .seconds(watchdog) { try await Task.sleep(for: .milliseconds(100)) }
            let finished = done.withLock { $0 }
            let pids = await runner.runningPIDs
            print("[1] run \(attempt): run() finished within \(watchdog) s: \(finished); tools still running: "
                  + pids.map { psLine($0) }.joined(separator: " ; "))
            if !finished { hung += 1 }
            await runner.cancel()
            let outcome = await task.value
            print("[1] run \(attempt): after cancel(): \(outcome) in \(elapsed(since: start))")
            try? FileManager.default.removeItem(at: folder)
        }
        print("[1] SUMMARY: \(hung) of \(runs) runs had not finished after \(watchdog) s")
        #expect(hung == runs)
    }
}
```

</details>

Run with `REPRO_SAMTOOLS=<samtools 1.25> REPRO_SMALL_BAM=<a BAM> swift test --filter EngineReproTests/flagstatOnBAMCutInFirstBlockHangsTheStep`.

GenACGT 9d6567c (main), macOS 27.0.1 on a Mac16,7 (Apple M4 Pro), Xcode 27.0, Swift 6.4, samtools/htslib 1.25 built from the release tarballs (the version GenACGT bundles).
