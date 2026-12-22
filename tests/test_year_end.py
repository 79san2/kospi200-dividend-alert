"""Run with python -m unittest discover -s tests after installing scripts/requirements.txt."""
import sys
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import market_data as market
import update_data as update


class RecordDates(unittest.TestCase):
    today = date(2026, 12, 23)

    def test_dividend_titles(self):
        for title in ["현금ㆍ현물배당을위한주주명부폐쇄(기준일)결정", "[정정] 배당기준일 결정", "현금·현물배당 결정"]:
            self.assertTrue(market.dividend_filing(title))
        for title in ["주주명부폐쇄기간또는기준일설정", "기타경영사항(배당기준일 변경 안내)",
                      "현금ㆍ현물배당을위한주주명부폐쇄(기준일)결정(자회사의 주요경영사항)"]:
            self.assertFalse(market.dividend_filing(title))

    def test_record_only_and_holidays(self):
        row = dict(rcept_no="20261210800942", rcept_dt="20261210", report_nm="현금ㆍ현물배당을위한주주명부폐쇄(기준일)결정")
        main = b'viewDoc("20261210800942", "1", "1", "0", "100", "HTML")'
        html = """<html><body><table><tr><th>1. 배당구분</th><td>결산배당</td></tr>
                  <tr><th>기준일</th><td>2026-12-31</td></tr></table></body></html>"""
        with patch.object(market, "read_url", side_effect=[main, html.encode()]):
            result = market.decision_data(row, self.today, update.exchange_calendars.get_calendar("XKRX"))
        self.assertEqual((result["lastBuyDate"], result["exDate"], result["recordDate"]),
                         ("2026-12-28", "2026-12-29", "2026-12-31"))
        self.assertTrue(result["recordOnly"])
        self.assertNotIn("amount", result)
        self.assertNotIn("paymentDate", result)
        self.assertIn("kind.krx.co.kr", result["tradingSource"])

    def test_issuer_notice(self):
        raw = """<span>2026년 기말배당 대상 권리주주 확정 기준일 안내</span>2026년 12월 7일
        <p>2026년 12월 31일을 기준으로 제58기 정기주주총회 참석 및 2026년 기말배당 대상 권리주주가 확정됨</p>"""
        event = update.year_end_notice(raw.encode(), self.today)
        self.assertEqual(event["recordDate"], "2026-12-31")
        self.assertEqual(event["publishedOn"], "2026-12-07")
        self.assertIsNone(update.year_end_notice(raw.replace("2026", "2025").encode(), self.today))
        self.assertIsNone(update.year_end_notice(raw.replace("기말배당", "정기주총").encode(), self.today))
        self.assertIsNone(update.year_end_notice(raw.encode(), date(2026, 12, 6)))

    def test_revisit_earlier_filings_once(self):
        data = {"historyNoticesThrough": "2026-12-22", "shareholderNoticesThrough": "2026-12-22"}
        with patch.object(update, "corp_codes", return_value={}), \
                patch.object(update, "cash_notices", return_value={}) as cash, \
                patch.object(update, "shareholder_return_notices", return_value={}) as titles:
            for i in range(2):
                update.refresh_dividends("test", self.today, {}, data)
                update.refresh_shareholder_notices("test", self.today, {}, data)
                self.assertEqual(cash.call_args.args[2], self.today - timedelta(days=5 if i else 85))
                self.assertEqual(titles.call_args.args[2], self.today - timedelta(days=5 if i else 30))

    def test_failed_search_does_not_advance(self):
        data = {"historyNoticesThrough": "2026-12-22"}
        with patch.object(update, "corp_codes", return_value={}), \
                patch.object(update, "cash_notices", side_effect=ValueError("OpenDART 응답 020")):
            self.assertFalse(update.refresh_dividends("test", self.today, {}, data))
        self.assertNotIn("dividendNoticeVersion", data)
        self.assertEqual(data["historyNoticesThrough"], "2026-12-22")
