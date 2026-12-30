"""1분봉을 parquet 으로 읽어도 CSV 로 읽은 것과 완전히 같다."""
import os
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import exp44_fetch as f  # noqa: E402

ROWS = "1577836800000,7189.43,7190.52,0.00001234,7186.1,{v},x\n1577836860000,0.1,0.3,0.1,0.2999999999999999,1.5,x\n"


def test_parquet_copy_is_identical_and_follows_the_csv(tmp_path, monkeypatch):
    c = tmp_path / "A-2020-01-01.csv"
    c.write_text("open_time,open,high,low,close,volume,z\n" + ROWS.format(v=96.397))
    first = f.read(c)
    assert (tmp_path / "A-2020-01-01.parquet").exists() and c.exists() and not list(tmp_path.glob("*.tmp"))
    with monkeypatch.context() as m:
        m.setattr(f, "_read_csv", lambda x: (_ for _ in ()).throw(AssertionError("CSV 를 다시 읽음")))
        pd.testing.assert_frame_equal(first, f.read(c), check_exact=True, check_freq=False)
    c.write_text(ROWS.format(v=5))  # 원본이 바뀌면 다시 읽는다
    t = (tmp_path / "A-2020-01-01.parquet").stat().st_mtime_ns + 10**9
    os.utime(c, ns=(t, t))
    assert f.read(c)["volume"].iloc[0] == 5
