import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import admin_menu_logic as L  # noqa: E402


def have(*programs):
    return lambda p: f"/usr/bin/{p}" if p in programs else None


EVERYTHING = have("plasma-discover", "systemsettings", "kinfocenter", "konsole", "partitionmanager",
                  "plasma-systemmonitor", "dolphin", "gdbus", "systemctl", "kjournaldbrowser")


class KeysTestCase(unittest.TestCase):
    def test_windows_letters(self):
        main = L.entries("main", EVERYTHING)
        self.assertEqual(L.action_for_key(main, "u"), L.POWER)
        self.assertEqual(L.action_for_key(main, "X") or "", "", "no entry")
        self.assertEqual(L.action_for_key(main, "E"), "fileExplorer", "either case")
        power = L.entries(L.POWER, EVERYTHING, can_hibernate=True)
        self.assertEqual([L.action_for_key(power, k) for k in "isuhr"],
                         ["signOut", "sleep", "shutDown", "hibernate", "restart"])

    def test_each_menu_has_unique_keys(self):
        for level in ("main", L.POWER):
            keys = [e[1] for e in L.entries(level, EVERYTHING, True) if e is not L.SEPARATOR]
            self.assertEqual(len(keys), len(set(keys)), level)

    def test_every_action_has_a_command(self):
        for e in L.MAIN + L.POWER_MENU:
            if e is not L.SEPARATOR and e[2] != L.POWER:
                self.assertIn(e[2], L.COMMANDS)


class AvailabilityTestCase(unittest.TestCase):
    def test_missing_programs_drop_entries(self):
        main = L.entries("main", have("konsole", "dolphin", "gdbus"))
        actions = [e[2] for e in main if e is not L.SEPARATOR]
        self.assertIn("eventViewer", actions, "falls back to journalctl in Konsole")
        self.assertNotIn("diskManagement", actions)
        self.assertNotIn("installedApps", actions)
        self.assertIn(L.POWER, actions)

    def test_separators_never_doubled_or_at_the_ends(self):
        main = L.entries("main", have("gdbus"))  # only the D-Bus entries: search, run, desktop, power
        self.assertIsNot(main[0], L.SEPARATOR)
        self.assertIsNot(main[-1], L.SEPARATOR)
        self.assertFalse(any(a is L.SEPARATOR and b is L.SEPARATOR for a, b in zip(main, main[1:])))

    def test_hibernate_only_where_it_works(self):
        self.assertIsNone(L.action_for_key(L.entries(L.POWER, EVERYTHING, False), "h"))
        self.assertTrue(L.can_hibernate_answer("('yes',)"))
        self.assertTrue(L.can_hibernate_answer("('challenge',)"))
        self.assertFalse(L.can_hibernate_answer("('na',)"))
        self.assertFalse(L.can_hibernate_answer(""))

    def test_command_fallbacks(self):
        self.assertEqual(L.command_for("eventViewer", EVERYTHING), ["kjournaldbrowser"])
        self.assertEqual(L.command_for("eventViewer", have("konsole")), ["konsole", "-e", "journalctl", "-b", "-e"])
        self.assertIsNone(L.command_for("diskManagement", have()))

    def test_power_commands_are_plasmas(self):
        self.assertIn("org.kde.Shutdown.logout", L.command_for("signOut", EVERYTHING))
        self.assertIn("org.kde.Shutdown.logoutAndShutdown", L.command_for("shutDown", EVERYTHING))
        self.assertIn("org.kde.Shutdown.logoutAndReboot", L.command_for("restart", EVERYTHING))
        self.assertEqual(L.command_for("sleep", EVERYTHING), ["systemctl", "suspend"])


class MarkupTestCase(unittest.TestCase):
    def test_underline(self):
        self.assertEqual(L.markup("Sh_ut down", "u"), ("Sh<u>u</u>t down", ""))
        self.assertEqual(L.markup("Terminal (_Admin)", "a"), ("Terminal (<u>A</u>dmin)", ""))

    def test_key_beside_when_not_in_label(self):
        self.assertEqual(L.markup("Installed apps", "f"), ("Installed apps", "F"))
        self.assertEqual(L.markup("S_ign out", "i"), ("S<u>i</u>gn out", ""))

    def test_escaped(self):
        self.assertEqual(L.markup("A & _B", "b")[0], "A &amp; <u>B</u>")


if __name__ == "__main__":
    unittest.main()
