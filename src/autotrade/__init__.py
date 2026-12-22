"""개인용 주식 자동매매 연구 패키지.

자주 쓰는 이름은 처음 쓸 때 불러온다. 호가만 다루는 프로그램(차익 관찰)이 pandas 까지 올려 메모리를 먹지 않게 하려는 것.
"""

from importlib import import_module

_WHERE = {"CostModel": "config", "Prices": "data", "BacktestResult": "engine", "run_backtest": "engine",
          "summarize": "metrics", "compare": "metrics"}
__all__ = list(_WHERE)


def __getattr__(name: str):
    if name not in _WHERE:
        raise AttributeError(f"module 'autotrade' has no attribute {name!r}")
    return getattr(import_module(f"autotrade.{_WHERE[name]}"), name)
