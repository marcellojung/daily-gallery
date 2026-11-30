import SwiftUI
import AppKit

final class GalleryDelegate: NSObject, NSApplicationDelegate {
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }
    func applicationDidFinishLaunching(_ notification: Notification) { NSApp.activate(ignoringOtherApps: true) }
}

@main struct DailyGalleryApp: App {
    @NSApplicationDelegateAdaptor(GalleryDelegate.self) var delegate
    @StateObject private var store = GalleryStore()
    @Environment(\.openWindow) private var openWindow
    var body: some Scene {
        Window("퇴근없는 갤러리", id: "gallery") {
            GalleryView().environmentObject(store)
        }.defaultSize(width: 1160, height: 780)
            .commands {
                CommandGroup(replacing: .newItem) {
                    Button("인간 주인 일기 쓰기") { store.prepareComposer() }.keyboardShortcut("n")
                    Button("AI 일기 생성") { store.prepareGenerator() }.keyboardShortcut("g", modifiers: [.command, .shift]).disabled(store.isWorking || store.isScanning)
                }
                CommandGroup(after: .importExport) {
                    Button("백업 내보내기…") { store.exportBackup() }
                    Button("백업 가져오기…") { store.importBackup() }
                    Button("저장 폴더 열기") { NSWorkspace.shared.open(GalleryRepository.directory) }
                }
            }
        Settings { GallerySettingsView().environmentObject(store) }
        MenuBarExtra("퇴근없는 갤러리", systemImage: "bubble.left.and.text.bubble.right") {
            Text(store.isWorking ? "AI가 일기를 쓰는 중…" : "퇴근없는 갤러리")
            Button("갤러리 열기") { openWindow(id: "gallery"); NSApp.activate(ignoringOtherApps: true) }
            Button("AI 일기 생성") { openWindow(id: "gallery"); NSApp.activate(ignoringOtherApps: true); store.prepareGenerator() }.disabled(store.isWorking || store.isScanning)
            Divider()
            Text(store.scheduleText)
            Toggle("매일 자동 작성", isOn: $store.settings.automatic).onChange(of: store.settings.automatic) { store.save() }
            Divider()
            Button("종료") { store.cancelGeneration(); NSApplication.shared.terminate(nil) }.keyboardShortcut("q")
        }
    }
}
