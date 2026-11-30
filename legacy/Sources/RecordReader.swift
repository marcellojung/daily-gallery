import Foundation

enum RecordReader {
    static let fractional = ISO8601DateFormatter()
    static let plain = ISO8601DateFormatter()
    static func parseDate(_ text: String) -> Date? {
        fractional.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return fractional.date(from: text) ?? plain.date(from: text)
    }
    static func redact(_ input: String) -> String {
        var s = input
        let patterns: [(String, String)] = [
            (#"(?is)<(environment_context|external_codex_apps_open_page|system_reminder|permissions instructions|user_instructions)[^>]*>.*?</\1>"#, ""),
            (#"\bsk-[A-Za-z0-9_-]{12,}\b"#, "[API 키]"),
            (#"\b(?:ghp_|github_pat_|xox[baprs]-)[A-Za-z0-9_-]+\b"#, "[토큰]"),
            (#"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+"#, "Bearer [토큰]"),
            (#"(?im)(api[_-]?key|password|passwd|secret|access[_-]?token|authorization)\s*[:=]\s*[^\s,;]+"#, "$1=[비공개]"),
            (#"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"#, "[이메일]"),
            (#"/(?:Users|home)/[^\s\"<>]+"#, "[로컬 경로]"),
            (#"\b01[016789][- ]?\d{3,4}[- ]?\d{4}\b"#, "[전화번호]")
        ]
        for (p, replacement) in patterns {
            if let re = try? NSRegularExpression(pattern: p) {
                s = re.stringByReplacingMatches(in: s, range: NSRange(s.startIndex..., in: s), withTemplate: replacement)
            }
        }
        return s.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    // Stream complete lines; a single malformed or oversized event cannot abort the day.
    static func lines(_ url: URL, consume: (Data) -> Bool) throws {
        let handle = try FileHandle(forReadingFrom: url); defer { try? handle.close() }
        var pending = Data(); var dropping = false
        while let chunk = try handle.read(upToCount: 65536), !chunk.isEmpty {
            pending.append(chunk)
            while let newline = pending.firstIndex(of: 10) {
                let line = pending[..<newline]
                if !dropping && line.count <= 4_000_000 && !consume(Data(line)) { return }
                pending.removeSubrange(...newline); dropping = false
            }
            if pending.count > 4_000_000 { pending.removeAll(keepingCapacity: true); dropping = true }
        }
        if !pending.isEmpty && !dropping { _ = consume(pending) }
    }

    static func read(root: URL, date: Date) throws -> DayRecord {
        var isDir: ObjCBool = false
        guard FileManager.default.fileExists(atPath: root.path, isDirectory: &isDir), isDir.boolValue else {
            throw GalleryError.message("Codex 기록 폴더를 찾을 수 없습니다. 설정에서 sessions 폴더를 선택해 주세요.")
        }
        guard FileManager.default.isReadableFile(atPath: root.path) else { throw GalleryError.message("대화 폴더 읽기 권한이 없습니다. 설정에서 폴더를 다시 선택해 주세요.") }
        guard let walker = FileManager.default.enumerator(at: root, includingPropertiesForKeys: [.isRegularFileKey, .contentModificationDateKey], options: [.skipsHiddenFiles]) else {
            throw GalleryError.message("대화 폴더를 읽지 못했습니다.")
        }
        let start = GalleryClock.calendar.startOfDay(for: date)
        let end = GalleryClock.calendar.date(byAdding: .day, value: 1, to: start)!
        var output: [ConversationMessage] = []
        var failures = 0; var readable = 0
        for case let file as URL in walker where file.pathExtension == "jsonl" {
            if let modified = try? file.resourceValues(forKeys: [.contentModificationDateKey]).contentModificationDate, modified < start { continue }
            let session = file.deletingPathExtension().lastPathComponent
            var events: [ConversationMessage] = []; var responses: [ConversationMessage] = []
            do {
                try lines(file) { line in
                    guard let row = (try? JSONSerialization.jsonObject(with: line)) as? [String: Any],
                          let payload = row["payload"] as? [String: Any] else { return true }
                    let type = row["type"] as? String
                    if type == "session_meta" {
                        // Approval reviewers and subagents have synthetic user-role prompts.
                        // They are implementation details, never the human's conversation.
                        let source = payload["source"] as? [String: Any]
                        let threadSource = payload["thread_source"] as? String ?? ""
                        if source?["subagent"] != nil || threadSource.contains("guardian") || threadSource.contains("review") { return false }
                        return true
                    }
                    let subtype = payload["type"] as? String
                    let relevant = (type == "response_item" && subtype == "message" && payload["role"] as? String == "user") ||
                        (type == "event_msg" && (subtype == "user_message" || subtype == "task_complete"))
                    guard relevant, let timestamp = row["timestamp"] as? String,
                          let time = parseDate(timestamp), time >= start, time < end else { return true }
                    if row["type"] as? String == "response_item", payload["type"] as? String == "message",
                       payload["role"] as? String == "user" {
                        let parts = payload["content"] as? [[String: Any]] ?? []
                        let text = parts.filter { $0["type"] as? String == "input_text" || $0["type"] as? String == "text" }
                            .compactMap { $0["text"] as? String }.joined(separator: "\n")
                        let clean = redact(text)
                        if !clean.isEmpty { responses.append(ConversationMessage(role: "user", text: clean, session: session, timestamp: time)) }
                    }
                    if row["type"] as? String == "event_msg" {
                        if payload["type"] as? String == "user_message", let text = payload["message"] as? String {
                            let clean = redact(text)
                            if !clean.isEmpty { events.append(ConversationMessage(role: "user", text: clean, session: session, timestamp: time)) }
                        }
                        if payload["type"] as? String == "task_complete", let text = payload["last_agent_message"] as? String {
                            let clean = redact(text)
                            if !clean.isEmpty { events.append(ConversationMessage(role: "assistant", text: clean, session: session, timestamp: time)) }
                        }
                    }
                    return true
                }
                readable += 1
                output.append(contentsOf: responses.isEmpty ? events : responses + events.filter { $0.role == "assistant" })
            } catch { failures += 1 }
        }
        if failures > 0 && readable == 0 { throw GalleryError.message("대화 파일을 읽지 못했습니다. 폴더 접근 권한을 확인해 주세요.") }
        output.sort { $0.timestamp < $1.timestamp }
        return DayRecord(date: date, messages: output)
    }
}
