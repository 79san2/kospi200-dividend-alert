const q=document.getElementById("q"),sector=document.getElementById("sector"),cards=document.getElementById("cards"),status=document.getElementById("status"),more=document.getElementById("more");
let stocks=[],limit=40,updated="";
const esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
function render(){
 const term=q.value.trim().toLocaleLowerCase(),filter=sector.value;
 const found=stocks.filter(s=>(!filter||s.sector===filter)&&(!term||(s.name+" "+s.ticker).toLocaleLowerCase().includes(term)));
 status.textContent=found.length+"개 종목"+(updated?" · 목록 갱신 "+updated.slice(0,10):"")+" · 주가/배당 데이터 연결 대기";
 cards.innerHTML=found.slice(0,limit).map(s=>'<article class="us-card"><h3>'+esc(s.name)+'</h3><p><strong>'+esc(s.ticker)+'</strong> · <span class="us-tag">'+esc(s.sector)+'</span></p><p class="us-muted">'+esc(s.subIndustry)+'</p><a target="_blank" rel="noopener noreferrer" href="https://www.sec.gov/edgar/browse/?CIK='+encodeURIComponent(s.cik)+'">SEC 공식 공시 확인</a></article>').join("");
 more.hidden=found.length<=limit;more.textContent="더 보기 ("+Math.min(limit,found.length)+"/"+found.length+")";
}
q.addEventListener("input",()=>{limit=40;render()});sector.addEventListener("change",()=>{limit=40;render()});more.addEventListener("click",()=>{limit+=40;render()});
fetch("./data/sp500.json",{cache:"no-store"}).then(r=>{if(!r.ok)throw Error("목록 미생성");return r.json()}).then(d=>{if(!Array.isArray(d.stocks)||d.stocks.length<490)throw Error("목록 검증 실패");stocks=d.stocks;updated=d.updated||"";for(const name of [...new Set(stocks.map(s=>s.sector))].sort()){const o=document.createElement("option");o.value=name;o.textContent=name;sector.append(o)}render()}).catch(()=>{status.textContent="미국 구성종목 데이터 준비 중입니다. 다음 자동수집 실행 후 표시됩니다.";cards.innerHTML=""});
