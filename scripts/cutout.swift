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
    let buf = try obs.generateMaskedImage(ofInstances: obs.allInstances, from: handler, croppedToInstancesExtent: false)
    let out = CIImage(cvPixelBuffer: buf)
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
    print("ok \(Int(out.extent.width))x\(Int(out.extent.height)) instances=\(obs.allInstances.count) coverage=\(Double(opaque) / Double(n * n))")
} catch { fputs("error: \(error)\n", stderr); exit(1) }
