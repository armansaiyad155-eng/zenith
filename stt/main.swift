// zenith-stt: Apple's on-device speech recognition (SpeechAnalyzer, macOS 26+) for Zenith.
// Protocol (stdin): "BEGIN\n" | "AUDIO <bytes>\n" + float32 mono 16 kHz samples | "END\n" | "CANCEL\n"
// Output (stdout, one JSON per line): {"ready":..}, {"partial":".."}, {"final":".."}, {"error":".."}
import AVFoundation
import Foundation
import Speech

let out = FileHandle.standardOutput
func emit(_ d: [String: Any]) {
    if let j = try? JSONSerialization.data(withJSONObject: d) { out.write(j + Data("\n".utf8)) }
}

let inFormat = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: 16000, channels: 1, interleaved: false)!
let hints = (CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : "").split(separator: "|").map(String.init)

actor Engine {
    var locale = Locale(identifier: "en-US")
    var format: AVAudioFormat?
    var cont: AsyncStream<AnalyzerInput>.Continuation?
    var analyzer: SpeechAnalyzer?
    var reader: Task<String, Error>?
    var converter: AVAudioConverter?

    func prepare() async throws {
        var l = await SpeechTranscriber.supportedLocale(equivalentTo: Locale(identifier: "en-IN"))
        if l == nil { l = await SpeechTranscriber.supportedLocale(equivalentTo: Locale(identifier: "en-US")) }
        if let l { locale = l }
        let probe = SpeechTranscriber(locale: locale, preset: .progressiveTranscription)
        if let req = try await AssetInventory.assetInstallationRequest(supporting: [probe]) {
            emit(["status": "downloading speech model"])
            try await req.downloadAndInstall()
        }
        format = await SpeechAnalyzer.bestAvailableAudioFormat(compatibleWith: [probe])
        emit(["ready": true, "locale": locale.identifier, "rate": format?.sampleRate ?? 0])
    }

    func begin() async throws {
        await cancel()
        let tr = SpeechTranscriber(locale: locale, preset: .progressiveTranscription)
        let a = SpeechAnalyzer(modules: [tr])
        let ctx = AnalysisContext()
        ctx.contextualStrings[.general] = hints
        try? await a.setContext(ctx)
        let (stream, c) = AsyncStream<AnalyzerInput>.makeStream()
        cont = c
        analyzer = a
        try await a.start(inputSequence: stream)
        reader = Task {
            var done = "", vol = ""
            for try await r in tr.results {
                let t = String(r.text.characters)
                if r.isFinal { done = join(done, t); vol = "" } else { vol = t }
                emit(["partial": join(done, vol).trimmingCharacters(in: .whitespaces)])
            }
            return done.trimmingCharacters(in: .whitespaces)
        }
    }

    func feed(_ data: Data) {
        guard let cont else { return }
        let n = data.count / 4
        guard n > 0, let buf = AVAudioPCMBuffer(pcmFormat: inFormat, frameCapacity: AVAudioFrameCount(n)) else { return }
        buf.frameLength = AVAudioFrameCount(n)
        data.withUnsafeBytes { raw in
            buf.floatChannelData![0].update(from: raw.bindMemory(to: Float.self).baseAddress!, count: n)
        }
        if let f = format, f != inFormat {
            if converter == nil { converter = AVAudioConverter(from: inFormat, to: f) }
            let cap = AVAudioFrameCount(Double(n) * f.sampleRate / 16000) + 64
            guard let o = AVAudioPCMBuffer(pcmFormat: f, frameCapacity: cap) else { return }
            var fed = false, err: NSError?
            converter!.convert(to: o, error: &err) { _, st in
                if fed { st.pointee = .noDataNow; return nil }
                fed = true; st.pointee = .haveData; return buf
            }
            if err == nil, o.frameLength > 0 { cont.yield(AnalyzerInput(buffer: o)) }
        } else {
            cont.yield(AnalyzerInput(buffer: buf))
        }
    }

    func end() async {
        guard let a = analyzer, let r = reader else { emit(["final": ""]); return }
        cont?.finish(); cont = nil
        do {
            try await a.finalizeAndFinishThroughEndOfInput()
            emit(["final": try await r.value])
        } catch { emit(["final": "", "error": "\(error)"]) }
        analyzer = nil; reader = nil; converter = nil
    }

    func cancel() async {
        cont?.finish(); cont = nil
        reader?.cancel(); reader = nil
        if let a = analyzer { await a.cancelAndFinishNow() }
        analyzer = nil; converter = nil
    }
}

func join(_ a: String, _ b: String) -> String {
    if a.isEmpty { return b }; if b.isEmpty { return a }
    return a.hasSuffix(" ") || b.hasPrefix(" ") ? a + b : a + " " + b
}

let engine = Engine()
let input = FileHandle.standardInput
func readLine_() -> String? {
    var bytes = Data()
    while true {
        let c = input.readData(ofLength: 1)
        if c.isEmpty { return bytes.isEmpty ? nil : String(decoding: bytes, as: UTF8.self) }
        if c[0] == 10 { return String(decoding: bytes, as: UTF8.self) }
        bytes.append(c)
    }
}
func readExactly(_ n: Int) -> Data {
    var d = Data()
    while d.count < n { let c = input.readData(ofLength: n - d.count); if c.isEmpty { break }; d.append(c) }
    return d
}

@main struct Main { static func main() {
Task {
    do { try await engine.prepare() } catch { emit(["error": "prepare: \(error)"]); exit(2) }
    // stdin is read on its own thread; each command is handed to the engine in order
    let (cmds, c) = AsyncStream<(String, Data)>.makeStream()
    Thread.detachNewThread {
        while let line = readLine_() {
            if line.hasPrefix("AUDIO ") { c.yield(("AUDIO", readExactly(Int(line.dropFirst(6)) ?? 0))) }
            else { c.yield((line, Data())) }
        }
        c.finish()
    }
    for await (cmd, data) in cmds {
        switch cmd {
        case "BEGIN": do { try await engine.begin() } catch { emit(["error": "begin: \(error)"]) }
        case "AUDIO": await engine.feed(data)
        case "END": await engine.end()
        case "CANCEL": await engine.cancel()
        default: break
        }
    }
    exit(0)
}
RunLoop.main.run()
} }
