// Subject cutout with Apple's Vision (macOS 14+): writes a PNG with alpha. Mechanical background removal only.
import Foundation
import Vision
import CoreImage
import AppKit

let args = CommandLine.arguments
guard args.count >= 3 else { fputs("usage: cutout <in> <out.png>\n", stderr); exit(2) }
let inURL = URL(fileURLWithPath: args[1]), outURL = URL(fileURLWithPath: args[2])
guard let ci = CIImage(contentsOf: inURL, options: [.applyOrientationProperty: true]) else { fputs("cannot read\n", stderr); exit(1) }
let handler = VNImageRequestHandler(ciImage: ci, options: [:])
let req = VNGenerateForegroundInstanceMaskRequest()
do {
    try handler.perform([req])
    guard let obs = req.results?.first else { fputs("no subject\n", stderr); exit(3) }
    // "primary": of several people only the one with the most pixels (the one nearest the camera) is cut out; the others stay out of
    // the picture, so a meeting photo can stand a single person on a dark field
    var instances = obs.allInstances
    if args.count >= 4 && args[3] == "primary" && instances.count > 1 {
        let mask = obs.instanceMask
        CVPixelBufferLockBaseAddress(mask, .readOnly)
        let w = CVPixelBufferGetWidth(mask), h = CVPixelBufferGetHeight(mask), rb = CVPixelBufferGetBytesPerRow(mask)
        var counts = [Int: Int]()
        if let base = CVPixelBufferGetBaseAddress(mask) {
            let p = base.assumingMemoryBound(to: UInt8.self)
            for y in 0..<h { for x in 0..<w { let label = Int(p[y * rb + x]); if label != 0 { counts[label, default: 0] += 1 } } }
        }
        CVPixelBufferUnlockBaseAddress(mask, .readOnly)
        if let best = counts.max(by: { $0.value < $1.value })?.key { instances = IndexSet(integer: best) }
    }
    let buf = try obs.generateMaskedImage(ofInstances: instances, from: handler, croppedToInstancesExtent: false)
    // the matte's edge is cleaned for every cut-out: the background's colour (a flag's red along a shoulder) sits in the outermost
    // pixels. The frame is eroded by 2.5 px (alpha and colour, so the contaminated rim goes) and softened by a 0.8 px blur
    let raw = CIImage(cvPixelBuffer: buf)
    let out = raw.applyingFilter("CIMorphologyMinimum", parameters: ["inputRadius": 2.5]).applyingGaussianBlur(sigma: 0.8).cropped(to: raw.extent)
    let ctx = CIContext()
    let cs = CGColorSpace(name: CGColorSpace.sRGB)!
    try ctx.writePNGRepresentation(of: out, to: outURL, format: .RGBA8, colorSpace: cs)
    // the share of the frame the subject covers, read here so a runner without ffmpeg needs nothing else (cutout.make checks it)
    let n = 64
    var px = [UInt8](repeating: 0, count: n * n * 4)
    let small = out.transformed(by: CGAffineTransform(scaleX: CGFloat(n) / out.extent.width, y: CGFloat(n) / out.extent.height))
    ctx.render(small, toBitmap: &px, rowBytes: n * 4, bounds: CGRect(x: 0, y: 0, width: n, height: n), format: .RGBA8, colorSpace: cs)
    var opaque = 0
    for i in stride(from: 3, to: px.count, by: 4) where px[i] > 127 { opaque += 1 }
    print("ok \(Int(out.extent.width))x\(Int(out.extent.height)) instances=\(obs.allInstances.count) kept=\(instances.count) coverage=\(Double(opaque) / Double(n * n))")
} catch { fputs("error: \(error)\n", stderr); exit(1) }
