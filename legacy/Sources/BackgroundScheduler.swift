import Foundation
import Darwin

enum BackgroundScheduler {
    static let label = "local.aidaily.gallery.daily"
    static var agentFile: URL { FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/LaunchAgents/\(label).plist") }
    static var domain: String { "gui/\(getuid())" }
    static var isPreview: Bool { CommandLine.arguments.contains("--data-dir") }
    static func definition(worker: URL, data: URL) -> [String: Any] {
        ["Label": label, "ProgramArguments": [worker.path, "--data-dir", data.path],
         "RunAtLoad": true, "StartInterval": 900, "ThrottleInterval": 60, "ProcessType": "Background",
         "StartCalendarInterval": [["Minute": 0], ["Minute": 15], ["Minute": 30], ["Minute": 45]],
         "AssociatedBundleIdentifiers": ["local.aidaily.gallery"],
         "StandardOutPath": data.appendingPathComponent("daily-worker.log").path,
         "StandardErrorPath": data.appendingPathComponent("daily-worker-error.log").path]
    }
    @discardableResult static func launchctl(_ arguments: [String]) throws -> Int32 {
        let p = Process(); p.executableURL = URL(fileURLWithPath: "/bin/launchctl"); p.arguments = arguments
        p.standardOutput = FileHandle.nullDevice; p.standardError = FileHandle.nullDevice
        try p.run(); p.waitUntilExit(); return p.terminationStatus
    }
    static func install(worker: URL, data: URL = GalleryRepository.directory) throws {
        guard FileManager.default.isExecutableFile(atPath: worker.path) else { throw GalleryError.message("매일 작성 실행 파일을 찾지 못했습니다. 앱을 다시 빌드해 주세요.") }
        try FileManager.default.createDirectory(at: agentFile.deletingLastPathComponent(), withIntermediateDirectories: true)
        try FileManager.default.createDirectory(at: data, withIntermediateDirectories: true)
        // launchd should not depend on an app remaining in a Documents/download folder.
        let tools = data.appendingPathComponent("Tools", isDirectory: true)
        try FileManager.default.createDirectory(at: tools, withIntermediateDirectories: true)
        let installedWorker = tools.appendingPathComponent("GalleryWorker")
        let executable = try Data(contentsOf: worker)
        if (try? Data(contentsOf: installedWorker)) != executable {
            try executable.write(to: installedWorker, options: .atomic)
            try FileManager.default.setAttributes([.posixPermissions: 0o700], ofItemAtPath: installedWorker.path)
        }
        let bytes = try PropertyListSerialization.data(fromPropertyList: definition(worker: installedWorker, data: data), format: .xml, options: 0)
        if (try? Data(contentsOf: agentFile)) == bytes, (try? launchctl(["print", "\(domain)/\(label)"])) == 0 { return }
        _ = try? launchctl(["bootout", "\(domain)/\(label)"])
        try bytes.write(to: agentFile, options: .atomic)
        guard try launchctl(["bootstrap", domain, agentFile.path]) == 0 else {
            throw GalleryError.message("백그라운드 예약을 등록하지 못했습니다. macOS 설정의 로그인 항목 및 확장 프로그램에서 퇴근없는 갤러리의 백그라운드 실행을 확인해 주세요.")
        }
    }
    static func uninstall() throws {
        _ = try? launchctl(["bootout", "\(domain)/\(label)"])
        if FileManager.default.fileExists(atPath: agentFile.path) { try FileManager.default.removeItem(at: agentFile) }
    }
}
