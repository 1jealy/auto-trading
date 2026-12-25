# 무료 서버에 모의 투자 엔진 올리기

컴퓨터를 켜 두지 않아도 모의 투자(#12~#18)가 계속 기록되도록, 무료 클라우드 서버에 올리는 방법입니다.
엔진은 **공개 시세만 읽고 주문은 내지 않으므로** 키나 비밀 정보가 필요 없습니다.

## 어디에 올리나: 오라클 클라우드 "항상 무료"

| 후보 | 계속 켜 둘 수 있나 | 비고 |
|---|---|---|
| **오라클 클라우드 항상 무료** (서울·춘천·오사카 등 어디든) | ✅ 기한 없음 | 추천. 가입 때 카드 본인 확인(돈은 안 나감) |
| 구글 클라우드 e2-micro 무료 | ✅ | 미국 지역만 무료 |
| Render·Railway 등 무료 | ❌ 안 쓰면 잠듦 | 엔진이 멈춤 |

- 해외 기준 가격은 OKX 선물이라 지역 제한이 거의 없습니다(2026-11-15 바이낸스에서 변경). 오사카 서버도 그대로 쓰면 됩니다.
- 오라클은 가입할 때 고른 **홈 지역에만** 무료 서버를 만들 수 있고, 나중에 바꿀 수 없습니다.
- 무료 서버 모양은 **VM.Standard.E2.1.Micro**(메모리 1GB)면 충분합니다. ARM(A1)은 자리가 없을 때가 많습니다.

## 1. 서버 만들기 (오라클 화면에서, 10분)

1. https://www.oracle.com/kr/cloud/free/ 에서 가입 (이미 계정이 있으면 그 홈 지역 그대로).
2. 메뉴 → **Compute → Instances → Create instance**.
3. Image: **Ubuntu 24.04** (또는 22.04), Shape: **VM.Standard.E2.1.Micro** (Always Free 표시 확인).
4. **SSH 키**: "Generate a key pair for me" → **개인 키 내려받기**(잃어버리면 접속 못 함).
5. Create → 1~2분 뒤 **Public IP address**를 적어 둡니다.

방화벽(포트)을 열 필요는 없습니다. 화면은 서버 안에서만 열리고, 밖에서는 Cloudflare 터널(HTTPS)로 들어옵니다.

## 2. 접속해서 한 줄 실행 (5~10분)

윈도우 PowerShell(또는 맥 터미널)에서:

```bash
ssh -i 내려받은키파일.key ubuntu@서버IP
```

접속되면:

```bash
curl -fsSL https://raw.githubusercontent.com/1jealy/auto-trading/main/deploy/install.sh | bash
```

끝나면 이렇게 나옵니다:

```
  접속 주소  : https://아무-단어-조합.trycloudflare.com/paper.html
  접속 코드  : 12자리 숫자
```

폰·패드·어느 컴퓨터에서든 그 주소를 열고 코드를 넣으면 됩니다(30일 동안 기억). 홈 화면에 추가하면 앱처럼 열립니다.

## 3. 그다음

| 하고 싶은 것 | 명령 (서버에 ssh 로 접속해서) |
|---|---|
| 주소·코드·엔진 상태 보기 | `bash ~/auto-trading/deploy/status.sh` |
| 최신 코드로 지금 바꾸기 | `sudo systemctl start coin-update` (평소에는 10분마다 자동) |
| 자동 업데이트 기록 보기 | `sudo journalctl -u coin-update -n 50` |
| 자동 업데이트 끄기 / 켜기 | `sudo systemctl disable --now coin-update.timer` / `sudo systemctl enable --now coin-update.timer` |
| 처음부터 다시 설치 | `bash ~/auto-trading/deploy/install.sh` (기록은 그대로, 주소는 바뀜) |
| 엔진 기록 자세히 보기 | `sudo journalctl -u coin-monitor -f` |
| 잠깐 끄기 / 다시 켜기 | `sudo systemctl stop coin-monitor` / `sudo systemctl start coin-monitor` |
| 기록 백업 (내 컴퓨터에서) | `scp -i 키파일 -r ubuntu@서버IP:auto-trading/data/paper ./paper-backup` |

- **자동 업데이트:** `main`에 새 코드가 올라오면 10분 안에 서버가 받아 다시 켭니다(`deploy/auto_update.sh`). 주소·기록은 그대로이고,
  로그인도 유지됩니다. 제대로 켜지지 않으면 이전 코드로 되돌립니다. `main`의 코드가 그대로 실행되므로 GitHub 2단계 인증을 켜 두세요.
  서비스 설정 자체(`install.sh` 안의 내용)가 바뀐 경우에만 `install.sh`를 직접 다시 실행해야 합니다.
- **주소는 터널이 다시 시작될 때(서버 재부팅 등) 바뀝니다.** 그때 `status.sh`로 새 주소를 확인하세요.
  **주소를 고정하려면(무료)** Tailscale Funnel 을 한 번 켜 둡니다. 재부팅·재설치 뒤에도 주소가 그대로입니다.
  ```bash
  curl -fsSL https://tailscale.com/install.sh | sh
  sudo tailscale up                    # 나오는 링크에서 로그인
  sudo tailscale funnel --bg 8765      # https://서버이름.….ts.net 주소가 나온다
  ```
  Tailscale 사이트의 기기 목록에서 이 서버의 **Disable key expiry** 도 눌러 둡니다(안 하면 몇 달 뒤 로그인이 풀림).
- 접속 코드를 바꾸면 모든 기기의 로그인이 풀립니다. 바꾸려면 `rm ~/auto-trading/crypto_live/.pin && sudo systemctl restart coin-monitor` 뒤 `status.sh`.
- 기록(`data/paper/`)은 그 서버에만 있습니다. 가끔 백업하세요.

## #16 뉴스 실험 준비 (Claude Code 로그인, 한 번만)

#16은 서버에서 Claude Code(구독 로그인, Haiku)를 불러 기사를 읽습니다. 사용자가 고른 방식이라 추가 비용은 없지만,
**평소 Claude 사용 한도를 함께 씁니다**(하루 수십 번, 한 번에 기사 최대 25건을 묶어 보냄).

1. **내 컴퓨터(브라우저 있는 곳)** 에서 Claude Code 를 열고 `claude setup-token` → 화면에 나오는 1년짜리 토큰을 복사.
   (토큰은 비밀번호와 같습니다. 채팅·커밋에 붙여 넣지 마세요.)
2. **서버에서:**
   ```bash
   curl -fsSL https://claude.ai/install.sh | bash          # Claude Code 설치 (~/.local/bin/claude)
   nano ~/auto-trading/.env                                 # 아래 한 줄 넣고 저장
   #   CLAUDE_CODE_OAUTH_TOKEN=복사한토큰
   chmod 600 ~/auto-trading/.env
   ```
   `.env`에 `ANTHROPIC_API_KEY`가 있어도 엔진은 그 키를 쓰지 않고 구독 로그인으로 부릅니다.
3. 서비스가 `.env`를 읽게 하기 — `deploy/install.sh`를 다시 실행하거나, 이미 설치한 서버라면:
   ```bash
   sudo sed -i '/^Environment=PYTHONUNBUFFERED=1/a EnvironmentFile=-/home/ubuntu/auto-trading/.env' /etc/systemd/system/coin-monitor.service
   sudo systemctl daemon-reload && sudo systemctl restart coin-monitor
   ```
4. 확인: 모의 투자 화면 맨 아래 **#16 LLM 뉴스 스윙** 카드에 'LLM이 읽음' 숫자가 늘면 정상. 오류가 나면 카드에 빨간 줄로 나옵니다.

## 공모주 달력 (#39) — 준비할 것 없음

그대로 두면 됩니다. 켜지고 1분쯤 뒤부터 '공모주' 화면에 일정이 나옵니다.
**안 해도 되는 선택:** '한 사람이 번 돈'(실제로 받은 주식 수 기준)까지 보려면, 위와 같은 방법으로 `.env`에 `DART_API_KEY=내DART키` 한 줄을 넣고
`sudo systemctl restart coin-monitor`. 키는 채팅·커밋에 붙여 넣지 마세요.

## 차익 관찰 화면 켜기 (/arb)

국내 거래소 4곳(업비트·빗썸·코인원·코빗)의 호가를 받아 차익 틈과 모의 체결을 기록하고, **서버 주소 뒤에 `/arb`** 를 붙이면 결과가 보입니다
(예: `https://….trycloudflare.com/arb`, 모의 투자 화면의 '차익' 링크). 접속 코드가 있어야 열립니다. 주문은 내지 않습니다.

이미 설치한 서버에서는 한 번만:
```bash
cd ~/auto-trading && git pull && .venv/bin/pip install -q -e .        # websockets 설치
sudo sed -i 's/--public --engine$/--public --engine --arb/' /etc/systemd/system/coin-monitor.service
sudo systemctl daemon-reload && sudo systemctl restart coin-monitor
```
기록은 `data/paper/arb.db`에 쌓입니다. 끄려면 위 줄에서 `--arb`를 지우고 다시 시작합니다.

## 다른 사람에게 보여 주기 (/share)

서버 주소 뒤에 **`/share`** 를 붙인 주소(예: `https://….trycloudflare.com/share`)는 **접속 코드 없이 누구나** 볼 수 있는 구경용 성적표입니다.

- 보이는 것: 전략 이름과 한 줄 설명, 시작일, 수익률, 비교 기준보다 얼마나 앞섰는지, 거래 횟수.
- 안 보이는 것: 들고 있는 종목과 회사 이름, 내 판단과 이유, 내 계좌, 뉴스, 실시간 단타, #36. 누를 수 있는 버튼도 없습니다.
- 10분에 한 번만 새로 만듭니다. **접속 코드는 알려 주지 마세요**(코드가 있으면 '내 판단'을 바꿀 수 있어 시험이 망가집니다).
- 무료 터널 주소는 터널이 다시 켜지면 바뀌므로, 그때는 새 주소를 다시 보내야 합니다.

## 보안

- 화면 서버는 `--public` 모드로 돌아갑니다: 서버 안(127.0.0.1)에서만 듣고, **구경용 `/share` 말고는 모든 접속에 12자리 접속 코드**를 묻고,
  8번 틀리면 5분 잠그며, 로그인 쿠키는 HTTPS 에서만 보냅니다.
- 보이는 것은 가짜 돈 모의 투자 기록과 공개 시세뿐이고, 서버에는 거래소 키가 없습니다.
- **실제 계좌를 연결할 때는 이 방식을 쓰지 않습니다**(README의 원칙 그대로).

## 잘 안 될 때

- 화면 서버가 `active`가 아니면: `sudo journalctl -u coin-monitor -n 50`로 오류를 보세요.
- 엔진 상태 카드에 해외 가격이 "OKX 선물"이 아니라 "바이낸스 …"로 나오면 OKX 연결이 안 되는 것입니다(그 기록은 채점 제외).
- 오라클이 "Out of capacity"라고 하면 잠시 뒤 다시 시도하거나 E2.1.Micro를 고르세요.

---

## 임시: 허깅페이스 Spaces 로 화면만 띄우기 (카드·SSH 필요 없음)

**화면을 보는 용도**입니다. 기록이 쉽게 지워지므로 정식 기록은 오라클 서버에서 쌓으세요.

- 계산은 정식 서버와 똑같지만, 무료 공간은 **다시 시작하면 기록이 지워지고**, **48시간 아무도 안 열면 잠듭니다**(열면 다시 깨어남, 기록은 처음부터).

### 만드는 순서 (웹 화면에서 5분)

1. https://huggingface.co 가입 → 오른쪽 위 프로필 → **New Space**.
2. Space name: 예) `coin-monitor` · SDK: **Docker** → **Blank** · Hardware: **CPU basic (free)** · **Public** → Create Space.
3. Space 의 **Settings → Variables and secrets → New secret**
   - Name: `CRYPTO_LIVE_PIN` · Value: **직접 정한 숫자 12자리 이상** (이게 접속 코드. 남에게 알려 주지 말 것)
4. **Files → + Add file → Create a new file** → 파일 이름 `Dockerfile` →
   깃허브의 [`deploy/hf/Dockerfile`](https://github.com/1jealy/auto-trading/blob/main/deploy/hf/Dockerfile) 내용을 그대로 붙여 넣고 **Commit**.
5. 몇 분 뒤 상태가 **Running** 이 되면, Space 오른쪽 위 **⋮ → Embed this Space** 에 나오는 **Direct URL**
   (`https://아이디-coin-monitor.hf.space`) 뒤에 `/paper.html` 을 붙여 엽니다.
   - Space 페이지(huggingface.co/spaces/…) 안에 끼워진 화면에서는 로그인이 유지되지 않습니다. 꼭 Direct URL 로 여세요.
6. 접속 코드(3번에서 정한 숫자)를 넣으면 끝. 폰에서는 홈 화면에 추가해 두면 편합니다.

- 코드를 고친 뒤 최신으로 바꾸려면: Space **Settings → Restart** (기록은 지워짐).
- 오류가 나면 Space 의 **Logs** 탭 내용을 보면 됩니다.
