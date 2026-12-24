import AppKit
import AVFoundation
import CoreMedia

@main struct AudioCheck {
    static func main() throws {
        precondition(StereoPCM.bytes==960 && StereoPCM.sample(.nan)==0)
        precondition(StereoPCM.sample(-1.5) == -32768 && StereoPCM.sample(2)==32767)
        precondition(StereoPCM.playback(Data(count:959))==nil)
        for planar in [false,true] {
            let format=AVAudioFormat(commonFormat:.pcmFormatFloat32,sampleRate:48000,channels:2,interleaved:!planar)!
            let input=AVAudioPCMBuffer(pcmFormat:format,frameCapacity:240)!
            input.frameLength=240
            for i in 0..<240 {
                input.floatChannelData![0][i*input.stride]=0.25
                input.floatChannelData![planar ? 1:0][i*input.stride+(planar ? 0:1)] = -0.5
            }
            var timing=CMSampleTimingInfo(duration:CMTime(value:1,timescale:48000),
                                presentationTimeStamp:.zero,decodeTimeStamp:.invalid)
            var sample:CMSampleBuffer?
            let created=CMSampleBufferCreate(allocator:kCFAllocatorDefault,dataBuffer:nil,
                dataReady:true,makeDataReadyCallback:nil,refcon:nil,
                formatDescription:format.formatDescription,sampleCount:240,
                sampleTimingEntryCount:1,sampleTimingArray:&timing,sampleSizeEntryCount:0,
                sampleSizeArray:nil,sampleBufferOut:&sample)
            precondition(created==0)
            let filled=CMSampleBufferSetDataBufferFromAudioBufferList(sample!,blockBufferAllocator:kCFAllocatorDefault,
                blockBufferMemoryAllocator:kCFAllocatorDefault,flags:0,bufferList:input.audioBufferList)
            precondition(filled==0)
            guard let pcm=StereoPCM.capture(sample!),let buffer=StereoPCM.playback(pcm) else {
                preconditionFailure("Synthetic capture failed")
            }
            precondition(buffer.frameLength==240)
            for i in 0..<240 {
                precondition(buffer.floatChannelData![0][i]==0.25)
                precondition(buffer.floatChannelData![1][i] == -0.5)
            }
        }
        print("Mac CoreMedia stereo planar & interleaved -> 5ms PCM -> AVAudioPCMBuffer passed. No device I/O.")
    }
}
