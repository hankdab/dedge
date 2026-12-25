// Build a consistent app icon for Finder and the macOS permission list.
import AppKit
import Foundation

let directory=URL(fileURLWithPath:CommandLine.arguments[1],isDirectory:true)
try FileManager.default.createDirectory(at:directory,withIntermediateDirectories:false)
for points in [16,32,128,256,512] {
    for density in [1,2] {
        let pixels=points*density
        let rep=NSBitmapImageRep(bitmapDataPlanes:nil,pixelsWide:pixels,pixelsHigh:pixels,bitsPerSample:8,
                                 samplesPerPixel:4,hasAlpha:true,isPlanar:false,colorSpaceName:.deviceRGB,
                                 bytesPerRow:0,bitsPerPixel:0)!
        let context=NSGraphicsContext(bitmapImageRep:rep)!
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current=context
        let scale=CGFloat(pixels)/48
        context.cgContext.translateBy(x:scale*4,y:CGFloat(pixels)-scale*4)
        context.cgContext.scaleBy(x:scale,y:-scale)
        let blue=NSColor(srgbRed:39/255,green:86/255,blue:216/255,alpha:1)
        func rect(_ x:CGFloat,_ y:CGFloat,_ w:CGFloat,_ h:CGFloat,_ radius:CGFloat,_ fill:NSColor) {
            fill.setFill()
            NSBezierPath(roundedRect:NSRect(x:x,y:y,width:w,height:h),xRadius:radius,yRadius:radius).fill()
        }
        rect(0,0,40,40,10,blue)
        rect(6,12,14,17,3.2,NSColor(srgbRed:177/255,green:204/255,blue:1,alpha:1))
        rect(18,8,15,18,3.2,.white)
        rect(15,16,7,7,1.5,blue)
        let arrow=NSBezierPath()
        arrow.move(to:NSPoint(x:19,y:13))
        arrow.line(to:NSPoint(x:25,y:19.5))
        arrow.line(to:NSPoint(x:19,y:26))
        arrow.close()
        arrow.fill()
        NSGraphicsContext.restoreGraphicsState()
        let suffix=density==2 ? "@2x" : ""
        let name="icon_\(points)x\(points)\(suffix).png"
        try rep.representation(using:.png,properties:[:])!.write(to:directory.appendingPathComponent(name),options:.withoutOverwriting)
    }
}
