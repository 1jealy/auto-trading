#!/usr/bin/env bash
# #16 뉴스 판독 준비: Claude Code 설치 → 구독 로그인 토큰 저장 → 시험 호출 → 다시 켜기.
#
#   bash ~/auto-trading/deploy/news_setup.sh        # 준비(다시 실행하면 토큰만 새로 바꿈)
#   bash ~/auto-trading/deploy/news_setup.sh token  # 이미 받은 토큰만 붙여 넣기(설치·로그인 건너뜀)
#   bash ~/auto-trading/deploy/news_setup.sh off    # 토큰을 지우고 뉴스 판독을 멈춤
#
# - 토큰은 서버의 .env 에만 저장하고 화면에 보이지 않는다. 시험 호출에 성공해야 저장한다.
# - 판독 규칙(질문·모델)은 건드리지 않는다(docs/experiments.md #16).
set -euo pipefail

DIR="${AUTOTRADE_DIR:-$(cd "$(dirname "$0")/.." && pwd)}"
ENV_FILE="$DIR/.env"
UNIT="${NEWS_UNIT:-/etc/systemd/system/coin-monitor.service}"
PY="${NEWS_PYTHON:-$DIR/.venv/bin/python}"
export PATH="$HOME/.local/bin:$PATH" DISABLE_AUTOUPDATER=1

say() { printf '\n\033[1m== %s\033[0m\n' "$*"; }

save_token() {  # $1 = 새 토큰(빈 값이면 지우기만). 다른 줄은 그대로 둔다
  local tmp
  tmp=$(mktemp "$ENV_FILE.XXXXXX")   # mktemp 는 나만 읽을 수 있게 만든다
  if [ -f "$ENV_FILE" ]; then sed -e '/^CLAUDE_CODE_OAUTH_TOKEN=/d' -e '$a\' "$ENV_FILE" > "$tmp"; fi
  [ -z "$1" ] || printf 'CLAUDE_CODE_OAUTH_TOKEN=%s\n' "$1" >> "$tmp"
  mv -f "$tmp" "$ENV_FILE"
}

restart() {
  if ! grep -q '^EnvironmentFile=' "$UNIT"; then   # 예전에 설치한 서버
    sudo sed -i "/^\[Service\]/a EnvironmentFile=-$ENV_FILE" "$UNIT"
    sudo systemctl daemon-reload
  fi
  sudo systemctl restart coin-monitor
}

setup() {
  say "1/4 Claude Code 설치"
  if command -v claude >/dev/null; then
    echo "이미 설치됨"
  else
    echo "몇 분 걸릴 수 있고, 받는 동안 아무것도 나오지 않습니다."
    curl -fsSL https://claude.ai/install.sh | bash
    command -v claude >/dev/null || { echo "설치되지 않았습니다. 위에 'Killed'가 보이면 메모리 부족입니다. 다시 실행합니다."; exit 1; }
  fi

  say "2/4 구독 로그인"
  echo "링크가 나오면 휴대폰이나 컴퓨터에서 열어 허용하고, 받은 코드를 여기에 붙여 넣습니다."
  echo "마지막에 나오는 sk-ant-oat 로 시작하는 토큰을 복사합니다."
  echo
  claude setup-token || { echo "로그인을 마치지 못했습니다. 다시 실행합니다."; exit 1; }

  paste_token
}

paste_token() {
  say "3/4 토큰 붙여 넣기"
  # 로그인 화면이 켜 둔 '창 전환 알림'을 끈다. 켜져 있으면 창을 오갈 때 ESC[O 같은 신호가 토큰에 섞인다
  [ ! -t 1 ] || printf '\033[?1004l\033[?2004l'
  echo "복사한 토큰을 붙여 넣고 엔터를 두 번 누릅니다. 화면에는 보이지 않습니다."
  local token="" line
  while IFS= read -rs line; do   # 좁은 화면에서 복사하면 여러 줄로 나뉘므로 빈 줄이 나올 때까지 이어 붙인다
    line=$(printf '%s' "$line" | sed $'s/\033\\[[0-9;?]*[A-Za-z~]//g' | tr -d '[:space:][:cntrl:]')   # 터미널 신호·공백 제거
    if [ -z "$line" ]; then [ -z "$token" ] && continue || break; fi
    token+="$line"
  done
  [[ "$token" != *sk-ant-oat* ]] || token="sk-ant-oat${token##*sk-ant-oat}"   # 앞에 'export …=' 이 같이 붙어도 됨
  if ! [[ "$token" =~ ^sk-ant-oat[A-Za-z0-9_-]{40,}$ ]]; then
    echo "토큰 모양이 아닙니다(받은 글자 ${#token}개). 저장하지 않았습니다."
    echo "토큰을 다시 복사한 뒤 실행합니다: bash ~/auto-trading/deploy/news_setup.sh token"; exit 1
  fi

  say "4/4 시험 호출 (지어낸 기사 1건)"
  # 토큰은 환경 변수로만 넘긴다(프로그램 목록에 보이지 않게)
  if ! (cd "$DIR" && CLAUDE_CODE_OAUTH_TOKEN="$token" "$PY" -m autotrade.paper.news); then
    echo "시험 호출에 실패해 토큰을 저장하지 않았습니다."
    echo "토큰이 잘렸을 수 있습니다. 다시 복사해 실행합니다: bash ~/auto-trading/deploy/news_setup.sh token"; exit 1
  fi
  save_token "$token"
  restart
  echo
  echo "끝. 회사 이름이 든 새 기사가 나오면 뉴스 화면의 'LLM 판독' 숫자가 늘어납니다."
  echo "토큰은 1년 뒤 끝납니다. 그때 이 명령을 다시 실행합니다."
}

case "${1:-all}" in
  all) setup ;;
  token) paste_token ;;
  off) save_token ""; restart; echo "토큰을 지웠습니다. 새 기사는 '못 읽음'으로 남습니다. 토큰 자체는 claude.ai 설정에서 취소합니다." ;;
  *) echo "사용법: bash deploy/news_setup.sh [token|off]"; exit 2 ;;
esac
