const q=document.getElementById("q"),sector=document.getElementById("sector"),cards=document.getElementById("cards"),status=document.getElementById("status"),more=document.getElementById("more");
let stocks=[],limit=40,updated="",favoritesOnly=false;
const savedKey="dividend-us-favorites-v1";
let favorites=new Set();
try{const items=JSON.parse(localStorage.getItem(savedKey)||"[]");if(Array.isArray(items))favorites=new Set(items.filter(x=>typeof x==="string"))}catch{}
const toggleFavorite=ticker=>{if(favorites.has(ticker))favorites.delete(ticker);else favorites.add(ticker);try{localStorage.setItem(savedKey,JSON.stringify([...favorites]))}catch{}render()};
const favButton=document.createElement("button");favButton.type="button";favButton.className="us-more";favButton.style.margin="0";favButton.setAttribute("aria-pressed","false");
favButton.addEventListener("click",()=>{favoritesOnly=!favoritesOnly;limit=40;render()});
document.querySelector(".us-tools").append(favButton);
const esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
function render(){
 const term=q.value.trim().toLocaleLowerCase(),filter=sector.value;
 const found=stocks.filter(s=>(!favoritesOnly||favorites.has(s.ticker))&&(!filter||s.sector===filter)&&(!term||(s.name+" "+s.ticker).toLocaleLowerCase().includes(term)));
 favButton.textContent=(favoritesOnly?"★ 관심 종목만":"☆ 관심 종목")+" ("+favorites.size+")";favButton.setAttribute("aria-pressed",String(favoritesOnly));
 status.textContent=found.length+"개 종목"+(updated?" · 목록 갱신 "+updated.slice(0,10):"")+" · 주가/배당 데이터 연결 대기";
 cards.innerHTML=found.slice(0,limit).map(s=>'<article class="us-card"><h3>'+esc(s.name)+'</h3><p><strong>'+esc(s.ticker)+'</strong> · <span class="us-tag">'+esc(s.sector)+'</span></p><p class="us-muted">'+esc(s.subIndustry)+'</p><button type="button" class="us-favorite" data-ticker="'+esc(s.ticker)+'" aria-label="'+esc(s.name)+' 관심 종목 저장">'+(favorites.has(s.ticker)?"★ 관심 등록":"☆ 관심 등록")+'</button><a target="_blank" rel="noopener noreferrer" href="https://www.sec.gov/edgar/browse/?CIK='+encodeURIComponent(s.cik)+'">SEC 공식 공시 확인</a></article>').join("");
 more.hidden=found.length<=limit;more.textContent="더 보기 ("+Math.min(limit,found.length)+"/"+found.length+")";
}
cards.addEventListener("click",event=>{const button=event.target.closest(".us-favorite");if(button)toggleFavorite(button.dataset.ticker)});
q.addEventListener("input",()=>{limit=40;render()});sector.addEventListener("change",()=>{limit=40;render()});more.addEventListener("click",()=>{limit+=40;render()});
fetch("./data/sp500.json",{cache:"no-store"}).then(r=>{if(!r.ok)throw Error("목록 미생성");return r.json()}).then(d=>{if(!Array.isArray(d.stocks)||d.stocks.length<490)throw Error("목록 검증 실패");stocks=d.stocks;updated=d.updated||"";for(const name of [...new Set(stocks.map(s=>s.sector))].sort()){const o=document.createElement("option");o.value=name;o.textContent=name;sector.append(o)}render()}).catch(()=>{status.textContent="미국 구성종목 데이터 준비 중입니다. 다음 자동수집 실행 후 표시됩니다.";cards.innerHTML=""});
