import Foundation
import Darwin

/// The compact representation is shared with session.Options. An invalid preference never opts in.
struct SharingPlan: Codable, Equatable {
    let source: String
    let mode: String
    let clipboard: Bool
    let sound: String
    let files: Bool
    static let soundValues = ["off", "mac", "windows"]
    static let standard = SharingPlan()
    var single: Bool { mode == "single" }
    var reverse: Bool { source == "mac" }

    init(selection: Int = 0, clipboard: Bool = false, soundIndex: Int = 0, files: Bool = false) {
        source = selection == 1 ? "mac" : "windows"
        mode = selection == 2 ? "single" : "dual"
        self.clipboard = clipboard
        sound = Self.soundValues.indices.contains(soundIndex) && !(selection == 2 && soundIndex == 2)
            ? Self.soundValues[soundIndex] : "off"
        self.files = selection != 2 && files
    }

    init(from decoder: Decoder) throws {
        var values = try decoder.unkeyedContainer()
        source = try values.decode(String.self)
        mode = try values.decode(String.self)
        clipboard = try values.decode(Bool.self)
        sound = try values.decode(String.self)
        files = try values.decode(Bool.self)
        guard values.isAtEnd, ["windows","mac"].contains(source), ["dual","single"].contains(mode),
              Self.soundValues.contains(sound), !(single && (reverse || files || sound == "windows")) else {
            throw CocoaError(.fileReadCorruptFile)
        }
    }
    func encode(to encoder: Encoder) throws {
        var values = encoder.unkeyedContainer()
        try values.encode(source)
        try values.encode(mode)
        try values.encode(clipboard)
        try values.encode(sound)
        try values.encode(files)
    }
    var argument: String {
        // Only fixed strings and booleans.
        String(decoding: try! JSONEncoder().encode(self), as: UTF8.self)
    }
    func negotiated(_ frame: [Any]) -> (SharingPlan, String)? {
        guard frame.count == 9, frame[0] as? String == "status", frame[1] as? String == "connected",
              let token = frame[8] as? String, token.utf8.count == 32,
              token.utf8.allSatisfy({ (48...57).contains($0) || (97...102).contains($0) }),
              let data = try? JSONSerialization.data(withJSONObject: Array(frame[3...7])),
              let peer = try? JSONDecoder().decode(SharingPlan.self, from: data),
              peer.mode == mode, peer.source == source, !peer.files || files,
              !peer.clipboard || clipboard, peer.sound == "off" || peer.sound == sound else { return nil }
        return (peer, token)
    }
}

/// A native event callback must never wait for a TLS worker. Every line fits within PIPE_BUF.
/// A full or closed pipe tears down this session. Queuing a late key-up for another session is unsafe.
enum ControlPipe {
    static func prepare(_ pipe: FileHandle) throws {
        let fd = pipe.fileDescriptor
        let flags = fcntl(fd, F_GETFL)
        guard flags >= 0, fcntl(fd, F_SETFL, flags | O_NONBLOCK) >= 0 else {
            throw CocoaError(.fileWriteUnknown)
        }
    }
    static func send(_ data: Data, to pipe: FileHandle?) -> Bool {
        guard let pipe, data.count <= 512, !data.isEmpty else { return false }
        return data.withUnsafeBytes { ptr in
            Darwin.write(pipe.fileDescriptor, ptr.baseAddress, ptr.count) == ptr.count
        }
    }
}

enum ScreenSide: String {
    case left, right
    func exitX(_ b:CGRect)->CGFloat {self == .left ? b.maxX-1 : b.minX}
    func startX(_ b:CGRect)->CGFloat {exitX(b)+(self == .left ? -2 : 2)}
    func inward(_ x:CGFloat,_ b:CGRect)->CGFloat {(x-exitX(b))*(self == .left ? -1 : 1)}
    func outward(_ dx:Int)->Bool {self == .left ? dx>0 : dx<0}
    var directionText:String {self == .left ? "从 Windows 左缘进入 Mac，Mac 右缘返回。" : "从 Windows 右缘进入 Mac，Mac 左缘返回。"}
}
