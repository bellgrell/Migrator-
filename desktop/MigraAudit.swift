import Cocoa
import WebKit

final class AppDelegate: NSObject, NSApplicationDelegate, WKNavigationDelegate {
    private var window: NSWindow!
    private var webView: WKWebView!
    private var serverProcess: Process?
    private var ownsServer = false
    private let host = "127.0.0.1"
    private let port = 8787
    private var baseURL: URL { URL(string: "http://\(host):\(port)")! }

    private var bundledBinary: String? {
        Bundle.main.path(forResource: "migaudit", ofType: nil)
    }

    private var dataDir: String {
        // Development/project mode keeps the existing data directory.
        if FileManager.default.fileExists(atPath: root + "/data/migaudit.db") {
            return root + "/data"
        }
        if bundledBinary != nil {
            let support = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
            return support.appendingPathComponent("MigraAudit").path
        }
        return root + "/data"
    }

    private var root: String {
        // .../MigraAudit.app/Contents/MacOS/MigraAudit -> project root
        let bundle = Bundle.main.bundlePath as NSString
        return bundle.deletingLastPathComponent
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.regular)
        buildMenu()
        createWindow()
        NSApp.activate(ignoringOtherApps: true)
        if healthy() {
            loadConsole()
        } else {
            startServer()
            waitForServer(attempts: 80)
        }
    }

    private func createWindow() {
        let rect = NSRect(x: 0, y: 0, width: 1440, height: 920)
        window = NSWindow(
            contentRect: rect,
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered,
            defer: false
        )
        window.title = "MigraAudit · 数据迁移审计平台"
        window.minSize = NSSize(width: 1060, height: 700)
        window.center()
        window.setFrameAutosaveName("MigraAuditMainWindow")
        window.appearance = NSAppearance(named: .darkAqua)
        window.titlebarAppearsTransparent = false
        window.isReleasedWhenClosed = false

        let configuration = WKWebViewConfiguration()
        configuration.preferences.setValue(true, forKey: "developerExtrasEnabled")
        webView = WKWebView(frame: rect, configuration: configuration)
        webView.autoresizingMask = [.width, .height]
        webView.navigationDelegate = self
        webView.allowsBackForwardNavigationGestures = true
        webView.setValue(false, forKey: "drawsBackground")
        window.contentView = webView
        window.makeKeyAndOrderFront(nil)
    }

    private func buildMenu() {
        let main = NSMenu()
        let appItem = NSMenuItem()
        main.addItem(appItem)
        let appMenu = NSMenu()
        appItem.submenu = appMenu
        appMenu.addItem(withTitle: "关于 MigraAudit", action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)), keyEquivalent: "")
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "退出 MigraAudit", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")

        let viewItem = NSMenuItem()
        main.addItem(viewItem)
        let viewMenu = NSMenu(title: "视图")
        viewItem.submenu = viewMenu
        let reload = NSMenuItem(title: "刷新", action: #selector(reloadConsole), keyEquivalent: "r")
        reload.target = self
        viewMenu.addItem(reload)
        let newJob = NSMenuItem(title: "新建审计", action: #selector(newJob), keyEquivalent: "n")
        newJob.target = self
        viewMenu.addItem(newJob)
        viewMenu.addItem(.separator())
        viewMenu.addItem(withTitle: "进入全屏", action: #selector(NSWindow.toggleFullScreen(_:)), keyEquivalent: "f")
        NSApp.mainMenu = main
    }

    @objc private func reloadConsole() { webView.reload() }
    @objc private func newJob() {
        webView.evaluateJavaScript("location.hash = '#/jobs/new';") { _, _ in }
    }

    private func healthy() -> Bool {
        guard let url = URL(string: "\(baseURL.absoluteString)/api/health") else { return false }
        var request = URLRequest(url: url)
        request.timeoutInterval = 0.65
        let semaphore = DispatchSemaphore(value: 0)
        var ok = false
        URLSession.shared.dataTask(with: request) { data, response, _ in
            if let data, let text = String(data: data, encoding: .utf8), text.contains("\"app\":\"MigraAudit\"") {
                ok = true
            }
            semaphore.signal()
        }.resume()
        _ = semaphore.wait(timeout: .now() + 1.2)
        return ok
    }

    private func startServer() {
        let task = Process()
        if let bundled = bundledBinary {
            task.executableURL = URL(fileURLWithPath: bundled)
            task.arguments = ["serve", "--host", host, "--port", String(port), "--data-dir", dataDir]
            task.currentDirectoryURL = URL(fileURLWithPath: dataDir)
        } else {
            let venv = root + "/.venv/bin/python"
            let python = FileManager.default.isExecutableFile(atPath: venv) ? venv : "/usr/bin/python3"
            task.executableURL = URL(fileURLWithPath: python)
            task.arguments = ["-m", "migaudit", "serve", "--host", host, "--port", String(port), "--data-dir", dataDir]
            task.currentDirectoryURL = URL(fileURLWithPath: root)
        }
        let logPath = dataDir + "/native-server.log"
        try? FileManager.default.createDirectory(atPath: dataDir, withIntermediateDirectories: true)
        if !FileManager.default.fileExists(atPath: logPath) {
            FileManager.default.createFile(atPath: logPath, contents: nil)
        }
        if let handle = FileHandle(forWritingAtPath: logPath) {
            handle.seekToEndOfFile()
            task.standardOutput = handle
            task.standardError = handle
        }
        do {
            try task.run()
            serverProcess = task
            ownsServer = true
        } catch {
            showError("无法启动本地审计服务", detail: "\(task.executableURL?.path ?? "migaudit")\n\(error.localizedDescription)")
        }
    }

    private func waitForServer(attempts: Int) {
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            guard let self else { return }
            for _ in 0..<attempts {
                if self.healthy() {
                    DispatchQueue.main.async { self.loadConsole() }
                    return
                }
                Thread.sleep(forTimeInterval: 0.25)
            }
            DispatchQueue.main.async {
                self.showError("本地审计服务未启动", detail: "请查看 \(self.dataDir)/native-server.log")
            }
        }
    }

    private func loadConsole() {
        webView.load(URLRequest(url: baseURL))
    }

    private func showError(_ message: String, detail: String) {
        let alert = NSAlert()
        alert.alertStyle = .critical
        alert.messageText = message
        alert.informativeText = detail
        alert.runModal()
    }

    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        if let url = navigationAction.request.url, url.path.contains("/export") {
            NSWorkspace.shared.open(url)
            decisionHandler(.cancel)
            return
        }
        decisionHandler(.allow)
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }

    func applicationWillTerminate(_ notification: Notification) {
        if ownsServer, let process = serverProcess, process.isRunning {
            process.terminate()
        }
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.run()
