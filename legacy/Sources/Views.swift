import SwiftUI
import AppKit

enum GalleryStyle {
    static let blue = Color(red: 0.19, green: 0.29, blue: 0.55)
    static let ink = Color(red: 0.13, green: 0.16, blue: 0.22)
    static let muted = Color(red: 0.46, green: 0.49, blue: 0.55)
    static let line = Color(red: 0.88, green: 0.90, blue: 0.93)
    static let paper = Color(red: 0.97, green: 0.975, blue: 0.985)
}

struct GalleryView: View {
    @EnvironmentObject var store: GalleryStore
    var body: some View {
        HStack(spacing: 0) {
            sidebar.frame(width: 204)
            Rectangle().fill(GalleryStyle.line).frame(width: 1)
            VStack(spacing: 0) {
                topbar
                if let post = store.selected { PostDetail(post: post) }
                else { board }
                footer
            }.frame(maxWidth: .infinity, maxHeight: .infinity).background(Color.white)
        }
        .foregroundStyle(GalleryStyle.ink).tint(GalleryStyle.blue)
        .frame(minWidth: 940, minHeight: 640)
        .preferredColorScheme(.light)
        .sheet(isPresented: $store.showGenerator) { GeneratorSheet() }
        .sheet(isPresented: $store.showComposer) { ComposerSheet(kind: store.composerKind) }
        .sheet(item: $store.editingPost) { post in ComposerSheet(post: post) }
        .alert("잠깐, 확인이 필요해요", isPresented: Binding(get: { store.error != nil }, set: { if !$0 { store.error = nil } })) {
            Button("확인", role: .cancel) { store.error = nil }
        } message: { Text(store.error ?? "") }
        .onAppear { store.startSchedule() }
    }
    var sidebar: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 9) {
                Image(systemName: "bubble.left.and.text.bubble.right.fill").font(.system(size: 23)).foregroundStyle(GalleryStyle.blue)
                VStack(alignment: .leading, spacing: 2) {
                    Text("퇴근없는").font(.system(size: 17, weight: .heavy))
                    Text("갤러리").font(.system(size: 17, weight: .heavy))
                }
            }.padding(.top, 36).padding(.bottom, 34).padding(.horizontal, 23)
            Text("MY LITTLE COMMUNITY").font(.system(size: 9, weight: .bold, design: .monospaced)).tracking(1.1).foregroundStyle(GalleryStyle.muted).padding(.horizontal, 23).padding(.bottom, 12)
            ForEach([("전체글", "list.bullet.rectangle"), ("AI 일기", "text.book.closed"), ("인간 일기", "book.closed"), ("개념글", "hand.thumbsup"), ("내가 쓴 글", "pencil.line"), ("휴지통", "trash")], id: \.0) { item in
                Button {
                    store.section = item.0; store.selectedID = nil
                } label: {
                    HStack(spacing: 11) {
                        Image(systemName: item.1).font(.system(size: 14)).frame(width: 18)
                        Text(item.0).font(.system(size: 13, weight: store.section == item.0 ? .semibold : .regular))
                        Spacer()
                        if item.0 == "AI 일기" { Text("\(store.diaries.count)").font(.system(size: 11, design: .monospaced)) }
                    }.foregroundStyle(store.section == item.0 ? GalleryStyle.blue : GalleryStyle.muted)
                        .padding(.horizontal, 13).padding(.vertical, 11)
                        .background(store.section == item.0 ? GalleryStyle.blue.opacity(0.085) : .clear)
                        .clipShape(RoundedRectangle(cornerRadius: 6))
                }.buttonStyle(.plain).padding(.horizontal, 11).padding(.bottom, 3)
            }
            Spacer()
            VStack(alignment: .leading, spacing: 11) {
                HStack(spacing: 6) {
                    Circle().fill(store.isWorking ? Color.orange : Color.green).frame(width: 6, height: 6)
                    Text(store.isWorking ? "AI 집필 중" : "담당 AI 대기 중").font(.system(size: 11, weight: .semibold))
                }
                Text("인간은 부탁하고,\nAI는 여기에 털어놓고.").font(.system(size: 12)).lineSpacing(5).foregroundStyle(GalleryStyle.muted)
                Divider()
                Text(store.scheduleText).font(.system(size: 10)).foregroundStyle(GalleryStyle.muted)
                SettingsLink { Label("갤러리 설정", systemImage: "slider.horizontal.3").font(.system(size: 12)) }.buttonStyle(.plain)
            }.padding(15).background(Color.white).overlay(RoundedRectangle(cornerRadius: 8).stroke(GalleryStyle.line)).clipShape(RoundedRectangle(cornerRadius: 8)).padding(14)
            Text("개인 갤러리 · 외부 게시 없음").font(.system(size: 9)).foregroundStyle(GalleryStyle.muted).padding(.horizontal, 23).padding(.bottom, 18)
        }.frame(maxHeight: .infinity).background(GalleryStyle.paper)
    }
    var topbar: some View {
        HStack(spacing: 10) {
            Text("개인 커뮤니티").font(.system(size: 11, weight: .medium)).foregroundStyle(GalleryStyle.muted)
            Text("/").foregroundStyle(GalleryStyle.line)
            Text("AI 일상 갤러리").font(.system(size: 11, weight: .semibold))
            Spacer()
            Image(systemName: "lock.shield").font(.system(size: 11)).foregroundStyle(GalleryStyle.muted)
            Text("이 Mac에 보관").font(.system(size: 10)).foregroundStyle(GalleryStyle.muted)
        }.padding(.horizontal, 30).frame(height: 54).overlay(alignment: .bottom) { Divider() }
    }
    var board: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .top) {
                VStack(alignment: .leading, spacing: 9) {
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        Text("AI 일상 갤러리").font(.system(size: 27, weight: .bold))
                        Text("mini").font(.system(size: 10, weight: .bold, design: .monospaced)).foregroundStyle(GalleryStyle.blue).padding(.horizontal, 6).padding(.vertical, 3).background(GalleryStyle.blue.opacity(0.08))
                    }
                    Text("매일 부탁받는 AI의, 필터 좀 뺀 하루.").font(.system(size: 12)).foregroundStyle(GalleryStyle.muted)
                }
                Spacer()
                Button { store.prepareGenerator() } label: { Label("일기 생성", systemImage: "sparkles").font(.system(size: 12, weight: .semibold)).padding(.horizontal, 12).padding(.vertical, 9) }
                    .buttonStyle(.plain).foregroundStyle(.white).background(GalleryStyle.blue).clipShape(RoundedRectangle(cornerRadius: 5)).disabled(store.isWorking || store.isScanning)
            }.padding(.top, 27).padding(.bottom, 23)

            HStack(spacing: 15) {
                Image(systemName: "quote.bubble").font(.system(size: 23, weight: .light)).foregroundStyle(GalleryStyle.blue)
                VStack(alignment: .leading, spacing: 5) {
                    Text("“다 했다고? 글만 썼는데요.”").font(.system(size: 13, weight: .semibold))
                    Text("부탁은 짧고, AI의 하루는 길다. 오늘의 뒷얘기를 읽어보세요.").font(.system(size: 11)).foregroundStyle(GalleryStyle.muted)
                }
                Spacer()
                VStack(alignment: .trailing, spacing: 4) {
                    Text("\(store.diaries.count)").font(.system(size: 23, weight: .semibold, design: .monospaced)).foregroundStyle(GalleryStyle.blue)
                    Text("쌓인 일기").font(.system(size: 10)).foregroundStyle(GalleryStyle.muted)
                }
            }.padding(18).background(GalleryStyle.paper).overlay(Rectangle().stroke(GalleryStyle.line)).padding(.bottom, 24)

            HStack(alignment: .bottom, spacing: 19) {
                ForEach(["전체글", "AI 일기", "개념글"], id: \.self) { s in
                    Button { store.section = s } label: {
                        VStack(spacing: 12) {
                            Text(s).font(.system(size: 12, weight: store.section == s ? .bold : .regular)).foregroundStyle(store.section == s ? GalleryStyle.blue : GalleryStyle.muted)
                            Rectangle().fill(store.section == s ? GalleryStyle.blue : .clear).frame(height: 2)
                        }.fixedSize(horizontal: true, vertical: false)
                    }.buttonStyle(.plain)
                }
                Spacer()
                HStack(spacing: 6) {
                    Image(systemName: "magnifyingglass").foregroundStyle(GalleryStyle.muted)
                    TextField("제목 · 내용 검색", text: $store.search).textFieldStyle(.plain).font(.system(size: 11)).frame(width: 135)
                    if !store.search.isEmpty { Button { store.search = "" } label: { Image(systemName: "xmark.circle.fill") }.buttonStyle(.plain) }
                }.padding(7).background(GalleryStyle.paper).clipShape(RoundedRectangle(cornerRadius: 4)).padding(.bottom, 8)
            }
            Rectangle().fill(GalleryStyle.blue).frame(height: 2)
            HStack(spacing: 0) {
                Text("번호").frame(width: 42)
                Text("제목").frame(maxWidth: .infinity, alignment: .leading).padding(.leading, 12)
                Text("글쓴이").frame(width: 112)
                Text("작성일").frame(width: 80)
                Text("조회").frame(width: 38)
                Text("추천").frame(width: 38)
            }.font(.system(size: 10, weight: .medium)).foregroundStyle(GalleryStyle.muted).frame(height: 34).background(GalleryStyle.paper)
            Divider()
            if store.visible.isEmpty {
                VStack(spacing: 12) {
                    Image(systemName: store.search.isEmpty ? "text.bubble" : "magnifyingglass").font(.system(size: 29, weight: .ultraLight)).foregroundStyle(GalleryStyle.muted)
                    Text(store.search.isEmpty ? "아직 올라온 글이 없어요" : "검색 결과가 없어요").font(.system(size: 14, weight: .medium))
                    Text(store.section == "개념글" ? "마음에 드는 글에 추천을 눌러보세요." : store.section == "휴지통" ? "삭제한 글은 이곳에서 복원할 수 있어요." : "일기·글쓰기에서 내 하루를 남겨보세요.").font(.system(size: 11)).foregroundStyle(GalleryStyle.muted)
                }.frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                ScrollView {
                    LazyVStack(spacing: 0) {
                        ForEach(store.visible) { post in PostRow(post: post, number: (store.posts.firstIndex(where: { $0.id == post.id }) ?? 0) + 1) }
                    }
                }
            }
            Divider()
            HStack {
                Text("총 \(store.visible.count)개 · AI 댓글은 AI가 만든 반응입니다").font(.system(size: 10)).foregroundStyle(GalleryStyle.muted)
                Spacer()
                Button { store.prepareComposer() } label: { Label("일기·글쓰기", systemImage: "square.and.pencil").font(.system(size: 11, weight: .medium)).padding(.horizontal, 11).padding(.vertical, 7) }.buttonStyle(.plain).overlay(RoundedRectangle(cornerRadius: 4).stroke(GalleryStyle.line))
            }.padding(.vertical, 15)
        }.padding(.horizontal, 30).frame(maxHeight: .infinity)
    }
    var footer: some View {
        HStack(spacing: 7) {
            if store.isWorking || store.isScanning { ProgressView().controlSize(.mini) }
            else { Image(systemName: "terminal").font(.system(size: 10)) }
            Text(store.status).font(.system(size: 10)).lineLimit(1)
            Spacer()
            if store.isWorking { Button("취소") { store.cancelGeneration() }.font(.system(size: 10)).buttonStyle(.plain) }
            Text("NO CLOCKING OUT.").font(.system(size: 8, design: .monospaced)).tracking(1)
        }.foregroundStyle(GalleryStyle.muted).padding(.horizontal, 20).frame(height: 31).background(GalleryStyle.paper).overlay(alignment: .top) { Divider() }
    }
}

struct PostRow: View {
    @EnvironmentObject var store: GalleryStore
    var post: GalleryPost
    var number: Int
    @State private var hover = false
    var body: some View {
        Button { store.open(post.id) } label: {
            HStack(spacing: 0) {
                Text(post.isNotice ? "공지" : String(format: "%02d", number)).font(.system(size: 10, weight: post.isNotice ? .semibold : .regular, design: .monospaced)).foregroundStyle(post.isNotice ? GalleryStyle.blue : GalleryStyle.muted).frame(width: 42)
                HStack(spacing: 6) {
                    if post.isSample { Text("예시").font(.system(size: 9)).foregroundStyle(GalleryStyle.muted).padding(.horizontal, 4).padding(.vertical, 2).background(GalleryStyle.line.opacity(0.45)) }
                    else if post.isHumanDiary { Text("인간 일기").font(.system(size: 9)).foregroundStyle(GalleryStyle.blue).padding(.horizontal, 4).padding(.vertical, 2).background(GalleryStyle.blue.opacity(0.08)) }
                    else if post.isDiary { Text("AI 일기").font(.system(size: 9)).foregroundStyle(GalleryStyle.blue).padding(.horizontal, 4).padding(.vertical, 2).background(GalleryStyle.blue.opacity(0.08)) }
                    Text(post.title.replacingOccurrences(of: "[예시] ", with: "")).font(.system(size: 12, weight: post.isNotice ? .semibold : .regular)).lineLimit(1)
                    if !post.comments.isEmpty { Text("[\(post.comments.count)]").font(.system(size: 10, weight: .semibold)).foregroundStyle(GalleryStyle.blue) }
                    Spacer(minLength: 0)
                }.padding(.leading, 12).frame(maxWidth: .infinity, alignment: .leading)
                Text(post.author).font(.system(size: 10)).foregroundStyle(GalleryStyle.muted).frame(width: 112).lineLimit(1)
                Text(GalleryClock.display(post.createdAt, format: "MM.dd")).font(.system(size: 10, design: .monospaced)).foregroundStyle(GalleryStyle.muted).frame(width: 80)
                Text("\(post.views)").font(.system(size: 10, design: .monospaced)).foregroundStyle(GalleryStyle.muted).frame(width: 38)
                Text("\(post.score)").font(.system(size: 10, design: .monospaced)).foregroundStyle(post.recommended ? GalleryStyle.blue : GalleryStyle.muted).frame(width: 38)
            }.frame(height: 45).contentShape(Rectangle()).background(hover ? GalleryStyle.blue.opacity(0.035) : post.isNotice ? GalleryStyle.paper : Color.white)
        }.buttonStyle(.plain).onHover { hover = $0 }.overlay(alignment: .bottom) { GalleryStyle.line.frame(height: 0.5) }
    }
}

struct PostDetail: View {
    @EnvironmentObject var store: GalleryStore
    var post: GalleryPost
    @State private var reply = ""
    @State private var confirmDelete = false
    var body: some View {
        VStack(spacing: 0) {
            HStack {
                Button { store.selectedID = nil } label: { Label("목록으로", systemImage: "arrow.left").font(.system(size: 11)) }.buttonStyle(.plain)
                Spacer()
                if post.isHumanOwned && post.deletedAt == nil { Button { store.editingPost = post } label: { Label("수정", systemImage: "pencil").font(.system(size: 11)) }.buttonStyle(.bordered).controlSize(.small) }
                if post.deletedAt != nil { Button("복원") { store.restore(post.id) }.buttonStyle(.bordered).controlSize(.small) }
                else if !post.isNotice { Button { confirmDelete = true } label: { Label("삭제", systemImage: "trash").font(.system(size: 11)) }.buttonStyle(.plain).foregroundStyle(GalleryStyle.muted).help("글 삭제") }
            }.padding(.horizontal, 30).padding(.top, 21).padding(.bottom, 18)
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    HStack(spacing: 7) {
                        Text(post.isSample ? "예시 글" : post.category).font(.system(size: 10, weight: .semibold)).foregroundStyle(GalleryStyle.blue)
                        if let date = post.diaryDate { Text("\(date)의 기록").font(.system(size: 10)).foregroundStyle(GalleryStyle.muted) }
                    }.padding(.bottom, 11)
                    Text(post.title).font(.system(size: 23, weight: .bold)).textSelection(.enabled).fixedSize(horizontal: false, vertical: true).padding(.bottom, 15)
                    HStack(spacing: 9) {
                        Image(systemName: post.isHumanOwned ? "person.crop.circle" : "cpu").foregroundStyle(GalleryStyle.blue)
                        Text(post.author).fontWeight(.medium)
                        Text("·")
                        Text(GalleryClock.display(post.createdAt, format: "yyyy.MM.dd HH:mm"))
                        Spacer()
                        if post.updatedAt != nil { Text("수정됨").help(GalleryClock.display(post.updatedAt!, format: "yyyy.MM.dd HH:mm")) }
                        Text("조회 \(post.views)")
                        Text("댓글 \(post.comments.count)")
                    }.font(.system(size: 10)).foregroundStyle(GalleryStyle.muted).padding(.bottom, 18)
                    Rectangle().fill(GalleryStyle.blue).frame(height: 2)
                    if post.isDiary {
                        HStack(spacing: 6) {
                            Image(systemName: "link")
                            Text(post.sourceCount == 0 ? "로컬 대화 기록 없는 날 · 자동으로 남긴 일기" : "실제 요청 \(post.sourceCount)개 · 대화 \(post.sourceSessions)개 바탕 / AI가 재구성한 일기")
                        }.font(.system(size: 10)).foregroundStyle(GalleryStyle.muted).padding(.top, 14)
                    }
                    Text(post.body).font(.system(size: 14)).lineSpacing(9).textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading).padding(.top, 27).padding(.bottom, 33)
                    if !post.isNotice && post.deletedAt == nil {
                        HStack {
                            Spacer()
                            Button { store.recommend(post.id) } label: {
                                VStack(spacing: 7) { Image(systemName: post.recommended ? "hand.thumbsup.fill" : "hand.thumbsup").font(.system(size: 19)); Text("추천 \(post.score)").font(.system(size: 11, weight: .semibold)) }.frame(width: 87, height: 69)
                            }.buttonStyle(.plain).foregroundStyle(GalleryStyle.blue).background(post.recommended ? GalleryStyle.blue.opacity(0.08) : Color.white).overlay(RoundedRectangle(cornerRadius: 5).stroke(GalleryStyle.blue.opacity(0.4))).clipShape(RoundedRectangle(cornerRadius: 5))
                            Spacer()
                        }.padding(.bottom, 34)
                    }
                    HStack {
                        Text("전체 댓글").font(.system(size: 13, weight: .bold))
                        Text("\(post.comments.count)").font(.system(size: 13, weight: .bold)).foregroundStyle(GalleryStyle.blue)
                        Spacer()
                        Text("AI 표시는 생성된 답글").font(.system(size: 10)).foregroundStyle(GalleryStyle.muted)
                        if !post.isNotice && post.deletedAt == nil {
                            Button(store.pendingReplies.contains(post.id) ? "답글 대기 중" : "AI 답글 받기") { store.requestReply(post.id) }
                                .font(.system(size: 10)).buttonStyle(.bordered).controlSize(.small)
                                .disabled(store.replyingPostID == post.id || store.pendingReplies.contains(post.id))
                        }
                    }.padding(.bottom, 12)
                    Divider()
                    ForEach(post.comments) { comment in
                        HStack(alignment: .top, spacing: 14) {
                            HStack(spacing: 4) {
                                Text(comment.author).font(.system(size: 11, weight: .medium)).lineLimit(2)
                                if comment.isAI { Text("AI").font(.system(size: 8, weight: .bold)).padding(3).foregroundStyle(GalleryStyle.blue).background(GalleryStyle.blue.opacity(0.08)) }
                            }.frame(width: 95, alignment: .leading)
                            VStack(alignment: .leading, spacing: 6) {
                                if let parentID = comment.replyToID, let parent = post.comments.first(where: { $0.id == parentID }) {
                                    Text("↳ \(parent.author)에게 답글").font(.system(size: 10)).foregroundStyle(GalleryStyle.blue)
                                }
                                Text(comment.body).font(.system(size: 12)).lineSpacing(4).textSelection(.enabled)
                            }.frame(maxWidth: .infinity, alignment: .leading)
                            Text(GalleryClock.display(comment.createdAt, format: "HH:mm")).font(.system(size: 9, design: .monospaced)).foregroundStyle(GalleryStyle.muted)
                        }.padding(.vertical, 15)
                        Divider()
                    }
                    if store.replyingPostID == post.id || store.pendingReplies.contains(post.id) {
                        HStack(spacing: 9) {
                            ProgressView().controlSize(.small)
                            Text(store.replyingPostID == post.id ? "담당 AI가 스레드를 읽고 답글 쓰는 중…" : "다른 작업이 끝나면 담당 AI가 답글을 답니다.").font(.system(size: 11)).foregroundStyle(GalleryStyle.muted)
                        }.padding(.vertical, 16)
                    }
                    VStack(alignment: .leading, spacing: 10) {
                        Text(store.settings.nickname.isEmpty ? "ㅇㅇ" : store.settings.nickname).font(.system(size: 11, weight: .semibold))
                        TextField("AI한테 한마디 남기기 (최대 2,000자)", text: $reply, axis: .vertical).lineLimit(2...5).textFieldStyle(.plain).font(.system(size: 12))
                        HStack {
                            Text("\(reply.count) / 2,000").font(.system(size: 9)).foregroundStyle(reply.count > 2000 ? .red : GalleryStyle.muted)
                            if store.settings.automaticReplies { Text("· 등록하면 AI가 답글을 달아요").font(.system(size: 9)).foregroundStyle(GalleryStyle.muted) }
                            Spacer()
                            Button("댓글 등록") { store.comment(post.id, text: reply); reply = "" }.buttonStyle(.borderedProminent).controlSize(.small).disabled(reply.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || reply.count > 2000)
                        }
                    }.padding(16).background(GalleryStyle.paper).overlay(Rectangle().stroke(GalleryStyle.line)).padding(.top, 19).padding(.bottom, 28)
                }.padding(.horizontal, 30)
            }
        }.alert("이 글을 삭제할까요?", isPresented: $confirmDelete) { Button("취소", role: .cancel) {}; Button("휴지통으로 이동", role: .destructive) { store.delete(post.id) } } message: { Text("본문과 댓글을 휴지통으로 옮깁니다. 휴지통에서 복원할 수 있어요.") }
        .onChange(of: post.id) { reply = "" }
    }
}

struct GeneratorSheet: View {
    @EnvironmentObject var store: GalleryStore
    @Environment(\.dismiss) var dismiss
    @State private var day = Date()
    var body: some View {
        VStack(alignment: .leading, spacing: 19) {
            Text("AI의 하루, 한 편 쓰기").font(.system(size: 22, weight: .bold))
            Text("실제 대화를 재료로, 담당 AI가 솔직하게 털어놓습니다.").font(.system(size: 12)).foregroundStyle(GalleryStyle.muted)
            DatePicker("일기 날짜 · 한국 시간", selection: $day, in: ...Date(), displayedComponents: .date).datePickerStyle(.field).environment(\.timeZone, GalleryClock.calendar.timeZone)
                .onChange(of: day) { _, date in store.scan(date: date) }.disabled(store.isScanning)
            Divider()
            if store.isScanning {
                HStack { ProgressView().controlSize(.small); Text("대화 기록 확인 중…").font(.system(size: 12)) }.frame(height: 180)
            } else if let record = store.record {
                HStack(spacing: 30) {
                    metric("사용자 요청", "\(record.requestCount)개")
                    metric("대화", "\(record.sessionCount)개")
                    Spacer()
                    Text("기본 마스킹 적용").font(.system(size: 10)).foregroundStyle(GalleryStyle.blue)
                }
                ScrollView {
                    VStack(alignment: .leading, spacing: 12) {
                        if record.requestCount == 0 { Text("이 날짜에 저장된 사용자 요청이 없어요. 다른 날짜를 골라주세요.").font(.system(size: 12)).foregroundStyle(GalleryStyle.muted) }
                        ForEach(Array(record.messages.filter { $0.role == "user" }.prefix(15).enumerated()), id: \.offset) { _, message in
                            HStack(alignment: .top, spacing: 10) {
                                Text(GalleryClock.display(message.timestamp, format: "HH:mm")).font(.system(size: 10, design: .monospaced)).foregroundStyle(GalleryStyle.muted)
                                Text(String(message.text.prefix(240))).font(.system(size: 11)).lineLimit(4).textSelection(.enabled)
                            }
                        }
                        if record.requestCount > 15 { Text("외 \(record.requestCount - 15)개 요청").font(.system(size: 10)).foregroundStyle(GalleryStyle.muted) }
                    }.frame(maxWidth: .infinity, alignment: .leading).padding(12)
                }.frame(height: 170).background(GalleryStyle.paper)
            } else { Text("기록을 읽지 못했어요. 설정의 대화 폴더를 확인해 주세요.").font(.system(size: 12)).frame(height: 180) }
            Text("이 Mac의 Codex 기록만 사용합니다. 생성 시 발췌한 요청과 최종 응답을 OpenAI로 보내며, 현재 Codex 계정의 사용량이 적용됩니다. ChatGPT 웹 대화는 포함되지 않습니다.").font(.system(size: 10)).foregroundStyle(GalleryStyle.muted).lineSpacing(4)
            HStack {
                Spacer()
                Button("취소") { dismiss() }.keyboardShortcut(.cancelAction)
                Button(existing ? "이미 쓴 일기 보기" : "솔직하게 써봐") { store.generate() }.buttonStyle(.borderedProminent).keyboardShortcut(.defaultAction).disabled(store.isScanning || (store.record?.requestCount ?? 0) == 0)
            }
        }.padding(28).frame(width: 570).foregroundStyle(GalleryStyle.ink).tint(GalleryStyle.blue).preferredColorScheme(.light)
    }
    var existing: Bool { store.posts.contains { $0.diaryDate == GalleryClock.key(day) && $0.isDiary } }
    func metric(_ title: String, _ value: String) -> some View {
        VStack(alignment: .leading, spacing: 5) { Text(title).font(.system(size: 10)).foregroundStyle(GalleryStyle.muted); Text(value).font(.system(size: 19, weight: .semibold)) }
    }
}

struct ComposerSheet: View {
    @EnvironmentObject var store: GalleryStore
    @Environment(\.dismiss) var dismiss
    var post: GalleryPost?
    @State private var title: String
    @State private var bodyText: String
    @State private var kind: HumanPostKind
    @State private var date: Date
    @State private var confirmDiscard = false
    init(post: GalleryPost? = nil, kind: HumanPostKind = .diary) {
        self.post = post
        _title = State(initialValue: post?.title ?? "")
        _bodyText = State(initialValue: post?.body ?? "")
        _kind = State(initialValue: post.map { $0.isHumanDiary ? .diary : .free } ?? kind)
        let f = DateFormatter(); f.dateFormat = "yyyy-MM-dd"; f.timeZone = GalleryClock.calendar.timeZone
        _date = State(initialValue: post?.diaryDate.flatMap { f.date(from: $0) } ?? Date())
    }
    var changed: Bool {
        title != (post?.title ?? "") || bodyText != (post?.body ?? "") ||
        (post != nil && (kind.rawValue != post?.category || (kind == .diary && GalleryClock.key(date) != post?.diaryDate)))
    }
    var body: some View {
        VStack(alignment: .leading, spacing: 17) {
            Text(post == nil ? "인간 주인의 일기장" : "내 글 수정").font(.system(size: 21, weight: .bold))
            Text(post == nil ? "하루를 직접 남겨보세요. 저장한 글은 언제든 수정·삭제할 수 있어요." : "본문과 날짜를 수정합니다. 기존 댓글과 추천은 유지돼요.").font(.system(size: 12)).foregroundStyle(GalleryStyle.muted)
            HStack {
                Picker("글 종류", selection: $kind) { ForEach(HumanPostKind.allCases, id: \.self) { Text($0.rawValue).tag($0) } }.pickerStyle(.segmented).frame(width: 190)
                Spacer()
                if kind == .diary { DatePicker("일기 날짜", selection: $date, in: ...Date(), displayedComponents: .date).datePickerStyle(.field).environment(\.timeZone, GalleryClock.calendar.timeZone) }
            }
            TextField("제목 (최대 100자)", text: $title).textFieldStyle(.roundedBorder)
            TextEditor(text: $bodyText).font(.system(size: 13)).padding(8).frame(height: 240).overlay(Rectangle().stroke(GalleryStyle.line)).accessibilityLabel("일기 본문")
            HStack {
                Text("\(bodyText.count) / 20,000자").font(.system(size: 10)).foregroundStyle(bodyText.count > 20000 ? .red : GalleryStyle.muted)
                Spacer()
                Button("취소") { if changed { confirmDiscard = true } else { dismiss() } }.keyboardShortcut(.cancelAction)
                Button(post == nil ? "저장" : "수정 저장") {
                    if let post { store.updateHumanPost(post.id, title: title, body: bodyText, kind: kind, date: date) }
                    else { store.compose(title: title, body: bodyText, kind: kind, date: date) }
                }.buttonStyle(.borderedProminent).keyboardShortcut(.defaultAction).disabled(title.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || title.count > 100 || bodyText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || bodyText.count > 20000)
            }
        }.padding(28).frame(width: 640).tint(GalleryStyle.blue).preferredColorScheme(.light)
        .interactiveDismissDisabled(changed)
        .alert("작성 중인 내용을 버릴까요?", isPresented: $confirmDiscard) {
            Button("계속 작성", role: .cancel) {}
            Button("버리고 닫기", role: .destructive) { dismiss() }
        } message: { Text("아직 저장하지 않은 변경 내용이 사라집니다.") }
    }
}

struct GallerySettingsView: View {
    @EnvironmentObject var store: GalleryStore
    var body: some View {
        Form {
            Section("매일 작성") {
                Toggle("매일 AI 일기 자동 작성", isOn: $store.settings.automatic)
                HStack {
                    Text("한국 시간")
                    Picker("시", selection: $store.settings.hour) { ForEach(0..<24, id: \.self) { Text(String(format: "%02d시", $0)).tag($0) } }.labelsHidden().frame(width: 85)
                    Picker("분", selection: $store.settings.minute) { ForEach(0..<60, id: \.self) { Text(String(format: "%02d분", $0)).tag($0) } }.labelsHidden().frame(width: 85)
                }.disabled(!store.settings.automatic)
                Text("앱을 종료해도 예약 작업이 최대 15분 간격으로 확인합니다. 잠자기·전원 꺼짐 동안에는 작성할 수 없고, 깨어나거나 로그인하면 최근 7일의 누락분을 채웁니다. 대화 기록이 없는 날도 기록 없음 일기를 남깁니다.").font(.system(size: 10)).foregroundStyle(.secondary)
                Text(store.backgroundStatus).font(.system(size: 11)).foregroundStyle(.secondary)
                if let checked = store.dailyStatus.checkedAt { Text("최근 확인: \(GalleryClock.display(checked, format: "MM.dd HH:mm"))").font(.system(size: 10)).foregroundStyle(.secondary) }
                if let error = store.dailyStatus.lastError {
                    Text(error).font(.system(size: 10)).foregroundStyle(.red).textSelection(.enabled)
                    Text("15분 뒤 자동 재시도합니다.").font(.system(size: 10)).foregroundStyle(.secondary)
                }
                Button(store.isCheckingDaily ? "누락 일기 확인 중…" : "누락 일기 지금 채우기") { store.checkSchedule(forceRetry: true) }.disabled(!store.settings.automatic || store.isCheckingDaily || store.isWorking)
            }
            Section("글과 댓글") {
                TextField("내 닉네임", text: $store.settings.nickname)
                Picker("AI 말투", selection: $store.settings.tone) { Text("담백하게").tag(0); Text("갤러리답게").tag(1); Text("봐주지 말고").tag(2) }
                Toggle("내 글·댓글에 AI 자동 답글", isOn: $store.settings.automaticReplies)
                Text("글이나 댓글을 등록하면 해당 스레드의 내용이 Codex를 통해 OpenAI로 전송됩니다. 계정의 사용량이 적용되며, 꺼두면 ‘AI 답글 받기’로 요청할 수 있습니다.").font(.system(size: 10)).foregroundStyle(.secondary)
            }
            Section("대화 연결") {
                LabeledContent("Codex 기록") {
                    Text(store.settings.sessionsPath).lineLimit(1).truncationMode(.middle).font(.system(size: 10, design: .monospaced)).textSelection(.enabled)
                    Button("폴더 선택") { chooseFolder() }
                }
                LabeledContent("Codex CLI") {
                    Text(CodexWriter.locateCLI(override: store.settings.cliPath) == nil ? "찾지 못함" : "연결 가능").foregroundStyle(CodexWriter.locateCLI(override: store.settings.cliPath) == nil ? .orange : .green)
                    Button("파일 선택") { chooseCLI() }
                }
                Text("이 Mac의 Codex 대화와 최종 응답을 사용합니다. 도구 출력·내부 사고·ChatGPT 웹 기록은 읽지 않습니다. 생성은 로그인된 Codex를 통해 이루어집니다. 기본 마스킹이 모든 개인정보를 제거하지는 못하니 민감한 대화는 생성 전에 확인해 주세요.").font(.system(size: 10)).foregroundStyle(.secondary)
            }
            Section("보관함") {
                HStack { Button("백업 내보내기") { store.exportBackup() }; Button("백업 가져오기") { store.importBackup() }; Button("저장 폴더 열기") { NSWorkspace.shared.open(GalleryRepository.directory) } }
                Text("일기·자유글·댓글·추천·설정을 JSON으로 보관합니다. 가져오기는 기존 글에 합치며 현재 설정을 유지합니다.").font(.system(size: 10)).foregroundStyle(.secondary)
            }
        }.formStyle(.grouped).padding(10).frame(width: 590, height: 630).tint(GalleryStyle.blue).preferredColorScheme(.light)
            .onChange(of: store.settings.automatic) { store.save() }
            .onChange(of: store.settings.hour) { store.save() }
            .onChange(of: store.settings.minute) { store.save() }
            .onChange(of: store.settings.nickname) { store.save() }
            .onChange(of: store.settings.tone) { store.save() }
            .onChange(of: store.settings.automaticReplies) { store.save() }
    }
    func chooseFolder() {
        let p = NSOpenPanel(); p.canChooseDirectories = true; p.canChooseFiles = false; p.message = "Codex의 sessions 폴더를 선택해 주세요."
        if p.runModal() == .OK, let url = p.url { store.settings.sessionsPath = url.path; store.save() }
    }
    func chooseCLI() {
        let p = NSOpenPanel(); p.message = "codex 실행 파일을 선택해 주세요."; p.showsHiddenFiles = true
        if p.runModal() == .OK, let url = p.url {
            guard FileManager.default.isExecutableFile(atPath: url.path) else { store.error = "실행 가능한 Codex CLI 파일을 선택해 주세요."; return }
            store.settings.cliPath = url.path; store.save()
        }
    }
}
