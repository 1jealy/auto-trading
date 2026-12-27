#!/usr/bin/env bash
# 서버 기록을 밖에서 읽을 수 있게 한다: 바뀌지 않는 주소(Tailscale Funnel) + 읽기 전용 열쇠.
#
#   bash ~/auto-trading/deploy/remote_read.sh        # 둘 다 준비하고 새 열쇠를 한 번 보여 준다
#   bash ~/auto-trading/deploy/remote_read.sh key    # 열쇠만 새로 만든다(이전 열쇠는 바로 못 쓰게 됨)
#   bash ~/auto-trading/deploy/remote_read.sh off    # 열쇠를 없앤다(주소와 접속 코드는 그대로)
#
# - 열쇠로는 모의 투자 기록 조회만 된다. '내 판단' 저장·계좌·화면은 열리지 않는다(crypto_live/server.py 의 READ_PATHS).
# - 서버에는 열쇠가 아니라 되돌릴 수 없는 값(sha256)만 저장한다. 잃어버리면 새로 만든다.
# - 주소를 여는 것은 화면 서버(8765) 하나뿐이다. 다른 포트나 SSH 는 열지 않는다.
set -euo pipefail

DIR="${AUTOTRADE_DIR:-$(cd "$(dirname "$0")/.." && pwd)}"
PORT="${AUTOTRADE_PORT:-8765}"
KEY_FILE="$DIR/crypto_live/.readkey"

say() { printf '\n\033[1m== %s\033[0m\n' "$*"; }
state() { sudo tailscale status --json 2>/dev/null | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d.get("BackendState",""), (d.get("Self") or {}).get("DNSName","").rstrip("."))' 2>/dev/null || true; }
code() {  # $1 = 열쇠(없으면 빈 값), $2 = 주소. 열쇠가 프로그램 목록에 보이지 않게 표준 입력으로 넘긴다
  { [ -z "$1" ] || printf 'header = "Authorization: Bearer %s"\n' "$1"; } | curl -s -m 15 -o /dev/null -w '%{http_code}' -K - "$2" || true
}

fixed_address() {
  say "1/3 고정 주소 프로그램(Tailscale) 설치"
  if command -v tailscale >/dev/null; then echo "이미 설치됨"; else curl -fsSL https://tailscale.com/install.sh | sh; fi

  say "2/3 로그인과 주소 열기"
  if [ "$(state | cut -d' ' -f1)" != Running ]; then
    echo "아래에 나오는 링크를 휴대폰이나 컴퓨터에서 열어 로그인하면 자동으로 이어집니다."
    # 주소 이름은 공개 인증서 목록에 실리므로 무엇인지 드러나지 않는 이름을 쓴다. DNS 설정은 건드리지 않는다
    sudo tailscale up --accept-dns=false --hostname="box-$(od -An -N2 -tx1 /dev/urandom | tr -d ' \n')"
  fi
  echo "링크가 또 나오면 열어서 Funnel 사용을 허용합니다(처음 한 번)."
  sudo tailscale funnel --bg "$PORT"
  HOST=$(state | cut -d' ' -f2)
  [ -n "$HOST" ] || { echo "주소를 확인하지 못했습니다. 'sudo tailscale funnel status' 결과를 확인합니다."; exit 1; }
}

new_key() {
  say "읽기 전용 열쇠 만들기"
  local key tmp got
  key=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')
  tmp=$(mktemp "$KEY_FILE.XXXXXX")   # mktemp 는 나만 읽을 수 있게 만든다
  printf '%s' "$key" | sha256sum | cut -d' ' -f1 > "$tmp"
  mv -f "$tmp" "$KEY_FILE"
  got="$(code "$key" "http://127.0.0.1:$PORT/api/paper/health") $(code "" "http://127.0.0.1:$PORT/api/paper/health") $(code "$key" "http://127.0.0.1:$PORT/api/account")"
  if [ "$got" != "200 401 401" ]; then
    rm -f "$KEY_FILE"
    echo "열쇠 확인 실패(열쇠 있음/없음/계좌: $got, 정상은 200 401 401). 열쇠를 지웠습니다."
    echo "서버가 아직 새 코드로 바뀌지 않았을 수 있습니다: sudo systemctl start coin-update 뒤 다시 실행합니다."
    exit 1
  fi
  echo "확인: 열쇠가 있으면 기록 조회만 열리고, 없으면 막힘"
  echo
  echo "  읽기 열쇠 : $key"
  echo
  echo "  지금만 보입니다. 채팅·커밋에 붙여 넣지 말고, 비밀 보관함 입력 창에만 넣습니다."
}

case "${1:-all}" in
  all)
    fixed_address
    new_key
    say "3/3 밖에서 열리는지 확인 (처음에는 몇 분 걸림)"
    ok=0
    for _ in $(seq 1 "${REMOTE_READ_TRIES:-20}"); do
      if [ "$(code "" "https://$HOST/login.html")" = 200 ]; then ok=1; break; fi
      sleep "${REMOTE_READ_WAIT:-15}"
    done
    [ "$ok" = 1 ] && echo "열림" || echo "아직 열리지 않음. 주소가 퍼지는 데 10분쯤 걸릴 수 있습니다."
    echo
    echo "  고정 주소 : https://$HOST/paper.html"
    echo
    echo "  남은 일: https://login.tailscale.com/admin/machines 에서 이 서버의 ⋯ → Disable key expiry"
    echo "           (누르지 않으면 180일 뒤 로그인이 풀려 주소가 닫힘)" ;;
  key) new_key ;;
  off) rm -f "$KEY_FILE"; echo "읽기 열쇠를 없앴습니다. 주소와 접속 코드는 그대로입니다." ;;
  *) echo "사용법: bash deploy/remote_read.sh [key|off]"; exit 2 ;;
esac
