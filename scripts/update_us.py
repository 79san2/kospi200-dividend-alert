"""Refresh the public S&P 500 membership list; no fabricated quotes or dividend dates."""
import json
import math
import os
from datetime import date
from urllib.error import HTTPError, URLError
from datetime import datetime
from pathlib import Path
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo
from lxml import html
from sec_bulk import collect as collect_sec_bulk, collect_companyfacts, merge_facts

URL = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"
SEC_FRAMES = "https://data.sec.gov/api/xbrl/frames/us-gaap/{tag}/USD-per-shares/{period}.json"
OUTPUT = Path(__file__).resolve().parents[1] / "data/sp500.json"

def dividend_evidence():
    """Public SEC XBRL frames: historical declared/paid cash dividends, not future payouts."""
    evidence = {}
    fetched = 0
    year = date.today().year - 1
    for tag in ("CommonStockDividendsPerShareCashPaid", "CommonStockDividendsPerShareDeclared"):
        for period in (f"CY{year}", f"CY{year + 1}Q3", f"CY{year + 1}Q2", f"CY{year + 1}Q1"):
            url = SEC_FRAMES.format(tag=tag, period=period)
            req = Request(url, headers={
                "User-Agent": os.environ.get("SEC_USER_AGENT", "DividendAlert contact admin@github.com"),
                "Accept": "application/json",
            })
            try:
                with urlopen(req, timeout=30) as response:
                    payload = json.load(response)
            except (HTTPError, URLError, TimeoutError, ValueError) as exc:
                print(f"SEC 배당 자료 조회 불가 {tag} {period}: {type(exc).__name__}")
                continue
            fetched += 1
            for item in payload.get("data", []):
                try:
                    amount = float(item.get("val", 0))
                    cik = str(int(item["cik"])).zfill(10)
                except (ValueError, TypeError, KeyError):
                    continue
                if amount <= 0:
                    continue
                filing = item.get("filed", "")
                existing = evidence.get(cik)
                if existing is None or filing > existing["filed"]:
                    evidence[cik] = {
                        "period": period, "filed": filing,
                        "tag": tag, "amount": amount, "source": url,
                    }
    return evidence, fetched


def yahoo_dividends(ticker):
    """Public historical chart data, not a confirmed future dividend calendar."""
    from urllib.parse import quote
    url = "https://query1.finance.yahoo.com/v8/finance/chart/" + quote(ticker) + "?range=2y&interval=1d&events=div"
    try:
        req = Request(url, headers={"User-Agent": "Mozilla/5.0 DividendAlert/1.0"})
        with urlopen(req, timeout=12) as response:
            result = json.load(response)["chart"]["result"][0]
        meta = result.get("meta", {})
        dividends = result.get("events", {}).get("dividends", {})
        events = sorted([{"date": datetime.fromtimestamp(int(x["date"]), ZoneInfo("America/New_York")).date().isoformat(),
                          "amount": round(float(x["amount"]), 6)}
                         for x in dividends.values() if float(x.get("amount", 0)) > 0],
                        key=lambda x: x["date"])
        timestamps = result.get("timestamp", [])
        closes = result.get("indicators", {}).get("quote", [{}])[0].get("close", [])
        daily = {}
        for ts, close in zip(timestamps, closes):
            if close is not None and float(close) > 0:
                day = datetime.fromtimestamp(int(ts), ZoneInfo("America/New_York")).date().isoformat()
                daily[day] = round(float(close), 4)
        daily = dict(sorted(daily.items())[-90:])
        price = meta.get("regularMarketPrice")
        return {"events": events[-12:], "dailyCloses": daily, "lastPrice": round(float(price), 4) if price else None,
                "currency": meta.get("currency"), "source": "Yahoo Finance public chart (unofficial)",
                "checkedAt": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds")}
    except (HTTPError, URLError, TimeoutError, ValueError, KeyError, IndexError, TypeError) as exc:
        print(f"미국 차트 조회 실패 {ticker}: {type(exc).__name__}")
        return None

TARGET_SOURCE_AVAILABLE = True

def yahoo_target(ticker):
    """Try a public analyst quote once per run when its endpoint is not blocked."""
    global TARGET_SOURCE_AVAILABLE
    if not TARGET_SOURCE_AVAILABLE:
        return None
    from urllib.parse import quote
    url = "https://query1.finance.yahoo.com/v7/finance/quote?symbols=" + quote(ticker)
    try:
        req = Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
        with urlopen(req, timeout=8) as response:
            records = json.load(response).get("quoteResponse", {}).get("result", [])
        if not records:
            return None
        item = records[0]
        value = item.get("targetMeanPrice")
        count = item.get("numberOfAnalystOpinions")
        if not isinstance(value, (int, float)) or value <= 0:
            return None
        return {"targetPrice": round(float(value), 4), "analystCount": count,
                "source": url, "checkedAt": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds")}
    except HTTPError as exc:
        if exc.code in (401, 403, 429):
            TARGET_SOURCE_AVAILABLE = False
            print(f"::warning::미국 목표주가 제공처 접근 제한 (HTTP {exc.code}); 이번 실행에서 추가 호출 중단")
        else:
            print(f"목표주가 조회 불가 {ticker}: HTTP {exc.code}")
        return None
    except (URLError, TimeoutError, ValueError, KeyError, TypeError) as exc:
        print(f"목표주가 조회 불가 {ticker}: {type(exc).__name__}")
        return None


def operating_income_frames():
    """Annual historical US-GAAP operating income; never an analyst forecast."""
    result = {}
    for year in (date.today().year - 2, date.today().year - 1):
        url = f"https://data.sec.gov/api/xbrl/frames/us-gaap/OperatingIncomeLoss/USD/CY{year}.json"
        try:
            req = Request(url, headers={"User-Agent": os.environ.get("SEC_USER_AGENT", "DividendAlert contact admin@github.com"), "Accept": "application/json"})
            with urlopen(req, timeout=30) as response:
                payload = json.load(response)
        except (HTTPError, URLError, TimeoutError, ValueError) as exc:
            print(f"SEC 영업이익 조회 불가 {year}: {type(exc).__name__}")
            continue
        for item in payload.get("data", []):
            try:
                start, end = date.fromisoformat(item["start"]), date.fromisoformat(item["end"])
                amount = item["val"]
                if not 350 <= (end-start).days <= 380 or not isinstance(amount, (int, float)) or not math.isfinite(amount):
                    continue
                cik = str(int(item["cik"])).zfill(10)
                result.setdefault(cik, {})[str(year)] = {
                    "amount": amount, "start": start.isoformat(), "end": end.isoformat(),
                    "accession": item.get("accn"), "source": url,
                    "checkedAt": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds")}
            except (KeyError, TypeError, ValueError):
                continue
    return result


def target_history(old, target):
    """Record only genuinely collected target values, keyed by observation day."""
    history = dict(old.get("targetHistory") or {})
    for entry in (old.get("consensus"), target):
        if not entry:
            continue
        stamp = str(entry.get("checkedAt") or entry.get("asOf") or "")[:10]
        value = entry.get("targetPrice")
        try:
            date.fromisoformat(stamp)
        except ValueError:
            continue
        if isinstance(value, (int, float)) and math.isfinite(value) and value > 0:
            history[stamp] = value
    return dict(sorted(history.items())[-120:])


def verified_dividend_registry():
    """Curated issuer announcements; no inferred ex-date if not independently checked."""
    path = OUTPUT.with_name("us-confirmed-dividends.json")
    rows = json.loads(path.read_text(encoding="utf-8"))
    result = {}
    for item in rows:
        if item.get("confirmed") is not True or item.get("currency") != "USD":
            raise ValueError("Invalid curated dividend")
        record = date.fromisoformat(item["recordDate"])
        payment = date.fromisoformat(item["paymentDate"])
        if payment < record or not item["source"].startswith("https://") or not math.isfinite(item["amount"]) or item["amount"] <= 0:
            raise ValueError("Invalid curated dividend fields")
        if item.get("exDate"):
            ex = date.fromisoformat(item["exDate"])
            if date.fromisoformat(item["lastBuyDate"]) >= ex or not item.get("exSource"):
                raise ValueError("Unverified trading date")
        result.setdefault(item["ticker"], []).append(item)
    return result


def merge_dividend_registry(old, entries, today):
    """Keep other verified events, replace only matching record dates with curated evidence."""
    merged = {e.get("recordDate") or e.get("exDate") or e.get("paymentDate"): e
              for e in old if e.get("confirmed") is True}
    for e in entries:
        merged[e["recordDate"]] = {k: v for k, v in e.items() if k != "ticker"}
    return sorted((e for e in merged.values() if max(e.get("paymentDate") or "", e.get("recordDate") or "", e.get("exDate") or "") >= today),
                  key=lambda e: e.get("recordDate") or e.get("exDate") or e.get("paymentDate") or "")


def main():
    request = Request(URL, headers={"User-Agent": "DividendAlert/1.0 (public constituent index; GitHub Pages)"})
    with urlopen(request, timeout=40) as response:
        doc = html.fromstring(response.read())
    tables = doc.xpath('//table[@id="constituents"]')
    if not tables:
        raise RuntimeError("S&P 500 구성종목 표를 찾지 못했습니다. 이전 자료를 유지합니다.")
    rows = []
    for tr in tables[0].xpath(".//tr[td]"):
        cells = tr.xpath("./td")
        if len(cells) < 8:
            continue
        values = [" ".join(c.itertext()).strip() for c in cells]
        ticker = values[0].replace(".", "-").strip()
        if not ticker or not ticker[0].isalpha():
            continue
        rows.append({
            "ticker": ticker,
            "name": values[1],
            "sector": values[2],
            "subIndustry": values[3],
            "headquarters": values[4],
            "dateAdded": values[5],
            "cik": values[6].zfill(10),
            "founded": values[7],
        })
    if not 490 <= len(rows) <= 530:
        raise RuntimeError(f"구성종목 수 비정상: {len(rows)}. 이전 자료를 유지합니다.")
    if len({r["ticker"] for r in rows}) != len(rows):
        raise RuntimeError("티커 중복이 발견됐습니다. 이전 자료를 유지합니다.")
    prior = {}
    if OUTPUT.exists():
        try:
            prior = json.loads(OUTPUT.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            pass
    evidence, fetched = dividend_evidence()
    operating = operating_income_frames()
    ciks = {x['cik'] for x in rows}
    bulk, bulk_status = collect_sec_bulk(ciks, prior.get('secBulkStatus'))
    company_facts, company_status = collect_companyfacts(ciks, prior.get('secCompanyFactsStatus'))
    registry = verified_dividend_registry()
    ny_today = datetime.now(ZoneInfo("America/New_York")).date().isoformat()

    prior_by_ticker = {x.get("ticker"): x for x in prior.get("stocks", [])}
    # Prioritize never-checked constituents; avoid repeated retries for no-history stocks.
    # A missing two-year dividend event is NOT proof of a non-dividend payer.
    unchecked = [x["ticker"] for x in rows if not prior_by_ticker.get(x["ticker"], {}).get("dividendCheck", {}).get("checkedAt")
                 and not prior_by_ticker.get(x["ticker"], {}).get("marketDividend", {}).get("events")]
    retry = [x["ticker"] for x in rows if x["ticker"] not in unchecked
             and not prior_by_ticker.get(x["ticker"], {}).get("marketDividend", {}).get("events")]
    retry.sort(key=lambda t: prior_by_ticker.get(t, {}).get("dividendCheck", {}).get("checkedAt", ""))
    watchlist = set((unchecked + retry)[:70])
    # Refresh established payers in rotating batches, preserving all prior records.
    established = [x["ticker"] for x in rows if prior_by_ticker.get(x["ticker"], {}).get("marketDividend", {}).get("events")]
    established.sort(key=lambda t: prior_by_ticker.get(t, {}).get("marketDividend", {}).get("checkedAt", ""))
    watchlist.update(established[:35])
    print(f"미국 배당 조회 대상 {len(watchlist)}개 / 미확인 {len(unchecked)}개")
    target_count = 0
    verified_count = 0
    for stock in rows:
        ticker = stock["ticker"]
        old = prior_by_ticker.get(ticker, {})
        if old.get("dividendCheck"):
            stock["dividendCheck"] = old["dividendCheck"]
        if old.get("consensus"):
            stock["consensus"] = old["consensus"]
        if old.get("marketDividend"):
            stock["marketDividend"] = old["marketDividend"]
        for field in ("upcomingDividends", "annualOperatingProfit"):
            if old.get(field):
                stock[field] = old[field]
        stock["upcomingDividends"] = merge_dividend_registry(old.get("upcomingDividends", []), registry.get(ticker, []), ny_today)
        actuals = dict(old.get("operatingIncomeActuals") or {})
        actuals.update(operating.get(stock["cik"], {}))
        if actuals:
            stock["operatingIncomeActuals"] = dict(sorted(actuals.items())[-3:])
        facts = merge_facts(old.get("secAnnualFacts"), bulk.get(stock["cik"], {}))
        facts = merge_facts(facts, company_facts.get(stock["cik"], {}))
        if facts:
            stock["secAnnualFacts"] = facts
        stock["targetHistory"] = target_history(old, None)
        if ticker in watchlist:
            info = yahoo_dividends(ticker)
            if info is not None:
                stock["dividendCheck"] = {"checkedAt": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"), "result": "historicalEventsFound" if info["events"] else "noEventsInTwoYearWindow"}
            if info is not None:
                if info["events"] or not old.get("marketDividend", {}).get("events"):
                    stock["marketDividend"] = info
                if info["events"]:
                    verified_count += 1
            if info is not None:
                target = yahoo_target(ticker)
                if target:
                    stock["consensus"] = target
                    stock["targetHistory"] = target_history(old, target)
                    target_count += 1
    print(f"검증된 배당 일정 보존 {sum(len(x.get('upcomingDividends', [])) for x in rows)}건")
    print(f"미국 주가·과거 배당 이력 수집 성공 {verified_count}개 / 목표주가 수집 {target_count}개")

    if fetched == 0:
        # Never turn a failed source request into a claim that every company stopped paying.
        print("::warning::SEC 배당 공시 수집 실패: 이전 검증 결과 유지")
        for stock in rows:
            previous = next((x for x in prior.get("stocks", []) if x.get("cik") == stock["cik"]), {})
            if previous.get("dividendEvidence"):
                stock["dividendEvidence"] = previous["dividendEvidence"]
    else:
        for stock in rows:
            if stock["cik"] in evidence:
                stock["dividendEvidence"] = evidence[stock["cik"]]
    if fetched == 0 and not any(x.get("dividendEvidence") or x.get("marketDividend", {}).get("events") for x in rows):
        raise RuntimeError("SEC 배당 공시 데이터 수집 실패: 확인된 배당주가 없어 기존 파일을 보존합니다.")
    payload = {
        "updated": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
        "source": URL,
        "sourceType": "public reference; not official S&P index license",
        "count": len(rows),
        "secBulkStatus": bulk_status,
        "secCompanyFactsStatus": company_status,
        "secAnnualFactsCount": sum(bool(x.get("secAnnualFacts")) for x in rows),
        "stocks": sorted(rows, key=lambda x: x["ticker"]),
        "marketDataStatus": "historicalPartial" if any(x.get("marketDividend", {}).get("events") for x in rows) else "notConnected",
        "dividendDataStatus": "verifiedHistorical" if fetched else "sourceUnavailable",
        "dividendEvidenceCount": sum(bool(x.get("dividendEvidence") or x.get("marketDividend", {}).get("events")) for x in rows),
        "dividendEvidenceCheckedAt": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds") if fetched else prior.get("dividendEvidenceCheckedAt")
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"S&P 500 구성종목 {len(rows)}개 갱신 완료")

if __name__ == "__main__":
    main()
