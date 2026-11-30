import Foundation
import Darwin

enum GalleryRepository {
    static var directory: URL {
        if let i = CommandLine.arguments.firstIndex(of: "--data-dir"), CommandLine.arguments.count > i + 1 {
            return URL(fileURLWithPath: CommandLine.arguments[i + 1], isDirectory: true)
        }
        return FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0].appendingPathComponent("AIDailyGallery", isDirectory: true)
    }
    static var file: URL { directory.appendingPathComponent("gallery.json") }
    static func decode(_ data: Data) throws -> GalleryArchive {
        let archive = try JSONDecoder().decode(GalleryArchive.self, from: data)
        guard archive.version == 1, archive.posts.count <= 10000,
              (0...23).contains(archive.settings.hour), (0...59).contains(archive.settings.minute),
              (0...2).contains(archive.settings.tone),
              archive.posts.allSatisfy({ $0.title.count <= 500 && $0.body.count <= 100000 && $0.comments.count <= 10000 }) else {
            throw GalleryError.message("지원하지 않거나 손상된 백업 파일입니다.")
        }
        return archive
    }
    static func load(at root: URL = directory) throws -> GalleryArchive {
        let file = root.appendingPathComponent("gallery.json")
        if !FileManager.default.fileExists(atPath: file.path) {
            return GalleryArchive(posts: SampleContent.posts(), settings: GallerySettings())
        }
        return try decode(Data(contentsOf: file))
    }
    static func save(_ archive: GalleryArchive, at root: URL = directory) throws {
        _ = try withLock("archive", at: root) { try write(archive, at: root) }
    }
    private static func write(_ archive: GalleryArchive, at root: URL) throws {
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        let file = root.appendingPathComponent("gallery.json")
        let encoder = JSONEncoder(); encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        try encoder.encode(archive).write(to: file, options: [.atomic, .completeFileProtectionUnlessOpen])
        try FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: file.path)
    }
    static func withLock<T>(_ name: String, at root: URL = directory, nonBlocking: Bool = false, body: () throws -> T) throws -> T? {
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        let descriptor = Darwin.open(root.appendingPathComponent(".\(name).lock").path, O_CREAT | O_RDWR, 0o600)
        guard descriptor >= 0 else { throw GalleryError.message("저장 잠금 파일을 열지 못했습니다.") }
        defer { Darwin.close(descriptor) }
        if flock(descriptor, LOCK_EX | (nonBlocking ? LOCK_NB : 0)) != 0 {
            if nonBlocking && (errno == EWOULDBLOCK || errno == EAGAIN) { return nil }
            throw GalleryError.message("보관함 잠금을 얻지 못했습니다.")
        }
        defer { flock(descriptor, LOCK_UN) }
        return try body()
    }
    static func transaction(at root: URL = directory, _ mutation: (inout GalleryArchive) throws -> Void) throws -> GalleryArchive {
        try withLock("archive", at: root) {
            var archive = try load(at: root)
            try mutation(&archive); try write(archive, at: root)
            return archive
        }!
    }
    // Merge only the GUI's changes. A worker may have published while the user was typing.
    static func commit(_ local: GalleryArchive, baseline: GalleryArchive, at root: URL = directory) throws -> GalleryArchive {
        try transaction(at: root) { remote in
            let baseIDs = Set(baseline.posts.map(\.id)), localIDs = Set(local.posts.map(\.id))
            remote.posts.removeAll { baseIDs.contains($0.id) && !localIDs.contains($0.id) }
            for post in local.posts {
                guard let base = baseline.posts.first(where: { $0.id == post.id }) else {
                    if !remote.posts.contains(where: { $0.id == post.id || (post.isDiary && $0.isDiary && $0.diaryDate == post.diaryDate) }) { remote.posts.insert(post, at: 0) }
                    continue
                }
                guard post != base, let i = remote.posts.firstIndex(where: { $0.id == post.id }) else { continue }
                if post.title != base.title { remote.posts[i].title = post.title }
                if post.body != base.body { remote.posts[i].body = post.body }
                if post.category != base.category { remote.posts[i].category = post.category }
                if post.diaryDate != base.diaryDate { remote.posts[i].diaryDate = post.diaryDate }
                if post.owner != base.owner { remote.posts[i].owner = post.owner }
                if post.updatedAt != base.updatedAt { remote.posts[i].updatedAt = post.updatedAt }
                if post.deletedAt != base.deletedAt { remote.posts[i].deletedAt = post.deletedAt }
                if post.recommended != base.recommended { remote.posts[i].recommended = post.recommended }
                remote.posts[i].views += max(0, post.views - base.views)
                let commentIDs = Set(remote.posts[i].comments.map(\.id))
                remote.posts[i].comments.append(contentsOf: post.comments.filter { !commentIDs.contains($0.id) })
            }
            let a = local.settings, b = baseline.settings
            if a.automatic != b.automatic { remote.settings.automatic = a.automatic }
            if a.hour != b.hour { remote.settings.hour = a.hour }
            if a.minute != b.minute { remote.settings.minute = a.minute }
            if a.nickname != b.nickname { remote.settings.nickname = a.nickname }
            if a.tone != b.tone { remote.settings.tone = a.tone }
            if a.sessionsPath != b.sessionsPath { remote.settings.sessionsPath = a.sessionsPath }
            if a.cliPath != b.cliPath { remote.settings.cliPath = a.cliPath }
            if a.automaticReplies != b.automaticReplies { remote.settings.automaticReplies = a.automaticReplies }
        }
    }
}
