import SwiftUI
import WebKit
import AppKit

/// index.html(갤러리 페이지)을 보여주는 웹뷰. 외부 링크는 기본 브라우저로 연다.
/// 페이지 → 앱 (window.webkit.messageHandlers.gallery):
///   {action: "watch", id, on}       '봤어요' 표시 → scripts/db.py로 DB에 저장
///   {action: "update", target}      탭별 업데이트 버튼 → GalleryModel.runUpdate(target:)
/// 앱 → 페이지: window.onUpdateState({busy, target, automatic, text})로 실행 중 상태(스피너)를 알려준다.
struct GalleryWebView: NSViewRepresentable {
    let root: URL
    let reloadToken: Int
    var busy = false
    var runningTarget = ""
    var automatic = false
    var statusText = ""
    var onUpdate: (String) -> Void = { _ in }

    func makeCoordinator() -> Coordinator { Coordinator() }

    func makeNSView(context: Context) -> WKWebView {
        let config = WKWebViewConfiguration()
        config.userContentController.add(context.coordinator, name: "gallery")
        let web = WKWebView(frame: .zero, configuration: config)
        web.navigationDelegate = context.coordinator
        web.uiDelegate = context.coordinator
        context.coordinator.root = root
        context.coordinator.lastToken = reloadToken
        context.coordinator.onUpdate = onUpdate
        context.coordinator.setState(stateJSON, on: web)
        load(web)
        return web
    }

    func updateNSView(_ web: WKWebView, context: Context) {
        context.coordinator.onUpdate = onUpdate
        if context.coordinator.root != root {
            context.coordinator.root = root
            context.coordinator.lastToken = reloadToken
            load(web)
        } else if context.coordinator.lastToken != reloadToken {
            context.coordinator.lastToken = reloadToken
            web.reloadFromOrigin()
        }
        context.coordinator.setState(stateJSON, on: web)
    }

    private var stateJSON: String {
        let obj: [String: Any] = ["busy": busy, "target": runningTarget, "automatic": automatic, "text": statusText]
        guard let data = try? JSONSerialization.data(withJSONObject: obj),
              let json = String(data: data, encoding: .utf8) else { return "{}" }
        return json
    }

    private func load(_ web: WKWebView) {
        web.loadFileURL(root.appendingPathComponent("index.html"), allowingReadAccessTo: root)
    }

    final class Coordinator: NSObject, WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandler {
        var root: URL?
        var lastToken = 0
        var onUpdate: (String) -> Void = { _ in }
        private var lastState = ""
        private let dbQueue = DispatchQueue(label: "local.dailygallery.db")

        /// 실행 상태가 바뀌었을 때만 페이지에 알린다.
        func setState(_ json: String, on web: WKWebView) {
            guard json != lastState else { return }
            lastState = json
            push(to: web)
        }

        private func push(to web: WKWebView) {
            guard !lastState.isEmpty else { return }
            web.evaluateJavaScript("window.onUpdateState && window.onUpdateState(\(lastState))", completionHandler: nil)
        }

        // 페이지를 (다시) 읽으면 현재 상태를 한 번 더 알려준다
        func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
            push(to: webView)
        }

        func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
            guard let body = message.body as? [String: Any], let action = body["action"] as? String else { return }
            if action == "update" {
                if let target = body["target"] as? String, ["youtube", "retry", "rebuild"].contains(target) {
                    onUpdate(target)
                }
                return
            }
            // {action: "watch", id: "<영상ID>", on: true/false}
            guard action == "watch",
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
