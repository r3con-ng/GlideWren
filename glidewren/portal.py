"""Capture only the window picked in the system dialog. Dedicated subprocess."""

import os
import sys
import time
import secrets
import struct


def require_window(streams):
    if len(streams) != 1 or int(streams[0][1].get("source_type", 0)) != 2:
        raise RuntimeError(
            "The portal did not identify a single window. Sharing stopped."
        )
    return int(streams[0][0])


def capture():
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
    portal = dbus.Interface(bus.get_object(dest, base), prefix + "ScreenCast")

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
        pipeline = Gst.parse_launch(
            f"pipewiresrc fd={fd} path={node} do-timestamp=true ! queue leaky=downstream max-size-buffers=1 ! videoconvert ! videoscale ! video/x-raw,format=RGB,width=(int)[1,1600],height=(int)[1,1200],pixel-aspect-ratio=1/1 ! pngenc ! appsink name=frames emit-signals=false max-buffers=1 drop=true sync=false"
        )
        sink = pipeline.get_by_name("frames")
        pipeline.set_state(Gst.State.PLAYING)
        deadline = time.monotonic() + 5
        context = GLib.MainContext.default()
        closed = []
        session.connect_to_signal("Closed", lambda *args: closed.append(True))
        while not closed:
            while context.pending():
                context.iteration(False)
            sample = sink.emit("try-pull-sample", 150 * Gst.MSECOND)
            if pipeline.get_bus().pop_filtered(
                Gst.MessageType.ERROR | Gst.MessageType.EOS
            ):
                raise RuntimeError(
                    "The portal stream stopped or returned an unsupported buffer."
                )
            if not sample:
                if time.monotonic() > deadline:
                    raise RuntimeError(
                        "No readable window image. Select the window again."
                    )
                continue
            data = sample.get_buffer()
            n = data.get_size()
            if not 0 < n < 10_000_000:
                continue
            buf = data.extract_dup(0, n)
            if not buf.startswith(b"\x89PNG"):
                continue
            sys.stdout.buffer.write(struct.pack("!I", n) + buf)
            sys.stdout.buffer.flush()
            deadline = time.monotonic() + 45
            time.sleep(0.32)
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
        capture()
    except (RuntimeError, ImportError) as error:
        print(error, file=sys.stderr)
        sys.exit(1)
    except Exception:
        print(
            "KDE window sharing is unavailable. Check PipeWire and the KDE portal.",
            file=sys.stderr,
        )
        sys.exit(1)
