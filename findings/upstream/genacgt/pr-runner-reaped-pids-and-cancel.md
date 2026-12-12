Title: PipelineRunner: a reaped tool leaves `running`, and no piece starts after the group is cancelled

Hi Oleg,

This is the fix from #3 and #4 as a pull request, with two tests. Most of the work was done by Claude Opus 5.5 on my Mac; I directed it and checked the results myself.

- **#3.** Each exit watcher removes its tool's PID from `running` as soon as the exit arrives, so pause, resume and cancel no longer signal a PID that another process may hold by then.
- **#4.** `runChain` throws before launching when its task is already cancelled, so a piece queued just before another piece failed no longer starts tools that nothing stops or waits for.

`RunnerSignalTests` is new in GenACGTKitTests and uses only macOS's own tools, so the Tests workflow runs it:
- `aReapedToolLeavesRunning`: in `sh -c 'exit 0' | sleep 600`, the reaped `sh` leaves `running`.
- `aFailureLeavesNoPieceRunning`: 40 runs at parallel 8 with one failing piece leave no tool running after `run()`.

Both fail without the change.

I also checked the runner with a small TLA+ model (pieces, the `running` map, Foundation's reaping, PID reuse, pause, resume, cancel, a failing piece). With this change it finds no stale signal and no tool left behind, except for a PID taken again between Foundation's reap and the watcher's hop to the actor, which would need the PID space to wrap within microseconds.

Checked with `swift test --no-parallel` on macOS 27.0.1 (Mac16,7, Swift 6.4), without BundledResources: 453 tests pass.

Fixes #3
Fixes #4
