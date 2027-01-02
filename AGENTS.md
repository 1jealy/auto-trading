# 에이전트 안내

Claude가 아닌 에이전트(Antigravity 등)를 위한 입구다. **작업 전에 `CLAUDE.md`를 끝까지 읽고 그대로 따른다.** 규칙은 그 파일 한 곳에서만 고친다.

먼저 알아야 할 것:

- `.env`, `.kis_token.json`, `*.key`, `secrets/`, `crypto_live/.pin`, `crypto_live/.sessions.json`, `crypto_live/.readkey`, `crypto_live/account.json`은 **열거나 출력하지 않는다.** 이 저장소는 공개다: 키·서버 주소를 코드·기록·커밋에 적지 않는다.
- **실제 주문 기능과 주문용 API 키를 붙이지 않는다.** 전부 모의다.
- **`main`에 직접 올리지 않는다.** 올리면 서버가 10분 안에 받아 실행한다. 사용자가 그때마다 허락해야 한다.
- 결과를 보고 전략 규칙·숫자를 고치지 않는다. 새 시도는 결과를 보기 전에 `docs/experiments.md`에 등록한다.
- `data/`의 기록(특히 `data/paper/`)은 다시 만들 수 없다. 지우거나 덮어쓰지 않는다.
- 고친 뒤에는 시험을 돌린다: `.venv/Scripts/python -m pytest`
- 사용자에게는 쉬운 한국어로 짧게 답한다.
