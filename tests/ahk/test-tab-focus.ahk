; test-tab-focus.ahk - tests for lib/tab-focus-logic.ahk: reading GET /findtab's lines, and telling
; which browser window shows the tab a tab focus hotkey switched to (where its toast goes).

#Requires AutoHotkey v2.0
#NoTrayIcon
#Include %A_ScriptDir%\assert.ahk
#Include %A_ScriptDir%\..\..\lib\tab-focus-logic.ahk

t := _ParseFindTabLine("12|345|Inbox (3) - you@example.com")
AssertEq(t.windowId, 12, "the window id")
AssertEq(t.tabId, 345, "the tab id")
AssertEq(t.title, "Inbox (3) - you@example.com", "the title")
AssertEq(t.key, "12|345", "the key: window and tab")
AssertEq(_ParseFindTabLine("1|2|Work | Mail").title, "Work | Mail", "a | in the title stays in it")
AssertEq(_ParseFindTabLine("1|2|").title, "", "a tab with no title")
AssertEq(_ParseFindTabLine("1|2").title, "", "a line from an older server, with no title")
AssertEq(_ParseFindTabLine("1|2").tabId, 2, "  ...still has the tab id")

AssertEq(_WindowShowsTab("Inbox (3) - Profile 1 - Microsoft​ Edge", "Inbox (3)"), true, "Edge's window title")
AssertEq(_WindowShowsTab("Inbox (3) and 4 more pages - Profile 1 - Microsoft​ Edge", "Inbox (3)"), true, "  ...with other tabs in the window")
AssertEq(_WindowShowsTab("Inbox (3) — Mozilla Firefox", "Inbox (3)"), true, "Firefox's")
AssertEq(_WindowShowsTab("GitHub - Profile 1 - Microsoft​ Edge", "Inbox (3)"), false, "another tab in front")
AssertEq(_WindowShowsTab("inbox (3) - Profile 1 - Microsoft​ Edge", "Inbox (3)"), false, "case counts")
AssertEq(_WindowShowsTab("Inbox - Profile 1 - Microsoft​ Edge", "Inbox (3)"), false, "only part of the title")
AssertEq(_WindowShowsTab("GitHub - Microsoft​ Edge", ""), true, "no title to go by: any window")

AssertDone()
