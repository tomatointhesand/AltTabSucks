"""Unit tests for the pure helpers in dbus_bridge.py. Only those are tested here — the Bridge
class itself needs a live D-Bus session bus (dbus.service.Object.__init__ requires a real
bus_name) so it's exercised live rather than under this suite; see the porting checklist."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dbus_bridge import (  # noqa: E402
    dolphin_window_paths, folder_action, merge_resource_class_names, normalize_resource_classes, resolve_folder,
    scoped_argv, url_matches_pattern, background_input_autostart,
)


class TestFolders(unittest.TestCase):
    def test_resolve_folder_expands_home_and_drops_the_trailing_slash(self):
        self.assertEqual(resolve_folder("~/Downloads/"), os.path.join(os.path.expanduser("~"), "Downloads"))
        self.assertEqual(resolve_folder(" /tmp/x/ "), "/tmp/x")

    def test_dolphin_window_paths(self):
        xml = '<node><interface name="x"/><node name="Dolphin_1"/><node name="Dolphin_2"/><node name="other"/></node>'
        self.assertEqual(dolphin_window_paths(xml), ["/dolphin/Dolphin_1", "/dolphin/Dolphin_2"])

    def test_folder_action(self):
        self.assertEqual(folder_action(1234, 0, 100.0), "activate")
        self.assertEqual(folder_action(0, 0, 100.0), "launch")
        self.assertEqual(folder_action(0, 99.0, 100.0), "wait")    # a launch still in flight
        self.assertEqual(folder_action(0, 90.0, 100.0), "launch")  # long enough ago: it didn't open


class TestScopedArgv(unittest.TestCase):
    """Apps launched by the server must not live in its cgroup, or restarting the server kills
    them (it crashed VS Code: its Electron helpers stayed in alttabsucks-server.service)."""

    def test_wraps_in_its_own_user_scope(self):
        argv = scoped_argv(["/usr/bin/code-oss", "--new-window"], systemd_run="sh")
        self.assertTrue(argv[0].endswith("/sh"))
        self.assertEqual(argv[1:6], ["--user", "--scope", "--quiet", "--collect", "--slice=app.slice"])
        self.assertRegex(argv[6], r"^--unit=app-alttabsucks-code-oss-[0-9a-f]{8}$")
        self.assertEqual(argv[7:], ["--", "/usr/bin/code-oss", "--new-window"])

    def test_unit_name_is_sanitized(self):
        argv = scoped_argv(["/opt/My App/run me!"], systemd_run="sh")
        self.assertRegex(argv[6], r"^--unit=app-alttabsucks-run_me_-[0-9a-f]{8}$")

    def test_unchanged_without_systemd_run(self):
        self.assertEqual(scoped_argv(["kate"], systemd_run="no-such-binary-xyz"), ["kate"])


class TestUrlMatchesPattern(unittest.TestCase):
    # ---- the reported bug: subdomain must not be swallowed --------------------------------
    def test_bare_domain_does_not_match_subdomain(self):
        self.assertFalse(url_matches_pattern("https://music.youtube.com/watch", "youtube.com"))

    def test_subdomain_pattern_matches_its_own_subdomain(self):
        self.assertTrue(url_matches_pattern("https://music.youtube.com/watch", "music.youtube.com"))

    def test_background_input_autostart(self):
        import json, tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "background-input.json"
            self.assertEqual(background_input_autostart(p, "starcitizen.exe"), "", "no settings yet")
            p.write_text(json.dumps({"routines": [{"name": "Look around"}], "autoStart": {"starcitizen.exe": "Look around",
                                                                                          "kate": "Deleted routine"}}))
            self.assertEqual(background_input_autostart(p, "StarCitizen.exe"), "Look around", "any case")
            self.assertEqual(background_input_autostart(p, "org.kde.konsole"), "")
            self.assertEqual(background_input_autostart(p, "kate"), "", "a routine that's gone")
            self.assertEqual(background_input_autostart(p, ""), "")
            p.write_text("not json")
            self.assertEqual(background_input_autostart(p, "starcitizen.exe"), "")

    def test_trailing_slash_on_the_pattern(self):
        # The extension reports a site's root page with no trailing slash.
        self.assertTrue(url_matches_pattern("http://localhost:8081", "http://localhost:8081/"))
        self.assertTrue(url_matches_pattern("http://localhost:8081/grafana", "localhost:8081/"))
        self.assertTrue(url_matches_pattern("https://www.google.com/maps", "google.com/maps/"))
        self.assertFalse(url_matches_pattern("http://localhost:8082", "localhost:8081/"))
        self.assertFalse(url_matches_pattern("http://localhost:8081", "/"))

    def test_subdomain_pattern_does_not_match_bare_domain(self):
        self.assertFalse(url_matches_pattern("https://youtube.com/watch", "music.youtube.com"))

    # ---- www. tolerance ---------------------------------------------------------------------
    def test_www_prefix_is_tolerated(self):
        self.assertTrue(url_matches_pattern("https://www.youtube.com/watch", "youtube.com"))

    def test_bare_domain_matches_bare_domain(self):
        self.assertTrue(url_matches_pattern("https://youtube.com/watch", "youtube.com"))

    # ---- boundary after the pattern --------------------------------------------------------
    def test_unrelated_domain_with_pattern_as_prefix_does_not_match(self):
        self.assertFalse(url_matches_pattern("https://youtube.company.com/x", "youtube.com"))

    def test_exact_match_with_no_path(self):
        self.assertTrue(url_matches_pattern("https://youtube.com", "youtube.com"))

    def test_port_boundary_matches(self):
        self.assertTrue(url_matches_pattern("http://localhost:9876/hotkeys-ui", "localhost:9876/hotkeys-ui"))

    def test_query_boundary_matches(self):
        self.assertTrue(url_matches_pattern("https://youtube.com?v=1", "youtube.com"))

    # ---- path-scoped patterns, mirroring hotkeys.js's "google.com/maps" -------------------
    def test_path_scoped_pattern_matches(self):
        self.assertTrue(url_matches_pattern("https://www.google.com/maps/@1,2,3z", "google.com/maps"))

    def test_path_scoped_pattern_does_not_match_other_path(self):
        self.assertFalse(url_matches_pattern("https://www.google.com/search?q=x", "google.com/maps"))

    # ---- misc -------------------------------------------------------------------------------
    def test_missing_url_does_not_match(self):
        self.assertFalse(url_matches_pattern(None, "youtube.com"))

    def test_pattern_with_scheme_still_matches(self):
        self.assertTrue(url_matches_pattern("https://music.youtube.com/watch", "https://music.youtube.com"))


class TestNormalizeResourceClasses(unittest.TestCase):
    def test_dedupes(self):
        self.assertEqual(normalize_resource_classes(["kate", "kate", "discord"]), ["discord", "kate"])

    def test_sorts(self):
        self.assertEqual(normalize_resource_classes(["vscode", "brave-browser"]), ["brave-browser", "vscode"])

    def test_drops_empty_and_none(self):
        self.assertEqual(normalize_resource_classes(["kate", "", None, "discord"]), ["discord", "kate"])

    def test_empty_input(self):
        self.assertEqual(normalize_resource_classes([]), [])

    def test_coerces_to_str(self):
        # D-Bus marshals array-of-string args as dbus.String, not plain str — a real
        # dbus.service.method call passes those here rather than bare Python strings.
        self.assertEqual(normalize_resource_classes(["kate"]), ["kate"])
        self.assertIsInstance(normalize_resource_classes(["kate"])[0], str)


class TestMergeResourceClassNames(unittest.TestCase):
    # ---- the reported bug: resourceClass and resourceName can differ completely ---------------
    def test_pairs_positionally(self):
        self.assertEqual(
            merge_resource_class_names(["com.shellyorg.shelly", "org.kde.kate"], ["shelly-ui", "kate"]),
            {"com.shellyorg.shelly": "shelly-ui", "org.kde.kate": "kate"},
        )

    def test_missing_name_defaults_empty_string(self):
        # resource_names shorter than resource_classes (e.g. a future push that only ever sends
        # resourceClass) shouldn't IndexError.
        self.assertEqual(merge_resource_class_names(["kate"], []), {"kate": ""})

    def test_drops_empty_resource_class(self):
        self.assertEqual(merge_resource_class_names(["", "kate"], ["ignored", "kate"]), {"kate": "kate"})

    def test_first_name_wins_on_duplicate_resource_class(self):
        self.assertEqual(merge_resource_class_names(["kate", "kate"], ["first", "second"]), {"kate": "first"})

    def test_empty_input(self):
        self.assertEqual(merge_resource_class_names([], []), {})

    def test_coerces_to_str(self):
        # Same D-Bus marshaling note as normalize_resource_classes above.
        result = merge_resource_class_names(["kate"], ["shelly-ui"])
        self.assertIsInstance(list(result.keys())[0], str)
        self.assertIsInstance(list(result.values())[0], str)


if __name__ == "__main__":
    unittest.main()
