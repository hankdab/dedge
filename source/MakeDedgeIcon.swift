// Compile one transparent master into Windows, macOS and web resources.
// Usage: /bin/zsh source/build_icons.sh PATH_TO_NEW_DIRECTORY
import Accelerate
import CoreGraphics
import Foundation
import ImageIO

guard CommandLine.arguments.count == 3 else { fatalError("Expected a master PNG and a fresh directory") }
let source = URL(fileURLWithPath: CommandLine.arguments[1])
let output = URL(fileURLWithPath: CommandLine.arguments[2], isDirectory: true)
let iconset = output.appendingPathComponent("dedge.iconset", isDirectory: true)
let manager = FileManager.default
guard !manager.fileExists(atPath: output.path),
      let input = CGImageSourceCreateWithURL(source as CFURL, nil),
      let master = CGImageSourceCreateImageAtIndex(input, 0, nil),
      master.width == master.height, master.width >= 1024 else {
    fatalError("Use a square PNG of 1024 pixels or more and a fresh output directory")
}
try manager.createDirectory(at: iconset, withIntermediateDirectories: true)
let space = CGColorSpace(name: CGColorSpace.sRGB)!
func bitmap(_ size: Int) -> CGContext {
    let info = CGBitmapInfo.byteOrder32Big.rawValue | CGImageAlphaInfo.premultipliedLast.rawValue
    let result = CGContext(data: nil, width: size, height: size, bitsPerComponent: 8,
                           bytesPerRow: size * 4, space: space, bitmapInfo: info)!
    result.clear(CGRect(x: 0, y: 0, width: size, height: size))
    return result
}

let full = bitmap(master.width)
full.draw(master, in: CGRect(x: 0, y: 0, width: master.width, height: master.height))
func raster(_ size: Int, mac: Bool = false) -> CGContext {
    // Finder expects a safety margin. The smallest sizes keep one clear pixel on each side.
    let pad = mac ? (size <= 32 ? size / 16 : Int((Double(size) * 0.086).rounded())) : 0
    let side = size - 2 * pad
    let result = bitmap(size)
    var src = vImage_Buffer(data: full.data, height: UInt(master.height),
                            width: UInt(master.width), rowBytes: full.bytesPerRow)
    var dst = vImage_Buffer(data: result.data!.advanced(by: pad * result.bytesPerRow + pad * 4),
                            height: UInt(side), width: UInt(side), rowBytes: result.bytesPerRow)
    precondition(vImageScale_ARGB8888(&src, &dst, nil, vImage_Flags(kvImageHighQualityResampling)) == kvImageNoError)
    return result
}

func png(_ bitmap: CGContext) -> Data {
    let data = NSMutableData()
    let encoder = CGImageDestinationCreateWithData(data, "public.png" as CFString, 1, nil)!
    CGImageDestinationAddImage(encoder, bitmap.makeImage()!, nil)
    precondition(CGImageDestinationFinalize(encoder))
    return data as Data
}

extension Data {
    mutating func u16(_ value: Int) {
        append(UInt8(value & 255))
        append(UInt8((value >> 8) & 255))
    }
    mutating func u32(_ value: Int) {
        u16(value & 65535)
        u16(value >> 16)
    }
}

// Small frames use bottom-up, straight BGRA with a DWORD-aligned AND mask. This
// also supports Windows Installer's legacy Icon control. Large frames use PNG.
func dib(_ bitmap: CGContext) -> Data {
    let size = bitmap.width
    let stride = (size + 31) / 32 * 4
    var mask = Data(count: stride * size)
    var data = Data()
    data.u32(40)
    data.u32(size)
    data.u32(2 * size)
    data.u16(1)
    data.u16(32)
    data.u32(0)
    data.u32(4 * size * size)
    data.append(Data(count: 16))
    let pixel = bitmap.data!.assumingMemoryBound(to: UInt8.self)
    for y in 0..<size {
        for x in 0..<size {
            let i = (size - 1 - y) * bitmap.bytesPerRow + 4 * x
            let alpha = Int(pixel[i + 3])
            if alpha == 0 {
                mask[y * stride + x / 8] |= UInt8(0x80 >> (x % 8))
                data.u32(0)
            } else {
                for c in [2, 1, 0] {
                    data.append(UInt8(clamping: (Int(pixel[i+c]) * 255 + alpha / 2) / alpha))
                }
                data.append(UInt8(alpha))
            }
        }
    }
    data.append(mask)
    return data
}

for points in [16, 32, 128, 256, 512] {
    for density in [1, 2] {
        let suffix = density == 2 ? "@2x" : ""
        let name = "icon_\(points)x\(points)\(suffix).png"
        try png(raster(points * density, mac: true)).write(to: iconset.appendingPathComponent(name),
                                                         options: .withoutOverwriting)
    }
}
let sizes = [16, 20, 24, 28, 32, 36, 40, 48, 56, 64, 72, 96, 128, 256]
var ico = Data(), frames = Data()
ico.u16(0)
ico.u16(1)
ico.u16(sizes.count)
for size in sizes {
    let image = raster(size)
    let data = size < 128 ? dib(image) : png(image)
    ico.append(contentsOf: [UInt8(size % 256), UInt8(size % 256), 0, 0])
    ico.u16(1)
    ico.u16(32)
    ico.u32(data.count)
    ico.u32(6 + 16 * sizes.count + frames.count)
    frames.append(data)
    if size == 256 {
        try data.write(to: output.appendingPathComponent("dedge.png"), options: .withoutOverwriting)
    }
}
ico.append(frames)
try ico.write(to: output.appendingPathComponent("dedge.ico"), options: .withoutOverwriting)
print("Compiled \(sizes.count) Windows frames, 10 macOS slots and a 256px preview.")
