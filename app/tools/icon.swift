import AppKit
import Foundation

// 데일리 갤러리 아이콘: 초록 배경 + 막대 차트 + 상승선
let folder = CommandLine.arguments[1]
try FileManager.default.createDirectory(atPath: folder, withIntermediateDirectories: true)
let green = NSColor(calibratedRed: 0.12, green: 0.37, blue: 0.29, alpha: 1)
for size in [16, 32, 128, 256, 512] {
    for scale in [1, 2] {
        let pixels = size * scale
        let img = NSImage(size: NSSize(width: pixels, height: pixels))
        img.lockFocus()
        let n = CGFloat(pixels)
        green.setFill()
        NSBezierPath(roundedRect: NSRect(x: n*0.06, y: n*0.06, width: n*0.88, height: n*0.88), xRadius: n*0.20, yRadius: n*0.20).fill()
        NSColor.white.withAlphaComponent(0.92).setFill()
        let bars: [(CGFloat, CGFloat)] = [(0.24, 0.20), (0.39, 0.30), (0.54, 0.24), (0.69, 0.40)]
        for (x, h) in bars {
            NSBezierPath(roundedRect: NSRect(x: n*x, y: n*0.22, width: n*0.10, height: n*h), xRadius: n*0.02, yRadius: n*0.02).fill()
        }
        let line = NSBezierPath()
        line.lineWidth = max(1, n*0.035)
        line.lineCapStyle = .round
        line.lineJoinStyle = .round
        line.move(to: NSPoint(x: n*0.24, y: n*0.58))
        line.line(to: NSPoint(x: n*0.42, y: n*0.68))
        line.line(to: NSPoint(x: n*0.57, y: n*0.62))
        line.line(to: NSPoint(x: n*0.76, y: n*0.80))
        NSColor(calibratedRed: 0.98, green: 0.80, blue: 0.35, alpha: 1).setStroke()
        line.stroke()
        img.unlockFocus()
        let rep = NSBitmapImageRep(data: img.tiffRepresentation!)!
        let suffix = scale == 2 ? "@2x" : ""
        try rep.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: "\(folder)/icon_\(size)x\(size)\(suffix).png"))
    }
}
