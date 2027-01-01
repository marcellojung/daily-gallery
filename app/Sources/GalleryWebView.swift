import SwiftUI
import WebKit
import AppKit

/// index.html(갤러리 페이지)을 보여주는 웹뷰. 외부 링크는 기본 브라우저로 연다.
/// 페이지 → 앱 (window.webkit.messageHandlers.gallery):
///   {action: "watch", id, on}       '봤어요' 표시 → scripts/db.py로 DB에 저장
///   {action: "like", id, on}        '좋아요' 표시 → scripts/db.py like, 결과는 window.onLikeSaved(id, 성공, on)
///   {action: "update", target}      탭별 업데이트 버튼 → GalleryModel.runUpdate(target:)
///   {action: "note", req, payload}  내 아이디어 추가·수정·삭제 → scripts/db.py note, 결과는 window.onNoteSaved(req, 결과)
///   {action: "leave", req, payload} 플래너 탭 저장({id, data}) → scripts/db.py leave, 결과는 window.onLeaveSaved(req, 결과)
///   {action: "market", req, payload} 투자 탭 시세·관심종목({op: refresh|watch-add|watch-remove}) → scripts/market.py --json,
///                                    결과는 window.onMarketData(req, 결과). 투자 탭이 열려 있는 동안 1분마다 부른다.
///   {action: "admin", req, payload}  관리 탭(상태·설정 저장·로그·바로 실행) → scripts/admin.py --json, 결과는 window.onAdminData(req, 결과)
///   {action: "schedule"}             관리 탭에서 자동 수집 켜짐·시각을 바꾼 뒤 → launchd 다시 등록(GalleryModel.applyScheduleSettings)
/// 앱 → 페이지: window.onUpdateState({busy, target, automatic, text})로 실행 중 상태(스피너)를 알려준다.
struct GalleryWebView: NSViewRepresentable {
    let root: URL
    let reloadToken: Int
    var busy = false
    var runningTarget = ""
    var automatic = false
    var statusText = ""
    var onUpdate: (String) -> Void = { _ in }
    var onSchedule: () -> Void = {}

    func makeCoordinator() -> Coordinator { Coordinator() }

    func makeNSView(context: Context) -> WKWebView {
        let config = WKWebViewConfiguration()
        config.userContentController.add(context.coordinator, name: "gallery")
        // 페이지가 알 수 있게: 이 앱은 파일 고르기 창을 열 수 있음 (내 성과의 엑셀 올리기)
        config.userContentController.addUserScript(WKUserScript(source: "window.GALLERY_APP = {files: true};", injectionTime: .atDocumentStart, forMainFrameOnly: true))
        let web = WKWebView(frame: .zero, configuration: config)
        web.navigationDelegate = context.coordinator
        web.uiDelegate = context.coordinator
        context.coordinator.root = root
        context.coordinator.lastToken = reloadToken
        context.coordinator.onUpdate = onUpdate
        context.coordinator.onSchedule = onSchedule
        context.coordinator.setState(stateJSON, on: web)
        Notifier.shared.web = web
        load(web)
        return web
    }

    func updateNSView(_ web: WKWebView, context: Context) {
        context.coordinator.onUpdate = onUpdate
        context.coordinator.onSchedule = onSchedule
        if context.coordinator.root != root {
            context.coordinator.root = root
            context.coordinator.lastToken = reloadToken
            load(web)
        } else if context.coordinator.lastToken != reloadToken {
            context.coordinator.lastToken = reloadToken
            context.coordinator.reload(web)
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
        var onSchedule: () -> Void = {}
        private var lastState = ""
        private let dbQueue = DispatchQueue(label: "local.dailygallery.db")
        private let marketQueue = DispatchQueue(label: "local.dailygallery.market")
        private let adminQueue = DispatchQueue(label: "local.dailygallery.admin")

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

        func webView(_ webView: WKWebView, didStartProvisionalNavigation navigation: WKNavigation!) { Notifier.shared.ready = false }

        // 페이지를 (다시) 읽으면 현재 상태를 한 번 더 알려준다
        func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
            push(to: webView)
            Notifier.shared.ready = true
            guard cover != nil else { return }
            // 글꼴까지 자리를 잡은 다음에 보여 준다
            webView.callAsyncJavaScript("await Promise.race([document.fonts.ready, new Promise(r => setTimeout(r, 1500))]); await new Promise(r => setTimeout(r, 60))",
                                        arguments: [:], in: nil, in: .page) { [weak self] _ in self?.uncover() }
        }

        func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) { uncover() }
        func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) { uncover() }

        // MARK: 새로 읽기
        // 그냥 다시 열면 잠깐 하얗게 비고, 글꼴이 바뀌며 줄이 어긋나고, 맨 위로 튄다. 다 그려질 때까지 보던 화면을 그림으로 덮어 둔다.

        private var cover: NSImageView?
        private var waiting = false

        /// 업데이트가 끝나 자료가 바뀌었을 때. 창을 열어 두었거나 적는 중이면 끝날 때까지 미룬다 (index.html의 galleryHold)
        func reload(_ web: WKWebView) {
            guard !waiting else { return }
            waiting = true
            ask(web)
        }

        private func ask(_ web: WKWebView) {
            web.evaluateJavaScript("!!(window.galleryHold && window.galleryHold())") { [weak self, weak web] hold, _ in
                guard let self = self, let web = web else { return }
                if (hold as? Bool) == true {
                    DispatchQueue.main.asyncAfter(deadline: .now() + 1) { [weak self, weak web] in if let web = web { self?.ask(web) } }
                    return
                }
                self.waiting = false
                // 보이지 않는 창은 덮을 까닭이 없고, 이미 덮여 있으면 그대로 둔다
                guard self.cover == nil, web.window?.occlusionState.contains(.visible) == true else { web.reload(); return }
                let shot = WKSnapshotConfiguration()
                shot.afterScreenUpdates = false
                web.takeSnapshot(with: shot) { [weak self, weak web] image, _ in
                    guard let web = web else { return }
                    if let image = image { self?.cover(web, with: image) }
                    web.reload()
                }
            }
        }

        private func cover(_ web: WKWebView, with image: NSImage) {
            let view = NSImageView(frame: web.bounds)
            view.image = image
            view.imageScaling = .scaleAxesIndependently
            view.autoresizingMask = [.width, .height]
            web.addSubview(view)
            cover = view
            // 인터넷이 느려 다 읽지 못해도 오래 덮어 두지는 않는다
            DispatchQueue.main.asyncAfter(deadline: .now() + 4) { [weak self, weak view] in if let view = view, self?.cover === view { self?.uncover() } }
        }

        private func uncover() {
            guard let view = cover else { return }
            cover = nil
            NSAnimationContext.runAnimationGroup({ $0.duration = 0.15; view.animator().alphaValue = 0 }, completionHandler: { view.removeFromSuperview() })
        }

        func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
            guard let body = message.body as? [String: Any], let action = body["action"] as? String else { return }
            if action == "update" {
                if let target = body["target"] as? String, ["youtube", "retry", "rebuild", "subs"].contains(target) {
                    onUpdate(target)
                }
                return
            }
            if action == "schedule" {
                onSchedule()
                return
            }
            if action == "market" || action == "admin" {
                guard let req = (body["req"] as? NSNumber)?.intValue,
                      let payload = body["payload"] as? [String: Any],
                      let input = try? JSONSerialization.data(withJSONObject: payload),
                      let root = root else { return }
                weak var web = message.webView
                // 시세 받기·관리 탭 실행은 10~20초 걸릴 수 있어서 DB 저장 줄과 따로 돌린다
                let isMarket = action == "market"
                (isMarket ? marketQueue : adminQueue).async {
                    let (_, out) = Self.runDB(root: root, args: ["--json"], input: input, script: isMarket ? "scripts/market.py" : "scripts/admin.py")
                    var result = "{\"ok\":false,\"error\":\"" + (isMarket ? "시세를 받지 못했어요" : "관리 작업을 하지 못했어요") + "\"}"
                    if let data = out.data(using: .utf8),
                       let obj = try? JSONSerialization.jsonObject(with: data),
                       let clean = try? JSONSerialization.data(withJSONObject: obj),
                       let json = String(data: clean, encoding: .utf8) {
                        result = json
                    }
                    DispatchQueue.main.async {
                        let cb = isMarket ? "onMarketData" : "onAdminData"
                        web?.evaluateJavaScript("window.\(cb) && window.\(cb)(\(req), \(result))", completionHandler: nil)
                    }
                }
                return
            }
            if action == "note" || action == "leave" {
                guard let req = (body["req"] as? NSNumber)?.intValue,
                      let payload = body["payload"] as? [String: Any],
                      let input = try? JSONSerialization.data(withJSONObject: payload),
                      let root = root else { return }
                weak var web = message.webView
                dbQueue.async {
                    let (_, out) = Self.runDB(root: root, args: [action], input: input)
                    // db.py가 돌려준 JSON을 한 번 검사하고 다시 직렬화해서 페이지에 넘긴다
                    var result = "{\"ok\":false,\"error\":\"저장하지 못했어요\"}"
                    if let data = out.data(using: .utf8),
                       let obj = try? JSONSerialization.jsonObject(with: data),
                       let clean = try? JSONSerialization.data(withJSONObject: obj),
                       let json = String(data: clean, encoding: .utf8) {
                        result = json
                    }
                    DispatchQueue.main.async {
                        let cb = action == "note" ? "onNoteSaved" : "onLeaveSaved"
                        web?.evaluateJavaScript("window.\(cb) && window.\(cb)(\(req), \(result))", completionHandler: nil)
                    }
                }
                return
            }
            // {action: "watch", id: "<영상ID>", on: true/false}
            guard action == "watch" || action == "like",
                  let id = body["id"] as? String,
                  id.range(of: "^[A-Za-z0-9_-]{6,80}$", options: .regularExpression) != nil,
                  let root = root else { return }
            let on = (body["on"] as? Bool) ?? false
            weak var web = message.webView
            dbQueue.async {
                let (ok, _) = Self.runDB(root: root, args: [action, id, on ? "on" : "off"])
                let cb = action == "watch" ? "onWatchSaved" : "onLikeSaved"
                DispatchQueue.main.async {
                    web?.evaluateJavaScript("window.\(cb) && window.\(cb)('\(id)', \(ok), \(on))", completionHandler: nil)
                }
            }
        }

        /// scripts/db.py(또는 script) 실행. input은 표준입력으로 넘기고, (성공 여부, 표준출력)을 돌려준다.
        private static func runDB(root: URL, args: [String], input: Data? = nil, script: String = "scripts/db.py") -> (Bool, String) {
            let p = Process()
            p.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
            p.arguments = [root.appendingPathComponent(script).path] + args
            p.currentDirectoryURL = root
            let outPipe = Pipe()
            p.standardOutput = outPipe
            p.standardError = FileHandle.nullDevice
            let inPipe = Pipe()
            p.standardInput = inPipe
            do { try p.run() } catch { return (false, "") }
            if let input = input { inPipe.fileHandleForWriting.write(input) }
            try? inPipe.fileHandleForWriting.close()
            let data = outPipe.fileHandleForReading.readDataToEndOfFile()
            p.waitUntilExit()
            return (p.terminationStatus == 0, String(decoding: data, as: UTF8.self))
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

        // <input type="file">: 파일 고르기 창
        func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters, initiatedByFrame frame: WKFrameInfo,
                     completionHandler: @escaping ([URL]?) -> Void) {
            let panel = NSOpenPanel()
            panel.canChooseFiles = true
            panel.canChooseDirectories = false
            panel.allowsMultipleSelection = parameters.allowsMultipleSelection
            panel.begin { result in completionHandler(result == .OK ? panel.urls : nil) }
        }

        // target="_blank" 링크(유튜브, 새 창 열기)는 기본 브라우저로
        func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                     for navigationAction: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
            if let url = navigationAction.request.url { NSWorkspace.shared.open(url) }
            return nil
        }
    }
}
