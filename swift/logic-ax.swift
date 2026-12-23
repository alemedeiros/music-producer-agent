import AppKit
import ApplicationServices
import CoreGraphics
import Foundation

// MARK: - Constants

let logicBundleID = "com.apple.logic10"
let logicDefaultAppPath = "/Applications/Logic Pro.app"
let tccRemediation = "System Settings > Privacy & Security > Accessibility: grant access to your terminal or the stable built logic-ax binary (avoid ephemeral temp paths; ad-hoc recompiles invalidate TCC grants). For Apple Events / open helpers, also allow Logic Pro and System Events under System Settings > Privacy & Security > Automation."

// MARK: - Codable Models

struct PermissionsReport: Codable, Sendable {
    let accessibility_trusted: Bool
    let post_event_access: Bool
    let logic_running: Bool
    let logic_pid: Int32?
    let logic_bundle_id: String
    let logic_version: String?
    let remediation: String

    enum CodingKeys: String, CodingKey {
        case accessibility_trusted, post_event_access, logic_running
        case logic_pid, logic_bundle_id, logic_version, remediation
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(accessibility_trusted, forKey: .accessibility_trusted)
        try c.encode(post_event_access, forKey: .post_event_access)
        try c.encode(logic_running, forKey: .logic_running)
        if let logic_pid { try c.encode(logic_pid, forKey: .logic_pid) } else { try c.encodeNil(forKey: .logic_pid) }
        try c.encode(logic_bundle_id, forKey: .logic_bundle_id)
        if let logic_version { try c.encode(logic_version, forKey: .logic_version) } else { try c.encodeNil(forKey: .logic_version) }
        try c.encode(remediation, forKey: .remediation)
    }
}

struct AXErrorPayload: Codable, Sendable {
    let error: String
    let message: String
    let accessibility_trusted: Bool
    let post_event_access: Bool
    let remediation: String
}

struct WindowSummary: Codable, Sendable {
    let title: String
    let role: String
    let subrole: String
    let x: Double
    let y: Double
    let width: Double
    let height: Double
}

struct UIInspection: Codable, Sendable {
    let logic_running: Bool
    let logic_pid: Int32
    let logic_version: String?
    let windows: [WindowSummary]
    let menus: [String]
    let track_hints: [String]
}

struct StepSpec {
    let index: Int
    let action: String
    let method: String
    let description: String
    let params: [String: Any]
}

struct PlannedStepOutput: Codable, Sendable {
    let index: Int
    let action: String
    let method: String
    let description: String
    let status: String
    let detail: String?
}

struct DryRunResponse: Codable, Sendable {
    let dry_run: Bool
    let plan_path: String
    let step_count: Int
    let steps: [PlannedStepOutput]
    let accessibility_trusted: Bool
    let post_event_access: Bool
}

struct ExecuteResponse: Codable, Sendable {
    let ok: Bool
    let executed: Bool
    let plan_path: String
    let step_count: Int
    let results: [PlannedStepOutput]
    let error: String?
}

// MARK: - JSON & CLI Helpers

func emitJSON<T: Encodable>(_ value: T, exitCode: Int32 = 0) -> Never {
    let encoder = JSONEncoder()
    encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
    do {
        let data = try encoder.encode(value)
        if let text = String(data: data, encoding: .utf8) {
            print(text)
        }
    } catch {
        print("{\"error\":\"json_encode_failed\"}")
        exit(1)
    }
    exit(exitCode)
}

func checkAccessibilityTrusted() -> Bool {
    let opts = ["AXTrustedCheckOptionPrompt": false] as CFDictionary
    return AXIsProcessTrustedWithOptions(opts) && AXIsProcessTrusted()
}

func findLogicApp() -> NSRunningApplication? {
    NSRunningApplication.runningApplications(withBundleIdentifier: logicBundleID).first
}

func readLogicVersion(runningApp: NSRunningApplication?) -> String? {
    let appURL = runningApp?.bundleURL ?? URL(fileURLWithPath: logicDefaultAppPath)
    let plistURL = appURL.appendingPathComponent("Contents/Info.plist")
    guard let data = try? Data(contentsOf: plistURL),
          let plist = try? PropertyListSerialization.propertyList(from: data, options: [], format: nil) as? [String: Any] else {
        return nil
    }
    return plist["CFBundleShortVersionString"] as? String
}

func emitUntrusted(code: String = "accessibility_not_trusted", message: String) -> Never {
    emitJSON(
        AXErrorPayload(
            error: code,
            message: message,
            accessibility_trusted: false,
            post_event_access: CGPreflightPostEventAccess(),
            remediation: tccRemediation
        ),
        exitCode: 2
    )
}

func printUsage() {
    let text = """
    Usage:
      logic-ax --check-permissions
      logic-ax --inspect-ui
      logic-ax --dry-run --plan <ax_plan.json>
      logic-ax --execute --plan <ax_plan.json>
    """
    FileHandle.standardError.write(Data((text + "\n").utf8))
}

func parseArgs(_ args: [String]) -> (modes: Set<String>, values: [String: String], unknown: [String]) {
    let knownFlags: Set<String> = [
        "--check-permissions",
        "--inspect-ui",
        "--dry-run",
        "--execute",
        "--help",
        "-h",
    ]
    var modes: Set<String> = []
    var values: [String: String] = [:]
    var unknown: [String] = []
    var i = 0
    while i < args.count {
        let token = args[i]
        if token == "--plan" {
            if i + 1 < args.count && !args[i + 1].hasPrefix("--") {
                values["plan"] = args[i + 1]
                i += 2
            } else {
                modes.insert("missing_plan_value")
                i += 1
            }
        } else if knownFlags.contains(token) {
            modes.insert(token)
            i += 1
        } else {
            unknown.append(token)
            i += 1
        }
    }
    return (modes, values, unknown)
}

// MARK: - AX Helpers

func axCopyString(_ el: AXUIElement, _ attr: CFString) -> String {
    var ref: CFTypeRef?
    let err = AXUIElementCopyAttributeValue(el, attr, &ref)
    guard err == .success, let value = ref else { return "" }
    if let s = value as? String { return s }
    if let n = value as? NSNumber { return n.stringValue }
    return ""
}

func axCopyPoint(_ el: AXUIElement, _ attr: CFString) -> CGPoint {
    var ref: CFTypeRef?
    let err = AXUIElementCopyAttributeValue(el, attr, &ref)
    guard err == .success, let raw = ref, CFGetTypeID(raw) == AXValueGetTypeID() else {
        return .zero
    }
    let axVal = unsafeDowncast(raw, to: AXValue.self)
    var pt = CGPoint.zero
    return AXValueGetValue(axVal, .cgPoint, &pt) ? pt : .zero
}

func axCopySize(_ el: AXUIElement, _ attr: CFString) -> CGSize {
    var ref: CFTypeRef?
    let err = AXUIElementCopyAttributeValue(el, attr, &ref)
    guard err == .success, let raw = ref, CFGetTypeID(raw) == AXValueGetTypeID() else {
        return .zero
    }
    let axVal = unsafeDowncast(raw, to: AXValue.self)
    var sz = CGSize.zero
    return AXValueGetValue(axVal, .cgSize, &sz) ? sz : .zero
}

func axCopyElements(_ el: AXUIElement, _ attr: CFString) -> [AXUIElement] {
    var ref: CFTypeRef?
    let err = AXUIElementCopyAttributeValue(el, attr, &ref)
    guard err == .success, let arr = ref as? [AXUIElement] else {
        return []
    }
    return arr
}

func collectTrackHints(from root: AXUIElement, maxNodes: Int = 250, maxDepth: Int = 6) -> [String] {
    var hints: [String] = []
    var seen = Set<String>()
    var queue: [(AXUIElement, Int)] = [(root, 0)]
    var visited = 0

    while !queue.isEmpty && visited < maxNodes {
        let (node, depth) = queue.removeFirst()
        visited += 1
        let role = axCopyString(node, kAXRoleAttribute as CFString)
        let desc = axCopyString(node, kAXDescriptionAttribute as CFString)
        let title = axCopyString(node, kAXTitleAttribute as CFString)
        let label = !desc.isEmpty ? desc : title
        if !label.isEmpty && (label.localizedCaseInsensitiveContains("Track") || role == "AXOutlineRow") {
            let trimmed = String(label.prefix(80))
            if seen.insert(trimmed).inserted {
                hints.append(trimmed)
                if hints.count >= 40 { break }
            }
        }
        if depth < maxDepth {
            for child in axCopyElements(node, kAXChildrenAttribute as CFString) {
                queue.append((child, depth + 1))
            }
        }
    }
    return hints
}

func axPressMenuPath(axApp: AXUIElement, path: [String]) -> String? {
    guard path.count >= 2 else {
        return "menu_path requires at least 2 entries (e.g. [\"Track\", \"New Tracks…\"])"
    }
    var menuBarRef: CFTypeRef?
    let mbErr = AXUIElementCopyAttributeValue(axApp, kAXMenuBarAttribute as CFString, &menuBarRef)
    guard mbErr == .success, let mbRaw = menuBarRef, CFGetTypeID(mbRaw) == AXUIElementGetTypeID() else {
        return "Unable to read AXMenuBar (AXError \(mbErr.rawValue))"
    }
    let menuBar = unsafeDowncast(mbRaw, to: AXUIElement.self)
    var currentContainer = menuBar

    for (idx, itemTitle) in path.enumerated() {
        let children = axCopyElements(currentContainer, kAXChildrenAttribute as CFString)
        guard let matched = children.first(where: { el in
            let t = axCopyString(el, kAXTitleAttribute as CFString)
            return t == itemTitle || t.replacingOccurrences(of: "…", with: "...") == itemTitle.replacingOccurrences(of: "…", with: "...")
        }) else {
            return "Menu item '\(itemTitle)' not found at level \(idx)"
        }

        if idx == path.count - 1 {
            let pressErr = AXUIElementPerformAction(matched, kAXPressAction as CFString)
            if pressErr != .success {
                return "AXPress failed on '\(itemTitle)' (AXError \(pressErr.rawValue))"
            }
            return nil
        }

        let submenus = axCopyElements(matched, kAXChildrenAttribute as CFString)
        guard let submenu = submenus.first else {
            return "Menu item '\(itemTitle)' has no submenu"
        }
        currentContainer = submenu
    }
    return nil
}

// MARK: - CGEvent Key Synthesis

let keyCodeMap: [String: CGKeyCode] = [
    "a": 0x00, "s": 0x01, "d": 0x02, "f": 0x03, "h": 0x04, "g": 0x05, "z": 0x06,
    "x": 0x07, "c": 0x08, "v": 0x09, "b": 0x0B, "q": 0x0C, "w": 0x0D, "e": 0x0E,
    "r": 0x0F, "y": 0x10, "t": 0x11, "1": 0x12, "2": 0x13, "3": 0x14, "4": 0x15,
    "6": 0x16, "5": 0x17, "=": 0x18, "9": 0x19, "7": 0x1A, "-": 0x1B, "8": 0x1C,
    "0": 0x1D, "]": 0x1E, "o": 0x1F, "u": 0x20, "[": 0x21, "i": 0x22, "p": 0x23,
    "return": 0x24, "enter": 0x24, "l": 0x25, "j": 0x26, "'": 0x27, "k": 0x28,
    ";": 0x29, "\\": 0x2A, ",": 0x2B, "/": 0x2C, "n": 0x2D, "m": 0x2E, ".": 0x2F,
    "tab": 0x30, "space": 0x31, "`": 0x32, "delete": 0x33, "backspace": 0x33,
    "escape": 0x35, "esc": 0x35, "left": 0x7B, "right": 0x7C, "down": 0x7D, "up": 0x7E,
]

func modifierFlags(_ mods: [String]) -> CGEventFlags {
    var flags: CGEventFlags = []
    for m in mods {
        switch m.lowercased() {
        case "cmd", "command", "meta": flags.insert(.maskCommand)
        case "shift": flags.insert(.maskShift)
        case "opt", "option", "alt": flags.insert(.maskAlternate)
        case "ctrl", "control": flags.insert(.maskControl)
        default: break
        }
    }
    return flags
}

func postKeystroke(key: String, modifiers: [String]) -> String? {
    guard CGPreflightPostEventAccess() else {
        return "CGPreflightPostEventAccess is false; grant Accessibility/PostEvent access"
    }
    guard let keyCode = keyCodeMap[key.lowercased()] else {
        return "Unsupported key name '\(key)'"
    }
    guard let src = CGEventSource(stateID: .hidSystemState),
          let down = CGEvent(keyboardEventSource: src, virtualKey: keyCode, keyDown: true),
          let up = CGEvent(keyboardEventSource: src, virtualKey: keyCode, keyDown: false) else {
        return "Failed to allocate CGEvent for key '\(key)'"
    }
    let flags = modifierFlags(modifiers)
    down.flags = flags
    up.flags = flags
    down.post(tap: .cghidEventTap)
    usleep(20_000)
    up.post(tap: .cghidEventTap)
    usleep(30_000)
    return nil
}

func postUnicodeText(_ text: String) -> String? {
    let utf16 = Array(text.utf16)
    guard !utf16.isEmpty else {
        return nil
    }
    guard CGPreflightPostEventAccess() else {
        return "CGPreflightPostEventAccess is false; grant Accessibility/PostEvent access"
    }
    guard let src = CGEventSource(stateID: .hidSystemState) else {
        return "Failed to create CGEventSource"
    }
    // CGEventKeyboardSetUnicodeString truncates at 20 UTF-16 code units per event.
    let chunkSize = 20
    for start in stride(from: 0, to: utf16.count, by: chunkSize) {
        let end = min(start + chunkSize, utf16.count)
        let chunk = Array(utf16[start..<end])
        guard let down = CGEvent(keyboardEventSource: src, virtualKey: 0, keyDown: true),
              let up = CGEvent(keyboardEventSource: src, virtualKey: 0, keyDown: false) else {
            return "Failed to create unicode CGEvent"
        }
        chunk.withUnsafeBufferPointer { buf in
            if let base = buf.baseAddress {
                down.keyboardSetUnicodeString(stringLength: buf.count, unicodeString: base)
                up.keyboardSetUnicodeString(stringLength: buf.count, unicodeString: base)
            }
        }
        down.post(tap: .cghidEventTap)
        usleep(12_000)
        up.post(tap: .cghidEventTap)
        usleep(18_000)
    }
    return nil
}

// MARK: - Plan Parsing & Validation

let actionMethods: [String: String] = [
    "open_project": "appkit",
    "activate": "appkit",
    "menu_press": "ax_menu",
    "keystroke": "cgevent",
    "type_text": "cgevent",
    "select_track": "ax_query",
    "create_tracks": "ax_menu",
    "import_midi": "ax_menu",
    "rename_track": "ax_menu",
    "color_track": "ax_menu",
    "create_track_stack": "ax_menu",
    "load_patch": "ax_menu",
    "save_project": "ax_menu",
    "close_project": "ax_menu",
    "goto_bar": "ax_menu",
    "split_at_playhead": "ax_menu",
    "wait": "wait",
    "wait_for_window": "ax_query",
]

func describeStep(action: String, params: [String: Any], explicitDesc: String?) -> String {
    if let explicitDesc, !explicitDesc.isEmpty {
        return explicitDesc
    }
    switch action {
    case "open_project":
        return "Open '\(params["path"] as? String ?? "")' in Logic Pro"
    case "activate":
        return "Activate Logic Pro window"
    case "menu_press":
        if let arr = params["menu_path"] as? [String] {
            return "AXPress menu: \(arr.joined(separator: " > "))"
        }
        return "AXPress menu: \(params["menu_path"] as? String ?? "")"
    case "keystroke":
        let mods = (params["modifiers"] as? [String])?.joined(separator: "+") ?? ""
        let key = params["key"] as? String ?? ""
        return "Send keystroke: \(mods.isEmpty ? key : "\(mods)+\(key)")"
    case "type_text":
        let text = params["text"] as? String ?? ""
        return "Type text (\(text.count) chars)"
    case "select_track":
        if let name = params["name"] as? String, !name.isEmpty {
            return "Select track '\(name)' in Tracks header"
        }
        let idx = params["track_index"] as? Int ?? 1
        return "Select track #\(idx) in Tracks header"
    case "create_tracks":
        let count = params["count"] as? Int ?? 1
        let kind = params["kind"] as? String ?? "software_instrument"
        return "Create \(count) \(kind) track(s) via Track > New Tracks…"
    case "import_midi":
        return "Import MIDI file '\(params["path"] as? String ?? "")' via File > Import > MIDI File…"
    case "rename_track":
        return "Rename track to '\(params["name"] as? String ?? "")' via Track > Rename Track"
    case "color_track":
        let color = (params["color"] as? String) ?? "\(params["color_index"] as? Int ?? 0)"
        return "Assign track color '\(color)' via Color Palette"
    case "create_track_stack":
        let kind = params["kind"] as? String ?? "summing"
        return "Create \(kind) Track Stack via Track > Create Track Stack…"
    case "load_patch":
        let target = (params["patch_name"] as? String) ?? (params["path"] as? String ?? "")
        return "Load patch '\(target)' from Library"
    case "save_project":
        if let path = params["path"] as? String, !path.isEmpty {
            return "Save project to '\(path)' via File > Save As…"
        }
        return "Save project via File > Save"
    case "close_project":
        let title = params["title_contains"] as? String ?? ""
        return "Close project via File > Close Project\(title.isEmpty ? "" : " matching '\(title)'")"
    case "goto_bar":
        if let pos = params["position"] as? String, !pos.isEmpty {
            return "Move playhead to position '\(pos)' via Navigate > Go To > Position…"
        }
        let bar = max(1, params["bar"] as? Int ?? 1)
        let beat = max(1, params["beat"] as? Int ?? 1)
        return "Move playhead to \(bar) \(beat) 1 1 via Navigate > Go To > Position…"
    case "split_at_playhead":
        return "Split selected region(s) at playhead via Tracks Edit > Split > Regions at Playhead (Cmd+T)"
    case "wait":
        return "Wait \(params["ms"] as? Int ?? 250) ms"
    case "wait_for_window":
        let title = params["title_contains"] as? String ?? ""
        return "Wait for Logic Pro window\(title.isEmpty ? "" : " containing '\(title)'")"
    default:
        return action
    }
}

func loadAndValidatePlan(path: String) -> ([StepSpec]?, String?) {
    let url = URL(fileURLWithPath: path)
    guard let data = try? Data(contentsOf: url) else {
        return (nil, "Failed to read plan file: \(path)")
    }
    guard let parsed = try? JSONSerialization.jsonObject(with: data, options: []) else {
        return (nil, "Invalid JSON in plan file: \(path)")
    }

    let rawSteps: [[String: Any]]
    if let dict = parsed as? [String: Any] {
        if let s = dict["steps"] as? [[String: Any]] {
            rawSteps = s
        } else if let a = dict["actions"] as? [[String: Any]] {
            rawSteps = a
        } else {
            return (nil, "Plan object must contain a 'steps' array")
        }
    } else if let arr = parsed as? [[String: Any]] {
        rawSteps = arr
    } else {
        return (nil, "Plan JSON must be an object with 'steps' or a JSON array of steps")
    }

    guard !rawSteps.isEmpty else {
        return (nil, "Plan contains zero steps")
    }

    var steps: [StepSpec] = []
    steps.reserveCapacity(rawSteps.count)
    for (idx, item) in rawSteps.enumerated() {
        guard let action = item["action"] as? String, !action.isEmpty else {
            return (nil, "Step \(idx) is missing required string field 'action'")
        }
        guard let method = actionMethods[action] else {
            let valid = actionMethods.keys.sorted().joined(separator: ", ")
            return (nil, "Step \(idx) has unknown action '\(action)'; valid actions: \(valid)")
        }
        var params: [String: Any] = (item["params"] as? [String: Any]) ?? [:]
        for (k, v) in item where !["action", "params", "description", "index", "id", "method"].contains(k) {
            if params[k] == nil {
                params[k] = v
            }
        }
        let desc = describeStep(action: action, params: params, explicitDesc: item["description"] as? String)
        steps.append(StepSpec(index: idx, action: action, method: method, description: desc, params: params))
    }
    return (steps, nil)
}

// MARK: - Step Execution (TCC-Gated)

func frontWindowTitle(axApp: AXUIElement) -> String {
    for attr in [kAXMainWindowAttribute as CFString, kAXFocusedWindowAttribute as CFString] {
        var ref: CFTypeRef?
        if AXUIElementCopyAttributeValue(axApp, attr, &ref) == .success,
           let raw = ref,
           CFGetTypeID(raw) == AXUIElementGetTypeID() {
            let win = unsafeDowncast(raw, to: AXUIElement.self)
            let title = axCopyString(win, kAXTitleAttribute as CFString)
            if !title.isEmpty {
                return title
            }
        }
    }
    if let firstWin = axCopyElements(axApp, kAXWindowsAttribute as CFString).first {
        return axCopyString(firstWin, kAXTitleAttribute as CFString)
    }
    return ""
}

func dismissDiscardChangesSheetIfPresent(axApp: AXUIElement) {
    let targetTitles = ["Don’t Save", "Don't Save", "Close Without Saving", "Delete"]
    let windows = axCopyElements(axApp, kAXWindowsAttribute as CFString)
    for win in windows {
        if let sheet = bfsFind(win, maxNodes: 300, match: {
            let r = axCopyString($0, kAXRoleAttribute as CFString)
            let s = axCopyString($0, kAXSubroleAttribute as CFString)
            return r == "AXSheet" || s == "AXDialog"
        }) {
            if let btn = bfsFind(sheet, maxNodes: 200, match: {
                axCopyString($0, kAXRoleAttribute as CFString) == "AXButton"
                    && targetTitles.contains(axCopyString($0, kAXTitleAttribute as CFString))
            }) {
                _ = AXUIElementPerformAction(btn, kAXPressAction as CFString)
                return
            }
        }
        if axCopyString(win, kAXSubroleAttribute as CFString) == "AXDialog" {
            if let btn = bfsFind(win, maxNodes: 200, match: {
                axCopyString($0, kAXRoleAttribute as CFString) == "AXButton"
                    && targetTitles.contains(axCopyString($0, kAXTitleAttribute as CFString))
            }) {
                _ = AXUIElementPerformAction(btn, kAXPressAction as CFString)
                return
            }
        }
    }
}

func executeStep(_ step: StepSpec) -> (Bool, String) {
    switch step.action {
    case "activate":
        guard let app = findLogicApp() else {
            return (false, "Logic Pro is not running")
        }
        let ok = app.activate()
        return (ok, ok ? "activated pid=\(app.processIdentifier)" : "activate() returned false")

    case "open_project":
        guard let path = step.params["path"] as? String, !path.isEmpty else {
            return (false, "open_project requires non-empty 'path'")
        }
        if let running = findLogicApp() {
            let axApp = AXUIElementCreateApplication(running.processIdentifier)
            AXUIElementSetMessagingTimeout(axApp, 2.0)
            closePluginAndFloatingWindows(axApp: axApp)
            if axCopyElements(axApp, kAXWindowsAttribute as CFString).contains(where: {
                let t = axCopyString($0, kAXTitleAttribute as CFString)
                return t == "Select Alternative and Backup" || t == "Choose a Project"
            }) {
                _ = running.activate()
                _ = postKeystroke(key: "escape", modifiers: [])
                usleep(250_000)
            }
        }
        let targetURL = URL(fileURLWithPath: path)
        guard targetURL.pathExtension.lowercased() == "logicx" else {
            return (false, "open_project requires a .logicx bundle, got: \(targetURL.lastPathComponent)")
        }
        guard FileManager.default.fileExists(atPath: targetURL.path) else {
            return (false, "Target file does not exist: \(targetURL.path)")
        }
        guard let appURL = NSWorkspace.shared.urlForApplication(withBundleIdentifier: logicBundleID) else {
            return (false, "Logic Pro application not found (\(logicBundleID))")
        }
        let config = NSWorkspace.OpenConfiguration()
        config.activates = true
        final class ErrorBox: @unchecked Sendable {
            private let lock = NSLock()
            private var stored: Error?
            func set(_ err: Error?) {
                lock.lock()
                stored = err
                lock.unlock()
            }
            func get() -> Error? {
                lock.lock()
                defer { lock.unlock() }
                return stored
            }
        }
        let box = ErrorBox()
        let expectedStem = targetURL.deletingPathExtension().lastPathComponent
        func dispatchOpen() -> Error? {
            let openSem = DispatchSemaphore(value: 0)
            box.set(nil)
            NSWorkspace.shared.open([targetURL], withApplicationAt: appURL, configuration: config) { _, error in
                box.set(error)
                openSem.signal()
            }
            if openSem.wait(timeout: .now() + 15) == .timedOut {
                return NSError(domain: "logic-ax", code: 1, userInfo: [NSLocalizedDescriptionKey: "Timed out opening \(targetURL.path)"])
            }
            return box.get()
        }
        if let err = dispatchOpen() {
            return (false, "NSWorkspace open failed: \(err.localizedDescription)")
        }
        let openCheckDeadline = Date().addingTimeInterval(4.0)
        var windowAppeared = false
        while Date() < openCheckDeadline {
            if let running = findLogicApp() {
                let axApp = AXUIElementCreateApplication(running.processIdentifier)
                AXUIElementSetMessagingTimeout(axApp, 2.0)
                let titles = axCopyElements(axApp, kAXWindowsAttribute as CFString).map {
                    axCopyString($0, kAXTitleAttribute as CFString)
                }
                if titles.contains(where: { $0.localizedCaseInsensitiveContains(expectedStem) }) {
                    windowAppeared = true
                    break
                }
                if titles.contains("Choose a Project") || titles.contains("Select Alternative and Backup") {
                    _ = running.activate()
                    _ = postKeystroke(key: "escape", modifiers: [])
                    usleep(250_000)
                }
            }
            usleep(200_000)
        }
        if !windowAppeared {
            if let retryErr = dispatchOpen() {
                return (false, "NSWorkspace retry open failed: \(retryErr.localizedDescription)")
            }
        }
        return (true, "opened \(targetURL.path)")

    case "wait":
        let ms = max(0, min(step.params["ms"] as? Int ?? 250, 30_000))
        usleep(useconds_t(ms) * 1000)
        return (true, "slept \(ms) ms")

    case "wait_for_window":
        let timeoutMs = max(100, min(step.params["timeout_ms"] as? Int ?? 10_000, 60_000))
        let titleFilter = step.params["title_contains"] as? String ?? ""
        let deadline = Date().addingTimeInterval(Double(timeoutMs) / 1000.0)
        var lastTitles: [String] = []
        while Date() < deadline {
            if let app = findLogicApp() {
                let axApp = AXUIElementCreateApplication(app.processIdentifier)
                AXUIElementSetMessagingTimeout(axApp, 2.0)
                let windows = axCopyElements(axApp, kAXWindowsAttribute as CFString)
                lastTitles = windows.map { axCopyString($0, kAXTitleAttribute as CFString) }
                if lastTitles.contains("Select Alternative and Backup") || lastTitles.contains("Choose a Project") {
                    _ = app.activate()
                    _ = postKeystroke(key: "escape", modifiers: [])
                    usleep(250_000)
                }
                for title in lastTitles {
                    if titleFilter.isEmpty || title.localizedCaseInsensitiveContains(titleFilter) {
                        return (true, "window matched: '\(title)'")
                    }
                }
            }
            usleep(200_000)
        }
        return (false, "Timed out waiting for Logic Pro window\(titleFilter.isEmpty ? "" : " containing '\(titleFilter)'") (open windows: \(lastTitles))")

    case "menu_press":
        guard let app = findLogicApp() else { return (false, "Logic Pro is not running") }
        let axApp = AXUIElementCreateApplication(app.processIdentifier)
        AXUIElementSetMessagingTimeout(axApp, 2.0)
        let path: [String]
        if let arr = step.params["menu_path"] as? [String] {
            path = arr
        } else if let str = step.params["menu_path"] as? String {
            path = str.components(separatedBy: ">").map { $0.trimmingCharacters(in: .whitespaces) }
        } else {
            return (false, "menu_press requires 'menu_path'")
        }
        if let err = axPressMenuPath(axApp: axApp, path: path) {
            return (false, err)
        }
        return (true, "pressed \(path.joined(separator: " > "))")

    case "keystroke":
        guard let key = step.params["key"] as? String, !key.isEmpty else {
            return (false, "keystroke requires 'key'")
        }
        let mods = step.params["modifiers"] as? [String] ?? []
        if let err = postKeystroke(key: key, modifiers: mods) {
            return (false, err)
        }
        return (true, "sent keystroke")

    case "type_text":
        guard let text = step.params["text"] as? String else {
            return (false, "type_text requires 'text'")
        }
        if let err = postUnicodeText(text) {
            return (false, err)
        }
        return (true, "typed \(text.count) chars")

    case "save_project":
        if let explicitPath = step.params["path"] as? String, !explicitPath.isEmpty {
            return (
                false,
                "save_project with explicit 'path' (\(explicitPath)) requires File > Save As… sheet automation (not yet verified live on Logic Pro 13.0.1); refusing to overwrite active project via File > Save"
            )
        }
        guard let app = findLogicApp() else { return (false, "Logic Pro is not running") }
        let axApp = AXUIElementCreateApplication(app.processIdentifier)
        AXUIElementSetMessagingTimeout(axApp, 2.0)
        if let titleFilter = step.params["title_contains"] as? String, !titleFilter.isEmpty {
            let currentTitle = frontWindowTitle(axApp: axApp)
            if !currentTitle.localizedCaseInsensitiveContains(titleFilter) {
                return (
                    false,
                    "Refusing File > Save: front window '\(currentTitle)' does not match title_contains '\(titleFilter)'"
                )
            }
        }
        if let err = axPressMenuPath(axApp: axApp, path: ["File", "Save"]) {
            if let keyErr = postKeystroke(key: "s", modifiers: ["cmd"]) {
                return (false, "File > Save failed (\(err)); Cmd+S fallback failed (\(keyErr))")
            }
            return (true, "triggered Cmd+S fallback")
        }
        return (true, "pressed File > Save")

    case "close_project":
        guard let app = findLogicApp() else { return (false, "Logic Pro is not running") }
        let axApp = AXUIElementCreateApplication(app.processIdentifier)
        AXUIElementSetMessagingTimeout(axApp, 2.0)
        let titleFilter = step.params["title_contains"] as? String ?? ""
        let timeoutMs = max(100, min(step.params["timeout_ms"] as? Int ?? 5000, 30_000))
        let discardChanges = step.params["discard_changes"] as? Bool ?? false

        if !titleFilter.isEmpty {
            let windows = axCopyElements(axApp, kAXWindowsAttribute as CFString)
            guard let targetWin = windows.first(where: {
                axCopyString($0, kAXTitleAttribute as CFString).localizedCaseInsensitiveContains(titleFilter)
            }) else {
                return (true, "no window matching '\(titleFilter)' open")
            }
            _ = AXUIElementPerformAction(targetWin, kAXRaiseAction as CFString)
            _ = app.activate()
            usleep(100_000)
        }

        if let closeProjErr = axPressMenuPath(axApp: axApp, path: ["File", "Close Project"]) {
            if let closeErr = axPressMenuPath(axApp: axApp, path: ["File", "Close"]) {
                return (false, "File > Close Project failed (\(closeProjErr)); File > Close failed (\(closeErr))")
            }
        }

        if titleFilter.isEmpty {
            if discardChanges {
                usleep(150_000)
                dismissDiscardChangesSheetIfPresent(axApp: axApp)
            }
            usleep(300_000)
            return (true, "pressed File > Close Project")
        }

        let deadline = Date().addingTimeInterval(Double(timeoutMs) / 1000.0)
        while Date() < deadline {
            if discardChanges {
                dismissDiscardChangesSheetIfPresent(axApp: axApp)
            }
            let remaining = axCopyElements(axApp, kAXWindowsAttribute as CFString)
            let stillOpen = remaining.contains {
                axCopyString($0, kAXTitleAttribute as CFString).localizedCaseInsensitiveContains(titleFilter)
            }
            if !stillOpen {
                usleep(800_000)
                return (true, "closed window matching '\(titleFilter)'")
            }
            usleep(150_000)
        }
        return (false, "Timed out waiting for window matching '\(titleFilter)' to close")

    case "rename_track":
        guard let name = step.params["name"] as? String, !name.isEmpty else {
            return (false, "rename_track requires 'name'")
        }
        guard let app = findLogicApp() else { return (false, "Logic Pro is not running") }
        app.activate()
        let axApp = AXUIElementCreateApplication(app.processIdentifier)
        AXUIElementSetMessagingTimeout(axApp, 2.0)
        closePluginAndFloatingWindows(axApp: axApp)
        if let tracksWin = findTracksWindow(axApp: axApp) {
            _ = AXUIElementPerformAction(tracksWin, kAXRaiseAction as CFString)
            usleep(100_000)
        }
        if let err = axPressMenuPath(axApp: axApp, path: ["Track", "Rename Track"]) {
            return (false, err)
        }
        usleep(120_000)
        if let err = postUnicodeText(name) { return (false, err) }
        if let err = postKeystroke(key: "return", modifiers: []) { return (false, err) }
        return (true, "renamed track to '\(name)'")

    case "select_track":
        return executeSelectTrack(step.params)

    case "create_tracks":
        return executeCreateTracks(step.params)

    case "import_midi":
        return executeImportMIDI(step.params)

    case "color_track":
        return executeColorTrack(step.params)

    case "create_track_stack":
        return executeCreateTrackStack(step.params)

    case "load_patch":
        return executeLoadPatch(step.params)

    case "goto_bar":
        return executeGotoBar(step.params)

    case "split_at_playhead":
        return executeSplitAtPlayhead(step.params)

    default:
        return (false, "Unsupported action '\(step.action)'")
    }
}

// MARK: - Live AX Automation Helpers & Actions

func axFrameRect(_ el: AXUIElement) -> CGRect {
    let pos = axCopyPoint(el, kAXPositionAttribute as CFString)
    let sz = axCopySize(el, kAXSizeAttribute as CFString)
    return CGRect(origin: pos, size: sz)
}

func bfsFind(_ root: AXUIElement, maxNodes: Int = 2500, match: (AXUIElement) -> Bool) -> AXUIElement? {
    var queue: [AXUIElement] = [root]
    var visited = 0
    while !queue.isEmpty && visited < maxNodes {
        let cur = queue.removeFirst()
        visited += 1
        if match(cur) { return cur }
        queue.append(contentsOf: axCopyElements(cur, kAXChildrenAttribute as CFString))
    }
    return nil
}

func postMouseClick(at point: CGPoint, modifiers: CGEventFlags = []) -> String? {
    guard CGPreflightPostEventAccess() else {
        return "CGPreflightPostEventAccess is false; grant Accessibility/PostEvent access"
    }
    guard let src = CGEventSource(stateID: .hidSystemState),
          let move = CGEvent(mouseEventSource: src, mouseType: .mouseMoved, mouseCursorPosition: point, mouseButton: .left),
          let down = CGEvent(mouseEventSource: src, mouseType: .leftMouseDown, mouseCursorPosition: point, mouseButton: .left),
          let up = CGEvent(mouseEventSource: src, mouseType: .leftMouseUp, mouseCursorPosition: point, mouseButton: .left) else {
        return "Failed to create mouse CGEvent"
    }
    move.flags = modifiers
    down.flags = modifiers
    up.flags = modifiers
    move.post(tap: .cghidEventTap)
    usleep(30_000)
    down.post(tap: .cghidEventTap)
    usleep(30_000)
    up.post(tap: .cghidEventTap)
    usleep(50_000)
    return nil
}

func closePluginAndFloatingWindows(axApp: AXUIElement) {
    let windows = axCopyElements(axApp, kAXWindowsAttribute as CFString)
    var closedAny = false
    for win in windows {
        let subrole = axCopyString(win, kAXSubroleAttribute as CFString)
        if subrole == "AXStandardWindow" { continue }
        let ident = axCopyString(win, kAXIdentifierAttribute as CFString)
        let desc = axCopyString(win, kAXDescriptionAttribute as CFString)
        if ident == "open-panel" || desc == "alert" { continue }
        var closeRef: CFTypeRef?
        if AXUIElementCopyAttributeValue(win, kAXCloseButtonAttribute as CFString, &closeRef) == .success,
           let raw = closeRef,
           CFGetTypeID(raw) == AXUIElementGetTypeID() {
            let closeBtn = unsafeDowncast(raw, to: AXUIElement.self)
            _ = AXUIElementPerformAction(closeBtn, kAXPressAction as CFString)
            closedAny = true
        }
    }
    if closedAny {
        usleep(200_000)
    }
}

func findTracksWindow(axApp: AXUIElement) -> AXUIElement? {
    let windows = axCopyElements(axApp, kAXWindowsAttribute as CFString)
    return windows.first(where: {
        axCopyString($0, kAXSubroleAttribute as CFString) == "AXStandardWindow"
            && axCopyString($0, kAXTitleAttribute as CFString).localizedCaseInsensitiveContains("Tracks")
    }) ?? windows.first(where: {
        axCopyString($0, kAXSubroleAttribute as CFString) == "AXStandardWindow"
    })
}

func trackItemsInHeader(tracksWin: AXUIElement) -> [AXUIElement] {
    guard let header = bfsFind(tracksWin, maxNodes: 1500, match: {
        axCopyString($0, kAXRoleAttribute as CFString) == "AXGroup"
            && axCopyString($0, kAXDescriptionAttribute as CFString) == "Tracks header"
    }) else {
        return []
    }
    return axCopyElements(header, kAXChildrenAttribute as CFString).filter {
        axCopyString($0, kAXRoleAttribute as CFString) == "AXLayoutItem"
    }
}

func matchTrackItem(_ item: AXUIElement, name: String?, trackIndex: Int?) -> Bool {
    let desc = axCopyString(item, kAXDescriptionAttribute as CFString)
    if let name, !name.isEmpty {
        if desc.localizedCaseInsensitiveContains("“\(name)”") || desc.localizedCaseInsensitiveContains(name) {
            return true
        }
        if let tf = bfsFind(item, maxNodes: 30, match: { axCopyString($0, kAXRoleAttribute as CFString) == "AXTextField" }) {
            let tfDesc = axCopyString(tf, kAXDescriptionAttribute as CFString)
            if tfDesc.localizedCaseInsensitiveContains(name) {
                return true
            }
        }
        return false
    }
    if let trackIndex {
        return desc.hasPrefix("Track \(trackIndex) ") || desc == "Track \(trackIndex)"
    }
    return false
}

func focusTrackItem(_ item: AXUIElement, extendSelection: Bool) -> String? {
    guard let focusBtn = bfsFind(item, maxNodes: 30, match: {
        axCopyString($0, kAXRoleAttribute as CFString) == "AXRadioButton"
            && axCopyString($0, kAXDescriptionAttribute as CFString) == "Has Focus"
    }) else {
        return "Track item missing 'Has Focus' AXRadioButton"
    }
    let rect = axFrameRect(focusBtn)
    if extendSelection {
        let pt = CGPoint(x: rect.midX, y: rect.midY)
        return postMouseClick(at: pt, modifiers: .maskShift)
    }
    if rect.size.width > 0 && rect.size.height > 0 {
        return postMouseClick(at: CGPoint(x: rect.midX, y: rect.midY))
    }
    let err = AXUIElementPerformAction(focusBtn, kAXPressAction as CFString)
    if err != .success {
        return "AXPress on 'Has Focus' failed (AXError \(err.rawValue))"
    }
    return nil
}

nonisolated(unsafe) var lastImportTrackBaseOffset: Int? = nil

func executeSelectTrack(_ params: [String: Any]) -> (Bool, String) {
    guard let app = findLogicApp() else { return (false, "Logic Pro is not running") }
    app.activate()
    let axApp = AXUIElementCreateApplication(app.processIdentifier)
    AXUIElementSetMessagingTimeout(axApp, 2.0)
    closePluginAndFloatingWindows(axApp: axApp)
    guard let tracksWin = findTracksWindow(axApp: axApp) else {
        return (false, "Tracks window not found")
    }
    let items = trackItemsInHeader(tracksWin: tracksWin)
    guard !items.isEmpty else {
        return (false, "No tracks found in Tracks header")
    }

    let name = params["name"] as? String
    let idx = params["track_index"] as? Int
    let extend = params["extend_selection"] as? Bool ?? false

    var target = items.first(where: { matchTrackItem($0, name: name, trackIndex: nil) })
    if target == nil, let idx, let base = lastImportTrackBaseOffset {
        let importedPos = base + (idx - 1)
        if importedPos >= 0 && importedPos < items.count {
            target = items[importedPos]
        }
    }
    if target == nil, let idx, idx >= 1, idx <= items.count {
        target = items[idx - 1]
    }
    guard let matched = target else {
        return (false, "Track not found (name='\(name ?? "")', index=\(idx ?? -1), total=\(items.count))")
    }
    if let err = focusTrackItem(matched, extendSelection: extend) {
        return (false, err)
    }
    usleep(120_000)
    return (true, "selected \(axCopyString(matched, kAXDescriptionAttribute as CFString))")
}

func executeCreateTracks(_ params: [String: Any]) -> (Bool, String) {
    guard let app = findLogicApp() else { return (false, "Logic Pro is not running") }
    app.activate()
    let axApp = AXUIElementCreateApplication(app.processIdentifier)
    AXUIElementSetMessagingTimeout(axApp, 2.0)

    if let err = axPressMenuPath(axApp: axApp, path: ["Track", "New Tracks…"]) {
        return (false, err)
    }

    let deadline = Date().addingTimeInterval(4.0)
    var sheet: AXUIElement?
    while Date() < deadline {
        if let tracksWin = findTracksWindow(axApp: axApp),
           let s = bfsFind(tracksWin, maxNodes: 200, match: {
               axCopyString($0, kAXRoleAttribute as CFString) == "AXSheet"
           }) {
            sheet = s
            break
        }
        usleep(100_000)
    }
    guard let newTrackSheet = sheet else {
        return (false, "Timed out waiting for New Track sheet")
    }

    let kind = (params["kind"] as? String ?? "software_instrument").lowercased()
    let tilePrefix: String
    switch kind {
    case "audio":
        tilePrefix = "Audio"
    case "external_midi", "midi":
        tilePrefix = "Pattern, External MIDI"
    case "drummer", "session_player":
        tilePrefix = "Session Player"
    default:
        tilePrefix = "MIDI, Software Instrument"
    }
    if let tile = bfsFind(newTrackSheet, maxNodes: 200, match: {
        axCopyString($0, kAXRoleAttribute as CFString) == "AXGroup"
            && axCopyString($0, kAXDescriptionAttribute as CFString).localizedCaseInsensitiveContains(tilePrefix)
    }) {
        _ = AXUIElementPerformAction(tile, kAXPressAction as CFString)
        usleep(120_000)
    }

    let count = max(1, min(params["count"] as? Int ?? 1, 64))
    if let countField = bfsFind(newTrackSheet, maxNodes: 200, match: {
        axCopyString($0, kAXRoleAttribute as CFString) == "AXTextField"
            && axCopyString($0, kAXDescriptionAttribute as CFString).localizedCaseInsensitiveContains("Number of tracks")
    }) {
        _ = AXUIElementSetAttributeValue(countField, kAXFocusedAttribute as CFString, kCFBooleanTrue)
        _ = AXUIElementSetAttributeValue(countField, kAXValueAttribute as CFString, "\(count)" as CFTypeRef)
        usleep(100_000)
    }

    guard let createBtn = bfsFind(newTrackSheet, maxNodes: 200, match: {
        axCopyString($0, kAXRoleAttribute as CFString) == "AXButton"
            && axCopyString($0, kAXTitleAttribute as CFString) == "Create"
    }) else {
        return (false, "Create button not found in New Track sheet")
    }
    let pressErr = AXUIElementPerformAction(createBtn, kAXPressAction as CFString)
    if pressErr != .success {
        return (false, "AXPress on Create failed (AXError \(pressErr.rawValue))")
    }
    usleep(500_000)
    closePluginAndFloatingWindows(axApp: axApp)
    return (true, "created \(count) \(kind) track(s)")
}

func navigateAndConfirmOpenPanel(openPanel: AXUIElement, filePath: String, okTitleFallback: String) -> String? {
    if let keyErr = postKeystroke(key: "g", modifiers: ["cmd", "shift"]) {
        return keyErr
    }

    var pathField: AXUIElement?
    let goDeadline = Date().addingTimeInterval(3.0)
    while Date() < goDeadline {
        if let tf = bfsFind(openPanel, maxNodes: 400, match: {
            axCopyString($0, kAXIdentifierAttribute as CFString) == "PathTextField"
        }) {
            pathField = tf
            break
        }
        usleep(100_000)
    }
    guard let tf = pathField else {
        return "Go to Folder PathTextField not found in dialog"
    }

    _ = AXUIElementSetAttributeValue(tf, kAXFocusedAttribute as CFString, kCFBooleanTrue)
    _ = AXUIElementSetAttributeValue(tf, kAXValueAttribute as CFString, filePath as CFTypeRef)
    usleep(150_000)
    if let retErr = postKeystroke(key: "return", modifiers: []) {
        return retErr
    }
    usleep(400_000)

    guard let okBtn = bfsFind(openPanel, maxNodes: 400, match: {
        axCopyString($0, kAXIdentifierAttribute as CFString) == "OKButton"
            || (axCopyString($0, kAXRoleAttribute as CFString) == "AXButton"
                && axCopyString($0, kAXTitleAttribute as CFString) == okTitleFallback)
    }) else {
        return "\(okTitleFallback) OKButton not found"
    }
    let okErr = AXUIElementPerformAction(okBtn, kAXPressAction as CFString)
    if okErr != .success {
        return "AXPress on \(okTitleFallback) button failed (AXError \(okErr.rawValue))"
    }
    return nil
}

func executeImportMIDI(_ params: [String: Any]) -> (Bool, String) {
    guard let path = params["path"] as? String, !path.isEmpty else {
        return (false, "import_midi requires 'path'")
    }
    let resolvedPath = URL(fileURLWithPath: path).standardizedFileURL.path
    guard FileManager.default.fileExists(atPath: resolvedPath) else {
        return (false, "MIDI file does not exist: \(resolvedPath)")
    }
    guard let app = findLogicApp() else { return (false, "Logic Pro is not running") }
    app.activate()
    let axApp = AXUIElementCreateApplication(app.processIdentifier)
    AXUIElementSetMessagingTimeout(axApp, 2.0)
    if let tracksWin = findTracksWindow(axApp: axApp) {
        lastImportTrackBaseOffset = trackItemsInHeader(tracksWin: tracksWin).count
    }

    if let err = axPressMenuPath(axApp: axApp, path: ["File", "Import", "MIDI File…"]) {
        return (false, err)
    }

    var importWin: AXUIElement?
    let openDeadline = Date().addingTimeInterval(5.0)
    while Date() < openDeadline {
        let wins = axCopyElements(axApp, kAXWindowsAttribute as CFString)
        if let w = wins.first(where: {
            axCopyString($0, kAXIdentifierAttribute as CFString) == "open-panel"
                || axCopyString($0, kAXTitleAttribute as CFString) == "Import"
        }) {
            importWin = w
            break
        }
        usleep(100_000)
    }
    guard let openPanel = importWin else {
        return (false, "Timed out waiting for File > Import > MIDI File… dialog")
    }

    if let navErr = navigateAndConfirmOpenPanel(
        openPanel: openPanel,
        filePath: resolvedPath,
        okTitleFallback: "Import"
    ) {
        return (false, navErr)
    }

    let importTempo = params["import_tempo"] as? Bool ?? true
    let tempoDeadline = Date().addingTimeInterval(4.0)
    while Date() < tempoDeadline {
        let wins = axCopyElements(axApp, kAXWindowsAttribute as CFString)
        if let alert = wins.first(where: {
            axCopyString($0, kAXSubroleAttribute as CFString) == "AXDialog"
                && axCopyString($0, kAXDescriptionAttribute as CFString) == "alert"
        }) {
            let targetTitle = importTempo ? "Import Tempo" : "No"
            if let btn = bfsFind(alert, maxNodes: 100, match: {
                axCopyString($0, kAXRoleAttribute as CFString) == "AXButton"
                    && axCopyString($0, kAXTitleAttribute as CFString) == targetTitle
            }) {
                _ = AXUIElementPerformAction(btn, kAXPressAction as CFString)
                usleep(400_000)
                return (true, "imported MIDI '\(resolvedPath)' (tempo=\(importTempo))")
            }
        }
        usleep(150_000)
    }
    return (true, "imported MIDI '\(resolvedPath)' (no tempo prompt)")
}

func executeColorTrack(_ params: [String: Any]) -> (Bool, String) {
    guard let app = findLogicApp() else { return (false, "Logic Pro is not running") }
    app.activate()
    let axApp = AXUIElementCreateApplication(app.processIdentifier)
    AXUIElementSetMessagingTimeout(axApp, 2.0)

    func findColorWindow() -> AXUIElement? {
        axCopyElements(axApp, kAXWindowsAttribute as CFString).first(where: {
            axCopyString($0, kAXSubroleAttribute as CFString) == "AXFloatingWindow"
                && axCopyString($0, kAXTitleAttribute as CFString) == "Color"
        })
    }

    var colorWin = findColorWindow()
    if colorWin == nil {
        if let tracksWin = findTracksWindow(axApp: axApp) {
            _ = AXUIElementPerformAction(tracksWin, kAXRaiseAction as CFString)
            usleep(150_000)
        }
        if let err = axPressMenuPath(axApp: axApp, path: ["View", "Show Colors"]) {
            if let keyErr = postKeystroke(key: "c", modifiers: ["opt"]) {
                return (false, "Failed to open Colors (\(err); \(keyErr))")
            }
        }
        let deadline = Date().addingTimeInterval(3.0)
        while Date() < deadline {
            if let w = findColorWindow() {
                colorWin = w
                break
            }
            usleep(100_000)
        }
    }
    guard let cw = colorWin else {
        return (false, "Color floating window did not appear")
    }

    guard let swatchGroup = bfsFind(cw, maxNodes: 80, match: {
        axCopyString($0, kAXRoleAttribute as CFString) == "AXGroup"
            && axCopyElements($0, kAXChildrenAttribute as CFString).count >= 97
    }) else {
        return (false, "Color swatch grid not found in Color window")
    }

    let swatches = axCopyElements(swatchGroup, kAXChildrenAttribute as CFString)
    let colorIndex = max(0, min(params["color_index"] as? Int ?? 0, 95))
    // Child 0 is default/clear swatch; children 1..96 are Logic's 96-color grid.
    let targetIdx = colorIndex + 1
    guard targetIdx < swatches.count else {
        return (false, "Swatch index \(targetIdx) out of bounds (\(swatches.count))")
    }
    let pressErr = AXUIElementPerformAction(swatches[targetIdx], kAXPressAction as CFString)
    if pressErr != .success {
        return (false, "AXPress on color swatch \(colorIndex) failed (AXError \(pressErr.rawValue))")
    }
    usleep(120_000)

    if findColorWindow() != nil {
        if axPressMenuPath(axApp: axApp, path: ["View", "Hide Colors"]) != nil {
            _ = postKeystroke(key: "c", modifiers: ["opt"])
        }
        usleep(120_000)
    }
    return (true, "assigned color_index \(colorIndex)")
}

func executeCreateTrackStack(_ params: [String: Any]) -> (Bool, String) {
    guard let app = findLogicApp() else { return (false, "Logic Pro is not running") }
    app.activate()
    let axApp = AXUIElementCreateApplication(app.processIdentifier)
    AXUIElementSetMessagingTimeout(axApp, 2.0)
    closePluginAndFloatingWindows(axApp: axApp)

    if let trackNames = params["track_names"] as? [String], !trackNames.isEmpty {
        guard let tracksWin = findTracksWindow(axApp: axApp) else {
            return (false, "Tracks window not found")
        }
        let items = trackItemsInHeader(tracksWin: tracksWin)
        let trackIndices = params["track_indices"] as? [Int] ?? []
        var prevMatchedIdx: Int? = nil
        for (i, tName) in trackNames.enumerated() {
            var matchedIdx = items.firstIndex(where: { matchTrackItem($0, name: tName, trackIndex: nil) })
            if matchedIdx == nil, i < trackIndices.count {
                let relIdx = trackIndices[i]
                if let base = lastImportTrackBaseOffset {
                    let pos = base + (relIdx - 1)
                    if pos >= 0 && pos < items.count { matchedIdx = pos }
                } else if relIdx >= 1 && relIdx <= items.count {
                    matchedIdx = relIdx - 1
                }
            }
            guard let resolvedIdx = matchedIdx else {
                return (false, "Stack member track '\(tName)' not found in Tracks header")
            }
            if i > 0, let prev = prevMatchedIdx, resolvedIdx == prev + 1 {
                if let err = postKeystroke(key: "down", modifiers: ["shift"]) {
                    return (false, err)
                }
            } else {
                if let err = focusTrackItem(items[resolvedIdx], extendSelection: i > 0) {
                    return (false, err)
                }
            }
            prevMatchedIdx = resolvedIdx
            usleep(100_000)
        }
    }

    if let err = axPressMenuPath(axApp: axApp, path: ["Track", "Create Track Stack…"]) {
        return (false, err)
    }

    var sheet: AXUIElement?
    let deadline = Date().addingTimeInterval(3.0)
    while Date() < deadline {
        if let tracksWin = findTracksWindow(axApp: axApp),
           let s = bfsFind(tracksWin, maxNodes: 200, match: {
               axCopyString($0, kAXRoleAttribute as CFString) == "AXSheet"
           }) {
            sheet = s
            break
        }
        usleep(100_000)
    }
    guard let stackSheet = sheet else {
        return (false, "Timed out waiting for Create Track Stack sheet (ensure 2+ tracks are selected)")
    }

    let kind = (params["kind"] as? String ?? "summing").lowercased()
    let radioTitle = kind == "folder" ? "Folder stack" : "Summing stack"
    guard let radio = bfsFind(stackSheet, maxNodes: 150, match: {
        axCopyString($0, kAXRoleAttribute as CFString) == "AXRadioButton"
            && axCopyString($0, kAXTitleAttribute as CFString) == radioTitle
    }) else {
        return (false, "Radio button '\(radioTitle)' not found in Create Track Stack sheet")
    }
    _ = AXUIElementPerformAction(radio, kAXPressAction as CFString)
    usleep(120_000)

    guard let createBtn = bfsFind(stackSheet, maxNodes: 150, match: {
        axCopyString($0, kAXRoleAttribute as CFString) == "AXButton"
            && axCopyString($0, kAXTitleAttribute as CFString) == "Create"
    }) else {
        return (false, "Create button not found in Create Track Stack sheet")
    }
    let pressErr = AXUIElementPerformAction(createBtn, kAXPressAction as CFString)
    if pressErr != .success {
        return (false, "AXPress on Create Track Stack failed (AXError \(pressErr.rawValue))")
    }
    usleep(400_000)

    if let stackName = params["name"] as? String, !stackName.isEmpty {
        if let err = axPressMenuPath(axApp: axApp, path: ["Track", "Rename Track"]) {
            return (false, "Created stack, but Rename Track failed: \(err)")
        }
        usleep(120_000)
        if let err = postUnicodeText(stackName) { return (false, err) }
        if let err = postKeystroke(key: "return", modifiers: []) { return (false, err) }
        usleep(150_000)
    }
    return (true, "created \(kind) track stack")
}

func findOpenAXMenu(root: AXUIElement, axApp: AXUIElement, anchorPoint: CGPoint? = nil) -> AXUIElement? {
    var q: [AXUIElement] = [root]
    var visited = 0
    while !q.isEmpty && visited < 3000 {
        let cur = q.removeFirst()
        visited += 1
        let r = axCopyString(cur, kAXRoleAttribute as CFString)
        if r == "AXMenu" {
            return cur
        }
        if r == "AXBrowser" || r == "AXOutline" || r == "AXTable" {
            continue
        }
        q.append(contentsOf: axCopyElements(cur, kAXChildrenAttribute as CFString))
    }
    if let appMenu = axCopyElements(axApp, kAXChildrenAttribute as CFString).first(where: {
        axCopyString($0, kAXRoleAttribute as CFString) == "AXMenu"
    }) {
        return appMenu
    }
    if let pt = anchorPoint {
        for dy: Float in [12, 24, 40, 60, -12, -24] {
            var hitRef: AXUIElement?
            if AXUIElementCopyElementAtPosition(axApp, Float(pt.x), Float(pt.y) + dy, &hitRef) == .success,
               var cur = hitRef {
                for _ in 0..<6 {
                    let role = axCopyString(cur, kAXRoleAttribute as CFString)
                    if role == "AXMenu" {
                        return cur
                    }
                    var parentRef: CFTypeRef?
                    guard AXUIElementCopyAttributeValue(cur, kAXParentAttribute as CFString, &parentRef) == .success,
                          let raw = parentRef,
                          CFGetTypeID(raw) == AXUIElementGetTypeID() else {
                        break
                    }
                    cur = unsafeDowncast(raw, to: AXUIElement.self)
                }
            }
        }
    }
    return nil
}

func navigateOpenAXMenu(root: AXUIElement, axApp: AXUIElement, path: [String], anchorPoint: CGPoint? = nil) -> String? {
    guard let foundMenu = findOpenAXMenu(root: root, axApp: axApp, anchorPoint: anchorPoint) else {
        return "Channel Strip AXMenu did not open"
    }

    var currentMenu = foundMenu
    for (idx, target) in path.enumerated() {
        let items = axCopyElements(currentMenu, kAXChildrenAttribute as CFString)
        let exact = items.first {
            axCopyString($0, kAXTitleAttribute as CFString).caseInsensitiveCompare(target) == .orderedSame
        }
        let contains = items.first {
            axCopyString($0, kAXTitleAttribute as CFString).localizedCaseInsensitiveContains(target)
        }
        guard let item = exact ?? contains else {
            let titles = items.map { axCopyString($0, kAXTitleAttribute as CFString) }.filter { !$0.isEmpty }.prefix(15)
            return "Menu item '\(target)' not found at depth \(idx) (items: \(titles.joined(separator: ", ")))"
        }
        if idx == path.count - 1 {
            let err = AXUIElementPerformAction(item, kAXPressAction as CFString)
            if err != .success {
                return "AXPress on menu item '\(target)' failed (AXError \(err.rawValue))"
            }
            return nil
        }
        var submenus = axCopyElements(item, kAXChildrenAttribute as CFString).filter {
            axCopyString($0, kAXRoleAttribute as CFString) == "AXMenu"
        }
        if submenus.isEmpty {
            let rect = axFrameRect(item)
            if rect.width > 0 && rect.height > 0 {
                if let src = CGEventSource(stateID: .hidSystemState),
                   let move = CGEvent(mouseEventSource: src, mouseType: .mouseMoved, mouseCursorPosition: CGPoint(x: rect.midX, y: rect.midY), mouseButton: .left) {
                    move.post(tap: .cghidEventTap)
                    usleep(300_000)
                }
                submenus = axCopyElements(item, kAXChildrenAttribute as CFString).filter {
                    axCopyString($0, kAXRoleAttribute as CFString) == "AXMenu"
                }
                if submenus.isEmpty {
                    _ = postMouseClick(at: CGPoint(x: rect.midX, y: rect.midY))
                    usleep(250_000)
                    submenus = axCopyElements(item, kAXChildrenAttribute as CFString).filter {
                        axCopyString($0, kAXRoleAttribute as CFString) == "AXMenu"
                    }
                }
            }
        }
        // If this is the plugin name (second-to-last) and it has no child AXMenu, press it directly.
        if submenus.isEmpty && idx == path.count - 2 {
            let err = AXUIElementPerformAction(item, kAXPressAction as CFString)
            if err != .success {
                return "AXPress on leaf menu item '\(target)' failed (AXError \(err.rawValue))"
            }
            return nil
        }
        guard let sub = submenus.first else {
            return "Submenu did not open for '\(target)'"
        }
        // For the leaf channel-config menu (last step), allow fallback to first non-empty item if 'Stereo' is absent.
        if idx == path.count - 2 {
            let leafItems = axCopyElements(sub, kAXChildrenAttribute as CFString)
            let lastTarget = path[path.count - 1]
            let leafExact = leafItems.first {
                axCopyString($0, kAXTitleAttribute as CFString).caseInsensitiveCompare(lastTarget) == .orderedSame
            }
            let leafContains = leafItems.first {
                axCopyString($0, kAXTitleAttribute as CFString).localizedCaseInsensitiveContains(lastTarget)
            }
            let leafFirst = leafItems.first {
                !axCopyString($0, kAXTitleAttribute as CFString).isEmpty
            }
            guard let leaf = leafExact ?? leafContains ?? leafFirst else {
                return "No channel-config item found in '\(target)' submenu"
            }
            let err = AXUIElementPerformAction(leaf, kAXPressAction as CFString)
            if err != .success {
                return "AXPress on channel-config item failed (AXError \(err.rawValue))"
            }
            return nil
        }
        currentMenu = sub
    }
    return nil
}

func executeLoadPatch(_ params: [String: Any]) -> (Bool, String) {
    guard let app = findLogicApp() else { return (false, "Logic Pro is not running") }
    app.activate()
    let axApp = AXUIElementCreateApplication(app.processIdentifier)
    AXUIElementSetMessagingTimeout(axApp, 2.0)
    closePluginAndFloatingWindows(axApp: axApp)
    guard let tracksWin = findTracksWindow(axApp: axApp) else {
        return (false, "Tracks window not found")
    }

    // Ensure Inspector is visible so Channel Strip controls exist
    if let inspBtn = bfsFind(tracksWin, maxNodes: 500, match: {
        axCopyString($0, kAXIdentifierAttribute as CFString) == "controlBar/inspectorButton"
    }) {
        if axCopyString(inspBtn, kAXValueAttribute as CFString) == "0" {
            _ = AXUIElementPerformAction(inspBtn, kAXPressAction as CFString)
            usleep(400_000)
            if axCopyString(inspBtn, kAXValueAttribute as CFString) == "0" {
                _ = AXUIElementPerformAction(tracksWin, kAXRaiseAction as CFString)
                usleep(100_000)
                _ = postKeystroke(key: "i", modifiers: [])
                usleep(400_000)
            }
        }
    }

    // Collapse ONLY the chevron.right disclosure buttons for expanded Track/Region sections
    var inspQueue: [AXUIElement] = [tracksWin]
    var inspVisited = 0
    var collapsedAny = false
    while !inspQueue.isEmpty && inspVisited < 1200 {
        let cur = inspQueue.removeFirst()
        inspVisited += 1
        let r = axCopyString(cur, kAXRoleAttribute as CFString)
        if r == "AXBrowser" || r == "AXOutline" || r == "AXTable" { continue }
        if r == "AXButton" {
            let rect = axFrameRect(cur)
            let v = axCopyString(cur, kAXValueAttribute as CFString)
            let id = axCopyString(cur, kAXIdentifierAttribute as CFString)
            if rect.origin.x <= 740 && v == "Expanded" && id == "chevron.right" {
                _ = AXUIElementPerformAction(cur, kAXPressAction as CFString)
                collapsedAny = true
            }
        }
        inspQueue.append(contentsOf: axCopyElements(cur, kAXChildrenAttribute as CFString))
    }
    if collapsedAny {
        usleep(250_000)
    }

    let auType = (params["au_type"] as? String ?? "aumu").lowercased()
    let mfrName = params["manufacturer_name"] as? String ?? ""
    let explicitMenuPath = (params["menu_path"] as? [String])?.filter { !$0.isEmpty }
    let pluginName = (params["plugin_name"] as? String) ?? (params["patch_name"] as? String) ?? (explicitMenuPath?.last ?? "")
    guard !pluginName.isEmpty || (explicitMenuPath != nil && !(explicitMenuPath!.isEmpty)) else {
        return (false, "load_patch requires 'plugin_name', 'patch_name', or 'menu_path'")
    }

    // Collect all narrow 'list' buttons in the Inspector Channel Strip area (invariant to Library open/closed)
    var candidates: [(AXUIElement, CGRect)] = []
    var q: [AXUIElement] = [tracksWin]
    var visited = 0
    while !q.isEmpty && visited < 6000 {
        let cur = q.removeFirst()
        visited += 1
        let r = axCopyString(cur, kAXRoleAttribute as CFString)
        let d = axCopyString(cur, kAXDescriptionAttribute as CFString)
        if auType == "aufx" {
            if r == "AXButton" && d == "audio plug-in" {
                let rect = axFrameRect(cur)
                if rect.origin.x <= 720 && rect.origin.y >= 150 && rect.origin.y <= 950 {
                    candidates.append((cur, rect))
                }
            }
        } else {
            if r == "AXButton" && (d == "list" || d == "instrument") {
                let rect = axFrameRect(cur)
                let maxW: CGFloat = (d == "list") ? 26 : 90
                if rect.size.width > 0 && rect.size.width <= maxW && rect.origin.x <= 720 && rect.origin.y >= 150 && rect.origin.y <= 950 {
                    candidates.append((cur, rect))
                }
            }
        }
        if r == "AXBrowser" || r == "AXOutline" || r == "AXTable" {
            continue
        }
        q.append(contentsOf: axCopyElements(cur, kAXChildrenAttribute as CFString))
    }
    let slotIndex = max(0, params["slot_index"] as? Int ?? 0)
    let slotBtn: AXUIElement?
    if auType == "aufx", !candidates.isEmpty {
        let minX = candidates.map(\.1.origin.x).min() ?? 0
        let leftCandidates = candidates
            .filter { $0.1.origin.x <= minX + 30 }
            .sorted { $0.1.origin.y < $1.1.origin.y }
        let idx = min(slotIndex, max(0, leftCandidates.count - 1))
        slotBtn = leftCandidates.isEmpty ? nil : leftCandidates[idx].0
    } else {
        slotBtn = candidates.min(by: {
            if abs($0.1.origin.x - $1.1.origin.x) > 30 {
                return $0.1.origin.x < $1.1.origin.x
            }
            return $0.1.origin.y < $1.1.origin.y
        })?.0
    }
    guard let btn = slotBtn else {
        return (false, "Channel Strip slot button not found for au_type '\(auType)'")
    }

    let rect = axFrameRect(btn)
    let clickPt = CGPoint(x: rect.midX, y: rect.midY)
    let btnDesc = axCopyString(btn, kAXDescriptionAttribute as CFString)
    var menuOpened = false
    if btnDesc == "list" {
        // Logic Pro 13.0.1 may return -25204 from AXPress while still opening the popup menu.
        _ = AXUIElementPerformAction(btn, kAXPressAction as CFString)
        usleep(350_000)
        menuOpened = findOpenAXMenu(root: tracksWin, axApp: axApp, anchorPoint: clickPt) != nil
    }
    if !menuOpened {
        var hitEl: AXUIElement?
        if AXUIElementCopyElementAtPosition(axApp, Float(clickPt.x), Float(clickPt.y), &hitEl) == .success,
           let h = hitEl {
            let hitDesc = axCopyString(h, kAXDescriptionAttribute as CFString)
            if hitDesc != "list" && hitDesc != "instrument" && hitDesc != "audio plug-in" {
                // Re-collapse any expanded chevron.right that may still occlude the Channel Strip
                if let chev = bfsFind(tracksWin, maxNodes: 1500, match: {
                    axCopyString($0, kAXRoleAttribute as CFString) == "AXButton"
                        && axCopyString($0, kAXIdentifierAttribute as CFString) == "chevron.right"
                        && axCopyString($0, kAXValueAttribute as CFString) == "Expanded"
                }) {
                    _ = AXUIElementPerformAction(chev, kAXPressAction as CFString)
                    usleep(300_000)
                }
            }
        }
        if let clickErr = postMouseClick(at: clickPt) {
            return (false, clickErr)
        }
        usleep(600_000)
    }

    let menuPath: [String]
    if let explicitMenuPath, !explicitMenuPath.isEmpty {
        menuPath = explicitMenuPath
    } else if auType == "logic_builtin" || auType == "builtin" {
        menuPath = [pluginName]
    } else {
        let rootMenuName: String
        switch auType {
        case "aufx": rootMenuName = "Audio Units"
        case "aumf": rootMenuName = "AU MIDI-controlled Effects"
        default: rootMenuName = "AU Instruments"
        }
        var built = [rootMenuName]
        if !mfrName.isEmpty {
            built.append(mfrName)
        }
        built.append(pluginName)
        built.append("Stereo")
        menuPath = built
    }

    if let navErr = navigateOpenAXMenu(root: tracksWin, axApp: axApp, path: menuPath, anchorPoint: clickPt) {
        _ = postKeystroke(key: "escape", modifiers: [])
        usleep(150_000)
        return (false, "Failed to load '\(pluginName)' via \(menuPath.joined(separator: " > ")) (rect \(rect)): \(navErr)")
    }
    usleep(600_000)
    var presetDetail = ""
    if let rawPresetPath = params["aupreset_path"] as? String, !rawPresetPath.isEmpty {
        let resolvedPresetPath = URL(fileURLWithPath: rawPresetPath).standardizedFileURL.path
        guard FileManager.default.fileExists(atPath: resolvedPresetPath) else {
            closePluginAndFloatingWindows(axApp: axApp)
            return (false, "aupreset_path does not exist: \(resolvedPresetPath)")
        }
        var pluginWin: AXUIElement?
        let winDeadline = Date().addingTimeInterval(2.5)
        while Date() < winDeadline {
            let wins = axCopyElements(axApp, kAXWindowsAttribute as CFString)
            if let dlg = wins.first(where: {
                let sub = axCopyString($0, kAXSubroleAttribute as CFString)
                let ident = axCopyString($0, kAXIdentifierAttribute as CFString)
                let desc = axCopyString($0, kAXDescriptionAttribute as CFString)
                return sub != "AXStandardWindow" && ident != "open-panel" && desc != "alert"
            }) {
                pluginWin = dlg
                break
            }
            usleep(100_000)
        }
        guard let dlg = pluginWin else {
            closePluginAndFloatingWindows(axApp: axApp)
            return (false, "AU plugin window did not open for preset load")
        }
        guard let popBtn = axCopyElements(dlg, kAXChildrenAttribute as CFString).first(where: {
            axCopyString($0, kAXRoleAttribute as CFString) == "AXPopUpButton"
        }) else {
            closePluginAndFloatingWindows(axApp: axApp)
            return (false, "AU plugin header preset AXPopUpButton not found")
        }
        let popRect = axFrameRect(popBtn)
        if let popErr = postMouseClick(at: CGPoint(x: popRect.midX, y: popRect.midY)) {
            closePluginAndFloatingWindows(axApp: axApp)
            return (false, popErr)
        }
        usleep(400_000)
        if let loadErr = navigateOpenAXMenu(root: dlg, axApp: axApp, path: ["Load"]) {
            _ = postKeystroke(key: "escape", modifiers: [])
            closePluginAndFloatingWindows(axApp: axApp)
            return (false, "AU preset menu 'Load' failed: \(loadErr)")
        }
        var openPanel: AXUIElement?
        let panelDeadline = Date().addingTimeInterval(4.0)
        while Date() < panelDeadline {
            let wins = axCopyElements(axApp, kAXWindowsAttribute as CFString)
            if let w = wins.first(where: {
                axCopyString($0, kAXIdentifierAttribute as CFString) == "open-panel"
            }) {
                openPanel = w
                break
            }
            if let sh = bfsFind(dlg, maxNodes: 150, match: {
                axCopyString($0, kAXIdentifierAttribute as CFString) == "open-panel"
                    || axCopyString($0, kAXRoleAttribute as CFString) == "AXSheet"
            }) {
                openPanel = sh
                break
            }
            usleep(100_000)
        }
        guard let panel = openPanel else {
            closePluginAndFloatingWindows(axApp: axApp)
            return (false, "Timed out waiting for AU preset Load open-panel")
        }
        if let panelErr = navigateAndConfirmOpenPanel(
            openPanel: panel,
            filePath: resolvedPresetPath,
            okTitleFallback: "Open"
        ) {
            _ = postKeystroke(key: "escape", modifiers: [])
            closePluginAndFloatingWindows(axApp: axApp)
            return (false, panelErr)
        }
        usleep(400_000)
        presetDetail = " + preset '\(URL(fileURLWithPath: resolvedPresetPath).lastPathComponent)'"
    }
    closePluginAndFloatingWindows(axApp: axApp)
    _ = AXUIElementPerformAction(tracksWin, kAXRaiseAction as CFString)
    usleep(200_000)
    let kindLabel = (auType == "logic_builtin" || auType == "builtin") ? "built-in" : "AU"
    return (true, "loaded \(kindLabel) '\(pluginName)' via \(menuPath.joined(separator: " > "))\(presetDetail)")
}

func executeGotoBar(_ params: [String: Any]) -> (Bool, String) {
    guard let app = findLogicApp() else { return (false, "Logic Pro is not running") }
    app.activate()
    let axApp = AXUIElementCreateApplication(app.processIdentifier)
    AXUIElementSetMessagingTimeout(axApp, 2.0)
    closePluginAndFloatingWindows(axApp: axApp)
    guard let tracksWin = findTracksWindow(axApp: axApp) else {
        return (false, "Tracks window not found")
    }
    _ = AXUIElementPerformAction(tracksWin, kAXRaiseAction as CFString)
    usleep(120_000)

    let targetBar: Int
    let targetBeat: Int
    if let explicit = params["position"] as? String, !explicit.trimmingCharacters(in: .whitespaces).isEmpty {
        let parts = explicit.trimmingCharacters(in: .whitespaces).split(whereSeparator: { $0 == " " || $0 == "." })
        targetBar = max(1, parts.indices.contains(0) ? (Int(parts[0]) ?? 1) : 1)
        targetBeat = max(1, parts.indices.contains(1) ? (Int(parts[1]) ?? 1) : 1)
    } else {
        targetBar = max(1, params["bar"] as? Int ?? 1)
        targetBeat = max(1, params["beat"] as? Int ?? 1)
    }

    // Prefer deterministic Transport Display Playhead Position AXSlider ('bar' / 'beat') stepping.
    if let barSlider = bfsFind(tracksWin, maxNodes: 1500, match: {
        axCopyString($0, kAXRoleAttribute as CFString) == "AXSlider"
            && axCopyString($0, kAXDescriptionAttribute as CFString) == "bar"
    }) {
        func readInt(_ el: AXUIElement) -> Int? {
            Int(axCopyString(el, kAXValueAttribute as CFString).trimmingCharacters(in: .whitespaces))
        }
        if targetBar == 1 && targetBeat == 1 {
            _ = postKeystroke(key: "return", modifiers: [])
            usleep(120_000)
        }
        var currentBar = readInt(barSlider) ?? 1
        var steps = 0
        let maxSteps = 256
        while currentBar != targetBar && steps < maxSteps {
            let diff = targetBar - currentBar
            // Logic Pro 13.0.1 AXIncrement/AXDecrement jumps +/-10 bars; '.'/',' steps +/-1 bar.
            if abs(diff) >= 12 {
                let act = diff > 0 ? kAXIncrementAction : kAXDecrementAction
                if AXUIElementPerformAction(barSlider, act as CFString) != .success {
                    break
                }
                usleep(90_000)
            } else {
                let keyName = diff > 0 ? "." : ","
                if let err = postKeystroke(key: keyName, modifiers: []) {
                    return (false, "Playhead bar keystroke '\(keyName)' failed: \(err)")
                }
                usleep(60_000)
            }
            let updated = readInt(barSlider) ?? currentBar
            if updated == currentBar && steps > 2 {
                break
            }
            currentBar = updated
            steps += 1
        }
        if currentBar == targetBar {
            if let beatSlider = bfsFind(tracksWin, maxNodes: 1500, match: {
                axCopyString($0, kAXRoleAttribute as CFString) == "AXSlider"
                    && axCopyString($0, kAXDescriptionAttribute as CFString) == "beat"
            }), let beatVal = readInt(beatSlider), beatVal != targetBeat {
                var bSteps = 0
                while let bv = readInt(beatSlider), bv != targetBeat && bSteps < 64 {
                    let act = targetBeat > bv ? kAXIncrementAction : kAXDecrementAction
                    if AXUIElementPerformAction(beatSlider, act as CFString) != .success {
                        break
                    }
                    usleep(60_000)
                    bSteps += 1
                }
            }
            return (true, "moved playhead to bar \(currentBar) beat \(targetBeat)")
        }
        return (false, "Playhead bar reached \(currentBar), expected \(targetBar)")
    }

    // Fallback: Navigate > Go To > Position… when Playhead Position slider is unavailable.
    let position = "\(targetBar) \(targetBeat) 1 1"
    if let err = axPressMenuPath(axApp: axApp, path: ["Navigate", "Go To", "Position…"]) {
        if let keyErr = postKeystroke(key: "/", modifiers: []) {
            return (false, "Navigate > Go To > Position… failed (\(err)); '/' fallback failed (\(keyErr))")
        }
    }
    usleep(180_000)
    if let err = postUnicodeText(position) {
        return (false, err)
    }
    usleep(80_000)
    if let err = postKeystroke(key: "return", modifiers: []) {
        return (false, err)
    }
    usleep(180_000)
    return (true, "moved playhead to '\(position)' (menu/keystroke fallback)")
}

func executeSplitAtPlayhead(_ params: [String: Any]) -> (Bool, String) {
    guard let app = findLogicApp() else { return (false, "Logic Pro is not running") }
    app.activate()
    let axApp = AXUIElementCreateApplication(app.processIdentifier)
    AXUIElementSetMessagingTimeout(axApp, 2.0)
    closePluginAndFloatingWindows(axApp: axApp)
    guard let tracksWin = findTracksWindow(axApp: axApp) else {
        return (false, "Tracks window not found")
    }
    _ = AXUIElementPerformAction(tracksWin, kAXRaiseAction as CFString)
    usleep(120_000)

    if let bar = params["bar"] as? Int {
        var gotoParams: [String: Any] = ["bar": bar]
        if let beat = params["beat"] as? Int {
            gotoParams["beat"] = beat
        }
        let (ok, detail) = executeGotoBar(gotoParams)
        if !ok {
            return (false, "goto_bar before split failed: \(detail)")
        }
    }

    // Prefer Tracks area local menu button 'Edit' > 'Split' > 'Regions at Playhead'.
    if let editBtn = bfsFind(tracksWin, maxNodes: 1500, match: {
        axCopyString($0, kAXRoleAttribute as CFString) == "AXMenuButton"
            && axCopyString($0, kAXDescriptionAttribute as CFString) == "Edit"
    }) {
        let editRect = axFrameRect(editBtn)
        let anchor = CGPoint(x: editRect.midX, y: editRect.maxY)
        _ = AXUIElementPerformAction(editBtn, kAXPressAction as CFString)
        usleep(250_000)
        if findOpenAXMenu(root: tracksWin, axApp: axApp, anchorPoint: anchor) != nil {
            if navigateOpenAXMenu(root: tracksWin, axApp: axApp, path: ["Split", "Regions at Playhead"], anchorPoint: anchor) == nil {
                usleep(180_000)
                return (true, "split regions at playhead via Tracks Edit > Split > Regions at Playhead")
            }
            _ = postKeystroke(key: "escape", modifiers: [])
            usleep(120_000)
        }
    }

    if let err = postKeystroke(key: "t", modifiers: ["cmd"]) {
        return (false, err)
    }
    usleep(180_000)
    return (true, "split regions at playhead via Cmd+T fallback")
}

// MARK: - Commands

func cmdCheckPermissions() -> Never {
    let trusted = checkAccessibilityTrusted()
    let postEvent = CGPreflightPostEventAccess()
    let logicApp = findLogicApp()
    let version = readLogicVersion(runningApp: logicApp)
    let report = PermissionsReport(
        accessibility_trusted: trusted,
        post_event_access: postEvent,
        logic_running: logicApp != nil,
        logic_pid: logicApp?.processIdentifier,
        logic_bundle_id: logicBundleID,
        logic_version: version,
        remediation: trusted ? "" : tccRemediation
    )
    emitJSON(report, exitCode: 0)
}

func cmdInspectUI() -> Never {
    guard checkAccessibilityTrusted() else {
        emitUntrusted(message: "Accessibility permission is required before inspecting Logic Pro UI.")
    }
    guard let logicApp = findLogicApp() else {
        emitJSON(
            AXErrorPayload(
                error: "logic_not_running",
                message: "Logic Pro (\(logicBundleID)) is not running.",
                accessibility_trusted: true,
                post_event_access: CGPreflightPostEventAccess(),
                remediation: "Launch Logic Pro before invoking --inspect-ui."
            ),
            exitCode: 1
        )
    }

    let axApp = AXUIElementCreateApplication(logicApp.processIdentifier)
    AXUIElementSetMessagingTimeout(axApp, 2.0)

    let axWindows = axCopyElements(axApp, kAXWindowsAttribute as CFString)
    let windows: [WindowSummary] = axWindows.map { win in
        let pos = axCopyPoint(win, kAXPositionAttribute as CFString)
        let sz = axCopySize(win, kAXSizeAttribute as CFString)
        return WindowSummary(
            title: axCopyString(win, kAXTitleAttribute as CFString),
            role: axCopyString(win, kAXRoleAttribute as CFString),
            subrole: axCopyString(win, kAXSubroleAttribute as CFString),
            x: Double(pos.x),
            y: Double(pos.y),
            width: Double(sz.width),
            height: Double(sz.height)
        )
    }

    var menuTitles: [String] = []
    var menuBarRef: CFTypeRef?
    if AXUIElementCopyAttributeValue(axApp, kAXMenuBarAttribute as CFString, &menuBarRef) == .success,
       let mbRaw = menuBarRef,
       CFGetTypeID(mbRaw) == AXUIElementGetTypeID() {
        let menuBar = unsafeDowncast(mbRaw, to: AXUIElement.self)
        menuTitles = axCopyElements(menuBar, kAXChildrenAttribute as CFString).compactMap { el in
            let title = axCopyString(el, kAXTitleAttribute as CFString)
            return title.isEmpty ? nil : title
        }
    }

    var trackHints: [String] = []
    if let tracksWin = findTracksWindow(axApp: axApp) {
        let items = trackItemsInHeader(tracksWin: tracksWin)
        if !items.isEmpty {
            trackHints = items.map { axCopyString($0, kAXDescriptionAttribute as CFString) }
        } else {
            trackHints = collectTrackHints(from: tracksWin)
        }
    }

    emitJSON(
        UIInspection(
            logic_running: true,
            logic_pid: logicApp.processIdentifier,
            logic_version: readLogicVersion(runningApp: logicApp),
            windows: windows,
            menus: menuTitles,
            track_hints: trackHints
        ),
        exitCode: 0
    )
}

func cmdDryRun(planPath: String) -> Never {
    let (stepsOpt, err) = loadAndValidatePlan(path: planPath)
    guard let steps = stepsOpt else {
        emitJSON(
            AXErrorPayload(
                error: "invalid_plan",
                message: err ?? "Invalid plan",
                accessibility_trusted: checkAccessibilityTrusted(),
                post_event_access: CGPreflightPostEventAccess(),
                remediation: "Fix the JSON action plan and retry --dry-run."
            ),
            exitCode: 1
        )
    }
    let planned = steps.map {
        PlannedStepOutput(
            index: $0.index,
            action: $0.action,
            method: $0.method,
            description: $0.description,
            status: "planned",
            detail: nil
        )
    }
    emitJSON(
        DryRunResponse(
            dry_run: true,
            plan_path: URL(fileURLWithPath: planPath).standardizedFileURL.path,
            step_count: planned.count,
            steps: planned,
            accessibility_trusted: checkAccessibilityTrusted(),
            post_event_access: CGPreflightPostEventAccess()
        ),
        exitCode: 0
    )
}

func cmdExecute(planPath: String) -> Never {
    // Contract: check AXIsProcessTrusted() FIRST and exit 2 with remediation JSON if false.
    guard checkAccessibilityTrusted() else {
        emitUntrusted(message: "Refusing to execute GUI actions without macOS Accessibility trust.")
    }

    let (stepsOpt, err) = loadAndValidatePlan(path: planPath)
    guard let steps = stepsOpt else {
        emitJSON(
            ExecuteResponse(
                ok: false,
                executed: false,
                plan_path: planPath,
                step_count: 0,
                results: [],
                error: err ?? "Invalid plan"
            ),
            exitCode: 1
        )
    }

    var results: [PlannedStepOutput] = []
    for step in steps {
        let (ok, detail) = executeStep(step)
        results.append(
            PlannedStepOutput(
                index: step.index,
                action: step.action,
                method: step.method,
                description: step.description,
                status: ok ? "ok" : "error",
                detail: detail
            )
        )
        if !ok {
            emitJSON(
                ExecuteResponse(
                    ok: false,
                    executed: true,
                    plan_path: URL(fileURLWithPath: planPath).standardizedFileURL.path,
                    step_count: steps.count,
                    results: results,
                    error: "Step \(step.index) (\(step.action)) failed: \(detail)"
                ),
                exitCode: 1
            )
        }
    }

    emitJSON(
        ExecuteResponse(
            ok: true,
            executed: true,
            plan_path: URL(fileURLWithPath: planPath).standardizedFileURL.path,
            step_count: steps.count,
            results: results,
            error: nil
        ),
        exitCode: 0
    )
}

// MARK: - Entry Point

let rawArgs = Array(CommandLine.arguments.dropFirst())
let (modes, values, unknownFlags) = parseArgs(rawArgs)

if modes.contains("--help") || modes.contains("-h") {
    printUsage()
    exit(0)
}

if !unknownFlags.isEmpty {
    printUsage()
    emitJSON(
        AXErrorPayload(
            error: "unknown_flag",
            message: "Unknown flag(s): \(unknownFlags.joined(separator: ", "))",
            accessibility_trusted: checkAccessibilityTrusted(),
            post_event_access: CGPreflightPostEventAccess(),
            remediation: "Run logic-ax --help to see supported flags."
        ),
        exitCode: 1
    )
}

let selectedModes = ["--check-permissions", "--inspect-ui", "--dry-run", "--execute"].filter { modes.contains($0) }
if selectedModes.count > 1 {
    emitJSON(
        AXErrorPayload(
            error: "conflicting_modes",
            message: "Pass only one mode flag; got: \(selectedModes.joined(separator: ", "))",
            accessibility_trusted: checkAccessibilityTrusted(),
            post_event_access: CGPreflightPostEventAccess(),
            remediation: "Invoke logic-ax with a single mode flag."
        ),
        exitCode: 1
    )
}

if modes.contains("missing_plan_value") {
    printUsage()
    emitJSON(
        AXErrorPayload(
            error: "missing_plan",
            message: "--plan requires a file path argument",
            accessibility_trusted: checkAccessibilityTrusted(),
            post_event_access: CGPreflightPostEventAccess(),
            remediation: "Pass --plan <path/to/ax_plan.json>."
        ),
        exitCode: 1
    )
}

if modes.contains("--check-permissions") {
    cmdCheckPermissions()
} else if modes.contains("--inspect-ui") {
    cmdInspectUI()
} else if modes.contains("--dry-run") {
    guard let planPath = values["plan"], !planPath.isEmpty else {
        printUsage()
        emitJSON(
            AXErrorPayload(
                error: "missing_plan",
                message: "--dry-run requires --plan <ax_plan.json>",
                accessibility_trusted: checkAccessibilityTrusted(),
                post_event_access: CGPreflightPostEventAccess(),
                remediation: "Pass --plan <path/to/ax_plan.json>."
            ),
            exitCode: 1
        )
    }
    cmdDryRun(planPath: planPath)
} else if modes.contains("--execute") {
    guard let planPath = values["plan"], !planPath.isEmpty else {
        printUsage()
        emitJSON(
            AXErrorPayload(
                error: "missing_plan",
                message: "--execute requires --plan <ax_plan.json>",
                accessibility_trusted: checkAccessibilityTrusted(),
                post_event_access: CGPreflightPostEventAccess(),
                remediation: "Pass --plan <path/to/ax_plan.json>."
            ),
            exitCode: 1
        )
    }
    cmdExecute(planPath: planPath)
} else {
    printUsage()
    emitJSON(
        AXErrorPayload(
            error: "missing_mode",
            message: "Specify one of: --check-permissions, --inspect-ui, --dry-run, --execute",
            accessibility_trusted: checkAccessibilityTrusted(),
            post_event_access: CGPreflightPostEventAccess(),
            remediation: tccRemediation
        ),
        exitCode: 1
    )
}
