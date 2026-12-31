"""관찰 '단타가 될 만한 순간'(scripts/obs_forced_moves.py): 진입 시각·방향·펀딩 부호를 가짜 자료로 확인."""

import importlib.util
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

spec = importlib.util.spec_from_file_location("obs_forced_moves", Path(__file__).resolve().parents[1] / "scripts" / "obs_forced_moves.py")
obs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(obs)
ms = lambda ix: (ix - pd.Timestamp(0)) // pd.Timedelta(milliseconds=1)  # noqa: E731


def world(tmp_path, monkeypatch, close, qv=None, rate=(), oi=None):
    monkeypatch.setattr(obs, "OUT", tmp_path)
    ix = pd.date_range("2023-05-01", periods=len(close), freq="5min")
    op = np.r_[close[0], close[:-1]]
    for sub in ("k", "f", "oi"):
        (tmp_path / sub).mkdir()
    pd.DataFrame({"t": ms(ix), "open": op, "close": close, "qv": 1.0 if qv is None else qv}).to_parquet(tmp_path / "k" / "A_2023-05.parquet")
    pd.DataFrame({"t": ms(pd.DatetimeIndex([t for t, _ in rate])), "rate": [r for _, r in rate]}, dtype=float).to_parquet(tmp_path / "f" / "A_2023-05.parquet")
    if oi is not None:
        for day, g in pd.DataFrame({"t": ix.astype(str), "oi": oi}).groupby(ix.strftime("%Y-%m-%d")):
            g.to_parquet(tmp_path / "oi" / f"A_{day}.parquet")
    d = pd.DataFrame(obs.trades(("2023-05", "A")))
    return ix, op, d


def noise(n=31 * 288):
    return 100 * np.exp(np.cumsum(np.where(np.arange(n) % 2, 1e-4, -1e-4)))


@pytest.mark.parametrize("fall,kind", [(0.95, "T1"), (1.0, "T1_no")])
def test_forced_sale_is_bought_at_the_next_open(tmp_path, monkeypatch, fall, kind):
    c, k = noise(), 3000
    c[k:] *= 0.95
    oi = np.full(len(c), 1000.0)
    oi[k + 1 :] *= fall  # 신호 봉(k)이 끝난 때의 값
    ix, op, d = world(tmp_path, monkeypatch, c, oi=oi)
    assert set(d["kind"]) == {kind} and list(d["t"]) == [ix[k + 1]] * 2
    assert d.set_index("hold")["gross"]["short"] == pytest.approx(op[k + 13] / op[k + 1] - 1)


def test_funding_side_and_payment(tmp_path, monkeypatch):
    c = noise()
    t = pd.Timestamp("2023-05-10 08:00")
    ix, op, d = world(tmp_path, monkeypatch, c, rate=[(t, -0.004), (t + pd.Timedelta(hours=2), -0.001)])
    d = d.set_index("hold")
    i = ix.get_loc(t + pd.Timedelta(minutes=5))
    assert set(d["kind"]) == {"T2"} and set(d["t"]) == {ix[i]}
    assert d["gross"]["short"] == pytest.approx(-(op[i + 10] / op[i] - 1))  # 마이너스 펀딩 → 팔기, 이미 정산된 것은 받지도 내지도 않음
    assert d["gross"]["long"] == pytest.approx(-(op[i + 46] / op[i] - 1) - 0.001)  # 보유 중 마이너스 정산은 판 쪽이 냄


def test_jump_counts_both_sides_once_and_ignores_the_future(tmp_path, monkeypatch):
    c, k = noise(), 3000
    q = np.ones(len(c))
    c[k:] *= 1.06
    q[k] = 200
    (tmp_path / "a").mkdir(), (tmp_path / "b").mkdir()
    ix, _, d = world(tmp_path / "a", monkeypatch, c, qv=q)
    assert sorted(d["kind"].unique()) == ["T3_buy", "T3_sell"] and len(d) == 4 and set(d["t"]) == {ix[k + 1]}
    g = d.groupby("hold")["gross"].sum()
    assert np.allclose(g, 0)
    c2 = c.copy()
    c2[k + 1 :] *= 1.5  # 신호 뒤가 달라도 신호 시각은 같다
    _, _, e = world(tmp_path / "b", monkeypatch, c2, qv=q)
    assert ix[k + 1] in set(e["t"]) and e["t"].min() == ix[k + 1]
