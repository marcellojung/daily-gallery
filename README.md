# 데일리 갤러리

**투자 시세, 뉴스, 유튜브 요약, 메모를 한곳에서 보는 맥·윈도우 앱.**
필요한 탭만 켜서 쓰세요. 데이터는 내 컴퓨터에 저장돼요.

![투자 탭](docs/screenshots/invest.png)

## 무엇을 쓰고 싶나요?

| 쓰고 싶은 것 | 켜지는 탭 | 따로 필요한 것 |
|---|---|---|
| 📈 [투자](#투자만) | 투자 (주식·환율·코인·부동산) | 한국투자증권 앱키 권장, 부동산은 공공데이터 키 |
| 📰 [뉴스](#뉴스만) | 뉴스 스탠드 (하루 한 번 신문) | 없음 |
| 🎬 [유튜브·블로그 요약](#유튜브블로그-요약만) | 유튜브·블로그, 내 아이디어 | Claude Code (Pro/Max 구독) |
| ✍️ [기록](#기록만) | 내 아이디어, 플래너 | 없음 |
| 전부 | 모든 탭 | 위에서 쓰는 것만 |

## 설치

macOS 14 이상, Apple Silicon 맥에서 돌아가요. **윈도우는 [windows/README.md](windows/README.md)를 보세요.**

**1. 내려받기**

```sh
xcode-select --install     # 이미 설치했다면 건너뛰기
git clone https://github.com/marcellojung/daily-gallery.git
cd daily-gallery
```

**2. 기능 고르기**: 아래에서 하나를 골라 이 폴더에 `settings.json` 파일을 만들어 통째로 붙여 넣고, 한 번 실행해요. 전부 쓴다면 건너뛰세요.

```sh
python3 scripts/admin.py   # 고른 설정을 화면에 반영
```

**3. 앱 만들기**: `앱 만들기.command`를 더블클릭하면 앱이 만들어지고 열려요.

> 2번을 먼저 하세요. 그냥 켜면 모든 기능이 켜진 상태로 시작해 자동 수집도 등록돼요.
> 고르지 않은 탭은 숨겨지고 자동 수집도 꺼져요. 나중에 **관리 › 설정**에서 언제든 다시 켤 수 있어요.

## 기능별 설정

### 투자만

```json
{
  "tabs": {"invest": true, "news": false, "yt": false, "ideas": false, "leave": false},
  "start_tab": "invest",
  "auto_update": false,
  "newsstand_auto": false,
  "collect_youtube": false,
  "collect_blogs": false,
  "blog_archive": false
}
```

- **주식·지수**: `kis.env.example`을 `kis.env`로 복사해 [한국투자증권](https://apiportal.koreainvestment.com) 앱키를 넣어요. 키가 없으면 Yahoo 시세로 받아서 늦거나 빠지는 종목이 있어요.
- **코인**: 키 없이 업비트 시세를 받아요.
- **부동산**: `keys.env.example`을 `keys.env`로 복사해 [공공데이터포털](https://www.data.go.kr) 키를 넣어요. **갈아타기 계산**은 키 없이 쓸 수 있어요(기준값은 `invest/movecalc-config.js`).

### 뉴스만

```json
{
  "tabs": {"invest": false, "news": true, "yt": false, "ideas": false, "leave": false},
  "start_tab": "news",
  "auto_update": true,
  "newsstand_auto": true,
  "collect_youtube": false,
  "collect_blogs": false,
  "blog_archive": false
}
```

매일 06:00 기준으로 AI·경제·증시·테크 소식을 신문 한 장으로 만들어요. 정치 기사는 제목으로 걸러요. **주제별 모아보기**에서 저장된 지난 호의 기사 제목과 매체명도 검색할 수 있어요.

### 유튜브·블로그 요약만

```json
{
  "tabs": {"invest": false, "news": false, "yt": true, "ideas": true, "leave": false},
  "start_tab": "yt",
  "auto_update": true,
  "newsstand_auto": false,
  "collect_youtube": true,
  "collect_blogs": true,
  "blog_archive": true
}
```

- **관리 › 구독 관리**에서 유튜브 채널 주소나 네이버 블로그 주소를 붙여 넣고 최근 게시물을 확인한 뒤 구독하세요. 기존 목록의 일시정지·재개·해제도 할 수 있어요. 목록은 Git에서 추적하는 `channels.md`와 `blogs.md`에 저장돼요.
- 요약은 [Claude Code](https://code.claude.com/docs)가 해요. 설치한 뒤 `claude`를 한 번 실행해 로그인하세요.
- `brew install yt-dlp deno`를 설치하면 영상 자막으로 더 정확하게 요약해요.

![유튜브·블로그 요약](docs/screenshots/youtube-blog.png)

### 기록만

```json
{
  "tabs": {"invest": false, "news": false, "yt": false, "ideas": true, "leave": true},
  "start_tab": "ideas",
  "auto_update": false,
  "newsstand_auto": false,
  "collect_youtube": false,
  "collect_blogs": false,
  "blog_archive": false
}
```

- **내 아이디어**: 떠오른 생각을 적고 **다시 볼 날**을 정해요. 종목 차트를 보다가 **＋ 아이디어**를 누르면 그 차트가 이미지로 붙어요. 날짜가 된 메모는 위에 모여요. 맥 알림은 자동 수집이 켜져 있을 때 오전 8시 이후 예약 실행에서 보내요.
- **플래너**: 주간 목표 체크, 날짜별 주간 할 일, 달성률. 목표를 바꿔도 지난주에 기록한 달성률은 유지돼요. 육아휴직용으로 만들어서 기본 목표와 기간이 그렇게 들어 있어요. 내 것으로 바꿔 쓰세요.

## 여러 개를 섞고 싶다면

`tabs`에서 원하는 탭을 `true`로 바꾸고, `start_tab`에는 켜 둔 탭 하나를 적어요.

| 이름 | 탭 | 같이 켤 설정 |
|---|---|---|
| `invest` | 투자 | 없음 |
| `news` | 뉴스 스탠드 | `auto_update`, `newsstand_auto` |
| `yt` | 유튜브·블로그 | `auto_update`, `collect_youtube`, `collect_blogs` |
| `ideas` | 내 아이디어 | 없음 |
| `leave` | 플래너 | 없음 |

## 더 알아보기

- [자세한 설명](docs/details.md): 탭별 기능, 키 발급, 데이터 구조, 명령어
- [사용설명서](docs/manual.html): 앱의 관리 탭에서도 받을 수 있어요
- [변경 기록](CHANGELOG.md)

`kis.env`와 `keys.env`는 git에 올라가지 않아요. 키는 이 두 파일에만 넣으세요.
시세와 요약은 참고용이고 투자 권유가 아니에요.
