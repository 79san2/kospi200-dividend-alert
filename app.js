const search = document.getElementById("search");
const sort = document.getElementById("sort");
const outlookFilter = document.getElementById("outlook-filter");
const container = document.getElementById("stocks");
const updated = document.getElementById("updated");
const won = new Intl.NumberFormat("ko-KR");
const koreaDate = new Intl.DateTimeFormat("sv-SE", {timeZone: "Asia/Seoul"});
const more = document.getElementById("more");
const pageSize = 15;
let limit = pageSize;
let stocks = [];
let shareholderCollectionStatus = null;
let receivedData = false;
let dividendStatus = null;
let noticesThrough = "";
let lastRenderedDay = "";
let period = "upcoming";
let calendarOffset = 0;
let selectedDay = "";
let currentView = "schedule";
let selectedCode = "";
let restoreList = null;
const backButton = document.getElementById("back-to-list");
const title = document.getElementById("view-title");
const dayMs = 86400000;
const weekdays = ["일", "월", "화", "수", "목", "금", "토"];
const bookmarkKey = "kospi200-dividend-alert.favorites";
const overview = document.getElementById("overview");
const viewTitles = {schedule: "매수 마감 일정", all: "전체 종목", saved: "관심 종목"};
let favorites = new Set();
try {
  const saved = JSON.parse(localStorage.getItem(bookmarkKey));
  if (Array.isArray(saved)) favorites = new Set(saved.filter(value => typeof value === "string"));
} catch { /* Browsers with storage disabled can still use favorites for the session. */ }

function visibleEvent(stock) {
  if (stock.pendingNotice && (!stock.decision?.receipt || stock.pendingNotice.rcept_no >= stock.decision.receipt)) {
    return {unavailable: "새 공시 확인 중", source: "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=" + stock.pendingNotice.rcept_no};
  }
  let reported = stock.decision;
  // Recover a same-day decision only when the companion record-date notice
  // refers to the identical period and record date, and there is one match.
  if (reported?.recordOnly && !reported.unavailable && reported.recordDate && reported.period && reported.publishedOn) {
    const matches = Object.values(stock.recordHistory || {}).filter(e =>
      e.receipt && e.receipt < reported.receipt && !e.recordOnly && !e.unavailable &&
      e.recordDate === reported.recordDate && e.period === reported.period &&
      e.publishedOn === reported.publishedOn && e.source && e.amount != null);
    if (matches.length === 1) {
      reported = {...matches[0], decisionSource: matches[0].source,
        recordNoticeSource: reported.source};
    }
  }
  if (reported?.receipt === "20261203800636") {
    reported = {...reported, dividendType: "현물배당", inKindDetails: "보통주 1주당 자기주식 0.05715681주"};
  }
  const ir = stock.quarter;
  // A dated issuer notice can precede a dividend amount by several months.
  // Do not override a matching decision, newer filing, or withdrawal.
  const notice = stock.recordNotice;
  if (notice?.recordOnly && notice.recordDate && notice.source &&
      notice.recordDate > (ir?.recordDate || "") &&
      notice.recordDate > (reported?.recordDate || "") &&
      notice.publishedOn > (reported?.publishedOn || "") && !reported?.unavailable) return notice;
  if (!reported) return ir;
  if (ir && reported.recordDate && ir.recordDate > reported.recordDate) return ir;
  if (ir && ir.recordDate && ir.recordDate === reported.recordDate && !reported.paymentDate && ir.paymentDate) {
    return {...reported, paymentDate: ir.paymentDate, paymentSource: ir.source};
  }
  return reported;
}

function escapeHTML(value) {
  return String(value ?? "").replace(/[&<>"']/g, char => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  })[char]);
}

function sourceLink(url, label) {
  if (!url || !/^https:\/\//.test(url)) return "";
  return `<a href="${escapeHTML(url)}" target="_blank" rel="noopener noreferrer">${label}</a>`;
}

function line(label, value) {
  return `<div><dt>${label}</dt><dd>${escapeHTML(value)}</dd></div>`;
}

function quarterSection(q) {
  if (q.unavailable) return `<p class="caption">${escapeHTML(q.unavailable)} · ${sourceLink(q.source, "공시 원문")}</p>`;
  const today = koreaDate.format(new Date());
  let status = "";
  if (q.lastBuyDate) {
    if (today > q.lastBuyDate) status = "매수 기한 지남";
    else if (today === q.lastBuyDate) status = "오늘이 마지막 매수일";
    else status = "매수 기한 전";
  } else if (q.recordDate && today > q.recordDate) {
    status = "기준일 지남";
  }
  const sourceName = q.sourceLabel || (q.recordOnly ? "기준일 설정 공시" : q.receipt ? "배당결정 공시" : "삼성전자 IR");
  return `<section class="dividend-dates"><h3>${escapeHTML(q.period)}${q.period?.endsWith("배당") ? "" : " 배당"}</h3>
    <p class="amount">${q.recordOnly ? "기준일 공고 · 금액 미정" : q.amount == null ? "금액 확인 대기" : won.format(q.amount) + "원 <small>/ 1주</small>"}</p>
    ${q.recordOnly ? '<p class="caption">배당을 실시할 경우 대상 주주를 정하는 날짜입니다. 실제 지급 여부와 금액은 후속 공시에서 확인됩니다.</p>' : ""}
    ${q.dividendType === "현물배당" ? `<p class="caption">현물 평가액 · 현금 지급액 아님. ${escapeHTML(q.inKindDetails || "")}</p>` : q.receipt && q.amount != null && q.dividendType !== "현금배당" ? `<p class="caption">배당 종류 확인 필요 · 현금배당 수익률 계산에서 제외</p>` : ""}
    ${status ? `<p class="status">${status}</p>` : ""}
    <dl>
      ${line("마지막 매수·보유일", q.lastBuyDate || "확인 대기")}
      ${line("배당락일 · 매도 가능", q.exDate || "확인 대기")}
      ${line("배당기준일", q.recordDate || "공시 확인 대기")}
      ${line("지급예정일", q.paymentDate || "확인 대기")}
      ${q.checkedOn ? line("자료 확인일", q.checkedOn) : ""}
    </dl>
    ${q.differential ? '<p class="caption">차등배당 적용 · 대상별 금액은 공시 원문을 확인하세요.</p>' : ""}
    <p class="sources">${q.publishedOn ? "공시 " + escapeHTML(q.publishedOn) : "분기 배당 확인 " + escapeHTML(q.checkedOn)} ·
      ${sourceLink(q.source, escapeHTML(sourceName))}
      ${q.verificationSource ? " · " + sourceLink(q.verificationSource, "공시 전문 대조") : ""}
      ${q.recordNoticeSource ? " · " + sourceLink(q.recordNoticeSource, "동일 기준일 공고") : ""}
      ${q.decisionSource && q.decisionSource !== q.source ? " · " + sourceLink(q.decisionSource, "배당결정 공시") : ""}
      ${q.paymentSource ? " · " + sourceLink(q.paymentSource, "지급일 확인 · 삼성전자 IR") : ""}
      ${q.tradingSource ? " · " + sourceLink(q.tradingSource, "매수·배당락일 근거") : ""}</p></section>`;
}

function estimatedDividend(stock) {
  if (stock.dividendPolicy?.verified !== true || !/^https:\/\//.test(stock.dividendPolicy?.source || "") || !stock.dividendPolicy?.checkedOn) return null;
  const today = koreaDate.format(new Date());
  const confirmed = visibleEvent(stock);
  if (!recentDay(stock.dividendPolicy.checkedOn, today, 365)) return null;
  const records = Object.values(stock.recordHistory || {})
    .filter(event => !event.unavailable && /^https:\/\//.test(event.source || "") && (event.recordOnly !== true || event.amount > 0))
    .map(event => event.recordDate)
    .filter(day => /^\d{4}-\d{2}-\d{2}$/.test(day || "") && day < today);
  const byYear = new Map();
  for (const day of records) {
    const year = Number(day.slice(0, 4));
    if (!byYear.has(year)) byYear.set(year, new Set());
    byYear.get(year).add(day.slice(5));
  }
  const candidates = [];
  const years = [...byYear.keys()].sort((a, b) => b - a);
  for (const year of years) for (const monthDay of byYear.get(year)) {
    const month = Number(monthDay.slice(0, 2));
    const day = Number(monthDay.slice(3));
    if (!month || !day) continue;
    const matches = years.filter(other => other !== year && [...byYear.get(other)].some(md => {
      if (md.slice(0, 2) !== monthDay.slice(0, 2)) return false;
      return Math.abs(Number(md.slice(3)) - day) <= 7;
    }));
    if (matches.length < 2) continue;
    for (const targetYear of [Number(today.slice(0,4)), Number(today.slice(0,4)) + 1]) {
      const target = targetYear + "-" + monthDay;
      const horizon = Date.parse(horizonDay(today) + "T00:00:00Z");
      const evidence = [targetYear - 3, targetYear - 2, targetYear - 1];
      if (target > today && Date.parse(target + "T00:00:00Z") <= horizon && !Number.isNaN(Date.parse(target)) && new Date(target + "T00:00:00Z").toISOString().slice(0,10) === target && evidence.every(y => [year, ...matches].includes(y))) {
        candidates.push({target, evidence});
      }
    }
  }
  candidates.sort((a, b) => a.target.localeCompare(b.target));
  const estimate = candidates[0];
  return estimate || null;
}

function estimatedDividendSection(stock) {
  const estimate = estimatedDividend(stock);
  const confirmed = visibleEvent(stock);
  if (!estimate || confirmed?.unavailable || dateGuidance(stock, koreaDate.format(new Date())) ||
      confirmed?.recordDate === estimate.target) return "";
  return `<section><h3>예상 배당기준일 · 참고용</h3>
    <p class="caption">직전 3개 연도의 실제 배당기준일과 최근 1년 이내 확인한 공식 배당정책을 근거로 계산한 참고일입니다.</p>
    <dl>${line("과거 날짜를 대입한 참고일", estimate.target)}
    ${line("근거 연도", estimate.evidence.join(", ") + "년")}
    ${line("배당정책 확인일", stock.dividendPolicy.checkedOn)}
    ${line("매수 마감일", "확정 공시 전 계산하지 않음")}</dl>
    <p class="caption">확정 일정이 아니며 실제 배당기준일과 달라질 수 있습니다. ${sourceLink(stock.dividendPolicy.source, "공식 배당정책")}</p>
  </section>`;
}

function recordHistorySection(stock) {
  const records = Object.values(stock.recordHistory || {})
    .filter(event => /^\d{4}-\d{2}-\d{2}$/.test(event.recordDate || "") && /^https:\/\//.test(event.source || ""))
    .sort((a, b) => b.recordDate.localeCompare(a.recordDate));
  const unique = [...new Map(records.map(event => [event.recordDate + ":" + (event.period || ""), event])).values()].slice(0, 12);
  if (!unique.length) return "";
  return `<section><h3>공시로 확인한 배당기준일 이력</h3>
    <p class="caption">실제 공시를 수집한 범위의 이력이며, 향후 배당 예정일이나 3년 전체 이력을 뜻하지 않습니다.</p>
    <dl>${unique.map(event => line(event.recordDate, (event.period || "배당") + (event.amount != null ? " · 주당 " + won.format(event.amount) + "원" : " · 배당금 미확정"))).join("")}</dl>
    <p class="sources">${unique.map(event => sourceLink(event.source, event.recordDate + " 공시")).join(" · ")}</p>
  </section>`;
}

function annualSection(annual) {
  const history = annual.history;
  const max = Math.max(1, ...history.map(item => item.amount));
  const bars = history.map(item => `<li>
    <span>${escapeHTML(item.year)}년</span>
    <span class="track" aria-hidden="true"><i style="width:${Math.max(0, Math.min(100, item.amount / max * 100))}%"></i></span>
    <strong>${won.format(item.amount)}원</strong></li>`).join("");
  return `<section><h3>연간 주당배당금</h3>
    <p class="caption">각 사업연도에 해당하는 현금배당 합계</p>
    <ul class="history">${bars}</ul>
    <p class="sources">연간 배당 확인 ${escapeHTML(annual.checkedOn)} ·
      ${sourceLink(annual.source, "연간 배당 근거")}</p></section>`;
}

function quoteAmount(value) {
  if (value == null) return null;
  const n = Number(String(value).replace(/[,원\s]/g, ""));
  return Number.isFinite(n) && n > 0 ? n : null;
}

function marketValues(stock) {
  const price = quoteAmount(stock.quote ? stock.quote.amount : stock.price);
  const target = quoteAmount(stock.consensus ? stock.consensus.amount : stock.targetPrice);
  const upside = price && target ? (target / price - 1) * 100 : null;
  return {price, target, upside};
}

function recentDay(day, today, maxAge) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(day || "")) return false;
  const age = (Date.parse(today) - Date.parse(day)) / dayMs;
  return age >= 0 && age <= maxAge;
}

function dividendEvidence(stock, today) {
  const event = visibleEvent(stock);
  if (!event?.unavailable && (event?.dividendType === "현금배당" || (!event?.receipt && event === stock.quarter)) && event?.amount > 0 && event.source &&
      (recentDay(event.publishedOn, today, 365) || recentDay(event.recordDate, today, 365))) {
    return {label: event.period, amount: event.amount, source: event.source};
  }
  const annual = stock.annual;
  const latest = annual?.history?.[0];
  if (latest?.amount > 0 && latest.year === annual.reportYear && annual.source &&
      latest.year >= Number(today.slice(0, 4)) - 2 && latest.year <= Number(today.slice(0, 4))) {
    return {label: latest.year + "년 연간", amount: latest.amount, source: annual.source};
  }
  return null;
}

function outlook(stock, today = koreaDate.format(new Date())) {
  const p = stock.annualOperatingProfit;
  const {upside} = marketValues(stock);
  const dividend = dividendEvidence(stock, today);
  const monthNumber = value => {
    if (!/^\d{4}-(0[1-9]|1[0-2])$/.test(value || "")) return NaN;
    return Number(value.slice(0, 4)) * 12 + Number(value.slice(5));
  };
  const forecastMonth = monthNumber(p?.forecastPeriod);
  const monthsAhead = forecastMonth - monthNumber(today.slice(0, 7));
  const comparable = p && !stock.earningsDelayed && recentDay(p.checkedOn, today, 7) &&
    Number.isFinite(p.actual) && Number.isFinite(p.forecast) &&
    forecastMonth - monthNumber(p.actualPeriod) === 12 && monthsAhead >= -3 && monthsAhead < 12;
  const marketReady = !stock.quoteDelayed && !stock.consensusDelayed &&
    recentDay(stock.quote?.tradedAt?.slice(0, 10), today, 7) && recentDay(stock.consensus?.asOf, today, 30) &&
    stock.quote?.amount > 0 && stock.consensus?.amount > 0 && Number.isFinite(upside);
  const highlighted = Boolean(dividend && comparable && p.forecast > 0 && p.forecast > p.actual && marketReady && upside > 0);
  return {dividend, comparable, marketReady, highlighted, upside};
}

function outlookSection(stock, result) {
  const {dividend, comparable, marketReady, highlighted, upside} = result;
  const p = stock.annualOperatingProfit;
  const source = "https://finance.naver.com/item/main.naver?code=" + encodeURIComponent(stock.code);
  const profit = comparable ? line(p.actualPeriod + " 결산 영업이익 (확정)", won.format(p.actual) + "억원") +
    line(p.forecastPeriod + " 결산 영업이익 (추정)", won.format(p.forecast) + "억원") : line("연간 영업이익 비교", "최신 비교 자료 확인 대기");
  const market = marketReady ? line("현재가 대비 목표주가 상승여력", (upside > 0 ? "+" : "") + upside.toFixed(1) + "%") : line("상승여력", "최신 목표주가·시세 확인 대기");
  return `<section><h3${highlighted ? ' class="outlook-positive"' : ""}>${highlighted ? "영업이익 개선 전망 · 상승여력" : "배당과 실적 전망"}</h3>
    <dl>${line("확인된 현금배당", dividend ? dividend.label + " · 주당 " + won.format(dividend.amount) + "원" : "최근 자료 확인 대기")}
    ${profit}${market}</dl><p class="caption">빨간 종목명은 현금배당 근거가 있고, 연간 영업이익이 전년보다 늘어 흑자를 기록할 전망이며 평균 목표주가가 현재가보다 높은 경우입니다.</p>
    <p class="sources">${comparable ? "실적 조회 " + escapeHTML(p.checkedOn) + " · " : ""}${sourceLink(source, "기업실적분석·목표주가")}
    ${dividend ? " · " + sourceLink(dividend.source, "배당 근거") : ""}</p>
    ${marketReady ? '<p class="caption">목표주가 집계 ' + escapeHTML(stock.consensus.asOf) + ' · 시세 ' + escapeHTML(stock.quote.tradedAt.slice(0, 16).replace("T", " ")) + ' (한국시간)</p>' : ""}</section>`;
}

function historicalDividendYield(stock) {
  const annual = stock.annual;
  const latest = annual?.history?.[0];
  const price = marketValues(stock).price;
  const amount = Number(latest?.amount);
  if (stock.quoteDelayed || !price || !Number.isFinite(amount) || amount <= 0 || !Number.isInteger(Number(latest?.year))) return null;
  return {percent: amount / price * 100, year: latest.year, checkedOn: annual.checkedOn || "확인 대기"};
}

function marketDetails(stock, upside) {
  const q = stock.quote, c = stock.consensus;
  const traded = q?.tradedAt?.replace("T", " ").slice(0, 16);
  const url = "https://m.stock.naver.com/domestic/stock/" + encodeURIComponent(stock.code) + "/total";
  return `<section><h3>주가 기준</h3><dl>
    ${line("시세 기준 (한국시간)", (traded || "확인 대기") + (stock.quoteDelayed ? " · 갱신 지연" : ""))}
    ${line(c?.asOf ? "평균 목표주가 집계일" : "목표주가 확인일", (c?.asOf || c?.checkedOn || "확인 대기") + (stock.consensusDelayed ? " · 갱신 지연" : ""))}
    ${upside == null ? "" : line("현재가 대비 목표주가", (upside > 0 ? "+" : "") + upside.toFixed(1) + "%")}
    ${stock.changeRate == null ? "" : line("등락률", stock.changeRate)}
    ${(() => { const historical = historicalDividendYield(stock); return historical ? line("최근 연간 배당금 / 현재가 (과거 실적 기준)", historical.percent.toFixed(2) + "% · " + historical.year + "년 배당 · 확인 " + historical.checkedOn) : ""; })()}
    </dl><p class="sources">${sourceLink(url, "네이버페이 증권에서 확인")}</p></section>`;
}

function priceChart(stock) {
  const days = Object.entries(stock.dailyCloses || {})
    .filter(([day,value]) => /^\d{4}-\d{2}-\d{2}$/.test(day) && Number.isFinite(value) && value > 0)
    .sort(([a],[b]) => a.localeCompare(b));
  if (!days.length) return '<section><h3>주가 그래프</h3><p class="caption">일별 종가 자료를 기다리고 있습니다.</p></section>';
  const values = days.map(([,value]) => value);
  const low = Math.min(...values), high = Math.max(...values);
  const last = days.length - 1;
  const x = i => last ? 8 + 274 * i / last : 145;
  const y = value => high === low ? 67 : 116 - 98 * (value - low) / (high - low);
  const points = values.map((value,i) => x(i).toFixed(1) + "," + y(value).toFixed(1)).join(" ");
  const ticks = [...new Set([high,low])].map(value =>
    `<line x1="8" x2="282" y1="${y(value)}" y2="${y(value)}"/><text x="354" y="${y(value)+4}" text-anchor="end">${won.format(value)}</text>`).join("");
  const label = day => day.slice(5).replace("-", ".");
  return `<section><h3>최근 ${days.length}거래일 종가</h3>
    <p class="caption">시간외 거래 포함 · 단위 원${stock.chartDelayed ? " · 갱신 지연" : ""}</p>
    <svg class="price-chart" viewBox="0 0 360 145" role="img" aria-labelledby="chart-title">
      <title id="chart-title">${escapeHTML(stock.name)} ${days[0][0]}부터 ${days[last][0]}까지 종가. 최저 ${won.format(low)}원, 최고 ${won.format(high)}원.</title>
      <g>${ticks}</g>
      <polyline points="${points}" fill="none" stroke="#196547" stroke-width="2.6" stroke-linejoin="round" stroke-linecap="round"/>
      <circle cx="${x(last)}" cy="${y(values[last])}" r="3.4" fill="#196547"/>
      <text x="8" y="139">${label(days[0][0])}</text>
      ${last ? `<text x="282" y="139" text-anchor="end">${label(days[last][0])}</text>` : ""}
    </svg>
    <details class="daily-table"><summary>날짜별 종가 보기</summary>
      <table><thead><tr><th>거래일</th><th>종가</th></tr></thead><tbody>
        ${days.reverse().map(([day,v]) => `<tr><td>${day}</td><td>${won.format(v)}원</td></tr>`).join("")}
      </tbody></table></details></section>`;
}

function investmentSignals(stock, today = koreaDate.format(new Date())) {
  const result = outlook(stock, today);
  const p = stock.annualOperatingProfit;
  const growth = result.comparable && p.actual > 0 ? (p.forecast / p.actual - 1) * 100 : null;
  const entries = Object.entries(stock.targetHistory || {})
    .filter(([day, value]) => /^\d{4}-\d{2}-\d{2}$/.test(day) && Number.isFinite(value) && value > 0)
    .sort(([a], [b]) => a.localeCompare(b));
  const last = entries.at(-1), previous = entries.slice(0, -1).reverse().find(([,value]) => last && value !== last[1]);
  const freshTarget = result.marketReady && last && stock.consensus?.amount === last[1] &&
    recentDay(last[0], today, 30) && previous && recentDay(previous[0], today, 30);
  const targetChange = freshTarget ? (last[1] / previous[1] - 1) * 100 : null;
  return {growth, targetChange, targetFrom: previous?.[0], targetTo: last?.[0],
    profitUp: growth !== null && growth > 0 && p.forecast > 0,
    targetUp: targetChange !== null && targetChange > 0,
    dividend: Boolean(result.dividend), result};
}

function evidenceScore(stock) {
  const signals = investmentSignals(stock);
  const notices = stock.shareholderNotices || [];
  const recent = notices.filter(item => /^\d{8}$/.test(item.date || "") &&
    recentDay(item.date.slice(0,4) + "-" + item.date.slice(4,6) + "-" + item.date.slice(6), koreaDate.format(new Date()), 90));
  const buyback = recent.some(item => item.category === "자사주 취득 관련 공시");
  const cancellation = recent.some(item => item.category === "자사주 소각 관련 공시");
  const policy = recent.some(item => item.category === "배당정책 관련 공시" &&
    !/기준\s*일/.test(item.title || ""));
  const evidence = [
    signals.profitUp && "영업이익 개선 전망",
    signals.targetUp && "평균 목표주가 상승",
    cancellation && "자사주 소각 결정 공시",
    buyback && "자사주 취득 관련 공시",
    policy && "배당정책 관련 공시"
  ].filter(Boolean);
  return {score: evidence.length, evidence};
}

function investmentSignalSection(stock) {
  const signals = investmentSignals(stock);
  const p = stock.annualOperatingProfit;
  const percentage = n => (n > 0 ? "+" : "") + n.toFixed(1) + "%";
  const evidence = evidenceScore(stock);
  return `<section><h3>실적·목표주가·주주환원 점검</h3><p class="caption">최근 확인 가능한 긍정 근거 ${evidence.score}개 · ${evidence.evidence.length ? escapeHTML(evidence.evidence.join(" / ")) : "확인된 조건 없음"} (투자 추천·상승 예측 점수 아님)</p><dl>
    ${line("영업이익 개선 전망", signals.growth === null ? "비교 가능한 최신 자료 부족" : percentage(signals.growth) + (signals.profitUp ? " · 개선 예상" : " · 개선 조건 미충족"))}
    ${line("평균 목표주가 변화", signals.targetChange === null ? "최근 변경 자료 확인 대기" : percentage(signals.targetChange) + " · " + signals.targetFrom + " → " + signals.targetTo)}
    ${line("현금배당 근거", signals.dividend ? "확인" : "확인 대기")}
    ${line("주주환원 관련 공시", (stock.shareholderNotices || []).length ? stock.shareholderNotices.length + "건 제목 확인 · 내용 및 실제 실행 여부 미검증" : shareholderCollectionStatus === "updated" ? "조회 완료 · 해당 기간 관련 공시 없음" : shareholderCollectionStatus === "quotaExceeded" ? "OpenDART 요청 한도 초과 · 수집 미완료" : shareholderCollectionStatus === "invalidRequest" ? "OpenDART 요청값 오류 · 수집 미완료" : shareholderCollectionStatus === "failed" ? "공시 조회 실패 · 재시도 대기" : "최근 공시 수집 대기")}</dl>
    ${["자사주 취득 관련 공시", "자사주 소각 관련 공시", "배당정책 관련 공시"].map(category => {
      const items = (stock.shareholderNotices || []).filter(item => item.category === category).slice(0, 4);
      return items.length ? '<h4>' + escapeHTML(category) + ' (' + items.length + '건 표시)</h4>' +
        items.map(item => '<p class="sources">' + escapeHTML(item.date || "") + ' · ' +
          sourceLink(item.source, item.title || "공시 원문") + '</p>').join("") : "";
    }).join("")}
    <p class="caption">공시 제목에 나타난 주주환원 관련 정보만 수집합니다. 실제 매입·소각 완료 또는 배당 확대를 의미하지 않습니다.</p>
    <p class="caption">영업이익은 확정치 대비 추정치 비교입니다. 목표주가 변화는 수집된 평균값의 변화이며 개별 증권사 상향을 의미하지 않습니다. 배당 이력만으로 주주환원 확대를 판단하지 않습니다.</p>
    <p class="sources">${p?.checkedOn ? "실적 조회 " + escapeHTML(p.checkedOn) + " · " : ""}${sourceLink("https://finance.naver.com/item/main.naver?code=" + encodeURIComponent(stock.code), "실적·컨센서스 자료")}</p>
  </section>`;
}

function investmentSection(stock) {
  const {upside} = marketValues(stock);
  const stale = stock.quoteDelayed || stock.consensusDelayed;
  const days = Object.entries(stock.dailyCloses || {}).filter(([d,v]) => /^\d{4}-\d{2}-\d{2}$/.test(d) && Number.isFinite(v) && v > 0).sort(([a],[b]) => a.localeCompare(b));
  const change = days.length > 1 ? (days[days.length-1][1] / days[0][1] - 1) * 100 : null;
  const pct = n => (n > 0 ? "+" : "") + n.toFixed(1) + "%";
  const url = "https://finance.naver.com/item/coinfo.naver?code=" + encodeURIComponent(stock.code);
  const history = Object.entries(stock.targetHistory || {}).filter(([d,v]) => /^\d{4}-\d{2}-\d{2}$/.test(d) && Number.isFinite(v) && v > 0).sort(([a],[b]) => a.localeCompare(b));
  const last = history.at(-1), prior = history.at(-2);
  const targetChange = last && prior && !stock.consensusDelayed && stock.consensus?.amount === last[1] ? pct((last[1]/prior[1]-1)*100) + " (" + prior[0] + " → " + last[0] + ")" : "비교 자료 축적 중";
  const risk = upside == null || stale ? "최신 목표주가·시세 확인 필요" : upside < 0 ? "현재가가 평균 목표주가보다 높음" : "목표주가와 실제 수익률은 다를 수 있음";
  const reports = "https://finance.naver.com/research/company_list.naver?searchType=itemCode&itemCode=" + encodeURIComponent(stock.code);

  return `<section><h3>투자 핵심정보</h3><dl>${line("최근 종가 변동", change == null || stock.chartDelayed ? "확인 대기" : pct(change) + " (" + days.length + "거래일)")}${line("평균 목표주가 변동", targetChange)}${line("투자 유의사항", risk)}</dl><p class="sources">${sourceLink(url, "기업 실적·투자정보 확인")} · ${sourceLink(reports, "증권사 리포트 검색")}</p></section>`;
}

function dateGuidance(stock, today) {
  const guidance = stock.recordGuidance;
  if (guidance && guidance.publishedOn <= today && today <= guidance.through) return guidance;
  const filing = (stock.shareholderNotices || []).find(item =>
    /배당기준일/.test((item.title || "").replace(/\s/g, "")) &&
    recentDay(item.date?.replace(/^(\d{4})(\d{2})(\d{2})$/, "$1-$2-$3"), today, 120));
  if (!filing) return null;
  return {publishedOn: filing.date.replace(/^(\d{4})(\d{2})(\d{2})$/, "$1-$2-$3"),
    source: filing.source, text: "배당기준일 관련 안내가 있습니다. 별도 기준일이 공고되면 일정에 반영합니다."};
}

function dateSection(stock, event, today) {
  const guidance = dateGuidance(stock, today);
  const current = event && (event.unavailable || [event.lastBuyDate, event.exDate, event.recordDate, event.paymentDate]
    .some(day => day && day >= today));
  const note = guidance && (!event?.publishedOn || guidance.publishedOn > event.publishedOn)
    ? `<section><h3>배당기준일 안내</h3><p class="caption">${escapeHTML(guidance.text)}</p>
       <p class="sources">${escapeHTML(guidance.publishedOn)} · ${sourceLink(guidance.source, "안내 원문")}</p></section>` : "";
  if (current || (event && !event.recordDate && event.amount != null)) return quarterSection(event) + note;
  if (note) return note;
  return `<section><h3>다음 배당기준일 확인 대기</h3>
    <p class="caption">현재 수집된 자료에서 다음 기준일을 확인하지 못했습니다. 주주총회 의결권 기준일과 배당기준일은 다를 수 있습니다.</p>
    ${noticesThrough ? lineDateStatus() : ""}</section>`;
}

function lineDateStatus() {
  return `<p class="sources">배당 공시 조회 기준 ${escapeHTML(noticesThrough)}</p>`;
}

function stockCard(stock, detail = false) {
  const signal = outlook(stock);
  const event = visibleEvent(stock);
  const today = koreaDate.format(new Date());
  const dates = scheduleKinds.filter(kind => !kind.estimate && event?.[kind.key] >= today)
    .map(kind => `<span>${kind.shortLabel} <b>${escapeHTML(event[kind.key].slice(5).replace("-", "/"))}</b></span>`).join("");
  const {price, target, upside} = marketValues(stock);
  const priceText = price ? won.format(price) + "원" : "확인 대기";
  const quoteStamp = stock.quote?.tradedAt?.slice(5, 16).replace("-", ".").replace("T", " ");
  const targetText = target ? won.format(target) + "원" :
    stock.consensus?.amount === null && !stock.consensusDelayed ? "자료 없음" : "확인 대기";
  const previous = [["배당금", stock.dividend], ["마지막 매수일", stock.lastBuyDate],
    ["배당락일", stock.exDate], ["배당기준일", stock.recordDate]]
    .filter(([, value]) => value != null);
  const history = stock.annual?.history || [];
  const annual = history[0];
  const useAnnual = !event && annual;
  const amount = useAnnual ? annual.amount : event?.amount;
  const past = event?.recordDate && event.recordDate < today && !dates;
  const label = useAnnual ? annual.year + "년 연간" : [past ? "지난 " + event.recordDate.slice(0,7).replace("-", ".") : "", event?.period, event?.dividendType === "현물배당" ? "현물 평가액" : ""].filter(Boolean).join(" · ");
  const saved = favorites.has(stock.code);
  const name = escapeHTML(stock.name);
  const code = escapeHTML(stock.code);
  const bookmark = `<button type="button" class="bookmark" aria-label="${name} 관심 종목" aria-pressed="${saved}">
      <svg class="icon" aria-hidden="true"><use href="#i-bookmark"/></svg></button>`;
  if (!detail) return `<article class="stock" data-code="${code}">${bookmark}
    <a class="stock-link" href="#stock/${code}">
      <span class="identity"><strong${signal.highlighted ? ' class="outlook-positive"' : ""}>${name}</strong><small>${code}</small></span>
      <span class="quote"><strong>${event?.recordOnly ? "금액 미정" : amount == null ? "확인 대기" : won.format(amount) + '<small>원</small>'}</strong>
        <small>${escapeHTML(label || (event?.unavailable ? "공시 확인 중" : "주당 배당금"))}</small></span>
      <svg class="icon chevron" aria-hidden="true"><use href="#i-chevron"/></svg>
      ${dates ? '<span class="date-preview">' + dates + '</span>' : dateGuidance(stock,today) ? '<span class="date-preview">배당기준일 안내 보기</span>' : ""}
      <span class="market-preview">
        ${signal.highlighted ? '<span class="outlook-label">실적 개선 전망 · 상승여력 +' + signal.upside.toFixed(1) + '%</span>' : ""}
        <span>최근 확인 시세 <b>${priceText}</b>${stock.quoteDelayed && price ? " (이전)" : ""}</span>
        <span>평균 목표주가 <b>${targetText}</b>${stock.consensusDelayed && target ? " (이전)" : ""}</span>
        ${quoteStamp ? '<small>' + escapeHTML(quoteStamp) + ' 시세</small>' : ""}
      </span>
    </a></article>`;
  const bar = value => price && target ? `<span class="compare-track" aria-hidden="true"><i style="width:${100 * value / Math.max(price,target)}%"></i></span>` : "";
  return `<article class="stock detail-stock" data-code="${code}">
    <div class="ticker">${code}${bookmark}</div>
    <div class="detail date-summary">${dateSection(stock, event, today)}</div>
    <dl class="price-pair"><div><dt>최근 확인 시세</dt><dd>${priceText}${stock.quoteDelayed && price ? " (이전)" : ""}${bar(price)}</dd></div>
      <div><dt>평균 목표주가</dt><dd>${targetText}${stock.consensusDelayed && target ? " (이전)" : ""}${bar(target)}</dd></div></dl>
    <p class="caption">주가와 목표주가는 수집 시점의 자료이며 실시간 시세·확정 수익을 의미하지 않습니다. 정확한 기준 시점은 아래 ‘주가 기준’을 확인하세요.</p>\n    <a class="toss-link" href="https://www.tossinvest.com/stocks/A${encodeURIComponent(stock.code)}/order"
       target="_blank" rel="noopener noreferrer" aria-label="토스증권에서 보기 · ${name} (새 창)">토스증권에서 보기 <span aria-hidden="true">↗</span></a>
    <div class="detail">${outlookSection(stock, signal)}${investmentSignalSection(stock)}${investmentSection(stock)}${priceChart(stock)}${marketDetails(stock, upside)}
    ${recordHistorySection(stock)}${estimatedDividendSection(stock)}
    ${history.length ? annualSection(stock.annual) :
      (stock.annual ? '<p class="sources">' + escapeHTML(stock.annual.reportYear) + '년 보통주 주당배당금 확인 대기 · ' + sourceLink(stock.annual.source, "연간 공시") + '</p>' : "")}
    ${!event && previous.length ? "<dl>" + previous.map(pair => line(...pair)).join("") + "</dl>" : ""}
    </div></article>`;
}

function shortDate(iso) {
  const day = new Date(iso + "T00:00:00Z");
  return `${day.getUTCMonth() + 1}월 ${day.getUTCDate()}일 (${weekdays[day.getUTCDay()]})`;
}

function renderOverview(upcoming, today, entries) {
  const next = upcoming[0]?.day;
  overview.hidden = currentView !== "schedule" || !receivedData;
  if (overview.hidden) return;
  const yearEnd = yearEndOverview(entries, today);
  if (yearEnd && (!next || entries.some(row => row.kind.key === "lastBuyDate" && row.day === next &&
      visibleEvent(row.stock)?.recordDate === today.slice(0, 4) + "-12-31"))) {
    overview.innerHTML = yearEnd;
    return;
  }
  const rosterNotice = today < "2026-12-11" ? '<p class="hero-info">구성종목 정기변경 예정: 12월 11일부터 11개 편입·12개 편출. 현재 구성종목에는 적용 전입니다. <a href="https://www.kif.re.kr/KIF/Publication/OthersDetail.aspx?ControlNo=369925&amp;NodeID=402" target="_blank" rel="noopener noreferrer">한국거래소 발표 확인</a></p>' : "";
  if (!next) {
    overview.innerHTML = '<div class="hero"><p class="hero-label">가장 가까운 매수 마감</p><h2 class="no-date">확인된 매수 일정 없음</h2><p class="hero-info">' + (dividendStatus === "updated" ? "배당 결정 공시를 확인하면 날짜가 표시됩니다." : "배당 공시 갱신이 확인되지 않아 신규 일정이 누락될 수 있습니다.") + '</p>' + rosterNotice + '</div>';
    return;
  }
  const day = new Date(next + "T00:00:00Z");
  const diff = Math.round((day.getTime() - Date.parse(today + "T00:00:00Z")) / dayMs);
  const monday = day.getTime() - ((day.getUTCDay() + 6) % 7) * dayMs;
  const scheduledDays = new Set(upcoming.map(item => item.day));
  const week = Array.from({length: 7}, (_, i) => {
    const date = new Date(monday + i * dayMs);
    const iso = date.toISOString().slice(0, 10);
    return `<li class="${iso === next ? "selected" : ""}" aria-label="${shortDate(iso)}${scheduledDays.has(iso) ? " 매수 마감" : ""}">
      <span>${weekdays[date.getUTCDay()]}</span><b>${date.getUTCDate()}</b><i class="${scheduledDays.has(iso) ? "dot" : ""}"></i></li>`;
  }).join("");
  overview.innerHTML = `<div class="hero"><div class="hero-top"><p class="hero-label">가장 가까운 매수 마감</p>
    <span class="dday">${diff ? "D−" + diff : "D-DAY"}</span></div>
    <h2>${day.getUTCMonth() + 1}월 ${day.getUTCDate()}일</h2>
    <p class="hero-info">${weekdays[day.getUTCDay()]}요일 · ${upcoming.filter(item => item.day === next).length}개 종목 매수 마감</p>
    <ul class="week" aria-label="매수 마감 주간">${week}</ul>${rosterNotice}</div>`;
}

// The month grid and the stock list are generated from the same dated milestones.
const scheduleKinds = [
  {key: "lastBuyDate", label: "매수 마감", shortLabel: "매수", css: "buy"},
  {key: "exDate", label: "배당락일", shortLabel: "락일", css: "ex"},
  {key: "recordDate", label: "배당기준일", shortLabel: "기준", css: "record"},
  {key: "paymentDate", label: "지급 예정", shortLabel: "지급", css: "pay"},
  {key: "estimate", label: "예상 기준일 · 미확정", shortLabel: "예상", css: "estimate", estimate: true},
];

function horizonDay(today) {
  const [year, month, day] = today.split("-").map(Number);
  const target = new Date(Date.UTC(year, month - 1 + 3, 1));
  const last = new Date(Date.UTC(target.getUTCFullYear(), target.getUTCMonth() + 1, 0)).getUTCDate();
  target.setUTCDate(Math.min(day, last));
  return target.toISOString().slice(0, 10);
}

function scheduleFor(stocks, today) {
  const horizon = horizonDay(today);
  const entries = [];
  for (const stock of stocks) {
    const event = visibleEvent(stock);
    if (event?.unavailable) continue;
    const estimate = estimatedDividend(stock);
    for (const kind of scheduleKinds) {
      const day = kind.estimate ? estimate?.target : event?.[kind.key];
      if (!/^\d{4}-\d{2}-\d{2}$/.test(day || "") || day < today || day > horizon) continue;
      if (kind.estimate && (event?.recordDate === day || dateGuidance(stock, today))) continue;
      entries.push({stock, day, kind});
    }
  }
  return entries.sort((a, b) => a.day.localeCompare(b.day) ||
    scheduleKinds.indexOf(a.kind) - scheduleKinds.indexOf(b.kind) ||
    a.stock.name.localeCompare(b.stock.name, "ko"));
}

function selectedRows(entries, day) {
  // Keep one row per stock. Show every other confirmed milestone on the same card.
  const byCode = new Map();
  for (const entry of entries) {
    if (day && entry.day !== day) continue;
    if (!byCode.has(entry.stock.code)) byCode.set(entry.stock.code, entry);
  }
  return [...byCode.values()];
}

function yearEndOverview(entries, today) {
  if (today.slice(5, 7) !== "12") return "";
  const end = today.slice(0, 4) + "-12-31";
  const records = entries.filter(row => row.day === end && row.kind.key === "recordDate");
  if (!records.length) return "";
  const events = records.map(row => visibleEvent(row.stock));
  const first = events[0];
  const milestones = scheduleKinds.slice(0,3).map(kind => {
    const day = first[kind.key];
    if (!day || !events.every(event => event[kind.key] === day)) return "";
    const past = day < today;
    return `<button type="button" data-pick="${day}" aria-pressed="${day === selectedDay}" ${past ? "disabled" : ""}>
      <span>${kind.label}</span><strong>${day.slice(5).replace("-", "/")}</strong><small>${past ? "종료" : weekdays[new Date(day + "T00:00:00Z").getUTCDay()] + "요일"}</small></button>`;
  }).join("");
  const amounts = events.filter(q => q.amount != null && !q.recordOnly).length;
  const link = first.tradingSource && events.every(e => e.tradingSource === first.tradingSource)
    ? sourceLink(first.tradingSource, "거래소 안내 ↗") : "";
  return `<div class="hero year-end"><div class="hero-top"><p class="hero-label">${end.slice(0,4)}년 연말 배당</p>${link}</div>
    <h2>12월 31일 기준 <em>${records.length}종목</em></h2>
    <p class="hero-info">배당금 공시 ${amounts} · 기준일만 공고 ${records.length - amounts}</p>
    <div class="year-days">${milestones}</div>
    <p class="hero-info">앱에서 기준일을 확인한 종목만 집계했습니다.</p></div>`;
}

function renderCalendar(entries, today) {
  const el = document.getElementById("calendar");
  el.hidden = currentView !== "schedule" || !receivedData;
  if (el.hidden) return;
  const [y, m] = today.split("-").map(Number);
  const first = new Date(Date.UTC(y, m - 1 + calendarOffset, 1));
  const year = first.getUTCFullYear(), month = first.getUTCMonth();
  const total = new Date(Date.UTC(year, month + 1, 0)).getUTCDate();
  const counts = new Map();
  for (const {day, kind} of entries) {
    if (!counts.has(day)) counts.set(day, new Map());
    const perDay = counts.get(day);
    perDay.set(kind, (perDay.get(kind) || 0) + 1);
  }
  const cells = Array.from({length: first.getUTCDay()}, () => "<span></span>");
  for (let d = 1; d <= total; d++) {
    const iso = new Date(Date.UTC(year, month, d)).toISOString().slice(0, 10);
    const events = [...(counts.get(iso) || [])];
    const labels = events.map(([kind,n]) => kind.label + " " + n + "종목").join(", ");
    const badges = events.map(([kind,n]) => `<small class="tag-${kind.css}">${kind.shortLabel} ${n}</small>`).join("");
    cells.push(`<button type="button" data-day="${iso}" aria-pressed="${selectedDay === iso}" aria-label="${iso} ${labels}"
      ${iso < today || iso > horizonDay(today) ? "disabled" : ""} class="${events.length ? "marked " : ""}${iso === today ? "today" : ""}"><b>${d}</b>${badges}</button>`);
  }
  const legend = scheduleKinds.filter(kind => !kind.estimate || entries.some(e => e.kind === kind))
    .map(kind => `<span class="tag-${kind.css}">${kind.label}</span>`).join("");
  el.innerHTML = `<div class="cal-head"><button type="button" data-month="-1" aria-label="이전 달" ${calendarOffset === 0 ? "disabled" : ""}>‹</button>
    <h3>${year}년 ${month + 1}월</h3><button type="button" data-month="1" aria-label="다음 달" ${calendarOffset === 3 ? "disabled" : ""}>›</button></div>
    <div class="cal-grid">${weekdays.map(w => '<span class="cal-weekday">' + w + '</span>').join("")}${cells.join("")}</div>
    <div class="cal-footer"><div class="legend">${legend}</div>
    <button type="button" data-clear-day aria-pressed="${!selectedDay}">전체 일정</button></div>`;
}

function render() {
  title.classList.remove("outlook-positive");
  backButton.hidden = !selectedCode;
  document.getElementById("count").hidden = Boolean(selectedCode);
  if (selectedCode) {
    overview.hidden = true;
    if (document.getElementById("calendar")) document.getElementById("calendar").hidden = true;
    document.getElementById("main").classList.remove("schedule-layout");
    for (const id of ["list-tools", "schedule-filter", "more"]) document.getElementById(id).hidden = true;
    const stock = stocks.find(s => s.code === selectedCode);
    title.textContent = stock?.name || "종목 상세";
    title.classList.toggle("outlook-positive", Boolean(stock && outlook(stock).highlighted));
    document.title = stock ? stock.name + " · 배당 알리미" : "코스피200 배당 알리미";
    const tableOpen = container.querySelector(".stock")?.dataset.code === selectedCode && container.querySelector(".daily-table")?.open;
    container.innerHTML = stock ? stockCard(stock, true) : receivedData ? '<p class="empty">목록에서 찾을 수 없는 종목입니다.</p>' : "";
    if (tableOpen && container.querySelector(".daily-table")) container.querySelector(".daily-table").open = true;
    updated.hidden = Boolean(stock);
    return;
  }
  updated.hidden = false;
  document.title = "코스피200 배당 알리미";
  const keyword = search.value.trim().toLowerCase();
  const today = koreaDate.format(new Date());
  if (selectedDay && selectedDay < today) selectedDay = "";
  lastRenderedDay = today;
  const entries = currentView === "schedule" ? scheduleFor(stocks, today) : [];
  renderOverview(entries.filter(entry => entry.kind.key === "lastBuyDate"), today, entries);
  renderCalendar(entries, today);
  const schedule = currentView === "schedule";
  document.getElementById("main").classList.toggle("schedule-layout", schedule);
  const outlookOnly = location.hash === "#outlook";
  title.textContent = outlookOnly ? "빨간 종목" : viewTitles[currentView];
  outlookFilter.hidden = currentView !== "all";
  outlookFilter.setAttribute("aria-pressed", String(outlookOnly));
  document.getElementById("schedule-filter").hidden = true;
  document.getElementById("list-tools").hidden = schedule;
  let list, dated;
  if (schedule) {
    dated = selectedRows(entries, selectedDay);
    title.textContent = selectedDay ? shortDate(selectedDay) + " 배당 일정" : "다가오는 배당 일정";
    list = dated.map(item => item.stock);
  } else {
    list = stocks.filter(stock => (currentView !== "saved" || favorites.has(stock.code)) &&
      (stock.name.toLowerCase().includes(keyword) || stock.code.toLowerCase().includes(keyword)) &&
      (!outlookOnly || outlook(stock, today).highlighted));
    list.sort((a,b) => {
      if (sort.value === "evidence") {
        const order = evidenceScore(b).score - evidenceScore(a).score;
        if (order) return order;
      } else if (sort.value === "deadline") {
        const da = visibleEvent(a)?.lastBuyDate || "", db = visibleEvent(b)?.lastBuyDate || "";
        const order = (da >= today ? da : "9999").localeCompare(db >= today ? db : "9999") || db.localeCompare(da);
        if (order) return order;
      } else if (sort.value === "yield") {
        const dividendYield = s => historicalDividendYield(s)?.percent ?? -Infinity;
        const order = dividendYield(b) - dividendYield(a);
        if (order) return order;
      } else if (sort.value === "upside") {
        const valid = s => s.quoteDelayed || s.consensusDelayed ? -Infinity : (marketValues(s).upside ?? -Infinity);
        const order = valid(b) - valid(a);
        if (order) return order;
      }
      return a.name.localeCompare(b.name, "ko");
    });
  }
  const count = document.getElementById("count");
  const breakdown = schedule && selectedDay ? scheduleKinds.map(kind => {
    const n = entries.filter(item => item.day === selectedDay && item.kind === kind).length;
    return n ? kind.shortLabel + " " + n : "";
  }).filter(Boolean) : [];
  count.textContent = receivedData ? (breakdown.length > 1 ? breakdown.join(" · ") : list.length + "종목") : "";
  more.hidden = list.length <= limit;
  more.textContent = `종목 더 보기 (${Math.min(list.length, limit)}/${list.length})`;
  let lastGroup = "";
  const rows = list.slice(0,limit).map((stock, index) => {
    const entry = dated?.[index];
    if (!entry) return stockCard(stock);
    const {day, kind} = entry;
    const group = day + kind.key;
    const heading = group !== lastGroup ? `<h3 class="date-heading tag-${kind.css}"><span>${shortDate(day)} · ${kind.label}</span>
      <small>${dated.filter(item => item.day === day && item.kind === kind).length}종목</small></h3>` : "";
    lastGroup = group;
    return heading + stockCard(stock);
  }).join("");
  const empty = keyword && !schedule ? "검색 결과가 없습니다." : outlookOnly ? "현재 조건에 해당하는 빨간 종목이 없습니다." : currentView === "saved" ? "종목 옆 북마크를 누르면 여기에 모입니다." :
    schedule ? (selectedDay ? "선택한 날짜에 확인된 배당 일정이 없습니다." : "확인된 예정 일정이 없습니다.") : "표시할 종목이 없습니다.";
  container.innerHTML = rows || (receivedData ? '<p class="empty">' + empty + '</p>' : "");
  if (restoreList && receivedData) {
    const saved = restoreList;
    restoreList = null;
    container.querySelector(`a[href="#stock/${saved.code}"]`)?.focus({preventScroll:true});
    window.scrollTo(0,saved.y);
  }
}

function selectView() {
  const hash = location.hash === "#outlook" ? "all" : location.hash.slice(1);
  selectedCode = /^stock\/([A-Z0-9]{6})$/.exec(hash)?.[1] || "";
  currentView = selectedCode ? "stock" : Object.hasOwn(viewTitles, hash) ? hash : "schedule";
  if (currentView === "schedule") {
    const day = /^date\/(\d{4}-\d{2}-\d{2})$/.exec(hash)?.[1];
    const today = koreaDate.format(new Date());
    const offset = day ? (Number(day.slice(0,4)) - Number(today.slice(0,4))) * 12 +
      Number(day.slice(5,7)) - Number(today.slice(5,7)) : 0;
    const valid = day && day >= today && offset <= 3 && day <= horizonDay(today) && Number.isFinite(Date.parse(day)) &&
      new Date(day).toISOString().slice(0,10) === day;
    selectedDay = valid ? day : "";
    calendarOffset = valid ? offset : 0;
  }
  restoreList = currentView === history.state?.list?.view ? history.state.list : null;
  for (const button of document.querySelectorAll("[data-view]")) {
    if (button.dataset.view === currentView) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  }
  search.value = restoreList?.keyword || "";
  limit = restoreList?.limit || pageSize;
  if (restoreList) {
    sort.value = restoreList.sort;
    period = restoreList.period;
    for (const button of document.querySelectorAll("[data-period]")) {
      button.setAttribute("aria-pressed", String(button.dataset.period === period));
    }
  } else {
    window.scrollTo(0,0);
  }
  render();
  if (selectedCode) title.focus({preventScroll:true});
}

function navigate(view) {
  if (currentView === view && location.hash !== "#outlook" && !(view === "schedule" && (selectedDay || calendarOffset))) return;
  history.pushState(null, "", "#" + view);
  selectView();
}

for (const button of document.querySelectorAll("[data-view]")) {
  button.addEventListener("click", () => navigate(button.dataset.view));
}
backButton.addEventListener("click", () => {
  if (history.state?.fromList) history.back();
  else {
    history.replaceState(null, "", "#all");
    selectView();
  }
});
window.addEventListener("hashchange", selectView);
document.getElementById("open-search").addEventListener("click", () => {
  navigate("all");
  search.focus();
});
for (const button of document.querySelectorAll("[data-period]")) {
  button.addEventListener("click", () => {
    period = button.dataset.period;
    for (const control of document.querySelectorAll("[data-period]")) {
      control.setAttribute("aria-pressed", String(control.dataset.period === period));
    }
    resetList();
  });
}
container.addEventListener("click", event => {
  const link = event.target.closest(".stock-link");
  if (link && !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey && event.button === 0) {
    event.preventDefault();
    const code = link.closest(".stock").dataset.code;
    history.replaceState({list:{view:currentView,code,keyword:search.value,sort:sort.value,period,limit,y:window.scrollY}}, "");
    history.pushState({fromList:true}, "", link.hash);
    selectView();
    return;
  }
  const button = event.target.closest(".bookmark");
  if (!button) return;
  const card = button.closest(".stock");
  const code = card.dataset.code;
  const save = !favorites.has(code);
  if (save) favorites.add(code);
  else favorites.delete(code);
  let message = save ? "관심 종목에 추가했습니다." : "관심 종목에서 삭제했습니다.";
  try { localStorage.setItem(bookmarkKey, JSON.stringify([...favorites])); }
  catch { message += " 현재 브라우저에서는 앱을 닫을 때까지 유지됩니다."; }
  document.getElementById("feedback").textContent = message;
  button.setAttribute("aria-pressed", String(save));
  if (currentView === "saved" && !save) {
    render();
    (container.querySelector(".bookmark") || search).focus();
  }
});

async function readData(url) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 8000);
  try {
    const response = await fetch(url, {cache: "no-store", signal: controller.signal});
    if (!response.ok) throw new Error("자료 요청 실패");
    const data = await response.json();
    if (!Array.isArray(data.stocks)) throw new Error("종목 자료 오류");
    return data;
  } finally {
    clearTimeout(timer);
  }
}

async function loadStocks() {
  // The scheduled job commits the data even when Pages does not rebuild.
  const urls = ["./data/stocks.json"];
  if (location.hostname === "79san2.github.io") {
    urls.push("https://raw.githubusercontent.com/79san2/kospi200-dividend-alert/main/data/stocks.json");
  }
  let latest = null;
  let shown = -1;
  await Promise.allSettled(urls.map(async (url, index) => {
    const data = await readData(url);
    const stamp = data.updatedAt || (/^\d{4}-\d{2}-\d{2}$/.test(data.updated) ? data.updated : "");
    if (latest !== null && (stamp < latest || (stamp === latest && index < shown))) return;
    latest = stamp;
    shown = index;
    stocks = data.stocks;
    shareholderCollectionStatus = data.shareholderNoticesStatus || null;
    receivedData = true;
    updated.textContent = `구성종목 ${stocks.length}개 · 구성 기준 ${data.membershipDate || data.updated || "미확인"} · 배당 공시 목록 조회 ${data.noticesThrough || data.updated || "미확인"}`;
    const status = data.collectionStatus;
    dividendStatus = status?.dart || null;
    noticesThrough = data.noticesThrough || data.updated || "";
    const health = document.getElementById("collection-health");
    if (health && status) {
      health.hidden = false;
      const checkedDay = typeof status.checkedAt === "string" ? status.checkedAt.slice(0,10) : "";
      const todayKst = koreaDate.format(new Date());
      const elapsedDays = /^\d{4}-\d{2}-\d{2}$/.test(checkedDay) ? Math.floor((Date.parse(todayKst + "T00:00:00Z") - Date.parse(checkedDay + "T00:00:00Z")) / dayMs) : null;
      const freshness = elapsedDays === null ? " · 수집 시점 미확인" : elapsedDays > 2 ? " · ⚠ " + elapsedDays + "일 전 자료 (최신 갱신 확인 필요)" : "";
      health.textContent = "수집 점검 " + (status.checkedAt || "").slice(0,16).replace("T"," ") + " · 시세 " + status.quotes + "/" + stocks.length + " · 목표주가 " + status.targets + "/" + stocks.length + " · 배당 공시 " + (status.dart === "updated" ? "조회 성공" : status.dart === "notConfigured" ? "인증키 미등록" : "갱신 실패") + " · 공시 확인 범위 " + (status.noticesThrough || "미확인") + " · 주주환원 " + (data.shareholderNoticesStatus === "updated" ? "조회 성공" : data.shareholderNoticesStatus === "invalidRequest" ? "요청값 오류" : data.shareholderNoticesStatus === "quotaExceeded" ? "요청 한도 초과" : data.shareholderNoticesStatus === "failed" ? "조회 실패" : "확인 대기") + " (" + stocks.reduce((count, stock) => count + (stock.shareholderNotices || []).length, 0) + "건)" + (data.shareholderBackfillComplete ? " · 과거 공시 수집 완료" : data.shareholderBackfillCursor ? " · 과거 공시 수집 중" : "") + freshness + " · 구성종목 " + (status.membershipSourceDate || data.membershipDate || "기준일 미확인") + (status.membershipVerifiedByKRX === true ? " (KRX 대조 완료)" : " (증권사 종목마스터 기준 · KRX 공식 명단 대조 대기)");
      if (Number.isInteger(status.pendingDividendReceipts)) {
        health.textContent += " · 본문 확인 대기 " + status.pendingDividendReceipts + "건";
      }
      if (data.historyBackfillCursor && !data.historyBackfillComplete) {
        health.textContent += " · 배당기준일 과거 공시 수집 중";
      }
      if (data.membershipDate >= "2026-12-11" && data.membershipDate < "2027-01-01") {
        // Historical December 2026 rebalance check only; not the full official constituent list.
        const addedNames = ["두산퓨얼셀","삼아알미늄","한국쉘석유","PI첨단소재","가온전선","일진전기","대덕전자","효성","서울보증보험","현대지에프홀딩스","SK네트웍스"];
        const removedNames = ["지역난방공사","OCI","대한유화","TKG휴켐스","코스모화학","아세아","율촌화학","SK아이이테크놀로지","한화머시너리앤서비스홀딩스","영풍","한샘","대상"];
        const names = new Set(stocks.map(stock => stock.name));
        const addedMatch = addedNames.filter(name => names.has(name)).length;
        const removedMatch = removedNames.filter(name => !names.has(name)).length;
        health.append(" · 12월 정기변경 편입 " + addedMatch + "/11 · 편출 " + removedMatch + "/12 (전체 공식 명단 검증 아님) ");
        const source = document.createElement("a");
        source.href = "https://m.etnews.com/20261118000445";
        source.textContent = "정기변경 발표 보도";
        source.target = "_blank";
        source.rel = "noopener noreferrer";
        health.append(source);
      }
    }
    render();
  }));
  if (latest === null) updated.textContent = "배당자료를 불러오지 못했습니다. 잠시 후 새로고침해 주세요.";
}

function resetList() {
  limit = pageSize;
  render();
}
search.addEventListener("input", resetList);
sort.addEventListener("change", resetList);
outlookFilter.addEventListener("click", () => {
  const nextHash = location.hash === "#outlook" ? "#all" : "#outlook";
  history.replaceState(null, "", nextHash);
  restoreList = null;
  resetList();
});
more.addEventListener("click", () => {
  limit += pageSize;
  render();
});
function selectDay(day) {
  selectedDay = day;
  history.replaceState(null, "", day ? "#date/" + day : "#schedule");
  resetList();
  if (day) container.scrollIntoView({block: "start"});
}
overview.addEventListener("click", event => {
  const button = event.target.closest("button[data-pick]");
  if (!button || button.disabled) return;
  calendarOffset = 0;
  selectDay(button.dataset.pick);
});
document.getElementById("calendar")?.addEventListener("click", event => {
  const button = event.target.closest("button");
  if (!button || button.disabled) return;
  if (button.dataset.month) {
    calendarOffset = Math.max(0, Math.min(3, calendarOffset + Number(button.dataset.month)));
    selectDay("");
  } else if (button.dataset.day) {
    selectDay(selectedDay === button.dataset.day ? "" : button.dataset.day);
  } else if (button.hasAttribute("data-clear-day")) {
    selectDay("");
  }
});
document.addEventListener("visibilitychange", () => {
  if (document.hidden) return;
  const now = koreaDate.format(new Date());
  if (now !== lastRenderedDay) {
    if (lastRenderedDay.slice(0, 7) !== now.slice(0, 7)) calendarOffset = 0;
    lastRenderedDay = now;
    render();
    loadStocks();
  }
});
document.getElementById("refresh-data")?.addEventListener("click", async event => {
 const button=event.currentTarget;
 if(button.disabled)return;
 button.disabled=true;
 const before=updated.textContent;
 updated.textContent="최신 공시·시세를 확인하는 중입니다.";
 try{await loadStocks()}catch{updated.textContent=before+" · 새로고침 확인 실패"}
 finally{button.disabled=false}
});
selectView();
loadStocks();
