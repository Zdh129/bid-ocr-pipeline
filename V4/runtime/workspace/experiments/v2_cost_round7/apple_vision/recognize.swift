import Foundation
import Vision
import ImageIO
import CoreGraphics

// Local-only Vision adapter. No references, previous OCR outputs, or network APIs.
let args = CommandLine.arguments
func data(_ value: Any) throws -> Data {
    try JSONSerialization.data(withJSONObject: value, options: [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes])
}
func bbox(_ r: CGRect) -> [Double] { [r.origin.x, r.origin.y, r.width, r.height] }
func quad(_ r: VNRectangleObservation) -> [[Double]] {
    [r.topLeft, r.topRight, r.bottomRight, r.bottomLeft].map { [Double($0.x), Double($0.y)] }
}
func capability() throws -> [String: Any] {
    var revisions: [[String: Any]] = []
    for revision in VNRecognizeTextRequest.supportedRevisions {
        for level in [VNRequestTextRecognitionLevel.accurate, .fast] {
            let request = VNRecognizeTextRequest()
            request.revision = revision
            request.recognitionLevel = level
            do {
                revisions.append(["revision": revision, "level": level == .accurate ? "accurate" : "fast", "supported_languages": try request.supportedRecognitionLanguages()])
            } catch {
                revisions.append(["revision": revision, "level": level == .accurate ? "accurate" : "fast", "error": String(reflecting: error)])
            }
        }
    }
    return ["engine": "Apple Vision VNRecognizeTextRequest", "os_version": ProcessInfo.processInfo.operatingSystemVersionString,
            "default_revision": VNRecognizeTextRequest.defaultRevision, "current_revision": VNRecognizeTextRequest.currentRevision,
            "supported_revisions_and_languages": revisions,
            "confidence_semantics": "Actual Vision candidate and observation confidence, uncalibrated; substring box confidence is separate and not a word recognition confidence."]
}
if args.count == 2 && args[1] == "--capability" {
    FileHandle.standardOutput.write(try data(capability()))
    exit(0)
}
guard args.count >= 4 else { fatalError("usage: recognize input_manifest.json output_dir config.json [limit]") }
let inputURL = URL(fileURLWithPath: args[1])
let outputURL = URL(fileURLWithPath: args[2], isDirectory: true)
let config = try JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: args[3]))) as! [String: Any]
let pages = try JSONSerialization.jsonObject(with: Data(contentsOf: inputURL)) as! [[String: Any]]
let limit = args.count >= 5 ? Int(args[4])! : pages.count
try FileManager.default.createDirectory(at: outputURL, withIntermediateDirectories: true)
for page in pages.prefix(limit) {
    try autoreleasepool {
        let started = Date()
        let pid = page["page_id"] as! String
        let dest = outputURL.appendingPathComponent(pid + ".json")
        guard !FileManager.default.fileExists(atPath: dest.path) else { fatalError("Output exists, refusing overwrite: \(dest.path)") }
        var result: [String: Any] = ["schema_version": "apple_vision_raw:1.0.0", "source": page,
            "configuration": config, "created_utc": ISO8601DateFormatter().string(from: Date()),
            "confidence_calibrated": false, "human_reviewed": false,
            "coordinate_system": "Vision normalized [x,y,width,height], origin bottom-left; quadrilateral clockwise from top-left",
            "line_order": "VNRecognizeTextRequest.results returned order; no post-sort",
            "word_segmentation": "Foundation String.enumerateSubstrings(.byWords); boxes obtained from VNRecognizedText.boundingBox(for:) for those exact UTF16 ranges; no generated geometry"]
        do {
            let sourceURL = URL(fileURLWithPath: page["raster_path_absolute"] as! String)
            guard let source = CGImageSourceCreateWithURL(sourceURL as CFURL, nil),
                  let image = CGImageSourceCreateImageAtIndex(source, 0, [kCGImageSourceShouldCacheImmediately: true] as CFDictionary)
            else { throw NSError(domain: "AppleVisionLocal", code: 1, userInfo: [NSLocalizedDescriptionKey: "Image decode failed"]) }
            result["analysis_width_px"] = image.width
            result["analysis_height_px"] = image.height
            let request = VNRecognizeTextRequest()
            request.revision = config["revision"] as! Int
            request.recognitionLevel = .accurate
            request.recognitionLanguages = config["recognition_languages"] as! [String]
            request.usesLanguageCorrection = config["uses_language_correction"] as! Bool
            request.automaticallyDetectsLanguage = false
            request.minimumTextHeight = 0
            let inferenceStarted = Date()
            try VNImageRequestHandler(cgImage: image, orientation: .up, options: [:]).perform([request])
            result["inference_elapsed_sec"] = Date().timeIntervalSince(inferenceStarted)
            var lines: [[String: Any]] = []
            for (idx, observation) in (request.results ?? []).enumerated() {
                let candidates = observation.topCandidates(3)
                guard let top = candidates.first else { continue }
                var words: [[String: Any]] = []
                top.string.enumerateSubstrings(in: top.string.startIndex..<top.string.endIndex, options: [.byWords]) { substring, range, _, _ in
                    guard let text = substring else { return }
                    let nsRange = NSRange(range, in: top.string)
                    var word: [String: Any] = ["text": text, "utf16_location": nsRange.location, "utf16_length": nsRange.length,
                        "recognition_confidence": NSNull(), "recognition_confidence_status": "Vision does not expose independent word recognition confidence",
                        "parent_candidate_confidence": top.confidence, "confidence_calibrated": false]
                    do {
                        if let box = try top.boundingBox(for: range) {
                            word["bbox_normalized"] = bbox(box.boundingBox)
                            word["quadrilateral_normalized"] = quad(box)
                            word["box_observation_confidence"] = box.confidence
                            word["bbox_source"] = "VNRecognizedText.boundingBox(for:)"
                        } else { word["bbox_status"] = "API returned nil" }
                    } catch { word["bbox_status"] = "API error"; word["bbox_error"] = String(reflecting: error) }
                    words.append(word)
                }
                lines.append(["line_id": String(format: "L%04d", idx + 1), "text": top.string,
                    "candidate_confidence": top.confidence, "observation_confidence": observation.confidence,
                    "confidence_calibrated": false, "bbox_normalized": bbox(observation.boundingBox),
                    "quadrilateral_normalized": quad(observation), "words": words,
                    "alternatives": candidates.dropFirst().map { ["text": $0.string, "candidate_confidence": $0.confidence] }])
            }
            result["status"] = "success"
            result["lines"] = lines
            result["page_text"] = lines.map { $0["text"] as! String }.joined(separator: "\n")
        } catch {
            result["status"] = "error"
            result["error"] = String(reflecting: error)
            result["error_domain"] = (error as NSError).domain
            result["error_code"] = (error as NSError).code
            result["lines"] = []
            result["page_text"] = ""
        }
        result["elapsed_sec"] = Date().timeIntervalSince(started)
        try data(result).write(to: dest, options: .atomic)
        print("\(page["cohort"]!) \(pid) \(result["status"]!) \(String(format: "%.3f", Date().timeIntervalSince(started)))s")
        fflush(stdout)
    }
}
