import SwiftUI
import AppKit
import UserNotifications

final class AppDelegate: NSObject, NSApplicationDelegate {
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
    // 알림을 눌러 켜진 것이면 다 켜지기 전에 받을 곳을 정해 두어야 어떤 알림이었는지 온다
    func applicationWillFinishLaunching(_ notification: Notification) { UNUserNotificationCenter.current().delegate = Notifier.shared }
    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.activate(ignoringOtherApps: true)
        Notifier.shared.ask()
    }
}

@main enum Start {
    static func main() {
        if CommandLine.arguments.dropFirst().first == "--notify" { NotifyCommand.run() }
        DailyGalleryApp.main()
    }
}

struct DailyGalleryApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) var delegate
    @StateObject private var model = GalleryModel()

    var body: some Scene {
        Window("데일리 갤러리", id: "gallery") {
            MainView().environmentObject(model)
        }
        .defaultSize(width: 1240, height: 840)
        .commands {
            CommandGroup(replacing: .newItem) {
                Button("지금 업데이트") { model.runUpdate() }
                    .keyboardShortcut("u")
                    .disabled(model.isRunning || model.root == nil)
                Button("새로고침") { model.reload() }
                    .keyboardShortcut("r")
            }
            CommandGroup(after: .importExport) {
                Button("채널 목록 편집 (channels.md)") { model.openChannels() }
                Button("갤러리 폴더 열기") { model.openFolder() }
                Button("업데이트 기록 보기") { model.openLog() }
            }
        }
    }
}
