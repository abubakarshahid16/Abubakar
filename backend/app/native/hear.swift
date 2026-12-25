// Speech to text on this Mac, with Apple's own on-device tool (macOS 26 or later). Nothing is downloaded and no permission is asked.
//
//   hear <file.wav> <locale>     names the speaker may say on standard input, one per line (may be empty; the caller must close it)
//   hear --check <locale>        {"ready": true|false}
//
// Standard output: one line of JSON, {"text": "..."}; empty text when nothing was said.
// Exit: 0 worked, 3 this language or tool is not ready here, 4 the sound file cannot be read, 1 anything else.
// Standard error: a short reason, never the words that were heard.
// Build: swiftc -O hear.swift -o hear

import AVFoundation
import Foundation
import Speech

let longestSeconds = 61.0  // 60, and a little for rounding
let mostNames = 200
let longestName = 80
let giveUpAfter = 45.0

func say(_ object: [String: Any]) {
    let data = (try? JSONSerialization.data(withJSONObject: object, options: [.withoutEscapingSlashes])) ?? Data("{}".utf8)
    FileHandle.standardOutput.write(data + Data("\n".utf8))
}

func stop(_ code: Int32, _ reason: String) -> Never {
    FileHandle.standardError.write(Data((reason + "\n").utf8))
    exit(code)
}

/// The installed language that is exactly the one asked for. It only reads Apple's list: `AssetInventory`, which can fetch languages, is never used.
@available(macOS 26.0, *)
func installed(_ asked: String) async -> Locale? {
    guard SpeechTranscriber.isAvailable else { return nil }
    let want = asked.replacingOccurrences(of: "_", with: "-").lowercased()
    return await SpeechTranscriber.installedLocales.first { $0.identifier(.bcp47).lowercased() == want }
}

/// The names on standard input. A terminal is not waited for.
func names() -> [String] {
    guard isatty(STDIN_FILENO) == 0 else { return [] }
    let typed = String(decoding: FileHandle.standardInput.readDataToEndOfFile(), as: UTF8.self)
    var seen = Set<String>()
    return Array(typed.split(whereSeparator: \.isNewline)
        .map { $0.trimmingCharacters(in: .whitespaces) }
        .filter { !$0.isEmpty && $0.count <= longestName && seen.insert($0).inserted }
        .prefix(mostNames))
}

@available(macOS 26.0, *)
func hear(_ file: AVAudioFile, _ locale: Locale, _ names: [String]) async throws -> String {
    let transcriber = SpeechTranscriber(locale: locale, preset: .transcription)
    let analyzer = SpeechAnalyzer(modules: [transcriber])
    if !names.isEmpty {
        let context = AnalysisContext()
        context.contextualStrings[.general] = names
        try await analyzer.setContext(context)
    }
    let words = Task {
        var text = ""
        for try await result in transcriber.results where result.isFinal { text += String(result.text.characters) }
        return text
    }
    if let last = try await analyzer.analyzeSequence(from: file) {
        try await analyzer.finalizeAndFinish(through: last)
    } else {
        await analyzer.cancelAndFinishNow()
    }
    return try await words.value.trimmingCharacters(in: .whitespacesAndNewlines)
}

let given = Array(CommandLine.arguments.dropFirst())
guard given.count == 2 else { stop(1, "use: hear <file.wav> <locale>, or hear --check <locale>") }

// a program that hangs would hold the server's request open
DispatchQueue.global().asyncAfter(deadline: .now() + giveUpAfter) { stop(1, "took too long") }

guard #available(macOS 26.0, *) else {
    if given[0] == "--check" { say(["ready": false]); exit(0) }
    stop(3, "this macOS has no on-device speech tool")
}

let language = await installed(given[1])
if given[0] == "--check" {
    say(["ready": language != nil])
    exit(0)
}
guard let language else { stop(3, "this language is not installed here") }

let sound: AVAudioFile
do {
    sound = try AVAudioFile(forReading: URL(fileURLWithPath: given[0]))
} catch {
    stop(4, "the sound file cannot be read")
}
let seconds = Double(sound.length) / sound.fileFormat.sampleRate
guard seconds <= longestSeconds else { stop(4, "the sound file is longer than 60 seconds") }
guard sound.length > 0 else { say(["text": ""]); exit(0) }

do {
    say(["text": try await hear(sound, language, names())])
    exit(0)
} catch {
    let fault = error as NSError
    stop(1, "the speech tool failed (\(fault.domain) \(fault.code))")
}
