import Foundation
import Darwin

@main struct GalleryWorkerMain {
    static func main() {
        do {
            if CommandLine.arguments.contains("--install-agent") {
                let ownPath = URL(fileURLWithPath: CommandLine.arguments[0]).standardizedFileURL
                try BackgroundScheduler.install(worker: ownPath)
                print("Daily background schedule installed"); return
            }
            if CommandLine.arguments.contains("--remove-agent") { try BackgroundScheduler.uninstall(); return }
            let status = try DailyEngine.run(forceRetry: CommandLine.arguments.contains("--retry-now"))
            print("Daily check complete: \(status.generatedDates.count) published")
            if let error = status.lastError { fputs("\(error)\n", stderr); exit(1) }
        } catch { fputs("\(error.localizedDescription)\n", stderr); exit(1) }
    }
}
