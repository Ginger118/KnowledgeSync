// Native host. Each command uses one short-lived worker and a private pipe.
import AppKit
import WebKit

final class Manager: NSObject, NSApplicationDelegate, WKScriptMessageHandler, WKNavigationDelegate {
    private let resources = Bundle.main.resourceURL!
    private let checking = CommandLine.arguments.contains("--check-interface")
    private var window: NSWindow!
    private var web: WKWebView!
    private var busy = false
    private var testHome: URL?
    private let spinner = NSProgressIndicator()

    func applicationDidFinishLaunching(_ notification: Notification) {
        let menu = NSMenu()
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "退出 KnowledgeSync", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        menu.addItem(withTitle: "", action: nil, keyEquivalent: "").submenu = appMenu
        let edit = NSMenu(title: "编辑")
        for (title, action, key) in [("撤销","undo:","z"), ("剪切","cut:","x"), ("复制","copy:","c"),
                                     ("粘贴","paste:","v"), ("全选","selectAll:","a")] {
            edit.addItem(withTitle: title, action: Selector(action), keyEquivalent: key)
        }
        menu.addItem(withTitle: "", action: nil, keyEquivalent: "").submenu = edit
        let windows = NSMenu(title: "窗口")
        windows.addItem(withTitle: "最小化", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        windows.addItem(withTitle: "关闭", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        menu.addItem(withTitle: "", action: nil, keyEquivalent: "").submenu = windows
        NSApp.mainMenu = menu

        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        for channel in ["manager", "picker"] { config.userContentController.add(self, name: channel) }
        web = WKWebView(frame: .zero, configuration: config)
        web.navigationDelegate = self
        web.allowsLinkPreview = false
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1080, height: 745),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.appearance = NSAppearance(named: .aqua)
        window.title = "KnowledgeSync"
        window.contentMinSize = NSSize(width: 375, height: 470)
        window.contentView = web
        window.center()
        if checking {
            let test = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
            try! FileManager.default.createDirectory(at: test, withIntermediateDirectories: true)
            testHome = test
            DispatchQueue.main.asyncAfter(deadline: .now() + 40) { self.finish(false) }
        } else {
            window.setFrameAutosaveName("KnowledgeSyncManager")
        }
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        spinner.style = .spinning
        spinner.isDisplayedWhenStopped = false
        spinner.frame = NSRect(x: web.bounds.midX-12, y: web.bounds.midY-12, width: 24, height: 24)
        spinner.autoresizingMask = [.minXMargin, .maxXMargin, .minYMargin, .maxYMargin]
        web.addSubview(spinner)
        request(["action": "refresh"])
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ app: NSApplication) -> Bool { true }
    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        decisionHandler(action.request.url?.absoluteString == "about:blank" ? .allow : .cancel)
    }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        guard !busy, message.frameInfo.isMainFrame, message.webView == web else { return }
        if message.name == "picker", let field = message.body as? String, ["vault","inbox","exchange"].contains(field) {
            let panel = NSOpenPanel()
            panel.canChooseDirectories = true
            panel.canChooseFiles = false
            panel.canCreateDirectories = true
            panel.beginSheetModal(for: window) { result in
                if result == .OK, let path = panel.url?.path {
                    self.web.callAsyncJavaScript("window.chosenPath(field,path)", arguments: ["field":field,"path":path],
                                               in: nil, in: .page, completionHandler: nil)
                }
            }
        } else if let form = message.body as? [String: String], let action = form["action"] {
            if action == "close" { window.close(); return }
            if action == "learn" {
                NSWorkspace.shared.open(resources.appendingPathComponent("KnowledgeSync/Agent-Lab.html"))
                web.evaluateJavaScript("window.ksDone()")
                return
            }
            request(form)
        }
    }

    private func request(_ form: [String:String]) {
        guard let input = try? JSONSerialization.data(withJSONObject: form), input.count <= 8 * 1024 * 1024 else {
            web.evaluateJavaScript("window.ksFail('提交的内容过长')"); return
        }
        busy = true
        spinner.startAnimation(nil)
        let task = Process(), stdin = Pipe(), stdout = Pipe()
        let base = resources.appendingPathComponent("KnowledgeSync")
        task.executableURL = resources.appendingPathComponent("python/bin/python3")
        task.currentDirectoryURL = base
        task.arguments = ["-E","-s","-B","-X","utf8",base.appendingPathComponent("settings_ui.py").path]
        var env = ProcessInfo.processInfo.environment
        if let home = testHome { env["HOME"] = home.path }
        env["PATH"] = "/opt/homebrew/bin:/usr/local/bin:" + (env["PATH"] ?? "/usr/bin:/bin")
        task.environment = env
        task.standardInput = stdin
        task.standardOutput = stdout
        DispatchQueue.global(qos: .userInitiated).async {
            var result: String?
            do {
                try task.run()
                try stdin.fileHandleForWriting.write(contentsOf: input)
                try stdin.fileHandleForWriting.close()
                let data = stdout.fileHandleForReading.readDataToEndOfFile()
                task.waitUntilExit()
                if task.terminationStatus == 0 { result = String(data: data, encoding: .utf8) }
            } catch {
                try? stdin.fileHandleForWriting.close()
            }
            let html = result
            DispatchQueue.main.async {
                self.busy = false
                self.spinner.stopAnimation(nil)
                if let html = html {
                    if html.isEmpty { self.web.evaluateJavaScript("window.ksDone()") }
                    else { self.web.loadHTMLString(html, baseURL: nil) }
                } else {
                    if self.checking { self.finish(false) }
                    let alert = NSAlert()
                    alert.messageText = "无法完成操作"
                    alert.informativeText = "请确认应用已完整复制到「应用程序」，并检查数据目录的访问权限。"
                    alert.beginSheetModal(for: self.window)
                    self.web.evaluateJavaScript("window.ksDone()")
                }
            }
        }
    }

    private func finish(_ ok: Bool) -> Never {
        if let home = testHome { try? FileManager.default.removeItem(at: home) }
        print(ok ? "Manager interface passed" : "Manager interface failed")
        exit(ok ? 0 : 1)
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        guard checking else { return }
        let check = """
        (() => {
          const find = s => document.querySelector(s)
          if (!window.ksDone || !find('.hero') || document.querySelectorAll('.option').length!==4) return false
          find('#edit-plan').click()
          find('[data-kind="calendar"]').click()
          find('[data-days="5"]').click()
          if (!find('dialog').open || document.querySelectorAll('.days :checked').length !== 5) return false
          find('[data-cancel]').click()
          find('nav [data-view="settings"]').click()
          const shown = find('#preferences').offsetHeight>0
          find('nav [data-view="home"]').click()
          return shown && find('.hero').offsetHeight>0 && document.documentElement.scrollWidth<=innerWidth
        })()
        """
        webView.evaluateJavaScript(check) { value, error in
            if let error = error { print(error) }
            self.finish(value as? Bool == true)
        }
    }
}

let app = NSApplication.shared
let manager = Manager()
app.setActivationPolicy(.regular)
app.delegate = manager
app.run()
