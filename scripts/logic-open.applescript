-- Minimal Cocoa Apple Event helper for Logic Pro 13.0.1.
-- Logic Pro has NSAppleScriptEnabled=True but NO .sdef scripting dictionary.
-- Use this script strictly for process lifecycle (activate / open .logicx or .mid).
-- Never use it to quit Logic Pro or mutate project internals.

on run argv
	if (count of argv) is greater than 0 then
		set targetPath to item 1 of argv
		if targetPath does not start with "/" then
			error "logic-open.applescript requires an absolute POSIX path, got: " & targetPath
		end if
		set targetFile to POSIX file targetPath
		tell application id "com.apple.logic10"
			open targetFile
			activate
		end tell
	else
		tell application id "com.apple.logic10"
			activate
		end tell
	end if
end run
