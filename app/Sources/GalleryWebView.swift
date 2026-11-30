import SwiftUI
import WebKit
import AppKit

/// index.html(갤러리 페이지)을 보여주는 웹뷰. 외부 링크는 기본 브라우저로 연다.
/// 페이지의 '봤어요' 버튼은 window.webkit.messageHandlers.gallery로 들어와 scripts/db.py로 DB에 저장된다.
struct GalleryWebView: NSViewRepresentable {
    let root: URL
    let reloadToken: Int

    func makeCoordinator() -> Coordinator { Coordinator() }

    func makeNSView(context: Context) -> WKWebView {
        let config = WKWebViewConfiguration()
        config.userContentController.add(context.coordinator, name: "gallery")
        let web = WKWebView(frame: .zero, configuration: config)
        web.navigationDelegate = context.coordinator
        web.uiDelegate = context.coordinator
        context.coordinator.root = root
        context.coordinator.lastToken = reloadToken
        load(web)
        return web
    }

    func updateNSView(_ web: WKWebView, context: Context) {
        if context.coordinator.root != root {
            context.coordinator.root = root
            context.coordinator.lastToken = reloadToken
            load(web)
        } else if context.coordinator.lastToken != reloadToken {
            context.coordinator.lastToken = reloadToken
            web.reloadFromOrigin()
        }
    }

    private func load(_ web: WKWebView) {
        web.loadFileURL(root.appendingPathComponent("index.html"), allowingReadAccessTo: root)
    }

    final class Coordinator: NSObject, WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandler {
        var root: URL?
        var lastToken = 0
        private let dbQueue = DispatchQueue(label: "local.dailygallery.db")

        // 페이지 → 앱: {action: "watch", id: "<영상ID>", on: true/false}
        func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
            guard let body = message.body as? [String: Any],
                  (body["action"] as? String) == "watch",
                  let id = body["id"] as? String,
                  id.range(of: "^[A-Za-z0-9_-]{11}$", options: .regularExpression) != nil,
                  let root = root else { return }
            let on = (body["on"] as? Bool) ?? false
            weak var web = message.webView
            dbQueue.async {
                let ok = Self.runDB(root: root, args: ["watch", id, on ? "on" : "off"])
                DispatchQueue.main.async {
                    web?.evaluateJavaScript("window.onWatchSaved && window.onWatchSaved('\(id)', \(ok), \(on))", completionHandler: nil)
                }
            }
        }

        private static func runDB(root: URL, args: [String]) -> Bool {
            let p = Process()
            p.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
            p.arguments = [root.appendingPathComponent("scripts/db.py").path] + args
            p.currentDirectoryURL = root
            p.standardOutput = FileHandle.nullDevice
            p.standardError = FileHandle.nullDevice
            do { try p.run() } catch { return false }
            p.waitUntilExit()
            return p.terminationStatus == 0
        }

        // 인포그래픽 안의 링크 등 웹 주소 클릭은 브라우저로
        func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction,
                     decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
            if navigationAction.navigationType == .linkActivated,
               let url = navigationAction.request.url, !url.isFileURL {
                NSWorkspace.shared.open(url)
                decisionHandler(.cancel)
                return
            }
            decisionHandler(.allow)
        }

        // target="_blank" 링크(유튜브, 새 창 열기)는 기본 브라우저로
        func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                     for navigationAction: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
            if let url = navigationAction.request.url { NSWorkspace.shared.open(url) }
            return nil
        }
    }
}
