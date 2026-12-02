import Cocoa
import AVFoundation
import AVKit

class NonInteractiveWindow: NSWindow {
    override var canBecomeKey: Bool { return true }
    override func keyDown(with event: NSEvent) {}
    override func mouseDown(with event: NSEvent) {}
}

class AppDelegate: NSObject, NSApplicationDelegate {
    var window: NonInteractiveWindow!
    var player: AVPlayer!

    func applicationDidFinishLaunching(_ notification: Notification) {
        guard CommandLine.arguments.count > 1 else { exit(1) }
        let url = URL(fileURLWithPath: CommandLine.arguments[1])
        
        let screenRect = NSScreen.main?.frame ?? NSRect(x: 0, y: 0, width: 1920, height: 1080)
        
        window = NonInteractiveWindow(
            contentRect: screenRect,
            styleMask: [.borderless],
            backing: .buffered,
            defer: false
        )
        window.level = .floating
        window.isOpaque = true
        window.backgroundColor = .black
        window.makeKeyAndOrderFront(nil)
        
        player = AVPlayer(url: url)
        let playerLayer = AVPlayerLayer(player: player)
        playerLayer.frame = screenRect
        playerLayer.videoGravity = .resizeAspect
        
        let view = NSView(frame: screenRect)
        view.wantsLayer = true
        view.layer?.addSublayer(playerLayer)
        window.contentView = view
        
        NotificationCenter.default.addObserver(
            forName: .AVPlayerItemDidPlayToEndTime,
            object: player.currentItem,
            queue: .main
        ) { _ in
            NSApp.terminate(nil)
        }
        
        player.play()
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.run()
