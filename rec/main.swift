// zenith-rec: records Zenith's window (or the whole screen) with its sound and, optionally, the microphone.
// usage: zenith-rec OUT.mp4 window ID mic|nomic    |    zenith-rec OUT.mp4 screen EXCLUDED_ID mic|nomic
// Prints STARTED, then SAVED or ERROR <why>. Stops on any stdin input or when stdin closes (Zenith quit).
import AppKit
import AVFoundation
import Foundation
import ScreenCaptureKit

func out(_ s: String) { print(s); fflush(stdout) }
func die(_ s: String) -> Never { out("ERROR " + s); exit(1) }

final class Recorder: NSObject, SCStreamDelegate, SCRecordingOutputDelegate {
    var stream: SCStream?
    var finished: CheckedContinuation<Void, Never>?
    var isDone = false
    var stopping = false
    let lock = NSLock()

    func done() {
        lock.lock(); defer { lock.unlock() }
        isDone = true
        finished?.resume(); finished = nil
    }
    func wait() async {
        await withCheckedContinuation { c in
            lock.lock(); defer { lock.unlock() }
            if isDone { c.resume() } else { finished = c }
        }
    }
    func stop() {
        lock.lock(); let again = stopping; stopping = true; lock.unlock()
        if again { return }
        Task { try? await stream?.stopCapture() }
    }
    func recordingOutputDidStartRecording(_ r: SCRecordingOutput) { out("STARTED") }
    func recordingOutputDidFinishRecording(_ r: SCRecordingOutput) { done() }
    func recordingOutput(_ r: SCRecordingOutput, didFailWithError error: Error) { die(error.localizedDescription) }
    func stream(_ s: SCStream, didStopWithError error: Error) {  // e.g. stopped from the macOS menu bar
        DispatchQueue.global().asyncAfter(deadline: .now() + 5) { self.done() }
    }
}

/// Zenith's sound and the mic are separate tracks and most sites only play the first: mix them into one.
/// The raw capture is about 275 MB a minute: compress the picture to about 90.
func mix(_ src: URL, _ dst: URL) async throws {
    let asset = AVURLAsset(url: src)
    let audio = try await asset.loadTracks(withMediaType: .audio)
    guard let video = try await asset.loadTracks(withMediaType: .video).first else {
        throw NSError(domain: "rec", code: 1, userInfo: [NSLocalizedDescriptionKey: "nothing was recorded"])
    }
    let reader = try AVAssetReader(asset: asset)
    let size = try await video.load(.naturalSize)
    let vOut = AVAssetReaderTrackOutput(track: video, outputSettings: [
        kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange])
    let aOut = AVAssetReaderAudioMixOutput(audioTracks: audio, audioSettings: [
        AVFormatIDKey: kAudioFormatLinearPCM, AVSampleRateKey: 48000, AVNumberOfChannelsKey: 2,
        AVLinearPCMBitDepthKey: 16, AVLinearPCMIsFloatKey: false, AVLinearPCMIsBigEndianKey: false, AVLinearPCMIsNonInterleaved: false])
    reader.add(vOut)
    if !audio.isEmpty { reader.add(aOut) }
    let writer = try AVAssetWriter(outputURL: dst, fileType: .mp4)
    let vIn = AVAssetWriterInput(mediaType: .video, outputSettings: [
        AVVideoCodecKey: AVVideoCodecType.h264, AVVideoWidthKey: size.width, AVVideoHeightKey: size.height,
        AVVideoCompressionPropertiesKey: [AVVideoAverageBitRateKey: 12_000_000, AVVideoMaxKeyFrameIntervalDurationKey: 2,
                                          AVVideoProfileLevelKey: AVVideoProfileLevelH264HighAutoLevel]])
    let aIn = AVAssetWriterInput(mediaType: .audio, outputSettings: [
        AVFormatIDKey: kAudioFormatMPEG4AAC, AVSampleRateKey: 48000, AVNumberOfChannelsKey: 2, AVEncoderBitRateKey: 192000])
    vIn.expectsMediaDataInRealTime = false; aIn.expectsMediaDataInRealTime = false
    writer.add(vIn)
    if !audio.isEmpty { writer.add(aIn) }
    guard reader.startReading(), writer.startWriting() else { throw reader.error ?? writer.error ?? CocoaError(.fileWriteUnknown) }
    writer.startSession(atSourceTime: .zero)
    func pump(_ i: AVAssetWriterInput, _ o: AVAssetReaderOutput, _ name: String) async {
        await withCheckedContinuation { (c: CheckedContinuation<Void, Never>) in
            var ended = false
            i.requestMediaDataWhenReady(on: DispatchQueue(label: name)) {
                while !ended && i.isReadyForMoreMediaData {
                    guard let b = o.copyNextSampleBuffer(), i.append(b) else {
                        ended = true; i.markAsFinished(); c.resume(); return
                    }
                }
            }
        }
    }
    async let v: Void = pump(vIn, vOut, "v")
    if !audio.isEmpty { await pump(aIn, aOut, "a") }
    await v
    if reader.status == .failed { writer.cancelWriting(); throw reader.error ?? CocoaError(.fileReadUnknown) }
    await writer.finishWriting()
    if writer.status != .completed { throw writer.error ?? CocoaError(.fileWriteUnknown) }
    try? FileManager.default.removeItem(at: src)
}

let args = CommandLine.arguments
guard args.count == 5, let wid = UInt32(args[3]) else { die("usage") }
NSApplication.shared.setActivationPolicy(.prohibited)  // connect to the window server (ScreenCaptureKit aborts without it)
signal(SIGPIPE, SIG_IGN)  // Zenith may be gone: still finish the file
let dst = URL(fileURLWithPath: args[1])
let raw = dst.deletingPathExtension().appendingPathExtension("part.mp4")
let rec = Recorder()

Task {
    do {
        let content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: false)
        let win = content.windows.first { $0.windowID == wid }
        let filter: SCContentFilter
        if args[2] == "window" {
            guard let win else { die("Zenith's window wasn't found") }
            filter = SCContentFilter(desktopIndependentWindow: win)
        } else {
            guard let d = content.displays.first(where: { $0.displayID == CGMainDisplayID() }) ?? content.displays.first else { die("no display") }
            filter = SCContentFilter(display: d, excludingWindows: win.map { [$0] } ?? [])
        }
        let c = SCStreamConfiguration()
        let k = CGFloat(filter.pointPixelScale)
        c.width = Int(filter.contentRect.width * k) / 2 * 2
        c.height = Int(filter.contentRect.height * k) / 2 * 2
        c.minimumFrameInterval = CMTime(value: 1, timescale: 60)
        c.showsCursor = true
        c.ignoreShadowsSingleWindow = true
        c.capturesAudio = true
        c.captureMicrophone = args[4] == "mic"
        let s = SCStream(filter: filter, configuration: c, delegate: rec)
        rec.stream = s
        let rc = SCRecordingOutputConfiguration()
        rc.outputURL = raw
        rc.outputFileType = .mp4
        rc.videoCodecType = .hevc  // smaller while recording; the saved file is H.264
        try s.addRecordingOutput(SCRecordingOutput(configuration: rc, delegate: rec))
        try await s.startCapture()
        Thread.detachNewThread { _ = readLine(); rec.stop() }
        await rec.wait()
        do { try await mix(raw, dst) } catch {  // never lose a recording: keep the unmixed file
            try? FileManager.default.removeItem(at: dst)
            try FileManager.default.moveItem(at: raw, to: dst)
        }
        out("SAVED")
        exit(0)
    } catch { die(error.localizedDescription) }
}
RunLoop.main.run()
