'use strict';

const $ = id => document.getElementById(id);
const colors = {Brake:'#6250a7', Warn:'#c29950', OverSpeed:'#3f929d', Gap:'#c26b73', Interval:'#6250a7'};
const labels = {Brake:'Торможение', Warn:'Предупреждение', OverSpeed:'Превышение', Track:'Track', Gap:'Разрыв записей'};
const objectNames = {Unknown:'Не установлен', Ped:'Пешеход', Pedestrian:'Пешеход', Car:'Автомобиль', TrafficLightSignal:'Светофор', SpeedLimit:'Ограничение скорости'};
const stateNames = {Yield:'Уступает управление', Moving:'Движение', Warn_Moving:'Движение с предупреждением', Warn_Yield:'Уступает с предупреждением', cpilot:'Система', auto:'Система', driver:'Водитель', ProperlyWork:'Работает', Unavailable:'Недоступна', No:'Не активен', WarningAct:'Предупреждение', ActuationAct:'Торможение', Brake:'Торможение', Active:'Активен', Blinking:'Ожидание'};
const fmt = new Intl.NumberFormat('ru-RU');
const state = {catalog:null, trip:null, start:0, end:0, cursor:0, winStart:0, winEnd:0, overview:{episodes:[],gaps:[]}, rows:[], gaps:[], selected:null, page:0, request:0};
const PAGE_SIZE = 8;
let batchPoll=null;
const aiState = {ready:false, job:null, poll:null, resultRequest:0};
const aiStatusNames = {rules_ready:'Разбор по правилам', pending:'Ожидает разбора', queued:'В очереди', running:'Генерация…', completed:'Разбор готов', error:'Ошибка · повторить'};
const escapeHtml = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function time(t, milliseconds=false) { const d = new Date(t + 10800000); return d.toISOString().slice(11, milliseconds ? 23 : 19); }
function day(t) { return new Date(t + 10800000).toISOString().slice(0,10).split('-').reverse().join('.'); }
function inputTime(t) { return new Date(t + 10800000).toISOString().slice(0,23); }
function parseTime(value) { return value ? Date.parse(value + '+03:00') : NaN; }
function value(v, digits=1) { return v === null || v === undefined ? 'нет данных' : Number(v).toLocaleString('ru-RU', {maximumFractionDigits:digits}); }
function sensorSpeed(r) { const values=[r.sensor1,r.sensor2].filter(v=>v!=null); return values.length ? values.reduce((a,b)=>a+b,0)/values.length : null; }
function translate(v) { return v == null || v === '' ? 'нет данных' : stateNames[v] || v; }
function badge(v, kind='') { return `<span class="badge ${kind}">${escapeHtml(v)}</span>`; }
function flagBadge(v) { return badge(v == null ? 'нет данных' : v ? 'вкл' : 'выкл', v == null ? 'off' : v ? 'alert' : 'off'); }
function types() { return [...document.querySelectorAll('.filter input:checked')].map(input => input.value); }
async function analyzeSplit(){ const response=await fetch('/api/ai/analyze-all?'+query(),{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(Object.fromEntries(query()))}); const data=await response.json(); if(!response.ok)throw Error(data.error); await loadOverview(); }
function query(extra={}) { return new URLSearchParams({trip:state.trip.id, start:state.start, end:state.end, types:types().join(','), view:$('analysisView').value, segment_seconds:$('segmentSeconds').value, ...extra}); }
async function api(path, params) { const response = await fetch(path + (params ? '?' + params : '')); const data = await response.json(); if (!response.ok) throw Error(data.error || 'Не удалось загрузить данные'); return data; }
function fail(error) { $('notice').className='notice error'; $('notice').textContent=error.message; }
function safely(action) { return (...args) => Promise.resolve().then(() => action(...args)).catch(fail); }
function announce() { $('notice').className='notice'; $('notice').textContent=state.trip.format === 'CSV' ? 'CSV: все строки обработаны по правилам аналитика. Отсутствующие параметры отмечены как «нет данных».' : 'Журнал JSONSEQ · повторные записи исключены · поясняющие примеры отделены от телеметрии.'; }

function populateTrips() {
    const items = state.catalog.datasets.filter(d => d.loco.includes($('loco').value));
    $('trip').innerHTML = items.map(d => `<option value="${escapeHtml(d.id)}">${d.format === 'JSONSEQ' ? 'Журнал' : 'Фрагмент CSV'} · ${day(d.start)} · ${time(d.start)}–${time(d.end)}${day(d.start) !== day(d.end) ? ' (+1 день)' : ''}${d.format === 'CSV' ? ' · ' + escapeHtml((d.display_name || d.sources[0]).replace('move_detailed_7826_', '').replace('.csv', '')) : ''}</option>`).join('');
}
async function chooseTrip() {
    state.trip = state.catalog.datasets.find(d => d.id === $('trip').value);
    state.start=state.trip.start; state.end=state.trip.end; state.selected=null; state.page=0; aiState.job=null; renderAIReport();
    $('rangeStart').value=inputTime(state.start).slice(0,19); $('rangeEnd').value=inputTime(state.end).slice(0,19);
    announce();
    await loadOverview();
    const first=state.overview.episodes.find(e => e.type === 'Brake') || state.overview.episodes[0];
    await navigate(first ? first.start : state.start, first || null);
    renderQuality();
}
async function loadOverview() {
    const request=++state.request;
    const overview=await api('/api/overview', query());
    if (request !== state.request) return;
    state.overview=overview;
    for (const type of ['Brake','Warn','OverSpeed']) $('count'+type).textContent=fmt.format(overview.counts[type] || 0);
    $('countGap').textContent=fmt.format(overview.gaps.length);
    $('recordCount').textContent=fmt.format(overview.records)+' записей';
    $('episodeCount').textContent=fmt.format(overview.episodes.length)+' эпизодов';
    $('aiListCount').textContent=fmt.format(overview.episodes.length)+' эпизодов · '+overview.episodes.filter(e=>e.status==='completed').length+' разборов готово';
    renderAIList(); drawOverview(); const a=overview.analysis; $('analysisCoverage').textContent=a ? `Все данные: ${fmt.format(a.processed_rows)} / ${fmt.format(a.total_rows)} строк · ${fmt.format(a.facts)} фактов · ${a.batch?.message || ''}` : '';
    if(batchPoll)clearTimeout(batchPoll);
    if(['queued','running'].includes(a?.batch?.status))batchPoll=setTimeout(()=>loadOverview().then(refreshAIResult).catch(fail),2000);
}
async function applyRange() {
    const start=parseTime($('rangeStart').value), end=parseTime($('rangeEnd').value);
    if (!Number.isFinite(start) || !Number.isFinite(end) || start >= end) throw Error('Укажите корректный диапазон: начало должно быть раньше окончания.');
    if (end < state.trip.start || start > state.trip.end) throw Error('В выбранном диапазоне нет этой поездки.');
    state.start=Math.max(start,state.trip.start); state.end=Math.min(end,state.trip.end); state.page=0; state.selected=null;
    await loadOverview(); await openEpisode(state.overview.episodes[0]);
    announce();
}
let windowRequest=0;
async function navigate(t, episode=null) {
    const clamped=Math.round(Math.max(state.start,Math.min(t,state.end)));
    const span=Number($('windowSize').value)*1000;
    let start=Math.max(state.start, clamped-span*.36), end=Math.min(state.end,start+span);
    start=Math.max(state.start,end-span);
    const request=++windowRequest;
    const data=await api('/api/window',query({start,end}));
    if(request !== windowRequest) return;
    state.cursor=clamped; state.selected=episode; state.winStart=start; state.winEnd=Math.max(end,start+1); state.rows=data.rows; state.gaps=data.gaps;
    if(episode)state.page=Math.max(0,Math.floor(state.overview.episodes.findIndex(e=>e.id===episode.id)/PAGE_SIZE));
    $('cursorSlider').min=start; $('cursorSlider').max=end; $('cursorSlider').value=state.cursor;
    $('windowTitle').textContent=`Окно ${time(start)}–${time(end)}${episode ? ' · Эпизод №'+(episode.sequence || episode.id) : ''}`;
    renderCursor(); renderAIList();
    await refreshAIResult();
}
function moveCursor(t) {
    state.cursor=Math.round(Math.max(state.winStart,Math.min(t,state.winEnd)));
    renderCursor();
}
function currentRecord() {
    // Binary search: select the last observed state at or before the cursor.
    let lo=0, hi=state.rows.length;
    while(lo < hi) { const mid=(lo+hi)>>>1; if(state.rows[mid].t <= state.cursor) lo=mid+1; else hi=mid; }
    return lo ? state.rows[lo-1] : null;
}
function renderCursor() {
    $('cursorLabel').textContent=time(state.cursor,true); $('cursorInput').value=inputTime(state.cursor); $('cursorSlider').value=state.cursor;
    renderState(); renderEvidence(); drawAll();
}
function stateRow(label, content) { return `<div class="state-row"><span>${escapeHtml(label)}</span><span>${content}</span></div>`; }
function renderState() {
    const r=currentRecord();
    $('stateTime').textContent=r ? time(r.t,true) : 'нет данных';
    const age=r ? (state.cursor-r.t)/1000 : Infinity;
    $('stateFreshness').className='state-freshness'+(age>10 ? ' stale' : '');
    $('stateFreshness').textContent=r ? (age>10 ? 'Разрыв записей · состояние устарело на ' : 'Возраст записи: ')+value(age)+' с' : 'До курсора нет записей';
    if(!r) { $('state').innerHTML='<p class="muted">Нет данных на выбранный момент</p>'; $('components').innerHTML=''; for(const id of ['speedValue','commandValue','warnValue'])$(id).textContent='нет данных';return; }
    const source=`${r.ref.file} · запись ${r.ref.record}${r.ref.eventIndex == null ? '' : ' · событие '+r.ref.eventIndex}`;
    let html=stateRow('Управление',badge(translate(r.controller)))+stateRow('Режим',escapeHtml(translate(r.mode)))+stateRow('АБПВ',badge(r.adas==null?'нет данных':r.adas?'вкл':'выкл',r.adas?'ok':'off'));
    html+='<div class="section-label">ПОДСИСТЕМЫ</div>';
    for(const [label,sub] of Object.entries(r.subsystems)) {
        const active=sub.act && sub.act !== 'No';
        const color=active ? /Warn/i.test(sub.act) ? 'warn' : 'alert' : 'off';
        html+=stateRow(label,badge(translate(sub.status),sub.status === 'ProperlyWork' ? 'ok':'off')+badge(translate(sub.act),color));
        if(sub.state && sub.state !== sub.status) html+=stateRow('Состояние · '+label,escapeHtml(translate(sub.state)));
    }
    html+=stateRow('Целевой объект',escapeHtml(objectNames[r.object] || r.object || 'нет данных'));
    html+='<div class="section-label">ТОРМОЗНЫЕ СИГНАЛЫ</div>';
    html+=stateRow('Команда системы',badge(value(r.system,0)))+stateRow('Рукоятка водителя',badge(value(r.driver,0),'warn'));
    for(const [key,label] of Object.entries({mechanical:'Механический',rail:'Рельсовый',emergency:'Экстренный',crash:'Аварийный'})) html+=stateRow(label,flagBadge(r[key]));
    html+=stateRow('Юз колёс',flagBadge(r.skid))+stateRow('Напряжение сети',escapeHtml(value(r.voltage,0))+(r.voltage == null ? '' : ' В'));
    html+=stateRow('Маршрут · позиция',escapeHtml(r.route || 'нет данных')+' · '+escapeHtml(value(r.position,0))+(r.position == null ? '' : ' м'));
    $('state').innerHTML=html; $('state').title=source;
    $('components').innerHTML=Object.entries(r.components).map(([label,on]) => badge(label+(on == null ? ' · ?':''),on == null ? 'off' : on ? 'ok':'alert')).join('');
    $('speedValue').textContent=`${value(sensorSpeed(r))} факт · ${value(r.goalSpeed)} требуемая`;
    $('commandValue').textContent=`${value(r.system,0)} система · ${value(r.driver,0)} водитель`;
    $('warnValue').textContent=value(r.warn,0);
}
function renderEvidence() {
    const near=state.rows.filter(r => Math.abs(r.t-state.cursor)<=800), current=currentRecord();
    $('evidenceInfo').textContent=near.length ? near.length+' записей · нажмите для проверки' : 'Нет записей в пределах ±0,8 с';
    $('evidence').innerHTML=near.length ? near.slice(0,50).map(r => `<tr data-id="${r.id}" tabindex="0" role="button" aria-label="Проверить запись ${r.ref.record}" class="${current && r.id===current.id ? 'selected':''}"><td>${time(r.t,true)}</td><td>${escapeHtml(r.event)}</td><td>${value(sensorSpeed(r))}</td><td>${escapeHtml(objectNames[r.object] || r.object || '—')}</td><td>${value(r.system,0)}</td><td>${value(r.driver,0)}</td></tr>`).join('') : '<tr><td colspan="6" class="empty">Нет записей у курсора</td></tr>';
    $('showRaw').disabled=!current;
}
function renderAIList() {
    const list=state.overview.episodes, pages=Math.max(1,Math.ceil(list.length/PAGE_SIZE));
    state.page=Math.max(0,Math.min(state.page,pages-1));
    $('aiRows').innerHTML=list.length ? list.slice(state.page*PAGE_SIZE,(state.page+1)*PAGE_SIZE).map(e => `<tr data-id="${escapeHtml(e.id)}" tabindex="0" role="button" aria-label="Открыть эпизод ${e.sequence || e.id}" class="${state.selected && state.selected.id===e.id ? 'selected':''}"><td>№ ${e.sequence || e.id}</td><td>${time(e.start)}–${time(e.end)}</td><td><span style="color:${colors[e.type]}">●</span> ${escapeHtml(e.label)}</td><td>${badge(aiStatusNames[e.status] || 'Ожидает разбора',e.status==='completed'?'ok':e.status==='error'?'alert':'off')}</td></tr>`).join('') : '<tr><td colspan="4" class="empty">Нет эпизодов для выбранных фильтров</td></tr>';
    $('pageLabel').textContent=`${state.page+1} / ${pages}`; $('pagePrev').disabled=state.page===0; $('pageNext').disabled=state.page>=pages-1;
}
function renderQuality() {
    $('sourceLabel').textContent=`${state.trip.format} · ${state.trip.sources.length} файл(а)`;
    $('qualityDetails').innerHTML='<p>'+state.trip.sources.map(escapeHtml).join('<br>')+'</p><ul>'+state.catalog.diagnostics.map(line => '<li>'+escapeHtml(line)+'</li>').join('')+'</ul><p>Пакеты events распакованы в отдельные события. Одинаковые записи из разных JSONSEQ исключены. Смена журнала — в 04:00 МСК. CSV остаются отдельными фрагментами; даты CSV читаются как MM/DD/YYYY согласно ISO-датам журнала. Эпизод — последовательность событий одного типа с промежутком не более 15 с для торможений и 2 с для остальных событий. Разрыв записей — промежуток более 10 с; он не доказывает неисправность. Счётчики торможений, предупреждений и превышений показывают количество записей, список — количество сгруппированных эпизодов.</p>';
}

// Canvas charts share an identical time domain and one cursor. No interpolation
// is used for the displayed state; missing-data intervals stay explicitly shaded.
function canvasContext(id) {
    const canvas=$(id), width=Math.max(100,canvas.getBoundingClientRect().width), height=Number(canvas.getAttribute('height'));
    const ratio=window.devicePixelRatio || 1;
    canvas.style.height=height+'px'; canvas.width=Math.round(width*ratio); canvas.height=Math.round(height*ratio);
    // Reset CSS height's logical attribute after scaling via data-height.
    const ctx=canvas.getContext('2d'); ctx.setTransform(ratio,0,0,ratio,0,0); ctx.font='10px Helvetica, Arial, sans-serif';
    return {canvas,ctx,w:width,h:height};
}
const canvasHeights={overview:94,detailTimeline:116,speedChart:190,commandChart:180,warnChart:140};
function context(id) { $(id).setAttribute('height',canvasHeights[id]); return canvasContext(id); }
function domain(t,start,end,left,width) { return left+(t-start)/Math.max(1,end-start)*width; }
function drawOverview() {
    if(!state.trip) return;
    const {ctx,w,h}=context('overview'), left=16,right=w-16, width=right-left;
    ctx.fillStyle='#f0f1f5';ctx.fillRect(left,16,width,31);
    for(const gap of state.overview.gaps) { ctx.fillStyle='#f3dce0'; const a=domain(Math.max(gap.start,state.start),state.start,state.end,left,width),b=domain(Math.min(gap.end,state.end),state.start,state.end,left,width);ctx.fillRect(a,16,Math.max(1,b-a),31); }
    for(const episode of (state.overview.marks || state.overview.episodes)) {
        const x=domain(Math.max(episode.start,state.start),state.start,state.end,left,width);
        ctx.fillStyle=colors[episode.type];ctx.globalAlpha=.75;ctx.fillRect(x,22,Math.max(2,domain(Math.min(episode.end,state.end),state.start,state.end,left,width)-x),19);ctx.globalAlpha=1;
    }
    const a=domain(state.winStart,state.start,state.end,left,width),b=domain(state.winEnd,state.start,state.end,left,width);
    ctx.strokeStyle='#2f3341';ctx.lineWidth=1;ctx.strokeRect(a-2,13,Math.max(5,b-a+4),37);
    ctx.fillStyle='#9896a1'; for(let i=0;i<=8;i++) { const t=state.start+(state.end-state.start)*i/8;ctx.textAlign=i===0 ? 'left': i===8 ? 'right':'center';ctx.fillText(time(t).slice(0,5),left+width*i/8,65); }
    ctx.textAlign='left';ctx.fillStyle='#a29eac';ctx.font='9px Helvetica, Arial, sans-serif';ctx.fillText(`${day(state.start)} → ${day(state.end)}`,left,h-6);
}
function drawDetailTimeline() {
    const {ctx,w,h}=context('detailTimeline'),left=112,width=w-left-16;
    const categories=['Brake','Warn','OverSpeed','Gap'];
    categories.forEach((type,i) => { const y=15+i*21;ctx.fillStyle='#7f7d89';ctx.textAlign='left';ctx.fillText(labels[type],0,y+3);ctx.strokeStyle='#f1f0f5';ctx.beginPath();ctx.moveTo(left,y);ctx.lineTo(left+width,y);ctx.stroke();
        if(type === 'Gap' && types().includes(type)) { for(const gap of state.gaps) { const a=domain(Math.max(gap.start,state.winStart),state.winStart,state.winEnd,left,width), b=domain(Math.min(gap.end,state.winEnd),state.winStart,state.winEnd,left,width);ctx.fillStyle='#e7bfc6';ctx.fillRect(a,y-5,Math.max(1,b-a),10); } }
        else if(types().includes(type)) { for(const row of state.rows) if(row.event===type && row.t>=state.winStart && row.t<=state.winEnd) {ctx.fillStyle=colors[type];ctx.fillRect(domain(row.t,state.winStart,state.winEnd,left,width),y-5,2,10);} }
    });
    if(state.selected) { const e=state.selected,a=domain(Math.max(e.start,state.winStart),state.winStart,state.winEnd,left,width), b=domain(Math.min(e.end,state.winEnd),state.winStart,state.winEnd,left,width);ctx.fillStyle='#6250a70c';ctx.fillRect(a,4,Math.max(2,b-a),80);ctx.strokeStyle='#9d8bc6';ctx.setLineDash([3,3]);ctx.strokeRect(a,4,Math.max(2,b-a),80);ctx.setLineDash([]); }
    axisTime(ctx,state.winStart,state.winEnd,left,width,h-5,5);
    drawCursor(ctx,domain(state.cursor,state.winStart,state.winEnd,left,width),4,87);
}
function axisTime(ctx,start,end,left,width,y,ticks=6) {ctx.fillStyle='#9896a1';ctx.font='9px Helvetica, Arial, sans-serif';for(let i=0;i<=ticks;i++){ctx.textAlign=i===0?'left':i===ticks?'right':'center';ctx.fillText(time(start+(end-start)*i/ticks),left+width*i/ticks,y);}}
function drawCursor(ctx,x,top,bottom) {ctx.strokeStyle='#303745';ctx.lineWidth=1;ctx.beginPath();ctx.moveTo(x,top);ctx.lineTo(x,bottom);ctx.stroke();}
function drawChart(id, series, min, max) {
    const {ctx,w,h}=context(id), left=34,width=w-left-8,top=8,bottom=h-23,height=bottom-top;
    const x=t=>domain(t,state.winStart,state.winEnd,left,width), y=v=>bottom-(v-min)/(max-min)*height;
    ctx.save();ctx.beginPath();ctx.rect(left,top,width,height);ctx.clip();
    if(state.selected) {ctx.fillStyle='#f1edf8';ctx.fillRect(x(state.selected.start),top,Math.max(2,x(state.selected.end)-x(state.selected.start)),height);}
    for(const gap of state.gaps) {ctx.fillStyle='#f7e8eb';ctx.fillRect(x(gap.start),top,x(gap.end)-x(gap.start),height);}
    // Event marks are included on every parameter chart.
    for(const e of (state.overview.marks || state.overview.episodes)) if(e.start>=state.winStart && e.start<=state.winEnd) {ctx.fillStyle=colors[e.type];ctx.globalAlpha=.5;ctx.fillRect(x(e.start),top,2,5);ctx.globalAlpha=1;}
    if(id==='commandChart') {
        for(let i=0;i<state.rows.length-1;i++) {
            const row=state.rows[i], next=state.rows[i+1];
            if(next.t-row.t>10000)continue;
            // Bottom ribbons show observed control/mode and active brake feedback.
            ctx.fillStyle=/Warn/i.test(row.mode || '')?'#c2995080':row.controller==='driver'?'#e8d8b6':'#d4ccea';
            ctx.fillRect(x(row.t),bottom-3,Math.max(1,x(next.t)-x(row.t)),3);
            if(row.mechanical||row.rail||row.emergency||row.crash){ctx.fillStyle='#c26b7370';ctx.fillRect(x(row.t),bottom-7,Math.max(1,x(next.t)-x(row.t)),3);}
        }
    }
    ctx.restore();
    const gridTicks=id==='commandChart'?6:id==='speedChart'?max/20:4;
    for(let i=0;i<=gridTicks;i++) {const v=min+(max-min)*i/gridTicks;ctx.strokeStyle=v===0 && min<0?'#b4afb9':'#eeedf2';ctx.lineWidth=.7;ctx.beginPath();ctx.moveTo(left,y(v));ctx.lineTo(left+width,y(v));ctx.stroke();ctx.fillStyle='#96919e';ctx.textAlign='right';ctx.font='9px Helvetica, Arial, sans-serif';ctx.fillText(value(v,0),left-8,y(v)+3);}
    ctx.save();ctx.beginPath();ctx.rect(left,top,width,height);ctx.clip();
    let hasData=false;
    for(const item of series) {
        ctx.strokeStyle=item.color;ctx.fillStyle=item.color;ctx.lineWidth=1.6;ctx.setLineDash(item.dashed ? [4,3]:[]);ctx.beginPath();let previous=null;
        for(const row of state.rows) {const v=item.get(row);if(v==null || !Number.isFinite(v)){previous=null;continue;}hasData=true;const px=x(row.t),py=y(v);
            if(item.points) {ctx.moveTo(px+2,py);ctx.arc(px,py,2,0,Math.PI*2);} else if(!previous || row.t-previous.t>10000)ctx.moveTo(px,py);else ctx.lineTo(px,py);
            previous=row;
        }
        if(item.points)ctx.fill();else ctx.stroke();ctx.setLineDash([]);
        const current=currentRecord(), v=current ? item.get(current):null;
        if(v!=null && current && state.cursor-current.t<=10000) {ctx.beginPath();ctx.arc(x(state.cursor),y(v),3,0,Math.PI*2);ctx.fillStyle='#fff';ctx.fill();ctx.stroke();}
    }
    drawCursor(ctx,x(state.cursor),top,bottom);ctx.restore();axisTime(ctx,state.winStart,state.winEnd,left,width,h-5,5);
    if(!hasData){ctx.textAlign='center';ctx.fillStyle='#aaa4b3';ctx.fillText('Параметр отсутствует в источнике',left+width/2,top+height/2);}
}
function drawAll() {
    if(!state.trip || !state.rows) return;
    drawOverview();drawDetailTimeline();
    const speeds=state.rows.flatMap(r=>[r.speed,r.goalSpeed,r.sensor1,r.sensor2]).filter(v=>v!=null);
    const maxSpeed=Math.max(60,Math.ceil(speeds.reduce((a,b)=>Math.max(a,b),0)/20)*20);
    drawChart('speedChart',[{color:'#333b47',get:r=>sensorSpeed(r)},{color:'#3f929d',get:r=>r.goalSpeed,dashed:true},{color:'#93939e',get:r=>r.event==='Track'?r.speed:null,points:true}],0,maxSpeed);
    drawChart('commandChart',[{color:'#6250a7',get:r=>r.system},{color:'#c29950',get:r=>r.driver}],-15,15);
    const warns=state.rows.map(r=>r.warn).filter(v=>v!=null);
    drawChart('warnChart',[{color:'#c26b73',get:r=>r.warn}],0,Math.max(10,Math.ceil(warns.reduce((a,b)=>Math.max(a,b),0)/50)*50));
}
function clickTime(event,id,start,end,left=34) {const rect=$(id).getBoundingClientRect();const width=rect.width-left-(id==='overview'?16:8);return start+Math.max(0,Math.min(1,(event.clientX-rect.left-left)/width))*(end-start);}
async function openEpisode(e) {if(!e)return;state.page=Math.floor(state.overview.episodes.findIndex(item=>item.id===e.id)/PAGE_SIZE);await navigate(e.start,e);}
function nearestEpisode(t,threshold=Infinity) {let best=null,distance=Infinity;for(const e of state.overview.episodes){const d=t<e.start?e.start-t:t>e.end?t-e.end:0;if(d<distance || (d===distance && e.type==='Brake')){distance=d;best=e;}}return distance<=threshold?best:null;}
function updateAIButtons() {
    const busy=['queued','running'].includes(aiState.job?.status);
    $('generateAI').disabled=!state.selected || !aiState.ready || busy;
    $('generateAI').textContent=busy?'Формируем разбор…':aiState.job?.status==='completed'?'Сформировать заново':'Сформировать ИИ-разбор';
    $('downloadAIInput').disabled=!state.selected;
}
async function checkAI() {
    $('checkAI').disabled=true;
    try {
        const data=await api('/api/ai/status');
        aiState.ready=data.ready;
        $('aiConnection').textContent=data.message;
        $('aiConnection').className=data.ready?'connected':'disconnected';
        $('aiModelBadge').textContent=data.model;
        for(const [id,key] of [['aiTemperature','temperature'],['aiTopP','top_p'],['aiTopK','top_k'],['aiTokens','num_predict']])$(id).value=data.settings[key];
    } catch(error) {aiState.ready=false;$('aiConnection').textContent=error.message;}
    finally {$('checkAI').disabled=false;updateAIButtons();}
}
function renderAIReport() {
    const job=aiState.job;
    updateAIButtons();
    if(!state.selected){$('aiReport').innerHTML='<p class="muted">Выберите эпизод по шкале или в списке для ИИ-разбора.</p>';return;}
    let html=`<div class="ai-report-title">Эпизод № ${escapeHtml(state.selected.sequence || state.selected.id)} · ${time(state.selected.start)}–${time(state.selected.end)}</div>`;
    if(!job || job.status==='pending')html+='<p class="muted">Готов к разбору. Аналитик получит CSV с исходными параметрами и временным контекстом.</p>';
    else if(job.status==='queued' || job.status==='running')html+=`<p class="ai-progress">${job.status==='queued'?'Эпизод в очереди.':'Qwen3 4B анализирует CSV…'} Можно продолжать работу с дашбордом.</p>`;
    else if(job.status==='error')html+=`<p class="ai-error">${escapeHtml(job.error)}</p>`;
    else if(job.empty)html+='<p class="muted">В этом интервале нет записей.</p>';
    else if(job.report){
        const report=job.report;
        const names=['Регистрация','Предупреждения','Торможение','Параметры движения','Результат','Ограничения'];
        html+=`<p class="provenance">${report.mode==='model'?'Qwen · проверено по правилам':report.mode==='model+template'?'Qwen и шаблон по правилам':'Шаблон по правилам · без генерации моделью'} · обработано ${fmt.format(report.coverage.processed_rows)} строк с контекстом ±30 с</p>`;
        function content(part){
            let text='<div class="ai-observations">';
            for(const item of part.observations || [])text+=`<button class="ai-observation" data-time="${item.time_ms}" data-record="${item.source_row_id}"><span class="ai-time">${time(item.time_ms)}</span><span>${escapeHtml(item.text)}<small>Факты: ${escapeHtml(item.facts.join(', '))}</small></span></button>`;
            text+='</div>';
            for(const section of part.sections || [])text+=`<div class="ai-section"><b>${section.n}. ${names[section.n-1]}</b>${section.statements.map(item=>`<p>${escapeHtml(item.text)} <small>${escapeHtml(item.facts.join(', '))}</small></p>`).join('')}</div>`;
            return text;
        }
        html+=content(report);
        if(report.parts?.length>1)html+='<div class="ai-parts">'+report.parts.map((part,i)=>`<details><summary>Часть ${i+1} · ${part.mode==='model'?'Qwen':'правила'}</summary>${content(part)}</details>`).join('')+'</div>';
        html+=`<details><summary>Все подтверждающие факты (${report.facts.length})</summary>${report.facts.map(f=>`<p><b>${escapeHtml(f.id)}</b> · ${escapeHtml(f.t)}–${escapeHtml(f.t_end)} · ${escapeHtml(f.description)}</p>`).join('')}</details>`;
    }
    $('aiReport').innerHTML=html;
}
async function refreshAIResult() {
    if(aiState.poll){clearTimeout(aiState.poll);aiState.poll=null;}
    const request=++aiState.resultRequest;
    if(!state.selected){aiState.job=null;renderAIReport();return;}
    const trip=state.trip.id, episode=state.selected.id;
    const job=await api('/api/ai/result',query({episode}));
    if(request!==aiState.resultRequest || state.trip.id!==trip || state.selected?.id!==episode)return;
    aiState.job=job;
    const entry=state.overview.episodes.find(e=>e.id===episode);
    if(entry)entry.status=job.status;
    renderAIReport();renderAIList();
    $('aiListCount').textContent=fmt.format(state.overview.episodes.length)+' эпизодов · '+state.overview.episodes.filter(e=>e.status==='completed').length+' разборов готово';
    if(['queued','running'].includes(job.status))aiState.poll=setTimeout(()=>refreshAIResult().catch(fail),1500);
}
async function generateAI() {
    if(!state.selected)return;
    for(const id of ['aiTemperature','aiTopP','aiTopK','aiTokens'])if(!$(id).reportValidity())return;
    const trip=state.trip.id, episode=state.selected.id;
    const settings={temperature:Number($('aiTemperature').value),top_p:Number($('aiTopP').value),top_k:Number($('aiTopK').value),num_predict:Number($('aiTokens').value)};
    $('generateAI').disabled=true;
    try {
        const response=await fetch('/api/ai/analyze',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({trip,episode,settings,regenerate:aiState.job?.status==='completed'})});
        const job=await response.json();if(!response.ok)throw Error(job.error);
        if(state.trip.id===trip && state.selected?.id===episode){aiState.job=job;renderAIReport();await refreshAIResult();}
    } catch(error){if(state.trip.id===trip && state.selected?.id===episode){aiState.job={status:'error',error:error.message};renderAIReport();}}
}
async function openReconstruction(selected=state.selected){
    if(!selected)throw Error('Выберите эпизод в списке или на шкале.');
    const trip=state.trip.id,index=state.overview.episodes.findIndex(e=>e.id===selected.id);
    await Reconstruction.open('/api/reconstruction?'+query({episode:selected.id}),state.cursor,async frame=>{if(state.trip.id!==trip)return;await navigate(frame.t,selected);await showRaw(frame.source_row_id);},{
        hasPrevious:index>0,hasNext:index<state.overview.episodes.length-1,
        onEpisode:async delta=>{const target=state.overview.episodes[index+delta];if(target){await openEpisode(target);await openReconstruction(target);}}
    });
}
async function showRaw(id) {
    const data=await api('/api/raw',query({record:id}));
    $('modalTitle').textContent=`Исходная запись · ${data.ref.file}`;
    const p=document.createElement('p');p.textContent=`Запись ${data.ref.record}${data.ref.eventIndex==null?'':' · индекс события в пакете '+data.ref.eventIndex} · исходные поля без преобразований`;
    const pre=document.createElement('pre');pre.textContent=JSON.stringify(data.raw,null,2);
    $('modalContent').replaceChildren(p,pre);$('modal').showModal();
}
function rowActivation(container,action) {container.addEventListener('click',safely(e=>{const row=e.target.closest('tr[data-id]');if(row)return action(row.dataset.id);}));container.addEventListener('keydown',safely(e=>{if(e.key==='Enter'||e.key===' '){const row=e.target.closest('tr[data-id]');if(row){e.preventDefault();return action(row.dataset.id);}}}));}
async function init() {
    state.catalog=await api('/api/catalog');
    if(!state.catalog.datasets.length)throw Error('В проекте нет доступных поездок.');
    const locos=[...new Set(state.catalog.datasets.flatMap(d=>d.loco))];$('loco').innerHTML=locos.map(l=>`<option>${escapeHtml(l)}</option>`).join('');
    populateTrips();
    $('loco').addEventListener('change',safely(async()=>{populateTrips();await chooseTrip();}));
    $('trip').addEventListener('change',safely(chooseTrip));$('apply').addEventListener('click',safely(applyRange));
    $('splitRange').addEventListener('click',safely(async()=>{if(!$('segmentSeconds').reportValidity())return;$('analysisView').value='intervals';await analyzeSplit();await openEpisode(state.overview.episodes[0]);}));
    $('analysisView').addEventListener('change',safely(async()=>{state.page=0;await loadOverview();await openEpisode(state.overview.episodes[0]);}));
    $('uploadCsv').addEventListener('change',safely(async event=>{const file=event.target.files[0];if(!file)return;const response=await fetch('/api/upload?name='+encodeURIComponent(file.name),{method:'POST',headers:{'Content-Type':'text/csv'},body:file});const data=await response.json();if(!response.ok)throw Error(data.error);state.catalog=await api('/api/catalog');const trip=state.catalog.datasets.find(d=>d.id===data.trip);$('loco').innerHTML=[...new Set(state.catalog.datasets.flatMap(d=>d.loco))].map(l=>`<option>${escapeHtml(l)}</option>`).join('');$('loco').value=trip.loco[0];populateTrips();$('trip').value=trip.id;await chooseTrip();event.target.value='';}));
    $('reset').addEventListener('click',safely(chooseTrip));
    document.querySelectorAll('.filter input').forEach(input=>input.addEventListener('change',safely(async()=>{state.page=0;await loadOverview();if(state.selected&&state.selected.type!=='Interval'&&!types().includes(state.selected.type))state.selected=null;drawAll();await refreshAIResult();})));
    $('windowSize').addEventListener('change',safely(()=>navigate(state.cursor,state.selected)));
    $('cursorSlider').addEventListener('input',e=>moveCursor(Number(e.target.value)));
    $('goCursor').addEventListener('click',safely(async()=>{const t=parseTime($('cursorInput').value);if(!Number.isFinite(t)||t<state.start||t>state.end)throw Error('Время курсора должно входить в выбранный диапазон.');await navigate(t,nearestEpisode(t,2000));announce();}));
    $('cursorInput').addEventListener('keydown',e=>{if(e.key==='Enter')$('goCursor').click();});
    for(const id of ['speedChart','commandChart','warnChart','detailTimeline'])$(id).addEventListener('click',e=>moveCursor(clickTime(e,id,state.winStart,state.winEnd,id==='detailTimeline'?112:34)));
    $('overview').addEventListener('click',safely(async e=>{const t=clickTime(e,'overview',state.start,state.end,16);const episode=nearestEpisode(t,(state.end-state.start)*.009);if(episode)await openEpisode(episode);else await navigate(t);}));
    $('previous').addEventListener('click',safely(async()=>{const e=[...state.overview.episodes].reverse().find(e=>e.start<state.cursor-1);await openEpisode(e);}));
    $('next').addEventListener('click',safely(async()=>{const e=state.overview.episodes.find(e=>e.start>state.cursor+1);await openEpisode(e);}));
    $('pagePrev').addEventListener('click',()=>{state.page--;renderAIList();});$('pageNext').addEventListener('click',()=>{state.page++;renderAIList();});
    rowActivation($('aiRows'),id=>openEpisode(state.overview.episodes.find(e=>String(e.id)===id)));
    rowActivation($('evidence'),async key=>{const id=Number(key);const r=state.rows.find(r=>r.id===id);if(r)moveCursor(r.t);await showRaw(id);});
    $('showRaw').addEventListener('click',safely(()=>showRaw(currentRecord().id)));
    $('checkAI').addEventListener('click',safely(checkAI));
    $('generateAI').addEventListener('click',safely(generateAI));
    $('downloadAIInput').addEventListener('click',()=>{if(state.selected){const a=document.createElement('a');a.href='/api/ai/input?'+query({episode:state.selected.id});a.download='episode-input.csv';a.click();}});
    $('aiReport').addEventListener('click',safely(async event=>{const button=event.target.closest('button[data-time]');if(button){await navigate(Number(button.dataset.time),state.selected);await showRaw(Number(button.dataset.record));}}));
    for(const format of ['Csv','Json'])$('export'+format).addEventListener('click',()=>{const a=document.createElement('a');a.href='/api/export?'+query({format:format.toLowerCase()});a.download='episodes-for-ai.'+format.toLowerCase();a.click();});
    $('reconstruction').addEventListener('click',safely(()=>openReconstruction()));
    $('closeModal').addEventListener('click',()=>$('modal').close());
    new ResizeObserver(()=>{if(state.trip)drawAll();}).observe($('overview').parentElement);
    await chooseTrip();
    await checkAI();
}
safely(init)();
