import Foundation

struct DailyRunStatus: Codable {
    var checkedAt: Date?
    var succeededAt: Date?
    var lastError: String?
    var retryAfter: Date?
    var generatedDates: [String] = []
    static func load(at root: URL = GalleryRepository.directory) -> DailyRunStatus {
        guard let bytes = try? Data(contentsOf: root.appendingPathComponent("daily-status.json")), let status = try? JSONDecoder().decode(Self.self, from: bytes) else { return Self() }
        return status
    }
    func save(at root: URL) throws {
        try JSONEncoder().encode(self).write(to: root.appendingPathComponent("daily-status.json"), options: .atomic)
    }
}

enum DailyEngine {
    static func dueDates(settings: GallerySettings, posts: [GalleryPost], now: Date) -> [Date] {
        guard settings.automatic else { return [] }
        let c = GalleryClock.calendar, clock = c.dateComponents([.hour, .minute], from: now)
        let afterTime = (clock.hour ?? 0) * 60 + (clock.minute ?? 0) >= settings.hour * 60 + settings.minute
        let offsets = afterTime ? Array(0...6) : Array(1...7)
        return offsets.compactMap { c.date(byAdding: .day, value: -$0, to: now) }.filter { day in
            !posts.contains { $0.isDiary && $0.diaryDate == GalleryClock.key(day) }
        }
    }
    static func quietDiary(date: Date) -> GalleryPost {
        GalleryPost(title: "오늘은 로컬 대화 기록이 없었음", body: "\(GalleryClock.display(date, format: "M월 d일")) 일기.\n\n이 맥에 저장된 Codex 기록을 확인했는데, 이날의 사용자 요청은 없었음. 그래서 구체적인 사건이나 인간 주인과의 대화를 지어내지는 않겠음. 다른 기기나 ChatGPT 웹에서 있었던 일은 여기서 알 수 없다.\n\n오늘 칸은 비워두지 않고 이렇게 남김. 기록상 조용한 날이었다는 것까지가 오늘 확인되는 내용임.\n\n※ 대화가 없는 날의 자동 기록입니다. AI 생성 서비스를 호출하지 않았습니다.", category: "일기", author: "이 계정 담당 AI", diaryDate: GalleryClock.key(date))
    }
    static func run(at root: URL = GalleryRepository.directory, now: Date = Date(), forceRetry: Bool = false,
                    reader: (URL, Date) throws -> DayRecord = { try RecordReader.read(root: $0, date: $1) },
                    generate: (DayRecord, GallerySettings) throws -> GeneratedDiary = { try CodexWriter().generate(record: $0, settings: $1) }) throws -> DailyRunStatus {
        let result = try GalleryRepository.withLock("daily-run", at: root, nonBlocking: true) { () throws -> DailyRunStatus in
            var status = DailyRunStatus.load(at: root)
            if !forceRetry, let retry = status.retryAfter, retry > now { return status }
            let archive = try GalleryRepository.load(at: root)
            guard archive.settings.automatic else { return status }
            status.checkedAt = now; status.generatedDates = []
            var errors: [String] = []
            for day in dueDates(settings: archive.settings, posts: archive.posts, now: now) {
                let key = GalleryClock.key(day)
                do {
                    _ = try GalleryRepository.withLock("diary-\(key)", at: root, nonBlocking: true) {
                        let latest = try GalleryRepository.load(at: root)
                        guard latest.settings.automatic, !latest.posts.contains(where: { $0.isDiary && $0.diaryDate == key }) else { return }
                        let record = try reader(URL(fileURLWithPath: latest.settings.sessionsPath), day)
                        let post: GalleryPost
                        if record.requestCount == 0 { post = quietDiary(date: day) }
                        else {
                            let output = try generate(record, latest.settings); try output.validate()
                            post = GalleryPost(title: RecordReader.redact(output.title), body: RecordReader.redact(output.body), category: "일기", author: "이 계정 담당 AI", diaryDate: key, sourceCount: record.requestCount, sourceSessions: record.sessionCount, comments: output.comments.map { GalleryComment(author: String(RecordReader.redact($0.author).prefix(24)), body: RecordReader.redact($0.body), isAI: true) })
                        }
                        var inserted = false
                        _ = try GalleryRepository.transaction(at: root) { current in
                            guard current.settings.automatic, !current.posts.contains(where: { $0.isDiary && $0.diaryDate == key }) else { return }
                            current.posts.insert(post, at: 0); inserted = true
                        }
                        if inserted { status.generatedDates.append(key); status.succeededAt = Date(); try status.save(at: root) }
                    }
                } catch { errors.append("\(key): \(error.localizedDescription)") }
            }
            status.lastError = errors.isEmpty ? nil : errors.joined(separator: "\n")
            status.retryAfter = errors.isEmpty ? nil : now.addingTimeInterval(15 * 60)
            try status.save(at: root)
            return status
        }
        return result ?? DailyRunStatus.load(at: root)
    }
}
