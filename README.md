# 데일리 갤러리 · 투자 아이디어 노트

예전 '퇴근없는 갤러리'(Codex 일기장)를 투자 아이디어 수집용으로 바꾼 버전입니다. 이 폴더의 맥 앱 `데일리 갤러리`로 보거나, `index.html`을 브라우저로 열어도 됩니다.

## 탭 구성

| 탭 | 내용 |
|---|---|
| 시황 인포그래픽 | 매일 아침 Claude가 만드는 투자시황 인포그래픽을 날짜별로 보관 (`infographics/YYYY-MM-DD.html`) |
| 유튜브·블로그 | 구독 채널의 새 영상과 구독 블로그(`blogs.md`, 네이버 블로그)의 새 글 요약을 한곳에. 전체/유튜브/블로그·채널 필터, 채널 필터·검색·태그 클릭, '봤어요' 표시와 '안 본 것'만 보기 |
| 데이터 표 | 날마다 누적되는 영상 DB를 표로 보기. 날짜별 현황(영상 수·본 수), 채널·시청 상태·날짜 필터, 열 클릭 정렬, 체크박스로 봤음 표시 |
| 내 아이디어 | 시황·유튜브 요약을 보다가 **＋ 아이디어**(오른쪽 아래 버튼, 카드·인포그래픽 위 버튼)나 체크포인트 옆 **＋ 담기**로 적어 둔 아이디어 모음. 진행 중/완료 체크, 고치기·삭제, 출처로 바로 이동, 출처별 보기·검색. 요약에서 자동으로 뽑은 체크포인트는 아래에 접어 둠 |

## 맥 앱

`앱 만들기.command`를 더블클릭하면 `dist/데일리 갤러리.app`을 빌드하고 실행합니다(Apple Command Line Tools만 필요).

- **탭별 업데이트 버튼** (각 탭 맨 위, 앱에서만 보임): 실행 중에는 버튼에 스피너가 돌고 다른 버튼은 잠깁니다.
  - 유튜브 요약: **새 영상 확인·요약** — 툴바의 '지금 업데이트'와 같음(새 영상 수집 → 요약 → 모든 탭 갱신)
  - 시황 인포그래픽 / 데이터 표: **다시 읽기** — 영상 확인 없이 저장된 파일로 DB와 페이지만 다시 만듦(몇 초, `update.py --target rebuild`)
  - 인포그래픽 자체는 Claude 예약 작업이 가져오므로 앱에서 새로 받아올 수는 없어요.
- **수집·요약 실패 시**: 유튜브 요약 탭 위에 실패한 채널·영상과 이유(인터넷 끊김, 429 등)가 나오고 **실패한 것 다시 수집** 버튼이 생겨요(`update.py --target retry`: 실패한 채널만 다시 수집 + 남은 요약 처리).
  - 자동 업데이트는 채널 수집이 실패하면 30분 간격으로 3번까지 알아서 다시 시도해요.
  - 다시 성공하면 마지막으로 성공한 시각 이후 영상을 따라잡아요(최대 7일, `data/channel_state.json`).
  - 요약에 실패한 영상은 대기열에 남아 다음 업데이트(또는 다시 수집)에서 다시 요약해요.
- **지금 업데이트**(⌘U): 최근 24시간 새 영상 확인 → 요약 → 페이지 갱신. 실행 중에는 버튼에 스피너가 돌고(자동 실행 중일 때도 표시), 끝나면 페이지가 새로고침됩니다.
- **더보기**: 자동 업데이트 켜기/끄기, channels.md 편집, 폴더 열기, 업데이트 기록, 오늘 인포그래픽(Claude) 열기
- 아래 상태줄: 마지막 업데이트 시각, 자동 실행, Claude Code, 자막 도구(yt-dlp) 여부

## 자동으로 돌아가는 순서 (한국시간)

| 시각 | 무엇이 | 하는 일 |
|---|---|---|
| 06:50 | Claude 예약 작업 '매일 아침 투자시황 인포그래픽' (기존) | 인포그래픽 아티팩트를 오늘 내용으로 갱신 |
| 08:00 · 16:30 | 맥 launchd (`local.dailygallery.update`, 앱이 등록) | `scripts/update.py`: 최근 24시간 새 영상 수집 → Claude Code(`claude -p`)로 요약 → 페이지 갱신. 잠자기·전원 꺼짐으로 놓치면 30분 간격 확인에서 따라잡음 |
| 07:52 · 19:52 | Claude 예약 작업 '데일리 갤러리 인포그래픽 보관' | 그날 인포그래픽을 `infographics/날짜.html`로 저장. 맥에 Claude Code가 없어 남은 요약 대기분이 있으면 대신 요약 |

자막: `brew install yt-dlp deno`를 설치하면 영상에서 실제로 말한 내용(자막)으로 요약합니다. 설명만으로 만든 최근 3일 요약도 업데이트 때 자막 기반으로 다시 만듭니다(한 번에 6개씩).

요약은 맥의 Claude Code로 합니다(Pro/Max 구독 로그인). 설치 후 터미널에서 `claude`를 한 번 실행해 로그인하세요. Claude Code가 없으면 영상은 '요약 대기'로 남고 Claude 예약 작업이 처리합니다.

## 데이터베이스 (data/gallery.db)

업데이트(`build.py`)할 때마다 요약 파일과 인포그래픽을 SQLite DB에 누적합니다. 파일이 지워져도 DB 행은 남고, '봤어요' 표시는 DB에만 저장돼 다시 빌드해도 유지됩니다.

| 표 | 내용 |
|---|---|
| `videos` | 영상 1개당 1행: 날짜·채널·제목·주소·요약 출처·한줄 요약·요약 본문·태그·아이디어·`watched`/`watched_at` |
| `video_tags`, `video_ideas` | 종목·키워드, 투자 아이디어 (영상별) |
| `infographics` | 날짜별 시황 인포그래픽 |
| `daily_summary` (뷰) | 날짜별 영상 수·요약 수·본 수 |
| `notes` | 내 아이디어: 내용·출처(영상/인포그래픽/메모)·담아온 문장·완료 여부. 바뀔 때마다 `notes/ideas.md`로도 옮겨 적음(git 백업) |

```sh
python3 scripts/db.py stats                  # 날짜별 누적 현황
python3 scripts/db.py watch <영상ID> on|off   # 봤음 표시/해제
python3 scripts/db.py csv                    # data/videos.csv로 내보내기 (엑셀용)
```

앱에서 누른 '봤어요'는 DB에 바로 저장됩니다. `index.html`을 브라우저로 열었을 때는 그 브라우저에만 저장돼요. DB Browser for SQLite 같은 도구로 `data/gallery.db`를 직접 열어볼 수도 있습니다.

## 블로그 추가

`blogs.md`에 한 줄 추가: `- 표시이름 | https://blog.naver.com/블로그아이디`
새 글은 RSS로 확인하고 본문을 가져와 요약해요(본문을 못 가져오면 RSS 요약문으로). 유튜브와 같은 대기열·요약 폴더·DB를 쓰고, 글 ID는 `nb-블로그아이디-글번호`예요.

## 채널 추가

`channels.md`에 한 줄 추가: `- 표시이름 | https://www.youtube.com/@핸들 |`
채널ID는 비워둬도 첫 수집 때 자동으로 찾습니다. 쇼츠는 기본으로 제외합니다.

## 폴더 구조

```
channels.md                  구독 채널 목록 (직접 편집)
index.html                   갤러리 페이지
infographics/YYYY-MM-DD.html 날짜별 시황 인포그래픽 스냅샷
youtube/queue/<id>.json      요약 대기 영상 (요약되면 자동 정리)
youtube/summaries/<날짜>/<id>.md  영상 요약 (직접 메모를 덧붙여도 됨)
data/                        수집 기록·로그·페이지 데이터 (gallery-data.js)
data/gallery.db              누적 데이터베이스 (영상·인포그래픽·봤음 표시)
scripts/                     update.py(전체), fetch_youtube.py, summarize_local.py, build.py, db.py
app/                         맥 앱 소스 (SwiftUI + WebKit)
dist/                        빌드된 앱
legacy/                      예전 퇴근없는 갤러리(Swift 앱) 코드와 빌드
```

## 직접 실행

```sh
python3 scripts/update.py                   # 앱의 '지금 업데이트'와 동일
python3 scripts/fetch_youtube.py            # 새 영상 확인만
python3 scripts/fetch_youtube.py --lookback 48   # 최근 48시간까지 확인
python3 scripts/build.py                    # 페이지 데이터만 다시 만들기
```

요약은 투자 권유가 아니라 영상 내용을 정리한 메모입니다. 숫자·종목은 원본 영상으로 확인하세요.

## 예전 일기 데이터

예전 일기·댓글은 `~/Library/Application Support/AIDailyGallery/gallery.json`에 그대로 있고, 앱은 `legacy/dist/`에 있습니다.
