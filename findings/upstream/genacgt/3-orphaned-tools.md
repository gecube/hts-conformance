Title: After a piece fails, pieces queued just before it start their tools and nothing stops them

Hi Oleg,

Georg here (I opened #1). While porting samtools to Rust and Go as an experiment, I also read GenACGT's pipeline engine, and a few things came up. Most of the work was done by Claude Opus 5.5 on my Mac; I directed it, checked the results, and reran every reproduction below myself. I'm filing this to record what was found; a possible fix is at the end.

**Summary:** when a piece of a parallel step fails, `runChains` cancels the task group and sends SIGTERM to everything in `running` ([PipelineEngine.swift#L534-L537](https://github.com/Okungurov/GenACGT/blob/9d6567c9664c3372b80a806bf5eef31797fddd39/Sources/GenACGTKit/PipelineEngine.swift#L534-L537)). A piece that `startNext` added just before, whose `runChain` has not yet run on the actor, then starts anyway: `isCancelled` is false (only the task is cancelled), it launches its tools, its `for await` over the termination stream returns at once because its task is cancelled, and its PIDs are removed from `running`. `run()` reports the failure, and those tools go on running with nothing that will stop or wait for them. By reading the code, `OrphanTools` would not catch them at the next launch either, since their parent is the GenACGT that is still running.

The test runs a step of P−1 pieces `sleep 0.2`, one `sh -c 'sleep 0.2; exit 1'` and 2P pieces `sleep 20.<marker>`, with `parallel: P`, 100 or 200 times, and after each `run()` looks for live children of the test process carrying the marker:

```
[3] run 91: failed("sh stopped with code 1.") in 0.27 s; runner.runningPIDs=[]; live children after run(): 10954  9098 S    /bin/sleep 20.571710 ; 10955 … ; 10956 … ; 10957 …
[3] SUMMARY: parallel 8: 24 of 100 runs left marked tools running after run() returned (86 processes)
```

Earlier runs: parallel 2, 4 of 200 runs; parallel 4, 3 of 200; parallel 8, 10 of 200. In a real run this needs a piece to fail at the moment another finishes, for example when the disk fills and several pieces fail together; the tools left behind then keep working, and writing, after the run has said it failed.

A possible fix: don't launch when the task is already cancelled (the middle hunk of the diff below; the other two are for #3). With it, 0 of 200 runs at parallel 8 left anything running, and the full test suite passes (`swift test --no-parallel`: 451 tests).

<details><summary>Diff</summary>

```diff
diff --git a/Sources/GenACGTKit/PipelineEngine.swift b/Sources/GenACGTKit/PipelineEngine.swift
index 43aaf6a..879130b 100644
--- a/Sources/GenACGTKit/PipelineEngine.swift
+++ b/Sources/GenACGTKit/PipelineEngine.swift
@@ -539,6 +539,10 @@ public actor PipelineRunner {
         }
     }
 
+    private func processEnded(_ pid: Int32) {
+        running[pid] = nil
+    }
+
     private func cancelRunningAfterFailure() {
         for pid in running.keys { kill(pid, SIGCONT); kill(pid, SIGTERM) }
     }
@@ -604,6 +608,9 @@ public actor PipelineRunner {
                 }
                 return (index, stream)
             }
+            // A piece that runChains queued just before another piece failed gets here after the group was cancelled:
+            // started now, its tools would never be stopped or waited for.
+            if Task.isCancelled { throw PipelineError.cancelled }
             for (index, process) in processes.enumerated() {
                 do {
                     try process.run()
@@ -618,8 +625,13 @@ public actor PipelineRunner {
                 if isPaused { kill(process.processIdentifier, SIGSTOP) }
             }
             for (index, stream) in exits {
+                let pid = processes[index].processIdentifier
                 group.addTask {
-                    for await (status, reason) in stream { return (index, status, reason) }
+                    for await (status, reason) in stream {
+                        // The process is reaped: its PID may be reused, so pause and cancel must not signal it any more.
+                        await self.processEnded(pid)
+                        return (index, status, reason)
+                    }
                     return (index, -1, .uncaughtSignal)
                 }
             }
```

</details>

<details><summary>The test (Swift Testing; REPRO3_RUNS and REPRO3_PARALLEL set the runs and P)</summary>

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
    @Test func failingPieceLeavesQueuedPiecesRunning() async throws {
        let runs = Int(env["REPRO3_RUNS"] ?? "") ?? 50
        let parallel = Int(env["REPRO3_PARALLEL"] ?? "") ?? 2
        let okCount = parallel - 1
        let marker = "20.\(Int.random(in: 100_000...999_999))"
        let sleep = URL(fileURLWithPath: "/bin/sleep"), sh = URL(fileURLWithPath: "/bin/sh")
        let chains = (0..<okCount).map { _ in CommandChain([ToolCommand(sleep, ["0.2"])]) }
            + [CommandChain([ToolCommand(sh, ["-c", "sleep 0.2; exit 1"])])]
            + (0..<(2 * parallel)).map { _ in CommandChain([ToolCommand(sleep, [marker])]) }
        print("[3] parallel \(parallel), pieces: " + chains.map(\.display).joined(separator: " , "))
        var withLeftovers = 0, leftoverTotal = 0
        var outcomes: [String: Int] = [:]
        let folder = newFolder("orphans")
        for run in 1...runs {
            let runner = PipelineRunner(plan: plan("orphans", [PipelineStep("pieces", .chains(chains, parallel: parallel))], in: folder))
            let start = ContinuousClock.now
            let outcome = await runner.run()
            let took = elapsed(since: start)
            outcomes[String(describing: outcome).prefix(40).description, default: 0] += 1
            let left = liveChildren(marked: marker)
            let listed = await runner.runningPIDs
            if !left.isEmpty {
                withLeftovers += 1
                leftoverTotal += left.count
                print("[3] run \(run): \(outcome) in \(took); runner.runningPIDs=\(listed); live children after run(): "
                      + left.map(\.line).joined(separator: " ; "))
            }
            // Clean up our own leftovers (children of this process carrying this test's marker).
            for child in left { kill(child.pid, SIGKILL) }
        }
        try await Task.sleep(for: .milliseconds(300))
        let stragglers = liveChildren(marked: marker)
        for child in stragglers { kill(child.pid, SIGKILL) }
        try? FileManager.default.removeItem(at: folder)
        print("[3] SUMMARY: parallel \(parallel): \(withLeftovers) of \(runs) runs left marked tools running after run() returned "
              + "(\(leftoverTotal) processes); outcomes \(outcomes); stragglers at end \(stragglers.count)")
    }
    /// With processEnded: once the first tool of the pipe has exited, its PID is gone from `running`.
}
```

</details>

GenACGT 9d6567c (main), macOS 27.0.1 on a Mac16,7 (Apple M4 Pro), Xcode 27.0, Swift 6.4, samtools/htslib 1.25 built from the release tarballs (the version GenACGT bundles).
