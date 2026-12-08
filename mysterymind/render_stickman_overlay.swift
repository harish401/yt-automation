import AppKit
import Foundation

let width = 360
let height = 620
let frameCount = 90
let actions: Set<String> = ["hook", "explanation", "mechanism", "evidence", "mystery", "conclusion"]
let props: Set<String> = ["finance", "technology", "geography", "science", "health", "general"]

guard CommandLine.arguments.count >= 4 else {
    fputs("Usage: render_stickman_overlay.swift OUTPUT_DIR ACTION PROP [VARIANT]\n", stderr)
    exit(2)
}

let output = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
let action = CommandLine.arguments[2]
let prop = CommandLine.arguments[3]
let variant = CommandLine.arguments.count > 4 ? (Int(CommandLine.arguments[4]) ?? 0) : 0
guard actions.contains(action), props.contains(prop) else {
    fputs("Unknown stickman action or prop family\n", stderr)
    exit(2)
}
try FileManager.default.createDirectory(at: output, withIntermediateDirectories: true)

let ink = NSColor(calibratedRed: 0.08, green: 0.10, blue: 0.11, alpha: 1)
let skin = NSColor(calibratedRed: 1.0, green: 0.82, blue: 0.63, alpha: 1)
let accent = NSColor(calibratedRed: 0.92, green: 0.67, blue: 0.30, alpha: 1)
let teal = NSColor(calibratedRed: 0.20, green: 0.61, blue: 0.64, alpha: 1)

func smooth(_ value: CGFloat) -> CGFloat {
    let t = min(1, max(0, value))
    return t * t * (3 - 2 * t)
}

func line(_ points: [NSPoint], color stroke: NSColor = ink, width lineWidth: CGFloat = 11) {
    guard points.count > 1 else { return }
    let path = NSBezierPath()
    path.lineWidth = lineWidth
    path.lineCapStyle = .round
    path.lineJoinStyle = .round
    path.move(to: points[0])
    for point in points.dropFirst() { path.line(to: point) }
    stroke.setStroke()
    path.stroke()
}

func circle(_ x: CGFloat, _ y: CGFloat, _ radius: CGFloat, fill: NSColor,
            stroke: NSColor? = nil, width lineWidth: CGFloat = 6) {
    let shape = NSBezierPath(ovalIn: NSRect(x: x - radius, y: y - radius,
                                            width: radius * 2, height: radius * 2))
    fill.setFill()
    shape.fill()
    if let stroke {
        shape.lineWidth = lineWidth
        stroke.setStroke()
        shape.stroke()
    }
}

func drawText(_ value: String, center: NSPoint, size: CGFloat, color textColor: NSColor) {
    let font = NSFont.systemFont(ofSize: size, weight: .heavy)
    let attributes: [NSAttributedString.Key: Any] = [.font: font, .foregroundColor: textColor]
    let measured = (value as NSString).size(withAttributes: attributes)
    (value as NSString).draw(at: NSPoint(x: center.x - measured.width / 2,
                                         y: center.y - measured.height / 2),
                             withAttributes: attributes)
}

func arrow(_ from: NSPoint, _ to: NSPoint, color: NSColor = accent) {
    line([from, to], color: color, width: 7)
    let angle = atan2(to.y - from.y, to.x - from.x)
    let wing: CGFloat = 16
    line([to, NSPoint(x: to.x - wing * cos(angle - .pi / 5), y: to.y - wing * sin(angle - .pi / 5))],
         color: color, width: 7)
    line([to, NSPoint(x: to.x - wing * cos(angle + .pi / 5), y: to.y - wing * sin(angle + .pi / 5))],
         color: color, width: 7)
}

func drawTopicProp(_ action: String, _ prop: String, at center: NSPoint) {
    let badge = NSBezierPath(roundedRect: NSRect(x: center.x - 82, y: center.y - 80,
                                                  width: 164, height: 160),
                             xRadius: 24, yRadius: 24)
    NSColor(calibratedWhite: 1, alpha: 0.94).setFill()
    badge.fill()
    NSColor(calibratedRed: 0.10, green: 0.18, blue: 0.21, alpha: 0.18).setStroke()
    badge.lineWidth = 4
    badge.stroke()

    if action == "hook" {
        drawText("?", center: center, size: 98, color: accent)
        for angle in [CGFloat(-0.9), CGFloat(-0.3), CGFloat(0.35), CGFloat(0.95)] {
            let start = NSPoint(x: center.x + cos(angle) * 62, y: center.y + sin(angle) * 62)
            let end = NSPoint(x: center.x + cos(angle) * 77, y: center.y + sin(angle) * 77)
            line([start, end], color: accent, width: 6)
        }
        return
    }
    if action == "mystery" {
        circle(center.x - 12, center.y + 14, 35, fill: .clear, stroke: teal, width: 8)
        line([NSPoint(x: center.x + 12, y: center.y - 12), NSPoint(x: center.x + 49, y: center.y - 50)], color: teal, width: 10)
        drawText("?", center: NSPoint(x: center.x - 12, y: center.y + 12), size: 42, color: accent)
        return
    }
    if action == "conclusion" {
        let rows: [CGFloat] = [38, 0, -38]
        for (index, y) in rows.enumerated() {
            circle(center.x - 45, center.y + y, 12, fill: teal)
            line([NSPoint(x: center.x - 52, y: center.y + y), NSPoint(x: center.x - 46, y: center.y + y - 7),
                  NSPoint(x: center.x - 35, y: center.y + y + 8)], color: .white, width: 5)
            line([NSPoint(x: center.x - 20, y: center.y + y), NSPoint(x: center.x + 49, y: center.y + y)],
                 color: index == 0 ? accent : ink.withAlphaComponent(0.45), width: 6)
        }
        return
    }

    switch action {
    case "explanation":
        let board = NSBezierPath(roundedRect: NSRect(x: center.x - 56, y: center.y - 46,
                                                       width: 112, height: 92),
                                 xRadius: 10, yRadius: 10)
        NSColor(calibratedRed: 0.12, green: 0.22, blue: 0.24, alpha: 1).setFill()
        board.fill()
        for offset: CGFloat in [-18, 0, 18] {
            line([NSPoint(x: center.x - 36, y: center.y + offset), NSPoint(x: center.x + 35, y: center.y + offset)],
                 color: offset == -18 ? accent : .white, width: 5)
        }
    case "mechanism":
        let points = [NSPoint(x: center.x - 53, y: center.y), NSPoint(x: center.x, y: center.y + 35),
                      NSPoint(x: center.x + 52, y: center.y - 3)]
        arrow(points[0], points[1], color: teal)
        arrow(points[1], points[2], color: accent)
        for (index, point) in points.enumerated() {
            circle(point.x, point.y, 13, fill: index == 1 ? accent : teal)
        }
    case "evidence":
        line([NSPoint(x: center.x - 57, y: center.y - 46), NSPoint(x: center.x + 58, y: center.y - 46)], color: ink, width: 4)
        for (index, barHeight) in [CGFloat(44), 70, 94].enumerated() {
            let x = center.x - 38 + CGFloat(index) * 38
            let bar = NSBezierPath(roundedRect: NSRect(x: x, y: center.y - 42,
                                                        width: 24, height: barHeight),
                                   xRadius: 5, yRadius: 5)
            (index == 2 ? accent : teal).setFill()
            bar.fill()
        }
        if prop == "finance" {
            circle(center.x + 50, center.y + 44, 18, fill: accent)
            drawText("$", center: NSPoint(x: center.x + 50, y: center.y + 44), size: 20, color: ink)
        }
    default:
        if prop == "technology" {
            let chip = NSBezierPath(roundedRect: NSRect(x: center.x - 36, y: center.y - 36,
                                                         width: 72, height: 72),
                                    xRadius: 10, yRadius: 10)
            teal.setFill()
            chip.fill()
            for offset: CGFloat in [-22, 0, 22] {
                line([NSPoint(x: center.x + offset, y: center.y - 51), NSPoint(x: center.x + offset, y: center.y - 36)], color: ink, width: 4)
                line([NSPoint(x: center.x + offset, y: center.y + 36), NSPoint(x: center.x + offset, y: center.y + 51)], color: ink, width: 4)
                line([NSPoint(x: center.x - 51, y: center.y + offset), NSPoint(x: center.x - 36, y: center.y + offset)], color: ink, width: 4)
                line([NSPoint(x: center.x + 36, y: center.y + offset), NSPoint(x: center.x + 51, y: center.y + offset)], color: ink, width: 4)
            }
            drawText("AI", center: center, size: 27, color: .white)
        } else if prop == "science" {
            circle(center.x, center.y, 12, fill: accent)
            for angle in [CGFloat(-28), CGFloat(32), CGFloat(90)] {
                let transform = NSAffineTransform()
                transform.translateX(by: center.x, yBy: center.y)
                transform.rotate(byDegrees: angle)
                let ring = NSBezierPath(ovalIn: NSRect(x: -54, y: -19, width: 108, height: 38))
                ring.transform(using: transform as AffineTransform)
                ring.lineWidth = 4
                teal.setStroke()
                ring.stroke()
            }
        } else if prop == "health" {
            line([NSPoint(x: center.x - 58, y: center.y), NSPoint(x: center.x - 28, y: center.y),
                  NSPoint(x: center.x - 12, y: center.y + 35), NSPoint(x: center.x + 6, y: center.y - 35),
                  NSPoint(x: center.x + 24, y: center.y + 14), NSPoint(x: center.x + 58, y: center.y + 14)],
                 color: teal, width: 8)
        } else if prop == "finance" {
            circle(center.x, center.y + 2, 39, fill: accent, stroke: ink, width: 5)
            drawText("$", center: NSPoint(x: center.x, y: center.y + 1), size: 45, color: ink)
        } else {
            arrow(NSPoint(x: center.x - 47, y: center.y - 26), NSPoint(x: center.x + 48, y: center.y + 26), color: teal)
            circle(center.x - 48, center.y - 27, 12, fill: accent)
            circle(center.x + 48, center.y + 27, 12, fill: accent)
        }
    }
}

func render(_ frame: Int, to url: URL) throws {
    guard let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: width, pixelsHigh: height,
        bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
        colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0),
        let context = NSGraphicsContext(bitmapImageRep: bitmap) else {
        throw NSError(domain: "StickmanOverlay", code: 1, userInfo: [NSLocalizedDescriptionKey: "Could not create character frame"])
    }
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = context
    context.imageInterpolation = .high
    NSColor.clear.setFill()
    NSRect(x: 0, y: 0, width: width, height: height).fill()

    let t = CGFloat(frame) / CGFloat(frameCount - 1)
    let move = smooth(t / 0.62)
    let startX: CGFloat
    let targetX: CGFloat
    switch action {
    case "hook": (startX, targetX) = (370, 220)
    case "explanation": (startX, targetX) = (292, variant == 0 ? 170 : 190)
    case "mechanism": (startX, targetX) = (205, 168)
    case "evidence": (startX, targetX) = (160, 152)
    case "mystery": (startX, targetX) = (178, 180)
    default: (startX, targetX) = (188, 214)
    }
    let cx = startX + (targetX - startX) * move
    let headY: CGFloat = 520 + (action == "hook" ? (1 - move) * 6 : 0)
    let shoulderY = headY - 104
    let hipY = headY - 270
    let step = (action == "hook" || action == "explanation") ? sin(move * .pi) * 20 : 0

    let propAlpha = smooth(t / 0.16)
    NSGraphicsContext.current?.saveGraphicsState()
    NSGraphicsContext.current?.cgContext.setAlpha(propAlpha)
    drawTopicProp(action, prop, at: NSPoint(x: min(285, cx + 110), y: 405))
    NSGraphicsContext.current?.restoreGraphicsState()
    circle(cx, headY, 42, fill: skin, stroke: ink, width: 6)
    let surprised = action == "hook"
    circle(cx - 13, headY + 3, surprised ? 5 : 4, fill: ink)
    circle(cx + 13, headY + 3, surprised ? 5 : 4, fill: ink)
    if action == "mystery" {
        line([NSPoint(x: cx - 23, y: headY + 17), NSPoint(x: cx - 10, y: headY + 24)], width: 5)
        line([NSPoint(x: cx + 7, y: headY + 24), NSPoint(x: cx + 23, y: headY + 17)], width: 5)
        line([NSPoint(x: cx - 8, y: headY - 18), NSPoint(x: cx + 8, y: headY - 18)], width: 5)
    } else if surprised {
        circle(cx, headY - 20, 7, fill: ink)
        line([NSPoint(x: cx - 25, y: headY + 17), NSPoint(x: cx - 14, y: headY + 28)], width: 4)
        line([NSPoint(x: cx + 14, y: headY + 28), NSPoint(x: cx + 25, y: headY + 17)], width: 4)
    } else {
        line([NSPoint(x: cx - 11, y: headY - 16), NSPoint(x: cx, y: headY - 21), NSPoint(x: cx + 11, y: headY - 16)], width: 5)
    }

    line([NSPoint(x: cx, y: headY - 42), NSPoint(x: cx, y: hipY)], width: 13)

    let neutralLeftElbow = NSPoint(x: cx - 48, y: shoulderY - 30)
    let neutralLeftHand = NSPoint(x: cx - 82, y: shoulderY - 77)
    let neutralRightElbow = NSPoint(x: cx + 48, y: shoulderY - 30)
    let neutralRightHand = NSPoint(x: cx + 82, y: shoulderY - 77)
    let leftElbow: NSPoint
    let leftHand: NSPoint
    let rightElbow: NSPoint
    let rightHand: NSPoint
    switch action {
    case "hook":
        leftElbow = NSPoint(x: cx - 42, y: shoulderY - 25)
        leftHand = NSPoint(x: cx + 12, y: headY - 42)
        rightElbow = NSPoint(x: cx + 55, y: shoulderY + 42)
        rightHand = NSPoint(x: cx + 118, y: shoulderY + 86)
    case "explanation":
        leftElbow = NSPoint(x: cx - 46, y: shoulderY - 25)
        leftHand = NSPoint(x: cx - 30, y: shoulderY - 82)
        rightElbow = NSPoint(x: cx + 63, y: shoulderY + 40)
        rightHand = NSPoint(x: cx + 105, y: shoulderY + 88)
    case "mechanism":
        leftElbow = NSPoint(x: cx - 58, y: shoulderY + 12)
        leftHand = NSPoint(x: cx - 72, y: shoulderY + 58)
        rightElbow = NSPoint(x: cx + 65, y: shoulderY + 26)
        rightHand = NSPoint(x: cx + 112, y: shoulderY + 68)
    case "evidence":
        leftElbow = NSPoint(x: cx - 54, y: shoulderY - 12)
        leftHand = NSPoint(x: cx - 95, y: shoulderY - 55)
        rightElbow = NSPoint(x: cx + 58, y: shoulderY + 40)
        rightHand = NSPoint(x: cx + 111, y: shoulderY + 94)
    case "mystery":
        leftElbow = NSPoint(x: cx - 51, y: shoulderY - 22)
        leftHand = NSPoint(x: cx - 12, y: headY - 44)
        rightElbow = NSPoint(x: cx + 55, y: shoulderY + 9)
        rightHand = NSPoint(x: cx + 107, y: shoulderY + 22)
    default:
        leftElbow = NSPoint(x: cx - 58, y: shoulderY + 12)
        leftHand = NSPoint(x: cx - 115, y: shoulderY + 18)
        rightElbow = NSPoint(x: cx + 54, y: shoulderY + 47)
        rightHand = NSPoint(x: cx + 85, y: shoulderY + 112)
    }
    func blend(_ from: NSPoint, _ to: NSPoint) -> NSPoint {
        NSPoint(x: from.x + (to.x - from.x) * move, y: from.y + (to.y - from.y) * move)
    }
    let le = blend(neutralLeftElbow, leftElbow)
    let lh = blend(neutralLeftHand, leftHand)
    let re = blend(neutralRightElbow, rightElbow)
    let rh = blend(neutralRightHand, rightHand)
    line([NSPoint(x: cx - 5, y: shoulderY), le, lh])
    line([NSPoint(x: cx + 5, y: shoulderY), re, rh])
    circle(lh.x, lh.y, 8, fill: skin, stroke: ink, width: 4)
    circle(rh.x, rh.y, 8, fill: skin, stroke: ink, width: 4)
    if action == "mystery" {
        circle(cx + 123, shoulderY + 22, 27, fill: .clear, stroke: teal, width: 7)
        line([NSPoint(x: cx + 141, y: shoulderY + 2), NSPoint(x: cx + 162, y: shoulderY - 20)], color: teal, width: 9)
    }
    if action == "conclusion" {
        circle(cx + 88, shoulderY + 124, 9, fill: accent)
    }

    let kneeL = NSPoint(x: cx - 37 - step, y: hipY - 102)
    let kneeR = NSPoint(x: cx + 37 + step, y: hipY - 102)
    let footL = NSPoint(x: kneeL.x - 20, y: 45 + (action == "hook" ? step * 0.65 : 0))
    let footR = NSPoint(x: kneeR.x + 20, y: 45 + (action == "hook" ? (20 - step) * 0.3 : 0))
    line([NSPoint(x: cx - 5, y: hipY), kneeL, footL])
    line([NSPoint(x: cx + 5, y: hipY), kneeR, footR])
    line([NSPoint(x: footL.x - 17, y: footL.y), NSPoint(x: footL.x + 18, y: footL.y)], width: 12)
    line([NSPoint(x: footR.x - 17, y: footR.y), NSPoint(x: footR.x + 18, y: footR.y)], width: 12)

    NSGraphicsContext.restoreGraphicsState()
    guard let png = bitmap.representation(using: .png, properties: [:]) else {
        throw NSError(domain: "StickmanOverlay", code: 2, userInfo: [NSLocalizedDescriptionKey: "Could not encode character frame"])
    }
    try png.write(to: url, options: .atomic)
}

for index in 0..<frameCount {
    let name = String(format: "frame_%03d.png", index)
    try render(index, to: output.appendingPathComponent(name))
}
print("Rendered \(frameCount)-frame \(action) action with \(prop) props")
