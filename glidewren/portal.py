"""Capture only the window picked in the system dialog. Dedicated subprocess."""

import os
import sys
import time
import secrets
import struct


def capture_pipeline(fd, node):
    """Build a low-latency portal stream without forcing a frame rate."""
    return (
        f"pipewiresrc fd={int(fd)} path={int(node)} do-timestamp=true ! "
        "queue leaky=downstream max-size-buffers=2 ! videoconvert ! videoscale ! "
        "video/x-raw,format=RGB,width=(int)[1,1600],height=(int)[1,1200],pixel-aspect-ratio=1/1 ! "
        "pngenc ! "
        "appsink name=frames emit-signals=false max-buffers=1 drop=true sync=false"
    )


def send_frame(output, frame):
    """Return False when the consumer has closed the stream."""
    try:
        output.write(struct.pack("!I", len(frame)) + frame)
        output.flush()
    except (BrokenPipeError, ConnectionResetError):
        return False
    return True


def require_window(streams):
    if len(streams) != 1 or int(streams[0][1].get("source_type", 0)) != 2:
        raise RuntimeError(
            "The portal did not identify a single window. Sharing stopped."
        )
    return int(streams[0][0])


def capture(shortcut=False):
    import dbus
    from dbus.mainloop.glib import DBusGMainLoop
    import gi

    gi.require_version("Gst", "1.0")
    from gi.repository import Gst, GLib

    DBusGMainLoop(set_as_default=True)
    Gst.init(None)
    bus = dbus.SessionBus()
    dest = "org.freedesktop.portal.Desktop"
    base = "/org/freedesktop/portal/desktop"
    prefix = "org.freedesktop.portal."
    portal = dbus.Interface(
        bus.get_object(dest, base),
        prefix + ("GlobalShortcuts" if shortcut else "ScreenCast"),
    )

    def request(method, *args, **opts):
        token = "gw" + secrets.token_hex(12)
        path = (
            base
            + "/request/"
            + bus.get_unique_name()[1:].replace(".", "_")
            + "/"
            + token
        )
        loop = GLib.MainLoop()
        answer = []

        def got(code, result):
            answer.extend([int(code), result])
            loop.quit()

        listener = bus.add_signal_receiver(
            got,
            signal_name="Response",
            dbus_interface=prefix + "Request",
            bus_name=dest,
            path=path,
        )
        try:
            opts["handle_token"] = token
            if str(method(*args, dbus.Dictionary(opts, signature="sv"))) != path:
                raise RuntimeError("Unexpected consent handle")
            timer = GLib.timeout_add_seconds(90, lambda: loop.quit())
            if not answer:
                loop.run()
            if not answer:
                raise RuntimeError("Window selection timed out")
            GLib.source_remove(timer)
            if answer[0] != 0:
                raise RuntimeError("Window selection cancelled or denied")
            return answer[1]
        finally:
            listener.remove()

    handle = dbus.ObjectPath(
        request(
            portal.CreateSession, session_handle_token="gw" + secrets.token_hex(12)
        )["session_handle"]
    )
    session = dbus.Interface(bus.get_object(dest, handle), prefix + "Session")
    if shortcut:
        loop = GLib.MainLoop()
        name = "stop-glidewren"
        try:
            selected = request(
                portal.BindShortcuts,
                handle,
                dbus.Array(
                    [
                        (
                            name,
                            dbus.Dictionary(
                                {
                                    "description": "Stop GlideWren assistance",
                                    "preferred_trigger": "CTRL+ALT+Escape",
                                },
                                signature="sv",
                            ),
                        )
                    ],
                    signature="(sa{sv})",
                ),
                "",
            )
            trigger = next(
                (
                    str(props.get("trigger_description", ""))
                    for key, props in selected.get("shortcuts", [])
                    if key == name
                ),
                "",
            )
            if not trigger:
                raise RuntimeError("No stop shortcut was bound.")
            state = {"tested": False}

            def activate(session_id, identifier, *args):
                if session_id != handle or identifier != name:
                    return
                if state["tested"]:
                    loop.quit()
                else:
                    state["tested"] = True
                    print("ready", flush=True)

            portal.connect_to_signal("Activated", activate)
            portal.connect_to_signal(
                "ShortcutsChanged",
                lambda sid, *a: loop.quit() if sid == handle else None,
            )
            session.connect_to_signal("Closed", lambda *a: loop.quit())
            print("test " + trigger.replace("\n", " "), flush=True)
            GLib.timeout_add_seconds(120, lambda: loop.quit())
            loop.run()
        finally:
            try:
                session.Close()
            except dbus.DBusException:
                pass
        return
    pipeline = None
    fd = None
    try:
        request(
            portal.SelectSources,
            handle,
            types=dbus.UInt32(2),
            multiple=dbus.Boolean(False),
        )
        node = require_window(request(portal.Start, handle, "").get("streams", []))
        fd = portal.OpenPipeWireRemote(
            handle, dbus.Dictionary({}, signature="sv")
        ).take()
        pipeline = Gst.parse_launch(capture_pipeline(fd, node))
        sink = pipeline.get_by_name("frames")
        state = pipeline.set_state(Gst.State.PLAYING)
        if state == Gst.StateChangeReturn.FAILURE:
            raise RuntimeError("GStreamer could not start the PipeWire capture pipeline.")
        deadline = time.monotonic() + 12
        frames_seen = 0
        context = GLib.MainContext.default()
        closed = []
        session.connect_to_signal("Closed", lambda *args: closed.append(True))
        while not closed:
            while context.pending():
                context.iteration(False)
            sample = sink.emit("try-pull-sample", 150 * Gst.MSECOND)
            message = pipeline.get_bus().pop_filtered(
                Gst.MessageType.ERROR | Gst.MessageType.EOS
            )
            if message:
                if message.type == Gst.MessageType.ERROR:
                    error, debug = message.parse_error()
                    raise RuntimeError(
                        "GStreamer capture error: " + str(error)
                    )
                raise RuntimeError("The KDE window stream ended.")
            if not sample:
                if time.monotonic() > deadline:
                    if frames_seen:
                        # Static Wayland windows may stop producing frames.
                        # Keep the approved session alive for subsequent redraws.
                        deadline = time.monotonic() + 45
                        print("Capture idle; waiting for window redraw.", file=sys.stderr, flush=True)
                    else:
                        raise RuntimeError(
                            "Window capture stalled before first frame. Check PipeWire and KDE portal."
                        )
                continue
            data = sample.get_buffer()
            n = data.get_size()
            if not 0 < n < 10_000_000:
                continue
            buf = data.extract_dup(0, n)
            if not buf.startswith(b"\x89PNG"):
                continue
            if not send_frame(sys.stdout.buffer, buf):
                return
            frames_seen += 1
            deadline = time.monotonic() + 45
    finally:
        if pipeline is not None:
            pipeline.set_state(Gst.State.NULL)
        if fd is not None:
            os.close(fd)
        try:
            session.Close()
        except dbus.DBusException:
            pass


if __name__ == "__main__":
    try:
        capture(sys.argv[1:] == ["--shortcut"])
    except (RuntimeError, ImportError) as error:
        print(error, file=sys.stderr)
        sys.exit(1)
    except Exception:
        print(
            "KDE window sharing is unavailable. Check PipeWire and the KDE portal.",
            file=sys.stderr,
        )
        sys.exit(1)
