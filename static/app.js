'use strict';
const $ = id => document.getElementById(id);
const money = n => new Intl.NumberFormat('en-US', {style:'currency',currency:'USD',maximumFractionDigits:0}).format(n);
const esc = value => String(value).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const time = value => new Date(value).toLocaleTimeString();
let latest;
function empty(message){return `<div class="empty">${esc(message)}</div>`;}
function render(s){
 latest=s;
 $('revenue').textContent=money(s.totals.revenue);
 $('transactions').textContent=s.totals.transactions.toLocaleString();
 $('units').textContent=`${s.totals.units.toLocaleString()} units sold`;
 $('risk').textContent=s.products.filter(p=>p.stock<60).length;
 $('pending').textContent=s.decisions.filter(d=>['pending','review'].includes(d.status)).length;
 $('mode').textContent=s.mode==='demo'?'DEMO MODE · Simulated transactions, streamed from the server':'LIVE PUBLIC DATA · Provider timestamps shown · No simulated transactions';
 $('updated').textContent=`Updated ${time(s.time)}`;
 $('products').innerHTML=s.products.length?s.products.map(p=>`<div class="product"><div class="product-top"><span>${esc(p.name)}</span><strong class="${p.stock<60?'warning':''}">${p.stock}</strong></div><div class="bar"><div class="bar-fill" data-stock="${p.stock}"></div></div><small>${esc(p.sku)} · ${p.stock<60?'Replenishment needed':'Above reorder threshold'}</small></div>`).join(''):empty('No business catalog connected. Public product records do not represent stock on hand.');
 document.querySelectorAll('[data-stock]').forEach(el=>{el.style.width=`${Math.min(100,Number(el.dataset.stock)/2.2)}%`;});
 $('estimate').textContent=`${s.forecast.next} units`;
 $('mae').textContent=s.forecast.warmup?'Warming up':`${s.forecast.mae} units`;
 $('model-note').textContent=s.forecast.warmup?'Collecting 190 seconds of history. Forecast is provisional.':'3-window moving average. Statistical baseline, not a trained AI model.';
 const max=Math.max(10,...s.forecast.actual,...s.forecast.predicted.filter(v=>v!==null));
 const xy=(v,i)=>`${35+i*36},${190-v/max*165}`;
 let svg='';
 for(let i=0;i<4;i++){let y=190-i*55;svg+=`<line x1="35" y1="${y}" x2="700" y2="${y}" stroke="#eeeef6"/><text x="0" y="${y+4}" fill="#a4a4b9" font-size="11">${Math.round(max*i/3)}</text>`;}
 svg+=`<polyline points="${s.forecast.actual.map(xy).join(' ')}" fill="none" stroke="#7de8c1" stroke-width="3" stroke-linejoin="round"/><polyline points="${s.forecast.predicted.map((v,i)=>v===null?'':xy(v,i)).filter(Boolean).join(' ')}" fill="none" stroke="#a39afc" stroke-width="2" stroke-dasharray="6 5"/>`;
 $('chart').innerHTML=svg;
 const focused=document.activeElement;
 const focusId=focused?.dataset?.id, focusAction=focused?.dataset?.action;
 $('recommendations').innerHTML=s.decisions.length?s.decisions.map(d=>`<article class="decision"><h3>${esc(d.name)} <span class="tag">${esc(d.status)}</span></h3><p>${esc(d.reason)}</p>${['pending','review'].includes(d.status)?`<div class="actions"><button data-id="${esc(d.id)}" data-action="approve">Approve intent</button><button data-id="${esc(d.id)}" data-action="review">Request review</button><button data-id="${esc(d.id)}" data-action="reject">Reject</button></div>`:'<small>Decision recorded. No supplier order was sent.</small>'}</article>`).join(''):empty('No recommendations yet. When inventory falls below 60 units, a replenishment proposal will appear here.');
 if(focusId){Array.from(document.querySelectorAll('[data-action]')).find(b=>b.dataset.id===focusId&&b.dataset.action===focusAction)?.focus({preventScroll:true});}
 $('events').innerHTML=s.events.length?s.events.map(e=>`<tr><td>${esc(time(e.created))}</td><td>${esc(s.products.find(p=>p.sku===e.sku)?.name||e.sku)}</td><td>${e.quantity}</td><td>${money(e.amount)}</td><td><span class="tag">${esc(e.source)}</span></td></tr>`).join(''):'<tr><td colspan="5">Waiting for transactions.</td></tr>';
 $('alerts').innerHTML=s.alerts.length?s.alerts.map(a=>`<div class="log"><strong>${esc(a.kind)}</strong><div>${esc(a.message)}</div><small>${esc(time(a.created))}</small></div>`).join(''):empty('No anomalies or inventory alerts. Monitoring incoming transactions.');
 $('audit').innerHTML=s.audit.length?s.audit.map(a=>`<div class="log"><strong>${esc(a.action)}</strong><div>${esc(a.detail)}</div><small>${esc(time(a.created))}</small></div>`).join(''):empty('Approval, review, and rejection actions will be recorded here.');
 renderFeeds(s);
}
function error(message){$('error').textContent=message;$('error').hidden=false;}
async function post(path,data){const r=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});const result=await r.json();if(!r.ok)throw Error(result.error||'Request failed');return result;}
const stream=new EventSource('/api/stream');
stream.onmessage=e=>{try{render(JSON.parse(e.data));$('connection').textContent='● Live connection';}catch(err){error('Unable to read the latest update.');}};
stream.onerror=()=>{$('connection').textContent='Reconnecting · data may be stale';};
$('recommendations').addEventListener('click',async e=>{const b=e.target.closest('[data-action]');if(!b)return;b.disabled=true;try{await post('/api/decisions',{id:b.dataset.id,action:b.dataset.action});const r=await fetch('/api/snapshot');if(!r.ok)throw Error('Unable to refresh decisions');render(await r.json());$('error').hidden=true;}catch(err){error(err.message);}finally{b.disabled=false;}});
$('ask').addEventListener('submit',async e=>{e.preventDefault();const button=e.target.querySelector('button');button.disabled=true;$('answer').textContent='Asking Gemini using the latest data…';$('source').textContent='';$('answer-sources').innerHTML='';try{const a=await post('/api/copilot',{question:$('question').value});$('answer').textContent=a.answer;$('source').textContent=a.engine+' · '+a.source;$('answer-sources').innerHTML=(a.sources||[]).map(r=>`<a class="source-link" href="${esc(r.url)}" target="_blank" rel="noopener noreferrer">${esc(r.name)}</a>`).join('');}catch(err){$('answer').textContent=err.message;}finally{button.disabled=false;}});
document.querySelectorAll('[data-question]').forEach(b=>b.addEventListener('click',()=>{$('question').value=b.dataset.question;$('ask').requestSubmit();}));
$('export').addEventListener('click',()=>{if(!latest)return;const url=URL.createObjectURL(new Blob([JSON.stringify(latest,null,2)],{type:'application/json'}));const a=document.createElement('a');a.href=url;a.download=`nexusai-${latest.mode}-snapshot.json`;a.click();showToast('Snapshot exported');setTimeout(()=>URL.revokeObjectURL(url),1000);});
document.querySelectorAll('nav a').forEach(a=>a.addEventListener('click',()=>{document.querySelectorAll('nav a').forEach(x=>x.classList.remove('active'));a.classList.add('active');}));
document.querySelector('nav a').classList.add('active');
document.querySelectorAll('nav a').forEach(a=>a.addEventListener('click',()=>{if(['#inventory','#decisions','#assistant','#activity'].includes(a.hash))$('business-section').open=true;closeNavigation();}));

function drawLine(id,points,value,label){
 const svg=$(id);
 const width=svg.clientWidth<450?340:720;svg.setAttribute('viewBox',`0 0 ${width} 220`);
 if(!points?.length){svg.innerHTML='<text x="30" y="100" fill="#a4a4b9" font-size="16">Waiting for source data</text>';return;}
 const values=points.map(p=>p[value]);
 let min=Math.min(...values),max=Math.max(...values);if(max===min){max+=1;min-=1;}
 const left=width===340?42:60;
 const x=i=>left+i*(width-left-30)/Math.max(1,points.length-1),y=v=>180-(v-min)/(max-min)*145;
 let html=`<defs><linearGradient id="${id}-gradient" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#b4a1ee" stop-opacity=".25"/><stop offset="100%" stop-color="#b4a1ee" stop-opacity="0"/></linearGradient></defs>`;
 for(let i=0;i<4;i++){const v=min+(max-min)*i/3;html+=`<line x1="${left}" x2="${width-20}" y1="${y(v)}" y2="${y(v)}" stroke="#eeeef6"/><text x="0" y="${y(v)+4}" fill="#a4a4b9" font-size="12">${Math.abs(v)>10000?(v/1000).toFixed(0)+'k':v.toFixed(1)}</text>`;}
 const coordinates=points.map((p,i)=>`${x(i)},${y(p[value])}`).join(' ');
 html+=`<polygon points="${x(0)},180 ${coordinates} ${x(points.length-1)},180" fill="url(#${id}-gradient)"/><polyline fill="none" stroke="#a18ae3" stroke-width="2.6" stroke-linejoin="round" stroke-linecap="round" points="${coordinates}"/>`;
 html+=points.map((p,i)=>`<circle class="chart-point" tabindex="0" cx="${x(i)}" cy="${y(p[value])}" r="5" aria-label="${esc(label(p))}: ${esc(p[value])}"><title>${esc(p.time||p.month)}: ${esc(p[value])}${id==='weather-chart'?' °C':' GBP'}</title></circle>`).join('');
 for(const i of [0,Math.floor((points.length-1)/2),points.length-1])html+=`<text x="${x(i)}" y="212" text-anchor="middle" fill="#a4a4b9" font-size="12">${esc(label(points[i]))}</text>`;
 svg.innerHTML=html;
}
function renderFeeds(s){
 const feeds=s.feeds||[];
 const get=id=>feeds.find(f=>f.id===id), data=id=>get(id)?.data;
 const usable=feeds.filter(f=>f.data&&!f.stale&&f.status==='ok').length;
 $('source-count').textContent=`${usable} / ${feeds.length} sources refreshed`;
 $('feed-cards').innerHTML=feeds.map(f=>`<article class="source-card"><h3><a href="${esc(f.url)}" target="_blank" rel="noopener noreferrer">${esc(f.name)}</a><span class="source-status ${f.status==='ok'&&!f.stale?'':'issue'}">${esc(f.stale?'Stale':({ok:'Fetched',setup:'Setup needed',error:'Unavailable',loading:'Refreshing',waiting:'Waiting'}[f.status]||f.status))}</span></h3><span class="tag">${esc(f.kind)}</span><p>${esc(f.description)}</p>${f.error?`<p class="source-error">${esc(f.error)}</p>`:''}<small>Source date: ${esc(f.data?.source_date||'Not available')}</small><small>Last fetched: ${f.last_success?esc(new Date(f.last_success).toLocaleString()):'Not yet'}</small><small>Refresh: ${f.interval<3600?f.interval+' seconds':f.interval/3600+' hours'}${f.data&&(f.status==='error'||f.stale)?' · showing last successful data':''}</small></article>`).join('');
 const w=data('weather');
 if(w){$('weather-value').textContent=w.current.temperature_2m+'°C';$('weather-caption').textContent='Provider time '+new Date(w.source_date).toLocaleString();drawLine('weather-chart',w.hourly,'temperature',p=>new Date(p.time).toLocaleTimeString([],{hour:'2-digit'}));$('weather-detail').textContent=`Humidity ${w.current.relative_humidity_2m}% · Wind ${w.current.wind_speed_10m} km/h · Precipitation ${w.current.precipitation} mm. Model-based current weather; refreshed every 60 seconds.`;}
 const f=data('fred');
 if(f){$('fred-value').textContent=f.latest.value+'%';$('fred-caption').textContent='Observation '+f.source_date;}
 const c=data('census');
 if(!c)$('census-caption').textContent=get('census')?.status==='setup'?'Census API key required':'Waiting for Census';
 if(c){$('census-value').textContent=(c.total_population/1e6).toFixed(1)+'M';$('census-caption').textContent=c.year+' ACS estimates · 50 states + DC';}
 $('economic-detail').innerHTML=(f?`<h3>US unemployment rate</h3><p class="muted">Monthly, seasonally adjusted · FRED / BLS</p><table class="mini-table"><tbody>${f.points.slice(-6).reverse().map(p=>`<tr><td>${esc(p.date)}</td><td>${p.value}%</td></tr>`).join('')}</tbody></table>`:empty('FRED data is not available yet. See source status above.'))+(c?`<h3>Population by state</h3><p class="muted">${c.year} ACS 1-year estimates</p><table class="mini-table"><tbody>${c.states.slice(0,5).map(p=>`<tr><td>${esc(p.name)}</td><td>${p.population.toLocaleString()}</td></tr>`).join('')}</tbody></table>`:'');
 const p=data('products');
 $('product-detail').innerHTML=p?`<h3>${esc(p.name)}</h3><p>${esc(p.brand)}</p><p class="muted">Barcode ${esc(p.barcode)} · Nutri-Score ${esc(p.nutrition_grade.toUpperCase())}<br>Sugars: ${p.sugars_100g==null?'Not supplied':esc(p.sugars_100g)+' g / 100 g'}</p><a href="${esc(p.record_url)}" target="_blank" rel="noopener noreferrer">View original product record</a>`:empty('Open Food Facts data is not available yet.');
 const sec=data('sec');
 $('sec-detail').innerHTML=sec?`<h3>${esc(sec.company)} filings</h3>${sec.filings.map(f=>`<div class="log"><a href="${esc(f.url)}" target="_blank" rel="noopener noreferrer">${esc(f.form)} · ${esc(f.date)}</a></div>`).join('')}`:empty(get('sec')?.error||'Waiting for SEC EDGAR.');
 const r=data('retail');
 if(r){$('retail-value').textContent='£'+(r.net_sales_gbp/1e6).toFixed(2)+'M';$('retail-caption').textContent=r.source_date+' · historical';$('retail-detail').textContent=`${r.rows.toLocaleString()} source rows · ${r.invoice_count.toLocaleString()} distinct invoices · ${r.customers.toLocaleString()} identified purchasing customers · ${r.cancellation_rows.toLocaleString()} cancellation/negative-quantity rows · ${r.excluded_rows} unusable rows. Net sales sum quantity × unit price, including adjustments; these are not current business sales.`;drawLine('retail-chart',r.monthly,'sales',p=>p.month);$('segments').innerHTML=Object.entries(r.segments).map(([name,count])=>`<div class="segment"><strong>${count.toLocaleString()}</strong><span>${esc(name)}</span></div>`).join('')+`<p class="muted">${esc(r.segment_method)}</p>`;}
 else{$('retail-detail').textContent=get('retail')?.error||'Downloading and aggregating the original workbook. This may take a minute on first launch.';}
 const ai=s.copilot||{};$('gemini-state').textContent=ai.status==='connected'?'Gemini connected':ai.status==='error'?ai.error:ai.status==='configured'?'Gemini configured · ready to ask':'Gemini key not configured';
 $('business-note').textContent=s.mode==='demo'?'SIMULATION: these transactions are generated locally and are not real business activity.':'Only authenticated business transactions appear here. Public source data is displayed separately above.';
 if(s.mode==='live'&&!s.products.length){$('risk').textContent='—';$('revenue').textContent='—';$('transactions').textContent='—';$('units').textContent='Business source not connected';}
}

const iconPaths={overview:'<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',chart:'<path d="M4 3v17h17M8 15l4-5 4 2 5-7"/>',database:'<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 4 16 4 16 0V5M4 12c0 4 16 4 16 0"/>',spark:'<path d="m12 3 2.4 6.6L21 12l-6.6 2.4L12 21l-2.4-6.6L3 12l6.6-2.4ZM20 2v4m-2-2h4"/>',box:'<path d="m12 3 9 5-9 5-9-5 9-5Zm-9 5v10l9 5 9-5V8M12 13v10M7 5.7l9 5"/>',check:'<rect x="4" y="3" width="16" height="18" rx="3"/><path d="m8 12 3 3 5-6"/>',activity:'<path d="M2 12h5l3-8 4 16 3-8h5"/>',shield:'<path d="m12 3 8 3v6c0 5-8 9-8 9s-8-4-8-9V6l8-3Z"/><path d="m8 12 3 3 5-6"/>',sun:'<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1 1m12 12 1 1M5 19l1-1M18 6l1-1"/>',users:'<circle cx="9" cy="8" r="3"/><path d="M3 21v-3a6 6 0 0 1 12 0v3M16 5a3 3 0 0 1 0 6m2 4a4 4 0 0 1 3 4v2"/>',wallet:'<rect x="3" y="5" width="18" height="15" rx="3"/><path d="M17 10h4v5h-4a2.5 2.5 0 0 1 0-5ZM4 5l12-3v3"/>',download:'<path d="M12 3v12m-4-4 4 4 4-4M4 16v4h16v-4"/>',menu:'<path d="M4 6h16M4 12h16M4 18h16"/>'};
document.querySelectorAll('[data-icon]').forEach(el=>{el.innerHTML=`<svg class="icon" viewBox="0 0 24 24" aria-hidden="true">${iconPaths[el.dataset.icon]||iconPaths.overview}</svg>`;});
$('today-label').textContent=new Date().toLocaleDateString('en-US',{weekday:'long',month:'long',day:'numeric',year:'numeric'});
let toastTimer;
function showToast(message){$('toast').textContent=message;$('toast').hidden=false;clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('toast').hidden=true,3000);}
function closeNavigation(){document.body.classList.remove('nav-open');$('sidebar-overlay').hidden=true;$('menu-toggle').setAttribute('aria-expanded','false');}
$('menu-toggle').addEventListener('click',()=>{const open=!document.body.classList.contains('nav-open');document.body.classList.toggle('nav-open',open);$('sidebar-overlay').hidden=!open;$('menu-toggle').setAttribute('aria-expanded',String(open));});
$('sidebar-overlay').addEventListener('click',closeNavigation);
document.addEventListener('keydown',e=>{if(e.key==='Escape')closeNavigation();});
$('focus-copilot').addEventListener('click',()=>{$('copilot-panel').scrollIntoView({behavior:'smooth',block:'center'});$('question').focus({preventScroll:true});});
document.querySelectorAll('.view-tabs a').forEach(a=>a.addEventListener('click',()=>{document.querySelectorAll('.view-tabs a').forEach(el=>el.classList.remove('selected'));a.classList.add('selected');}));

let resizeTimer;window.addEventListener('resize',()=>{clearTimeout(resizeTimer);resizeTimer=setTimeout(()=>{if(latest)renderFeeds(latest);},150);});
