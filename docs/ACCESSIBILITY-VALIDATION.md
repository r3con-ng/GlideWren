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
