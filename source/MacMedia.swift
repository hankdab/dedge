import AppKit
import Foundation

/// Pipe framing is local only. Network framing, authentication and limits live in the helper.
enum ClipValue {
    case text(String)
    case image(ClipboardPixels)

    var body:Data {
        var data=Data()
        func append<T:FixedWidthInteger>(_ value:T) {
            var n=value.bigEndian
            withUnsafeBytes(of:&n) { data.append(contentsOf:$0) }
        }
        switch self {
        case .text(let string):
            data.append(1);append(UInt16(0));append(UInt16(0));append(UInt32(string.utf8.count))
            data.append(contentsOf:string.utf8)
        case .image(let pixels):
            data.append(2);append(UInt16(pixels.width));append(UInt16(pixels.height));append(UInt32(pixels.rgba.count))
            data.append(pixels.rgba)
        }
        return data
    }
    static func textAllowed(_ string:String)->Bool {
        !string.isEmpty && string.utf8.count<=65536 && !string.utf8.contains(0)
    }
    func item()->NSPasteboardItem? {
        switch self {
        case .image(let pixels):return pixels.item()
        case .text(let string):
            let object=NSPasteboardItem()
            return Self.textAllowed(string) && object.setString(string,forType:.string) ? object : nil
        }
    }
    static func read(_ pipe:FileHandle) throws -> ClipValue {
        let header=[UInt8](try pipe.exactly(9))
        func value(_ start:Int,_ length:Int)->Int {
            header[start..<(start+length)].reduce(0){ $0*256+Int($1) }
        }
        let w=value(1,2),h=value(3,2),n=value(5,4)
        if header[0]==1,w==0,h==0,n>0,n<=65536,
           let string=String(data:try pipe.exactly(n),encoding:.utf8),textAllowed(string) {
            return .text(string)
        }
        if header[0]==2,ClipboardPixels.supported(w,h),n==w*h*4,
           let pixels=ClipboardPixels(w,h,try pipe.exactly(n)) {
            return .image(pixels)
        }
        throw CocoaError(.fileReadCorruptFile)
    }
}

extension FileHandle {
    func exactly(_ n:Int) throws -> Data {
        var result=Data()
        result.reserveCapacity(n)
        while result.count<n {
            guard let chunk=try read(upToCount:min(n-result.count,65536)),!chunk.isEmpty else {
                throw CocoaError(.fileReadUnknown)
            }
            result.append(chunk)
        }
        return result
    }
}

/// Every channel starts the same private runtime. Never search the host for Python.
enum BundledRuntime {
    enum Worker: String { case transport, media, check }

    static func process(_ worker: Worker, _ args: [String] = []) -> Process? {
        let contents = Bundle.main.bundleURL.resolvingSymlinksInPath()
            .appendingPathComponent("Contents", isDirectory: true)
        let helper = contents.appendingPathComponent("Helpers/dedge-runtime")
        let files = ["Helpers/dedge-runtime", "Frameworks/libpython3.14.dylib",
                     "Frameworks/libssl.3.dylib", "Frameworks/libcrypto.3.dylib",
                     "Resources/python314.zip", "Resources/mac_transport.py", "Resources/mac_media.py",
                     "Resources/mac_runtime_check.py"]
        let fm = FileManager.default
        guard fm.isExecutableFile(atPath: helper.path), files.allSatisfy({ path in
            let file = contents.appendingPathComponent(path)
            return file.resolvingSymlinksInPath().path == file.path && fm.isReadableFile(atPath: file.path)
        }) else { return nil }
        let child = Process()
        child.executableURL = helper
        child.arguments = [worker.rawValue] + args
        child.currentDirectoryURL = contents.appendingPathComponent("Resources", isDirectory: true)
        child.environment = ["HOME": NSHomeDirectory(), "TMPDIR": NSTemporaryDirectory(),
                             "LANG": "en_US.UTF-8", "PATH": ""]
        return child
    }

    static func check() -> Int32 {
        guard let probe = process(.check) else { return 66 }
        do { try probe.run() } catch { return 70 }
        probe.waitUntilExit()
        return probe.terminationStatus
    }
}

struct FeatureEndpoint {
    let arguments:[String]
    let token:Data

    init?(arguments:[String],token:String) {
        guard arguments.count==5,token.count==32 else {return nil}
        var data=Data()
        var remaining=token[...]
        while !remaining.isEmpty {
            guard let byte=UInt8(remaining.prefix(2),radix:16) else {return nil}
            data.append(byte)
            remaining=remaining.dropFirst(2)
        }
        self.arguments=arguments
        self.token=data
    }

    func start(_ mode:String) throws -> FeaturePipe {
        guard let process=BundledRuntime.process(.media,arguments+[mode]) else {
            throw CocoaError(.fileNoSuchFile)
        }
        let out=Pipe(),input=Pipe()
        process.standardError=FileHandle.nullDevice
        process.standardInput=input
        process.standardOutput=out
        try process.run()
        do {
            try input.fileHandleForWriting.write(contentsOf:token)
        } catch {
            if process.isRunning {process.terminate()}
            throw error
        }
        return FeaturePipe(process,out.fileHandleForReading,input.fileHandleForWriting)
    }
}

final class FeaturePipe: Sendable {
    let process:Process
    let output:FileHandle
    let input:FileHandle
    init(_ process:Process,_ output:FileHandle,_ input:FileHandle) {
        self.process=process;self.output=output;self.input=input
    }
    func stop() {
        if process.isRunning {process.terminate()}
        try? input.close()
        try? output.close()
    }
}

@MainActor
final class SessionClipboard {
    private let board:ClipboardPort
    private var ticket:ClipboardPort.Ticket?
    private var pipe:FeaturePipe?
    private let failed:()->Void
    private var started=false

    init(_ pasteboard:NSPasteboard,failed:@escaping ()->Void) {
        board=ClipboardPort(pasteboard)
        self.failed=failed
    }
    func start(_ endpoint:FeatureEndpoint) throws {
        try attach(endpoint.start("clipboard"))
    }
    func attach(_ stream:FeaturePipe) throws {
        guard pipe==nil else {throw CocoaError(.fileReadUnknown)}
        pipe=stream
        DispatchQueue.global(qos:.utility).async { [weak self] in
            do {
                while true {
                    let tag=try stream.output.exactly(1)
                    switch tag.first {
                    case 80: // P
                        let local:ClipboardPort.Snapshot?=DispatchQueue.main.sync {
                            guard let self,self.pipe===stream else {return nil}
                            if !self.started {
                                self.board.setEnabled(true)
                                self.started=true
                            }
                            let idle=self.board.unchanged()
                            let value=self.board.nextSnapshot()
                            self.ticket=idle && value==nil ? self.board.beginReceive() : nil
                            return value
                        }
                        try stream.input.write(contentsOf:local?.decode()?.body ?? Data([0]))
                    case 67: // C
                        let fresh=DispatchQueue.main.sync {
                            guard let self,self.pipe===stream else {return false}
                            return self.board.unchanged()
                        }
                        try stream.input.write(contentsOf:Data([fresh ? 82 : 0]))
                    case 87: // W
                        let incoming=try ClipValue.read(stream.output)
                        let prepared=incoming.item()
                        let accepted:Bool=DispatchQueue.main.sync {
                            guard let self,self.pipe===stream,let ticket=self.ticket,
                                  let item=prepared else {return false}
                            self.ticket=nil
                            return self.board.publish(item,for:ticket)
                        }
                        try stream.input.write(contentsOf:Data([accepted ? 82 : 0]))
                    default:throw CocoaError(.fileReadCorruptFile)
                    }
                }
            } catch {
                DispatchQueue.main.async {[weak self] in
                    guard let self,self.pipe===stream else {return}
                    self.stop()
                    self.failed()
                }
            }
        }
    }
    func stop() {
        if started {board.setEnabled(false)}
        started=false
        ticket=nil
        let old=pipe
        pipe=nil
        old?.stop()
    }
}
