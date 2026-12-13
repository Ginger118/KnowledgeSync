import Foundation
import CoreGraphics
import ImageIO

let space = CGColorSpaceCreateDeviceRGB()
func rgb(_ r: CGFloat,_ g: CGFloat,_ b: CGFloat) -> CGColor {
    CGColor(red: r/255, green: g/255, blue: b/255, alpha: 1)
}
let folder = URL(fileURLWithPath: CommandLine.arguments[1])
for size in [16,32,128,256,512] {
    for scale in 1...2 {
        let dim = size * scale
        let c = CGContext(data: nil, width: dim, height: dim, bitsPerComponent: 8, bytesPerRow: dim*4,
                          space: space, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
        c.scaleBy(x: CGFloat(dim)/36,y: CGFloat(dim)/36)
        let edge = CGPath(roundedRect: CGRect(x:3,y:3,width:30,height:30),cornerWidth:7,cornerHeight:7,transform:nil)
        c.saveGState()
        c.setShadow(offset: CGSize(width:0,height:-CGFloat(dim)*0.012), blur: CGFloat(dim)*0.024, color: CGColor(gray:0,alpha:0.22))
        c.addPath(edge); c.fillPath()
        c.restoreGState()
        c.addPath(edge); c.clip()
        let grad = CGGradient(colorsSpace: space, colors:[rgb(43,143,111),rgb(14,77,64)] as CFArray,locations:nil)!
        c.drawLinearGradient(grad,start:CGPoint(x:9,y:33),end:CGPoint(x:25,y:3),options:[.drawsBeforeStartLocation,.drawsAfterEndLocation])
        c.setFillColor(rgb(255,255,255))
        c.addLines(between:[CGPoint(x:7,y:22),CGPoint(x:18,y:27.5),CGPoint(x:29,y:22),CGPoint(x:18,y:16.5)])
        c.closePath();c.fillPath()
        c.setStrokeColor(rgb(173,238,210));c.setLineWidth(2.1);c.setLineCap(.round);c.setLineJoin(.round)
        for y: CGFloat in [17.5,12.7] {
            c.addLines(between:[CGPoint(x:8.4,y:y),CGPoint(x:18,y:y-4.8),CGPoint(x:27.6,y:y)])
            c.strokePath()
        }
        let path = folder.appendingPathComponent("icon_\(size)x\(size)" + (scale==1 ? "" : "@2x") + ".png")
        let png = CGImageDestinationCreateWithURL(path as CFURL,"public.png" as CFString,1,nil)!
        CGImageDestinationAddImage(png,c.makeImage()!,nil)
        precondition(CGImageDestinationFinalize(png))
    }
}
