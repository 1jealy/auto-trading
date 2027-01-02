# auto-trading

개인용 주식 자동매매 연구 프로젝트. 현재 단계는 **백테스트 검증**이며, 실전 주문 기능은 아직 없다.

## 구조

- `src/autotrade/config.py` — 거래 비용 모델(`CostModel`)
- `src/autotrade/data.py` — 가격 데이터(`Prices`: 시가/종가 표), FinanceDataReader 로더 + CSV 캐시
- `src/autotrade/engine.py` — 백테스트 엔진(`run_backtest`)
- `src/autotrade/metrics.py` — 성과 지표(CAGR, 변동성, 샤프, MDD)
- `src/autotrade/strategies/` — 전략 모듈. `Strategy.target_weights(history)`만 구현하면 된다
- `tests/` — 엔진 정확성 테스트(미래 참조 금지, 비용 반영, 체결 시점). 시험은 인터넷에 나가지 못한다(`conftest.no_internet`가 막음): 가짜 자료를 쓸 것
- `scripts/` — 실행 예제
- `app/` — 결과 보기 앱(Streamlit). `실행.bat` 또는 `.venv/Scripts/python -m streamlit run app/app.py`
- `src/autotrade/paper/` — 모의 투자(포워드 테스트) 엔진. 공개 시세만 읽고 가짜 체결을 기록한다(주문 기능 없음)
- `crypto_live/` — 코인 모니터(모의 투자 화면. 내 계좌·시세 화면은 2026-12-31 삭제). `코인시세.bat` 이 화면 서버와 모의 투자 엔진을 함께 켠다
- `android/` — 휴대폰 앱(APK). 서버 화면을 여는 껍데기일 뿐이라 화면을 고쳐도 다시 빌드하지 않는다. 주소와 서명 열쇠는 환경 변수로만 넣고(`COIN_SERVER_URL`·`COIN_KEYSTORE`·`COIN_KEYSTORE_PASSWORD`) 저장소에 올리지 않는다. 만드는 법 `android/README.md`
- `src/autotrade/lots.py` — #22(탈락)·#23(통과, 약함) 덩이 매수·익절·손절·추적 손절 계산(백테스트). `scripts/exp23_adaptive.py`. 자료는 `scripts/exp22_lots.py` 가 `data/cache/exp22/`에 받는다
- `src/autotrade/arb.py`·`scripts/obs_arbitrage.py` — 국내 거래소 차익 틈 관찰·모의 체결(웹소켓, 주문 없음, 컴퓨터에서 직접 돌리는 것만). `python scripts/obs_arbitrage.py run --minutes 60`. 서버 관찰과 `/arb` 화면은 2026-12-31에 삭제: 작은 서버가 호가를 못 따라가 서버의 `arb.db` 기록은 판단에 쓰지 않는다
- `src/autotrade/public_rules.py`·`scripts/exp24_public.py` — #24~#27 공개 자동매매 규칙 4개(변동성 돌파 등) 검증, 넷 다 탈락
- `src/autotrade/stock_arb.py`·`scripts/obs_stock_arb.py` — 주식 차익 틈 관찰(KRX vs NXT, 같은 지수 ETF 짝). 한투 실시간 호가, `.env` 키 필요, 주문 없음
- `src/autotrade/dart.py`·`event_swing.py` — #15 공시 받기·표 읽기, 공시 뒤 N일 보유 계산. 받은 공시는 `data/cache/dart/`(Git 제외)
- `src/autotrade/ipo.py`·`scripts/exp39_ipo.py` — #39 공모주 첫날 팔기(과거 시험 통과). 자료는 `data/cache/exp39/`(Git 제외). DART 실적보고서는 회사마다 칸을 잘못 채운 것이 있으니 `parse_allotment`를 고치면 테스트로 확인할 것
- `src/autotrade/strategies/rising_2x.py`·`scripts/exp40_rising_2x.py` — #40 오를 때만 2배(탈락). 옛 기간의 2배 상품은 지수로 흉내 낸다(`double`). 종목마다 비용이 다르면 `run_backtest(costs_by_ticker=...)`, 상품별 비용은 `config.py`의 `KR_ETF`·`KR_LEVERAGED_ETF`·`US_ETF`·`COIN`
- `src/autotrade/trend_call.py`·`scripts/exp42_trend_call.py` — #42 60일선 위에서만 +15% 콜옵션(탈락: 비트코인은 통과, 이더리움 미달). 자료는 `data/cache/exp42/`(Git 제외)
- `src/autotrade/buyback.py`·`scripts/exp43_fetch.py`·`exp43_buyback.py` — #43 자사주 장내 직접 취득(탈락: 다섯 중 t값만 미달). DART 구조화 자료(`tsstkAqDecsn`)는 정정본이 처음 값을 덮어쓰므로 처음 원문을 읽는다. 자료는 `data/cache/exp43/`(Git 제외)
- `src/autotrade/event_day.py`·`scripts/exp44_fetch.py`·`exp44_event_day.py` — #44 업비트 원화 상장날 해외 선물 팔기(통과, 여유는 작음)·#45 미국 물가·금리 발표 따라가기(탈락). 상장 시각은 업비트 첫 1분봉으로 안다(공지 사이트는 자동 접속을 막음). 자료는 `data/cache/exp44/`(Git 제외). 1분봉은 처음 읽을 때 CSV 옆에 parquet 을 만들어 다음부터 그것을 읽는다(`exp44_fetch.read`, 원본 CSV 는 둠)
- `scripts/obs_forced_moves.py` — 관찰: 강제 청산·펀딩 정산·급등 순간의 단타(8칸 모두 미달, 강제 청산만 t값 하나 부족). 자료는 `data/cache/forced/`(Git 제외, 2022~2024년만. 2025년 이후는 열지 않음)
- `orca.yaml`·`AGENTS.md` — Orca 새 작업 폴더 준비와 다른 에이전트(Antigravity 등)용 안내. 규칙은 이 파일(CLAUDE.md)에서만 고친다
- `docs/ideas.md` — 아직 등록 안 한 아이디어 목록(규칙 아님)
- `docs/plan.md` — 앞으로의 계획(#12~#18)과 고친 이유. 정확한 규칙은 `docs/experiments.md`

## 결과 보기 앱 (app/)

- 사용자는 쉬운 한국어 화면을 원한다. 전문 용어 대신 "흔들림", "가장 크게 떨어졌을 때", "1년 평균"처럼 쓴다.
- `app/runners.py`의 계산은 `scripts/exp0*.py`의 상수(종목, 기간, 비용)를 그대로 가져다 쓴다. 기본값으로 돌린 결과는
  docs/experiments.md 기록과 같아야 한다. 실험 스크립트를 바꾸면 앱 숫자도 기록과 맞는지 다시 확인할 것.
- **검증 기간은 이미 돌린 실험만 연다**(`view_results.VALIDATION_DONE`). 새 실험의 검증 기간을 돌리면 그때 추가한다.
- "숫자 바꿔 보기"는 연습 기간 전용이며 아무것도 저장하지 않는다. 결과를 보고 규칙을 바꾸면 새 시도로 기록해야 한다.
- `.streamlit/config.toml`: 이 컴퓨터에서만 접속(`address = "localhost"`), 개발 메뉴 숨김. 밝은/어두운 화면은 시스템 설정을 따른다.
- 화면 디자인은 impeccable 스킬 지침(작업용 화면: 차분한 색, 익숙한 구성)을 따른다. 그 스킬의 보조 실행 파일은 쓰지 않는다.
- 앱 코드를 고친 뒤에는 앱을 껐다 켜야 반영되는 경우가 있다.

## 모의 투자 (src/autotrade/paper, crypto_live 모의 투자 탭)

- 지금 도는 것: 단타 #17(정식)·#18(비용을 넘는 틈만 자주)(둘 다 2026-12-30 탈락 판정, 기록만 계속), 느린 전략 #12·#13·#14, 대조군(비트코인 보유, ETF 4개·5개 나눠 담기, KODEX 200).
  2026-12-23부터 #29~#33(앞으로의 데이터로 먼저 시험, `slow.py`의 `START_NEW`·`COINS10`), #33은 '내 판단' 화면(코인별 그래프·근거를 보고 규칙대로/사지 않기/들고 가기)(`POST /api/override`, `paper.db` overrides 표)으로 사람 판단을 기록.
  2026-12-28부터 #41 오를 때만 1배(#40 규칙 그대로 배율 상한 1, `slow.rising_prices`·`RisingTwoX`, 비교 `c_mix4`, 판정 12개월).
  같은 날부터 #34(테더 김프 주차장, `slow.TetherPark`)·#36(#33에서 누른 것과 반대, 첫 화면에는 숨김 `view.HIDE_HOME`). #35(강제로 팔리는 아침, `forced_open.py`)는 백테스트 탈락.
  #37(새 코인 미끄럼틀, `new_coin_slide.py`·`new_perps.py`)은 백테스트 탈락. #38(면제된 회사 줍기)은 2027-01-04 결정 한 번뿐인 시험: 회사 목록 `paper/exempt38.csv`는 고정(바꾸지 말 것),
  규정 시행이 늦어지면 `slow.START_EXEMPT`만 옮긴다. 시작 전에는 시세를 받지 않고, 시작 뒤에는 세 시간에 한 번만 받는다(`run.small_prices`).
  코인 일봉은 `run.HISTORY_FROM`(시작 130일 전)부터 받는다 — '최근 N일'로 바꾸면 초반 결정이 잘린다.
  #15(DART 공시)는 백테스트에서 탈락(모의로 안 넘김). #16(LLM 뉴스)은 2026-11-16 모의 기록 시작
  (`paper/news.py`, 서버 `.env`의 `CLAUDE_CODE_OAUTH_TOKEN` 필요, 준비는 서버에서 `deploy/news_setup.sh`. 판정 기간은 LLM 이 처음 답한 때부터).
- **규칙·숫자는 `docs/experiments.md`에 등록한 것과 같아야 한다.** `scalp.py`의 `FORMAL`/`ALWAYS`, `slow.py`의 기준값을 바꾸면
  새 시도로 기록해야 한다.
- **#39 공모주 달력(`paper/ipo_cal.py`, 화면 `#ipo`)**: 두 시간마다 38커뮤니케이션 공개 표를 받아 '청약/건너뛰기'를 정하고 `paper.db` ipo 표에 한 번만 굳힌다(고치지 않음).
  고르는 식은 과거 시험과 같은 `ipo.picks` 하나만 쓴다. 판정은 2027-12-31 청약분까지. 받은 주식 수는 DART 공식 API 로만(서버 `.env`의 `DART_API_KEY`, 없으면 1주당 금액만).
  DART 웹 화면(`/dsaf001/main.do`·`/report/viewer.do`)은 robots.txt 가 자동 접속을 금지하므로 `DartClient.document_web`을 새로 쓰지 말 것.
- **#44 상장 기록(`paper/listing.py`, 화면 `#listing`)**: 1분마다 업비트 마켓 목록을 보고, 새 원화 마켓은 **첫 1분봉(=첫 체결)이 생길 때까지 기다렸다가** 5분 뒤 OKX 선물 매도로 적는다. 목록에 올라온 때를 상장 시각으로 쓰지 말 것.
  체결은 OKX 호가창을 채운 평균값, 펀딩비는 정산 내역의 `realizedRate` 모든 회차(간격을 가정하지 않음). `paper.db` listing44 표에 한 번만 쓰고 고치지 않는다. `past44.csv`는 판정 5번용 과거 130건(고정).
  공개 화면에는 개수·비율만(`share.public_listing`). 규칙·판정은 `docs/experiments.md`의 '#44 앞으로의 기록'.
- #21(코인 171개 단타)은 시작 전에 취소했고 코드도 2026-12-31에 삭제했다(등록 기록은 `docs/experiments.md`). #17·#18 은 `ScalpParams.coins`(기본 4코인)만 본다.
- 단타 체결은 신호를 본 호가창이 아니라 **0.2초 뒤 새로 받은 호가창**으로 계산한다(`Scalper.on_book`). 이 순서를 바꾸지 말 것.
- 느린 전략은 저장한 상태 없이 시작일 이후 시세로 매번 다시 계산한다(`slow.replay` → `run_backtest`). 아직 안 끝난 오늘 봉은
  마지막 줄로 들어가고, 엔진이 마지막 줄에서는 결정하지 않으므로 평가에만 쓰인다.
- 해외 가격 출처는 **OKX 선물**이 기준(2026-11-15 시작 전 바이낸스에서 변경). OKX 가 안 되면 바이낸스로 대신하고 `source`에 남긴다.
  **정식 판정은 `okx_swap` 기록만** 쓴다. #13 펀딩비도 OKX(받은 값은 `paper.db`의 funding 표에 쌓아 둠 — OKX 는 3개월치만 줌).
- 단타 채점은 **사건 단위**(`store.group_events`, 60초 안 신호는 묶음). 느린 전략 결정은 `paper.db`의 decisions 표에 내린 순간 값으로
  저장하고, 판정은 저장한 결정 기준(다시 계산한 값과 다르면 화면에 표시).
- 기록은 `data/paper/`(Git 제외): `paper.db`(거래·관측·호가 비용·켜져 있던 시간), `live.json`, `slow.json`. 따로 백업할 것.
  시험할 때는 환경 변수 `PAPER_DATA_DIR`로 다른 폴더를 쓴다(진짜 기록에 섞지 않기).
- 무료 서버 배포: `deploy/install.sh`(우분투, systemd + Cloudflare 무료 터널), 안내 `docs/server_setup.md`.
  **서버는 `main`을 10분마다 확인해 스스로 업데이트한다**(`deploy/auto_update.sh`, 안 켜지면 되돌림) → `main`에 올리면 곧 서버에서 실행되므로
  테스트를 통과한 코드만 올릴 것. `install.sh`의 서비스 설정을 바꾸면 사용자가 서버에서 직접 다시 실행해야 한다.
  서버는 `server.py --public --engine`: 127.0.0.1 에서만 듣고 **모든 접속에 접속 코드**를 묻는다(터널 뒤라 '이 컴퓨터면 통과'를 끔).
- **공개 화면(`paper/share.py`)은 접속 코드 없이 누구나 본다.** 같은 화면을 두 곳에서 쓴다: 서버의 `/share`와 깃허브 공개 주소 https://1jealy.github.io/auto-trading/.
  글보다 **숫자(표)**를 먼저 보인다. 말투는 **명사형 종결이나 합쇼체로 짧게**(README 도 같다. '~해요'를 쓰면 테스트가 막는다). 보일 항목은 `public_rows`·`public_curve`·`public_daily`(비율만, 금액 없음)·`public_market`(시장 숫자와 사는 기준)·`public_ipo`(개수만)·`public_listing`(#44, 개수·비율만)에서만 고른다:
  보유 종목·회사 이름·내 판단·이유·계좌·뉴스·실시간 단타·오류 내용·#36은 넣지 말 것. 서버는 10분에 한 번만 만들고, 버튼이나 쓰는 기능을 붙이지 않는다.
  #33 은 날짜별 값과 최대 하락도 안 보인다(`NO_CURVE`, 판단이 드러남). 스크립트는 못 쓴다(보안 설정이 막음): 그래프는 그림으로 그린다.
  지난 시험 결과와 숫자는 `paper/share_text.py`의 고정된 자료다. **새 시도를 등록하면 `TRIES`, 판정이 나면 `PAST`·`NUMBERS`에 한 줄**을 더할 것(테스트가 `docs/experiments.md`·`README.md`와 견준다).
- **깃허브 공개 주소**는 `.github/workflows/public-page.yml`이 한 시간마다 `scripts/build_public.py`로 만들어 `gh-pages` 가지에 올린다(커밋 하나만 두고 덮어씀).
  서버 기록이 아니라 공개 시세로 다시 계산한 값이라 **판정에는 쓰지 않는다**. #33·#17·#18·#16·#44는 서버에만 있어 뺀다. OKX 가 펀딩비를 3개월치만 주므로 그 가지의 `funding.csv`에 쌓는다(지우지 말 것).
  못 받은 자료는 그 가지의 `status.json`과 커밋 글에 적힌다. 비밀 키를 넣지 않는다.
- 화면(`crypto_live/static/paper.*`)은 그리기만 한다. 계산을 화면 쪽에 넣지 말 것.
  말투는 공개 화면과 같이 **명사형 종결이나 합쇼체로 짧게** 쓴다(변동성·최대 낙폭·기준 대비·현금 대기 중·매수/매도). '~해요'를 쓰면 테스트가 막는다. 로그인 화면도 같다.
  화면은 `#home`·`#judge`(#33)·`#slow/키`·`#scalp/키`·`#ipo`(#39)·`#listing`(#44)·`#news` 로 나뉘고
  보이는 것만 그린다. 이동은 하단 탭바(`.dock`, 폰은 4개+더보기, 내려 읽으면 작아짐). 유리 질감(`.glass`)은 떠 있는 조작부에만 쓰고 숫자 카드는 불투명하게 둔다(유리 위에 유리 금지). 가장자리 굴절(`makeLens`)은 크롬 계열만, 아이폰은 흐림 효과만. 성적표는 `view.scoreboard`, #33 그래프 자료는 `slow.coin_charts` → `data/paper/coins10.json` → `/api/paper/coins`(표시용, 규칙에 쓰지 않음).
- 단타 실시간 그래프: 엔진이 받은 시세를 `paper/tape.py`가 메모리에 10분만 들고 있고(파일·새 요청 없음), 화면이 보고 있을 때만 1초마다
  `/api/paper/tape?coin=&since=`로 **새 점만** 받는다. 거래에는 앞뒤 시세를 `detail.tape`로 같이 저장한다(다시 보기용, 판정에 안 씀).
- **서버가 작다(메모리 1GB, 약한 CPU).** 화면 요약은 2초마다 불리므로 `build_summary`에 무거운 계산을 그대로 넣지 말고 `view.cached`를 쓸 것.
  차익 관찰을 없앤 것도 이 때문이다(호가 1초 1,700건).
  웹소켓처럼 쌓이는 시세를 쓸 때는 읽은 시각이 아니라 **거래소가 보낸 시각**으로 낡았는지 볼 것(`arb.is_late`).
- **밖에서 서버 기록 읽기**: `COIN_SERVER_URL=https://… python scripts/server_view.py`(준비 `deploy/remote_read.sh`, 안내 `docs/server_setup.md`). 읽기 전용 열쇠로 `server.py`의 `READ_PATHS`(GET)만 열린다:
  여기에 쓰는 기능·계좌·화면을 더하지 말 것. 열쇠는 환경의 비밀 보관함에만, 서버에는 해시(`crypto_live/.readkey`)만 둔다. **주소와 열쇠를 공개 저장소에 적지 않는다**(테스트가 막음).
  서버 기록을 사용자에게 알릴 때 #36 성적은 먼저 말하지 않는다(#33 판단에 영향을 주지 않기로 등록).
- **실전 주문 기능과 주문용 API 키는 붙이지 않는다**(전부 모의). `.claude/settings.json`이 `.env`·토큰·PIN 파일 읽기를 막는다.

## 반드시 지킬 규칙

1. **미래 참조 금지.** 전략은 엔진이 넘겨주는 `history`(결정일 장 마감까지의 데이터)만 사용한다. 전략 안에서 데이터를 따로 불러오거나 전역 데이터에 접근하지 않는다.
2. **체결은 결정 다음 거래일 시가.** 종가를 보고 같은 날 종가에 체결하는 코드를 만들지 않는다.
3. **비용은 항상 포함.** 성과를 보고할 때 `CostModel.zero()`를 쓰지 않는다(테스트 제외). 세율·수수료는 `config.py` 한 곳에서만 관리한다.
4. **벤치마크와 비교.** 전략 성과는 항상 같은 기간 지수 ETF 보유(Buy & Hold)와 나란히 보고한다.
5. **결과를 보고 파라미터를 고치지 않는다.** 전략 파라미터는 백테스트 전에 정하고, 바꿀 경우 그 사실과 이유를 `docs/experiments.md`에 기록한다(시도 횟수도 기록).
6. **엔진을 수정하면 `pytest`가 통과해야 한다.** 엔진 동작을 바꾸는 변경에는 테스트를 추가한다.
7. **비밀 정보는 `.env`에만.** API 키, 계좌번호, 시크릿을 코드·로그·커밋에 넣지 않는다. `.env`는 Git에 올리지 않는다.

## 알려진 한계

- FinanceDataReader 데이터: 개별 주식은 액면분할은 보정돼 있지만 **배당은 빠져 있다**(배당락일에 가격이 그만큼 떨어짐).
  국내 ETF는 분배금까지 반영된 가격이다. 개별 주식 전략을 ETF와 비교하면 주식 쪽이 불리하게 나온다.
- **네이버 일봉은 한 번에 3,000거래일까지만 준다**(2026-12-30부터 넘으면 403). FinanceDataReader 는 늘 6,000일을 달라고 해서 국내 종목이 빈 표가 된다 → 국내 일봉은 `fdr.DataReader`가 아니라 `data.daily`(또는 `load_prices`)로 받을 것.
  그보다 앞의 자료가 필요하면 이미 받아 둔 캐시를 쓴다(`daily`는 앞이 잘리면 오류를 낸다).
- 거래정지일에는 직전 종가가 그대로 채워져 들어온다 → 개별 주식은 `load_prices(with_volume=True, drop_no_trade=True)`로 불러올 것.
- 현재 상장 종목만으로 종목군을 고르면 **생존 편향**이 생긴다 → `autotrade.universe.kospi_universe()`로 상장폐지 종목까지 포함하고,
  `run_backtest(delisted=...)`로 상장폐지를 처리할 것.
- **KRX 정보 사이트(data.krx.co.kr)는 자동 조회를 금지하고, 걸리면 하루 막는다**(2026-12-25에 막힘). `fdr.StockListing(...)`이 이 사이트를 부르므로 반복해서 부르지 말고,
  종목 이름·코드는 DART 공시 목록의 `stock_code`나 이미 받아 둔 파일을 쓸 것. 모의 투자 엔진은 이 사이트를 쓰지 않는다.
- 증권거래세는 연도·시장별로 다르다. `config.py`의 기본값은 가정치이므로 실제 세율을 확인해 수정할 것.

## 1분 데이터 모으기

- `scripts/collect_minute.py`가 야후 파이낸스에서 최근 7일 1분 데이터를 받아 `data/minute/종목코드.csv`에 이어 붙인다.
  실행 기록은 `data/minute/collect_log.txt`.
- 윈도우 작업 스케줄러 작업 **"auto-trading minute collect"**가 매일 18:00에 실행한다
  (컴퓨터가 꺼져 있었으면 켜진 뒤 실행). 7일 넘게 안 돌면 그 사이 데이터는 영영 빠진다.
- 모으는 종목은 스크립트의 `TICKERS`에서 바꾼다.
- 한계: 15:20~15:30 종가 결정 시간이 빠져 있고, 09:00 첫 봉은 거래량이 0으로 들어온다.
- `data/minute/`는 Git에 올리지 않는다(용량, 거래소 데이터 재배포 제한). 컴퓨터에만 있으므로 따로 백업할 것.

### 한국투자증권 API (과거 1년 치)

- `src/autotrade/kis.py`: 시세 조회 전용 클라이언트(주문 기능 없음). 키는 `.env`의 `KIS_APP_KEY`, `KIS_APP_SECRET`, `KIS_PAPER`.
- 접근 토큰은 `.kis_token.json`에 저장해 재사용한다(새로 받을 때마다 알림톡이 가므로). 이 파일도 Git 제외.
- `scripts/backfill_kis_minute.py`: 최근 약 1년 치 1분 데이터를 `data/minute_kis/`에 저장. 받은 날은 건너뛰므로 다시 실행하면 이어 받음.
- 야후 데이터와 시각 표기 방식이 다를 수 있어 **따로 저장**한다. 섞기 전에 같은 날 두 데이터를 비교해 확인할 것.

## 명령어

```bash
.venv/Scripts/python -m pytest          # 테스트
.venv/Scripts/python scripts/run_example.py   # 예제 백테스트(인터넷 필요)
```
