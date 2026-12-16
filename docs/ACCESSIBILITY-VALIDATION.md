# Supervised accessibility validation (experimental)

## Current state

On BlackGene (Garuda Linux, KDE Wayland), the AT-SPI service is active and the Python Atspi binding imports successfully. A Kate process launched with QT_ACCESSIBILITY=1 did not register in the AT-SPI desktop application tree. Discovery returned no supported controls; no toolbar action was performed. Do not claim a live action has passed.

## Safe workflow

1. Open a disposable, non-sensitive document in Kate.
2. Check whether Kate appears in the AT-SPI desktop tree before arming controls.
3. Use the KDE GlobalShortcuts consent dialog, then click **Arm controls** explicitly.
4. Only an allowlisted, visible, uniquely identified control may be offered for approval.
5. Confirm each action individually; verify the visible outcome.
6. Press the registered Stop shortcut once to terminate the session. The main Stop button and two-minute expiry remain available.

Do not enable global input injection, disable compositor security, or alter host accessibility settings just to pass the test.

## Blocker and next checks

The active accessibility bus exposes system helpers but not Kate, even when Kate starts with QT_ACCESSIBILITY=1. Investigate Qt's accessibility bridge and KDE session configuration in a controlled disposable test session. Do not assume a missing Python dependency: Atspi imports correctly.

## Release gate

Before merging, demonstrate Kate registration, one approved visible toolbar action, immediate stop, expiry, and the full automated security suite. If Kate does not expose controls, keep the feature experimental and disabled by default.
