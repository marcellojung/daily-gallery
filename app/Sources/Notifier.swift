import AppKit
import UserNotifications
import WebKit

/// 맥 알림. 스크립트가 앱의 실행 파일을 `--notify`로 부르면(scripts/osdep.py) 창 없이 알림만 띄우고 끝난다.
/// 앱 이름으로 보내야 알림을 눌렀을 때 맥이 데일리 갤러리를 연다. 앱이 꺼져 있어도 보낼 수 있다.
enum NotifyCommand {
    /// 끝날 때 돌려주는 값 (scripts/osdep.py의 _app_notify와 짝)
    static let sent: Int32 = 0, failed: Int32 = 1, notAsked: Int32 = 3, denied: Int32 = 4

    /// 표준입력: {"title", "text", "go"}. go는 누르면 갈 곳 (index.html의 galleryGo)
    static func run() -> Never {
        let data = FileHandle.standardInput.readDataToEndOfFile()
        guard let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any], let text = obj["text"] as? String else { exit(failed) }
        let content = UNMutableNotificationContent()
        content.title = (obj["title"] as? String) ?? "데일리 갤러리"
        content.body = text
        if let go = obj["go"] as? String { content.userInfo = ["go": go] }
        let center = UNUserNotificationCenter.current(), done = DispatchSemaphore(value: 0)
        var code = failed
        center.getNotificationSettings { s in
            // 허용할지 묻는 창은 앱을 켰을 때만 띄운다
            guard s.authorizationStatus != .notDetermined else { code = notAsked; done.signal(); return }
            guard s.authorizationStatus != .denied else { code = denied; done.signal(); return }
            center.add(UNNotificationRequest(identifier: UUID().uuidString, content: content, trigger: nil)) { error in
                code = error == nil ? sent : failed
                done.signal()
            }
        }
        exit(done.wait(timeout: .now() + 10) == .success ? code : failed)
    }
}

/// 누른 알림을 받아 화면을 옮긴다. 앱이 꺼져 있었으면 페이지를 다 읽을 때까지 갈 곳을 들고 있는다.
final class Notifier: NSObject, UNUserNotificationCenterDelegate {
    static let shared = Notifier()
    weak var web: WKWebView?
    /// 페이지를 다 읽어 말을 걸 수 있나 (GalleryWebView의 Coordinator가 알려 준다)
    var ready = false { didSet { if ready { flush() } } }
    private var waiting: String?

    /// 처음 한 번만 맥이 허용할지 묻는다
    func ask() {
        UNUserNotificationCenter.current().requestAuthorization(options: [.alert]) { _, _ in }
    }

    /// 앱을 보고 있을 때도 알림을 보여 준다
    func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification,
                                withCompletionHandler done: @escaping (UNNotificationPresentationOptions) -> Void) { done([.banner, .list]) }

    func userNotificationCenter(_ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse, withCompletionHandler done: @escaping () -> Void) {
        let go = response.notification.request.content.userInfo["go"] as? String
        DispatchQueue.main.async {
            self.open(go)
            done()
        }
    }

    func open(_ go: String?) {
        NSApp.activate(ignoringOtherApps: true)
        if let window = web?.window {
            if window.isMiniaturized { window.deminiaturize(nil) }
            window.makeKeyAndOrderFront(nil)
        }
        waiting = go
        flush()
    }

    /// 갈 곳이 남아 있으면 페이지에 알린다
    private func flush() {
        guard ready, let go = waiting, let web = web else { return }
        web.callAsyncJavaScript("if (!window.galleryGo) return false; window.galleryGo(go); return true", arguments: ["go": go], in: nil, in: .page) { [weak self] result in
            if case .success(let ok) = result, (ok as? Bool) == true, self?.waiting == go { self?.waiting = nil }
        }
    }
}
