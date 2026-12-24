// zenith-mic: the microphone with everything the speakers play removed (macOS voice processing), so Zenith can
// hear its name over music. Writes float32 mono 16 kHz samples to stdout until stdin closes.
import AVFoundation
import Foundation

signal(SIGPIPE, SIG_DFL)
let engine = AVAudioEngine()
let input = engine.inputNode
func fail(_ s: String) -> Never { FileHandle.standardError.write(Data((s + "\n").utf8)); exit(1) }
func duckLess() {  // leave the music at its normal volume
    input.voiceProcessingOtherAudioDuckingConfiguration = .init(enableAdvancedDucking: false, duckingLevel: .min)
}
do { try input.setVoiceProcessingEnabled(true) } catch { fail("voice processing: \(error)") }
duckLess()
let f = input.outputFormat(forBus: 0)
guard f.sampleRate > 0,
      let mono = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: f.sampleRate, channels: 1, interleaved: false),
      let want = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: 16000, channels: 1, interleaved: false),
      let conv = AVAudioConverter(from: mono, to: want) else { fail("no microphone") }
input.installTap(onBus: 0, bufferSize: 2400, format: f) { b, _ in
    guard let src = b.floatChannelData, let m = AVAudioPCMBuffer(pcmFormat: mono, frameCapacity: b.frameLength),
          let o = AVAudioPCMBuffer(pcmFormat: want, frameCapacity: AVAudioFrameCount(Double(b.frameLength) * 16000 / f.sampleRate) + 64)
    else { return }
    m.frameLength = b.frameLength
    m.floatChannelData![0].update(from: src[0], count: Int(b.frameLength))  // channel 0 is the cleaned voice
    var fed = false
    conv.convert(to: o, error: nil) { _, st in
        if fed { st.pointee = .noDataNow; return nil }
        fed = true; st.pointee = .haveData; return m
    }
    if o.frameLength > 0 {
        FileHandle.standardOutput.write(Data(bytes: o.floatChannelData![0], count: Int(o.frameLength) * 4))
    }
}
// headphones plugged in or out: leave, and Zenith starts a fresh one
NotificationCenter.default.addObserver(forName: .AVAudioEngineConfigurationChange, object: engine, queue: nil) { _ in
    if !engine.isRunning { exit(3) }
}
engine.prepare()
do { try engine.start() } catch { fail("start: \(error)") }
duckLess()
Thread.detachNewThread { while !FileHandle.standardInput.availableData.isEmpty {}; exit(0) }
RunLoop.main.run()
