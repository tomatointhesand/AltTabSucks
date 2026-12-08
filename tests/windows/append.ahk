; append.ahk - FileAppend for the e2e drivers' result files, which tests/windows/e2e.ps1 reads
; while the driver is still writing (polling for its last line): a read at the same moment makes
; the append fail with "being used by another process", which would stop the driver behind an
; error dialog. So it retries, for up to ~2 s.
#Requires AutoHotkey v2.0

AppendSafely(text, file) {
    loop 40 {
        try {
            FileAppend(text, file, "UTF-8-RAW")
            return
        } catch as e {
            if A_Index = 40
                throw e
            Sleep(50)
        }
    }
}
