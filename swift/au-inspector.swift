import AudioToolbox
import CoreFoundation
import Foundation

// MARK: - Codable Output Models

struct AUUnitInfo: Codable, Sendable {
    let type: String
    let subtype: String
    let manufacturer: String
    let type_code: UInt32
    let subtype_code: UInt32
    let manufacturer_code: UInt32
    let name: String
    let manufacturer_name: String
    let plugin_name: String
    let version: String
    let is_v3: Bool
    let sandbox_safe: Bool
}

struct AUListResponse: Codable, Sendable {
    let count: Int
    let units: [AUUnitInfo]
}

struct AUPresetInfo: Codable, Sendable {
    let number: Int
    let name: String
}

struct AUParamInfo: Codable, Sendable {
    let id: UInt32
    let name: String
    let min: Double
    let max: Double
    let `default`: Double
    let unit: String
}

struct AUInspectResponse: Codable, Sendable {
    let unit: AUUnitInfo?
    let factory_presets: [AUPresetInfo]
    let parameters: [AUParamInfo]
    let error: String?

    enum CodingKeys: String, CodingKey {
        case unit, factory_presets, parameters, error
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        if let unit { try c.encode(unit, forKey: .unit) } else { try c.encodeNil(forKey: .unit) }
        try c.encode(factory_presets, forKey: .factory_presets)
        try c.encode(parameters, forKey: .parameters)
        if let error { try c.encode(error, forKey: .error) } else { try c.encodeNil(forKey: .error) }
    }
}

struct AUExportResponse: Codable, Sendable {
    let ok: Bool
    let out: String
    let bytes: Int
    let name: String?
    let preset_number: Int?
    let error: String?

    enum CodingKeys: String, CodingKey {
        case ok, out, bytes, name, preset_number, error
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(ok, forKey: .ok)
        try c.encode(out, forKey: .out)
        try c.encode(bytes, forKey: .bytes)
        if let name { try c.encode(name, forKey: .name) } else { try c.encodeNil(forKey: .name) }
        if let preset_number { try c.encode(preset_number, forKey: .preset_number) } else { try c.encodeNil(forKey: .preset_number) }
        if let error { try c.encode(error, forKey: .error) } else { try c.encodeNil(forKey: .error) }
    }
}

struct AUErrorResponse: Codable, Sendable {
    let error: String
}

// MARK: - Helpers

func fourCCString(_ code: OSType) -> String {
    let bytes: [UInt8] = [
        UInt8((code >> 24) & 0xFF),
        UInt8((code >> 16) & 0xFF),
        UInt8((code >> 8) & 0xFF),
        UInt8(code & 0xFF),
    ]
    return String(bytes: bytes, encoding: .macOSRoman) ?? String(format: "0x%08x", code)
}

func parseFourCC(_ s: String) -> OSType? {
    guard let data = s.data(using: .macOSRoman), data.count == 4 else { return nil }
    var result: OSType = 0
    for b in data {
        result = (result << 8) | OSType(b)
    }
    return result
}

func formatVersion(_ v: UInt32) -> String {
    let major = (v >> 16) & 0xFFFF
    let minor = (v >> 8) & 0xFF
    let patch = v & 0xFF
    return "\(major).\(minor).\(patch)"
}

func copyComponentName(_ comp: AudioComponent) -> String {
    var cfName: Unmanaged<CFString>?
    let status = AudioComponentCopyName(comp, &cfName)
    guard status == noErr, let str = cfName?.takeRetainedValue() else {
        return "(unknown)"
    }
    return str as String
}

func splitManufacturerAndPlugin(_ fullName: String) -> (String, String) {
    if let range = fullName.range(of: ": ") {
        let mfr = String(fullName[..<range.lowerBound])
        let plugin = String(fullName[range.upperBound...])
        return (mfr, plugin)
    }
    return ("", fullName)
}

func unitInfo(from comp: AudioComponent) -> AUUnitInfo {
    var outDesc = AudioComponentDescription()
    AudioComponentGetDescription(comp, &outDesc)
    var version: UInt32 = 0
    AudioComponentGetVersion(comp, &version)
    let fullName = copyComponentName(comp)
    let (mfrName, pluginName) = splitManufacturerAndPlugin(fullName)
    let isV3 = (outDesc.componentFlags & AudioComponentFlags.isV3AudioUnit.rawValue) != 0
    let sandboxSafe = (outDesc.componentFlags & AudioComponentFlags.sandboxSafe.rawValue) != 0
    return AUUnitInfo(
        type: fourCCString(outDesc.componentType),
        subtype: fourCCString(outDesc.componentSubType),
        manufacturer: fourCCString(outDesc.componentManufacturer),
        type_code: outDesc.componentType,
        subtype_code: outDesc.componentSubType,
        manufacturer_code: outDesc.componentManufacturer,
        name: fullName,
        manufacturer_name: mfrName,
        plugin_name: pluginName,
        version: formatVersion(version),
        is_v3: isV3,
        sandbox_safe: sandboxSafe
    )
}

func parameterUnitName(_ unit: AudioUnitParameterUnit) -> String {
    switch unit {
    case .generic: return "generic"
    case .indexed: return "indexed"
    case .boolean: return "boolean"
    case .percent: return "percent"
    case .seconds: return "seconds"
    case .sampleFrames: return "sample_frames"
    case .phase: return "phase"
    case .rate: return "rate"
    case .hertz: return "hertz"
    case .cents: return "cents"
    case .relativeSemiTones: return "semitones"
    case .midiNoteNumber: return "midi_note"
    case .midiController: return "midi_cc"
    case .decibels: return "decibels"
    case .linearGain: return "linear_gain"
    case .degrees: return "degrees"
    case .equalPowerCrossfade: return "crossfade"
    case .mixerFaderCurve1: return "fader_curve"
    case .pan: return "pan"
    case .meters: return "meters"
    case .absoluteCents: return "absolute_cents"
    case .octaves: return "octaves"
    case .BPM: return "bpm"
    case .beats: return "beats"
    case .milliseconds: return "milliseconds"
    case .ratio: return "ratio"
    case .customUnit: return "custom"
    case .midi2Controller: return "midi2_cc"
    @unknown default: return "unknown_\(unit.rawValue)"
    }
}

func finiteDouble(_ value: Float) -> Double {
    let d = Double(value)
    return d.isFinite ? d : 0.0
}

func emitJSON<T: Encodable>(_ value: T, exitCode: Int32 = 0) -> Int32 {
    let encoder = JSONEncoder()
    encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
    do {
        let data = try encoder.encode(value)
        if let text = String(data: data, encoding: .utf8) {
            print(text)
        }
        return exitCode
    } catch {
        print("{\"error\":\"json_encode_failed\"}")
        return 1
    }
}

func printUsage() {
    let usage = """
    Usage:
      au-inspector list [--type aumu|aufx|aumf|aumi]
      au-inspector inspect --type <4cc> --subtype <4cc> --manufacturer <4cc>
      au-inspector export-preset --type <4cc> --subtype <4cc> --manufacturer <4cc> --out <path.aupreset> [--preset-number <n>] [--name <label>]
    """
    FileHandle.standardError.write(Data((usage + "\n").utf8))
}

func parseFlags(_ args: [String], allowedKeys: Set<String>) -> (flags: [String: String], error: String?) {
    var flags: [String: String] = [:]
    var i = 0
    while i < args.count {
        let token = args[i]
        guard token.hasPrefix("--") else {
            return (flags, "Unexpected argument '\(token)'")
        }
        let key = String(token.dropFirst(2))
        guard allowedKeys.contains(key) else {
            return (flags, "Unknown flag '--\(key)'")
        }
        guard i + 1 < args.count, !args[i + 1].hasPrefix("--") else {
            return (flags, "Flag '--\(key)' requires a value")
        }
        flags[key] = args[i + 1]
        i += 2
    }
    return (flags, nil)
}

let supportedTypes: [(String, OSType)] = [
    ("aumu", kAudioUnitType_MusicDevice),
    ("aufx", kAudioUnitType_Effect),
    ("aumf", kAudioUnitType_MusicEffect),
    ("aumi", kAudioUnitType_MIDIProcessor),
]

func findComponent(type: String, subtype: String, manufacturer: String) -> (AudioComponent?, String?) {
    guard let typeCode = parseFourCC(type) else {
        return (nil, "Invalid --type FourCC '\(type)'; expected exactly 4 characters")
    }
    guard let subCode = parseFourCC(subtype) else {
        return (nil, "Invalid --subtype FourCC '\(subtype)'; expected exactly 4 characters")
    }
    guard let mfrCode = parseFourCC(manufacturer) else {
        return (nil, "Invalid --manufacturer FourCC '\(manufacturer)'; expected exactly 4 characters")
    }
    var desc = AudioComponentDescription(
        componentType: typeCode,
        componentSubType: subCode,
        componentManufacturer: mfrCode,
        componentFlags: 0,
        componentFlagsMask: 0
    )
    guard let comp = AudioComponentFindNext(nil, &desc) else {
        return (nil, "Audio Unit not found: \(type) \(subtype) \(manufacturer)")
    }
    return (comp, nil)
}

func readFactoryPresets(_ au: AudioUnit) -> [AUPresetInfo] {
    // kAudioUnitProperty_FactoryPresets returns a +1 retained CFArray in CoreAudio.
    var presetsRef: Unmanaged<CFArray>?
    var propSize = UInt32(MemoryLayout<Unmanaged<CFArray>?>.size)
    let status = AudioUnitGetProperty(
        au,
        kAudioUnitProperty_FactoryPresets,
        kAudioUnitScope_Global,
        0,
        &presetsRef,
        &propSize
    )
    guard status == noErr, let presets = presetsRef?.takeRetainedValue() else {
        return []
    }
    let count = CFArrayGetCount(presets)
    var out: [AUPresetInfo] = []
    out.reserveCapacity(count)
    for i in 0..<count {
        if let raw = CFArrayGetValueAtIndex(presets, i) {
            let preset = raw.assumingMemoryBound(to: AUPreset.self).pointee
            let name = (preset.presetName?.takeUnretainedValue() as String?) ?? ""
            out.append(AUPresetInfo(number: Int(preset.presetNumber), name: name))
        }
    }
    return out
}

func readParameters(_ au: AudioUnit) -> [AUParamInfo] {
    var paramSize: UInt32 = 0
    var writable: DarwinBoolean = false
    let infoStatus = AudioUnitGetPropertyInfo(
        au,
        kAudioUnitProperty_ParameterList,
        kAudioUnitScope_Global,
        0,
        &paramSize,
        &writable
    )
    guard infoStatus == noErr, paramSize > 0 else {
        return []
    }
    let count = Int(paramSize) / MemoryLayout<AudioUnitParameterID>.size
    var paramIDs = [AudioUnitParameterID](repeating: 0, count: count)
    let getStatus = AudioUnitGetProperty(
        au,
        kAudioUnitProperty_ParameterList,
        kAudioUnitScope_Global,
        0,
        &paramIDs,
        &paramSize
    )
    guard getStatus == noErr else {
        return []
    }
    var out: [AUParamInfo] = []
    out.reserveCapacity(count)
    for pid in paramIDs {
        var pInfo = AudioUnitParameterInfo()
        var pInfoSize = UInt32(MemoryLayout<AudioUnitParameterInfo>.size)
        let st = AudioUnitGetProperty(
            au,
            kAudioUnitProperty_ParameterInfo,
            kAudioUnitScope_Global,
            pid,
            &pInfo,
            &pInfoSize
        )
        guard st == noErr else { continue }
        let paramName: String
        if let cfUnmanaged = pInfo.cfNameString {
            if pInfo.flags.contains(.flag_CFNameRelease) {
                paramName = cfUnmanaged.takeRetainedValue() as String
            } else {
                paramName = cfUnmanaged.takeUnretainedValue() as String
            }
        } else {
            // Copy tuple to a local constant to satisfy Swift 6 exclusivity checks.
            let nameTuple = pInfo.name
            let cap = MemoryLayout.size(ofValue: nameTuple)
            paramName = withUnsafePointer(to: nameTuple) { ptr in
                ptr.withMemoryRebound(to: CChar.self, capacity: cap) { cstr in
                    String(cString: cstr)
                }
            }
        }
        out.append(AUParamInfo(
            id: pid,
            name: paramName,
            min: finiteDouble(pInfo.minValue),
            max: finiteDouble(pInfo.maxValue),
            default: finiteDouble(pInfo.defaultValue),
            unit: parameterUnitName(pInfo.unit)
        ))
    }
    return out
}

// MARK: - Commands

func cmdList(_ args: [String]) -> Int32 {
    let (flags, flagErr) = parseFlags(args, allowedKeys: ["type"])
    if let flagErr {
        return emitJSON(AUErrorResponse(error: flagErr), exitCode: 1)
    }
    var selectedTypes = supportedTypes
    if let typeFilter = flags["type"] {
        guard let matched = supportedTypes.first(where: { $0.0 == typeFilter }) else {
            return emitJSON(
                AUErrorResponse(error: "Invalid --type '\(typeFilter)'; expected one of: aumu, aufx, aumf, aumi"),
                exitCode: 1
            )
        }
        selectedTypes = [matched]
    }

    // Zero AU instantiation: strictly AudioComponent metadata calls.
    var units: [AUUnitInfo] = []
    for (_, typeCode) in selectedTypes {
        var desc = AudioComponentDescription(
            componentType: typeCode,
            componentSubType: 0,
            componentManufacturer: 0,
            componentFlags: 0,
            componentFlagsMask: 0
        )
        var comp: AudioComponent? = AudioComponentFindNext(nil, &desc)
        while let c = comp {
            units.append(unitInfo(from: c))
            comp = AudioComponentFindNext(c, &desc)
        }
    }

    units.sort {
        if $0.type != $1.type { return $0.type < $1.type }
        if $0.name != $1.name { return $0.name < $1.name }
        if $0.subtype != $1.subtype { return $0.subtype < $1.subtype }
        return $0.manufacturer < $1.manufacturer
    }

    return emitJSON(AUListResponse(count: units.count, units: units), exitCode: 0)
}

func cmdInspect(_ args: [String]) -> Int32 {
    let (flags, flagErr) = parseFlags(args, allowedKeys: ["type", "subtype", "manufacturer"])
    if let flagErr {
        return emitJSON(
            AUInspectResponse(unit: nil, factory_presets: [], parameters: [], error: flagErr),
            exitCode: 1
        )
    }
    guard let type = flags["type"],
          let subtype = flags["subtype"],
          let manufacturer = flags["manufacturer"] else {
        return emitJSON(
            AUInspectResponse(
                unit: nil,
                factory_presets: [],
                parameters: [],
                error: "Missing required flags: --type <4cc> --subtype <4cc> --manufacturer <4cc>"
            ),
            exitCode: 1
        )
    }

    let (compOpt, findErr) = findComponent(type: type, subtype: subtype, manufacturer: manufacturer)
    guard let comp = compOpt else {
        return emitJSON(
            AUInspectResponse(unit: nil, factory_presets: [], parameters: [], error: findErr),
            exitCode: 1
        )
    }

    let info = unitInfo(from: comp)
    var auOpt: AudioComponentInstance?
    let newStatus = AudioComponentInstanceNew(comp, &auOpt)
    guard newStatus == noErr, let au = auOpt else {
        return emitJSON(
            AUInspectResponse(
                unit: info,
                factory_presets: [],
                parameters: [],
                error: "AudioComponentInstanceNew failed with OSStatus \(newStatus)"
            ),
            exitCode: 1
        )
    }
    defer { AudioComponentInstanceDispose(au) }

    let initStatus = AudioUnitInitialize(au)
    if initStatus != noErr {
        return emitJSON(
            AUInspectResponse(
                unit: info,
                factory_presets: [],
                parameters: [],
                error: "AudioUnitInitialize failed with OSStatus \(initStatus)"
            ),
            exitCode: 1
        )
    }
    defer { AudioUnitUninitialize(au) }

    let presets = readFactoryPresets(au)
    let params = readParameters(au)

    return emitJSON(
        AUInspectResponse(unit: info, factory_presets: presets, parameters: params, error: nil),
        exitCode: 0
    )
}

func cmdExportPreset(_ args: [String]) -> Int32 {
    let (flags, flagErr) = parseFlags(
        args,
        allowedKeys: ["type", "subtype", "manufacturer", "out", "preset-number", "name"]
    )
    if let flagErr {
        return emitJSON(
            AUExportResponse(
                ok: false,
                out: flags["out"] ?? "",
                bytes: 0,
                name: nil,
                preset_number: nil,
                error: flagErr
            ),
            exitCode: 1
        )
    }
    guard let type = flags["type"],
          let subtype = flags["subtype"],
          let manufacturer = flags["manufacturer"],
          let outPath = flags["out"] else {
        return emitJSON(
            AUExportResponse(
                ok: false,
                out: flags["out"] ?? "",
                bytes: 0,
                name: nil,
                preset_number: nil,
                error: "Missing required flags: --type <4cc> --subtype <4cc> --manufacturer <4cc> --out <path.aupreset>"
            ),
            exitCode: 1
        )
    }

    let outURL = URL(fileURLWithPath: outPath).standardizedFileURL.resolvingSymlinksInPath()
    let protectedPrefixes: [String] = [
        FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Music/Logic").resolvingSymlinksInPath().path,
        "/Applications",
        "/System",
        "/usr",
        "/bin",
        "/sbin",
    ]
    for prefix in protectedPrefixes {
        if outURL.path == prefix || outURL.path.hasPrefix(prefix + "/") {
            return emitJSON(
                AUExportResponse(
                    ok: false,
                    out: outPath,
                    bytes: 0,
                    name: nil,
                    preset_number: nil,
                    error: "Refusing to write preset to protected path: \(outURL.path)"
                ),
                exitCode: 1
            )
        }
    }

    var presetNumber: Int32?
    if let rawNum = flags["preset-number"] {
        guard let parsed = Int32(rawNum) else {
            return emitJSON(
                AUExportResponse(
                    ok: false,
                    out: outPath,
                    bytes: 0,
                    name: nil,
                    preset_number: nil,
                    error: "Invalid --preset-number '\(rawNum)'; expected integer"
                ),
                exitCode: 1
            )
        }
        presetNumber = parsed
    }

    let (compOpt, findErr) = findComponent(type: type, subtype: subtype, manufacturer: manufacturer)
    guard let comp = compOpt else {
        return emitJSON(
            AUExportResponse(ok: false, out: outPath, bytes: 0, name: nil, preset_number: nil, error: findErr),
            exitCode: 1
        )
    }

    var auOpt: AudioComponentInstance?
    let newStatus = AudioComponentInstanceNew(comp, &auOpt)
    guard newStatus == noErr, let au = auOpt else {
        return emitJSON(
            AUExportResponse(
                ok: false,
                out: outPath,
                bytes: 0,
                name: nil,
                preset_number: nil,
                error: "AudioComponentInstanceNew failed with OSStatus \(newStatus)"
            ),
            exitCode: 1
        )
    }
    defer { AudioComponentInstanceDispose(au) }

    let initStatus = AudioUnitInitialize(au)
    if initStatus != noErr {
        return emitJSON(
            AUExportResponse(
                ok: false,
                out: outPath,
                bytes: 0,
                name: nil,
                preset_number: nil,
                error: "AudioUnitInitialize failed with OSStatus \(initStatus)"
            ),
            exitCode: 1
        )
    }
    defer { AudioUnitUninitialize(au) }

    var resolvedPresetName: String?
    if let num = presetNumber {
        let factoryPresets = readFactoryPresets(au)
        guard let match = factoryPresets.first(where: { $0.number == Int(num) }) else {
            return emitJSON(
                AUExportResponse(
                    ok: false,
                    out: outPath,
                    bytes: 0,
                    name: nil,
                    preset_number: Int(num),
                    error: "Factory preset number \(num) not found (available: \(factoryPresets.count))"
                ),
                exitCode: 1
            )
        }
        let cfPresetName = match.name as CFString
        let setStatus: OSStatus = withExtendedLifetime(cfPresetName) {
            var preset = AUPreset(
                presetNumber: num,
                presetName: Unmanaged.passUnretained(cfPresetName)
            )
            return withUnsafePointer(to: &preset) { ptr in
                AudioUnitSetProperty(
                    au,
                    kAudioUnitProperty_PresentPreset,
                    kAudioUnitScope_Global,
                    0,
                    ptr,
                    UInt32(MemoryLayout<AUPreset>.size)
                )
            }
        }
        if setStatus != noErr {
            return emitJSON(
                AUExportResponse(
                    ok: false,
                    out: outPath,
                    bytes: 0,
                    name: match.name,
                    preset_number: Int(num),
                    error: "Failed to select factory preset \(num): OSStatus \(setStatus)"
                ),
                exitCode: 1
            )
        }
        resolvedPresetName = match.name
    }

    var classInfoRef: Unmanaged<CFDictionary>?
    var ciSize = UInt32(MemoryLayout<Unmanaged<CFDictionary>?>.size)
    let ciStatus = AudioUnitGetProperty(
        au,
        kAudioUnitProperty_ClassInfo,
        kAudioUnitScope_Global,
        0,
        &classInfoRef,
        &ciSize
    )
    guard ciStatus == noErr,
          var classInfo = classInfoRef?.takeRetainedValue() as? [String: Any] else {
        return emitJSON(
            AUExportResponse(
                ok: false,
                out: outPath,
                bytes: 0,
                name: resolvedPresetName,
                preset_number: presetNumber.map(Int.init),
                error: "kAudioUnitProperty_ClassInfo failed with OSStatus \(ciStatus)"
            ),
            exitCode: 1
        )
    }

    let info = unitInfo(from: comp)
    if classInfo["type"] == nil { classInfo["type"] = Int(info.type_code) }
    if classInfo["subtype"] == nil { classInfo["subtype"] = Int(info.subtype_code) }
    if classInfo["manufacturer"] == nil { classInfo["manufacturer"] = Int(info.manufacturer_code) }
    if classInfo["version"] == nil { classInfo["version"] = 0 }

    let finalName = flags["name"] ?? resolvedPresetName ?? (classInfo["name"] as? String) ?? info.plugin_name
    classInfo["name"] = finalName

    let parentDir = outURL.deletingLastPathComponent()
    do {
        try FileManager.default.createDirectory(at: parentDir, withIntermediateDirectories: true)
        let plistData = try PropertyListSerialization.data(
            fromPropertyList: classInfo,
            format: .xml,
            options: 0
        )
        try plistData.write(to: outURL, options: .atomic)
        return emitJSON(
            AUExportResponse(
                ok: true,
                out: outURL.path,
                bytes: plistData.count,
                name: finalName,
                preset_number: presetNumber.map(Int.init),
                error: nil
            ),
            exitCode: 0
        )
    } catch {
        return emitJSON(
            AUExportResponse(
                ok: false,
                out: outURL.path,
                bytes: 0,
                name: finalName,
                preset_number: presetNumber.map(Int.init),
                error: "Failed to write .aupreset: \(error.localizedDescription)"
            ),
            exitCode: 1
        )
    }
}

// MARK: - Entry Point

let rawArgs = Array(CommandLine.arguments.dropFirst())
guard let subcmd = rawArgs.first else {
    printUsage()
    exit(emitJSON(AUErrorResponse(error: "Missing subcommand; expected list, inspect, or export-preset"), exitCode: 1))
}

let exitCode: Int32
switch subcmd {
case "list":
    exitCode = cmdList(Array(rawArgs.dropFirst()))
case "inspect":
    exitCode = cmdInspect(Array(rawArgs.dropFirst()))
case "export-preset":
    exitCode = cmdExportPreset(Array(rawArgs.dropFirst()))
case "--help", "-h", "help":
    printUsage()
    exitCode = 0
default:
    printUsage()
    exitCode = emitJSON(AUErrorResponse(error: "Unknown subcommand '\(subcmd)'"), exitCode: 1)
}
exit(exitCode)
