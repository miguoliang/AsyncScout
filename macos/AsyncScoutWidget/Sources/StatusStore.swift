import AppKit
import Combine
import Foundation

final class StatusStore: ObservableObject {
    @Published private(set) var status: DigestStatus = .empty
    @Published private(set) var flashing = false
    @Published private(set) var isRunning = false
    @Published private(set) var runError: String?

    let statusURL: URL
    let supportDir: URL
    private var timer: Timer?
    private var lastFingerprint: String = ""
    private var flashWorkItem: DispatchWorkItem?
    private weak var panel: NSPanel?
    private var digestProcess: Process?

    init(statusURL: URL? = nil) {
        let support = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first!
            .appendingPathComponent("AsyncScout", isDirectory: true)
        self.supportDir = support
        if let statusURL {
            self.statusURL = statusURL
        } else {
            self.statusURL = support.appendingPathComponent("status.json")
        }
    }

    var runScriptURL: URL {
        supportDir.appendingPathComponent("run-digests.sh")
    }

    func attach(panel: NSPanel) {
        self.panel = panel
    }

    func start() {
        reload(forceFlash: false)
        timer?.invalidate()
        timer = Timer.scheduledTimer(withTimeInterval: 2.0, repeats: true) { [weak self] _ in
            self?.reload(forceFlash: false)
        }
        if let timer {
            RunLoop.main.add(timer, forMode: .common)
        }
    }

    func stop() {
        timer?.invalidate()
        timer = nil
        flashWorkItem?.cancel()
    }

    func reload(forceFlash: Bool) {
        guard let next = DigestStatus.load(from: statusURL) else { return }
        let fingerprint = "\(next.slot)|\(next.finishedAt)|\(next.ok)|\(next.opportunities)|\(next.bounties)|\(next.day)"
        let changed = fingerprint != lastFingerprint
        status = next
        if (changed && !lastFingerprint.isEmpty) || forceFlash {
            pulseFlash()
        }
        lastFingerprint = fingerprint
        resizePanelToFit()
    }

    private func resizePanelToFit() {
        guard let panel, let hosting = panel.contentView else { return }
        hosting.layoutSubtreeIfNeeded()
        let fitted = hosting.fittingSize
        guard fitted.width > 0, fitted.height > 0 else { return }
        let size = NSSize(width: max(248, fitted.width), height: max(52, fitted.height))
        if panel.frame.size != size {
            var frame = panel.frame
            let top = frame.origin.y + frame.size.height
            frame.size = size
            frame.origin.y = top - size.height
            panel.setFrame(frame, display: true)
        }
    }

    func openDigests() {
        let fm = FileManager.default
        var digests = URL(fileURLWithPath: status.digestsDir, isDirectory: true)
        if !fm.fileExists(atPath: digests.path) {
            digests = URL(fileURLWithPath: NSString(string: "~/Repositories/AsyncScout/digests").expandingTildeInPath, isDirectory: true)
        }

        let day = status.day.isEmpty ? Self.today() : status.day
        let page = supportDir.appendingPathComponent("digest-view.html")
        let script = supportDir.appendingPathComponent("render-digest.py")
        if fm.fileExists(atPath: script.path) {
            let process = Process()
            process.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
            process.arguments = [script.path, digests.path, day, page.path]
            process.standardOutput = FileHandle.nullDevice
            process.standardError = FileHandle.nullDevice
            var rendered = false
            do {
                try process.run()
                process.waitUntilExit()
                rendered = process.terminationStatus == 0 && fm.fileExists(atPath: page.path)
            } catch {
                rendered = false
            }
            if !rendered {
                writeFallbackPage(page, day: day)
            }
        } else {
            writeFallbackPage(page, day: day)
        }
        openInBrowser(page)
    }

    private static func today() -> String {
        let formatter = DateFormatter()
        formatter.calendar = Calendar(identifier: .gregorian)
        formatter.timeZone = TimeZone(identifier: "Asia/Shanghai")
        formatter.dateFormat = "yyyy-MM-dd"
        return formatter.string(from: Date())
    }

    private func writeFallbackPage(_ page: URL, day: String) {
        let text = """
        <!DOCTYPE html>
        <html lang="zh-CN"><head><meta charset="utf-8"><title>AsyncScout \(day)</title></head>
        <body><p>摘要页面没有生成成功。请重新安装桌面面板后再点一次。</p></body></html>
        """
        try? text.write(to: page, atomically: true, encoding: .utf8)
    }

    private func openInBrowser(_ page: URL) {
        let browser = NSWorkspace.shared.urlForApplication(toOpen: URL(string: "https://www.apple.com")!)
        if let browser {
            NSWorkspace.shared.open([page], withApplicationAt: browser, configuration: NSWorkspace.OpenConfiguration())
        } else {
            NSWorkspace.shared.open(page)
        }
    }

    /// Manual trigger: run Application Support `run-digests.sh` in the background.
    func runDigestsNow() {
        if isRunning { return }
        let script = runScriptURL
        guard FileManager.default.isExecutableFile(atPath: script.path)
                || FileManager.default.fileExists(atPath: script.path) else {
            runError = "missing run-digests.sh"
            return
        }

        let logs = FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Logs/AsyncScout", isDirectory: true)
        try? FileManager.default.createDirectory(at: logs, withIntermediateDirectories: true)
        let outPath = logs.appendingPathComponent("manual.stdout.log").path
        let errPath = logs.appendingPathComponent("manual.stderr.log").path
        FileManager.default.createFile(atPath: outPath, contents: nil)
        FileManager.default.createFile(atPath: errPath, contents: nil)

        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/bin/zsh")
        process.arguments = [script.path]
        var env = ProcessInfo.processInfo.environment
        env["TZ"] = "Asia/Shanghai"
        env["ASYNCSCOUT_SLOT"] = "manual"
        env["ASYNCSCOUT_SUPPORT_DIR"] = supportDir.path
        process.environment = env
        process.currentDirectoryURL = supportDir
        process.standardOutput = FileHandle(forWritingAtPath: outPath)
        process.standardError = FileHandle(forWritingAtPath: errPath)

        process.terminationHandler = { [weak self] proc in
            DispatchQueue.main.async {
                guard let self else { return }
                self.digestProcess = nil
                self.isRunning = false
                if proc.terminationStatus != 0 {
                    self.runError = "exit \(proc.terminationStatus)"
                } else {
                    self.runError = nil
                }
                self.reload(forceFlash: true)
            }
        }

        do {
            runError = nil
            isRunning = true
            digestProcess = process
            try process.run()
            pulseFlash()
        } catch {
            isRunning = false
            digestProcess = nil
            runError = error.localizedDescription
        }
    }

    func hidePanel() {
        panel?.orderOut(nil)
    }

    func showPanel() {
        panel?.orderFrontRegardless()
    }

    private func pulseFlash() {
        flashWorkItem?.cancel()
        flashing = true
        let item = DispatchWorkItem { [weak self] in
            self?.flashing = false
        }
        flashWorkItem = item
        DispatchQueue.main.asyncAfter(deadline: .now() + 1.4, execute: item)
    }
}
