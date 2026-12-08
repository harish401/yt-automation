import AppKit
import Foundation

struct Card: Decodable {
    let path: String
    let width: Int
    let height: Int
    let kind: String
    let style: String?
    let eyebrow: String?
    let title: String
    let visual_prompt: String?
    let visual_kind: String?
    let metric_values: [Double]?
    let metric_labels: [String]?
    let background_path: String?
    let subtitle: String?
    let globe_allowed: Bool?
}

func color(_ red: CGFloat, _ green: CGFloat, _ blue: CGFloat, _ alpha: CGFloat = 1) -> NSColor {
    NSColor(calibratedRed: red, green: green, blue: blue, alpha: alpha)
}

func tamilFont(size: CGFloat, weight: NSFont.Weight) -> NSFont {
    let names = ["Tamil Sangam MN", "Tamil MN", "Arial Unicode MS"]
    for name in names {
        if let font = NSFont(name: name, size: size) {
            return font
        }
    }
    return NSFont.systemFont(ofSize: size, weight: weight)
}

func drawText(_ text: String, in rect: NSRect, size: CGFloat, color textColor: NSColor,
              weight: NSFont.Weight = .regular, alignment: NSTextAlignment = .left,
              minimumSize: CGFloat? = nil) {
    let paragraph = NSMutableParagraphStyle()
    paragraph.alignment = alignment
    paragraph.lineBreakMode = .byWordWrapping
    paragraph.lineSpacing = max(0, size * 0.12)
    var chosen = size
    if let minimumSize {
        while chosen > minimumSize {
            let font = tamilFont(size: chosen, weight: weight)
            let attributes: [NSAttributedString.Key: Any] = [.font: font, .paragraphStyle: paragraph]
            let bounds = (text as NSString).boundingRect(with: NSSize(width: rect.width, height: 10000),
                                                         options: [.usesLineFragmentOrigin, .usesFontLeading],
                                                         attributes: attributes)
            if bounds.height <= rect.height { break }
            chosen -= 2
        }
    }
    let attributes: [NSAttributedString.Key: Any] = [
        .font: tamilFont(size: chosen, weight: weight),
        .foregroundColor: textColor,
        .paragraphStyle: paragraph,
    ]
    (text as NSString).draw(in: rect, withAttributes: attributes)
}

func wrapLines(_ text: String, width: CGFloat, fontSize: CGFloat, weight: NSFont.Weight) -> String {
    let font = tamilFont(size: fontSize, weight: weight)
    var lines: [String] = []
    var current = ""
    for word in text.split(whereSeparator: { $0.isWhitespace }).map(String.init) {
        let candidate = current.isEmpty ? word : "\(current) \(word)"
        let candidateWidth = (candidate as NSString).size(withAttributes: [.font: font]).width
        if !current.isEmpty && candidateWidth > width {
            lines.append(current)
            current = word
        } else {
            current = candidate
        }
    }
    if !current.isEmpty { lines.append(current) }
    return lines.joined(separator: "\n")
}

func drawLine(_ start: NSPoint, _ end: NSPoint, color strokeColor: NSColor, width: CGFloat = 3) {
    let path = NSBezierPath()
    path.lineWidth = width
    path.lineCapStyle = .round
    path.move(to: start)
    path.line(to: end)
    strokeColor.setStroke()
    path.stroke()
}

func drawClock(center: NSPoint, radius: CGFloat, handAngle: CGFloat, accent: NSColor) {
    let face = NSBezierPath(ovalIn: NSRect(x: center.x - radius, y: center.y - radius,
                                           width: radius * 2, height: radius * 2))
    color(0.06, 0.16, 0.29, 0.92).setFill()
    face.fill()
    accent.setStroke()
    face.lineWidth = 7
    face.stroke()
    for tick in 0..<12 {
        let angle = CGFloat(tick) * .pi / 6
        let outer = NSPoint(x: center.x + cos(angle) * radius * 0.82, y: center.y + sin(angle) * radius * 0.82)
        let inner = NSPoint(x: center.x + cos(angle) * radius * 0.70, y: center.y + sin(angle) * radius * 0.70)
        drawLine(inner, outer, color: color(0.84, 0.92, 1, 0.82), width: 4)
    }
    let minute = NSPoint(x: center.x + cos(handAngle) * radius * 0.58, y: center.y + sin(handAngle) * radius * 0.58)
    let hour = NSPoint(x: center.x + cos(handAngle * 0.35 - 0.7) * radius * 0.37,
                       y: center.y + sin(handAngle * 0.35 - 0.7) * radius * 0.37)
    drawLine(center, minute, color: color(1, 0.80, 0.42), width: 7)
    drawLine(center, hour, color: .white, width: 11)
    let pin = NSBezierPath(ovalIn: NSRect(x: center.x - 9, y: center.y - 9, width: 18, height: 18))
    color(1, 0.80, 0.42).setFill()
    pin.fill()
}

func drawClockPair(center: NSPoint) {
    drawClock(center: NSPoint(x: center.x - 185, y: center.y), radius: 145,
              handAngle: 0.65, accent: color(0.35, 0.87, 0.96))
    drawClock(center: NSPoint(x: center.x + 185, y: center.y), radius: 145,
              handAngle: 0.91, accent: color(0.78, 0.56, 1))
    drawLine(NSPoint(x: center.x - 28, y: center.y + 4), NSPoint(x: center.x + 28, y: center.y + 4),
             color: color(1, 0.80, 0.42), width: 6)
    drawText("SATELLITE", in: NSRect(x: center.x - 325, y: center.y - 205, width: 280, height: 42),
             size: 22, color: color(0.69, 0.87, 1), weight: .bold, alignment: .center)
    drawText("GROUND", in: NSRect(x: center.x + 45, y: center.y - 205, width: 280, height: 42),
             size: 22, color: color(0.83, 0.72, 1), weight: .bold, alignment: .center)
}

func drawAtom(center: NSPoint) {
    for angle in [CGFloat(-24), CGFloat(36), CGFloat(90)] {
        let transform = NSAffineTransform()
        transform.translateX(by: center.x, yBy: center.y)
        transform.rotate(byDegrees: angle)
        let ring = NSBezierPath(ovalIn: NSRect(x: -310, y: -108, width: 620, height: 216))
        ring.transform(using: transform as AffineTransform)
        ring.lineWidth = 4
        color(0.36, 0.83, 0.96, 0.82).setStroke()
        ring.stroke()
    }
    let nucleus = NSBezierPath(ovalIn: NSRect(x: center.x - 54, y: center.y - 54, width: 108, height: 108))
    color(1, 0.72, 0.38).setFill()
    nucleus.fill()
    for point in [NSPoint(x: center.x + 280, y: center.y + 35), NSPoint(x: center.x - 175, y: center.y + 220),
                  NSPoint(x: center.x - 240, y: center.y - 130)] {
        let electron = NSBezierPath(ovalIn: NSRect(x: point.x - 17, y: point.y - 17, width: 34, height: 34))
        color(0.79, 0.56, 1).setFill()
        electron.fill()
    }
    let wave = NSBezierPath()
    wave.lineWidth = 5
    wave.move(to: NSPoint(x: center.x - 360, y: center.y - 280))
    wave.curve(to: NSPoint(x: center.x + 350, y: center.y - 280), controlPoint1: NSPoint(x: center.x - 140, y: center.y - 180), controlPoint2: NSPoint(x: center.x + 100, y: center.y - 380))
    color(0.31, 0.92, 0.83, 0.86).setStroke()
    wave.stroke()
}

func drawPortfolioIllustration(center: NSPoint) {
    let cards: [(CGFloat, CGFloat, CGFloat, CGFloat, String, NSColor)] = [
        (-300, 95, 250, 265, "OPERATING\nBUSINESSES", color(0.24, 0.19, 0.13, 0.98)),
        (0, -40, 250, 400, "PUBLIC\nHOLDINGS", color(0.18, 0.21, 0.17, 0.98)),
        (300, 75, 250, 305, "CASH &\nCAPITAL", color(0.28, 0.17, 0.12, 0.98)),
    ]
    for (x, y, width, height, label, fill) in cards {
        let rect = NSRect(x: center.x + x - width / 2, y: center.y + y - height / 2,
                          width: width, height: height)
        let panel = NSBezierPath(roundedRect: rect, xRadius: 28, yRadius: 28)
        fill.setFill()
        panel.fill()
        color(0.90, 0.70, 0.39, 0.86).setStroke()
        panel.lineWidth = 3
        panel.stroke()
        let coin = NSBezierPath(ovalIn: NSRect(x: rect.midX - 37, y: rect.midY + 25, width: 74, height: 74))
        color(1, 0.78, 0.40).setFill()
        coin.fill()
        drawText("•", in: NSRect(x: coin.bounds.minX, y: coin.bounds.minY + 6,
                                 width: coin.bounds.width, height: coin.bounds.height),
                 size: 52, color: color(0.16, 0.11, 0.07), weight: .bold, alignment: .center)
        drawText(label, in: NSRect(x: rect.minX + 18, y: rect.minY + 36,
                                   width: rect.width - 36, height: 76),
                 size: 22, color: .white, weight: .bold, alignment: .center, minimumSize: 18)
    }
    for x: CGFloat in [-150, 150] {
        let node = NSBezierPath(ovalIn: NSRect(x: center.x + x - 10, y: center.y + 54, width: 20, height: 20))
        color(1, 0.78, 0.40).setFill()
        node.fill()
    }
}

func drawPortfolioThumbnail(center: NSPoint) {
    let baseY = center.y - 105
    drawLine(NSPoint(x: center.x - 150, y: baseY), NSPoint(x: center.x + 150, y: baseY),
             color: color(0.91, 0.72, 0.43, 0.72), width: 3)
    let bars: [(CGFloat, CGFloat, NSColor)] = [
        (-112, 118, color(0.52, 0.60, 0.43)),
        (-38, 218, color(0.91, 0.68, 0.36)),
        (38, 170, color(0.69, 0.43, 0.30)),
        (112, 260, color(0.80, 0.68, 0.42)),
    ]
    for (x, height, fill) in bars {
        let rect = NSRect(x: center.x + x - 24, y: baseY, width: 48, height: height)
        let bar = NSBezierPath(roundedRect: rect, xRadius: 10, yRadius: 10)
        fill.setFill()
        bar.fill()
        color(0.98, 0.89, 0.69, 0.45).setStroke()
        bar.lineWidth = 2
        bar.stroke()
    }
    drawLine(NSPoint(x: center.x - 138, y: center.y + 72), NSPoint(x: center.x + 132, y: center.y + 188),
             color: color(0.98, 0.88, 0.62, 0.72), width: 3)
    for point in [NSPoint(x: center.x - 138, y: center.y + 72), NSPoint(x: center.x + 132, y: center.y + 188)] {
        let marker = NSBezierPath(ovalIn: NSRect(x: point.x - 7, y: point.y - 7, width: 14, height: 14))
        color(0.98, 0.88, 0.62).setFill()
        marker.fill()
    }
    drawText("BUSINESSES     OWNERSHIP     CAPITAL", in: NSRect(x: center.x - 172, y: baseY - 44,
                                                                    width: 344, height: 28),
             size: 13, color: color(0.82, 0.77, 0.66), weight: .bold, alignment: .center, minimumSize: 11)
}

func drawEditorialMotif(center: NSPoint, seedText: String) {
    // The artwork is composed per scene from its heading/prompt. It is decorative,
    // so it never implies fabricated chart values or an unrelated globe/space scene.
    var state: UInt64 = 14695981039346656037
    for byte in seedText.utf8 {
        state = (state ^ UInt64(byte)) &* 1099511628211
    }
    func next() -> CGFloat {
        state = state &* 6364136223846793005 &+ 1442695040888963407
        return CGFloat((state >> 32) % 10_000) / 10_000
    }

    let palette = [color(0.88, 0.65, 0.34), color(0.55, 0.68, 0.49), color(0.76, 0.43, 0.30)]
    let rect = NSRect(x: center.x - 380, y: center.y - 260, width: 760, height: 520)
    for index in 0..<4 {
        let width = 130 + next() * 120
        let height = 100 + next() * 150
        let x = rect.minX + 25 + next() * max(1, rect.width - width - 50)
        let y = rect.minY + 25 + next() * max(1, rect.height - height - 50)
        let panelRect = NSRect(x: x, y: y, width: width, height: height)
        let panel = NSBezierPath(roundedRect: panelRect, xRadius: 22, yRadius: 22)
        color(0.13, 0.11, 0.09, 0.94).setFill()
        panel.fill()
        palette[index % palette.count].withAlphaComponent(0.82).setStroke()
        panel.lineWidth = 4
        panel.stroke()

        let inset = CGFloat(18 + next() * 20)
        let barCount = 2 + Int(next() * 3)
        for bar in 0..<barCount {
            let barWidth = max(14, (width - inset * 2) / CGFloat(barCount * 2))
            let barHeight = 18 + next() * (height * 0.42)
            let barX = panelRect.minX + inset + CGFloat(bar) * (barWidth + 12)
            let barShape = NSBezierPath(roundedRect: NSRect(x: barX, y: panelRect.minY + inset,
                                                             width: barWidth, height: barHeight),
                                        xRadius: 7, yRadius: 7)
            palette[(index + bar) % palette.count].withAlphaComponent(0.74).setFill()
            barShape.fill()
        }
    }
}

func drawEditorialMetricCard(center: NSPoint, values: [Double], comparison: Bool) {
    let panelRect = NSRect(x: center.x - 410, y: center.y - 245, width: 820, height: 490)
    let panel = NSBezierPath(roundedRect: panelRect, xRadius: 20, yRadius: 20)
    color(0.92, 0.90, 0.84, 0.98).setFill()
    panel.fill()
    drawText(comparison ? "SOURCE-BACKED COMPARISON" : "SOURCE-BACKED METRIC",
             in: NSRect(x: panelRect.minX + 35, y: panelRect.maxY - 62, width: 620, height: 26),
             size: 16, color: color(0.08, 0.08, 0.08, 0.72), weight: .bold)
    let shown = Array(values.prefix(comparison ? 2 : 1))
    let maxValue = max(shown.max() ?? 1, 1)
    let baseline = panelRect.minY + 92
    let barWidth: CGFloat = comparison ? 190 : 300
    let gap: CGFloat = comparison ? 110 : 0
    for (index, value) in shown.enumerated() {
        let height = CGFloat(value / maxValue) * 260
        let x = panelRect.midX - (CGFloat(shown.count) * barWidth + CGFloat(max(0, shown.count - 1)) * gap) / 2
                 + CGFloat(index) * (barWidth + gap)
        let bar = NSBezierPath(roundedRect: NSRect(x: x, y: baseline, width: barWidth, height: max(8, height)),
                               xRadius: 12, yRadius: 12)
        (index == 0 ? color(0.91, 0.10, 0.09) : color(0.10, 0.11, 0.12, 0.75)).setFill()
        bar.fill()
        drawText(String(format: "%.1f", value), in: NSRect(x: x - 20, y: baseline + height + 18, width: barWidth + 40, height: 42),
                 size: 30, color: color(0.06, 0.06, 0.06), weight: .heavy, alignment: .center)
        drawText(comparison ? (index == 0 ? "A" : "B") : "VALUE",
                 in: NSRect(x: x - 20, y: baseline - 42, width: barWidth + 40, height: 24),
                 size: 14, color: color(0.10, 0.10, 0.10, 0.72), weight: .bold, alignment: .center)
    }
}

func drawCorrectionFlow(center: NSPoint) {
    let labels = ["ATOMIC CLOCK", "RELATIVITY MODEL", "TIME CORRECTION", "POSITION FIX"]
    let colors = [color(0.13, 0.45, 0.76), color(0.35, 0.32, 0.72), color(0.09, 0.57, 0.61), color(0.70, 0.40, 0.18)]
    for index in 0..<labels.count {
        let y = center.y + CGFloat(1 - index) * 145
        let box = NSBezierPath(roundedRect: NSRect(x: center.x - 255, y: y - 45, width: 510, height: 90), xRadius: 22, yRadius: 22)
        colors[index].setFill()
        box.fill()
        drawText(labels[index], in: NSRect(x: center.x - 220, y: y - 12, width: 440, height: 38),
                 size: 24, color: .white, weight: .bold, alignment: .center)
        if index < labels.count - 1 {
            let from = NSPoint(x: center.x, y: y - 54)
            let to = NSPoint(x: center.x, y: y - 91)
            drawLine(from, to, color: color(0.43, 0.86, 0.92), width: 5)
            let arrow = NSBezierPath()
            arrow.move(to: NSPoint(x: to.x - 11, y: to.y + 14))
            arrow.line(to: to)
            arrow.line(to: NSPoint(x: to.x + 11, y: to.y + 14))
            arrow.lineWidth = 5
            color(0.43, 0.86, 0.92).setStroke()
            arrow.stroke()
        }
    }
}

func drawSatellite(at point: NSPoint, scale: CGFloat = 1) {
    let body = NSBezierPath(roundedRect: NSRect(x: point.x - 27 * scale, y: point.y - 21 * scale,
                                                  width: 54 * scale, height: 42 * scale),
                            xRadius: 8 * scale, yRadius: 8 * scale)
    color(0.88, 0.94, 1).setFill()
    body.fill()
    let center = NSBezierPath(ovalIn: NSRect(x: point.x - 10 * scale, y: point.y - 10 * scale,
                                              width: 20 * scale, height: 20 * scale))
    color(0.12, 0.73, 0.83).setFill()
    center.fill()
    for side: CGFloat in [-1, 1] {
        let panel = NSBezierPath(roundedRect: NSRect(x: point.x + side * 70 * scale - 28 * scale,
                                                       y: point.y - 25 * scale, width: 56 * scale, height: 50 * scale),
                                 xRadius: 5 * scale, yRadius: 5 * scale)
        color(0.16, 0.45, 0.72, 0.95).setFill()
        panel.fill()
        for stripe: CGFloat in [-1, 0, 1] {
            drawLine(NSPoint(x: point.x + side * 70 * scale + stripe * 14 * scale, y: point.y - 20 * scale),
                     NSPoint(x: point.x + side * 70 * scale + stripe * 14 * scale, y: point.y + 20 * scale),
                     color: color(0.54, 0.78, 0.98, 0.72), width: 1.5 * scale)
        }
    }
}

func drawGlobe(center: NSPoint, radius: CGFloat) {
    let rect = NSRect(x: center.x - radius, y: center.y - radius, width: radius * 2, height: radius * 2)
    let globe = NSBezierPath(ovalIn: rect)
    NSGraphicsContext.saveGraphicsState()
    globe.addClip()
    NSGradient(starting: color(0.05, 0.38, 0.72), ending: color(0.02, 0.12, 0.34))!.draw(in: rect, angle: 25)
    for band: CGFloat in [-0.58, -0.28, 0, 0.28, 0.58] {
        let h = max(8, radius * 0.16)
        let latitude = NSBezierPath(ovalIn: NSRect(x: center.x - radius * 0.96,
                                                    y: center.y + band * radius - h / 2,
                                                    width: radius * 1.92, height: h))
        latitude.lineWidth = 2
        color(0.34, 0.80, 0.91, 0.38).setStroke()
        latitude.stroke()
    }
    for factor: CGFloat in [0.34, 0.66, 0.92] {
        let meridian = NSBezierPath(ovalIn: NSRect(x: center.x - radius * factor,
                                                    y: center.y - radius * 0.98,
                                                    width: radius * factor * 2, height: radius * 1.96))
        meridian.lineWidth = 2
        color(0.36, 0.78, 0.93, 0.36).setStroke()
        meridian.stroke()
    }
    NSGraphicsContext.restoreGraphicsState()
    color(0.34, 0.91, 0.95, 0.92).setStroke()
    globe.lineWidth = 4
    globe.stroke()
}

func drawNavigationMap(center: NSPoint, globeAllowed: Bool) {
    if globeAllowed {
        drawGlobe(center: center, radius: 260)
    } else {
        let panel = NSBezierPath(roundedRect: NSRect(x: center.x - 395, y: center.y - 250,
                                                       width: 790, height: 500),
                                 xRadius: 28, yRadius: 28)
        color(0.035, 0.12, 0.19, 0.96).setFill()
        panel.fill()
        color(0.30, 0.69, 0.76, 0.75).setStroke()
        panel.lineWidth = 4
        panel.stroke()
        for offset in [-1, 0, 1] {
            drawLine(NSPoint(x: center.x - 340, y: center.y + CGFloat(offset) * 115),
                     NSPoint(x: center.x + 340, y: center.y + CGFloat(offset) * 115),
                     color: color(0.42, 0.76, 0.81, 0.20), width: 2)
        }
        let routes = [
            (NSPoint(x: center.x - 285, y: center.y - 115), NSPoint(x: center.x - 25, y: center.y + 125)),
            (NSPoint(x: center.x - 25, y: center.y + 125), NSPoint(x: center.x + 265, y: center.y - 72)),
            (NSPoint(x: center.x - 285, y: center.y - 115), NSPoint(x: center.x + 265, y: center.y - 72)),
        ]
        for (start, end) in routes {
            let path = NSBezierPath()
            path.lineWidth = 6
            path.setLineDash([10, 9], count: 2, phase: 0)
            path.move(to: start)
            path.curve(to: end,
                       controlPoint1: NSPoint(x: start.x + 145, y: start.y + 100),
                       controlPoint2: NSPoint(x: end.x - 145, y: end.y - 100))
            color(0.35, 0.86, 0.87, 0.88).setStroke()
            path.stroke()
        }
        for (index, point) in [routes[0].0, routes[0].1, routes[1].1].enumerated() {
            let pin = NSBezierPath(ovalIn: NSRect(x: point.x - 17, y: point.y - 17, width: 34, height: 34))
            color(index == 1 ? 1 : 0.37, index == 1 ? 0.77 : 0.89, index == 1 ? 0.40 : 0.82).setFill()
            pin.fill()
            color(0.035, 0.12, 0.19).setStroke()
            pin.lineWidth = 4
            pin.stroke()
        }
    }
    let pins = [NSPoint(x: center.x - 165, y: center.y + 75), NSPoint(x: center.x + 126, y: center.y + 105),
                NSPoint(x: center.x + 45, y: center.y - 155)]
    if globeAllowed {
        for (index, pin) in pins.enumerated() {
            let dot = NSBezierPath(ovalIn: NSRect(x: pin.x - 12, y: pin.y - 12, width: 24, height: 24))
            color(index == 1 ? 1 : 0.35, index == 1 ? 0.77 : 0.91, index == 1 ? 0.4 : 0.84).setFill()
            dot.fill()
        }
        for pin in pins {
            let arc = NSBezierPath()
            arc.lineWidth = 3
            arc.setLineDash([7, 10], count: 2, phase: 0)
            arc.move(to: NSPoint(x: center.x - 320, y: center.y + 245))
            arc.curve(to: pin, controlPoint1: NSPoint(x: center.x - 110, y: center.y + 310), controlPoint2: NSPoint(x: center.x + 60, y: center.y + 270))
            color(0.33, 0.90, 0.92, 0.72).setStroke()
            arc.stroke()
        }
        drawSatellite(at: NSPoint(x: center.x + 315, y: center.y + 300), scale: 0.52)
    }
}

func drawNetwork(center: NSPoint) {
    let points = [NSPoint(x: center.x, y: center.y + 205), NSPoint(x: center.x - 270, y: center.y + 30),
                  NSPoint(x: center.x + 270, y: center.y + 30), NSPoint(x: center.x - 165, y: center.y - 210),
                  NSPoint(x: center.x + 165, y: center.y - 210)]
    let edges = [(0, 1), (0, 2), (1, 3), (2, 4), (3, 4), (1, 2)]
    for (start, end) in edges {
        drawLine(points[start], points[end], color: color(0.40, 0.85, 0.91, 0.65), width: 5)
    }
    for (index, point) in points.enumerated() {
        let radius: CGFloat = index == 0 ? 82 : 66
        let node = NSBezierPath(ovalIn: NSRect(x: point.x - radius, y: point.y - radius,
                                               width: radius * 2, height: radius * 2))
        color(index == 0 ? 0.12 : 0.16, index == 0 ? 0.48 : 0.32,
              index == 0 ? 0.58 : 0.48, 0.96).setFill()
        node.fill()
        color(index == 0 ? 1 : 0.52, index == 0 ? 0.77 : 0.86,
              index == 0 ? 0.40 : 0.94, 0.92).setStroke()
        node.lineWidth = 4
        node.stroke()
        drawText(index == 0 ? "CORE" : "LINK", in: NSRect(x: point.x - radius, y: point.y - 15,
                                                              width: radius * 2, height: 30),
                 size: 18, color: .white, weight: .bold, alignment: .center)
    }
}

func drawHouse(center: NSPoint, scale: CGFloat = 1) {
    let body = NSRect(x: center.x - 178 * scale, y: center.y - 178 * scale,
                      width: 356 * scale, height: 250 * scale)
    color(0.10, 0.34, 0.54).setFill()
    NSBezierPath(roundedRect: body, xRadius: 14 * scale, yRadius: 14 * scale).fill()
    let roof = NSBezierPath()
    roof.move(to: NSPoint(x: center.x - 222 * scale, y: center.y + 58 * scale))
    roof.line(to: NSPoint(x: center.x, y: center.y + 250 * scale))
    roof.line(to: NSPoint(x: center.x + 222 * scale, y: center.y + 58 * scale))
    roof.close()
    color(0.34, 0.79, 0.80).setFill()
    roof.fill()
    let door = NSBezierPath(roundedRect: NSRect(x: center.x - 42 * scale, y: body.minY,
                                                  width: 84 * scale, height: 146 * scale),
                            xRadius: 10 * scale, yRadius: 10 * scale)
    color(0.035, 0.12, 0.24).setFill()
    door.fill()
    for windowX in [center.x - 126 * scale, center.x + 66 * scale] {
        let window = NSBezierPath(roundedRect: NSRect(x: windowX, y: center.y - 55 * scale,
                                                        width: 60 * scale, height: 64 * scale),
                                  xRadius: 7 * scale, yRadius: 7 * scale)
        color(0.96, 0.77, 0.42).setFill()
        window.fill()
        drawLine(NSPoint(x: windowX + 30 * scale, y: center.y - 55 * scale),
                 NSPoint(x: windowX + 30 * scale, y: center.y + 9 * scale),
                 color: color(0.10, 0.34, 0.54), width: 3 * scale)
    }
}

func drawCentralBank(center: NSPoint) {
    let baseY = center.y - 190
    let roof = NSBezierPath()
    roof.move(to: NSPoint(x: center.x - 355, y: center.y + 190))
    roof.line(to: NSPoint(x: center.x, y: center.y + 365))
    roof.line(to: NSPoint(x: center.x + 355, y: center.y + 190))
    roof.close()
    color(0.33, 0.75, 0.82).setFill()
    roof.fill()
    let pediment = NSBezierPath(rect: NSRect(x: center.x - 305, y: center.y + 155, width: 610, height: 38))
    color(0.14, 0.37, 0.60).setFill()
    pediment.fill()
    for offset in [-230, -78, 78, 230] {
        let column = NSBezierPath(roundedRect: NSRect(x: center.x + CGFloat(offset) - 28,
                                                        y: baseY + 38, width: 56, height: 310),
                                  xRadius: 20, yRadius: 20)
        color(0.80, 0.90, 0.96).setFill()
        column.fill()
    }
    let steps = NSBezierPath(rect: NSRect(x: center.x - 360, y: baseY + 8, width: 720, height: 30))
    color(0.13, 0.34, 0.55).setFill()
    steps.fill()
    let foundation = NSBezierPath(rect: NSRect(x: center.x - 405, y: baseY - 28, width: 810, height: 30))
    color(0.22, 0.53, 0.70).setFill()
    foundation.fill()
    let coin = NSBezierPath(ovalIn: NSRect(x: center.x + 320, y: center.y + 20, width: 150, height: 150))
    color(1, 0.77, 0.38).setFill()
    coin.fill()
    drawText("%", in: NSRect(x: center.x + 320, y: center.y + 49, width: 150, height: 92),
             size: 66, color: color(0.04, 0.13, 0.25), weight: .bold, alignment: .center)
}

func drawCommercialBank(center: NSPoint) {
    let building = NSBezierPath(roundedRect: NSRect(x: center.x - 275, y: center.y - 210,
                                                      width: 550, height: 410),
                                xRadius: 22, yRadius: 22)
    color(0.10, 0.30, 0.48).setFill()
    building.fill()
    let canopy = NSBezierPath(rect: NSRect(x: center.x - 315, y: center.y + 178, width: 630, height: 42))
    color(0.25, 0.78, 0.79).setFill()
    canopy.fill()
    for column in 0..<4 {
        let x = center.x - 205 + CGFloat(column) * 135
        let window = NSBezierPath(roundedRect: NSRect(x: x, y: center.y + 12, width: 85, height: 125),
                                  xRadius: 8, yRadius: 8)
        color(0.55, 0.78, 0.86).setFill()
        window.fill()
        drawLine(NSPoint(x: x + 42, y: center.y + 12), NSPoint(x: x + 42, y: center.y + 137),
                 color: color(0.10, 0.30, 0.48), width: 3)
    }
    let door = NSBezierPath(roundedRect: NSRect(x: center.x - 62, y: center.y - 210, width: 124, height: 200),
                            xRadius: 12, yRadius: 12)
    color(0.035, 0.12, 0.24).setFill()
    door.fill()
    let sign = NSBezierPath(roundedRect: NSRect(x: center.x - 125, y: center.y + 235, width: 250, height: 70),
                            xRadius: 18, yRadius: 18)
    color(1, 0.77, 0.38).setFill()
    sign.fill()
    drawText("BANK", in: NSRect(x: center.x - 118, y: center.y + 252, width: 236, height: 38),
             size: 26, color: color(0.04, 0.13, 0.25), weight: .bold, alignment: .center)
    for x in [center.x - 185, center.x + 185] {
        let head = NSBezierPath(ovalIn: NSRect(x: x - 22, y: center.y - 80, width: 44, height: 44))
        color(1, 0.77, 0.38).setFill()
        head.fill()
        let person = NSBezierPath(roundedRect: NSRect(x: x - 33, y: center.y - 170, width: 66, height: 76),
                                  xRadius: 24, yRadius: 24)
        color(0.66, 0.79, 0.94).setFill()
        person.fill()
    }
}

func drawMonetaryFlow(center: NSPoint) {
    let nodes: [(String, NSColor)] = [
        ("POLICY RATE", color(0.14, 0.42, 0.70)),
        ("BANK LOAN RATE", color(0.11, 0.59, 0.61)),
        ("HOME PAYMENT", color(0.61, 0.40, 0.71)),
    ]
    let positions = [center.x - 375, center.x, center.x + 375]
    for (index, node) in nodes.enumerated() {
        let rect = NSRect(x: positions[index] - 145, y: center.y - 115, width: 290, height: 230)
        let card = NSBezierPath(roundedRect: rect, xRadius: 26, yRadius: 26)
        node.1.setFill()
        card.fill()
        let icon = NSBezierPath(ovalIn: NSRect(x: positions[index] - 42, y: center.y + 18, width: 84, height: 84))
        color(0.025, 0.08, 0.16, 0.30).setFill()
        icon.fill()
        drawText(index == 0 ? "%" : (index == 1 ? "↗" : "⌂"),
                 in: NSRect(x: positions[index] - 50, y: center.y + 28, width: 100, height: 68),
                 size: 52, color: .white, weight: .bold, alignment: .center)
        drawText(node.0, in: NSRect(x: rect.minX + 12, y: rect.minY + 35, width: rect.width - 24, height: 42),
                 size: 21, color: .white, weight: .bold, alignment: .center, minimumSize: 18)
        if index < nodes.count - 1 {
            let start = NSPoint(x: rect.maxX + 16, y: center.y)
            let end = NSPoint(x: positions[index + 1] - 165, y: center.y)
            drawLine(start, end, color: color(1, 0.78, 0.41), width: 8)
            let arrow = NSBezierPath()
            arrow.move(to: NSPoint(x: end.x - 22, y: end.y + 18))
            arrow.line(to: end)
            arrow.line(to: NSPoint(x: end.x - 22, y: end.y - 18))
            arrow.lineWidth = 8
            color(1, 0.78, 0.41).setStroke()
            arrow.stroke()
        }
    }
}

func drawMortgageOptions(center: NSPoint) {
    let labels = [("FIXED RATE", color(0.12, 0.48, 0.72)), ("VARIABLE RATE", color(0.43, 0.38, 0.72))]
    for (index, item) in labels.enumerated() {
        let x = center.x + (index == 0 ? -245 : 245)
        let box = NSBezierPath(roundedRect: NSRect(x: x - 205, y: center.y - 185, width: 410, height: 370),
                               xRadius: 30, yRadius: 30)
        item.1.setFill()
        box.fill()
        drawHouse(center: NSPoint(x: x, y: center.y + 38), scale: 0.52)
        drawText(item.0, in: NSRect(x: x - 180, y: center.y - 154, width: 360, height: 42),
                 size: 23, color: .white, weight: .bold, alignment: .center)
        if index == 0 {
            drawClock(center: NSPoint(x: x + 135, y: center.y + 95), radius: 54,
                      handAngle: 0.55, accent: color(0.98, 0.78, 0.41))
        } else {
            drawClock(center: NSPoint(x: x + 5, y: center.y + 68), radius: 68,
                      handAngle: 0.72, accent: color(0.98, 0.78, 0.41))
        }
    }
}

func drawSceneCard(_ card: Card, size: NSSize, bounds: NSRect) {
    // Topic-specific local illustration remains the fallback when no suitable
    // stock footage is available. Editorial jobs use the approved red/charcoal palette.
    let editorial = card.style == "editorial"
    let accent = editorial ? color(0.91, 0.10, 0.09) : color(0.92, 0.68, 0.36)
    NSGradient(starting: color(0.025, 0.028, 0.034), ending: editorial ? color(0.09, 0.045, 0.045) : color(0.135, 0.104, 0.071))!.draw(in: bounds, angle: -18)
    (editorial ? color(0.91, 0.10, 0.09, 0.07) : color(0.94, 0.66, 0.31, 0.075)).setFill()
    NSBezierPath(ovalIn: NSRect(x: 1130, y: 120, width: 840, height: 840)).fill()
    for radius: CGFloat in [230, 310, 390] {
        let ring = NSBezierPath(ovalIn: NSRect(x: 1510 - radius, y: 520 - radius,
                                                width: radius * 2, height: radius * 2))
        ring.lineWidth = 2
        (editorial ? color(0.95, 0.20, 0.17, 0.055) : color(0.93, 0.73, 0.44, 0.055)).setStroke()
        ring.stroke()
    }
    for x in stride(from: CGFloat(80), through: size.width, by: 110) {
        drawLine(NSPoint(x: x, y: 80), NSPoint(x: x, y: size.height - 80), color: color(0.93, 0.82, 0.64, 0.028), width: 1)
    }
    let divider = NSBezierPath(roundedRect: NSRect(x: 98, y: 265, width: 12, height: 550), xRadius: 6, yRadius: 6)
    accent.setFill()
    divider.fill()
    let eyebrow = card.eyebrow ?? "MYSTERYMIND  •  ORIGINAL EXPLAINER"
    drawText(eyebrow.uppercased(), in: NSRect(x: 140, y: 858, width: 800, height: 42), size: 24,
             color: editorial ? color(1, 0.31, 0.27) : color(0.91, 0.72, 0.43), weight: .bold)
    drawText(card.title, in: NSRect(x: 140, y: 365, width: 820, height: 420), size: 80,
             color: color(0.98, 0.96, 0.91), weight: .bold, minimumSize: 56)
    drawLine(NSPoint(x: 140, y: 320), NSPoint(x: 510, y: 320), color: accent, width: 6)
    let lowerEyebrow = eyebrow.lowercased()
    let tagline = lowerEyebrow.contains("econom") || lowerEyebrow.contains("business")
        ? "THE ECONOMICS BEHIND THE STORY"
        : (lowerEyebrow.contains("science") ? "THE SCIENCE BEHIND THE STORY" : "THE STORY, EXPLAINED")
    drawText(tagline, in: NSRect(x: 140, y: 255, width: 780, height: 40), size: 22,
             color: color(0.77, 0.74, 0.68), weight: .semibold)
    let visual = ((card.visual_prompt ?? "") + " " + card.title).lowercased()
    let hero = NSPoint(x: 1485, y: 540)
    if card.visual_kind == "comparison", let values = card.metric_values, values.count >= 2 {
        drawEditorialMetricCard(center: hero, values: values, comparison: true)
    } else if card.visual_kind == "metric", let values = card.metric_values, !values.isEmpty {
        drawEditorialMetricCard(center: hero, values: values, comparison: false)
    } else if visual.contains("fixed") && visual.contains("adjustable") || visual.contains("fixed-rate") || visual.contains("fixed and adjustable") {
        drawMortgageOptions(center: hero)
    } else if visual.contains("mortgage") || visual.contains("household") || visual.contains("house price") || visual.contains("home loan") {
        drawHouse(center: NSPoint(x: hero.x - 65, y: hero.y - 10), scale: 1.12)
        let coin = NSBezierPath(ovalIn: NSRect(x: hero.x + 220, y: hero.y + 85, width: 150, height: 150))
        color(1, 0.77, 0.38).setFill()
        coin.fill()
        drawText("%", in: NSRect(x: hero.x + 220, y: hero.y + 114, width: 150, height: 92),
                 size: 66, color: color(0.04, 0.13, 0.25), weight: .bold, alignment: .center)
    } else if visual.contains("transmission") || visual.contains("flowchart") {
        drawMonetaryFlow(center: hero)
    } else if visual.contains("central bank") || visual.contains("policy rate announcement") {
        drawCentralBank(center: hero)
    } else if visual.contains("bank branch") || visual.contains("customers applying for loans") {
        drawCommercialBank(center: hero)
    } else if card.title.lowercased().contains("capital allocation") || card.title.lowercased().contains("portfolio") {
        drawPortfolioIllustration(center: hero)
    } else if visual.contains("atomic") || visual.contains("cesium") {
        drawAtom(center: hero)
    } else if visual.contains("graph") || visual.contains("drift") || visual.contains("uncertainty") {
        drawEditorialMotif(center: hero, seedText: "\(card.title) \(card.visual_prompt ?? "")")
    } else if visual.contains("flowchart") || visual.contains("correction") {
        drawCorrectionFlow(center: hero)
    } else if visual.contains("multiple satellites") || visual.contains("gps network") {
        drawNavigationMap(center: hero, globeAllowed: card.globe_allowed ?? false)
    } else if visual.contains("network") || visual.contains("future") {
        drawNetwork(center: hero)
    } else if visual.contains("map") || visual.contains("navigation") {
        drawNavigationMap(center: hero, globeAllowed: card.globe_allowed ?? false)
    } else if visual.contains("clock") || visual.contains("time dilation") || visual.contains("precision") {
        drawClockPair(center: hero)
    } else {
        drawEditorialMotif(center: hero, seedText: "\(card.title) \(card.visual_prompt ?? "")")
    }
}

func drawEditorialSceneOverlay(_ card: Card, size: NSSize, bounds: NSRect) {
    color(0, 0, 0, 0).setFill()
    bounds.fill()
    // Keep the lower strip open for timed captions while the title fades in.
    let panel = NSBezierPath(roundedRect: NSRect(x: 78, y: 238, width: 900, height: 720),
                             xRadius: 26, yRadius: 26)
    color(0.015, 0.018, 0.023, 0.78).setFill()
    panel.fill()
    let accent = NSBezierPath(roundedRect: NSRect(x: 124, y: 382, width: 12, height: 390),
                              xRadius: 6, yRadius: 6)
    color(0.91, 0.10, 0.09).setFill()
    accent.fill()
    let eyebrow = card.eyebrow ?? "MYSTERYMIND  •  ORIGINAL DOCUMENTARY"
    drawText(eyebrow.uppercased(), in: NSRect(x: 168, y: 824, width: 720, height: 44),
             size: 21, color: color(0.96, 0.38, 0.33), weight: .bold, minimumSize: 17)
    drawText(card.title, in: NSRect(x: 168, y: 418, width: 730, height: 370),
             size: 70, color: color(0.98, 0.97, 0.94), weight: .heavy, minimumSize: 46)
    drawLine(NSPoint(x: 168, y: 382), NSPoint(x: 610, y: 382), color: color(0.91, 0.10, 0.09), width: 7)
    if let kind = card.visual_kind, let values = card.metric_values, !values.isEmpty {
        drawEditorialMetricCard(center: NSPoint(x: 1500, y: 535), values: values, comparison: kind == "comparison")
    }
}

func drawPhotoThumbnail(_ card: Card, size: NSSize, bounds: NSRect) {
    NSGradient(starting: color(0.035, 0.034, 0.031), ending: color(0.15, 0.105, 0.065))!.draw(in: bounds, angle: -20)
    if let path = card.background_path, let image = NSImage(contentsOfFile: path),
       image.size.width > 0, image.size.height > 0 {
        // Fit the portrait source into the right side, preserving its full height
        // instead of cropping the subject to force a landscape aspect ratio.
        let scale = min(size.height / image.size.height, size.width * 0.72 / image.size.width)
        let drawWidth = image.size.width * scale
        let drawHeight = image.size.height * scale
        let target = NSRect(x: size.width - drawWidth + 24, y: (size.height - drawHeight) / 2,
                            width: drawWidth, height: drawHeight)
        image.draw(in: target, from: .zero, operation: .sourceOver, fraction: 1.0,
                   respectFlipped: false, hints: [.interpolation: NSImageInterpolation.high])
        color(0.04, 0.025, 0.01, 0.16).setFill()
        bounds.fill()
        // A dark left panel keeps the headline readable while leaving the face clear.
        color(0.025, 0.022, 0.018, 0.90).setFill()
        NSBezierPath(rect: NSRect(x: 0, y: 0, width: size.width * 0.56, height: size.height)).fill()
        color(0.025, 0.022, 0.018, 0.68).setFill()
        NSBezierPath(rect: NSRect(x: size.width * 0.56, y: 0, width: size.width * 0.10, height: size.height)).fill()
    }

    let margin: CGFloat = 72
    let label = (card.eyebrow ?? "MYSTERYMIND ORIGINAL DOCUMENTARY").uppercased()
    drawText(label, in: NSRect(x: margin, y: size.height - 168, width: size.width * 0.52, height: 40),
             size: 23, color: color(0.91, 0.72, 0.43), weight: .bold, minimumSize: 19)
    let title = wrapLines(card.title, width: size.width * 0.50, fontSize: 66, weight: .heavy)
    drawText(title, in: NSRect(x: margin, y: 210, width: size.width * 0.52, height: 265),
             size: 66, color: .white, weight: .heavy, minimumSize: 48)
    let accent = NSBezierPath(roundedRect: NSRect(x: margin, y: 176, width: 190, height: 7), xRadius: 4, yRadius: 4)
    color(0.91, 0.68, 0.36).setFill()
    accent.fill()
    if let subtitle = card.subtitle, !subtitle.isEmpty {
        drawText(subtitle, in: NSRect(x: margin, y: 98, width: size.width * 0.52, height: 62),
                 size: 27, color: color(0.88, 0.93, 0.98), weight: .semibold, minimumSize: 21)
    }
}

func draw(_ card: Card) throws {
    let size = NSSize(width: card.width, height: card.height)
    // NSImage.lockFocus() can inherit the Mac display's Retina backing scale,
    // silently exporting cards at 2x their requested dimensions. FFmpeg then
    // overlays those oversized cards and clips the right/bottom edges. Render
    // directly into an exact-size bitmap instead.
    guard let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil,
                                        pixelsWide: card.width,
                                        pixelsHigh: card.height,
                                        bitsPerSample: 8,
                                        samplesPerPixel: 4,
                                        hasAlpha: true,
                                        isPlanar: false,
                                        colorSpaceName: .deviceRGB,
                                        bytesPerRow: 0,
                                        bitsPerPixel: 0),
          let context = NSGraphicsContext(bitmapImageRep: bitmap) else {
        throw NSError(domain: "MysteryMind.CardRenderer", code: 1,
                      userInfo: [NSLocalizedDescriptionKey: "Could not create exact-size bitmap for \(card.path)"])
    }
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = context
    context.imageInterpolation = .high
    let bounds = NSRect(origin: .zero, size: size)
    if card.kind == "scene" {
        drawSceneCard(card, size: size, bounds: bounds)
    } else if card.kind == "editorial_scene_overlay" {
        drawEditorialSceneOverlay(card, size: size, bounds: bounds)
    } else if card.kind == "caption" {
        NSColor.clear.setFill()
        bounds.fill()
        let panel = NSBezierPath(roundedRect: NSRect(x: 36, y: 12, width: size.width - 72, height: size.height - 24),
                                 xRadius: 24, yRadius: 24)
        color(card.style == "editorial" ? 0.015 : 0.025,
              card.style == "editorial" ? 0.018 : 0.055,
              card.style == "editorial" ? 0.023 : 0.10, 0.90).setFill()
        panel.fill()
        if card.style == "editorial" {
            let marker = NSBezierPath(roundedRect: NSRect(x: 56, y: 34, width: 7, height: size.height - 68),
                                      xRadius: 3, yRadius: 3)
            color(0.91, 0.10, 0.09).setFill()
            marker.fill()
        }
        let captionRect = NSRect(x: 88, y: 30, width: size.width - 176, height: size.height - 60)
        let wrappedCaption = wrapLines(card.title, width: captionRect.width, fontSize: 36, weight: .semibold)
        drawText(wrappedCaption, in: captionRect,
                 size: 36, color: .white, weight: .semibold, alignment: .center, minimumSize: 30)
    } else if card.kind == "thumbnail", card.background_path != nil {
        drawPhotoThumbnail(card, size: size, bounds: bounds)
    } else {
        if card.kind == "scene_overlay" {
            NSColor.clear.setFill()
            bounds.fill()
            let panel = NSBezierPath(roundedRect: NSRect(x: 110, y: 600, width: size.width - 220, height: 350),
                                     xRadius: 30, yRadius: 30)
            color(0.025, 0.055, 0.10, 0.78).setFill()
            panel.fill()
        } else {
        if card.kind == "thumbnail" {
            NSGradient(starting: color(0.035, 0.034, 0.031), ending: color(0.15, 0.105, 0.065))!.draw(in: bounds, angle: -28)
            color(0.91, 0.64, 0.29, 0.09).setFill()
            NSBezierPath(ovalIn: NSRect(x: 860, y: 80, width: 560, height: 560)).fill()
            for radius: CGFloat in [170, 235, 300] {
                let ring = NSBezierPath(ovalIn: NSRect(x: 1000 - radius, y: 350 - radius,
                                                        width: radius * 2, height: radius * 2))
                ring.lineWidth = 2
                color(0.92, 0.73, 0.44, 0.055).setStroke()
                ring.stroke()
            }
            let titleKey = card.title.lowercased()
            if titleKey.contains("buffett") || titleKey.contains("invest") || titleKey.contains("wealth") || titleKey.contains("berkshire") {
                drawPortfolioThumbnail(center: NSPoint(x: 1090, y: 360))
            }
        } else {
            NSGradient(starting: color(0.045, 0.044, 0.041), ending: color(0.135, 0.104, 0.071))!.draw(in: bounds, angle: -35)
        }
        }

        let margin: CGFloat = card.kind == "thumbnail" ? 120 : (card.kind == "scene_overlay" ? 150 : 150)
        color(0.92, 0.68, 0.36).setFill()
        let accentY: CGFloat = card.kind == "scene_overlay" ? 640 : size.height * 0.19
        let accentHeight: CGFloat = card.kind == "scene_overlay" ? 270 : size.height * 0.62
        NSBezierPath(roundedRect: NSRect(x: margin, y: accentY, width: 12, height: accentHeight),
                     xRadius: 6, yRadius: 6).fill()
        let label = card.eyebrow ?? "MYSTERYMIND  •  ORIGINAL EXPLAINER"
        let labelY: CGFloat = card.kind == "scene_overlay" ? 845 : size.height * 0.72
        drawText(label.uppercased(), in: NSRect(x: margin + 42, y: labelY,
                                                width: size.width - margin * 2 - 50, height: 52),
                 size: card.kind == "thumbnail" ? 23 : (card.kind == "scene_overlay" ? 23 : 28), color: color(0.91, 0.72, 0.43),
                 weight: .bold, minimumSize: 20)
        let titleY: CGFloat = card.kind == "scene_overlay" ? 650 : size.height * 0.27
        let titleHeight: CGFloat = card.kind == "scene_overlay" ? 180 : size.height * 0.40
        let titleWidth = card.kind == "thumbnail" ? size.width * 0.61 : size.width - margin * 2 - 80
        drawText(card.title, in: NSRect(x: margin + 42, y: titleY,
                                        width: titleWidth, height: titleHeight),
                 size: card.kind == "thumbnail" ? 66 : (card.kind == "scene_overlay" ? 70 : 82), color: color(0.98, 0.96, 0.91), weight: .bold,
                 minimumSize: card.kind == "thumbnail" ? 46 : (card.kind == "scene_overlay" ? 48 : 54))
        if card.kind == "thumbnail", let subtitle = card.subtitle, !subtitle.isEmpty {
            drawText(subtitle, in: NSRect(x: margin + 42, y: 110, width: size.width * 0.61, height: 68),
                     size: 26, color: color(0.78, 0.75, 0.68), weight: .semibold, minimumSize: 20)
        }
    }
    NSGraphicsContext.restoreGraphicsState()

    guard let png = bitmap.representation(using: .png, properties: [:]) else {
        throw NSError(domain: "MysteryMind.CardRenderer", code: 1,
                      userInfo: [NSLocalizedDescriptionKey: "Could not encode PNG for \(card.path)"])
    }
    try FileManager.default.createDirectory(at: URL(fileURLWithPath: card.path).deletingLastPathComponent(),
                                            withIntermediateDirectories: true)
    try png.write(to: URL(fileURLWithPath: card.path), options: .atomic)
}

let input = CommandLine.arguments.dropFirst().first ?? ""
do {
    let data = try Data(contentsOf: URL(fileURLWithPath: input))
    let cards = try JSONDecoder().decode([Card].self, from: data)
    for card in cards { try draw(card) }
} catch {
    fputs("native card rendering failed: \(error)\n", stderr)
    exit(1)
}
