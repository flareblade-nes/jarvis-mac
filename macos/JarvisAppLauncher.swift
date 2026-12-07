import AppKit
import Foundation

final class JarvisAppDelegate: NSObject, NSApplicationDelegate {
    private let process = Process()

    func applicationDidFinishLaunching(_ notification: Notification) {
        let projectRoot = Bundle.main.bundleURL
            .deletingLastPathComponent()
            .deletingLastPathComponent()
        let virtualenvPython = projectRoot.appendingPathComponent("venv/bin/python")

        process.executableURL = FileManager.default.isExecutableFile(atPath: virtualenvPython.path)
            ? virtualenvPython
            : URL(fileURLWithPath: "/usr/bin/env")
        process.arguments = FileManager.default.isExecutableFile(atPath: virtualenvPython.path)
            ? ["-m", "jarvis.main"]
            : ["python3", "-m", "jarvis.main"]
        process.currentDirectoryURL = projectRoot
        process.terminationHandler = { [weak self] _ in
            DispatchQueue.main.async {
                self?.terminateApplication()
            }
        }

        do {
            try process.run()
        } catch {
            NSLog("Unable to launch Jarvis: %@", error.localizedDescription)
            terminateApplication()
        }
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        false
    }

    private func terminateApplication() {
        NSApp.terminate(nil)
    }
}

let app = NSApplication.shared
let delegate = JarvisAppDelegate()
app.delegate = delegate
app.run()
