from __future__ import annotations

import socket

import numpy as np
import pandas as pd
import pytest

from autotrade.data import Prices


def make_prices(n_days: int = 300, tickers=("A", "B", "C"), seed: int = 0) -> Prices:
    """네트워크 없이 쓰는 가짜 일봉 데이터 (랜덤워크)."""
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2020-01-01", periods=n_days)
    close = pd.DataFrame(
        100 * np.exp(np.cumsum(rng.normal(0, 0.02, (n_days, len(tickers))), axis=0)),
        index=dates,
        columns=list(tickers),
    )
    gap = np.exp(rng.normal(0, 0.005, close.shape))
    open_ = close.shift(1).bfill() * gap
    return Prices(open_, close)


def constant_prices(n_days: int, open_: float, close: float, ticker: str = "A") -> Prices:
    dates = pd.bdate_range("2020-01-01", periods=n_days)
    return Prices(
        pd.DataFrame({ticker: open_}, index=dates, dtype=float),
        pd.DataFrame({ticker: close}, index=dates, dtype=float),
    )


# 시험은 인터넷에 나가지 않는다: 느려지고, 거래소·자료 제공처가 멈추면 코드와 상관없이 실패하기 때문.
LOCAL = {"127.0.0.1", "localhost", "::1", "0.0.0.0", "", None}
_real = socket.getaddrinfo


class NoInternet(AssertionError):
    pass


def _local_only(host, *a, **k):
    name = host.decode() if isinstance(host, bytes) else host
    if name not in LOCAL:
        raise NoInternet(f"시험이 인터넷({name})에 나가려 함. 가짜 자료를 쓸 것")
    return _real(host, *a, **k)


@pytest.fixture(autouse=True)
def no_internet(monkeypatch):
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        monkeypatch.delenv(name, raising=False)  # 대리 서버가 127.0.0.1 이면 막은 것을 지나가 버린다
    monkeypatch.setattr(socket, "getaddrinfo", _local_only)
