# 데일리 갤러리 윈도우판

맥 앱과 같은 화면을 윈도우에서 써요. 화면과 수집·계산 코드는 맥과 같은 것을 쓰고, 이 폴더에는 윈도우에서만 다른 것(창, 예약, 알림, 설치)이 들어 있어요.

윈도우 10(1803) 이상과 파이썬 3.9 이상이 필요해요. 파이썬 말고 따로 설치할 부품은 없어요.

## 설치

1. 파이썬이 없으면 PowerShell을 열고 설치해요.

   ```powershell
   winget install --id Python.Python.3.13
   ```

2. 저장소를 받아요. Git이 없으면 GitHub의 **Code › Download ZIP**으로 받아 원하는 자리에 풀어요.

   ```powershell
   git clone https://github.com/marcellojung/daily-gallery.git
   ```

3. 원하는 기능만 쓰려면 [기능별 설정](../README.md#기능별-설정)을 보고 `settings.json`을 먼저 만들어요. 전부 쓴다면 건너뛰세요.
4. `windows` 폴더의 **설치.bat**을 두 번 눌러요. 바탕 화면과 시작 메뉴에 '데일리 갤러리' 바로가기가 생기고 앱이 열려요.

> 처음 누를 때 'Windows의 PC 보호' 창이 뜰 수 있어요. 인터넷에서 받은 명령 파일이라 나오는 확인이에요. `설치.bat`은 메모장으로 열어 내용을 볼 수 있어요.

## 더 설치하면 좋은 것

| 하고 싶은 것 | PowerShell에서 |
|---|---|
| 유튜브·블로그 요약 | `winget install Anthropic.ClaudeCode` 뒤 `claude`를 한 번 실행해 로그인 (Pro/Max 구독) |
| 자막으로 더 정확하게 요약 | `winget install --id yt-dlp.yt-dlp` |

npm으로 설치한 Claude Code(`claude.cmd`)는 쓰지 못해요. 위 명령으로 설치해 주세요.

한국투자증권·공공데이터 키는 맥과 같아요. `kis.env.example`을 `kis.env`로, `keys.env.example`을 `keys.env`로 복사해 채워 넣어요.

## 맥과 다른 점

| | 맥 | 윈도우 |
|---|---|---|
| 창 | 맥 앱 | Edge의 앱 창 (평소 쓰는 Edge와 섞이지 않게 따로 된 프로필) |
| 자동 수집 | launchd | 작업 스케줄러 `DailyGallery Update`, 로그인해 있을 때만 |
| 업데이트 버튼, 상태, 더보기 | 창 위쪽 | 화면 맨 아래 줄 |
| 자막을 받을 때 쓰는 브라우저 로그인 | Safari, Chrome 등 | Firefox만 |
| 단축키 | ⌘ | Ctrl |

- 폰 앱에 자료를 올리는 일(`mobile/`)은 맥에서만 돼요.
- 맥과 윈도우의 자료는 저절로 합쳐지지 않아요. 맥에서 쓰던 자료로 시작하려면 앱을 닫고 `data`, `youtube`, `archive`, `insights`, `infographics`, `notes` 폴더와 `settings.json`, `watchlist.json`, `realestate.json`을 옮겨 놓으세요. 키 파일은 메신저나 메일로 보내지 말고 새로 적는 편이 안전해요.

## 문제가 생기면

- **창에 '이 창은 오래됐어요'가 나와요**: 창을 닫고 바로가기로 다시 열어요.
- **자동 수집이 돌지 않아요**: 앱을 다시 열면 예약을 새로 등록해요. 기록은 `data/schedule.log`에 있어요.
- **알림이 안 보여요**: 윈도우 설정 › 시스템 › 알림에서 '데일리 갤러리'와 방해 금지 모드를 확인해요. 알림을 눌러도 앱이 열리지는 않아요(맥에서만 돼요).
- **폴더를 옮겼어요**: 옮긴 자리에서 `설치.bat`을 다시 눌러요.
- **지우고 싶어요**: 앱을 닫고 아래를 실행하면 예약과 바로가기가 지워져요. 모은 자료는 폴더를 지울 때까지 남아 있어요.

  ```powershell
  py windows\setup.py --remove
  ```

## 어떻게 돌아가나

- `app.py`가 이 컴퓨터(127.0.0.1)에서만 열리는 작은 서버를 켜고 Edge 앱 창을 띄워요. 창을 모두 닫으면 20초쯤 뒤 같이 꺼져요.
- 켤 때마다 새 열쇠를 만들어서, 그 창이 아니면 화면도 자료도 받을 수 없어요. 앱키·DB·설정 파일은 열쇠가 있어도 내보내지 않아요.
- 화면 코드는 맥 앱을 부르듯이 `window.webkit…gallery`를 부르고, `bridge.js`가 그것을 서버로 넘겨요.

| 파일 | 하는 일 |
|---|---|
| `설치.bat`, `setup.py` | 확인, 바로가기, 지우기 |
| `app.py` | 앱 열기, 예약 실행(`--schedule`) |
| `server.py`, `bridge.js` | 화면과 `scripts/`를 이음 |
| `tasks.py` | 작업 스케줄러 등록·해제 |
| `words.py` | '맥 알림', '⌘' 같은 말을 윈도우에 맞게 |
| `../scripts/osdep.py` | 잠금·알림·curl처럼 운영체제마다 다른 일 (맥과 같이 씀) |

시험: `py windows\test_windows.py` (맥에서도 대부분 돌아가요)
