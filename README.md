# auto-trading

개인용 주식·코인 자동매매 연구 프로젝트입니다. 지금은 **과거 시험(백테스트)과 모의 투자 단계**이고, **실제 주문 기능은 없습니다.** 투자 권유가 아닙니다.

- 규칙과 합격 기준을 **결과를 보기 전에** 적고, 한 번만 돌리고, 떨어진 것도 그대로 남깁니다.
- 지금까지 시도 54번. 모의 투자로 지켜보는 것은 아래 '모의 투자', 전체 표는 [docs/plan.md](docs/plan.md), 정확한 규칙과 결과는 [docs/experiments.md](docs/experiments.md).

## 문서

| 파일 | 내용 |
|---|---|
| [docs/experiments.md](docs/experiments.md) | 실험마다 규칙·합격 기준·결과 (기준이 되는 기록) |
| [docs/plan.md](docs/plan.md) | 한눈에 보는 계획과 상태 |
| [docs/ideas.md](docs/ideas.md) | 아이디어 목록 (등록 전 후보 포함) |
| [docs/server_setup.md](docs/server_setup.md) | 무료 서버에 올리는 방법 |
| [CLAUDE.md](CLAUDE.md) | 코드 구조와 지켜야 할 규칙 |

## 설치

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"
```

## 사용

```bash
.venv/Scripts/python -m pytest
.venv/Scripts/python scripts/run_example.py
```

## 결과 보기 앱

프로젝트 폴더의 **`실행.bat`을 더블클릭**하면 브라우저에 화면이 열립니다(이 컴퓨터에서만 접속 가능).

- **실험 결과** — 실험 #1~#4를 기록된 규칙 그대로 계산한 그래프·표와 실험 기록 원문. 검증 기간은 이미 돌린 실험(#1)만 열려 있습니다.
- **숫자 바꿔 보기** — 연습 기간에서 규칙의 숫자를 바꿔 기록된 규칙과 비교. 여기서 본 결과는 기록되지 않습니다.
- **데이터 보기** — 하루 단위 가격, 1분 데이터, 1분 데이터 모으기 상태.

직접 실행하려면:

```bash
.venv/Scripts/python -m streamlit run app/app.py
```

## 코인 모니터 (실시간 시세 + 모의 계좌)

화면은 세 개입니다.

- **모의 투자** — 가짜 돈으로 여러 전략을 동시에 시험합니다(실제 주문 없음).
  - 느린 전략: #12·#13·#14, 2026-12-23부터 #29~#34·#36, 2027-01-04부터 #38. 그냥 들고 있기 같은 비교 기준과 나란히 봅니다.
  - 내 판단: #33은 코인별 그래프와 근거를 보고 사람이 규칙을 바꿀 수 있고, 그 결과를 따로 기록합니다.
  - 단타: #17·#18 기록과 실시간 그래프. 뉴스: #16. 차익: 거래소 사이 가격 틈 관찰.
  엔진은 `코인시세.bat`/`코인모니터_폰연결.bat`을 켜 둔 동안 돕니다(단타·호가 비용은 켜져 있던 시간만 기록, 느린 전략은 나중에 다시 계산).
  기록은 `data/paper/`에 쌓입니다. 공개 주소(GitHub Pages)에는 기록이 없습니다.

- **내 계좌** — 총 자산, 손익, 비트코인 보유량·평균 산 가격, 계좌 가치 그래프, 알림 조건(가격 상한·하한, 손익률), 실험 #5 시간대 표시, 거래 내역.
  지금은 **모의 계좌**입니다(`crypto_live/static/mock_account.json`의 예시 기록 + 실제 실시간 가격). 주문 기능은 없습니다.
- **시세** — 업비트 실시간 캔들 차트(1분~1일), 20·60개 평균선, 새벽 6~8시 구간, 업비트·코인원 왕복 비용 비교, 호가, 최근 체결.

### 여는 방법

| 방법 | 실행 | 어디서 | 비고 |
|---|---|---|---|
| 이 PC에서만 | `코인시세.bat` 더블클릭 | 이 PC 브라우저 | |
| 같은 와이파이의 폰·패드 | `코인모니터_폰연결.bat` 더블클릭 | 창에 나온 주소(http://192.168…:8765) | 창에 나온 **6자리 PIN** 필요. 처음엔 윈도우 방화벽 창에서 '개인 네트워크'만 허용 |
| 어디서나 (공개 주소) | https://1jealy.github.io/coin-monitor/account.html | 인터넷이 되는 어디서나 | **빗썸 시세** 사용(업비트는 다른 사이트의 브라우저 요청을 10초에 1번으로 막음), 코인원 비교 없음, 예시 모의 계좌만, PIN 없음(누구나 볼 수 있음) |

**컴퓨터를 켜 두지 않고 계속 기록하려면** 무료 서버(오라클 클라우드)에 올립니다: `docs/server_setup.md` (명령 한 줄 설치). 서버는 `main`을 10분마다 확인해 스스로 업데이트합니다.
서버 주소 뒤에 `/share`를 붙이면 접속 코드 없이 성적만 보이는 구경용 페이지가 열립니다.

공개 주소는 앱 파일만 담은 별도 공개 저장소(1jealy/coin-monitor)입니다. 화면을 고친 뒤 다시 올리려면:

```bash
.venv/Scripts/python scripts/publish_coin_monitor.py
```

**실제 계좌를 연결할 때는 공개 주소를 쓰면 안 됩니다.** 거래소 키를 공개된 곳에 둘 수 없으므로 PC 서버(와이파이·PIN) 방식만 씁니다.

폰·패드에서 **홈 화면에 추가**하면 앱처럼 열립니다(안드로이드 크롬: 메뉴 → 홈 화면에 추가 / 아이패드 사파리: 공유 → 홈 화면에 추가).

- PC 서버로 열면 `crypto_live/account.json`을 만들어 두면 예시 대신 그 기록을 씁니다(Git에 안 올라감).
- 서버는 정해 둔 공개 시세 주소만 대신 불러 줍니다. 모의 투자 엔진(`--engine`)은 pandas·requests 를 씁니다.

```bash
.venv/Scripts/python crypto_live/server.py 8765 --engine         # 이 PC에서만 + 모의 투자 엔진
.venv/Scripts/python crypto_live/server.py 8765 --lan --engine   # 같은 와이파이 (PIN)
.venv/Scripts/python scripts/paper_engine.py                     # 엔진만 (화면 없이 기록)
```

## 새 전략 추가하기

1. `docs/experiments.md`에 가설(왜 수익이 나야 하는지)과 규칙, 파라미터를 먼저 적습니다.
2. `src/autotrade/strategies/`에 `Strategy`를 상속한 클래스를 만들고 `target_weights(history)`를 구현합니다.
3. 벤치마크(Buy & Hold)와 함께 백테스트하고 결과를 `docs/experiments.md`에 기록합니다.

규칙은 [CLAUDE.md](CLAUDE.md)를 참고하세요.
