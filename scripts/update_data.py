import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from html.parser import HTMLParser
from pathlib import Path
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo
import re

import exchange_calendars

from stock_prices import refresh_prices

from market_data import (MASTER, RECEIPT, add_trading_dates, annual_data, cash_notices, corp_codes, decision_data,
                         read_members, read_url, shareholder_return_notices)

DATA = Path(__file__).resolve().parents[1] / "data/stocks.json"
ROSTER = DATA.with_name("kospi200.json")
IR_URL = "https://www.samsung.com/sec/ir/stock-information/shareholder-return/"
IR_NOTICES = "https://www.samsung.com/sec/ir/reports-disclosures/notices/"
# The prior search cursor predates support for record-date decisions and guidance.
NOTICE_VERSION = 2

class VisibleText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.hidden = False
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.hidden = True

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.hidden = False

    def handle_data(self, data):
        if not self.hidden and data.strip():
            self.parts.append(data.strip())


def get_quarter(today):
    request = Request(IR_URL, headers={"User-Agent": "Mozilla/5.0"})
    with urlopen(request, timeout=25) as response:
        page = response.read().decode("utf-8")
    parser = VisibleText()
    parser.feed(page)
    body = " ".join(" ".join(parser.parts).split())
    match = re.search(
        r"(\d{4})년\s*([1-4]분기|기말|결산|중간)\s*배당\s+주당\s*배당금\s*[:：]\s*"
        r"보통주\s*([\d,]+)\s*원\s*/\s*우선주\s*[\d,]+\s*원\s*"
        r"배당\s*기준일\s*[:：]\s*(\d{4})년\s*(\d{1,2})월\s*(\d{1,2})일", body)
    if not match:
        raise ValueError("삼성전자 IR의 분기 배당 표기 확인 필요")
    year, period, amount, y, m, d = match.groups()
    return {"period": f"{year}년 {period}", "amount": int(amount.replace(",", "")),
            "recordDate": date(int(y), int(m), int(d)).isoformat(),
            "source": IR_URL, "checkedOn": today.isoformat()}


def save(path, value):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def refresh_members():
    saved = json.loads(ROSTER.read_text())
    try:
        current = read_members(read_url(MASTER))
        if current["updated"] < saved["updated"]:
            return saved
        return current
    except Exception as err:
        if not saved["stocks"]:
            raise
        print(f"::warning::이전 구성종목 목록 유지 ({safe_error(err)})")
        return saved


def year_end_notice(raw, today):
    parser = VisibleText()
    parser.feed(raw.decode("utf-8"))
    body = re.sub(r"\s+", "", "".join(parser.parts))
    # Require the dated notice AND an explicit dividend entitlement statement.
    # A meeting date, last year's notice, or a generic IR footer is insufficient.
    year = today.year
    match = re.search(
        rf"{year}년기말배당대상권리주주확정기준일안내{year}년(\d{{1,2}})월(\d{{1,2}})일"
        rf".{{0,300}}?{year}년(\d{{1,2}})월(\d{{1,2}})일을기준으로"
        rf"(?:제\d+기정기주주총회참석및)?{year}년기말배당대상권리주주가확정됨", body)
    if not match:
        return None
    month, day, rm, rd = map(int, match.groups())
    published = date(year, month, day)
    record = date(year, rm, rd)
    if not published <= today <= record:
        return None
    return add_trading_dates({
        "period": "결산배당", "recordOnly": True, "recordDate": record.isoformat(),
        "publishedOn": published.isoformat(), "checkedOn": today.isoformat(),
        "source": IR_NOTICES, "sourceLabel": "삼성전자 전자공고",
    }, exchange_calendars.get_calendar("XKRX"))


def refresh_public_ir(today, stocks):
    stock = stocks.get("005930")
    if stock is None:
        return False
    refreshed = False
    if today.month in (11, 12):
        try:
            notice = year_end_notice(read_url(IR_NOTICES), today)
            if notice and notice["publishedOn"] >= stock.get("recordNotice", {}).get("publishedOn", ""):
                stock["recordNotice"] = notice
                refreshed = True
        except Exception as err:
            print(f"::warning::삼성전자 결산배당 전자공고 확인 지연 ({safe_error(err)})")
    try:
        event = get_quarter(today)
        prev = stock.get("quarter", {})
        if event["recordDate"] >= prev.get("recordDate", ""):
            if not prev.get("lastBuyDate") or event["recordDate"] != prev.get("recordDate"):
                add_trading_dates(event, exchange_calendars.get_calendar("XKRX"))
            stock["quarter"] = {**(prev if event["recordDate"] == prev.get("recordDate") else {}), **event}
            refreshed = True
    except Exception as err:
        print(f"::warning::삼성전자 IR 갱신 지연 ({safe_error(err)})")
    return refreshed


def safe_error(err):
    match = re.fullmatch(r"OpenDART 응답 (\d{3})", str(err))
    return f"OpenDART 상태 {match.group(1)}" if match else type(err).__name__


def dart_requests_blocked(err):
    """Do not retry a request batch when DART rejects credentials or quota."""
    return safe_error(err) in {f"OpenDART 상태 {code}" for code in ("010", "011", "012", "020", "100", "901")}


def refresh_dividends(key, today, stocks, data):
    try:
        mapping = corp_codes(key)
    except Exception as err:
        print(f"::warning::저장된 기업 고유번호 사용 ({safe_error(err)})")
        mapping = {}
    for code, stock in stocks.items():
        if code in mapping:
            stock["corpCode"] = mapping[code]

    first = today - timedelta(days=85)
    checkpoint = data.get("historyNoticesThrough") if data.get("dividendNoticeVersion") == NOTICE_VERSION else None
    start = max(first, date.fromisoformat(checkpoint) - timedelta(days=5)) if checkpoint else first
    notices_ok = False
    try:
        notices = cash_notices(key, stocks, start, today)
        notices_ok = True
    except Exception as err:
        print(f"::warning::배당결정 목록 수집 지연 ({safe_error(err)})")
        if dart_requests_blocked(err):
            print("::warning::OpenDART 인증·요청·한도 상태 확인 필요 · 반복 API 요청 중단 · 기존 배당자료 유지")
            return False
        notices = {}
    calendar = exchange_calendars.get_calendar("XKRX")

    def update(stock):
        code = stock["code"]
        checked = False
        if stock.get("corpCode") and (not stock.get("annual", {}).get("checkedOn") or
            (today - date.fromisoformat(stock["annual"]["checkedOn"])).days >= 7):
            try:
                annual = annual_data(key, stock["corpCode"], today)
                prior = stock.get("annual", {})
                if annual and annual["reportYear"] >= prior.get("reportYear", 0):
                    stock["annual"] = annual
                checked = True
            except Exception as err:
                print(f"::warning::{code} 연간 공시 갱신 지연 ({safe_error(err)})")
        history = stock.setdefault("recordHistory", {})
        prior = stock.get("decision", {})
        if prior.get("receipt") and prior.get("recordDate"):
            history[prior["receipt"]] = prior
        candidates = {row["rcept_no"]: row for row in notices.get(code, [])}
        # Retain every unresolved receipt, even after the rolling search window expires.
        pending = stock.get("pendingNotice")
        for row in stock.get("pendingNotices", []):
            if row.get("rcept_no"):
                candidates.setdefault(row["rcept_no"], row)
        if pending and pending.get("rcept_no"):
            candidates.setdefault(pending["rcept_no"], pending)
        unresolved = []
        for receipt in sorted(candidates, reverse=True):
            if receipt in history:
                continue
            row = candidates[receipt]
            try:
                event = decision_data(row, today, calendar)
            except Exception as err:
                print(f"::warning::{code} 결정 공시 본문 확인 대기 ({safe_error(err)})")
                unresolved.append({k: row.get(k, "") for k in ("rcept_no", "rcept_dt", "report_nm", "rm")})
                continue
            if event is not None:
                if event.get("recordDate"):
                    history[receipt] = event
                if receipt > stock.get("decision", {}).get("receipt", ""):
                    stock["decision"] = event
        if unresolved:
            stock["pendingNotices"] = unresolved
            # Preserve the previous public field for existing application consumers.
            stock["pendingNotice"] = unresolved[0]
        else:
            stock.pop("pendingNotices", None)
            stock.pop("pendingNotice", None)
        return checked

    with ThreadPoolExecutor(max_workers=4) as executor:
        checked_count = sum(executor.map(update, stocks.values()))
    if not notices_ok:
        print("::warning::배당자료 수집 실패 · 기존 확인일 유지")
        return False
    data["dividendNoticeVersion"] = NOTICE_VERSION
    data["noticesThrough"] = today.isoformat()
    data["expandedNoticesThrough"] = today.isoformat()
    data["historyNoticesThrough"] = today.isoformat()
    data["updated"] = today.isoformat()
    annual_count = sum(bool(s.get("annual", {}).get("history")) for s in stocks.values())
    dates = sum(bool(s.get("decision", {}).get("recordDate") or s.get("quarter") or s.get("recordNotice")) for s in stocks.values())
    print(f"구성종목 {len(stocks)}개 · 연간 자료 조회 {checked_count}개 · 연간 금액 {annual_count}개 · 배당 일정 {dates}개")

    # Annual report success alone must not imply that new dividend notices were checked.
    return notices_ok


def backfill_dividend_history(key, today, stocks, data):
    """Process one bounded historical filing window per successful daily run."""
    oldest = today - timedelta(days=1096)
    cursor = date.fromisoformat(data.get("historyBackfillCursor", (today - timedelta(days=86)).isoformat()))
    if cursor < oldest:
        data["historyBackfillComplete"] = True
        return
    start = max(oldest, cursor - timedelta(days=44))
    notices = cash_notices(key, stocks, start, cursor)
    calendar = exchange_calendars.get_calendar("XKRX")
    added = 0
    failed = 0
    for code, rows in notices.items():
        history = stocks[code].setdefault("recordHistory", {})
        for row in rows:
            receipt = row["rcept_no"]
            if receipt in history:
                continue
            try:
                event = decision_data(row, today, calendar)
                if event and event.get("recordDate"):
                    history[receipt] = event
                    added += 1
            except Exception as err:
                failed += 1
                print(f"::warning::과거 배당 공시 파싱 대기 {code} ({safe_error(err)})")
    # Do not skip a window with unparsed filings: retry on the next run.
    if failed == 0:
        data["historyBackfillCursor"] = (start - timedelta(days=1)).isoformat()
        data["historyBackfillComplete"] = start <= oldest
    print(f"과거 공시 {start}~{cursor} · 이력 추가 {added}개 · 확인 대기 {failed}개")


def refresh_shareholder_notices(key, today, stocks, data):
    checkpoint = data.get("shareholderNoticesThrough") if data.get("shareholderNoticeVersion") == NOTICE_VERSION else None
    first = today - timedelta(days=30)
    start = max(first, date.fromisoformat(checkpoint) - timedelta(days=5)) if checkpoint else first
    notices = shareholder_return_notices(key, stocks, start, today)
    for code, stock in stocks.items():
        history = {item["receipt"]: item for item in stock.get("shareholderNotices", []) if item.get("receipt")}
        for item in notices.get(code, []):
            history[item["receipt"]] = item
        stock["shareholderNotices"] = sorted(history.values(), key=lambda item: item["receipt"], reverse=True)[:100]
    data["shareholderNoticesThrough"] = today.isoformat()
    data["shareholderNoticeVersion"] = NOTICE_VERSION
    print(f"주주환원 공시 {start}~{today} 조회 완료 · {sum(len(items) for items in notices.values())}건")


def backfill_shareholder_notices(key, today, stocks, data):
    """Backfill historical shareholder-return filing titles in bounded windows."""
    if data.get("shareholderBackfillComplete"):
        return
    oldest = today - timedelta(days=365)
    cursor = date.fromisoformat(data.get("shareholderBackfillCursor", (today - timedelta(days=8)).isoformat()))
    if cursor < oldest:
        data["shareholderBackfillComplete"] = True
        return
    start = max(oldest, cursor - timedelta(days=13))
    notices = shareholder_return_notices(key, stocks, start, cursor)
    for code, stock in stocks.items():
        saved = {item["receipt"]: item for item in stock.get("shareholderNotices", []) if item.get("receipt")}
        for item in notices.get(code, []):
            saved[item["receipt"]] = item
        stock["shareholderNotices"] = sorted(saved.values(), key=lambda item: item["receipt"], reverse=True)[:100]
    data["shareholderBackfillCursor"] = (start - timedelta(days=1)).isoformat()
    data["shareholderBackfillComplete"] = start <= oldest
    print(f"주주환원 과거 공시 {start}~{cursor} · 신규 {sum(map(len, notices.values()))}건")


def main():
    key = os.environ.get("OPENDART_API_KEY")
    today = datetime.now(ZoneInfo("Asia/Seoul")).date()
    data = json.loads(DATA.read_text())
    roster = refresh_members()
    previous_codes = {s["code"] for s in data["stocks"]}
    current_codes = {s["code"] for s in roster["stocks"]}
    if previous_codes != current_codes:
        data["membershipChanges"] = {
            "checkedOn": today.isoformat(),
            "added": sorted(current_codes - previous_codes),
            "removed": sorted(previous_codes - current_codes),
            "source": roster.get("source"),
            "sourceDate": roster.get("updated"),
            "verification": "secondary-master; KRX official reconciliation pending",
        }
        print(f"구성종목 변경 감지 · 편입 {len(current_codes - previous_codes)}개 · 제외 {len(previous_codes - current_codes)}개")
    old = {s["code"]: s for s in data["stocks"]}
    stocks = {r["code"]: {**old.get(r["code"], {}), **r} for r in roster["stocks"]}
    prices_ok = refresh_prices(stocks, today)
    ir_ok = refresh_public_ir(today, stocks)
    # Reserve a small, bounded DART query for shareholder filings before
    # the much larger annual dividend report refresh.
    dart_blocked = False
    if key:
        try:
            refresh_shareholder_notices(key, today, stocks, data)
            data["shareholderNoticesStatus"] = "updated"
        except Exception as err:
            dart_blocked = dart_requests_blocked(err)
            data["shareholderNoticesStatus"] = ("quotaExceeded" if safe_error(err) == "OpenDART 상태 020" else
                                                   "invalidRequest" if safe_error(err) == "OpenDART 상태 100" else "failed")
            print(f"::warning::주주환원 공시 목록 수집 지연 · 기존 자료 유지 ({safe_error(err)})")
    dividends_ok = False
    if key and not dart_blocked:
        try:
            dividends_ok = refresh_dividends(key, today, stocks, data)
        except Exception as err:
            print(f"::warning::OpenDART 갱신 실패 · 다른 자료 유지 ({safe_error(err)})")
    elif not key:
        print("::warning::OpenDART 인증키 미설정 · 배당자료 이전 확인일 유지")
    else:
        print("::warning::OpenDART 인증·요청·한도 오류 · 추가 배당 API 요청 생략")
    if not key:
        data["shareholderNoticesStatus"] = "notConfigured"
    if key and data.get("shareholderNoticesStatus") == "updated" and not data.get("shareholderBackfillComplete"):
        try:
            backfill_shareholder_notices(key, today, stocks, data)
        except Exception as err:
            print(f"::warning::주주환원 과거 공시 수집 지연 ({safe_error(err)})")
    if key and dividends_ok and data.get("shareholderNoticesStatus") != "quotaExceeded" and not data.get("historyBackfillComplete"):
        try:
            backfill_dividend_history(key, today, stocks, data)
        except Exception as err:
            print(f"::warning::과거 배당 공시 수집 지연 · 다음 실행에서 재시도 ({safe_error(err)})")
    if not (prices_ok or dividends_ok or ir_ok):
        print("::warning::자료 수집 실패 · 이전 자료 유지")
    data["collectionStatus"] = {
        "checkedAt": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
        "market": bool(prices_ok), "publicIR": bool(ir_ok),
        "dart": "updated" if dividends_ok else "failed" if key else "notConfigured",
        "quotes": sum(bool(s.get("quote", {}).get("amount")) and not s.get("quoteDelayed") for s in stocks.values()),
        "targets": sum(bool(s.get("consensus", {}).get("amount")) and not s.get("consensusDelayed") for s in stocks.values()),
        "noticesThrough": data.get("noticesThrough"),
        "pendingDividendCompanies": sum(bool(s.get("pendingNotice")) for s in stocks.values()),
        "pendingDividendReceipts": sum(len(s.get("pendingNotices") or ([s["pendingNotice"]] if s.get("pendingNotice") else [])) for s in stocks.values()),
        "membershipSource": roster.get("source"),
        "membershipSourceDate": roster.get("updated"),
        "membershipVerifiedByKRX": False,
        "membershipCount": len(stocks),
    }
    data.update(updatedAt=datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
                membershipDate=roster["updated"], stocks=list(stocks.values()))
    save(ROSTER, roster)
    save(DATA, data)


if __name__ == "__main__":
    main()
