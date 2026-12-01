import Foundation
import Vision

struct TextLine: Encodable {
    let text: String
    let x: Double
    let y: Double
    let height: Double
}

let encoder = JSONEncoder()
for path in CommandLine.arguments.dropFirst() {
    let image = URL(fileURLWithPath: path)
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.recognitionLanguages = ["zh-Hans", "zh-Hant", "en-US"]
    request.usesLanguageCorrection = true
    try VNImageRequestHandler(url: image).perform([request])
    let lines = (request.results ?? []).compactMap { observation -> TextLine? in
        guard let candidate = observation.topCandidates(1).first else { return nil }
        let bounds = observation.boundingBox
        return TextLine(text: candidate.string, x: bounds.minX, y: 1 - bounds.maxY, height: bounds.height)
    }
    print(String(decoding: try encoder.encode(lines), as: UTF8.self))
}
