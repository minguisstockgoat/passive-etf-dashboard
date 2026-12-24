import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import window_monitor as W  # noqa: E402


def snap(day, a_sh, b_sh, c_sh=100):
    """A·B·C 세 종목. 주가는 고정(1만원)이라 비중은 수량 비례."""
    rows = [("000010", "AAA", a_sh), ("000020", "BBB", b_sh), ("000030", "CCC", c_sh)]
    tot = sum(s for _, _, s in rows) or 1
    return {"asof": day, "holdings": [
        {"code": c, "name": n, "shares": float(s), "weight": round(s / tot * 100, 2), "amount": s * 10000.0}
        for c, n, s in rows if s]}


# 2027-01 거래일 (신정 1/1 휴장). 효력일 1/15(금).
DAYS = ["2026-12-28", "2026-12-29", "2026-12-30", "2027-01-04", "2027-01-05", "2027-01-06",
        "2027-01-07", "2027-01-08", "2027-01-11", "2027-01-12", "2027-01-13", "2027-01-14", "2027-01-15"]
ETF = {"ticker": "T00001", "name": "테스트", "manager": "X", "market_cap": 1e11, "cap": None}
EV = {"date": "2027-01-15", "estimated": False, "rule": "test"}


class WindowTest(unittest.TestCase):
    def test_offset(self):
        self.assertEqual(W.offset("2027-01-15", "2027-01-15"), 0)
        self.assertEqual(W.offset("2027-01-13", "2027-01-15"), -2)
        self.assertEqual(W.offset("2026-12-31", "2027-01-04"), -1)   # 12/31 연말 폐장 → 다음 거래일 기준
        self.assertEqual(W.offset("2027-01-18", "2027-01-15"), 1)

    def test_split_exit_detected(self):
        # 평소엔 그대로, D-2(1/13)에 BBB 절반 매도, D-1 에 또 일부 → '축소 중' + '사전 매매'
        snaps = [snap(d, 100, 100) for d in DAYS[:10]]
        snaps += [snap("2027-01-13", 100, 50), snap("2027-01-14", 100, 30)]
        w = W.analyse(ETF, EV, snaps, {}, "2027-01-14")
        self.assertEqual(w["state"], "open")
        self.assertEqual(w["early_days"], 1)
        bbb = [s for s in w["stocks"] if s["c"] == "000020"][0]
        self.assertEqual(bbb["status"], "trimming")
        self.assertGreater(bbb["remaining"], 0)
        self.assertEqual(W.signal(w, 1.0), "trimming")

    def test_one_shot_is_not_split(self):
        # 효력일 하루에 BBB 전량 편출 → 분할 아님, 편출
        snaps = [snap(d, 100, 100) for d in DAYS[:12]] + [snap("2027-01-15", 150, 0)]
        w = W.analyse(ETF, EV, snaps, {}, "2027-01-15")
        self.assertFalse(w["split"])
        self.assertEqual(w["main_off"], 0)
        self.assertEqual([s["status"] for s in w["stocks"] if s["c"] == "000020"], ["exited"])
        self.assertEqual(W.signal(w, 1.0), "done")

    def test_far_trade_is_not_early(self):
        # D-9 의 큰 매매는 사전 매매가 아니라 '일정 외 매매'로 분리
        snaps = [snap(d, 100, 100) for d in DAYS[:4]] + [snap(d, 160, 40) for d in DAYS[4:12]]
        w = W.analyse(ETF, EV, snaps, {}, "2027-01-14")
        self.assertEqual(w["early_days"], 0)
        self.assertTrue(w["far"])
        self.assertNotIn("trimming", [s["status"] for s in w["stocks"]])


if __name__ == "__main__":
    unittest.main()
