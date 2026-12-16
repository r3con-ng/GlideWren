"""Opt-in, one-button AT-SPI assistance in a short-lived worker."""

import json
import sys
import time
from pathlib import Path

APPS = {"okular", "gwenview", "kate", "kwrite"}
ACTIONS = {"zoom in", "zoom out", "find", "previous page", "next page"}
KATE_MENU = {"find…": "find", "find...": "find"}


def readiness():
    """Read-only checks; never alter desktop accessibility permissions."""
    try:
        import dbus
        bus = dbus.SessionBus()
        obj = bus.get_object("org.a11y.Bus", "/org/a11y/bus")
        props = dbus.Interface(obj, "org.freedesktop.DBus.Properties")
        enabled = bool(props.Get("org.a11y.Status", "IsEnabled"))
    except Exception:
        return {"ready": False, "reason": "AT-SPI status unavailable. Check KDE accessibility services."}
    if not enabled:
        return {"ready": False, "reason": "KDE accessibility is disabled. Enable it in system settings for this test, then restart Kate. GlideWren will not change this setting."}
    try:
        import gi
        gi.require_version("Atspi", "2.0")
        from gi.repository import Atspi
        desktop = Atspi.get_desktop(0)
        kate = any(
            (desktop.get_child_at_index(i).get_name() or "").casefold() == "kate"
            for i in range(desktop.get_child_count())
        )
    except Exception:
        return {"ready": False, "reason": "AT-SPI application discovery unavailable."}
    if not kate:
        return {"ready": False, "reason": "Kate is not exposed through AT-SPI. Open a disposable Kate document after enabling accessibility."}
    return {"ready": True, "reason": "Kate is accessible. Discovering allowlisted controls."}


def app_name(pid):
    executable = Path(f"/proc/{pid}/exe").resolve(strict=True)
    if executable.parent != Path("/usr/bin") or executable.name not in APPS:
        return None
    return executable.name


def birth(pid):
    return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19]


def children(node):
    for i in range(min(100, max(0, node.get_child_count()))):
        child = node.get_child_at_index(i)
        if child is not None:
            yield i, child


def visible(api, node):
    states = node.get_state_set()
    return all(
        states.contains(s) for s in (api.StateType.SHOWING, api.StateType.VISIBLE)
    )


def walk(api, node, path, remaining, deadline, app=None):
    if remaining[0] <= 0 or time.monotonic() > deadline:
        raise RuntimeError("Control scan exceeded the limit.")
    remaining[0] -= 1
    if len(path) > 12:
        return
    role = node.get_role()
    if role in (api.Role.BUTTON, api.Role.MENU_ITEM):
        # Qt menu entries can be enabled while their menu is collapsed.
        # Only the explicitly allowlisted Kate Find entry gets this exception.
        name = (node.get_name() or "").strip().casefold().replace("&", "")
        if role == api.Role.BUTTON and not visible(api, node):
            return
        if role == api.Role.MENU_ITEM:
            # Menu containers such as Edit have child popup menus.
            # Traverse them, but never offer the container as an action.
            if app == "kate" and name in KATE_MENU:
                if node.get_state_set().contains(api.StateType.ENABLED):
                    press = [
                        i for i in range(min(node.get_n_actions(), 8))
                        if node.get_action_name(i).lower() in ("press", "click", "activate")
                    ]
                    if len(press) == 1:
                        yield KATE_MENU[name], path, press[0], node
                return
        else:
            if name not in ACTIONS or not node.get_state_set().contains(api.StateType.ENABLED):
                return
            press = [
                i for i in range(min(node.get_n_actions(), 8))
                if node.get_action_name(i).lower() in ("press", "click", "activate")
            ]
            if len(press) == 1:
                yield name, path, press[0], node
            return
    # Avoid reading document text or visiting large grids and web views.
    if role in (
        api.Role.TEXT,
        api.Role.PASSWORD_TEXT,
        api.Role.DOCUMENT_WEB,
        api.Role.DOCUMENT_TEXT,
        api.Role.TABLE,
    ):
        return
    for idx, child in children(node):
        yield from walk(api, child, path + [idx], remaining, deadline, app)


def discover(api, target=None):
    deadline = time.monotonic() + 4
    remaining = [1400]
    for _, app in children(api.get_desktop(0)):
        try:
            pid = app.get_process_id()
            if target and target.get("pid") != pid:
                continue
            binary = app_name(pid)
            if not binary:
                continue
            start = birth(pid)
        except (OSError, ValueError):
            continue
        for idx, window in children(app):
            if window.get_role() != api.Role.FRAME or not visible(api, window):
                continue
            title = window.get_name()
            if not title or len(title) > 220:
                continue
            for action, path, number, node in walk(
                api, window, [idx], remaining, deadline, binary
            ):
                identity = dict(
                    app=binary,
                    pid=pid,
                    start=start,
                    title=title,
                    action=action,
                    path=path,
                    number=number,
                )
                yield identity, node


def validate_target(target):
    """Reject malformed approval requests before touching AT-SPI."""
    if not isinstance(target, dict) or set(target) != {
        "app", "action", "pid", "start", "path", "number", "title"
    }:
        raise RuntimeError("Invalid approval target")
    if target["app"] not in APPS or target["action"] not in ACTIONS:
        raise RuntimeError("Unsupported action")
    if type(target["pid"]) is not int or target["pid"] <= 0:
        raise RuntimeError("Invalid process identity")
    if not isinstance(target["start"], str) or not target["start"].isdigit():
        raise RuntimeError("Invalid process identity")
    if not isinstance(target["title"], str) or not 0 < len(target["title"]) <= 220:
        raise RuntimeError("Invalid window title")
    if not isinstance(target["path"], list) or not 1 <= len(target["path"]) <= 13:
        raise RuntimeError("Invalid control path")
    if any(type(i) is not int or not 0 <= i < 100 for i in target["path"]):
        raise RuntimeError("Invalid control path")
    if type(target["number"]) is not int or not 0 <= target["number"] < 8:
        raise RuntimeError("Invalid action number")


def execute(api, target):
    validate_target(target)
    matches = [
        (item, node)
        for item, node in discover(api, target)
        if item["title"] == target["title"] and item["action"] == target["action"]
    ]
    if len(matches) != 1 or matches[0][0] != target:
        raise RuntimeError("The target changed or is ambiguous")
    item, node = matches[0]
    if birth(item["pid"]) != item["start"]:
        raise RuntimeError("Window changed")
    kate_find_menu = (
        item["app"] == "kate"
        and item["action"] == "find"
        and api is not None
        and node.get_role() == api.Role.MENU_ITEM
        and (node.get_name() or "").strip().casefold().replace("&", "") in KATE_MENU
    )
    if not kate_find_menu and not visible(api, node):
        raise RuntimeError("Window changed")
    if api is not None and not node.get_state_set().contains(api.StateType.ENABLED):
        raise RuntimeError("Control disabled")
    if not node.do_action(item["number"]):
        raise RuntimeError("The application refused the action")
    return {"status": "Requested once. Confirm the visible result in the app."}


def main():
    import gi

    gi.require_version("Atspi", "2.0")
    from gi.repository import Atspi

    Atspi.set_timeout(400, 800)
    request = json.loads(sys.stdin.readline(8000))
    if request is None:
        status = readiness()
        if not status["ready"]:
            return {"error": status["reason"]}
        return [item for item, node in discover(Atspi)]
    return execute(Atspi, request)


if __name__ == "__main__":
    try:
        print(json.dumps(main()))
    except Exception:
        print(
            json.dumps(
                {
                    "error": "No action verified. Confirm the app is open and its control is visible and unique."
                }
            )
        )
