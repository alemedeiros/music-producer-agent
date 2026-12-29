import CoreMIDI
import Foundation

// Read-only CoreMIDI bridge + strictly gated 2-byte Program Change sender.
// ZERO SysEx transmit, ZERO CoreBluetooth/BLE, ZERO IOKit/firmware/OTA write paths.

// MARK: - Helpers

private func emitJSON(_ object: [String: Any]) {
    guard JSONSerialization.isValidJSONObject(object),
          let data = try? JSONSerialization.data(withJSONObject: object, options: [.prettyPrinted, .sortedKeys]),
          let text = String(data: data, encoding: .utf8) else {
        print("{\"error\":\"json_encoding_failed\",\"ok\":false}")
        return
    }
    print(text)
}

private func fail(_ error: String, detail: String, code: Int32 = 1) -> Never {
    emitJSON(["ok": false, "error": error, "detail": detail])
    exit(code)
}

private func midiString(_ obj: MIDIObjectRef, _ prop: CFString) -> String {
    var value: Unmanaged<CFString>?
    let status = MIDIObjectGetStringProperty(obj, prop, &value)
    guard status == noErr, let cf = value else {
        return ""
    }
    return cf.takeRetainedValue() as String
}

private func midiInt(_ obj: MIDIObjectRef, _ prop: CFString) -> Int32 {
    var value: Int32 = 0
    let status = MIDIObjectGetIntegerProperty(obj, prop, &value)
    return status == noErr ? value : 0
}

private func isOffline(_ obj: MIDIObjectRef) -> Bool {
    midiInt(obj, kMIDIPropertyOffline) != 0
}

private struct EndpointRecord {
    let ref: MIDIEndpointRef
    let uid: Int32
    let name: String
    let offline: Bool
    let deviceUID: Int32
    let deviceName: String
    let manufacturer: String
    let model: String

    func toJSON() -> [String: Any] {
        [
            "uid": Int(uid),
            "name": name,
            "offline": offline,
            "device_uid": Int(deviceUID),
            "device_name": deviceName,
            "manufacturer": manufacturer,
            "model": model,
        ]
    }
}

private func enumerateAll() -> (devices: [[String: Any]], sources: [EndpointRecord], destinations: [EndpointRecord]) {
    var deviceList: [[String: Any]] = []
    var sources: [EndpointRecord] = []
    var destinations: [EndpointRecord] = []

    let deviceCount = MIDIGetNumberOfDevices()
    for dIdx in 0..<deviceCount {
        let dev = MIDIGetDevice(dIdx)
        guard dev != 0 else { continue }
        let devUID = midiInt(dev, kMIDIPropertyUniqueID)
        let devName = midiString(dev, kMIDIPropertyName)
        let mfg = midiString(dev, kMIDIPropertyManufacturer)
        let model = midiString(dev, kMIDIPropertyModel)
        let devOffline = isOffline(dev)

        var entityList: [[String: Any]] = []
        let entityCount = MIDIDeviceGetNumberOfEntities(dev)
        for eIdx in 0..<entityCount {
            let ent = MIDIDeviceGetEntity(dev, eIdx)
            guard ent != 0 else { continue }
            let entName = midiString(ent, kMIDIPropertyName)

            var entSources: [[String: Any]] = []
            let srcCount = MIDIEntityGetNumberOfSources(ent)
            for sIdx in 0..<srcCount {
                let src = MIDIEntityGetSource(ent, sIdx)
                guard src != 0 else { continue }
                let rec = EndpointRecord(
                    ref: src,
                    uid: midiInt(src, kMIDIPropertyUniqueID),
                    name: midiString(src, kMIDIPropertyName),
                    offline: devOffline || isOffline(src),
                    deviceUID: devUID,
                    deviceName: devName,
                    manufacturer: mfg,
                    model: model
                )
                sources.append(rec)
                entSources.append([
                    "uid": Int(rec.uid),
                    "name": rec.name,
                    "offline": rec.offline,
                ])
            }

            var entDests: [[String: Any]] = []
            let dstCount = MIDIEntityGetNumberOfDestinations(ent)
            for tIdx in 0..<dstCount {
                let dst = MIDIEntityGetDestination(ent, tIdx)
                guard dst != 0 else { continue }
                let rec = EndpointRecord(
                    ref: dst,
                    uid: midiInt(dst, kMIDIPropertyUniqueID),
                    name: midiString(dst, kMIDIPropertyName),
                    offline: devOffline || isOffline(dst),
                    deviceUID: devUID,
                    deviceName: devName,
                    manufacturer: mfg,
                    model: model
                )
                destinations.append(rec)
                entDests.append([
                    "uid": Int(rec.uid),
                    "name": rec.name,
                    "offline": rec.offline,
                ])
            }

            entityList.append([
                "name": entName,
                "sources": entSources,
                "destinations": entDests,
            ])
        }

        deviceList.append([
            "uid": Int(devUID),
            "name": devName,
            "manufacturer": mfg,
            "model": model,
            "offline": devOffline,
            "entity_count": entityList.count,
            "entities": entityList,
        ])
    }

    return (deviceList, sources, destinations)
}

private func resolveEndpoint(uid: Int32, from records: [EndpointRecord], kind: String) -> EndpointRecord {
    // Exact endpoint UID match takes precedence.
    let directMatches = records.filter { $0.uid == uid }
    if !directMatches.isEmpty {
        if directMatches.count > 1 {
            fail("ambiguous_uid", detail: "Multiple \(kind) endpoints matched uid \(uid)")
        }
        let rec = directMatches[0]
        if rec.offline {
            fail("device_offline", detail: "\(kind) uid \(uid) (\(rec.name)) is offline")
        }
        return rec
    }

    // Fallback: match parent device UID if it resolves unambiguously to one endpoint.
    let deviceMatches = records.filter { $0.deviceUID == uid }
    if deviceMatches.isEmpty {
        fail("uid_not_found", detail: "No CoreMIDI \(kind) or device matched uid \(uid)")
    }
    let onlineMatches = deviceMatches.filter { !$0.offline }
    if onlineMatches.isEmpty {
        fail("device_offline", detail: "Device uid \(uid) matched \(deviceMatches.count) \(kind) endpoint(s), all offline")
    }
    if onlineMatches.count > 1 {
        fail("ambiguous_uid", detail: "Device uid \(uid) has \(onlineMatches.count) online \(kind) endpoints; pass exact endpoint uid")
    }
    return onlineMatches[0]
}

// MARK: - Subcommands

private func runList() {
    let result = enumerateAll()
    emitJSON([
        "ok": true,
        "device_count": result.devices.count,
        "source_count": result.sources.count,
        "destination_count": result.destinations.count,
        "devices": result.devices,
        "sources": result.sources.map { $0.toJSON() },
        "destinations": result.destinations.map { $0.toJSON() },
    ])
}

private final class PacketCollector: @unchecked Sendable {
    private let lock = NSLock()
    private var entries: [[String: Any]] = []
    private let startTime = Date()

    func record(bytes: [UInt8]) {
        guard !bytes.isEmpty else { return }
        let elapsedMs = Int((Date().timeIntervalSince(startTime) * 1000.0).rounded())
        let hex = bytes.map { String(format: "%02X", $0) }.joined(separator: " ")
        let isSysEx = bytes.first == 240 // SysEx status byte (read-only capture tag)
        lock.lock()
        entries.append([
            "t_ms": elapsedMs,
            "length": bytes.count,
            "is_sysex": isSysEx,
            "hex": hex,
        ])
        lock.unlock()
    }

    func snapshot() -> [[String: Any]] {
        lock.lock()
        defer { lock.unlock() }
        return entries
    }
}

private func extractPacketBytes(packetList: UnsafePointer<MIDIPacketList>) -> [[UInt8]] {
    var output: [[UInt8]] = []
    let numPackets = Int(packetList.pointee.numPackets)
    var packetPtr = UnsafeRawPointer(packetList)
        .advanced(by: MemoryLayout.offset(of: \MIDIPacketList.packet)!)
        .assumingMemoryBound(to: MIDIPacket.self)
    for _ in 0..<numPackets {
        let length = Int(packetPtr.pointee.length)
        if length > 0 {
            let bytesPtr = UnsafeRawPointer(packetPtr)
                .advanced(by: MemoryLayout.offset(of: \MIDIPacket.data)!)
                .assumingMemoryBound(to: UInt8.self)
            let bytes = Array(UnsafeBufferPointer(start: bytesPtr, count: length))
            output.append(bytes)
        }
        packetPtr = UnsafePointer(MIDIPacketNext(packetPtr))
    }
    return output
}

private func runMonitor(uid: Int32, seconds: Int) {
    let all = enumerateAll()
    let source = resolveEndpoint(uid: uid, from: all.sources, kind: "source")

    var client: MIDIClientRef = 0
    let clientStatus = MIDIClientCreate("music-producer-agent-monitor" as CFString, nil, nil, &client)
    guard clientStatus == noErr else {
        fail("coremidi_client_failed", detail: "MIDIClientCreate failed with OSStatus \(clientStatus)")
    }
    defer { MIDIClientDispose(client) }

    let collector = PacketCollector()
    var inPort: MIDIPortRef = 0
    let portStatus = MIDIInputPortCreateWithBlock(client, "monitor-in" as CFString, &inPort) { packetList, _ in
        for packetBytes in extractPacketBytes(packetList: packetList) {
            collector.record(bytes: packetBytes)
        }
    }
    guard portStatus == noErr else {
        fail("coremidi_port_failed", detail: "MIDIInputPortCreateWithBlock failed with OSStatus \(portStatus)")
    }
    defer { MIDIPortDispose(inPort) }

    let connStatus = MIDIPortConnectSource(inPort, source.ref, nil)
    guard connStatus == noErr else {
        fail("coremidi_connect_failed", detail: "MIDIPortConnectSource failed with OSStatus \(connStatus)")
    }
    defer { MIDIPortDisconnectSource(inPort, source.ref) }

    let deadline = Date().addingTimeInterval(TimeInterval(seconds))
    while Date() < deadline {
        RunLoop.current.run(mode: .default, before: min(deadline, Date().addingTimeInterval(0.1)))
    }

    let packets = collector.snapshot()
    emitJSON([
        "ok": true,
        "mode": "read-only-monitor",
        "source": source.toJSON(),
        "seconds": seconds,
        "packet_count": packets.count,
        "packets": packets,
    ])
}

private func runPC(uid: Int32?, channel: Int, program: Int, execute: Bool) {
    guard (1...16).contains(channel) else {
        fail("invalid_channel", detail: "Channel must be 1..16, got \(channel)")
    }
    guard (0...35).contains(program) else {
        fail("invalid_program", detail: "Program must be 0..35 for Tank-B (1A..9D), got \(program)")
    }

    let statusByte: UInt8 = 0xC0 | UInt8(channel - 1)
    let programByte: UInt8 = UInt8(program)
    let bytes: [UInt8] = [statusByte, programByte]
    let bytesHex = bytes.map { String(format: "%02X", $0) }

    if !execute {
        var uidStatus = "omitted"
        var destInfo: [String: Any] = [:]
        if let targetUID = uid {
            let all = enumerateAll()
            let direct = all.destinations.filter { $0.uid == targetUID }
            let byDev = all.destinations.filter { $0.deviceUID == targetUID }
            let matches = direct.isEmpty ? byDev : direct
            if matches.isEmpty {
                uidStatus = "not_found"
            } else if matches.allSatisfy({ $0.offline }) {
                uidStatus = "offline"
            } else if matches.filter({ !$0.offline }).count > 1 {
                uidStatus = "ambiguous"
            } else if let online = matches.first(where: { !$0.offline }) {
                uidStatus = "online"
                destInfo = online.toJSON()
            }
        }
        emitJSON([
            "ok": true,
            "dry_run": true,
            "executed": false,
            "uid": uid.map { Int($0) } as Any? ?? NSNull(),
            "uid_status": uidStatus,
            "destination": destInfo.isEmpty ? NSNull() : destInfo,
            "channel": channel,
            "program": program,
            "bytes": bytes.map { Int($0) },
            "bytes_hex": bytesHex,
        ])
        return
    }

    guard let targetUID = uid else {
        fail("missing_uid", detail: "Refusing --execute without explicit --uid <id>")
    }

    let all = enumerateAll()
    let dest = resolveEndpoint(uid: targetUID, from: all.destinations, kind: "destination")

    var client: MIDIClientRef = 0
    let clientStatus = MIDIClientCreate("music-producer-agent-pc" as CFString, nil, nil, &client)
    guard clientStatus == noErr else {
        fail("coremidi_client_failed", detail: "MIDIClientCreate failed with OSStatus \(clientStatus)")
    }
    defer { MIDIClientDispose(client) }

    var outPort: MIDIPortRef = 0
    let portStatus = MIDIOutputPortCreate(client, "pc-out" as CFString, &outPort)
    guard portStatus == noErr else {
        fail("coremidi_port_failed", detail: "MIDIOutputPortCreate failed with OSStatus \(portStatus)")
    }
    defer { MIDIPortDispose(outPort) }

    // Transmit strictly 2-byte Program Change: [0xC0 | (ch-1), program].
    var packetList = MIDIPacketList()
    let packet = MIDIPacketListInit(&packetList)
    _ = MIDIPacketListAdd(&packetList, MemoryLayout<MIDIPacketList>.size, packet, 0, bytes.count, bytes)
    let sendStatus = MIDISend(outPort, dest.ref, &packetList)
    guard sendStatus == noErr else {
        fail("midi_send_failed", detail: "MIDISend failed with OSStatus \(sendStatus)")
    }

    emitJSON([
        "ok": true,
        "dry_run": false,
        "executed": true,
        "destination": dest.toJSON(),
        "channel": channel,
        "program": program,
        "bytes": bytes.map { Int($0) },
        "bytes_hex": bytesHex,
    ])
}

private func printHelp() {
    let usage = """
    midi-bridge — Read-only CoreMIDI inspector + gated 2-byte Program Change sender

    Usage:
      midi-bridge list [--json]
      midi-bridge monitor --uid <id> [--seconds N] [--json]
      midi-bridge pc [--uid <id>] --channel <1..16> --program <0..35> [--execute] [--json]
      midi-bridge --help

    Safety:
      - Zero SysEx/OTA/BLE/firmware write code paths exist in this binary.
      - `pc` defaults to dry-run and refuses `--execute` when --uid is missing, offline,
        ambiguous, or non-matching (exit 1).
    """
    print(usage)
}

private func nextValue(_ args: [String], index: inout Int, flag: String) -> String {
    let next = index + 1
    guard next < args.count else {
        fail("missing_value", detail: "Flag \(flag) requires a value")
    }
    let val = args[next]
    if val.hasPrefix("--") {
        // Allow negative integer UIDs (CoreMIDI UIDs can be negative Int32 values).
        if flag == "--uid", Int32(val) != nil {
            index = next
            return val
        }
        fail("missing_value", detail: "Flag \(flag) requires a value, got \(val)")
    }
    index = next
    return val
}

private func parseIntArg(_ raw: String, flag: String) -> Int {
    guard let val = Int(raw) else {
        fail("invalid_int", detail: "Flag \(flag) expects an integer, got \(raw)")
    }
    return val
}

private func parseInt32Arg(_ raw: String, flag: String) -> Int32 {
    guard let val = Int32(raw) else {
        fail("invalid_uid", detail: "Flag \(flag) expects a 32-bit integer UID, got \(raw)")
    }
    return val
}

// MARK: - Main

let args = Array(CommandLine.arguments.dropFirst())
guard let subcommand = args.first else {
    fail("missing_subcommand", detail: "Expected one of: list, monitor, pc, --help")
}

switch subcommand {
case "--help", "-h", "help":
    printHelp()
    exit(0)

case "list":
    var i = 1
    while i < args.count {
        let arg = args[i]
        if arg == "--json" {
            i += 1
        } else {
            fail("unknown_flag", detail: "Unknown flag for list: \(arg)")
        }
    }
    runList()

case "monitor":
    var uid: Int32?
    var seconds = 15
    var i = 1
    while i < args.count {
        let arg = args[i]
        switch arg {
        case "--uid":
            uid = parseInt32Arg(nextValue(args, index: &i, flag: "--uid"), flag: "--uid")
        case "--seconds":
            seconds = parseIntArg(nextValue(args, index: &i, flag: "--seconds"), flag: "--seconds")
        case "--json":
            break
        default:
            fail("unknown_flag", detail: "Unknown flag for monitor: \(arg)")
        }
        i += 1
    }
    guard let targetUID = uid else {
        fail("missing_uid", detail: "monitor requires --uid <id>")
    }
    guard seconds > 0 else {
        fail("invalid_seconds", detail: "--seconds must be positive, got \(seconds)")
    }
    runMonitor(uid: targetUID, seconds: seconds)

case "pc":
    var uid: Int32?
    var channel: Int?
    var program: Int?
    var execute = false
    var i = 1
    while i < args.count {
        let arg = args[i]
        switch arg {
        case "--uid":
            uid = parseInt32Arg(nextValue(args, index: &i, flag: "--uid"), flag: "--uid")
        case "--channel":
            channel = parseIntArg(nextValue(args, index: &i, flag: "--channel"), flag: "--channel")
        case "--program":
            program = parseIntArg(nextValue(args, index: &i, flag: "--program"), flag: "--program")
        case "--execute":
            execute = true
        case "--dry-run":
            execute = false
        case "--json":
            break
        default:
            fail("unknown_flag", detail: "Unknown flag for pc: \(arg)")
        }
        i += 1
    }
    guard let ch = channel else {
        fail("missing_channel", detail: "pc requires --channel <1..16>")
    }
    guard let pg = program else {
        fail("missing_program", detail: "pc requires --program <0..35>")
    }
    runPC(uid: uid, channel: ch, program: pg, execute: execute)

default:
    fail("unknown_subcommand", detail: "Unknown subcommand: \(subcommand). Expected list, monitor, pc, or --help.")
}
