Title: Check for Updates during a Homebrew update can start a second brew upgrade

Hi Oleg,

Georg here (I opened #1–#4). While porting samtools to Rust and Go as an experiment, I also read GenACGT's app code around runs and updates, and two more things came up. Most of the work was done by Claude Opus 5.5 on my Mac; I directed it and checked the results. I'm filing this to record what was found; a possible fix is at the end.

**Summary:** while `brew upgrade` runs, `state` is `.installing`, and `install()` refuses to start another one ([AppUpdates.swift#L111-L128](https://github.com/Okungurov/GenACGT/blob/9d6567c9664c3372b80a806bf5eef31797fddd39/Sources/GenACGT/AppUpdates.swift#L111-L128)). But `check()` ([#L182-L210](https://github.com/Okungurov/GenACGT/blob/9d6567c9664c3372b80a806bf5eef31797fddd39/Sources/GenACGT/AppUpdates.swift#L182-L210)), which GenACGT › Check for Updates… ([App.swift#L46](https://github.com/Okungurov/GenACGT/blob/9d6567c9664c3372b80a806bf5eef31797fddd39/Sources/GenACGT/App.swift#L46)) and Settings' Check for Updates Now ([AppUpdates.swift#L320](https://github.com/Okungurov/GenACGT/blob/9d6567c9664c3372b80a806bf5eef31797fddd39/Sources/GenACGT/AppUpdates.swift#L320)) call, sets `.checking` and then `.available`, because GitHub's latest release is still newer than the version that is running. Update Now in the offer ([#L259](https://github.com/Okungurov/GenACGT/blob/9d6567c9664c3372b80a806bf5eef31797fddd39/Sources/GenACGT/AppUpdates.swift#L259)) then calls `install()`, which passes the guard (`isQuiet()` is still true, since nothing runs) and starts a second `brew upgrade` while the first is still working.

Both repros are in a test target that does `@testable import GenACGT` (the app target), so they run the app's own `RunController` and `AppUpdater` with no window: `swift test` builds it. Nothing is launched, no Homebrew runs, and the run test uses a store under /tmp (`APP_STORE`). `brew` is a stub script that logs its PID and times and sleeps 3 s, and GitHub's answer comes from a `URLProtocol` for the local test address (`updates.url`, `AppUpdate.localTestURL`). Two test seams are needed: `homebrew` becomes `static var` so the test can point it at the stub, and `current` becomes a stored `static var`, because the test runner has no version in its Info.plist. The test calls `start(isQuiet:)` as ContentView does, then `install(release, announce: false)` (the update by itself, or a first Update Now). 0.3 s later it calls `check(announce: false)`, which is Check for Updates… without the alert. Then it calls `install(release, announce: true)`, which is what the alert's Update Now does:

```
REPRO updater: state after check=available(...) final=installed(...) brew runs=2 overlapping=true
start 92207 1797100174.2909018993 upgrade --cask genacgt HOMEBREW_NO_INSTALL_CLEANUP=1
start 92209 1797100174.6316080093 upgrade --cask genacgt HOMEBREW_NO_INSTALL_CLEANUP=1
span 92207 1797100174.2909018993 1797100177.3007299900
span 92209 1797100174.6316080093 1797100177.6405339241
```

There were two overlapping `brew upgrade --cask genacgt` processes in 3 of 3 runs.

A realistic case: the update by itself is on by default and starts when nothing runs. Someone who opens GenACGT then and chooses Check for Updates… gets the offer again, and Update Now in it starts the second `brew upgrade`. We did not run two real `brew upgrade --cask genacgt` processes side by side, so we don't know what they leave behind.

A possible fix: while the state is `.installing` or `.installed`, `check()` changes nothing; with `announce` it says what `announceState()` already says ("Installing…", or a restart). With it the repro starts one brew upgrade, and the full test suite passes (`swift test`: 451 tests).

<details><summary>Diff</summary>

```diff
diff --git a/Sources/GenACGT/AppUpdates.swift b/Sources/GenACGT/AppUpdates.swift
index f69416b..a97ef44 100644
--- a/Sources/GenACGT/AppUpdates.swift
+++ b/Sources/GenACGT/AppUpdates.swift
@@ -181,6 +181,14 @@ final class AppUpdater {
     /// Asks GitHub now. The answer stays in `state`; a failure is kept quiet unless asked for (`announce`).
     func check(announce: Bool = false) async {
         guard state != .checking else { return }
+        // brew upgrade is running or has put the new version in: GitHub still names it as newer than this process, and
+        // `.available` again would let Update Now start a second brew upgrade beside the first.
+        switch state {
+        case .installing, .installed:
+            if announce { announceState() }
+            return
+        default: break
+        }
         guard let url = Self.releaseURL else {
             if announce { Self.say("Updates are not set up in this copy of GenACGT", "It names no place to look for new versions. Get the newest from GenACGT’s page on GitHub.") }
             return
```

</details>

<details><summary>The test (Swift Testing; for this issue, run with GUI_RACE_BREW_PREFIX=/tmp/&lt;dir&gt;/brew swift test --filter GuiRaceReproTests, without APP_STORE; the stub is &lt;dir&gt;/brew/bin/brew)</summary>

Package.swift gets the test target, and AppUpdates.swift gets the two seams:

```diff
diff --git a/Package.swift b/Package.swift
index 9a7ccf8..5d97f2a 100644
--- a/Package.swift
+++ b/Package.swift
@@ -21,5 +21,7 @@ let package = Package(
             swiftSettings: [.defaultIsolation(MainActor.self)]
         ),
         .testTarget(name: "GenACGTKitTests", dependencies: ["GenACGTKit"], exclude: ["Fixtures"]),
+        // Local repro of two app-side races (RunController, AppUpdater): no GUI, no Homebrew.
+        .testTarget(name: "GenACGTAppTests", dependencies: ["GenACGT"]),
     ]
 )
diff --git a/Sources/GenACGT/AppUpdates.swift b/Sources/GenACGT/AppUpdates.swift
index f69416b..0e5e2bb 100644
--- a/Sources/GenACGT/AppUpdates.swift
+++ b/Sources/GenACGT/AppUpdates.swift
@@ -24,7 +24,7 @@ final class AppUpdater {
     static let installKey = "updates.install"
     static var installsByItself: Bool { UserDefaults.standard.object(forKey: installKey) as? Bool ?? true }
     /// How Homebrew installed this copy; nil for the zip's copy or a build of one's own.
-    static let homebrew = HomebrewInstall.detect()
+    static var homebrew = HomebrewInstall.detect()  // var: test seam (GenACGTAppTests sets a stub brew)
     /// Where the check asks: the local test's address, else the repository's latest release on GitHub.
     static var releaseURL: URL? {
         AppUpdate.localTestURL(UserDefaults.standard.string(forKey: testURLKey))
@@ -55,7 +55,7 @@ final class AppUpdater {
         return stage.isEmpty ? currentText : currentText + " " + stage
     }
     static var buildText: String? { Bundle.main.object(forInfoDictionaryKey: "CFBundleVersion") as? String }
-    static var current: AppVersion? { AppVersion(currentText) }
+    static var current: AppVersion? = AppVersion(currentText)  // stored var: test seam (the test runner has no version)
 
     static var repository: String? {
         AppUpdate.repository(UserDefaults.standard.string(forKey: repositoryKey))
```

The stub brew:

```zsh
#!/bin/zsh
# Stub brew for the GenACGT updater repro: logs, waits 3 s, logs again. Never calls Homebrew.
zmodload zsh/datetime
log=${0:A:h:h}/brew.log
t0=$EPOCHREALTIME
print -r -- "start $$ $t0 $* HOMEBREW_NO_INSTALL_CLEANUP=$HOMEBREW_NO_INSTALL_CLEANUP" >> $log
sleep 3
print -r -- "span $$ $t0 $EPOCHREALTIME" >> $log
```

```swift
import AppKit
import Foundation
import Testing
@testable import GenACGT
@testable import GenACGTKit

// Local repro of two races in the app target, with no window and no Homebrew.
//
// RunController (pause vs RAM guard), on a test store only:
//   APP_STORE=/tmp/<dir>/test.sqlite swift test --filter GuiRaceReproTests
// AppUpdater (second brew upgrade), with a stub brew under <prefix>/bin/brew and no APP_STORE:
//   GUI_RACE_BREW_PREFIX=/tmp/<dir>/brew swift test --filter GuiRaceReproTests
// Window length (optional): add GUI_RACE_WINDOW=200 (cycles) and GUI_RACE_LOAD=<n busy processes>.

private let environment = ProcessInfo.processInfo.environment
/// APP_STORE names a file under /tmp (`Store.isOverridden` and `Store.isTemporary`, read here without the main actor).
private let onTestStore: Bool = {
    let path = environment["APP_STORE"] ?? ""
    return path.hasPrefix("/tmp/") || path.hasPrefix("/private/tmp/")
}()
private let storeUnset = (environment["APP_STORE"] ?? "").isEmpty

@MainActor
private func settle(seconds: Double = 5, _ condition: () -> Bool) async {
    let end = Date.now.addingTimeInterval(seconds)
    while !condition(), Date.now < end { try? await Task.sleep(for: .milliseconds(20)) }
}

/// `ps` state letters of the run's tools: descendants of this process running `sleep 60`.
private func toolStates() -> [String] {
    let ps = Process()
    ps.executableURL = URL(fileURLWithPath: "/bin/ps")
    ps.arguments = ["-A", "-o", "pid=,ppid=,stat=,command="]
    let pipe = Pipe()
    ps.standardOutput = pipe
    guard (try? ps.run()) != nil else { return [] }
    let data = pipe.fileHandleForReading.readDataToEndOfFile()
    ps.waitUntilExit()
    var rows: [(pid: Int32, ppid: Int32, stat: String, command: String)] = []
    for line in String(decoding: data, as: UTF8.self).split(separator: "\n") {
        let fields = line.split(separator: " ", maxSplits: 3, omittingEmptySubsequences: true)
        guard fields.count == 4, let pid = Int32(fields[0]), let ppid = Int32(fields[1]) else { continue }
        rows.append((pid, ppid, String(fields[2]), String(fields[3])))
    }
    var mine: Set<Int32> = [getpid()]
    var grew = true
    while grew {
        grew = false
        for row in rows where mine.contains(row.ppid) && !mine.contains(row.pid) { mine.insert(row.pid); grew = true }
    }
    return rows.filter { mine.contains($0.pid) && $0.command.hasSuffix("sleep 60") }.map(\.stat)
}

/// GitHub's answer for the update check: a release newer than anything.
nonisolated final class StubRelease: URLProtocol, @unchecked Sendable {
    static let body = #"{"tag_name":"v999.0","name":"999.0","html_url":"https://example.invalid/release","body":"stub","draft":false,"prerelease":false}"#
    override class func canInit(with request: URLRequest) -> Bool { request.url?.host() == "127.0.0.1" }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func startLoading() {
        let response = HTTPURLResponse(url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1",
                                       headerFields: ["Content-Type": "application/json"])!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(Self.body.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }
    override func stopLoading() {}
}

@MainActor
final class Flag { var on = true }

@Suite("GUI races, reproduced without the GUI", .serialized)
@MainActor
struct GuiRaceReproTests {
    /// The self-test's S-017 run: one step, `sleep 60`.
    private func startWaitRun() async throws -> AppModel {
        let model = AppModel(vault: Store.openVault())
        model.newSession()
        let id = try #require(model.selectedSessionID)
        let folder = Store.url.deletingLastPathComponent().appending(path: "run", directoryHint: .isDirectory)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let plan = PipelinePlan(kind: .prepare, title: "Wait", steps: [.run("Wait", ToolCommand(URL(fileURLWithPath: "/bin/sleep"), ["60"]))],
                                outputs: [], environment: [:], workingDirectory: folder, logURL: folder.appending(path: "wait.log"))
        model.runs.start(plan, session: id)
        await settle { toolStates().count == 1 }
        #expect(toolStates().count == 1, "the run's sleep started")
        return model
    }

    private func end(_ model: AppModel) async {
        model.runs.cancel()
        await settle(seconds: 10) { model.runs.active == nil }
        model.hardware.simulate(memory: nil)
    }

    private func critical(_ model: AppModel) {
        let physical = model.hardware.profile.physicalMemory
        model.hardware.simulate(memory: MemorySnapshot(physical: physical, used: physical / 100 * 97))
    }

    private func normal(_ model: AppModel) {
        let physical = model.hardware.profile.physicalMemory
        model.hardware.simulate(memory: MemorySnapshot(physical: physical, used: physical / 10))
    }

    /// The person clicks Pause while memory is critical; the guard's 2-second tick comes before the runner's `.paused`
    /// event is applied (`active.paused` is still false). The guard records the pause as its own and, when memory eases,
    /// resumes the run the person paused.
    @Test("A pause the person asked for is not undone by the RAM guard", .enabled(if: onTestStore))
    func userPauseSurvivesGuard() async throws {
        let model = try await startWaitRun()
        critical(model)
        model.runs.togglePause()      // the click
        model.runs.simulateGuard()    // the 2 s tick, before the `.paused` event
        await settle { model.runs.active?.paused == true && toolStates().allSatisfy { $0.hasPrefix("T") } }
        let byGuard = model.runs.active?.pausedByGuard
        let whilePaused = toolStates()
        normal(model)
        model.runs.simulateGuard()    // the next tick: memory eased
        try await Task.sleep(for: .milliseconds(500))
        let after = toolStates()
        let log = model.runs.active?.log.filter { $0.hasPrefix("# ") } ?? []
        print("REPRO pause+guard: pausedByGuard=\(String(describing: byGuard)) tools while paused=\(whilePaused) "
              + "after memory eased: paused=\(String(describing: model.runs.active?.paused)) tools=\(after) log=\(log)")
        #expect(byGuard == false, "the person's pause was taken for the guard's")
        #expect(model.runs.active?.paused == true, "the guard resumed a run the person paused")
        #expect(!after.isEmpty && after.allSatisfy { $0.hasPrefix("T") }, "the tools run again: \(after)")
        await end(model)
    }

    /// The same click and tick, memory staying critical: after two minutes the guard gives up waiting and resumes the run.
    @Test("A pause the person asked for is not undone after two minutes of critical memory", .enabled(if: onTestStore))
    func userPauseSurvivesLongPressure() async throws {
        let model = try await startWaitRun()
        critical(model)
        model.runs.togglePause()
        model.runs.simulateGuard()
        await settle { model.runs.active?.paused == true && toolStates().allSatisfy { $0.hasPrefix("T") } }
        model.runs.simulateGuard(pausedFor: MemoryGuard.longestPause + 1)   // still critical, two minutes on
        try await Task.sleep(for: .milliseconds(500))
        let after = toolStates()
        let log = model.runs.active?.log.filter { $0.hasPrefix("# ") } ?? []
        print("REPRO pause+guard, critical 2 min: paused=\(String(describing: model.runs.active?.paused)) tools=\(after) log=\(log)")
        #expect(model.runs.active?.paused == true, "the guard resumed a run the person paused")
        #expect(!after.isEmpty && after.allSatisfy { $0.hasPrefix("T") }, "the tools run again: \(after)")
        await end(model)
    }

    /// Control: the same, with the `.paused` event applied before the guard's tick. The person's pause holds.
    @Test("Control: a tick after the event leaves the person's pause alone", .enabled(if: onTestStore))
    func userPauseControl() async throws {
        let model = try await startWaitRun()
        critical(model)
        model.runs.togglePause()
        await settle { model.runs.active?.paused == true }
        model.runs.simulateGuard()
        normal(model)
        model.runs.simulateGuard()
        try await Task.sleep(for: .milliseconds(500))
        let after = toolStates()
        print("CONTROL pause then guard: pausedByGuard=\(String(describing: model.runs.active?.pausedByGuard)) paused=\(String(describing: model.runs.active?.paused)) tools=\(after)")
        #expect(model.runs.active?.paused == true)
        #expect(!after.isEmpty && after.allSatisfy { $0.hasPrefix("T") })
        await end(model)
    }

    /// How long `active.paused` lags behind the click: the window in which a guard tick (every 2 s) takes the pause over.
    @Test("Window between the click and the .paused event", .enabled(if: onTestStore && environment["GUI_RACE_WINDOW"] != nil))
    func window() async throws {
        let cycles = Int(environment["GUI_RACE_WINDOW"] ?? "") ?? 200
        let load = Int(environment["GUI_RACE_LOAD"] ?? "") ?? 0
        var busy: [Process] = []
        for _ in 0..<load {
            let yes = Process()
            yes.executableURL = URL(fileURLWithPath: "/usr/bin/yes")
            yes.standardOutput = FileHandle.nullDevice
            try yes.run()
            busy.append(yes)
        }
        defer { for yes in busy { yes.terminate(); yes.waitUntilExit() } }
        let model = try await startWaitRun()
        normal(model)
        let clock = ContinuousClock()
        var lags: [Double] = []
        for _ in 0..<cycles {
            let start = clock.now
            model.runs.togglePause()
            while model.runs.active?.paused != true { await Task.yield() }
            let lag = clock.now - start
            lags.append(Double(lag.components.attoseconds) / 1e15 + Double(lag.components.seconds) * 1000)
            model.runs.togglePause()
            while model.runs.active?.paused != false { await Task.yield() }
        }
        lags.sort()
        func pct(_ p: Double) -> Double { lags[min(lags.count - 1, Int(Double(lags.count) * p))] }
        let mean = lags.reduce(0, +) / Double(max(1, lags.count))
        print(String(format: "WINDOW load=%d cycles=%d lag ms: p50=%.3f p90=%.3f p99=%.3f max=%.3f mean=%.3f; chance a 2 s tick lands in it ≈ mean/2000 ms = %.4f%%",
                     load, cycles, pct(0.5), pct(0.9), pct(0.99), lags.last ?? 0, mean, mean / 2000 * 100))
        await end(model)
    }

    /// brew upgrade runs (Update Now, or the install by itself); GenACGT › Check for Updates… meanwhile turns `.installing`
    /// back into `.available` (GitHub still names the new version as newer than this process), and Update Now in the offer
    /// starts a second brew upgrade beside the first.
    @Test("Check for Updates during an install does not start a second brew upgrade",
          .enabled(if: storeUnset && environment["GUI_RACE_BREW_PREFIX"] != nil))
    func secondBrewUpgrade() async throws {
        let prefix = URL(fileURLWithPath: environment["GUI_RACE_BREW_PREFIX"]!, isDirectory: true)
        let log = prefix.appending(path: "brew.log")
        try? FileManager.default.removeItem(at: log)
        _ = NSApplication.shared                      // NSApp for `!NSApp.isActive` after an install
        // A cask install: its optApp is nil, so `start` links nothing into /Applications.
        AppUpdater.homebrew = HomebrewInstall(kind: .cask, prefix: prefix)
        AppUpdater.current = AppVersion("26.3")         // the test runner has no CFBundleShortVersionString
        URLProtocol.registerClass(StubRelease.self)
        UserDefaults.standard.register(defaults: [AppUpdater.testURLKey: "http://127.0.0.1:9/latest"])
        defer {
            URLProtocol.unregisterClass(StubRelease.self)
            UserDefaults.standard.removeObject(forKey: AppUpdater.lastCheckKey)
        }
        print("UPDATER current=\(String(describing: AppUpdater.current)) releaseURL=\(String(describing: AppUpdater.releaseURL))")
        let quiet = Flag()
        let updater = AppUpdater()
        updater.start { quiet.on }                    // the app's own start; its loop first looks after 30 s
        let release = AppRelease(tag: "v999.0", name: "999.0", page: URL(string: "https://example.invalid/release")!)
        let first = Task { await updater.install(release, announce: false) }
        await settle { if case .installing = updater.state { true } else { false } }
        try await Task.sleep(for: .milliseconds(300))
        await updater.check(announce: false)          // Check for Updates… (announce shows the offer; its Update Now is below)
        let afterCheck = updater.state
        let second = Task { await updater.install(release, announce: true) }
        try await Task.sleep(for: .milliseconds(500))
        quiet.on = false                              // so neither install restarts this test process when it ends
        await first.value
        await second.value
        let lines = ((try? String(contentsOf: log, encoding: .utf8)) ?? "").split(separator: "\n").map(String.init)
        let starts = lines.filter { $0.hasPrefix("start ") }
        var overlap = false
        let spans: [(Double, Double)] = lines.filter { $0.hasPrefix("span ") }.compactMap {
            let f = $0.split(separator: " ")
            guard f.count >= 4, let a = Double(f[2]), let b = Double(f[3]) else { return nil }
            return (a, b)
        }
        if spans.count >= 2 { overlap = spans[1].0 < spans[0].1 && spans[0].0 < spans[1].1 }
        print("REPRO updater: state after check=\(afterCheck) final=\(updater.state) brew runs=\(starts.count) overlapping=\(overlap)\n" + lines.joined(separator: "\n"))
        #expect(starts.count == 1, "\(starts.count) brew upgrade processes")
    }
}
```

</details>

GenACGT 9d6567c (main), macOS 27.0.1 on a Mac16,7 (Apple M4 Pro, 14 cores), Xcode 27.0, Swift 6.4.
