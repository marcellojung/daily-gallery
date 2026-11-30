import SwiftUI
import AppKit

@MainActor final class GalleryStore: ObservableObject {
    @Published var posts: [GalleryPost] = []
    @Published var settings = GallerySettings()
    @Published var selectedID: UUID?
    @Published var section = "전체글"
    @Published var search = ""
    @Published var isScanning = false
    @Published var isGenerating = false
    @Published var replyingPostID: UUID?
    @Published var pendingReplies: [UUID] = []
    @Published var record: DayRecord?
    @Published var generationDate = Date()
    @Published var showGenerator = false
    @Published var showComposer = false
    @Published var editingPost: GalleryPost?
    @Published var composerKind: HumanPostKind = .diary
    @Published var error: String?
    @Published var status = "오늘도 AI는 퇴근 못 함"
    @Published var dailyStatus = DailyRunStatus.load()
    @Published var backgroundStatus = "예약 확인 중"
    @Published var isCheckingDaily = false
    private var writable = true
    private var timer: Timer?
    private var writer: CodexWriter?
    private var baseline: GalleryArchive?
    private var refreshTimer: Timer?
    private let worker = DispatchQueue(label: "ai-gallery.work", qos: .userInitiated)

    init() {
        do {
            let archive = try GalleryRepository.load(); posts = archive.posts; settings = archive.settings
            baseline = archive
            if let notice = SampleContent.posts().first, let i = posts.firstIndex(where: { $0.isNotice && $0.author == "운영 AI" }), posts[i].body != notice.body {
                posts[i].body = notice.body
                save()
            }
        } catch {
            writable = false
            self.error = "저장 파일을 읽지 못했습니다. 원본을 보호하기 위해 쓰기를 중단했습니다. 파일 메뉴에서 보관 폴더를 확인해 주세요.\n\(error.localizedDescription)"
        }
    }
    var archive: GalleryArchive { GalleryArchive(posts: posts, settings: settings) }
    var selected: GalleryPost? { posts.first { $0.id == selectedID } }
    var isWorking: Bool { isGenerating || replyingPostID != nil }
    var diaries: [GalleryPost] { posts.filter(\.isDiary) }
    var visible: [GalleryPost] {
        posts.filter { p in
            guard section == "휴지통" ? p.deletedAt != nil : p.deletedAt == nil else { return false }
            let sectionMatch: Bool
            switch section {
            case "AI 일기": sectionMatch = p.isDiary
            case "개념글": sectionMatch = p.recommended
            case "인간 일기": sectionMatch = p.isHumanDiary
            case "내가 쓴 글": sectionMatch = p.isHumanOwned
            default: sectionMatch = true
            }
            return sectionMatch && (search.isEmpty || p.title.localizedCaseInsensitiveContains(search) || p.body.localizedCaseInsensitiveContains(search))
        }.sorted { a, b in a.isNotice != b.isNotice ? a.isNotice : a.createdAt > b.createdAt }
    }
    var scheduleText: String { settings.automatic ? String(format: "매일 %02d:%02d · 한국 시간", settings.hour, settings.minute) : "자동 작성 꺼짐" }
    @discardableResult func save() -> Bool {
        guard writable else { error = "보관함 읽기 오류를 먼저 해결해 주세요. 작성 내용은 아직 저장되지 않았습니다."; return false }
        do {
            let previous = baseline
            let merged = try GalleryRepository.commit(archive, baseline: baseline ?? archive)
            posts = merged.posts; settings = merged.settings; baseline = merged
            if previous?.settings.automatic != settings.automatic { configureBackground() }
            return true
        }
        catch { self.error = "저장하지 못했습니다. 작성 내용을 복사하거나 백업해 주세요.\n\(error.localizedDescription)"; return false }
    }
    func open(_ id: UUID) {
        selectedID = id
        if let i = posts.firstIndex(where: { $0.id == id }) { posts[i].views += 1; save() }
    }
    func recommend(_ id: UUID) {
        guard let i = posts.firstIndex(where: { $0.id == id }) else { return }
        posts[i].recommended.toggle(); save()
    }
    func comment(_ id: UUID, text: String) {
        let body = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !body.isEmpty, body.count <= 2000, let i = posts.firstIndex(where: { $0.id == id && $0.deletedAt == nil }) else { return }
        posts[i].comments.append(GalleryComment(author: settings.nickname.isEmpty ? "ㅇㅇ" : String(settings.nickname.prefix(24)), body: body)); save()
        if settings.automaticReplies { requestReply(id) }
    }
    func prepareComposer(kind: HumanPostKind = .diary) {
        composerKind = kind; showComposer = true
    }
    func compose(title: String, body: String, kind: HumanPostKind, date: Date) {
        do {
            let p = try GalleryPost.human(title: title, body: body, kind: kind, date: date, author: settings.nickname)
            posts.insert(p, at: 0)
            guard save() else { posts.removeAll { $0.id == p.id }; return }
            section = "내가 쓴 글"; search = ""; selectedID = p.id; showComposer = false
            status = kind == .diary ? "인간 주인 일기 저장 완료" : "내 글 저장 완료"
            if settings.automaticReplies { requestReply(p.id) }
        } catch { self.error = error.localizedDescription }
    }
    func updateHumanPost(_ id: UUID, title: String, body: String, kind: HumanPostKind, date: Date) {
        guard let i = posts.firstIndex(where: { $0.id == id }) else { error = "수정할 글을 찾을 수 없습니다."; return }
        do {
            let original = posts[i]
            try posts[i].editHuman(title: title, body: body, kind: kind, date: date)
            guard save() else { if let position = posts.firstIndex(where: { $0.id == id }) { posts[position] = original }; return }
            editingPost = nil; status = "내 글 수정 저장 완료"
        } catch { self.error = error.localizedDescription }
    }
    func delete(_ id: UUID) {
        guard let i = posts.firstIndex(where: { $0.id == id && !$0.isNotice }) else { return }
        posts[i].deletedAt = Date(); pendingReplies.removeAll { $0 == id }
        if save() { selectedID = nil; status = "휴지통으로 이동했습니다. 휴지통에서 복원할 수 있어요." }
    }
    func restore(_ id: UUID) {
        guard let i = posts.firstIndex(where: { $0.id == id && $0.deletedAt != nil }) else { return }
        let humanOwned = posts[i].isHumanOwned
        posts[i].deletedAt = nil
        if save() { status = "글과 댓글을 복원했습니다"; section = humanOwned ? "내가 쓴 글" : "전체글" }
    }
    func scan(date: Date, automatic: Bool = false) {
        guard !isWorking && !isScanning else { return }
        record = nil; generationDate = date; isScanning = true
        let path = settings.sessionsPath
        status = "대화 기록 확인 중…"
        worker.async {
            let result = Result { try RecordReader.read(root: URL(fileURLWithPath: path), date: date) }
            DispatchQueue.main.async {
                self.isScanning = false
                switch result {
                case .success(let day):
                    self.record = day; self.status = "\(GalleryClock.key(date)) · 요청 \(day.requestCount)개 확인"
                    if automatic && self.settings.automatic && day.requestCount > 0 { self.generate() }
                case .failure(let e):
                    self.status = "기록을 확인하지 못했어요"
                    if !automatic { self.error = e.localizedDescription }
                }
                self.startNextReply()
            }
        }
    }
    func prepareGenerator() {
        guard !isWorking && !isScanning else { return }
        showGenerator = true; scan(date: Date())
    }
    func generate() {
        guard writable, !isWorking, !isScanning, let day = record, day.requestCount > 0 else { return }
        let key = GalleryClock.key(day.date)
        if let existing = posts.first(where: { $0.diaryDate == key && $0.isDiary }) {
            showGenerator = false; section = "전체글"; search = ""; open(existing.id); return
        }
        isGenerating = true; showGenerator = false; status = "AI가 \(GalleryClock.display(day.date, format: "M월 d일")) 일기를 쓰는 중…"
        let generator = CodexWriter(); writer = generator; let config = settings
        worker.async {
            let result = Result { () throws -> GalleryPost in
                try GalleryRepository.withLock("diary-\(key)") {
                    if let existing = try GalleryRepository.load().posts.first(where: { $0.isDiary && $0.diaryDate == key }) { return existing }
                    let output = try generator.generate(record: day, settings: config)
                    let post = GalleryPost(title: RecordReader.redact(output.title), body: RecordReader.redact(output.body), category: "일기", author: "이 계정 담당 AI", diaryDate: key, sourceCount: day.requestCount, sourceSessions: day.sessionCount, comments: output.comments.map { GalleryComment(author: String(RecordReader.redact($0.author).prefix(24)), body: RecordReader.redact($0.body), isAI: true) })
                    _ = try GalleryRepository.transaction { current in
                        if !current.posts.contains(where: { $0.isDiary && $0.diaryDate == key }) { current.posts.insert(post, at: 0) }
                    }
                    return post
                }!
            }
            DispatchQueue.main.async {
                self.isGenerating = false; self.writer = nil
                switch result {
                case .success(let post):
                    self.refreshFromDisk(); self.selectedID = post.id; self.section = "전체글"; self.search = ""
                    self.status = "\(key) 일기 등록 완료"
                case .failure(let e): self.status = "일기를 등록하지 못했어요"; self.error = e.localizedDescription
                }
                self.startNextReply()
            }
        }
    }
    func cancelGeneration() { pendingReplies.removeAll(); writer?.cancel() }
    func requestReply(_ id: UUID) {
        guard writable, posts.contains(where: { $0.id == id && $0.deletedAt == nil }) else { return }
        if !pendingReplies.contains(id) { pendingReplies.append(id) }
        startNextReply()
    }
    private func startNextReply() {
        guard !isWorking, !isScanning, !isCheckingDaily, !pendingReplies.isEmpty else { return }
        let id = pendingReplies.removeFirst()
        guard let post = posts.first(where: { $0.id == id && $0.deletedAt == nil }) else { startNextReply(); return }
        replyingPostID = id; status = "담당 AI가 답글을 쓰는 중…"
        let generator = CodexWriter(); writer = generator; let config = settings
        let target = post.comments.last(where: { !$0.isAI })?.id
        worker.async {
            let result = Result { try generator.reply(post: post, settings: config) }
            DispatchQueue.main.async {
                self.replyingPostID = nil; self.writer = nil
                switch result {
                case .success(let answer):
                    if let i = self.posts.firstIndex(where: { $0.id == id && $0.deletedAt == nil && $0.updatedAt == post.updatedAt }) {
                        self.posts[i].comments.append(GalleryComment(author: "담당 AI", body: RecordReader.redact(answer.body), isAI: true, replyToID: target))
                        self.status = "AI 답글 등록 완료"; self.save()
                    }
                case .failure(let e):
                    self.status = "AI 답글을 등록하지 못했어요"; self.error = e.localizedDescription
                }
                self.startNextReply()
            }
        }
    }
    func startSchedule() {
        guard timer == nil else { return }
        configureBackground()
        timer = Timer.scheduledTimer(withTimeInterval: 60, repeats: true) { _ in
            Task { @MainActor in self.checkSchedule() }
        }
        refreshTimer = Timer.scheduledTimer(withTimeInterval: 10, repeats: true) { _ in
            Task { @MainActor in self.refreshFromDisk() }
        }
        // Wait until the window has appeared before checking missed days.
        DispatchQueue.main.asyncAfter(deadline: .now() + 3) { self.checkSchedule() }
    }
    func configureBackground() {
        guard !BackgroundScheduler.isPreview else { backgroundStatus = "테스트 보관함 · 백그라운드 등록 안 함"; return }
        do {
            if settings.automatic {
                let worker = Bundle.main.bundleURL.appendingPathComponent("Contents/MacOS/GalleryWorker")
                try BackgroundScheduler.install(worker: worker)
                backgroundStatus = "앱을 종료해도 자동 작성 · 최대 15분 간격"
            } else { try BackgroundScheduler.uninstall(); backgroundStatus = "자동 작성 꺼짐" }
        } catch { backgroundStatus = error.localizedDescription }
    }
    func refreshFromDisk() {
        dailyStatus = DailyRunStatus.load()
        guard let latest = try? GalleryRepository.load(), let base = baseline else { return }
        // Never overwrite unsaved local changes. Editor drafts live in their own sheet state.
        guard posts == base.posts && settings == base.settings else { return }
        if posts != latest.posts { posts = latest.posts }
        if settings != latest.settings { settings = latest.settings }
        baseline = latest
        if let id = selectedID, !posts.contains(where: { $0.id == id }) { selectedID = nil }
    }
    func checkSchedule(now: Date = Date(), forceRetry: Bool = false) {
        guard settings.automatic, writable, !isWorking, !isScanning, !isCheckingDaily, !showGenerator, !showComposer, editingPost == nil else { return }
        isCheckingDaily = true
        worker.async {
            let result = Result { try DailyEngine.run(now: now, forceRetry: forceRetry) }
            DispatchQueue.main.async {
                self.isCheckingDaily = false; self.refreshFromDisk()
                switch result {
                case .success(let report):
                    self.dailyStatus = report
                    if !report.generatedDates.isEmpty { self.status = "누락 일기 \(report.generatedDates.count)일분 작성 완료" }
                    if report.lastError != nil { self.status = "자동 작성 실패 · 설정에서 원인 확인 / 15분 뒤 재시도" }
                case .failure(let e): self.backgroundStatus = "자동 작성 오류: \(e.localizedDescription)"
                }
                self.startNextReply()
            }
        }
    }
    func exportBackup() {
        let panel = NSSavePanel(); panel.nameFieldStringValue = "퇴근없는갤러리-\(GalleryClock.key(Date())).json"; panel.allowedContentTypes = [.json]
        guard panel.runModal() == .OK, let url = panel.url else { return }
        do { let e = JSONEncoder(); e.outputFormatting = [.prettyPrinted, .sortedKeys]; try e.encode(archive).write(to: url, options: .atomic) }
        catch { self.error = "내보내지 못했습니다: \(error.localizedDescription)" }
    }
    func importBackup() {
        let panel = NSOpenPanel(); panel.allowedContentTypes = [.json]; panel.allowsMultipleSelection = false
        guard panel.runModal() == .OK, let url = panel.url else { return }
        do {
            let bytes = try Data(contentsOf: url)
            guard bytes.count <= 50_000_000 else { throw GalleryError.message("50MB 이하의 백업을 선택해 주세요.") }
            let archive = try GalleryRepository.decode(bytes)
            var ids = Set(posts.map(\.id)); var dates = Set(diaries.compactMap(\.diaryDate))
            for p in archive.posts {
                guard !p.isNotice, !ids.contains(p.id), !p.isDiary || !dates.contains(p.diaryDate!) else { continue }
                posts.append(p); ids.insert(p.id); if p.isDiary, let date = p.diaryDate { dates.insert(date) }
            }
            save(); status = "백업 글을 합쳤습니다"
        } catch { self.error = "백업을 가져오지 못했습니다: \(error.localizedDescription)" }
    }
}
