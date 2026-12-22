"""실시간 그래프용 최근 시세 띠. 엔진이 이미 받은 값을 메모리에 10분만 들고 있는다(새 요청·파일 쓰기 없음).

표시용이다. 단타 규칙(scalp.py)은 이 값을 쓰지 않는다.
"""

from __future__ import annotations

import threading
from collections import deque

KEEP = 600.0  # 초


class Tape:
    def __init__(self, keep: float = KEEP) -> None:
        self.keep = keep
        self.rows: dict[str, deque] = {}
        self.lock = threading.Lock()  # 엔진이 쓰는 동안 화면이 읽는다

    def add(self, coin: str, t: float, g: float, ask: float, bid: float) -> None:
        with self.lock:
            q = self.rows.setdefault(coin, deque())
            q.append((round(t, 2), g, ask, bid))
            while q[0][0] < t - self.keep:
                q.popleft()

    def since(self, coin: str, t: float) -> list[tuple]:
        """t 뒤에 생긴 점만 (화면은 처음 한 번만 전부 받고, 그 뒤로는 새 점만 받는다)."""
        out = []
        with self.lock:
            for r in reversed(self.rows.get(coin, ())):
                if r[0] <= t:
                    break
                out.append(r)
        return out[::-1]

    def clip(self, coin: str, a: float, b: float) -> list[tuple]:
        """거래 하나를 다시 볼 수 있게 a~b 사이만 떼어 낸다."""
        return [r for r in self.since(coin, a - 1e-9) if r[0] <= b]

    def ratio(self, coin: str) -> float | None:
        """해외 가격(달러)을 업비트 가격(원) 높이에 맞추는 배수 = 최근 10분 (업비트 가운데 값 ÷ 해외)의 가운데 값."""
        with self.lock:
            rows = list(self.rows.get(coin, ()))[::8]
        xs = sorted((ask + bid) / 2 / g for _, g, ask, bid in rows)
        return xs[len(xs) // 2] if xs else None


TAPE = Tape()
