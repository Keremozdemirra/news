// Subject cutout with Apple's Vision (macOS 14+): writes a PNG with alpha. Mechanical background removal only.
import Foundation
import Vision
import CoreImage
import AppKit


// `stage`: the subject will stand on a different background (a dark field), so the rim is decontaminated. Without it the matte is kept
// as Vision made it: on its own photo, in the same place, its soft edge blends into the same background and cannot be seen.
// Always: small isolated islands of alpha (a speck the matte left beside the subject) are dropped.
// Erosion leaves a rim that is still tinted by the background (a flag's red along a shoulder). Every pixel near the edge whose
// colour leans away from the nearest interior colour (a different hue, or more red) takes that interior colour instead; its alpha stays.
func writeMatte(_ img: CIImage, source: CIImage, ctx: CIContext, cs: CGColorSpace, to url: URL, stage: Bool) throws {
    let w = Int(img.extent.width), h = Int(img.extent.height), n = w * h
    var px = [UInt8](repeating: 0, count: n * 4)
    ctx.render(img, toBitmap: &px, rowBytes: w * 4, bounds: img.extent, format: .RGBA8, colorSpace: cs)
    // straight (non-premultiplied) colour
    for i in 0..<n where px[i * 4 + 3] > 0 && px[i * 4 + 3] < 255 {
        let a = Float(px[i * 4 + 3]) / 255
        for c in 0..<3 { px[i * 4 + c] = UInt8(min(255, Float(px[i * 4 + c]) / a + 0.5)) }
    }
    // stage: a patch of the photo's own background caught in the matte beside the silhouette edge (between a collar and a neck) would
    // show on the dark field. The background colour is read from the photo's border where the matte is empty; matte pixels within
    // 12 px of the edge that match it (CIE76 dE < 8) become transparent.
    if stage && Int(source.extent.width) == w && Int(source.extent.height) == h {
        var src = [UInt8](repeating: 0, count: n * 4)
        ctx.render(source, toBitmap: &src, rowBytes: w * 4, bounds: source.extent, format: .RGBA8, colorSpace: cs)
        func lab(_ r: Float, _ g: Float, _ b: Float) -> (Float, Float, Float) {
            func lin(_ c: Float) -> Float { let v = c / 255; return v <= 0.04045 ? v / 12.92 : pow((v + 0.055) / 1.055, 2.4) }
            let lr = lin(r), lg = lin(g), lb = lin(b)
            let x = (0.4124 * lr + 0.3576 * lg + 0.1805 * lb) / 0.95047, y = 0.2126 * lr + 0.7152 * lg + 0.0722 * lb, z = (0.0193 * lr + 0.1192 * lg + 0.9505 * lb) / 1.08883
            func f(_ t: Float) -> Float { t > 0.008856 ? pow(t, 1.0 / 3) : 7.787 * t + 16.0 / 116 }
            return (116 * f(y) - 16, 500 * (f(x) - f(y)), 200 * (f(y) - f(z)))
        }
        var sr: Float = 0, sg: Float = 0, sb: Float = 0, cnt: Float = 0
        let bw = 10
        for y in 0..<h { for x in 0..<w where x < bw || x >= w - bw || y < bw || y >= h - bw {
            let i = y * w + x
            if px[i * 4 + 3] < 10 { sr += Float(src[i * 4]); sg += Float(src[i * 4 + 1]); sb += Float(src[i * 4 + 2]); cnt += 1 }
        } }
        if cnt > Float(n) * 0.0005 {
            let bg = lab(sr / cnt, sg / cnt, sb / cnt)
            var d0 = [Int16](repeating: Int16.max, count: n)
            var qq = [Int32](); qq.reserveCapacity(n)
            for i in 0..<n where px[i * 4 + 3] < 128 { d0[i] = 0; qq.append(Int32(i)) }
            var hd = 0
            while hd < qq.count {
                let i = Int(qq[hd]); hd += 1
                if d0[i] >= 12 { continue }
                let x = i % w, y = i / w
                for j in [x > 0 ? i - 1 : -1, x < w - 1 ? i + 1 : -1, y > 0 ? i - w : -1, y < h - 1 ? i + w : -1] where j >= 0 && d0[j] == Int16.max { d0[j] = d0[i] + 1; qq.append(Int32(j)) }
            }
            for i in 0..<n where d0[i] <= 12 && d0[i] > 0 && px[i * 4 + 3] > 0 {
                let l = lab(Float(px[i * 4]), Float(px[i * 4 + 1]), Float(px[i * 4 + 2]))
                let de = ((l.0 - bg.0) * (l.0 - bg.0) + (l.1 - bg.1) * (l.1 - bg.1) + (l.2 - bg.2) * (l.2 - bg.2)).squareRoot()
                if de < 8 { px[i * 4 + 3] = 0 }
            }
        }
    }
    // islands: 4-connected regions of alpha > 0 that are under 0.4% of the largest one are not the subject
    var comp = [Int32](repeating: -1, count: n)
    var sizes = [Int](), members = [[Int32]]()
    for i0 in 0..<n where comp[i0] < 0 && px[i0 * 4 + 3] > 0 {
        let id = Int32(sizes.count); var stack = [Int32(i0)]; comp[i0] = id; var mem = [Int32]()
        while let t = stack.popLast() {
            mem.append(t)
            let x = Int(t) % w, y = Int(t) / w
            if x > 0 && comp[Int(t) - 1] < 0 && px[(Int(t) - 1) * 4 + 3] > 0 { comp[Int(t) - 1] = id; stack.append(t - 1) }
            if x < w - 1 && comp[Int(t) + 1] < 0 && px[(Int(t) + 1) * 4 + 3] > 0 { comp[Int(t) + 1] = id; stack.append(t + 1) }
            if y > 0 && comp[Int(t) - w] < 0 && px[(Int(t) - w) * 4 + 3] > 0 { comp[Int(t) - w] = id; stack.append(t - Int32(w)) }
            if y < h - 1 && comp[Int(t) + w] < 0 && px[(Int(t) + w) * 4 + 3] > 0 { comp[Int(t) + w] = id; stack.append(t + Int32(w)) }
        }
        sizes.append(mem.count); members.append(mem)
    }
    if let biggest = sizes.max() {
        for (k, mem) in members.enumerated() where Double(sizes[k]) < Double(biggest) * 0.004 { for t in mem { px[Int(t) * 4 + 3] = 0 } }
    }
    let rim = 8
    var dist = [Int16](repeating: Int16.max, count: n)       // steps to the nearest transparent pixel (4-neighbour)
    var queue = [Int32](); queue.reserveCapacity(n)
    for i in 0..<n where px[i * 4 + 3] < 128 { dist[i] = 0; queue.append(Int32(i)) }
    var head = 0
    func neighbours(_ i: Int, _ f: (Int) -> Void) {
        let x = i % w, y = i / w
        if x > 0 { f(i - 1) }; if x < w - 1 { f(i + 1) }; if y > 0 { f(i - w) }; if y < h - 1 { f(i + w) }
    }
    while head < queue.count {
        let i = Int(queue[head]); head += 1
        if Int(dist[i]) >= rim + 1 { continue }
        neighbours(i) { j in if dist[j] == Int16.max { dist[j] = dist[i] + 1; queue.append(Int32(j)) } }
    }
    // the nearest interior pixel (opaque, further than the rim from the edge) of every pixel the rim covers
    var src = [Int32](repeating: -1, count: n)
    var q2 = [Int32](); q2.reserveCapacity(n)
    for i in 0..<n where px[i * 4 + 3] == 255 && dist[i] > Int16(rim) { src[i] = Int32(i); q2.append(Int32(i)) }
    head = 0
    while head < q2.count {
        let i = Int(q2[head]); head += 1
        neighbours(i) { j in if src[j] < 0 && px[j * 4 + 3] > 0 && dist[j] <= Int16(rim) { src[j] = src[i]; q2.append(Int32(j)) } }
    }
    func hue(_ r: Float, _ g: Float, _ b: Float) -> (Float, Float) {   // degrees, saturation
        let mx = max(r, g, b), mn = min(r, g, b), d = mx - mn
        if d == 0 { return (0, 0) }
        var hh: Float = mx == r ? (g - b) / d : (mx == g ? 2 + (b - r) / d : 4 + (r - g) / d)
        hh *= 60; if hh < 0 { hh += 360 }
        return (hh, mx == 0 ? 0 : d / mx)
    }
    for i in 0..<n where stage && src[i] >= 0 && Int(src[i]) != i && px[i * 4 + 3] > 0 {
        let s = Int(src[i]) * 4, o = i * 4
        let r = Float(px[o]), g = Float(px[o + 1]), b = Float(px[o + 2]), sr = Float(px[s]), sg = Float(px[s + 1]), sb = Float(px[s + 2])
        let (he, se) = hue(r, g, b), (hs, ss) = hue(sr, sg, sb)
        var dh = abs(he - hs); if dh > 180 { dh = 360 - dh }
        let redder = (r - (g + b) / 2) - (sr - (sg + sb) / 2)
        if (se > 0.15 && dh > 20 && ss > 0.05) || redder > 12 || (se > 0.15 && ss <= 0.05) {
            px[o] = px[s]; px[o + 1] = px[s + 1]; px[o + 2] = px[s + 2]
        }
    }
    let provider = CGDataProvider(data: Data(px) as CFData)!
    guard let cg = CGImage(width: w, height: h, bitsPerComponent: 8, bitsPerPixel: 32, bytesPerRow: w * 4, space: cs,
                           bitmapInfo: CGBitmapInfo(rawValue: CGImageAlphaInfo.last.rawValue), provider: provider, decode: nil,
                           shouldInterpolate: false, intent: .defaultIntent),
          let dest = CGImageDestinationCreateWithURL(url as CFURL, "public.png" as CFString, 1, nil) else { throw NSError(domain: "cutout", code: 4) }
    CGImageDestinationAddImage(dest, cg, nil)
    if !CGImageDestinationFinalize(dest) { throw NSError(domain: "cutout", code: 5) }
}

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
    if args.contains("primary") && instances.count > 1 {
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
    // "stage" (the subject will stand on a different background): the background's colour (a flag's red along a shoulder) sits in the
    // outermost pixels, so the frame is eroded by 2.5 px (alpha and colour), softened by a 0.8 px blur and decontaminated (writeMatte).
    // Without it the matte is Vision's own.
    let raw = CIImage(cvPixelBuffer: buf)
    let stage = args.contains("stage")
    let out = stage ? raw.applyingFilter("CIMorphologyMinimum", parameters: ["inputRadius": 2.5]).applyingGaussianBlur(sigma: 0.8).cropped(to: raw.extent) : raw
    let ctx = CIContext()
    let cs = CGColorSpace(name: CGColorSpace.sRGB)!
    try writeMatte(out, source: ci, ctx: ctx, cs: cs, to: outURL, stage: stage)
    // the share of the frame the subject covers, read here so a runner without ffmpeg needs nothing else (cutout.make checks it)
    let n = 64
    var px = [UInt8](repeating: 0, count: n * n * 4)
    let small = out.transformed(by: CGAffineTransform(scaleX: CGFloat(n) / out.extent.width, y: CGFloat(n) / out.extent.height))
    ctx.render(small, toBitmap: &px, rowBytes: n * 4, bounds: CGRect(x: 0, y: 0, width: n, height: n), format: .RGBA8, colorSpace: cs)
    var opaque = 0
    for i in stride(from: 3, to: px.count, by: 4) where px[i] > 127 { opaque += 1 }
    print("ok \(Int(out.extent.width))x\(Int(out.extent.height)) instances=\(obs.allInstances.count) kept=\(instances.count) coverage=\(Double(opaque) / Double(n * n))")
} catch { fputs("error: \(error)\n", stderr); exit(1) }
