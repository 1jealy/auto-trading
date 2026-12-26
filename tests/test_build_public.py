"""깃허브 공개 주소에 올릴 화면 만들기: 숨길 것이 새지 않고, 자료를 못 받아도 화면이 망가지지 않아야 한다."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pandas as pd
import pytest

from test_share import CURVE, SECRET, _item

T = 1_798_200_000.0


@pytest.fixture()
def mod(monkeypatch):
    monkeypatch.setenv("PAPER_DATA_DIR", "keep")  # 불러오면서 바꾸는 값을 시험 뒤에 되돌린다
    spec = importlib.util.spec_from_file_location("build_public", Path(__file__).parents[1] / "scripts" / "build_public.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _data(**bad):
    items = {k: {**_item(k, "#" + k, controls=["c_btc2"]), "curve": CURVE} for k in ("s31", "s33", "s36")}
    items["c_btc2"] = {**_item("c_btc2", "비트코인 그냥 보유", kind="control"), "curve": CURVE}
    for k, e in bad.items():
        items[k] = {"key": k, "name": "#" + k, "kind": "strategy", "controls": [], "error": e}
    return {"updated": T, "items": items}


def test_page_and_csv_leave_out_judgement_and_hidden(mod, tmp_path):
    f = pd.Series([1e-4, 2e-4], index=pd.to_datetime(["2026-12-24 16:00", "2026-12-25 00:00"]))
    assert mod.write(tmp_path, _data(), f, T) == "새로 만듦"
    html, table = (tmp_path / "index.html").read_text(encoding="utf-8"), (tmp_path / "daily.csv").read_text(encoding="utf-8-sig")
    assert not [s for s in SECRET if s in html + table] and "<script" not in html and 'src="/' not in html and 'href="/' not in html
    assert "#s31" in html and "#s33" not in html and "#s36" not in html
    assert {line.split(",")[1] for line in table.splitlines()[1:]} == {"s31", "c_btc2"} and "10340000" not in table
    assert mod.read_funding(tmp_path / "funding.csv").equals(f.rename_axis("time")) or list(mod.read_funding(tmp_path / "funding.csv").items()) == list(f.items())
    assert (tmp_path / ".nojekyll").exists() and (tmp_path / "icon.png").exists()


def test_missing_data_keeps_the_last_page_for_a_day(mod, tmp_path):
    mod.write(tmp_path, _data(), None, T)
    before = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert mod.write(tmp_path, _data(s31="막힘"), None, T + 3600) == "지난 화면 유지 · 못 받음 s31"
    assert (tmp_path / "index.html").read_text(encoding="utf-8") == before
    assert json.loads((tmp_path / "status.json").read_text(encoding="utf-8")) == {"checked": T + 3600, "page": T, "failed": {"s31": "막힘"}}
    assert mod.write(tmp_path, _data(s31="막힘"), None, T + 90_000).startswith("새로 만듦")
    html = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert "자료를 받지 못했어요" in html and "막힘" not in html


def test_workflow_uses_no_secret_and_only_writes_the_page_branch():
    text = (Path(__file__).parents[1] / ".github" / "workflows" / "public-page.yml").read_text(encoding="utf-8")
    assert "secrets." not in text and "pull_request" not in text and text.count("git push") == 1 and "HEAD:gh-pages" in text
