import AppKit
import Foundation
let folder = CommandLine.arguments[1]
try FileManager.default.createDirectory(atPath: folder, withIntermediateDirectories: true)
for size in [16, 32, 128, 256, 512] {
    for scale in [1, 2] {
        let pixels = size * scale
        let img = NSImage(size: NSSize(width: pixels, height: pixels))
        img.lockFocus()
        let n = CGFloat(pixels)
        NSColor(calibratedRed: 0.19, green: 0.29, blue: 0.55, alpha: 1).setFill()
        NSBezierPath(roundedRect: NSRect(x: n*0.06, y: n*0.06, width: n*0.88, height: n*0.88), xRadius: n*0.20, yRadius: n*0.20).fill()
        NSColor.white.setFill()
        NSBezierPath(roundedRect: NSRect(x: n*0.23, y: n*0.32, width: n*0.56, height: n*0.40), xRadius: n*0.07, yRadius: n*0.07).fill()
        let tail = NSBezierPath(); tail.move(to: NSPoint(x: n*0.33, y: n*0.36)); tail.line(to: NSPoint(x: n*0.31, y: n*0.23)); tail.line(to: NSPoint(x: n*0.49, y: n*0.36)); tail.close(); tail.fill()
        NSColor(calibratedRed: 0.19, green: 0.29, blue: 0.55, alpha: 1).setFill()
        for x in [0.37, 0.50, 0.63] { NSBezierPath(ovalIn: NSRect(x: n*x-n*0.028, y: n*0.49, width: n*0.056, height: n*0.056)).fill() }
        img.unlockFocus()
        let rep = NSBitmapImageRep(data: img.tiffRepresentation!)!
        let suffix = scale == 2 ? "@2x" : ""
        try rep.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: "\(folder)/icon_\(size)x\(size)\(suffix).png"))
    }
}
