import AppKit
import Foundation

struct Phase: Decodable {
    let start: Double
    let end: Double
    let action: String
    let prop: String
    let variant: Int
    let label: String
}

struct Spec: Decodable {
    let title: String
    let category: String
    let beats: [String]
    let duration: Double
    let phases: [Phase]?
}

struct Caption {
    let start: Double
    let end: Double
    let value: String
}

let width = 1080
let height = 1920
let fps = 30

guard CommandLine.arguments.count >= 4 else {
    fputs("Usage: render_stickman_short.swift SPEC_JSON CAPTIONS_SRT OUTPUT_DIR\n", stderr)
    exit(2)
}

let specURL = URL(fileURLWithPath: CommandLine.arguments[1])
let spec = try JSONDecoder().decode(Spec.self, from: Data(contentsOf: specURL))
let duration = min(60, max(30, spec.duration))
let captionsPath = CommandLine.arguments[2]
let outputDir = URL(fileURLWithPath: CommandLine.arguments[3], isDirectory: true)
try FileManager.default.createDirectory(at: outputDir, withIntermediateDirectories: true)

let ink = NSColor(calibratedRed: 0.10, green: 0.12, blue: 0.13, alpha: 1)
let paper = NSColor(calibratedWhite: 0.995, alpha: 1)
let muted = NSColor(calibratedRed: 0.42, green: 0.45, blue: 0.43, alpha: 1)
let sage = NSColor(calibratedRed: 0.30, green: 0.53, blue: 0.39, alpha: 1)
let gold = NSColor(calibratedRed: 0.88, green: 0.63, blue: 0.24, alpha: 1)
let teal = NSColor(calibratedRed: 0.16, green: 0.56, blue: 0.58, alpha: 1)
let white = NSColor.white

func rect(_ x: CGFloat, _ y: CGFloat, _ w: CGFloat, _ h: CGFloat) -> NSRect {
    NSRect(x: x, y: CGFloat(height) - y - h, width: w, height: h)
}

func line(_ points: [CGPoint], color: NSColor = ink, width lineWidth: CGFloat = 6) {
    guard points.count > 1, let cg = NSGraphicsContext.current?.cgContext else { return }
    cg.saveGState()
    cg.setStrokeColor(color.cgColor)
    cg.setLineWidth(lineWidth)
    cg.setLineCap(.round)
    cg.setLineJoin(.round)
    cg.beginPath()
    cg.move(to: CGPoint(x: points[0].x, y: CGFloat(height) - points[0].y))
    for point in points.dropFirst() { cg.addLine(to: CGPoint(x: point.x, y: CGFloat(height) - point.y)) }
    cg.strokePath()
    cg.restoreGState()
}

func circle(_ cx: CGFloat, _ cy: CGFloat, _ radius: CGFloat, fill: NSColor,
            stroke: NSColor? = nil, lineWidth: CGFloat = 4) {
    let shape = NSBezierPath(ovalIn: rect(cx - radius, cy - radius, radius * 2, radius * 2))
    fill.setFill()
    shape.fill()
    if let stroke {
        shape.lineWidth = lineWidth
        stroke.setStroke()
        shape.stroke()
    }
}

func rounded(_ x: CGFloat, _ y: CGFloat, _ w: CGFloat, _ h: CGFloat, _ radius: CGFloat,
             fill: NSColor, stroke: NSColor? = nil, lineWidth: CGFloat = 4) {
    let shape = NSBezierPath(roundedRect: rect(x, y, w, h), xRadius: radius, yRadius: radius)
    fill.setFill()
    shape.fill()
    if let stroke {
        shape.lineWidth = lineWidth
        stroke.setStroke()
        shape.stroke()
    }
}

func text(_ value: String, x: CGFloat, y: CGFloat, w: CGFloat, h: CGFloat, size: CGFloat,
          color: NSColor = ink, weight: NSFont.Weight = .regular, alignment: NSTextAlignment = .left,
          minimumSize: CGFloat? = nil) {
    let paragraph = NSMutableParagraphStyle()
    paragraph.alignment = alignment
    paragraph.lineBreakMode = .byWordWrapping
    paragraph.lineSpacing = size * 0.08
    var chosen = size
    if let minimumSize {
        while chosen > minimumSize {
            let attrs: [NSAttributedString.Key: Any] = [.font: NSFont.systemFont(ofSize: chosen, weight: weight), .paragraphStyle: paragraph]
            let bounds = (value as NSString).boundingRect(with: NSSize(width: w, height: 1000),
                                                           options: [.usesLineFragmentOrigin, .usesFontLeading], attributes: attrs)
            if bounds.height <= h { break }
            chosen -= 2
        }
    }
    (value as NSString).draw(in: rect(x, y, w, h), withAttributes: [
        .font: NSFont.systemFont(ofSize: chosen, weight: weight),
        .foregroundColor: color,
        .paragraphStyle: paragraph,
    ])
}

func smooth(_ value: Double) -> CGFloat {
    let x = min(1, max(0, value))
    return CGFloat(x * x * (3 - 2 * x))
}

func parseTimestamp(_ value: String) -> Double? {
    let values = value.replacingOccurrences(of: ",", with: ".").split(separator: ":")
    guard values.count == 3, let h = Double(values[0]), let m = Double(values[1]), let s = Double(values[2]) else { return nil }
    return h * 3600 + m * 60 + s
}

func readCaptions() -> [Caption] {
    guard let source = try? String(contentsOfFile: captionsPath, encoding: .utf8) else { return [] }
    return source.components(separatedBy: "\n\n").compactMap { block in
        let rows = block.split(whereSeparator: \.isNewline).map(String.init)
        guard let index = rows.firstIndex(where: { $0.contains(" --> ") }) else { return nil }
        let values = rows[index].components(separatedBy: " --> ")
        guard values.count == 2, let start = parseTimestamp(values[0]), let end = parseTimestamp(values[1]) else { return nil }
        let value = rows.dropFirst(index + 1).joined(separator: " ").trimmingCharacters(in: .whitespaces)
        return value.isEmpty ? nil : Caption(start: start, end: end, value: value)
    }
}

let captions = readCaptions()
let suppliedPhases = (spec.phases ?? []).filter { $0.end > $0.start }
let phases: [Phase] = suppliedPhases.isEmpty
    ? (0..<3).map { index in
        let start = duration * Double(index) / 3
        return Phase(start: start, end: duration * Double(index + 1) / 3,
                     action: ["hook", "mechanism", "conclusion"][index], prop: "general", variant: index % 2,
                     label: spec.beats.indices.contains(index) ? spec.beats[index] : ["THE QUESTION", "THE KEY IDEA", "THE TAKEAWAY"][index])
    }
    : suppliedPhases

func currentPhase(_ t: Double) -> (index: Int, phase: Phase) {
    for (index, phase) in phases.enumerated() where t >= phase.start && t < phase.end {
        return (index, phase)
    }
    return (phases.count - 1, phases[phases.count - 1])
}

func drawBackground() {
    paper.setFill()
    rect(0, 0, CGFloat(width), CGFloat(height)).fill()
    let grid = NSColor(calibratedRed: 0.82, green: 0.84, blue: 0.79, alpha: 0.20)
    for x in stride(from: CGFloat(30), through: CGFloat(width), by: 54) {
        line([CGPoint(x: x, y: 70), CGPoint(x: x, y: 1850)], color: grid, width: 1)
    }
    for y in stride(from: CGFloat(80), through: CGFloat(height), by: 54) {
        line([CGPoint(x: 0, y: y), CGPoint(x: CGFloat(width), y: y)], color: grid, width: 1)
    }
}

func drawArrow(_ from: CGPoint, _ to: CGPoint, color: NSColor = gold) {
    line([from, to], color: color, width: 8)
    let angle = atan2(to.y - from.y, to.x - from.x)
    let wing: CGFloat = 20
    line([to, CGPoint(x: to.x - wing * cos(angle - .pi / 5), y: to.y - wing * sin(angle - .pi / 5))], color: color, width: 8)
    line([to, CGPoint(x: to.x - wing * cos(angle + .pi / 5), y: to.y - wing * sin(angle + .pi / 5))], color: color, width: 8)
}

func drawTopicSymbol(_ prop: String, centerX: CGFloat, centerY: CGFloat) {
    switch prop {
    case "finance":
        circle(centerX, centerY, 40, fill: gold, stroke: ink, lineWidth: 4)
        text("$", x: centerX - 32, y: centerY - 33, w: 64, h: 66, size: 49, color: ink, weight: .heavy, alignment: .center)
    case "technology":
        rounded(centerX - 44, centerY - 44, 88, 88, 12, fill: teal, stroke: ink, lineWidth: 4)
        text("AI", x: centerX - 34, y: centerY - 26, w: 68, h: 52, size: 33, color: white, weight: .heavy, alignment: .center)
        for offset: CGFloat in [-28, 0, 28] {
            line([CGPoint(x: centerX + offset, y: centerY - 60), CGPoint(x: centerX + offset, y: centerY - 44)], color: ink, width: 4)
            line([CGPoint(x: centerX + offset, y: centerY + 44), CGPoint(x: centerX + offset, y: centerY + 60)], color: ink, width: 4)
        }
    case "geography":
        let points = [CGPoint(x: centerX - 47, y: centerY - 22), CGPoint(x: centerX, y: centerY + 28), CGPoint(x: centerX + 49, y: centerY - 32)]
        drawArrow(points[0], points[1], color: teal)
        drawArrow(points[1], points[2], color: gold)
        for point in points { circle(point.x, point.y, 9, fill: ink) }
    case "science":
        circle(centerX, centerY, 9, fill: gold)
        for angle in [CGFloat(-28), CGFloat(32), CGFloat(90)] {
            let transform = NSAffineTransform()
            transform.translateX(by: centerX, yBy: CGFloat(height) - centerY)
            transform.rotate(byDegrees: angle)
            let ring = NSBezierPath(ovalIn: NSRect(x: -54, y: -18, width: 108, height: 36))
            ring.transform(using: transform as AffineTransform)
            ring.lineWidth = 4
            teal.setStroke()
            ring.stroke()
        }
    case "health":
        line([CGPoint(x: centerX - 60, y: centerY), CGPoint(x: centerX - 30, y: centerY),
              CGPoint(x: centerX - 12, y: centerY + 34), CGPoint(x: centerX + 5, y: centerY - 34),
              CGPoint(x: centerX + 24, y: centerY + 13), CGPoint(x: centerX + 60, y: centerY + 13)], color: teal, width: 8)
    default:
        circle(centerX, centerY, 35, fill: NSColor(calibratedWhite: 0.95, alpha: 1), stroke: teal, lineWidth: 5)
        circle(centerX, centerY, 9, fill: gold)
    }
}

func drawPhaseIllustration(_ phase: Phase, centerX: CGFloat, centerY: CGFloat, progress: Double) {
    let reveal = smooth(progress / 0.85)
    if phase.action == "hook" {
        let size = 128 + 38 * reveal
        text("?", x: centerX - size / 2, y: centerY - size / 2, w: size, h: size,
             size: size, color: gold, weight: .heavy, alignment: .center)
        for (index, angle) in [CGFloat(-0.8), -0.25, 0.35, 0.9].enumerated() {
            let reach = CGFloat(index + 1) * reveal
            let from = CGPoint(x: centerX + cos(angle) * (92 + reach * 5), y: centerY + sin(angle) * (72 + reach * 5))
            let to = CGPoint(x: centerX + cos(angle) * (116 + reach * 20), y: centerY + sin(angle) * (88 + reach * 18))
            line([from, to], color: gold.withAlphaComponent(reveal), width: 7)
        }
    } else if phase.action == "explanation" {
        // A small freestanding board is a prop in the scene, not a panel that
        // replaces the canvas. Its lines draw in as the character turns to it.
        rounded(centerX - 172, centerY - 119, 344, 238, 14, fill: white, stroke: ink, lineWidth: 5)
        line([CGPoint(x: centerX - 146, y: centerY - 142), CGPoint(x: centerX - 146, y: centerY - 119)], color: ink, width: 5)
        line([CGPoint(x: centerX + 146, y: centerY - 142), CGPoint(x: centerX + 146, y: centerY - 119)], color: ink, width: 5)
        for (index, offset) in [CGFloat(-58), 0, 58].enumerated() {
            let rowProgress = smooth((progress - (0.08 + Double(index) * 0.28)) / 0.20)
            let length = (190 - CGFloat(index) * 24) * rowProgress
            line([CGPoint(x: centerX - 126, y: centerY + offset), CGPoint(x: centerX - 126 + length, y: centerY + offset)],
                 color: index == 0 ? gold : teal, width: 8)
        }
        let secondRow = smooth((progress - 0.34) / 0.12)
        let thirdRow = smooth((progress - 0.68) / 0.12)
        let markerY = centerY - 58 + (secondRow + thirdRow) * 58
        circle(centerX + 83, markerY, 9, fill: gold.withAlphaComponent(reveal))
        drawTopicSymbol(phase.prop, centerX: centerX + 112, centerY: centerY + 65)
    } else if phase.action == "mechanism" {
        let points = [CGPoint(x: centerX - 190, y: centerY), CGPoint(x: centerX, y: centerY + 50), CGPoint(x: centerX + 190, y: centerY)]
        if reveal > 0.15 { drawArrow(points[0], CGPoint(x: points[0].x + (points[1].x - points[0].x) * reveal, y: points[0].y + (points[1].y - points[0].y) * reveal), color: teal) }
        if reveal > 0.45 { drawArrow(points[1], CGPoint(x: points[1].x + (points[2].x - points[1].x) * reveal, y: points[1].y + (points[2].y - points[1].y) * reveal), color: gold) }
        for (index, point) in points.enumerated() where reveal > Double(index) * 0.22 {
            circle(point.x, point.y, 30, fill: index == 1 ? gold : teal, stroke: ink, lineWidth: 4)
        }
        drawTopicSymbol(phase.prop, centerX: centerX, centerY: centerY - 148)
    } else if phase.action == "evidence" {
        let baseline = centerY + 98
        line([CGPoint(x: centerX - 195, y: baseline), CGPoint(x: centerX + 195, y: baseline)], color: ink, width: 5)
        let heights: [CGFloat] = [76, 112, 158, 196]
        for (index, targetHeight) in heights.enumerated() {
            let x = centerX - 166 + CGFloat(index) * 103
            let barReveal = smooth((progress - Double(index) * 0.18) / 0.22)
            let barHeight = targetHeight * barReveal
            rounded(x, baseline - barHeight, 56, barHeight, 9, fill: index == heights.count - 1 ? gold : teal)
        }
        drawTopicSymbol(phase.prop, centerX: centerX + 186, centerY: centerY - 120)
    } else if phase.action == "mystery" {
        let scan = (1 - reveal) * 105
        let lensX = centerX - 48 + scan
        circle(lensX, centerY + 8, 72, fill: .clear, stroke: teal, lineWidth: 13)
        line([CGPoint(x: lensX + 51, y: centerY - 44), CGPoint(x: lensX + 137, y: centerY - 125)], color: teal, width: 18)
        text("?", x: lensX - 38, y: centerY - 45, w: 76, h: 88, size: 68, color: gold, weight: .heavy, alignment: .center)
        circle(centerX + 112, centerY - 122, 10, fill: gold.withAlphaComponent(reveal))
    } else {
        for index in 0..<3 {
            let y = centerY - 87 + CGFloat(index) * 82
            let checkReveal = smooth((progress - Double(index) * 0.29) / 0.20)
            circle(centerX - 158, y, 25, fill: sage.withAlphaComponent(checkReveal))
            line([CGPoint(x: centerX - 173, y: y), CGPoint(x: centerX - 161, y: y - 14), CGPoint(x: centerX - 139, y: y + 16)],
                 color: white.withAlphaComponent(checkReveal), width: 8)
            let length = 185 * checkReveal
            line([CGPoint(x: centerX - 103, y: y), CGPoint(x: centerX - 103 + length, y: y)], color: ink.withAlphaComponent(checkReveal), width: 9)
        }
        drawTopicSymbol(phase.prop, centerX: centerX + 154, centerY: centerY + 68)
    }
}

func drawStoryStage(_ t: Double, _ index: Int, _ phase: Phase) {
    let actionLabel = ["hook": "THE QUESTION", "explanation": "THE EXPLANATION", "mechanism": "HOW IT WORKS",
                       "evidence": "CHECK THE EVIDENCE", "mystery": "WHAT REMAINS UNKNOWN", "conclusion": "THE TAKEAWAY"][phase.action] ?? "ONE IDEA AT A TIME"
    let indexLabel = String(format: "%02d", index + 1)
    let countLabel = String(format: "%02d", phases.count)
    text("\(indexLabel)  /  \(countLabel)  ·  \(actionLabel)", x: 528, y: 544, w: 492, h: 38,
         size: 21, color: sage, weight: .bold)
    text(phase.label, x: 528, y: 592, w: 492, h: 118,
         size: 36, color: ink, weight: .bold, minimumSize: 27)
    line([CGPoint(x: 530, y: 734), CGPoint(x: 1010, y: 734)], color: NSColor(calibratedRed: 0.84, green: 0.85, blue: 0.81, alpha: 1), width: 4)
    let segmentWidth = 480.0 / Double(phases.count)
    let progress = min(1, max(0, (t - phase.start) / max(0.01, phase.end - phase.start)))
    let activeX = 530 + CGFloat(Double(index) * segmentWidth + segmentWidth * progress)
    line([CGPoint(x: 530, y: 734), CGPoint(x: activeX, y: 734)], color: gold, width: 7)
    drawPhaseIllustration(phase, centerX: 770, centerY: 1000, progress: min(1, max(0, (t - phase.start) / max(0.01, phase.end - phase.start))))
}

func drawStickman(_ t: Double, _ phaseIndex: Int, _ action: String) {
    let targets: [String: CGFloat] = ["hook": 330, "explanation": 388, "mechanism": 326,
                                      "evidence": 390, "mystery": 332, "conclusion": 376]
    let currentTarget = targets[action] ?? 350
    let previousTarget = phaseIndex == 0 ? CGFloat(70) : (targets[phases[max(0, phaseIndex - 1)].action] ?? 350)
    let phaseStart = phases[phaseIndex].start
    let phase = phases[phaseIndex]
    let phaseProgress = min(1, max(0, (t - phase.start) / max(0.01, phase.end - phase.start)))
    let travel = smooth((t - phaseStart) / 1.25)
    let settle = smooth((t - phaseStart) / 0.78)
    let cx = previousTarget + (currentTarget - previousTarget) * travel
    let headY: CGFloat = 868 - (action == "hook" ? (1 - settle) * 5 : 0)
    let shoulder = headY + 88
    let hip = headY + 232
    let step = (action == "hook" || action == "explanation" || action == "conclusion") ? sin(travel * .pi) * 23 : 0

    circle(cx, headY, 51, fill: NSColor(calibratedRed: 1, green: 0.84, blue: 0.68, alpha: 1), stroke: ink, lineWidth: 6)
    let surprised = action == "hook"
    let lookRight: CGFloat = ["explanation", "mechanism", "evidence", "conclusion"].contains(action) ? 4 : 0
    circle(cx - 16 + lookRight, headY - 3, surprised ? 6 : 4, fill: ink)
    circle(cx + 16 + lookRight, headY - 3, surprised ? 6 : 4, fill: ink)
    if action == "mystery" {
        line([CGPoint(x: cx - 26, y: headY + 18), CGPoint(x: cx - 11, y: headY + 25)], width: 5)
        line([CGPoint(x: cx + 9, y: headY + 25), CGPoint(x: cx + 25, y: headY + 18)], width: 5)
        line([CGPoint(x: cx - 10, y: headY - 24), CGPoint(x: cx + 9, y: headY - 24)], width: 5)
    } else if surprised {
        circle(cx, headY + 19, 8, fill: ink)
        line([CGPoint(x: cx - 27, y: headY - 23), CGPoint(x: cx - 13, y: headY - 34)], width: 5)
        line([CGPoint(x: cx + 13, y: headY - 34), CGPoint(x: cx + 27, y: headY - 23)], width: 5)
    } else {
        line([CGPoint(x: cx - 12, y: headY + 18), CGPoint(x: cx, y: headY + 25), CGPoint(x: cx + 12, y: headY + 18)], width: 5)
    }
    line([CGPoint(x: cx, y: headY + 50), CGPoint(x: cx, y: hip)], width: 12)

    let leftElbow: CGPoint
    let leftHand: CGPoint
    let rightElbow: CGPoint
    let rightHand: CGPoint
    switch action {
    case "hook":
        leftElbow = CGPoint(x: cx - 45, y: shoulder - 8)
        leftHand = CGPoint(x: cx + 13, y: headY + 48)
        rightElbow = CGPoint(x: cx + 55, y: shoulder - 42)
        rightHand = CGPoint(x: cx + 120, y: shoulder - 108)
    case "explanation":
        leftElbow = CGPoint(x: cx - 43, y: shoulder + 22)
        leftHand = CGPoint(x: cx - 24, y: shoulder + 94)
        let secondRow = smooth((phaseProgress - 0.34) / 0.12)
        let thirdRow = smooth((phaseProgress - 0.68) / 0.12)
        let rowOffset = 14 - secondRow * 58 - thirdRow * 58
        rightElbow = CGPoint(x: cx + 115, y: shoulder - 8 + rowOffset * 0.32)
        rightHand = CGPoint(x: cx + 248, y: shoulder - rowOffset)
    case "mechanism":
        leftElbow = CGPoint(x: cx - 67, y: shoulder - 32)
        leftHand = CGPoint(x: cx - 122, y: shoulder - 80)
        rightElbow = CGPoint(x: cx + 72, y: shoulder - 18)
        rightHand = CGPoint(x: cx + 132, y: shoulder - 74)
    case "evidence":
        leftElbow = CGPoint(x: cx - 59, y: shoulder - 2)
        leftHand = CGPoint(x: cx - 109, y: shoulder - 49)
        rightElbow = CGPoint(x: cx + 62, y: shoulder - 52)
        rightHand = CGPoint(x: cx + 128, y: shoulder - 122)
    case "mystery":
        leftElbow = CGPoint(x: cx - 48, y: shoulder - 28)
        leftHand = CGPoint(x: cx - 11, y: headY + 50)
        rightElbow = CGPoint(x: cx + 59, y: shoulder - 1)
        rightHand = CGPoint(x: cx + 113, y: shoulder - 53)
    default:
        leftElbow = CGPoint(x: cx - 60, y: shoulder + 9)
        leftHand = CGPoint(x: cx - 124, y: shoulder - 20)
        rightElbow = CGPoint(x: cx + 59, y: shoulder - 50)
        rightHand = CGPoint(x: cx + 92, y: shoulder - 128)
    }
    func arm(_ from: CGPoint, _ to: CGPoint) -> CGPoint {
        CGPoint(x: from.x + (to.x - from.x) * settle, y: from.y + (to.y - from.y) * settle)
    }
    let neutralLeftElbow = CGPoint(x: cx - 45, y: shoulder + 43)
    let neutralLeftHand = CGPoint(x: cx - 82, y: shoulder + 84)
    let neutralRightElbow = CGPoint(x: cx + 45, y: shoulder + 43)
    let neutralRightHand = CGPoint(x: cx + 82, y: shoulder + 84)
    let le = arm(neutralLeftElbow, leftElbow)
    let lh = arm(neutralLeftHand, leftHand)
    let re = arm(neutralRightElbow, rightElbow)
    let rh = arm(neutralRightHand, rightHand)
    line([CGPoint(x: cx - 5, y: shoulder), le, lh], width: 11)
    line([CGPoint(x: cx + 5, y: shoulder), re, rh], width: 11)
    circle(lh.x, lh.y, 8, fill: white, stroke: ink, lineWidth: 4)
    circle(rh.x, rh.y, 8, fill: white, stroke: ink, lineWidth: 4)
    if action == "mystery" {
        circle(cx + 125, shoulder - 70, 27, fill: .clear, stroke: teal, lineWidth: 7)
        line([CGPoint(x: cx + 144, y: shoulder - 91), CGPoint(x: cx + 167, y: shoulder - 114)], color: teal, width: 10)
    }

    let kneeL = CGPoint(x: cx - 41 - step, y: hip + 106)
    let kneeR = CGPoint(x: cx + 41 + step, y: hip + 106)
    let footL = CGPoint(x: kneeL.x - 22, y: 1430 + (action == "hook" ? step * 0.35 : 0))
    let footR = CGPoint(x: kneeR.x + 22, y: 1430 + (action == "hook" ? (20 - step) * 0.18 : 0))
    line([CGPoint(x: cx - 5, y: hip), kneeL, footL], width: 11)
    line([CGPoint(x: cx + 5, y: hip), kneeR, footR], width: 11)
    line([CGPoint(x: footL.x - 19, y: footL.y), CGPoint(x: footL.x + 20, y: footL.y)], width: 11)
    line([CGPoint(x: footR.x - 19, y: footR.y), CGPoint(x: footR.x + 20, y: footR.y)], width: 11)
}

func drawCaption(_ t: Double) {
    guard let cue = captions.first(where: { t >= $0.start && t < $0.end }) else { return }
    let alpha = min(smooth((t - cue.start) / 0.12), smooth((cue.end - t) / 0.12))
    rounded(54, 1578, 972, 138, 22, fill: NSColor(calibratedWhite: 0.035, alpha: 0.88 * alpha))
    text(cue.value, x: 82, y: 1593, w: 916, h: 108, size: 40,
         color: white.withAlphaComponent(alpha), weight: .semibold, alignment: .center, minimumSize: 30)
}

func render(_ t: Double, to url: URL) throws {
    guard let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: width, pixelsHigh: height,
        bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
        colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0),
        let context = NSGraphicsContext(bitmapImageRep: bitmap) else {
        throw NSError(domain: "StickmanShort", code: 1, userInfo: [NSLocalizedDescriptionKey: "Could not create frame canvas"])
    }
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = context
    context.imageInterpolation = .high
    drawBackground()
    rounded(64, 78, 12, 54, 6, fill: sage)
    text(spec.category.uppercased(), x: 96, y: 84, w: 580, h: 46, size: 22, color: sage, weight: .bold, minimumSize: 16)
    text("\(Int(duration))-SECOND EXPLAINER", x: 704, y: 88, w: 310, h: 38, size: 19, color: muted, weight: .semibold, alignment: .right)
    text(spec.title, x: 62, y: 182, w: 956, h: 242, size: 67, color: ink, weight: .heavy, minimumSize: 42)
    text("ONE IDEA · START TO FINISH", x: 66, y: 438, w: 900, h: 45, size: 29, color: muted, weight: .medium)
    rounded(68, 505, 174, 10, 5, fill: gold)
    let active = currentPhase(t)
    drawStoryStage(t, active.index, active.phase)
    drawStickman(t, active.index, active.phase.action)
    drawCaption(t)
    NSGraphicsContext.restoreGraphicsState()
    guard let data = bitmap.representation(using: .png, properties: [:]) else {
        throw NSError(domain: "StickmanShort", code: 2, userInfo: [NSLocalizedDescriptionKey: "Could not encode frame"])
    }
    try data.write(to: url, options: .atomic)
}

for frame in 0..<Int(duration * Double(fps)) {
    let name = String(format: "frame_%04d.png", frame)
    try render(Double(frame) / Double(fps), to: outputDir.appendingPathComponent(name))
}
print("Rendered \(Int(duration * Double(fps))) scene-action frames at 1080x1920")
