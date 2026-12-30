"""국내 일봉 받기: 네이버 한도(3000일)를 넘지 않고, 앞이 잘리면 조용히 넘어가지 않는다."""
import pandas as pd
import pytest
import requests

from autotrade import data


@pytest.fixture()
def naver(monkeypatch):
    asked = []

    def get(url, params=None, timeout=None):
        n = params["count"]
        asked.append(n)
        r = requests.Response()
        r.status_code, r.encoding = (200 if n <= 3000 else 403), "utf-8"
        days = pd.bdate_range(end="2026-12-30", periods=n)
        r._content = "".join(f'<item data="{d:%Y%m%d}|{i}|{i + 2}|{i - 1}|{i + 1}|{i * 10}" />\n' for i, d in enumerate(days, 1)).encode()
        return r
    monkeypatch.setattr(requests, "get", get)
    return asked


def test_asks_only_what_is_needed_and_reads_columns(naver):
    d = data.daily("069500", "2026-12-01", "2026-12-29")
    assert naver[0] < 200 and list(d.columns) == ["Open", "High", "Low", "Close", "Volume"]
    assert d.index[0] == pd.Timestamp("2026-12-01") and d.index[-1] == pd.Timestamp("2026-12-29")
    r = d.iloc[0]
    assert (r.High - r.Open, r.Low - r.Open, r.Close - r.Open, r.Volume / r.Open) == (2, -1, 1, 10)


def test_never_asks_over_the_limit_and_says_so_when_cut(naver):
    with pytest.raises(ValueError, match="3000거래일까지만"):
        data.daily("069500", "2003-01-01")
    assert naver == [3000]


def test_load_prices_uses_it(naver):
    p = data.load_prices(["069500", "229200"], "2026-12-01")
    assert p.tickers == ["069500", "229200"] and len(p.dates) > 15


def test_tests_cannot_reach_the_internet():
    with pytest.raises(BaseException, match="인터넷"):
        requests.get("https://example.com", timeout=3)
