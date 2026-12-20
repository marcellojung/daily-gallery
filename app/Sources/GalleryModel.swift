import Foundation
import AppKit
import Darwin

/// 갤러리 폴더 위치, '지금 업데이트' 실행, launchd 자동 실행(08:00·16:30) 등록을 맡는다.
final class GalleryModel: ObservableObject {
    static let scheduleLabel = "local.dailygallery.update"
    static let oldLabels = ["local.dailygallery.youtube-fetch"]
    static let artifactURL = URL(string: "https://claude.ai/artifact/PTaDKUVDjL5GvNyN3Qn8Zm")!
    static let claudeCodeHelpURL = URL(string: "https://code.claude.com/docs/en/setup")!
    /// 자동 실행 시각: settings.json의 update_times (관리 탭에서 바꿈). 없으면 08:00 · 16:30
    static var scheduleTimes: [(hour: Int, minute: Int)] {
        let list = (readSettings()["update_times"] as? [String]) ?? ["08:00", "16:30"]
        let times: [(hour: Int, minute: Int)] = list.compactMap { (t: String) -> (hour: Int, minute: Int)? in
            let p = t.split(separator: ":").compactMap { Int($0) }
            guard p.count == 2, (0..<24).contains(p[0]), (0..<60).contains(p[1]) else { return nil }
            return (hour: p[0], minute: p[1])
        }
        return times.isEmpty ? [(8, 0), (16, 30)] : times
    }
    /// settings.json의 auto_update (관리 탭 '자동 수집 켜기'). 없으면 켜짐
    static var autoUpdateSetting: Bool { (readSettings()["auto_update"] as? Bool) ?? true }

    static func settingsURL() -> URL? { locateRoot()?.appendingPathComponent("settings.json") }

    static func readSettings() -> [String: Any] {
        guard let url = settingsURL(), let data = try? Data(contentsOf: url),
              let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return [:] }
        return obj
    }

    /// settings.json의 한 값만 바꿔 쓴다(다른 값은 그대로)
    static func writeSetting(_ key: String, _ value: Any) {
        guard let url = settingsURL() else { return }
        var obj = readSettings()
        obj[key] = value
        if let data = try? JSONSerialization.data(withJSONObject: obj, options: [.prettyPrinted, .sortedKeys]) {
            try? data.write(to: url, options: .atomic)
        }
    }
    static var scheduleLabelText: String {
        scheduleTimes.map { String(format: "%02d:%02d", $0.hour, $0.minute) }.joined(separator: " · ")
    }

    @Published var root: URL?
    @Published var isRunning = false          // 앱에서 누른 '지금 업데이트'
    @Published var backgroundRunning = false  // 예약(자동) 실행이 도는 중
    @Published var runningTarget = ""         // "youtube" | "rebuild" (실행 중인 작업)
    var busy: Bool { isRunning || backgroundRunning }
    @Published var statusText = "준비됨"
    @Published var reloadToken = 0
    @Published var scheduleOn = false
    @Published var claudeFound = false
    @Published var ytdlpFound = false
    @Published var lastUpdateText = ""

    private var process: Process?
    private var watchTimer: Timer?
    private var runningTimer: Timer?
    private var lastDataStamp: Date?

    private var home: String { FileManager.default.homeDirectoryForCurrentUser.path }
    private var agentsDir: URL { FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/LaunchAgents", isDirectory: true) }
    private var agentURL: URL { agentsDir.appendingPathComponent("\(Self.scheduleLabel).plist") }
    private var domain: String { "gui/\(getuid())" }
    private var toolPath: String { "\(home)/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin" }

    init() {
        root = Self.locateRoot()
        refreshEnvironment()
        lastDataStamp = dataStamp()
        // 처음 실행하면 자동 업데이트를 켜 둔다 (끄면 그 선택을 유지)
        if root != nil && !UserDefaults.standard.bool(forKey: "scheduleInitialized") {
            UserDefaults.standard.set(true, forKey: "scheduleInitialized")
            setSchedule(Self.autoUpdateSetting)
        } else if root != nil {
            // 예전에 메뉴로 껐던 선택을 settings.json(관리 탭)으로 옮겨 둔다
            if Self.readSettings()["auto_update"] == nil { Self.writeSetting("auto_update", scheduleOn) }
            // 앱/폴더 위치·관리 탭의 시각이 바뀌었을 수 있으니 다시 등록 (꺼져 있으면 그대로)
            if Self.autoUpdateSetting || scheduleOn { setSchedule(Self.autoUpdateSetting) }
        }
        // 예약 실행이 페이지를 갱신하면 자동으로 새로고침
        watchTimer = Timer.scheduledTimer(withTimeInterval: 30, repeats: true) { [weak self] _ in
            self?.checkForExternalUpdate()
        }
        // 자동 실행 중인지 3초마다 확인 (data/running.json의 pid가 살아 있으면 실행 중)
        runningTimer = Timer.scheduledTimer(withTimeInterval: 3, repeats: true) { [weak self] _ in
            self?.checkBackgroundRun()
        }
        checkBackgroundRun()
    }

    private func checkBackgroundRun() {
        guard let root = root, !isRunning else {
            if backgroundRunning { backgroundRunning = false }
            return
        }
        var running = false
        var target = "youtube"
        if let data = try? Data(contentsOf: root.appendingPathComponent("data/running.json")),
           let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
           let pid = (obj["pid"] as? NSNumber)?.int32Value, pid > 0 {
            running = kill(pid, 0) == 0 || errno == EPERM
            target = (obj["target"] as? String) ?? "youtube"
        }
        if running != backgroundRunning {
            backgroundRunning = running
            runningTarget = running ? target : ""
            if running {
                statusText = "자동 업데이트 실행 중…"
            } else {
                statusText = "자동 업데이트 끝"
                reload()
            }
        }
    }

    // MARK: - 폴더

    static func locateRoot() -> URL? {
        let fm = FileManager.default
        var candidates: [URL] = []
        if let saved = UserDefaults.standard.string(forKey: "galleryRoot") {
            candidates.append(URL(fileURLWithPath: saved, isDirectory: true))
        }
        // <갤러리>/dist/데일리 갤러리.app 위치에서 실행된 경우
        candidates.append(Bundle.main.bundleURL.deletingLastPathComponent().deletingLastPathComponent())
        candidates.append(fm.homeDirectoryForCurrentUser.appendingPathComponent("ai_project/daily-gallery", isDirectory: true))
        return candidates.first { isGalleryFolder($0) }
    }

    static func isGalleryFolder(_ url: URL) -> Bool {
        let fm = FileManager.default
        return fm.fileExists(atPath: url.appendingPathComponent("channels.md").path)
            && fm.fileExists(atPath: url.appendingPathComponent("scripts/update.py").path)
    }

    func chooseFolder() {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.allowsMultipleSelection = false
        panel.message = "channels.md가 들어 있는 데일리 갤러리 폴더를 선택하세요."
        guard panel.runModal() == .OK, let url = panel.url else { return }
        guard Self.isGalleryFolder(url) else {
            statusText = "이 폴더에는 channels.md / scripts/update.py가 없어요."
            return
        }
        UserDefaults.standard.set(url.path, forKey: "galleryRoot")
        root = url
        refreshEnvironment()
        if scheduleOn { setSchedule(true) }
    }

    func openFolder() { if let root = root { NSWorkspace.shared.open(root) } }

    func openChannels() {
        guard let root = root else { return }
        let file = root.appendingPathComponent("channels.md")
        let textEdit = URL(fileURLWithPath: "/System/Applications/TextEdit.app")
        if FileManager.default.fileExists(atPath: textEdit.path) {
            NSWorkspace.shared.open([file], withApplicationAt: textEdit, configuration: NSWorkspace.OpenConfiguration(), completionHandler: nil)
        } else {
            NSWorkspace.shared.open(file)
        }
    }

    func openLog() {
        guard let root = root else { return }
        let fm = FileManager.default
        for name in ["data/app-update.log", "data/fetch.log", "data/schedule.log"] {
            let url = root.appendingPathComponent(name)
            if fm.fileExists(atPath: url.path) { NSWorkspace.shared.open(url); return }
        }
        statusText = "아직 업데이트 기록이 없어요."
    }

    func openArtifact() { NSWorkspace.shared.open(Self.artifactURL) }
    func openClaudeCodeHelp() { NSWorkspace.shared.open(Self.claudeCodeHelpURL) }

    func reload() {
        refreshEnvironment()
        lastDataStamp = dataStamp()
        reloadToken += 1
    }

    // MARK: - 상태

    func refreshEnvironment() {
        let fm = FileManager.default
        claudeFound = ["\(home)/.local/bin/claude", "/opt/homebrew/bin/claude", "/usr/local/bin/claude", "\(home)/.claude/local/claude"]
            .contains { fm.isExecutableFile(atPath: $0) }
        ytdlpFound = ["/opt/homebrew/bin/yt-dlp", "/usr/local/bin/yt-dlp", "\(home)/.local/bin/yt-dlp"]
            .contains { fm.isExecutableFile(atPath: $0) }
        scheduleOn = launchctl(["print", "\(domain)/\(Self.scheduleLabel)"]) == 0
        lastUpdateText = readLastUpdate()
        // pip 등 다른 경로에 설치된 경우: 마지막 업데이트 기록의 yt_dlp 값으로 판단
        if !ytdlpFound, let root = root,
           let data = try? Data(contentsOf: root.appendingPathComponent("data/last_update.json")),
           let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
           let flag = obj["yt_dlp"] as? Bool {
            ytdlpFound = flag
        }
    }

    private func readLastUpdate() -> String {
        guard let root = root,
              let data = try? Data(contentsOf: root.appendingPathComponent("data/last_update.json")),
              let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let ranAt = obj["ran_at"] as? String, ranAt.count >= 16 else { return "" }
        let start = ranAt.index(ranAt.startIndex, offsetBy: 5)
        let end = ranAt.index(ranAt.startIndex, offsetBy: 16)
        let when = String(ranAt[start..<end]).replacingOccurrences(of: "T", with: " ")
        let source = (obj["source"] as? String) == "schedule" ? "자동" : "수동"
        return "마지막 업데이트 \(when) (\(source))"
    }

    private func dataStamp() -> Date? {
        guard let root = root else { return nil }
        let path = root.appendingPathComponent("data/gallery-data.js").path
        return (try? FileManager.default.attributesOfItem(atPath: path))?[.modificationDate] as? Date
    }

    private func checkForExternalUpdate() {
        guard !busy else { return }
        let stamp = dataStamp()
        if stamp != lastDataStamp {
            lastDataStamp = stamp
            refreshEnvironment()
            reloadToken += 1
        }
    }

    // MARK: - 지금 업데이트

    /// target: "youtube" = 새 영상 확인 → 요약 → 페이지 갱신 / "retry" = 실패한 채널만 다시 수집 + 남은 요약
    ///         "rebuild" = 저장된 파일로 페이지·DB만 다시 만들기
    ///         "subs" = 설명 기반 요약의 자막 다시 받기 → 받은 것은 자막 기준으로 다시 요약
    func runUpdate(target: String = "youtube") {
        guard let root = root, !busy, ["youtube", "retry", "rebuild", "subs"].contains(target) else { return }
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        p.arguments = [root.appendingPathComponent("scripts/update.py").path, "--source", "app", "--target", target]
        p.currentDirectoryURL = root
        var env = ProcessInfo.processInfo.environment
        env["PATH"] = toolPath
        env["PYTHONUNBUFFERED"] = "1"
        p.environment = env

        let logURL = root.appendingPathComponent("data/app-update.log")
        try? FileManager.default.createDirectory(at: logURL.deletingLastPathComponent(), withIntermediateDirectories: true)
        if !FileManager.default.fileExists(atPath: logURL.path) {
            FileManager.default.createFile(atPath: logURL.path, contents: nil)
        }
        let logHandle = try? FileHandle(forWritingTo: logURL)
        logHandle?.seekToEndOfFile()

        let pipe = Pipe()
        p.standardOutput = pipe
        p.standardError = pipe
        pipe.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let data = handle.availableData
            if data.isEmpty { return }
            logHandle?.write(data)
            let text = String(decoding: data, as: UTF8.self)
            let lines = text.split(whereSeparator: { $0.isNewline })
                .map { String($0).trimmingCharacters(in: .whitespaces) }
                .filter { !$0.isEmpty }
            guard let last = lines.last else { return }
            let clean = last.replacingOccurrences(of: "^\\[[^\\]]+\\]\\s*", with: "", options: .regularExpression)
            DispatchQueue.main.async { self?.statusText = clean }
        }
        p.terminationHandler = { [weak self] proc in
            let code = proc.terminationStatus
            DispatchQueue.main.async {
                pipe.fileHandleForReading.readabilityHandler = nil
                logHandle?.closeFile()
                guard let self = self else { return }
                self.isRunning = false
                self.runningTarget = ""
                self.process = nil
                if code != 0 && !self.statusText.hasPrefix("⚠") {
                    self.statusText = "⚠ " + self.statusText + " · 더보기 → 업데이트 기록 보기"
                }
                self.reload()
            }
        }
        do {
            let stamp = "\n===== \(Date()) \(target == "rebuild" ? "다시 읽기" : target == "retry" ? "실패한 것 다시 수집" : target == "subs" ? "자막 다시 받기" : "지금 업데이트") =====\n"
            logHandle?.write(Data(stamp.utf8))
            try p.run()
            process = p
            isRunning = true
            runningTarget = target
            statusText = target == "rebuild" ? "저장된 파일 다시 읽는 중…" : target == "retry" ? "실패한 채널 다시 수집 시작…" : target == "subs" ? "자막 다시 받는 중…" : "업데이트 시작…"
        } catch {
            statusText = "실행하지 못했어요: \(error.localizedDescription)"
            logHandle?.closeFile()
        }
    }

    // MARK: - 자동 실행 (launchd)

    /// 메뉴의 '자동 업데이트' 토글: settings.json에도 적어 관리 탭과 맞춘다
    func setAutoUpdate(_ on: Bool) {
        Self.writeSetting("auto_update", on)
        setSchedule(on)
    }

    /// 관리 탭에서 설정을 저장한 뒤: settings.json의 켜짐/시각대로 다시 등록
    func applyScheduleSettings() {
        setSchedule(Self.autoUpdateSetting)
        statusText = scheduleOn ? "자동 수집 시각: \(Self.scheduleLabelText)" : "자동 수집 꺼짐"
    }

    func setSchedule(_ on: Bool) {
        guard let root = root else { return }
        let fm = FileManager.default
        for old in Self.oldLabels {
            launchctl(["bootout", "\(domain)/\(old)"])
            try? fm.removeItem(at: agentsDir.appendingPathComponent("\(old).plist"))
        }
        launchctl(["bootout", "\(domain)/\(Self.scheduleLabel)"])

        if on {
            let log = root.appendingPathComponent("data/schedule.log").path
            let plist: [String: Any] = [
                "Label": Self.scheduleLabel,
                "ProgramArguments": ["/usr/bin/python3", root.appendingPathComponent("scripts/update.py").path, "--source", "schedule"],
                "WorkingDirectory": root.path,
                "EnvironmentVariables": ["PATH": toolPath, "PYTHONUNBUFFERED": "1"],
                // settings.json의 시각(기본 08:00, 16:30)에 실행. 잠자기/전원 꺼짐으로 놓치면 30분 간격 확인에서 따라잡는다
                // (update.py가 이미 처리한 시각이면 바로 끝낸다).
                "StartCalendarInterval": Self.scheduleTimes.map { ["Hour": $0.hour, "Minute": $0.minute] },
                "StartInterval": 1800,
                "RunAtLoad": true,
                "ProcessType": "Background",
                "AssociatedBundleIdentifiers": ["local.dailygallery.app"],
                "StandardOutPath": log,
                "StandardErrorPath": log,
            ]
            do {
                try fm.createDirectory(at: agentsDir, withIntermediateDirectories: true)
                try fm.createDirectory(at: root.appendingPathComponent("data"), withIntermediateDirectories: true)
                let data = try PropertyListSerialization.data(fromPropertyList: plist, format: .xml, options: 0)
                try data.write(to: agentURL, options: .atomic)
                var status = launchctl(["bootstrap", domain, agentURL.path])
                if status != 0 { status = launchctl(["load", "-w", agentURL.path]) }
                if status != 0 {
                    statusText = "자동 실행 등록 실패: 시스템 설정 > 일반 > 로그인 항목에서 백그라운드 실행을 허용해 주세요."
                }
            } catch {
                statusText = "자동 실행 등록 실패: \(error.localizedDescription)"
            }
        } else {
            try? fm.removeItem(at: agentURL)
        }
        scheduleOn = launchctl(["print", "\(domain)/\(Self.scheduleLabel)"]) == 0
    }

    @discardableResult
    private func launchctl(_ arguments: [String]) -> Int32 {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/bin/launchctl")
        p.arguments = arguments
        p.standardOutput = FileHandle.nullDevice
        p.standardError = FileHandle.nullDevice
        do {
            try p.run()
            p.waitUntilExit()
            return p.terminationStatus
        } catch {
            return -1
        }
    }
}
