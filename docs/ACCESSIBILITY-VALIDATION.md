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
