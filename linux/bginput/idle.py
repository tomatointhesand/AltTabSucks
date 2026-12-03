"""
Whether you've left the keyboard and mouse alone for a while, for background input's brief switch
(it only takes the screen for a moment once you have, so nothing you type lands in the game).
Plasma's org.freedesktop.ScreenSaver GetSessionIdleTime says "not supported", so this asks the
compositor directly through the Wayland protocol ext-idle-notify-v1: a small client of its own
(libwayland-client through ctypes, no extra packages) on its own connection and thread.

Version 2's get_input_idle_notification is used where offered: it ignores idle inhibitors (a video
playing keeps the session "busy", but you're still not typing).
"""

import ctypes
import ctypes.util
import threading
import time


class _Message(ctypes.Structure):
    _fields_ = [("name", ctypes.c_char_p), ("signature", ctypes.c_char_p), ("types", ctypes.c_void_p)]


class _Interface(ctypes.Structure):
    pass


_Interface._fields_ = [("name", ctypes.c_char_p), ("version", ctypes.c_int),
                       ("method_count", ctypes.c_int), ("methods", ctypes.POINTER(_Message)),
                       ("event_count", ctypes.c_int), ("events", ctypes.POINTER(_Message))]

_GLOBAL = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_char_p, ctypes.c_uint32)
_GLOBAL_REMOVE = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32)
_EVENT = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p)


class _RegistryListener(ctypes.Structure):
    _fields_ = [("global_", _GLOBAL), ("global_remove", _GLOBAL_REMOVE)]


class _NotificationListener(ctypes.Structure):
    _fields_ = [("idled", _EVENT), ("resumed", _EVENT)]


class IdleWatch:
    """idle_ms(): how long you've been idle, counted from timeout_ms before the compositor said so
    (0 while you're active). The watch only knows "idle for at least timeout_ms" or not."""

    def __init__(self, timeout_ms: int):
        self.timeout_ms = timeout_ms
        self.idle_since = None
        self.error = ""
        self._ready = threading.Event()
        threading.Thread(target=self._run, daemon=True).start()
        self._ready.wait(2)

    def idle_ms(self) -> float:
        if self.error:
            return float("inf")  # no idle information: don't hold the routine back forever
        since = self.idle_since
        return 0.0 if since is None else (time.monotonic() - since) * 1000

    def _run(self):
        try:
            self._connect_and_dispatch()
        except Exception as e:  # noqa: BLE001 - reported, the routine then runs without the wait
            self.error = str(e)
            self._ready.set()

    def _connect_and_dispatch(self):
        lib = ctypes.CDLL(ctypes.util.find_library("wayland-client") or "libwayland-client.so.0")
        lib.wl_display_connect.restype = ctypes.c_void_p
        lib.wl_display_connect.argtypes = [ctypes.c_char_p]
        lib.wl_proxy_marshal_flags.restype = ctypes.c_void_p
        lib.wl_proxy_add_listener.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
        lib.wl_display_roundtrip.argtypes = [ctypes.c_void_p]
        lib.wl_display_dispatch.argtypes = [ctypes.c_void_p]
        registry_iface = ctypes.c_void_p.in_dll(lib, "wl_registry_interface")
        seat_iface = ctypes.addressof(ctypes.c_void_p.in_dll(lib, "wl_seat_interface"))
        registry_iface = ctypes.addressof(registry_iface)

        display = lib.wl_display_connect(None)
        if not display:
            raise OSError("can't connect to the Wayland display")

        # ext_idle_notification_v1: requests destroy; events idled, resumed
        self._noti_events = (_Message * 2)(_Message(b"idled", b"", None), _Message(b"resumed", b"", None))
        self._noti_methods = (_Message * 1)(_Message(b"destroy", b"", None))
        noti_iface = _Interface(b"ext_idle_notification_v1", 2, 1, self._noti_methods, 2, self._noti_events)
        self._noti_iface = noti_iface
        types = (ctypes.c_void_p * 3)(ctypes.addressof(noti_iface), None, seat_iface)
        self._types = types
        # ext_idle_notifier_v1: destroy, get_idle_notification(new_id, uint, object), get_input_idle_notification (v2)
        self._notifier_methods = (_Message * 3)(
            _Message(b"destroy", b"", None),
            _Message(b"get_idle_notification", b"nuo", ctypes.cast(types, ctypes.c_void_p)),
            _Message(b"get_input_idle_notification", b"2nuo", ctypes.cast(types, ctypes.c_void_p)))
        notifier_iface = _Interface(b"ext_idle_notifier_v1", 2, 3, self._notifier_methods, 0, None)
        self._notifier_iface = notifier_iface

        found = {}

        def on_global(_data, _registry, name, interface, version):
            if interface in (b"wl_seat", b"ext_idle_notifier_v1") and interface not in found:
                found[interface] = (name, version)

        self._registry_listener = _RegistryListener(_GLOBAL(on_global), _GLOBAL_REMOVE(lambda *a: None))
        # wl_display.get_registry is opcode 1
        registry = lib.wl_proxy_marshal_flags(ctypes.c_void_p(display), ctypes.c_uint32(1), ctypes.c_void_p(registry_iface),
                                              ctypes.c_uint32(1), ctypes.c_uint32(0), ctypes.c_void_p(None))
        lib.wl_proxy_add_listener(registry, ctypes.addressof(self._registry_listener), None)
        lib.wl_display_roundtrip(display)
        if b"ext_idle_notifier_v1" not in found or b"wl_seat" not in found:
            raise OSError("the compositor doesn't offer ext-idle-notify")

        def bind(name_ver, iface_ptr, iface_name, version):
            # wl_registry.bind is opcode 0: (name, interface name, version, new_id)
            return lib.wl_proxy_marshal_flags(
                ctypes.c_void_p(registry), ctypes.c_uint32(0), ctypes.c_void_p(iface_ptr), ctypes.c_uint32(version),
                ctypes.c_uint32(0), ctypes.c_uint32(name_ver[0]), ctypes.c_char_p(iface_name),
                ctypes.c_uint32(version), ctypes.c_void_p(None))

        seat = bind(found[b"wl_seat"], seat_iface, b"wl_seat", 1)
        version = min(2, found[b"ext_idle_notifier_v1"][1])
        notifier = bind(found[b"ext_idle_notifier_v1"], ctypes.addressof(notifier_iface), b"ext_idle_notifier_v1", version)
        opcode = 2 if version >= 2 else 1
        notification = lib.wl_proxy_marshal_flags(
            ctypes.c_void_p(notifier), ctypes.c_uint32(opcode), ctypes.c_void_p(ctypes.addressof(noti_iface)),
            ctypes.c_uint32(version), ctypes.c_uint32(0), ctypes.c_void_p(None), ctypes.c_uint32(self.timeout_ms),
            ctypes.c_void_p(seat))

        def idled(_data, _proxy):
            self.idle_since = time.monotonic() - self.timeout_ms / 1000

        def resumed(_data, _proxy):
            self.idle_since = None

        self._noti_listener = _NotificationListener(_EVENT(idled), _EVENT(resumed))
        lib.wl_proxy_add_listener(notification, ctypes.addressof(self._noti_listener), None)
        lib.wl_display_roundtrip(display)
        self._ready.set()
        while lib.wl_display_dispatch(display) != -1:
            pass
        self.error = "lost the Wayland connection"
