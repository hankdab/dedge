import AppKit
import AVFoundation
import CoreMedia
import ScreenCaptureKit

enum StereoPCM {
    static let frames=240
    static let bytes=frames*4
    static let format=AVAudioFormat(standardFormatWithSampleRate:48000,channels:2)!

    static func sample(_ value:Float)->Int16 {
        guard value.isFinite else {return 0}
        let x=max(-1,min(1,value))
        return Int16((x*(x<0 ? 32768 : 32767)).rounded())
    }
    static func playback(_ data:Data)->AVAudioPCMBuffer? {
        guard data.count==bytes,let buffer=AVAudioPCMBuffer(pcmFormat:format,frameCapacity:AVAudioFrameCount(frames)),
              let output=buffer.floatChannelData else {return nil}
        buffer.frameLength=AVAudioFrameCount(frames)
        data.withUnsafeBytes { (raw:UnsafeRawBufferPointer) in
            for i in 0..<frames {
                for c in 0...1 {
                    let v=raw.loadUnaligned(fromByteOffset:i*4+c*2,as:Int16.self)
                    output[c][i]=Float(Int16(littleEndian:v))/32768
                }
            }
        }
        return buffer
    }

    static func capture(_ sampleBuffer:CMSampleBuffer)->Data? {
        guard sampleBuffer.isValid,sampleBuffer.dataReadiness == .ready,
              let desc=sampleBuffer.formatDescription,
              let p=CMAudioFormatDescriptionGetStreamBasicDescription(desc) else {return nil}
        let format=p.pointee
        guard format.mSampleRate==48000,format.mFormatID==kAudioFormatLinearPCM,
              format.mChannelsPerFrame==2,format.mFormatFlags & kAudioFormatFlagIsBigEndian == 0 else {return nil}
        let isFloat=format.mFormatFlags & kAudioFormatFlagIsFloat != 0 && format.mBitsPerChannel==32
        let isInt=format.mFormatFlags & kAudioFormatFlagIsSignedInteger != 0 && format.mBitsPerChannel==16
        let planar=format.mFormatFlags & kAudioFormatFlagIsNonInterleaved != 0
        let stride=isFloat ? 4 : 2
        let count=sampleBuffer.numSamples
        guard (isFloat || isInt),format.mBytesPerFrame==stride*(planar ? 1:2),
              (1...4800).contains(count) else {return nil}
        return try? sampleBuffer.withAudioBufferList { buffers,_ -> Data? in
            guard buffers.count==(planar ? 2:1),
                  buffers.allSatisfy({$0.mData != nil && Int($0.mDataByteSize)>=count*Int(format.mBytesPerFrame)}) else {return nil}
            var data=Data(count:count*4)
            data.withUnsafeMutableBytes { (destination:UnsafeMutableRawBufferPointer) in
                for i in 0..<count {
                    for c in 0...1 {
                        let ptr=UnsafeRawPointer(buffers[planar ? c:0].mData!)
                        let offset=(planar ? i : 2*i+c)*stride
                        let value=isFloat ? sample(ptr.loadUnaligned(fromByteOffset:offset,as:Float.self)) :
                            ptr.loadUnaligned(fromByteOffset:offset,as:Int16.self)
                        destination.storeBytes(of:value.littleEndian,toByteOffset:i*4+2*c,as:Int16.self)
                    }
                }
            }
            return data
        }
    }
}

/// Register only for the system audio stream. No microphone input or screen frames.
private final class OutputCapture:NSObject,SCStreamOutput,SCStreamDelegate {
    let worker=DispatchQueue(label:"dedge.system-pcm",qos:.userInitiated)
    private let input:FileHandle
    private let error:()->Void
    init(_ input:FileHandle,error:@escaping ()->Void) {
        self.input=input
        self.error=error
    }
    func stream(_ stream:SCStream,didStopWithError error:Error) {self.error()}
    func stream(_ stream:SCStream,didOutputSampleBuffer buffer:CMSampleBuffer,of type:SCStreamOutputType) {
        guard type == .audio,let data=StereoPCM.capture(buffer) else {return}
        do {try input.write(contentsOf:data)}
        catch {self.error()}
    }
}

@MainActor
final class SessionAudio {
    private var pipe:FeaturePipe?
    private var capture:OutputCapture?
    private var recording:SCStream?
    private var engine:AVAudioEngine?
    private var player:AVAudioPlayerNode?
    private let failed:(String)->Void
    init(failed:@escaping (String)->Void) {self.failed=failed}

    func start(_ endpoint:FeatureEndpoint,source:Bool) throws {
        guard pipe==nil else {throw CocoaError(.fileReadUnknown)}
        if source && !CGPreflightScreenCaptureAccess() {
            failed("需先授权系统音频录制")
            return
        }
        let stream=try endpoint.start(source ? "audio-source" : "audio-sink")
        pipe=stream
        let onError={ [weak self] in
            DispatchQueue.main.async {
                guard let self,self.pipe===stream else {return}
                self.stop()
                self.failed("声音通道已停止")
            }
        }
        stream.process.terminationHandler={_ in onError()}
        DispatchQueue.global(qos:.userInitiated).async { [weak self] in
            do {
                guard try stream.output.exactly(1)==Data([82]) else {throw CocoaError(.fileReadCorruptFile)}
                Task { @MainActor [weak self] in
                    guard let self,self.pipe===stream else {return}
                    do {
                        if source {try await self.startCapture(stream,onError)}
                        else {try self.play(stream,onError)}
                    } catch {onError()}
                }
            } catch {onError()}
        }
    }

    private func startCapture(_ pipe:FeaturePipe,_ onError:@escaping ()->Void) async throws {
        let content=try await SCShareableContent.excludingDesktopWindows(false,onScreenWindowsOnly:true)
        guard self.pipe===pipe else {return}
        guard let display=content.displays.first(where:{$0.displayID==CGMainDisplayID()}) else {
            throw CocoaError(.fileReadUnknown)
        }
        let filter=SCContentFilter(display:display,excludingWindows:[])
        let cfg=SCStreamConfiguration()
        cfg.capturesAudio=true
        cfg.excludesCurrentProcessAudio=true
        cfg.channelCount=2
        cfg.sampleRate=48000
        cfg.width=2;cfg.height=2
        cfg.minimumFrameInterval=CMTime(value:1,timescale:1)
        let sink=OutputCapture(pipe.input,error:onError)
        let stream=SCStream(filter:filter,configuration:cfg,delegate:sink)
        try stream.addStreamOutput(sink,type:.audio,sampleHandlerQueue:sink.worker)
        recording=stream
        capture=sink
        try await stream.startCapture()
        if self.pipe !== pipe {try? await stream.stopCapture()}
    }

    private func play(_ pipe:FeaturePipe,_ onError:@escaping ()->Void) throws {
        let engine=AVAudioEngine(),player=AVAudioPlayerNode()
        engine.attach(player)
        #if compiler(>=6.4)
        if #available(macOS 27.0,*) {try engine.connectNode(player,to:engine.mainMixerNode,format:StereoPCM.format)}
        else {engine.connect(player,to:engine.mainMixerNode,format:StereoPCM.format)}
        #else
        engine.connect(player,to:engine.mainMixerNode,format:StereoPCM.format)
        #endif
        self.player=player;self.engine=engine
        try engine.start()
        #if compiler(>=6.4)
        if #available(macOS 27.0,*) {try player.playAudio()}
        else {player.play()}
        #else
        player.play()
        #endif
        DispatchQueue.global(qos:.userInitiated).async {
            let slots=DispatchSemaphore(value:4)
            do {
                while pipe.process.isRunning {
                    let pcm=try pipe.output.exactly(StereoPCM.bytes)
                    guard let block=StereoPCM.playback(pcm),slots.wait(timeout:.now()) == .success else {continue}
                    guard pipe.process.isRunning && player.isPlaying else {return}
                    player.scheduleBuffer(block,completionCallbackType:.dataConsumed) {_ in slots.signal()}
                }
            } catch {onError()}
        }
    }

    func stop() {
        let old=pipe
        pipe=nil
        player?.stop();engine?.stop()
        player=nil;engine=nil
        if let stream=recording {Task {try? await stream.stopCapture()}}
        recording=nil;capture=nil
        old?.process.terminationHandler=nil
        old?.stop()
    }
}
