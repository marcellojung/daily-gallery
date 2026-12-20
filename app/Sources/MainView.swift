import SwiftUI
import AppKit

struct MainView: View {
    @EnvironmentObject var model: GalleryModel

    var body: some View {
        VStack(spacing: 0) {
            if let root = model.root {
                GalleryWebView(root: root, reloadToken: model.reloadToken,
                               busy: model.busy, runningTarget: model.runningTarget,
                               automatic: model.backgroundRunning, statusText: model.statusText,
                               onUpdate: { model.runUpdate(target: $0) },
                               onSchedule: { model.applyScheduleSettings() })
            } else {
                VStack(spacing: 12) {
                    Text("갤러리 폴더를 찾지 못했어요").font(.title3).bold()
                    Text("~/ai_project/daily-gallery 폴더가 있는지 확인하거나 직접 선택해 주세요.")
                        .foregroundStyle(.secondary)
                    Button("폴더 선택…") { model.chooseFolder() }
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
            Divider()
            StatusBar()
        }
        .frame(minWidth: 900, minHeight: 600)
        .toolbar {
            ToolbarItemGroup(placement: .primaryAction) {
                Button {
                    model.runUpdate()
                } label: {
                    HStack(spacing: 6) {
                        if model.busy {
                            ProgressView().controlSize(.small)
                        } else {
                            Image(systemName: "arrow.triangle.2.circlepath")
                        }
                        Text(model.isRunning ? "업데이트 중…" : model.backgroundRunning ? "자동 업데이트 중…" : "지금 업데이트")
                    }
                }
                .disabled(model.busy || model.root == nil)
                .help(model.busy ? "업데이트가 끝나면 페이지가 자동으로 새로고침돼요." : "최근 24시간 새 영상 확인 → 요약 → 페이지 갱신 (⌘U)")

                Menu {
                    Toggle("매일 \(GalleryModel.scheduleLabelText) 자동 업데이트", isOn: Binding(
                        get: { model.scheduleOn },
                        set: { model.setAutoUpdate($0) }))
                    Divider()
                    Button("채널 목록 편집 (channels.md)") { model.openChannels() }
                    Button("갤러리 폴더 열기") { model.openFolder() }
                    Button("업데이트 기록 보기") { model.openLog() }
                    Divider()
                    Button("오늘 인포그래픽 (Claude에서 열기)") { model.openArtifact() }
                    Button("Claude Code 설치 안내") { model.openClaudeCodeHelp() }
                    Divider()
                    Button("갤러리 폴더 다시 선택…") { model.chooseFolder() }
                } label: {
                    Label("더보기", systemImage: "ellipsis.circle")
                }
            }
        }
    }
}

struct StatusBar: View {
    @EnvironmentObject var model: GalleryModel

    var body: some View {
        HStack(spacing: 14) {
            Text(model.statusText)
                .lineLimit(1)
                .truncationMode(.tail)
            Spacer(minLength: 8)
            if !model.lastUpdateText.isEmpty {
                Text(model.lastUpdateText).foregroundStyle(.secondary)
            }
            badge(model.scheduleOn ? "자동 \(GalleryModel.scheduleLabelText)" : "자동 실행 꺼짐", ok: model.scheduleOn,
                  help: "더보기 메뉴에서 켜고 끌 수 있어요. 맥이 잠자기였다면 깨어난 뒤 놓친 업데이트를 실행해요.")
            badge(model.claudeFound ? "Claude Code 요약" : "Claude Code 없음", ok: model.claudeFound,
                  help: model.claudeFound ? "새 영상을 맥에서 바로 요약해요." : "설치하면 앱에서 바로 요약돼요. 없으면 Claude 예약 작업이 요약해요.")
            badge(model.ytdlpFound ? "자막 사용" : "자막 도구 없음", ok: model.ytdlpFound,
                  help: model.ytdlpFound ? "자막 기반으로 요약해요." : "터미널에서 brew install yt-dlp deno 하면 자막 기반으로 더 정확해져요.")
        }
        .font(.caption)
        .padding(.horizontal, 12)
        .padding(.vertical, 6)
    }

    private func badge(_ title: String, ok: Bool, help: String) -> some View {
        HStack(spacing: 4) {
            Circle().fill(ok ? Color.green : Color.orange).frame(width: 7, height: 7)
            Text(title)
        }
        .help(help)
    }
}
