import Foundation
import CoreGraphics

/// Finds the largest on-screen macOS window belonging to World of Warcraft
/// and prints JSON: {"found": true, "windowId": 12345, "owner": "...", "title": "...", "width": 1920, "height": 1080}
let options: CGWindowListOption = [.optionOnScreenOnly, .excludeDesktopElements]
guard let windowList = CGWindowListCopyWindowInfo(options, kCGNullWindowID) as? [[String: Any]] else {
    print("{\"found\":false}")
    exit(0)
}

var bestId: Int? = nil
var bestArea: Double = 0
var bestOwner = ""
var bestTitle = ""
var bestW: Double = 0
var bestH: Double = 0

for win in windowList {
    let layer = win[kCGWindowLayer as String] as? Int ?? -1
    if layer != 0 { continue }

    let owner = win[kCGWindowOwnerName as String] as? String ?? ""
    let title = win[kCGWindowName as String] as? String ?? ""
    let combined = (owner + " " + title).lowercased()

    // Match Retail, Classic, Cataclysm/MoP Classic, PTR, Beta — avoid Battle.net launcher
    let isWow =
        combined.contains("world of warcraft") ||
        owner.lowercased() == "wow" ||
        owner.lowercased() == "wowclassic" ||
        owner.lowercased() == "wowt" ||
        owner.lowercased() == "wowb"

    if !isWow || owner.lowercased().contains("battle.net") {
        continue
    }

    guard let bounds = win[kCGWindowBounds as String] as? [String: Any],
          let w = bounds["Width"] as? Double,
          let h = bounds["Height"] as? Double,
          w >= 300, h >= 200,
          let winNum = win[kCGWindowNumber as String] as? Int else {
        continue
    }

    let area = w * h
    if area > bestArea {
        bestArea = area
        bestId = winNum
        bestOwner = owner
        bestTitle = title
        bestW = w
        bestH = h
    }
}

if let wid = bestId {
    let obj: [String: Any] = [
        "found": true,
        "windowId": wid,
        "owner": bestOwner,
        "title": bestTitle,
        "width": Int(bestW),
        "height": Int(bestH),
    ]
    if let data = try? JSONSerialization.data(withJSONObject: obj),
       let str = String(data: data, encoding: .utf8) {
        print(str)
    }
} else {
    print("{\"found\":false}")
}
