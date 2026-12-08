import AppKit
import Foundation

// Isolated visual prototype for the Warren Buffett Shorts demo.
// This does not change the production MysteryMind renderer.

let width = 1080
let height = 1920
let fps = 30
let duration = 30.0

guard CommandLine.arguments.count >= 2 else {
    fputs("Usage: render_stickman_demo.swift OUTPUT_DIR [PREVIEW_SECONDS]\n", stderr)
    exit(2)
}

let outputDir = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
try FileManager.default.createDirectory(at: outputDir, withIntermediateDirectories: true)
let requestedPreview = CommandLine.arguments.count > 2 ? Double(CommandLine.arguments[2]) : nil
let previewTime = requestedPreview.flatMap { $0 >= 0 ? $0 : nil }
let frameCount = previewTime == nil ? Int(duration * Double(fps)) : 1
let captionsPath = CommandLine.arguments.count > 3 ? CommandLine.arguments[3] : nil

struct Caption {
    let start: Double
    let end: Double
    let value: String
}

func parseTimestamp(_ value: String) -> Double? {
    let pieces = value.replacingOccurrences(of: ",", with: ".").split(separator: ":")
    guard pieces.count == 3,
        let hours = Double(pieces[0]), let minutes = Double(pieces[1]), let seconds = Double(pieces[2]) else { return nil }
    return hours * 3600 + minutes * 60 + seconds
}

func loadCaptions(_ path: String?) -> [Caption] {
    guard let path, let source = try? String(contentsOfFile: path, encoding: .utf8) else { return [] }
    let blocks = source.components(separatedBy: "\n\n")
    return blocks.compactMap { block in
        let lines = block.split(whereSeparator: \.isNewline).map(String.init)
        guard let timingIndex = lines.firstIndex(where: { $0.contains(" --> ") }) else { return nil }
        let times = lines[timingIndex].components(separatedBy: " --> ")
        guard times.count == 2, let start = parseTimestamp(times[0]), let end = parseTimestamp(times[1]) else { return nil }
        let value = lines.dropFirst(timingIndex + 1).joined(separator: " ").trimmingCharacters(in: .whitespaces)
        return value.isEmpty ? nil : Caption(start: start, end: end, value: value)
    }
}

let captions = loadCaptions(captionsPath)

let ink = NSColor(calibratedRed: 0.10, green: 0.12, blue: 0.13, alpha: 1)
let paper = NSColor(calibratedRed: 0.98, green: 0.97, blue: 0.93, alpha: 1)
let muted = NSColor(calibratedRed: 0.42, green: 0.45, blue: 0.43, alpha: 1)
let sage = NSColor(calibratedRed: 0.30, green: 0.53, blue: 0.39, alpha: 1)
let gold = NSColor(calibratedRed: 0.88, green: 0.63, blue: 0.24, alpha: 1)
let paleGold = NSColor(calibratedRed: 0.97, green: 0.90, blue: 0.68, alpha: 1)
let coral = NSColor(calibratedRed: 0.78, green: 0.35, blue: 0.27, alpha: 1)
let white = NSColor.white

func rect(_ x: CGFloat, _ y: CGFloat, _ w: CGFloat, _ h: CGFloat) -> NSRect {
    NSRect(x: x, y: CGFloat(height) - y - h, width: w, height: h)
}

func fillRect(_ x: CGFloat, _ y: CGFloat, _ w: CGFloat, _ h: CGFloat, _ color: NSColor) {
    color.setFill()
    NSBezierPath(rect: rect(x, y, w, h)).fill()
}

func fillRounded(_ x: CGFloat, _ y: CGFloat, _ w: CGFloat, _ h: CGFloat, _ radius: CGFloat, _ color: NSColor) {
    color.setFill()
    NSBezierPath(roundedRect: rect(x, y, w, h), xRadius: radius, yRadius: radius).fill()
}

func strokeRounded(_ x: CGFloat, _ y: CGFloat, _ w: CGFloat, _ h: CGFloat, _ radius: CGFloat, _ color: NSColor, _ lineWidth: CGFloat = 4) {
    let path = NSBezierPath(roundedRect: rect(x, y, w, h), xRadius: radius, yRadius: radius)
    path.lineWidth = lineWidth
    color.setStroke()
    path.stroke()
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
    for p in points.dropFirst() {
        cg.addLine(to: CGPoint(x: p.x, y: CGFloat(height) - p.y))
    }
    cg.strokePath()
    cg.restoreGState()
}

func circle(_ cx: CGFloat, _ cy: CGFloat, _ radius: CGFloat, fill: NSColor, stroke: NSColor? = nil, lineWidth: CGFloat = 4) {
    let path = NSBezierPath(ovalIn: rect(cx - radius, cy - radius, radius * 2, radius * 2))
    fill.setFill()
    path.fill()
    if let stroke {
        path.lineWidth = lineWidth
        stroke.setStroke()
        path.stroke()
    }
}

func text(_ value: String, x: CGFloat, y: CGFloat, w: CGFloat, h: CGFloat, size: CGFloat, color: NSColor = ink, weight: NSFont.Weight = .regular, alignment: NSTextAlignment = .left) {
    let paragraph = NSMutableParagraphStyle()
    paragraph.alignment = alignment
    paragraph.lineBreakMode = .byWordWrapping
    let font = NSFont.systemFont(ofSize: size, weight: weight)
    let attrs: [NSAttributedString.Key: Any] = [.font: font, .foregroundColor: color, .paragraphStyle: paragraph]
    (value as NSString).draw(in: rect(x, y, w, h), withAttributes: attrs)
}

func smooth(_ value: Double) -> CGFloat {
    let x = min(1, max(0, value))
    return CGFloat(x * x * (3 - 2 * x))
}

func lerp(_ a: CGFloat, _ b: CGFloat, _ p: CGFloat) -> CGFloat { a + (b - a) * p }

func drawBackground() {
    fillRect(0, 0, CGFloat(width), CGFloat(height), paper)
    // A quiet notebook grid gives the composition a hand-made editorial feel.
    let grid = NSColor(calibratedRed: 0.82, green: 0.84, blue: 0.79, alpha: 0.34)
    for x in stride(from: 30, through: width, by: 54) {
        line([CGPoint(x: x, y: 80), CGPoint(x: x, y: 1840)], color: grid, width: 1)
    }
    for y in stride(from: 90, through: height, by: 54) {
        line([CGPoint(x: 0, y: y), CGPoint(x: width, y: y)], color: grid, width: 1)
    }
}

func drawHeader() {
    fillRounded(64, 90, 12, 54, 6, sage)
    text("MONEY, MADE SIMPLE", x: 96, y: 90, w: 440, h: 54, size: 27, color: sage, weight: .bold)
    text("A 30-SECOND STORY", x: 690, y: 97, w: 325, h: 38, size: 20, color: muted, weight: .semibold, alignment: .right)
}

func drawTopTitle(_ t: Double) {
    let title: String
    let subtitle: String
    if t < 5 {
        title = "THE LONG GAME"
        subtitle = "How Buffett built patiently"
    } else if t < 12 {
        title = "BUY THE BUSINESS"
        subtitle = "Understand what it can earn"
    } else if t < 19 {
        title = "LET CASH FLOW"
        subtitle = "Give good companies room to grow"
    } else if t < 26 {
        title = "THINK IN DECADES"
        subtitle = "Time can do the heavy lifting"
    } else {
        title = "WANT THE FULL STORY?"
        subtitle = "Watch the complete Buffett breakdown"
    }
    text(title, x: 64, y: 208, w: 940, h: 100, size: 75, color: ink, weight: .heavy)
    text(subtitle, x: 68, y: 310, w: 890, h: 54, size: 31, color: muted, weight: .medium)
    fillRounded(68, 378, 174, 10, 5, gold)
}

func drawReportCard(_ x: CGFloat, _ y: CGFloat, progress: CGFloat) {
    // Separately drawn paper/report layer; the highlight sweeps across the figure.
    fillRounded(x + 8, y + 13, 382, 510, 20, NSColor(calibratedWhite: 0.1, alpha: 0.10))
    fillRounded(x, y, 382, 510, 20, white)
    strokeRounded(x, y, 382, 510, 20, ink, 4)
    text("BERKSHIRE LETTER", x: x + 28, y: y + 30, w: 325, h: 38, size: 22, color: sage, weight: .bold)
    text("A BUSINESS\nIS WORTH ITS\nFUTURE CASH", x: x + 28, y: y + 88, w: 326, h: 153, size: 38, color: ink, weight: .heavy)
    fillRounded(x + 27, y + 270, 324, 56, 8, paleGold)
    text("OWNER EARNINGS", x: x + 40, y: y + 278, w: 304, h: 39, size: 25, color: ink, weight: .bold)
    for i in 0..<4 {
        let yy = y + 355 + CGFloat(i) * 30
        let reveal = max(0.16, min(1, progress + CGFloat(i) * 0.08))
        fillRounded(x + 30, yy, 278 * reveal, 8, 4, i == 0 ? gold : NSColor(calibratedWhite: 0.72, alpha: 1))
    }
    text("1986", x: x + 286, y: y + 449, w: 64, h: 30, size: 19, color: muted, weight: .semibold, alignment: .right)
}

func drawBusinessCard(_ x: CGFloat, _ y: CGFloat, _ alpha: CGFloat) {
    let tint = white.withAlphaComponent(max(0.01, alpha))
    fillRounded(x, y, 190, 190, 20, tint)
    strokeRounded(x, y, 190, 190, 20, ink.withAlphaComponent(max(0.1, alpha)), 4)
    // Simple shop/building symbol
    line([CGPoint(x: x + 40, y: y + 84), CGPoint(x: x + 150, y: y + 84)], color: sage.withAlphaComponent(alpha), width: 7)
    line([CGPoint(x: x + 50, y: y + 84), CGPoint(x: x + 58, y: y + 54), CGPoint(x: x + 132, y: y + 54), CGPoint(x: x + 140, y: y + 84)], color: ink.withAlphaComponent(alpha), width: 6)
    fillRounded(x + 58, y + 93, 28, 40, 3, paleGold.withAlphaComponent(alpha))
    fillRounded(x + 103, y + 93, 32, 58, 3, sage.withAlphaComponent(alpha))
    text("A REAL BUSINESS", x: x + 12, y: y + 151, w: 166, h: 26, size: 15, color: muted.withAlphaComponent(alpha), weight: .bold, alignment: .center)
}

func drawChartCard(_ x: CGFloat, _ y: CGFloat, _ progress: CGFloat) {
    fillRounded(x + 6, y + 10, 454, 360, 18, NSColor(calibratedWhite: 0.1, alpha: 0.10))
    fillRounded(x, y, 454, 360, 18, white)
    strokeRounded(x, y, 454, 360, 18, ink, 4)
    text("VALUE OVER TIME", x: x + 25, y: y + 24, w: 400, h: 35, size: 22, color: muted, weight: .bold)
    let baseY = y + 292
    line([CGPoint(x: x + 42, y: baseY), CGPoint(x: x + 418, y: baseY)], color: ink, width: 4)
    let heights: [CGFloat] = [42, 72, 100, 136, 174, 225]
    for i in 0..<heights.count {
        let reveal = min(1, max(0, progress * CGFloat(heights.count) - CGFloat(i)))
        let bh = heights[i] * reveal
        let bx = x + 53 + CGFloat(i) * 58
        fillRounded(bx, baseY - bh, 33, bh, 7, i == heights.count - 1 ? gold : sage)
    }
    let linePoints: [CGPoint] = [
        CGPoint(x: x + 58, y: baseY - 12), CGPoint(x: x + 116, y: baseY - 53),
        CGPoint(x: x + 174, y: baseY - 81), CGPoint(x: x + 232, y: baseY - 127),
        CGPoint(x: x + 290, y: baseY - 161), CGPoint(x: x + 348, y: baseY - 218),
        CGPoint(x: x + 402, y: baseY - 252)
    ]
    let count = max(2, min(linePoints.count, Int(CGFloat(linePoints.count - 1) * progress) + 2))
    let partial = Array(linePoints.prefix(count))
    line(partial, color: coral, width: 8)
    if let last = partial.last { circle(last.x, last.y, 9, fill: gold, stroke: ink, lineWidth: 3) }
}

func drawCoins(_ t: Double) {
    guard t >= 11, t < 20 else { return }
    let p = smooth((t - 11) / 7)
    for i in 0..<3 {
        let stagger = CGFloat(i) * 0.17
        let q = max(0, min(1, p - stagger))
        let x = lerp(442 + CGFloat(i) * 18, 618, q)
        let y = lerp(1115 + CGFloat(i) * 53, 1090, q) - sin(q * .pi) * 115
        circle(x, y, 28, fill: gold, stroke: ink, lineWidth: 4)
        text("$", x: x - 15, y: y - 20, w: 30, h: 38, size: 28, color: ink, weight: .bold, alignment: .center)
    }
}

func drawTimeline(_ t: Double) {
    guard t >= 20 else { return }
    let p = smooth((t - 20) / 3)
    let left: CGFloat = 100
    let right = lerp(100, 978, p)
    let y: CGFloat = 1440
    line([CGPoint(x: left, y: y), CGPoint(x: right, y: y)], color: sage, width: 10)
    let years = ["1965", "1985", "2005", "2025"]
    for i in 0..<years.count {
        let x = left + CGFloat(i) * 292
        let visible = min(1, max(0, p * 4 - CGFloat(i)))
        if visible > 0 {
            circle(x, y, 15, fill: gold, stroke: ink, lineWidth: 4)
            text(years[i], x: x - 43, y: y + 25, w: 86, h: 36, size: 20, color: ink, weight: .bold, alignment: .center)
        }
    }
}

func drawCaption(_ t: Double) {
    guard let caption = captions.first(where: { t >= $0.start && t < $0.end }) else { return }
    let edge = min(smooth((t - caption.start) / 0.12), smooth((caption.end - t) / 0.12))
    let alpha = max(0, min(1, edge))
    fillRounded(60, 1570, 960, 142, 22, NSColor(calibratedWhite: 0.035, alpha: 0.84 * alpha))
    text(caption.value, x: 91, y: 1588, w: 898, h: 110, size: 39, color: white.withAlphaComponent(alpha), weight: .semibold, alignment: .center)
}

func drawStickman(centerX: CGFloat, headY: CGFloat, scale s: CGFloat, phase: CGFloat, mode: String) {
    let bob = mode == "walk" ? abs(sin(phase)) * 10 * s : sin(phase * 0.5) * 2 * s
    let cx = centerX
    let hy = headY - bob
    let shoulderY = hy + 95 * s
    let hipY = hy + 235 * s
    let stroke: CGFloat = 11 * s

    // Oversized friendly head and simple face keep it readable at phone size.
    circle(cx, hy, 48 * s, fill: NSColor(calibratedRed: 1.0, green: 0.84, blue: 0.68, alpha: 1), stroke: ink, lineWidth: 6 * s)
    circle(cx - 16 * s, hy - 3 * s, 4.7 * s, fill: ink)
    circle(cx + 16 * s, hy - 3 * s, 4.7 * s, fill: ink)
    line([CGPoint(x: cx - 12 * s, y: hy + 20 * s), CGPoint(x: cx, y: hy + 25 * s), CGPoint(x: cx + 12 * s, y: hy + 20 * s)], color: ink, width: 4 * s)
    line([CGPoint(x: cx, y: hy + 48 * s), CGPoint(x: cx, y: hipY)], color: ink, width: stroke)

    let swing = sin(phase) * 42 * s
    let armL: [CGPoint]
    let armR: [CGPoint]
    if mode == "point" {
        armL = [CGPoint(x: cx - 4 * s, y: shoulderY), CGPoint(x: cx - 57 * s, y: shoulderY + 74 * s), CGPoint(x: cx - 93 * s, y: shoulderY + 115 * s)]
        armR = [CGPoint(x: cx + 4 * s, y: shoulderY), CGPoint(x: cx + 72 * s, y: shoulderY - 23 * s), CGPoint(x: cx + 151 * s, y: shoulderY - 61 * s)]
    } else if mode == "up" {
        armL = [CGPoint(x: cx - 4 * s, y: shoulderY), CGPoint(x: cx - 58 * s, y: shoulderY + 77 * s), CGPoint(x: cx - 98 * s, y: shoulderY + 120 * s)]
        armR = [CGPoint(x: cx + 4 * s, y: shoulderY), CGPoint(x: cx + 52 * s, y: shoulderY - 88 * s), CGPoint(x: cx + 72 * s, y: shoulderY - 155 * s)]
    } else {
        armL = [CGPoint(x: cx - 4 * s, y: shoulderY), CGPoint(x: cx - 61 * s, y: shoulderY + 45 * s + swing), CGPoint(x: cx - 102 * s, y: shoulderY + 87 * s + swing)]
        armR = [CGPoint(x: cx + 4 * s, y: shoulderY), CGPoint(x: cx + 61 * s, y: shoulderY + 45 * s - swing), CGPoint(x: cx + 102 * s, y: shoulderY + 87 * s - swing)]
    }
    line(armL, width: stroke)
    line(armR, width: stroke)

    let kneeL = CGPoint(x: cx - 54 * s + swing, y: hipY + 115 * s)
    let kneeR = CGPoint(x: cx + 54 * s - swing, y: hipY + 115 * s)
    let footL = CGPoint(x: kneeL.x - 30 * s + swing * 0.25, y: hipY + 225 * s + abs(sin(phase)) * 35 * s)
    let footR = CGPoint(x: kneeR.x + 30 * s - swing * 0.25, y: hipY + 225 * s + abs(cos(phase)) * 35 * s)
    line([CGPoint(x: cx - 5 * s, y: hipY), kneeL, footL], width: stroke)
    line([CGPoint(x: cx + 5 * s, y: hipY), kneeR, footR], width: stroke)
    line([CGPoint(x: footL.x - 17 * s, y: footL.y), CGPoint(x: footL.x + 21 * s, y: footL.y)], color: ink, width: stroke)
    line([CGPoint(x: footR.x - 17 * s, y: footR.y), CGPoint(x: footR.x + 21 * s, y: footR.y)], color: ink, width: stroke)
}

func render(_ t: Double, to url: URL) throws {
    guard let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: width, pixelsHigh: height,
        bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
        colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0),
        let context = NSGraphicsContext(bitmapImageRep: bitmap) else {
        throw NSError(domain: "StickmanDemo", code: 1, userInfo: [NSLocalizedDescriptionKey: "Could not create frame canvas"])
    }
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = context
    context.imageInterpolation = .high
    drawBackground()
    drawHeader()
    drawTopTitle(t)

    // A three-piece visual collage enters independently and remains editable.
    let paperP = smooth((t - 3.5) / 1.5)
    let reportIn = lerp(1160, 615, paperP)
    let reportX = lerp(reportIn, 1160, smooth((t - 18) / 2.0))
    drawReportCard(reportX, 485, progress: smooth((t - 7) / 7))

    let businessP = smooth((t - 7) / 1.2)
    let businessIn = lerp(1150, 715, businessP)
    let businessX = lerp(businessIn, 1150, smooth((t - 17) / 2.0))
    drawBusinessCard(businessX, 1035, businessP * (1 - smooth((t - 17) / 2.0)))

    let chartP = smooth((t - 12) / 5)
    let chartIn = lerp(1150, 570, smooth((t - 13) / 1.2))
    let chartX = lerp(chartIn, 1150, smooth((t - 18) / 2.5))
    drawChartCard(chartX, 1185, chartP)
    drawCoins(t)
    drawTimeline(t)

    let walkIn = smooth(t / 3.1)
    let walkAcross = smooth((t - 18.5) / 5)
    let x: CGFloat
    if t < 3.2 { x = lerp(-130, 270, walkIn) }
    else if t < 18.5 { x = 270 }
    else if t < 25.5 { x = lerp(270, 420, walkAcross) }
    else { x = 310 }
    let mode = t < 3.2 || (t >= 18.5 && t < 25.5) ? "walk" : (t >= 25.5 ? "up" : "point")
    drawStickman(centerX: x, headY: 790, scale: 1.13, phase: CGFloat(t * 7.0), mode: mode)

    drawCaption(t)

    if t >= 25.5 {
        let reveal = smooth((t - 25.5) / 0.9)
        fillRounded(125, 520, 830, 150, 28, NSColor.white.withAlphaComponent(reveal))
        strokeRounded(125, 520, 830, 150, 28, ink.withAlphaComponent(reveal), 5)
        text("WATCH THE FULL STORY", x: 160, y: 550, w: 760, h: 84, size: 47, color: sage.withAlphaComponent(reveal), weight: .heavy, alignment: .center)
    }

    NSGraphicsContext.restoreGraphicsState()
    guard let data = bitmap.representation(using: .png, properties: [:]) else {
        throw NSError(domain: "StickmanDemo", code: 2, userInfo: [NSLocalizedDescriptionKey: "Could not encode frame"])
    }
    try data.write(to: url, options: .atomic)
}

for frame in 0..<frameCount {
    let time = previewTime ?? Double(frame) / Double(fps)
    let name = String(format: "frame_%04d.png", frame)
    try render(time, to: outputDir.appendingPathComponent(name))
    if frame > 0 && frame % 150 == 0 { print("Rendered \(frame)/\(frameCount) frames") }
}
print("Rendered \(frameCount) frame(s) at \(width)x\(height)")
