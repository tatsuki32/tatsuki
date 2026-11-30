// AI Tatsuki: turns speech into text while it is being recorded, with macOS's own speech recognition, on this Mac only.
// TatsukiSpeech <folder> <locale>  follows <folder>/audio.pcm (16 kHz mono 16-bit, written by TatsukiMeetWatch) as it
// grows and writes <folder>/speech.json {"text", "final"}; when <folder>/mic-stop appears and the file stops growing it
// finishes, writes the final words and quits. desk/voice.py waits for it before falling back to whisper.
// The recognizer closes a request on its own after a pause; the words so far are kept and a new request takes the rest.
// Recognition must run on the device (requiresOnDeviceRecognition): if this Mac cannot, it writes {"error"} and quits.
// Built by desk/voice-setup.sh into ~/Applications/TatsukiSpeech.app (speech recognition permission belongs to that app).
import AVFoundation
import Foundation
import Speech

let args = CommandLine.arguments
guard args.count >= 3 else { exit(2) }
let folder = URL(fileURLWithPath: args[1])
let locale = Locale(identifier: args[2])
let pcmURL = folder.appendingPathComponent("audio.pcm")
let outURL = folder.appendingPathComponent("speech.json")
let stopURL = folder.appendingPathComponent("mic-stop")
let fm = FileManager.default
let format = AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: 16000, channels: 1, interleaved: true)!

func write(_ obj: [String: Any]) {
    guard let data = try? JSONSerialization.data(withJSONObject: obj) else { return }
    let tmp = folder.appendingPathComponent("speech.json.tmp")
    try? data.write(to: tmp)
    _ = try? fm.replaceItemAt(outURL, withItemAt: tmp)
}

var recognizer: SFSpeechRecognizer!
var request: SFSpeechAudioBufferRecognitionRequest?
var task: SFSpeechRecognitionTask?
var committed: [String] = []  // words of requests the recognizer already closed
var partial = ""
var ending = false
var generation = 0

func text() -> String { (committed + (partial.isEmpty ? [] : [partial])).joined(separator: " ") }

func done() -> Never {
    write(["text": text(), "final": true])
    exit(0)
}

func newRequest() {
    generation += 1
    let gen = generation
    let req = SFSpeechAudioBufferRecognitionRequest()
    req.requiresOnDeviceRecognition = true
    req.shouldReportPartialResults = true
    if #available(macOS 13, *) { req.addsPunctuation = true }
    request = req
    partial = ""
    task = recognizer.recognitionTask(with: req) { result, error in
        DispatchQueue.main.async {
            guard gen == generation else { return }
            if let r = result {
                partial = r.bestTranscription.formattedString
                write(["text": text(), "final": false])
            }
            if (result?.isFinal ?? false) || error != nil {
                if !partial.isEmpty { committed.append(partial) }
                partial = ""
                if ending { done() }
                newRequest()  // closed after a pause while he is still talking: keep listening
            }
        }
    }
}

SFSpeechRecognizer.requestAuthorization { status in
    DispatchQueue.main.async {
        guard status == .authorized else {
            write(["error": "Speech recognition is not allowed for TatsukiSpeech", "final": true])
            exit(3)
        }
        guard let rec = SFSpeechRecognizer(locale: locale), rec.isAvailable, rec.supportsOnDeviceRecognition else {
            write(["error": "This Mac cannot recognize this language on the device", "final": true])
            exit(4)
        }
        recognizer = rec
        newRequest()
        follow()
    }
}

func follow() {
    var offset: UInt64 = 0
    var still = 0
    let started = Date()
    Timer.scheduledTimer(withTimeInterval: 0.1, repeats: true) { timer in
        if let h = try? FileHandle(forReadingFrom: pcmURL) {
            try? h.seek(toOffset: offset)
            let data = h.readDataToEndOfFile()
            try? h.close()
            let usable = data.count / 2 * 2
            if usable > 0, let req = request {
                offset += UInt64(usable)
                still = 0
                let frames = AVAudioFrameCount(usable / 2)
                if let buf = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: frames) {
                    buf.frameLength = frames
                    _ = data.prefix(usable).withUnsafeBytes { raw in memcpy(buf.int16ChannelData![0], raw.baseAddress!, usable) }
                    req.append(buf)
                }
            } else {
                still += 1
            }
        }
        let stopped = fm.fileExists(atPath: stopURL.path) || !fm.fileExists(atPath: folder.path)
        if (stopped && still >= 2) || Date().timeIntervalSince(started) > 330 {
            timer.invalidate()
            ending = true
            request?.endAudio()
            DispatchQueue.main.asyncAfter(deadline: .now() + 2.5) { done() }  // never hang
        }
    }
}

RunLoop.main.run()
