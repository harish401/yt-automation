import AppKit
import Foundation

struct Beat: Decodable {
    let start: Double
    let end: Double
    let title: String
    let kind: String
    let values: [Double]
    let voice_text: String?
}

struct Caption: Decodable {
    let start: Double
    let end: Double
    let text: String
}

struct Timeline: Decodable {
    let duration: Double
    let beats: [Beat]
    let captions: [Caption]
}

let width = 1920
let height = 1080
let fps = 30
guard CommandLine.arguments.count == 3 else {
    fputs("Usage: render_coded_editorial.swift TIMELINE_JSON OUTPUT_MP4\n", stderr)
    exit(2)
}
let timelineURL = URL(fileURLWithPath: CommandLine.arguments[1])
let outputURL = URL(fileURLWithPath: CommandLine.arguments[2])
let timeline = try JSONDecoder().decode(Timeline.self, from: Data(contentsOf: timelineURL))

let ink = NSColor(calibratedRed: 0.025, green: 0.031, blue: 0.039, alpha: 1)
let paper = NSColor(calibratedRed: 0.94, green: 0.92, blue: 0.86, alpha: 1)
let muted = NSColor(calibratedRed: 0.68, green: 0.69, blue: 0.68, alpha: 1)
let red = NSColor(calibratedRed: 0.92, green: 0.10, blue: 0.08, alpha: 1)
let white = NSColor(calibratedWhite: 0.98, alpha: 1)

func clamp(_ x: Double) -> Double { min(1, max(0, x)) }
func ease(_ x: Double) -> CGFloat { let v = clamp(x); return CGFloat(v * v * (3 - 2 * v)) }
func rect(_ x: CGFloat, _ y: CGFloat, _ w: CGFloat, _ h: CGFloat) -> NSRect {
    NSRect(x: x, y: CGFloat(height) - y - h, width: w, height: h)
}
func rounded(_ x: CGFloat, _ y: CGFloat, _ w: CGFloat, _ h: CGFloat, _ r: CGFloat, _ fill: NSColor) {
    fill.setFill(); NSBezierPath(roundedRect: rect(x, y, w, h), xRadius: r, yRadius: r).fill()
}
func text(_ value: String, _ x: CGFloat, _ y: CGFloat, _ w: CGFloat, _ h: CGFloat,
          _ size: CGFloat, _ colour: NSColor = white, _ weight: NSFont.Weight = .regular,
          _ align: NSTextAlignment = .left) {
    let p = NSMutableParagraphStyle(); p.alignment = align; p.lineBreakMode = .byWordWrapping
    (value as NSString).draw(in: rect(x, y, w, h), withAttributes: [
        .font: NSFont.systemFont(ofSize: size, weight: weight), .foregroundColor: colour,
        .paragraphStyle: p,
    ])
}
func line(_ points: [CGPoint], _ colour: NSColor, _ widthValue: CGFloat = 4) {
    guard points.count > 1 else { return }
    let p = NSBezierPath(); p.lineWidth = widthValue; p.lineCapStyle = .round; p.lineJoinStyle = .round
    p.move(to: NSPoint(x: points[0].x, y: CGFloat(height) - points[0].y))
    for point in points.dropFirst() { p.line(to: NSPoint(x: point.x, y: CGFloat(height) - point.y)) }
    colour.setStroke(); p.stroke()
}
func circle(_ x: CGFloat, _ y: CGFloat, _ r: CGFloat, _ fill: NSColor, _ stroke: NSColor? = nil, _ lineWidth: CGFloat = 4) {
    let shape = NSBezierPath(ovalIn: rect(x - r, y - r, r * 2, r * 2))
    fill.setFill(); shape.fill()
    if let stroke { shape.lineWidth = lineWidth; stroke.setStroke(); shape.stroke() }
}
func drawBase(_ t: Double, _ section: String) {
    let start: NSColor
    let finish: NSColor
    if section.contains("OCEAN") || section.contains("FLOW") {
        start = NSColor(calibratedRed: 0.02, green: 0.12, blue: 0.24, alpha: 1)
        finish = NSColor(calibratedRed: 0.00, green: 0.34, blue: 0.39, alpha: 1)
    } else if section.contains("TEMPERATURE") || section.contains("SINK") {
        start = NSColor(calibratedRed: 0.12, green: 0.05, blue: 0.24, alpha: 1)
        finish = NSColor(calibratedRed: 0.54, green: 0.10, blue: 0.18, alpha: 1)
    } else if section.contains("MAP") {
        start = NSColor(calibratedRed: 0.04, green: 0.10, blue: 0.25, alpha: 1)
        finish = NSColor(calibratedRed: 0.18, green: 0.08, blue: 0.40, alpha: 1)
    } else {
        start = ink
        finish = NSColor(calibratedRed: 0.08, green: 0.06, blue: 0.16, alpha: 1)
    }
    NSGradient(starting: start, ending: finish)?.draw(in: NSRect(x: 0, y: 0, width: width, height: height), angle: -25)
    let grid = NSColor(calibratedWhite: 1, alpha: 0.035)
    for x in stride(from: CGFloat(64), through: CGFloat(width), by: 96) { line([CGPoint(x: x, y: 64), CGPoint(x: x, y: 1010)], grid, 1) }
    line([CGPoint(x: 64, y: 80), CGPoint(x: 72, y: 80)], red, 6)
    text("MYSTERYMIND  /  ORIGINAL DOCUMENTARY", 92, 57, 900, 34, 20, muted, .bold)
    text(section.uppercased(), 1250, 57, 600, 34, 18, muted, .semibold, .right)
    rounded(64, 1018, 1792, 4, 2, NSColor(calibratedWhite: 1, alpha: 0.16))
    rounded(64, 1018, 1792 * CGFloat(clamp(t / timeline.duration)), 4, 2, red)
}

func drawFlow(_ beat: Beat, _ p: Double, _ t: Double) {
    drawBase(t, "OCEAN FLOW")
    text("WARM WATER MOVES HEAT", 148, 174, 1200, 60, 42, white, .bold)
    text(beat.title, 150, 244, 1200, 42, 23, NSColor(calibratedWhite: 0.82, alpha: 1), .medium)
    // Two animated current paths: cyan surface flow and coral return flow.
    for lane in 0..<2 {
        var points: [CGPoint] = []
        for i in 0...80 {
            let x = CGFloat(160 + i * 20)
            let phase = CGFloat(t * (lane == 0 ? 2.0 : -1.5))
            let y = CGFloat(485 + lane * 170) + sin(CGFloat(i) * 0.22 + phase) * 44
            points.append(CGPoint(x: x, y: y))
        }
        line(points, lane == 0 ? NSColor(calibratedRed: 0.15, green: 0.92, blue: 0.94, alpha: 1) : NSColor(calibratedRed: 1.0, green: 0.38, blue: 0.20, alpha: 1), 14)
        let dotIndex = Int((t * (lane == 0 ? 16 : 11)).truncatingRemainder(dividingBy: 80))
        let dot = points[max(0, min(80, dotIndex))]
        circle(dot.x, dot.y, 20, paper)
    }
    text("heat", 1580, 455, 180, 34, 22, paper, .bold)
    text("moisture", 1530, 625, 240, 34, 22, NSColor(calibratedRed: 1.0, green: 0.48, blue: 0.30, alpha: 1), .bold)
}

func drawSinking(_ beat: Beat, _ p: Double, _ t: Double) {
    drawBase(t, "SINKING WATER")
    text("COLD WATER SINKS", 148, 174, 1000, 60, 44, white, .bold)
    text(beat.title, 150, 244, 1200, 42, 23, muted, .medium)
    rounded(170, 360, 1580, 5, 2, NSColor(calibratedRed: 0.25, green: 0.88, blue: 0.96, alpha: 0.9))
    for row in 0..<5 {
        let y = CGFloat(430 + row * 80)
        line([CGPoint(x: 190, y: y), CGPoint(x: 1720, y: y)], NSColor(calibratedWhite: 1, alpha: 0.10), 2)
    }
    let reveal = ease((p - 0.08) / 0.75)
    for index in 0..<8 {
        let x = CGFloat(260 + index * 180)
        let y = CGFloat(410 + ((index * 43) % 250)) + CGFloat(reveal) * 190
        circle(x, y, 16, index % 2 == 0 ? NSColor(calibratedRed: 0.33, green: 0.86, blue: 1, alpha: 1) : NSColor(calibratedRed: 0.34, green: 0.55, blue: 0.98, alpha: 1))
        line([CGPoint(x: x, y: y + 22), CGPoint(x: x, y: min(880, y + 90))], paper.withAlphaComponent(0.65), 5)
    }
    text("denser water", 760, 870, 430, 40, 27, paper, .bold, .center)
}

func drawTemperature(_ beat: Beat, _ p: Double, _ t: Double) {
    drawBase(t, "TEMPERATURE MAP")
    text("CLIMATE IMPACT", 148, 174, 900, 60, 44, white, .bold)
    text(beat.title, 150, 244, 1200, 42, 23, muted, .medium)
    for index in 0..<12 {
        let x = CGFloat(200 + index * 125)
        let reveal = ease((p - Double(index) * 0.04) / 0.55)
        let heat = CGFloat(index) / 11.0
        let colour = NSColor(calibratedRed: 0.12 + 0.88 * heat, green: 0.82 - 0.62 * heat, blue: 0.95 - 0.80 * heat, alpha: reveal)
        rounded(x, 490 - CGFloat(260 * heat) * reveal, 74, CGFloat(180 + 260 * heat) * reveal, 14, colour)
    }
    text("cooler", 180, 850, 250, 35, 23, NSColor(calibratedRed: 0.45, green: 0.88, blue: 1, alpha: 1), .bold)
    text("warmer", 1490, 850, 250, 35, 23, NSColor(calibratedRed: 1, green: 0.54, blue: 0.30, alpha: 1), .bold, .right)
}

func drawMap(_ beat: Beat, _ p: Double, _ t: Double) {
    drawBase(t, "GLOBAL MAP")
    text("ONE OCEAN, MANY CLIMATES", 148, 174, 1300, 60, 42, white, .bold)
    text(beat.title, 150, 244, 1200, 42, 23, muted, .medium)
    circle(950, 560, 300, NSColor(calibratedRed: 0.04, green: 0.34, blue: 0.46, alpha: 1))
    circle(950, 560, 260, NSColor(calibratedRed: 0.04, green: 0.18, blue: 0.35, alpha: 1))
    for longitude in stride(from: -2, through: 2, by: 1) {
        line([CGPoint(x: 950 + CGFloat(longitude) * 75, y: 300), CGPoint(x: 950 + CGFloat(longitude) * 75, y: 820)], NSColor(calibratedWhite: 1, alpha: 0.12), 2)
    }
    for latitude in stride(from: -2, through: 2, by: 1) {
        line([CGPoint(x: 690, y: 560 + CGFloat(latitude) * 75), CGPoint(x: 1210, y: 560 + CGFloat(latitude) * 75)], NSColor(calibratedWhite: 1, alpha: 0.12), 2)
    }
    var route: [CGPoint] = []
    for i in 0...60 {
        let x = CGFloat(700 + i * 8)
        let y = CGFloat(650 - i * 3) + sin(CGFloat(i) * 0.22 + CGFloat(t)) * 22
        route.append(CGPoint(x: x, y: y))
    }
    line(route, NSColor(calibratedRed: 1.0, green: 0.55, blue: 0.20, alpha: 1), 12)
    let dot = route[Int((t * 12).truncatingRemainder(dividingBy: 60))]
    circle(dot.x, dot.y, 18, paper)
}

func drawLightning(_ beat: Beat, _ p: Double, _ t: Double) {
    drawBase(t, "STORM CHARGE")
    text("A FLASH THROUGH THE AIR", 148, 174, 1300, 60, 42, white, .bold)
    text(beat.title, 150, 244, 1200, 42, 23, muted, .medium)
    let sky = NSColor(calibratedRed: 0.10, green: 0.12, blue: 0.28, alpha: 1)
    rounded(210, 340, 1500, 510, 28, sky.withAlphaComponent(0.65))
    for cloud in 0..<8 {
        circle(CGFloat(300 + cloud * 180), CGFloat(420 + (cloud % 2) * 35), 88, NSColor(calibratedWhite: 0.10, alpha: 0.9))
    }
    let flicker = 0.75 + 0.25 * sin(t * 16)
    let bolt: [CGPoint] = [CGPoint(x: 960, y: 410), CGPoint(x: 900, y: 545), CGPoint(x: 975, y: 545), CGPoint(x: 865, y: 735), CGPoint(x: 940, y: 620), CGPoint(x: 875, y: 620)]
    line(bolt, NSColor(calibratedRed: 1, green: 0.86, blue: 0.34, alpha: flicker), 18)
    line(bolt, paper.withAlphaComponent(flicker), 6)
    for branch in 0..<4 {
        let x = CGFloat(640 + branch * 210)
        line([CGPoint(x: 960, y: 540), CGPoint(x: x, y: CGFloat(690 + branch * 12))], NSColor(calibratedRed: 0.35, green: 0.88, blue: 1, alpha: 0.72), 5)
    }
}

func drawThermal(_ beat: Beat, _ p: Double, _ t: Double) {
    drawBase(t, "THERMAL CHANNEL")
    text("AIR TURNS INTO HEAT", 148, 174, 1100, 60, 42, white, .bold)
    text(beat.title, 150, 244, 1200, 42, 23, muted, .medium)
    let reveal = ease(p / 0.7)
    let channelX: CGFloat = 960
    for ring in 0..<6 {
        let radius = CGFloat(90 + ring * 72) * reveal
        circle(channelX, 590, radius, NSColor(calibratedRed: 1.0, green: 0.18 + CGFloat(ring) * 0.09, blue: 0.04, alpha: 0.10), NSColor(calibratedRed: 1.0, green: 0.38 + CGFloat(ring) * 0.08, blue: 0.10, alpha: 0.75), 5)
    }
    line([CGPoint(x: channelX, y: 350), CGPoint(x: channelX, y: 820)], NSColor(calibratedRed: 1, green: 0.88, blue: 0.35, alpha: reveal), 26)
    line([CGPoint(x: channelX, y: 350), CGPoint(x: channelX, y: 820)], paper.withAlphaComponent(reveal), 7)
    text("30,000 K", 1170, 520, 430, 90, 62, NSColor(calibratedRed: 1, green: 0.75, blue: 0.30, alpha: reveal), .heavy)
    text("rapid expansion", 1180, 625, 390, 42, 24, paper.withAlphaComponent(reveal), .bold)
}

func drawSunCompare(_ beat: Beat, _ p: Double, _ t: Double) {
    drawBase(t, "TEMPERATURE SCALE")
    text("LIGHTNING VS. THE SUN", 148, 174, 1300, 60, 42, white, .bold)
    text(beat.title, 150, 244, 1200, 42, 23, muted, .medium)
    let reveal = ease(p / 0.65)
    circle(620, 575, 180 * reveal, NSColor(calibratedRed: 1, green: 0.30, blue: 0.08, alpha: 0.95))
    circle(620, 575, 130 * reveal, NSColor(calibratedRed: 1, green: 0.78, blue: 0.25, alpha: 0.95))
    text("SUN", 460, 810, 320, 50, 28, paper, .bold, .center)
    let boltX: CGFloat = 1320
    let bolt: [CGPoint] = [CGPoint(x: boltX, y: 390), CGPoint(x: boltX - 65, y: 560), CGPoint(x: boltX + 18, y: 560), CGPoint(x: boltX - 85, y: 770)]
    line(bolt, NSColor(calibratedRed: 1, green: 0.82, blue: 0.24, alpha: reveal), 28)
    text("LIGHTNING", 1150, 810, 350, 50, 28, paper, .bold, .center)
    line([CGPoint(x: 270, y: 910), CGPoint(x: 1680, y: 910)], paper.withAlphaComponent(0.25), 5)
    line([CGPoint(x: 620, y: 910), CGPoint(x: 1320, y: 910)], NSColor(calibratedRed: 1, green: 0.45, blue: 0.10, alpha: reveal), 12)
}

func drawShockwave(_ beat: Beat, _ p: Double, _ t: Double) {
    drawBase(t, "THUNDER WAVE")
    text("HEAT BECOMES SOUND", 148, 174, 1200, 60, 42, white, .bold)
    text(beat.title, 150, 244, 1200, 42, 23, muted, .medium)
    let center = CGPoint(x: 960, y: 575)
    for ring in 0..<5 {
        let phase = (p + Double(ring) * 0.12).truncatingRemainder(dividingBy: 1.0)
        let radius = CGFloat(110 + phase * 480)
        circle(center.x, center.y, radius, NSColor.clear, NSColor(calibratedRed: 1, green: 0.72, blue: 0.24, alpha: CGFloat(1 - phase) * 0.75), 8)
    }
    circle(center.x, center.y, 42, paper)
    text("THUNDER", 770, 850, 380, 48, 32, NSColor(calibratedRed: 1, green: 0.76, blue: 0.30, alpha: 1), .bold, .center)
}
func drawHook(_ beat: Beat, _ p: Double, _ t: Double) {
    drawBase(t, "THE QUESTION")
    let r = ease(p / 0.35)
    text("THE QUESTION", 148, 222, 700, 42, 28, red, .bold)
    text(beat.title, 142, 325 + 25 * (1 - r), 980, 250, 78, white.withAlphaComponent(r), .heavy)
    line([CGPoint(x: 148, y: 626), CGPoint(x: 148 + 680 * r, y: 626)], red, 9)
    circle(1450, 468, 195, NSColor(calibratedRed: 0.12, green: 0.13, blue: 0.14, alpha: 1))
    circle(1450, 468, 150, NSColor(calibratedRed: 0.07, green: 0.08, blue: 0.09, alpha: 1))
    text("?", 1320, 316, 260, 270, 210, red, .heavy, .center)
}
func drawMetric(_ beat: Beat, _ p: Double, _ t: Double) {
    drawBase(t, "THE NUMBER")
    rounded(128, 174, 1664, 700, 10, paper)
    text("SOURCE-BACKED METRIC", 190, 226, 700, 34, 21, ink.withAlphaComponent(0.70), .bold)
    let value = (beat.values.first ?? 0) * Double(ease((p - 0.05) / 0.7))
    text(String(format: "%.1f", value), 180, 330, 800, 190, 170, red, .heavy)
    text(beat.title, 194, 548, 1160, 100, 28, ink, .bold)
    line([CGPoint(x: 196, y: 686), CGPoint(x: 1490, y: 686)], ink.withAlphaComponent(0.18), 3)
    line([CGPoint(x: 196, y: 686), CGPoint(x: 196 + 1080 * ease((p - 0.1) / 0.7), y: 686)], red, 8)
    circle(1490, 686, 12, red)
}
func drawComparison(_ beat: Beat, _ p: Double, _ t: Double) {
    drawBase(t, "THE COMPARISON")
    text("ONE PERIOD. TWO RESULTS.", 148, 174, 1200, 60, 40, white, .bold)
    text(beat.title, 150, 242, 1200, 40, 23, muted, .medium)
    let base: CGFloat = 820
    let maxValue = max(beat.values.max() ?? 1, 1)
    for (index, value) in beat.values.prefix(2).enumerated() {
        let reveal = ease((p - Double(index) * 0.18) / 0.55)
        let h = CGFloat(value / maxValue) * 410 * reveal
        let x: CGFloat = index == 0 ? 585 : 1040
        rounded(x, base - h, 250, h, 10, index == 0 ? red : paper)
        text(String(format: "%.1f", value * Double(reveal)), x - 65, base - h - 72, 380, 60, 48, white, .heavy, .center)
        text(index == 0 ? "A" : "B", x - 60, 850, 370, 34, 24, muted, .bold, .center)
    }
    line([CGPoint(x: 380, y: base), CGPoint(x: 1510, y: base)], muted.withAlphaComponent(0.35), 3)
}
func drawProcess(_ beat: Beat, _ p: Double, _ t: Double) {
    drawBase(t, "HOW IT WORKS")
    text(beat.title, 148, 174, 1220, 80, 44, white, .bold)
    let labels = ["INPUT", "TRANSFORM", "RESULT"]
    for index in 0..<3 {
        let x = CGFloat(260 + index * 550)
        let reveal = ease((p - Double(index) * 0.18) / 0.42)
        rounded(x, 420 + 25 * (1 - reveal), 350, 190, 18, NSColor(calibratedRed: 0.08, green: 0.10, blue: 0.12, alpha: reveal))
        text(labels[index], x, 492 + 25 * (1 - reveal), 350, 40, 28, white.withAlphaComponent(reveal), .bold, .center)
        if index < 2 { line([CGPoint(x: x + 370, y: 515), CGPoint(x: x + 500, y: 515)], red.withAlphaComponent(reveal), 8) }
    }
}
func drawEvidence(_ beat: Beat, _ p: Double, _ t: Double) {
    drawBase(t, "THE EVIDENCE")
    text(beat.title, 148, 174, 1260, 90, 46, white, .bold)
    for index in 0..<3 {
        let reveal = ease((p - Double(index) * 0.12) / 0.4)
        let x = CGFloat(150 + index * 575)
        rounded(x, 390, 470, 260, 18, NSColor(calibratedRed: 0.08, green: 0.09, blue: 0.11, alpha: reveal))
        text(index == 0 ? "FACT" : (index == 1 ? "CONTEXT" : "LIMIT"), x + 30, 430, 410, 30, 18, red.withAlphaComponent(reveal), .bold)
        line([CGPoint(x: x + 32, y: 530), CGPoint(x: x + 400 * reveal, y: 530)], paper.withAlphaComponent(reveal), 8)
        line([CGPoint(x: x + 32, y: 570), CGPoint(x: x + 330 * reveal, y: 570)], muted.withAlphaComponent(reveal), 5)
    }
}
func drawTakeaway(_ beat: Beat, _ p: Double, _ t: Double) {
    drawBase(t, "THE TAKEAWAY")
    let r = ease(p / 0.38)
    text("THE TAKEAWAY", 148, 220, 700, 36, 26, red, .bold)
    text(beat.title, 142, 330 + 25 * (1 - r), 1120, 240, 76, white.withAlphaComponent(r), .heavy)
    line([CGPoint(x: 150, y: 634), CGPoint(x: 150 + 740 * r, y: 634)], red, 9)
    rounded(1320, 300, 380, 380, 190, NSColor(calibratedRed: 0.11, green: 0.12, blue: 0.13, alpha: 1))
    text("✓", 1350, 355, 320, 240, 170, red.withAlphaComponent(r), .heavy, .center)
}
func drawCaption(_ t: Double) {
    guard let cue = timeline.captions.first(where: { t >= $0.start && t < $0.end }) else { return }
    rounded(330, 930, 1260, 70, 10, ink.withAlphaComponent(0.92))
    line([CGPoint(x: 360, y: 945), CGPoint(x: 360, y: 988)], red, 6)
    text(cue.text, 398, 944, 1160, 42, 25, white, .semibold, .center)
}
func renderFrame(_ t: Double) throws -> Data {
    guard let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: width, pixelsHigh: height,
        bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
        colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0),
        let context = NSGraphicsContext(bitmapImageRep: bitmap) else { throw NSError(domain: "CodedEditorial", code: 1) }
    NSGraphicsContext.saveGraphicsState(); NSGraphicsContext.current = context
    let beat = timeline.beats.first(where: { t >= $0.start && t < $0.end }) ?? timeline.beats.last!
    let p = clamp((t - beat.start) / max(0.1, beat.end - beat.start))
    switch beat.kind {
    case "lightning": drawLightning(beat, p, t)
    case "thermal": drawThermal(beat, p, t)
    case "sun_compare": drawSunCompare(beat, p, t)
    case "shockwave": drawShockwave(beat, p, t)
    case "flow": drawFlow(beat, p, t)
    case "sinking": drawSinking(beat, p, t)
    case "temperature": drawTemperature(beat, p, t)
    case "map": drawMap(beat, p, t)
    case "hook": drawHook(beat, p, t)
    case "metric": drawMetric(beat, p, t)
    case "comparison": drawComparison(beat, p, t)
    case "process": drawProcess(beat, p, t)
    case "takeaway": drawTakeaway(beat, p, t)
    default: drawEvidence(beat, p, t)
    }
    drawCaption(t)
    NSGraphicsContext.restoreGraphicsState()
    guard let data = bitmap.bitmapData else { throw NSError(domain: "CodedEditorial", code: 2) }
    return Data(bytes: data, count: width * height * 4)
}

let ffmpeg = Process()
ffmpeg.executableURL = URL(fileURLWithPath: "/usr/bin/env")
ffmpeg.arguments = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", "1920x1080", "-r", "30", "-i", "-", "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p", "-movflags", "+faststart", outputURL.path]
let stdin = Pipe(); let stderrPipe = Pipe(); ffmpeg.standardInput = stdin; ffmpeg.standardError = stderrPipe
try ffmpeg.run()
for frame in 0..<Int(ceil(timeline.duration * Double(fps))) {
    try stdin.fileHandleForWriting.write(contentsOf: renderFrame(Double(frame) / Double(fps)))
}
try stdin.fileHandleForWriting.close()
ffmpeg.waitUntilExit()
if ffmpeg.terminationStatus != 0 { fputs(String(data: stderrPipe.fileHandleForReading.readDataToEndOfFile(), encoding: .utf8) ?? "ffmpeg failed\n", stderr); exit(Int32(ffmpeg.terminationStatus)) }
print("Rendered coded editorial timeline: \(timeline.duration)s")
