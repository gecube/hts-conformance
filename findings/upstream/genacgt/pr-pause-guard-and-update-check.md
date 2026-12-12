Title: RunController keeps the person's pause from the RAM guard; a check no longer undoes a Homebrew update

Hi Oleg,

This is the fix from #5 and #6 as a pull request, each with one addition since I filed them. Most of the work was done by Claude Opus 5.5 on my Mac; I directed it and checked the results myself.

- **#5.** Pause and Resume set `active.paused` where they are asked for, as proposed in #5. In addition, the runner's `.paused` event no longer sets it; it still updates the menu bar. A TLA+ model of the click, the guard's tick and the events found one more case for the fix proposed in #5: the guard resumes, the person clicks Pause before that resume's `.paused(false)` arrives, the stale event shows the run as going, and a tick at that moment takes the pause for the guard's. Two moments under a millisecond have to line up, so it is much rarer than #5 itself; with both forced in a test, it happened in 30 of 30 cycles, and in none with this change. Only RunController calls the runner's `pause` and `resume`, so its own state is the one to read. As noted in #5: if the runner refuses a pause because the run is being cancelled, `active.paused` stays true until the run ends a moment later.
- **#6.** `check()` changes nothing while the state is `.installing` or `.installed`, as proposed in #6, and keeps GitHub's answer only if the state is still `.checking` when it comes. Without the second part, a check already waiting for GitHub when Update Now started brew upgrade turns `.installing` back into `.available`, and the loop's install by itself, right after that check, starts a second brew upgrade (two processes with a stub brew). That needs the offer open when the loop's weekly check starts, and Update Now clicked while GitHub answers.

There are no tests in this PR: the app target has no test target, and the repro tests in #5 and #6 need one (`@testable import GenACGT`) plus two test seams in `AppUpdater` (`homebrew` and `current` as `static var`). With those, the tests from #5 and #6 and the two for the cases above fail without this change and pass with it. I can add the test target here or in a separate PR if you want it.

Checked with `swift test --no-parallel` on macOS 27.0.1 (Mac16,7, Swift 6.4): 451 tests pass.

Fixes #5
Fixes #6
