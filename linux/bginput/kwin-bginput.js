// kwin-bginput.js - loaded into KWin by background input (background_input.py) for as long as it
// runs, as the KWin script "alttabsucks-bginput". A Wayland client can't see other apps' windows or
// bring one forward; KWin can. This reports the window list (most recently used first) and every
// activation over D-Bus, and while a brief-switch routine runs, brings forward the window it asks
// for (it polls: a KWin script can call out over D-Bus but can't be called).

var SERVICE = "org.alttabsucks.BackgroundInput";
var PATH = "/org/alttabsucks/BackgroundInput/KWin";
var IFACE = "org.alttabsucks.BackgroundInputKWin";
var SELF_CLASS = "org.alttabsucks.backgroundinput";
var POLL_MS = 50;

function listed(w) {
    return w && w.normalWindow && !w.skipTaskbar && String(w.resourceClass || "").toLowerCase() !== SELF_CLASS;
}

function idOf(w) {
    return w ? String(w.internalId) : "";
}

function sendList() {
    var order = workspace.stackingOrder;  // bottom to top
    var list = [];
    for (var i = order.length - 1; i >= 0; i--) {
        var w = order[i];
        if (listed(w))
            list.push({ id: idOf(w), caption: String(w.caption || ""), resourceClass: String(w.resourceClass || ""),
                        pid: w.pid || 0, minimized: !!w.minimized });
    }
    callDBus(SERVICE, PATH, IFACE, "Windows", JSON.stringify(list), idOf(workspace.activeWindow));
}

function find(id) {
    var all = workspace.windowList();
    for (var i = 0; i < all.length; i++)
        if (idOf(all[i]) === id)
            return all[i];
    return null;
}

function poll() {
    callDBus(SERVICE, PATH, IFACE, "TakeRequest", function (req) {
        if (!req)
            return;
        var w = find(String(req));
        if (w) {
            if (w.minimized)
                w.minimized = false;
            workspace.activeWindow = w;
        }
        callDBus(SERVICE, PATH, IFACE, "Active", idOf(workspace.activeWindow));
    });
}

workspace.windowActivated.connect(function (w) {
    callDBus(SERVICE, PATH, IFACE, "Active", idOf(w));
    sendList();
});
workspace.windowAdded.connect(sendList);
workspace.windowRemoved.connect(sendList);
sendList();

var timer = new QTimer();
timer.interval = POLL_MS;
timer.timeout.connect(poll);
timer.start();
