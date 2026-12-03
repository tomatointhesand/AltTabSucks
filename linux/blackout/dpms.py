#!/usr/bin/env python3
"""
Per-monitor power for screen blackout: puts chosen monitors to sleep (or wakes them) through KWin's
org_kde_kwin_dpms protocol. kscreen-doctor --dpms only switches every monitor at once; the protocol
itself is per wl_output. A small Wayland client of its own (libwayland-client through ctypes, no
extra packages), connected only for the call. KWin keeps the state after it disconnects, and wakes
every sleeping monitor on the next real key press or mouse move.

  dpms.py show                  each monitor's connector and DPMS mode
  dpms.py off|on CONNECTOR...   e.g. dpms.py off DP-4 HDMI-A-2
"""

import ctypes
import ctypes.util
import sys

MODES = {0: "on", 1: "standby", 2: "suspend", 3: "off"}
MODE_ON, MODE_OFF = 0, 3


class _Message(ctypes.Structure):
    _fields_ = [("name", ctypes.c_char_p), ("signature", ctypes.c_char_p), ("types", ctypes.c_void_p)]


class _Interface(ctypes.Structure):
    _fields_ = [("name", ctypes.c_char_p), ("version", ctypes.c_int),
                ("method_count", ctypes.c_int), ("methods", ctypes.POINTER(_Message)),
                ("event_count", ctypes.c_int), ("events", ctypes.POINTER(_Message))]


V, P, U, I, S = ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int32, ctypes.c_char_p
_GLOBAL = ctypes.CFUNCTYPE(None, V, P, U, S, U)
_GLOBAL_REMOVE = ctypes.CFUNCTYPE(None, V, P, U)
_GEOMETRY = ctypes.CFUNCTYPE(None, V, P, I, I, I, I, I, S, S, I)
_MODE = ctypes.CFUNCTYPE(None, V, P, U, I, I, I)
_DONE = ctypes.CFUNCTYPE(None, V, P)
_SCALE = ctypes.CFUNCTYPE(None, V, P, I)
_STRING = ctypes.CFUNCTYPE(None, V, P, S)
_UINT = ctypes.CFUNCTYPE(None, V, P, U)


class _RegistryListener(ctypes.Structure):
    _fields_ = [("global_", _GLOBAL), ("global_remove", _GLOBAL_REMOVE)]


class _OutputListener(ctypes.Structure):
    _fields_ = [("geometry", _GEOMETRY), ("mode", _MODE), ("done", _DONE), ("scale", _SCALE),
                ("name", _STRING), ("description", _STRING)]


class _DpmsListener(ctypes.Structure):
    _fields_ = [("supported", _UINT), ("mode", _UINT), ("done", _DONE)]


class Dpms:
    """One connection: the monitors by connector, and setting each one's power."""

    def __init__(self):
        lib = ctypes.CDLL(ctypes.util.find_library("wayland-client") or "libwayland-client.so.0")
        self.lib = lib
        lib.wl_display_connect.restype = V
        lib.wl_display_connect.argtypes = [S]
        lib.wl_proxy_marshal_flags.restype = V
        lib.wl_proxy_add_listener.argtypes = [V, V, V]
        lib.wl_display_roundtrip.argtypes = [V]
        lib.wl_display_disconnect.argtypes = [V]
        self.keep = []  # ctypes objects whose memory libwayland points at
        self.display = lib.wl_display_connect(None)
        if not self.display:
            raise OSError("can't connect to the Wayland display")
        registry_iface = ctypes.addressof(ctypes.c_void_p.in_dll(lib, "wl_registry_interface"))
        self.output_iface = ctypes.addressof(ctypes.c_void_p.in_dll(lib, "wl_output_interface"))

        # org_kde_kwin_dpms: requests set(uint mode), release; events supported, mode, done
        dpms_methods = (_Message * 2)(_Message(b"set", b"u", None), _Message(b"release", b"", None))
        dpms_events = (_Message * 3)(_Message(b"supported", b"u", None), _Message(b"mode", b"u", None),
                                     _Message(b"done", b"", None))
        self.dpms_iface = _Interface(b"org_kde_kwin_dpms", 1, 2, dpms_methods, 3, dpms_events)
        get_types = (ctypes.c_void_p * 2)(ctypes.addressof(self.dpms_iface), self.output_iface)
        manager_methods = (_Message * 1)(_Message(b"get", b"no", ctypes.cast(get_types, ctypes.c_void_p)))
        self.manager_iface = _Interface(b"org_kde_kwin_dpms_manager", 1, 1, manager_methods, 0, None)
        self.keep += [dpms_methods, dpms_events, get_types, manager_methods]

        found = {"outputs": [], "manager": None}

        def on_global(_d, _r, name, interface, version):
            if interface == b"wl_output":
                found["outputs"].append((name, version))
            elif interface == b"org_kde_kwin_dpms_manager":
                found["manager"] = (name, version)

        reg_listener = _RegistryListener(_GLOBAL(on_global), _GLOBAL_REMOVE(lambda *a: None))
        self.keep.append(reg_listener)
        self.registry = self._marshal(self.display, 1, registry_iface, 1, None)  # wl_display.get_registry
        lib.wl_proxy_add_listener(self.registry, ctypes.addressof(reg_listener), None)
        lib.wl_display_roundtrip(self.display)
        if not found["manager"]:
            raise OSError("the compositor doesn't offer org_kde_kwin_dpms (KWin's per-monitor power)")

        self.outputs = {}  # connector -> wl_output proxy
        for name, version in found["outputs"]:
            v = min(4, version)
            proxy = self._bind(name, self.output_iface, b"wl_output", v)
            info = {"proxy": proxy}

            def on_name(_d, _o, s, info=info):
                info["name"] = s.decode()

            listener = _OutputListener(_GEOMETRY(lambda *a: None), _MODE(lambda *a: None), _DONE(lambda *a: None),
                                       _SCALE(lambda *a: None), _STRING(on_name), _STRING(lambda *a: None))
            self.keep += [listener, on_name]
            lib.wl_proxy_add_listener(proxy, ctypes.addressof(listener), None)
            found.setdefault("infos", []).append(info)
        self.manager = self._bind(found["manager"][0], ctypes.addressof(self.manager_iface),
                                  b"org_kde_kwin_dpms_manager", 1)
        lib.wl_display_roundtrip(self.display)
        for info in found.get("infos", []):
            if info.get("name"):
                self.outputs[info["name"]] = info["proxy"]

    def _marshal(self, proxy, opcode, iface, version, *args):
        typed = []
        for a in args:  # ints are protocol uints; pass pointers as ctypes.c_void_p
            if isinstance(a, ctypes._SimpleCData):
                typed.append(a)
            elif isinstance(a, bytes):
                typed.append(ctypes.c_char_p(a))
            elif isinstance(a, int):
                typed.append(ctypes.c_uint32(a))
            else:
                typed.append(ctypes.c_void_p(a))
        return self.lib.wl_proxy_marshal_flags(ctypes.c_void_p(proxy), ctypes.c_uint32(opcode),
                                               ctypes.c_void_p(iface), ctypes.c_uint32(version), ctypes.c_uint32(0), *typed)

    def _bind(self, name, iface, iface_name, version):
        # wl_registry.bind is opcode 0: (name, interface name, version, new_id)
        return self._marshal(self.registry, 0, iface, version, name, iface_name, version, None)

    def _dpms_for(self, connector):
        output = self.outputs[connector]
        state = {"supported": None, "mode": None}

        def supported(_d, _p, v):
            state["supported"] = bool(v)

        def mode(_d, _p, v):
            state["mode"] = v

        listener = _DpmsListener(_UINT(supported), _UINT(mode), _DONE(lambda *a: None))
        self.keep += [listener]
        dpms = self._marshal(self.manager, 0, ctypes.addressof(self.dpms_iface), 1, None, ctypes.c_void_p(output))
        self.lib.wl_proxy_add_listener(dpms, ctypes.addressof(listener), None)
        self.lib.wl_display_roundtrip(self.display)
        return dpms, state

    def show(self) -> dict:
        """{connector: mode name, or "unsupported"}"""
        out = {}
        for c in sorted(self.outputs):
            dpms, state = self._dpms_for(c)
            out[c] = MODES.get(state["mode"], "?") if state["supported"] else "unsupported"
            self._marshal(dpms, 1, None, 1)  # release
        return out

    def set(self, connectors, on: bool) -> dict:
        """Switch these monitors on or off. Returns {connector: True, or why not}."""
        result = {}
        for c in connectors:
            if c not in self.outputs:
                result[c] = "no such monitor"
                continue
            dpms, state = self._dpms_for(c)
            if state["supported"]:
                self._marshal(dpms, 0, None, 1, MODE_ON if on else MODE_OFF)  # set
                result[c] = True
            else:
                result[c] = "this monitor can't be put to sleep"
            self._marshal(dpms, 1, None, 1)  # release
        self.lib.wl_display_roundtrip(self.display)
        return result

    def close(self):
        if self.display:
            self.lib.wl_display_disconnect(self.display)
            self.display = None


def main(argv):
    if not argv or argv[0] not in ("show", "on", "off"):
        print(__doc__.strip().split("\n\n")[-1])
        return 2
    d = Dpms()
    try:
        if argv[0] == "show":
            for c, m in d.show().items():
                print(f"{c}\t{m}")
        else:
            for c, r in d.set(argv[1:], argv[0] == "on").items():
                print(f"{c}\t{'ok' if r is True else r}")
    finally:
        d.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
