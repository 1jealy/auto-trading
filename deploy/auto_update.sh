#!/usr/bin/env bash
# main 에 새 코드가 올라왔으면 받아서 다시 켠다. coin-update.timer 가 10분마다 실행한다(install.sh 가 설치).
#
# - 새 코드가 없으면 아무것도 하지 않는다. 문서·테스트만 바뀌었으면 다시 켜지 않는다.
# - 다시 켠 뒤 화면과 모의 투자 엔진이 살아나지 않으면 이전 코드로 되돌리고, 그 커밋은 다시 시도하지 않는다.
# - 터널은 건드리지 않으므로 접속 주소가 그대로다. 기록(data/paper/)과 접속 코드도 그대로다.
# 기록 보기: sudo journalctl -u coin-update -n 50
set -uo pipefail

DIR="${AUTOTRADE_DIR:-$(cd "$(dirname "$0")/.." && pwd)}"
PORT="${AUTOTRADE_PORT:-8765}"
WAIT="${AUTO_UPDATE_WAIT:-240}"          # 켜질 때까지 기다리는 최대 시간(초)
SETTLE="${AUTO_UPDATE_SETTLE:-20}"       # 켜진 뒤 이만큼 더 지켜본다(초)
LIVE="$DIR/data/paper/live.json"
BAD="$DIR/.git/auto-update-bad"          # 되돌린 커밋

age() { echo $(( $(date +%s) - $(stat -c %Y "$1" 2>/dev/null || echo 0) )); }
restarts() { systemctl show -p NRestarts --value coin-monitor; }

use_commit() {  # 그 커밋으로 맞추고, 필요한 패키지가 바뀌었으면 설치
  local from; from=$(git -C "$DIR" rev-parse HEAD)
  git -C "$DIR" reset -q --hard "$1" || return 1
  if ! git -C "$DIR" diff --quiet "$from" "$1" -- pyproject.toml; then
    "$DIR/.venv/bin/pip" install -q -e "$DIR" || return 1
  fi
}

restart_ok() {  # 다시 켜고 정상인지 확인. $1=1 이면 엔진 기록 파일이 새로 써지는지도 본다
  local since n end
  since=$(date +%s)
  sudo -n systemctl restart coin-monitor || return 1
  n=$(restarts); end=$((since + WAIT))
  until curl -fsS -m 5 -o /dev/null "http://127.0.0.1:$PORT/login.html" 2>/dev/null \
        && { [ "$1" = 0 ] || [ "$(stat -c %Y "$LIVE" 2>/dev/null || echo 0)" -gt "$since" ]; }; do
    [ "$(date +%s)" -lt "$end" ] || { echo "시간 안에 켜지지 않음"; return 1; }
    sleep 2
  done
  sleep "$SETTLE"
  systemctl is-active -q coin-monitor && [ "$(restarts)" = "$n" ] || { echo "켜졌다가 다시 꺼짐"; return 1; }
  if sudo -n journalctl -u coin-monitor --since "@$since" --no-pager -o cat | grep -E '(모의 투자 엔진|차익 관찰)을 켜지 못했습니다'; then return 1; fi
}

main() {
  exec 9>"$DIR/.git/auto-update.lock"
  flock -n 9 || { echo "이미 업데이트하는 중"; exit 0; }

  git -C "$DIR" fetch -q origin main || { echo "GitHub 에서 받지 못함. 다음에 다시 시도"; exit 0; }
  local old new live=0
  old=$(git -C "$DIR" rev-parse HEAD); new=$(git -C "$DIR" rev-parse origin/main)
  [ "$old" != "$new" ] || exit 0
  [ "$(cat "$BAD" 2>/dev/null)" != "$new" ] || exit 0

  echo "새 코드: ${old:0:7} → ${new:0:7}"
  if git -C "$DIR" diff --quiet "$old" "$new" -- . ':!docs' ':!tests' ':!deploy' ':!android' ':!*.md'; then
    use_commit "$new" && echo "문서·테스트·설치 파일만 바뀌어 다시 켜지 않음"
    exit
  fi

  # 엔진이 방금까지 기록하고 있었을 때만 '기록이 이어지는지'를 본다(거래소 장애를 코드 탓으로 돌리지 않게)
  [ "$(age "$LIVE")" -gt 60 ] || live=1
  if use_commit "$new" && restart_ok "$live"; then
    echo "업데이트 완료: ${new:0:7}"
    exit 0
  fi

  echo "새 코드가 제대로 켜지지 않아 되돌림: ${new:0:7} → ${old:0:7}"
  echo "$new" > "$BAD"
  use_commit "$old"
  restart_ok 0 && echo "이전 코드로 다시 켜짐" || echo "이전 코드도 켜지지 않음. 서버를 확인하세요"
  exit 1
}

main "$@"
