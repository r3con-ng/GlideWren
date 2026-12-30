# Supervised accessibility validation (experimental)

## Verified on BlackGene (KDE Wayland)

- KDE capture and local OCR passed in an approved disposable-window test.
- Kate AT-SPI registration required enabling accessibility. The user later enabled it for testing; GlideWren does not modify the setting.
- An explicitly approved Kate Find action opened the Find interface.
- User confirmed the complete in-app arm, review, approval, Find and emergency-stop workflow on 2026-12-16.
- Live results are user-confirmed, not independent security review.

## Security boundaries

- The assistant cannot directly invoke desktop controls. The UI requires arming and per-action confirmation.
- Supported binaries, enabled named controls, unique targets and process start times are rechecked.
- Collapsed-menu visibility exception applies only to allowlisted Kate Find.
- Malformed approval targets are rejected before AT-SPI discovery.
- KDE Stop shortcut, main Stop button and two-minute expiry end the session.
- GlideWren does not alter KDE accessibility or bypass portal permissions.

## Remaining release gates

- Independent security review of approval/cancellation races and accessibility exposure.
- Confirm CI on the final PR head and full security test coverage.
- Explicit owner approval before merging experimental desktop controls.

## AI-assisted pre-review checkpoint — 2026-12-17

Reviewed main commit `e7be88cfd624b584769eaf08090ace23422ddb42` for #6.
Scope: approval and target identity, cancellation and emergency-stop semantics,
AT-SPI exposure, privilege boundaries, model/MCP separation and existing tests.
This was a source and test pre-review, **not independent human verification**.

- Local targeted mock/offscreen tests: 19 passed.
- Full local offscreen `make check`: 37 Python tests and 2 Rust tests passed;
  release build, formatting and Clippy passed.
- Existing supervised-control tests are included in the portable CI selection
  by this checkpoint. Additional deterministic focus/cancellation regression
  coverage belongs to #3.
- No live AT-SPI action, portal binding, desktop setting change, new capability
  or release was performed during this review. Prior live tests are not a
  substitute for security sign-off.
- Detailed concerns were reported privately to the maintainer per SECURITY.md.
  Remaining review and remediation are required; keep supervised controls
  experimental and disarmed. Do not interpret a passing suite as an assurance
  of race-free cancellation or a security certification.
- **Disposition:** no experimental control release or promotion. #6 remains
  open pending an independent authorized human reviewer and review of any
  required remediation.

## Mock-only cancellation regression coverage

Issue #3: offscreen UI tests cover declining confirmation, stopping while a
confirmation is pending, and ignoring a stale discovery completion after Stop.
The tests mock control dispatch and worker objects; they do not start an
AT-SPI worker, bind a shortcut, or perform real desktop actions. These cases
verify selected UI-level cancellation behavior, not process-level race freedom.
The independent review and no-release disposition in #6 remain unchanged.

## Keyboard focus and cancellation regression coverage

Issue #3: additional offscreen Qt tests cover the local keyboard safety
boundary without starting AT-SPI workers or dispatching desktop controls.

- Focused push buttons and the selected tab show a visible focus style without
  changing their rendered size.
- Apply confirmation keeps No as the keyboard default for Return and Escape;
  neither key performs the write.
- Escape from main-window focus and keyboard activation of the visible Stop
  button both clear pending approval and disable Apply.
- Repeat Return while a local request is active does not start another worker.
  Escape cancels the local request, and its late result is discarded.

These are mock/offscreen UI-level checks with temporary sample files, not a
claim of process-level race freedom, full keyboard accessibility, or
independent security verification. Issue #6 remains open.

## Keyboard and process-lifecycle acceptance evidence — 2026-12-30

Branch `fix/keyboard-cancellation-acceptance`, based on `0c670bed9469de9c494b0b0f36ed96dc3110c9a2`.

Local offscreen run: `QT_QPA_PLATFORM=offscreen /usr/bin/python3 -m unittest discover -v -s tests` — 54 tests passed. `python3 -m compileall -q glidewren tests` passed. The local `make check` build step could not run because this environment has no installed Rust toolchain (`rustup` reports no installed toolchains); the pre-existing release broker binary was used for the Python tests. Rust format, Clippy, Rust tests and the release build were not run locally. Remote GitHub Actions CI passed the Rust format/Clippy/test/release-build steps and 47 portable Python tests, including the new offscreen keyboard and controlled-process cases.

Keyboard accessibility coverage added or expanded:

- `DesktopTest.test_focus_is_visible_on_buttons_and_tabs`: rendered focus
  difference for prompt/search/replacement fields, combo box, output view,
  push buttons and selected tab, with unchanged widget size.
- `DesktopTest.test_tab_and_shift_tab_follow_logical_focus_order`: Tab and
  Shift+Tab traverse the visible Project page in visual order, wrap, and
  tab-bar arrow keys switch pages.
- `DesktopTest.test_confirmation_dialogs_default_to_no_and_restore_focus`:
  Apply, isolated-tests and supervised-action dialogs default focus to No;
  Escape/Return decline without acting; focus returns to the invoking control.
  This exposed a genuine offscreen focus-restoration gap in
  `Desktop.confirm`, fixed by explicitly restoring the prior focus widget
  after the dialog closes.
- `DesktopTest.test_escape_clears_pending_approval_from_focusable_controls`:
  Escape from fields, selector, output view and tab bar clears pending
  approval and disables Apply.

Process-level cancellation coverage (`ControlsProcessTest`, 7 tests passed)
uses controlled Python helper scripts in temporary directories and mocked
timer callbacks. It does not start AT-SPI, bind a KDE shortcut, call the
portal, or dispatch real desktop actions:

- Keyboard Escape/Stop terminates active guard and worker `QProcess` children,
  reaps their process IDs and restores the disarmed UI state.
- Late completion, error, guard-stop and event signals after cancellation are
  ignored.
- Stale discovery/action results and an old timeout callback from a previous
  session do not alter a new session.
- Duplicate arming and duplicate worker execution are rejected.
- The 7-second worker timeout path terminates guard/worker processes and
  restores disarmed state.
- Guard termination and a guard emergency-stop event cancel an active worker
  and restore disarmed state.

Remaining issue #3 limits and gaps:

- These are offscreen Qt and controlled-process tests, not real KDE Wayland
  validation. Real compositor focus restoration, AT-SPI/screen-reader behavior,
  KDE shortcut binding and live portal cancellation still require manual
  desktop validation.
- Helper processes do not exercise the real `portal.py`/`assist.py` programs
  against a disposable Kate window or an independent security review. Issue
  #6 remains open and experimental controls stay disarmed by default.

Issue #2 acceptance check against PR #10 (`0c670bed...`):
`docs/FIRST-RUN-TROUBLESHOOTING.md` is linked from `README.md`, covers missing
optional KDE portal/PipeWire components and safe fallback, avoids promising
Wayland capture on all desktops, and documents sanitized diagnostics. No
dedicated documentation check exists in this repository. The guide appears to
satisfy issue #2's acceptance criteria; the issue remains open pending owner
approval.
