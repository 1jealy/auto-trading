"""깃허브 공개 주소에 올릴 기록 화면을 만든다(.github/workflows/public-page.yml 이 한 시간마다 돌린다).

    python scripts/build_public.py out        # out/index.html, daily.csv, funding.csv, status.json

- 서버 기록을 쓰지 않는다: 느린 전략은 공개 시세만 있으면 시작일부터 다시 계산할 수 있다(slow.replay). 키·비밀 정보가 필요 없다.
- 화면에 나오는 것은 autotrade.paper.share 가 고른 것뿐이다. 사람 판단(#33)·초 단위 거래(#17·#18)는 서버에만 있어 뺀다.
- OKX 는 펀딩비를 3개월치만 주므로 받은 것을 funding.csv 에 쌓는다. out 폴더에 지난번 파일이 있으면 이어 붙인다.
- 못 받은 자료가 있으면 하루까지는 지난 화면을 그대로 두고 status.json 에만 적는다.
"""

from __future__ import annotations

import csv
import io
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

os.environ["PAPER_DATA_DIR"] = tempfile.mkdtemp()  # 진짜 기록 폴더(data/paper)를 건드리지 않게, 불러오기 전에 정한다

import pandas as pd  # noqa: E402

from autotrade.paper import share, slow  # noqa: E402
from autotrade.paper.feeds import Feeds  # noqa: E402
from autotrade.paper.run import FUNDING_SOURCE, compute_slow  # noqa: E402
from autotrade.paper.store import Store  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
HIDE = frozenset({"s33"})  # 사람 판단이 없으면 #31 과 똑같아져 틀린 기록이 된다
KEEP_OLD = 24 * 3600.0     # 자료를 못 받았을 때 지난 화면을 그대로 두는 시간(초)


def read_funding(path: Path) -> pd.Series | None:
    if not path.exists():
        return None
    df = pd.read_csv(path)
    return pd.Series(df["rate"].to_numpy(), index=pd.to_datetime(df["time"]))


def daily_csv(data: dict) -> str:
    """날짜별 수익률(화면에 나오는 것과 같은 값)."""
    rows = [r for r in share.public_rows(share.scoreboard({}, data)) if r["key"] not in HIDE]
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(["date", "key", "name", "return"])
    names = {r["key"]: r["name"] for r in rows}
    for key, days in share.public_daily(rows, data["items"]).items():
        w.writerows([d, key, names[key], f"{v:.5f}"] for d, v in days.items())
    return "\ufeff" + out.getvalue()  # 엑셀에서 한글이 깨지지 않게


def failed(data: dict) -> dict[str, str]:
    return {k: it["error"] for k, it in data["items"].items() if it.get("error") and k not in HIDE and k not in share.HIDE_HOME}


def write(out: Path, data: dict, funding: pd.Series | None, now: float) -> str:
    """파일을 쓰고 한 줄 결과를 돌려준다."""
    out.mkdir(parents=True, exist_ok=True)
    status = out / "status.json"
    old = json.loads(status.read_text(encoding="utf-8")) if status.exists() else {}
    bad, page_at = failed(data), old.get("page", 0.0)
    keep = bool(bad) and (out / "index.html").exists() and now - page_at < KEEP_OLD
    if not keep:
        (out / "index.html").write_text(share.build({}, data, None, now, public=True, hide=HIDE), encoding="utf-8")
        (out / "daily.csv").write_text(daily_csv(data), encoding="utf-8")
        page_at = now
    if funding is not None and len(funding):
        pd.DataFrame({"time": funding.index.strftime("%Y-%m-%d %H:%M:%S"), "rate": funding.to_numpy()}).to_csv(out / "funding.csv", index=False)
    shutil.copyfile(ROOT / "crypto_live" / "static" / "icons" / "icon-192.png", out / "icon.png")
    (out / ".nojekyll").write_text("", encoding="utf-8")
    status.write_text(json.dumps({"checked": now, "page": page_at, "failed": bad}, ensure_ascii=False, indent=1), encoding="utf-8")
    return ("지난 화면 유지" if keep else "새로 만듦") + (f" · 못 받음 {', '.join(sorted(bad))}" if bad else "")


def main(out: Path) -> None:
    store = Store(Path(os.environ["PAPER_DATA_DIR"]) / "public.db")
    saved = read_funding(out / "funding.csv")
    if saved is not None:
        store.add_funding(saved, FUNDING_SOURCE)
    data = compute_slow(Feeds(), store)
    if failed(data):  # 잠깐 막힌 것일 수 있으니 한 번만 더
        time.sleep(20)
        data = compute_slow(Feeds(), store)
    print(write(out, data, store.funding(FUNDING_SOURCE), time.time()))
    if len(data["items"]) != len(slow.SPECS):
        raise SystemExit("계산하지 못한 전략이 있습니다.")


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "out"))
