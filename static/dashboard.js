'use strict';

const $ = id => document.getElementById(id);
const colors = {Brake:'#123c69', Warn:'#ac2b61', OverSpeed:'#123c69', Gap:'#ac2b61', Interval:'#123c69'};
const labels = {Brake:'Торможение', Warn:'Предупреждение', OverSpeed:'Превышение', Track:'Track', Gap:'Разрыв записей'};
const objectNames = {Unknown:'Не установлен', Ped:'Пешеход', Pedestrian:'Пешеход', Car:'Автомобиль', TrafficLightSignal:'Светофор', SpeedLimit:'Ограничение скорости'};
const stateNames = {Pilot_Ready:'Готов к движению', Start_Moving:'Начало движения', Yield:'Уступает управление', Moving:'Движение', Warn_Moving:'Предупреждение', Warn_Yield:'Уступает с предупреждением', cpilot:'Система', auto:'Система', driver:'Водитель', ProperlyWork:'Работает', Unavailable:'Недоступна', No:'Не активен', WarningAct:'Предупреждение', ActuationAct:'Торможение', Brake:'Торможение', Active:'Активен', Blinking:'Ожидание'};
const fmt = new Intl.NumberFormat('ru-RU');
const state = {speedMode:'wagon', catalog:null, trip:null, start:0, end:0, cursor:0, winStart:0, winEnd:0, overview:{episodes:[],gaps:[]}, rows:[], gaps:[], selected:null, page:0, request:0};
const PAGE_SIZE = 8;
let batchPoll=null;
const aiState = {ready:false, job:null, poll:null, resultRequest:0};
const aiStatusNames = {rules_ready:'Разбор по правилам', pending:'Ожидает разбора', queued:'В очереди', running:'Генерация…', completed:'Разбор готов', error:'Ошибка · повторить'};
const escapeHtml = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function time(t, milliseconds=false) { const d = new Date(t + 10800000); return d.toISOString().slice(11, 19); }
function day(t) { return new Date(t + 10800000).toISOString().slice(0,10).split('-').reverse().join('.'); }
function inputTime(t) { return new Date(t + 10800000).toISOString().slice(0,19); }
function parseTime(value) { return value ? Date.parse(value + '+03:00') : NaN; }
function value(v, digits=1) { return v === null || v === undefined ? '-' : Number(v).toLocaleString('ru-RU', {maximumFractionDigits:digits}); }
function sensorSpeed(r) { const values=[r.sensor1,r.sensor2].filter(v=>v!=null); return values.length ? values.reduce((a,b)=>a+b,0)/values.length : null; }
function translate(v) { return v == null || v === '' ? '-' : stateNames[v] || v; }
function command(v) { return v == null ? '-' : v < 0 ? 'торможение' : v > 0 ? 'тяга' : 'нейтральное'; }
function commandKind(v) { return v == null ? 'off' : v < 0 ? 'alert' : v > 0 ? 'ok' : 'off'; }
function badge(v, kind='') { return `<span class="badge ${kind}">${escapeHtml(v)}</span>`; }
function flagBadge(v) { return badge(v == null ? '-' : v ? 'вкл' : 'выкл', v == null ? 'off' : v ? 'alert' : 'off'); }
function types() { return [...document.querySelectorAll('.filter input:checked')].map(input => input.value); }
async function analyzeSplit(){ const response=await fetch('/api/ai/analyze-all?'+query(),{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(Object.fromEntries(query()))}); const data=await response.json(); if(!response.ok)throw Error(data.error); await loadOverview(); }
function query(extra={}) { return new URLSearchParams({trip:state.trip.id, start:state.start, end:state.end, types:types().join(','), view:$('analysisView').value, segment_seconds:$('segmentSeconds').value, ...extra}); }
async function api(path, params) { const response = await fetch(path + (params ? '?' + params : '')); const data = await response.json(); if (!response.ok) throw Error(data.error || 'Не удалось загрузить данные'); return data; }
function fail(error) { $('notice').hidden=false; $('notice').className='notice error'; $('notice').textContent=error.message; }
function safely(action) { return (...args) => Promise.resolve().then(() => action(...args)).catch(fail); }
function announce() { $('notice').hidden=true; }

function populateTrips() {
    const items = state.catalog.datasets.filter(d => d.loco.includes($('loco').value));
    $('trip').innerHTML = items.map(d => `<option value="${escapeHtml(d.id)}">${d.format === 'JSONSEQ' ? 'Журнал' : 'Фрагмент CSV'} · ${day(d.start)} · ${time(d.start)}–${time(d.end)}${day(d.start) !== day(d.end) ? ' (+1 день)' : ''}${d.format === 'CSV' ? ' · ' + escapeHtml((d.display_name || d.sources[0]).replace('move_detailed_7826_', '').replace('.csv', '')) : ''}</option>`).join('');
}
async function chooseTrip() {
    stopEpisodePlayback();
    state.trip = state.catalog.datasets.find(d => d.id === $('trip').value);
    state.start=state.trip.start; state.end=state.trip.end; state.selected=null; state.page=0; aiState.job=null; renderAIReport();
    $('rangeStart').value=inputTime(state.start).slice(0,19); $('rangeEnd').value=inputTime(state.end).slice(0,19);
    announce();
    await loadOverview();
    await navigate(state.start);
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
    renderAIList(); drawOverview(); const a=overview.analysis;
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
    stopEpisodePlayback();
    const clamped=Math.round(Math.max(state.start,Math.min(t,state.end)));
    const span=Number($('windowSize').value)*1000;
    let start=Math.max(state.start, clamped-span*.36), end=Math.min(state.end,start+span);
    start=Math.max(state.start,end-span);
    if(episode){start=Math.max(state.start,episode.start);end=Math.min(state.end,episode.end);}
    const request=++windowRequest;
    const data=await api('/api/window',query({start,end}));
    if(request !== windowRequest) return;
    if(state.selected?.id!==episode?.id){aiState.job=null;++aiState.resultRequest;if(aiState.poll){clearTimeout(aiState.poll);aiState.poll=null;}}
    state.cursor=episode ? Math.max(start,Math.min(clamped,end)) : clamped; state.selected=episode; state.winStart=start; state.winEnd=Math.max(end,start+1); state.rows=data.rows; state.gaps=data.gaps;
    if(episode)state.page=Math.max(0,Math.floor(state.overview.episodes.findIndex(e=>e.id===episode.id)/PAGE_SIZE));
    $('cursorSlider').min=start; $('cursorSlider').max=end; $('cursorSlider').value=state.cursor;
    $('windowTitle').textContent=`Окно ${time(start)}–${time(end)}${episode ? ' · Эпизод №'+(episode.sequence || episode.id) : ''}`;
    renderCursor(); renderAIList();
    updateEpisodeControls();
    renderAIReport();
    await refreshAIResult();
}
function moveCursor(t, playback=false) {
    if(!playback)stopEpisodePlayback();
    state.cursor=Math.round(Math.max(state.winStart,Math.min(t,state.winEnd)));
    renderCursor();
}
let episodeAnimation=null, episodeLastTick=0;
function updateEpisodeControls(){
    const selected=state.selected;
    $('episodeAnalysis').hidden=!selected;
    $('episodePlay').disabled=!selected || selected.end<=selected.start;
    $('episodeReplay').disabled=!selected;
    $('reconstruction').disabled=!selected;
    $('openAI').disabled=!selected;
    $('episodePlaybackStatus').textContent=selected ? `Эпизод № ${selected.sequence || selected.id} · ${time(selected.start)}–${time(selected.end)} МСК` : 'Выберите эпизод для воспроизведения';
}
function stopEpisodePlayback(){
    if(episodeAnimation!==null)cancelAnimationFrame(episodeAnimation);
    episodeAnimation=null;
    $('episodePlay').textContent='▶ Воспроизвести';
}
function toggleEpisodePlayback(){
    if(episodeAnimation!==null){stopEpisodePlayback();return;}
    if(!state.selected || state.winEnd<=state.winStart)return;
    if(state.cursor>=state.winEnd)moveCursor(state.winStart,true);
    $('episodePlay').textContent='Ⅱ Пауза';
    episodeLastTick=performance.now();
    function tick(now){
        const target=state.cursor+(now-episodeLastTick)*Number($('episodeRate').value);
        episodeLastTick=now;
        moveCursor(target,true);
        if(target>=state.winEnd){stopEpisodePlayback();return;}
        episodeAnimation=requestAnimationFrame(tick);
    }
    episodeAnimation=requestAnimationFrame(tick);
}

function currentRecord() {
    // Binary search: select the last observed state at or before the cursor.
    let lo=0, hi=state.rows.length;
    while(lo < hi) { const mid=(lo+hi)>>>1; if(state.rows[mid].t <= state.cursor) lo=mid+1; else hi=mid; }
    return lo ? state.rows[lo-1] : null;
}
function renderCursor() {
    $('cursorLabel').textContent=time(state.cursor,true); $('cursorInput').value=inputTime(state.cursor); $('cursorSlider').value=state.cursor;
    renderState(); drawAll();
}
function lampHtml(kind,text,title) { return `<span class="lamp-wrap" title="${escapeHtml(title||text)}"><i class="lamp ${kind}"></i><span>${escapeHtml(text)}</span></span>`; }
function flagLamp(v) { return v==null ? lampHtml('grey','-') : v ? lampHtml('green','включён') : lampHtml('red','выключен','TurnOff'); }
function subsystemLamp(sub) {
    const status=sub.status, act=sub.act;
    if(status==null && act==null)return lampHtml('grey','-');
    if(status && status!=='ProperlyWork')return lampHtml('red',{TurnOff:'выключена',TemporaryOff:'временно выключена',Error:'ошибка'}[status]||status,status);
    if(act && act!=='No')return lampHtml('green',/Warn/i.test(act)?'предупреждение':'включена',act);
    return lampHtml('yellow','работает','ProperlyWork');
}
function stateRow(label, content) { return `<div class="state-row"><span>${escapeHtml(label)}</span><span>${content}</span></div>`; }
function pairRow(items) { return '<div class="lamp-grid pair">'+items.map(([l,c])=>`<div class="lamp-tile"><span>${escapeHtml(l)}</span><span class="pair-val">${c}</span></div>`).join('')+'</div>'; }
function renderState() {
    const r=currentRecord();
    $('stateTime').textContent=r ? time(r.t,true) : '-';
    const age=r ? (state.cursor-r.t)/1000 : Infinity;
    if(!r) { $('state').innerHTML='<p class="muted">Нет данных на выбранный момент</p>'; for(const id of ['speedValue','warnValue'])$(id).textContent='-';return; }
    const source=`${r.ref.file} · запись ${r.ref.record}${r.ref.eventIndex == null ? '' : ' · событие '+r.ref.eventIndex}`;
    const coord=v=>(v==null||Number(v)===0)?'-':Number(v).toLocaleString('ru-RU',{minimumFractionDigits:6,maximumFractionDigits:6});
    const cell=(label,content,cls='')=>`<div class="cell ${cls}"><small>${escapeHtml(label)}</small><b>${content}</b></div>`;
    const lamp=(label,kind,title)=>`<div class="cell lampcell ${kind==='darkred'?'is-error':''}" title="${escapeHtml(title||'')}"><i class="lamp ${kind}"></i><small>${escapeHtml(label)}</small>${kind==='darkred'?'<em class="err-badge">ошибка</em>':''}</div>`;
    const flagKind=v=>v==null?'grey':v?'green':'red';
    const subKind=sub=>{ if(sub.status==null&&sub.act==null)return 'grey'; if(sub.status==='Error')return 'darkred'; if(sub.status&&sub.status!=='ProperlyWork')return 'red'; if(sub.act&&sub.act!=='No')return 'green'; return 'yellow'; };
    let html='<div class="cells c2">'+cell('Широта',escapeHtml(coord(r.lat)))+cell('Долгота',escapeHtml(coord(r.lon)))
        +cell('Управление',escapeHtml(translate(r.controller)))+cell('Режим',escapeHtml(translate(r.mode)))+'</div>';
    html+='<div class="section-label">ПОДСИСТЕМЫ</div><div class="cells c3">'+Object.entries(r.subsystems).map(([label,sub])=>lamp(label,subKind(sub),[sub.status,sub.act,sub.state].filter(Boolean).map(translate).join(' · '))).join('')+'</div>';
    html+='<div class="cells c2">'+cell('Целевой объект',escapeHtml(objectNames[r.object] || r.object || '-'))+cell('Напряжение сети',escapeHtml(value(r.voltage,0))+(r.voltage == null ? '' : ' В'))+'</div>';
    html+='<div class="section-label">ТОРМОЗНЫЕ СИГНАЛЫ</div><div class="cells c2">'+cell('Система',badge(command(r.system),commandKind(r.system)))+cell('Рукоятка водителя',badge(command(r.driver),commandKind(r.driver)))+'</div>';
    html+='<div class="cells c3">'+Object.entries({mechanical:'Механический',rail:'Рельсовый',emergency:'Экстренный',crash:'Аварийный',skid:'Юз колёс'}).map(([key,label])=>lamp(label,flagKind(r[key]))).join('')+'</div>';
    html+='<div class="cells c1">'+cell('Маршрут · позиция',escapeHtml(r.route || '-')+' · '+escapeHtml(value(r.position,0))+(r.position == null ? '' : ' м'))+'</div>';
    html+='<div class="lamp-legend"><span><i class="lamp green"></i>включено</span><span><i class="lamp yellow"></i>штатно</span><span><i class="lamp red"></i>выключено</span><span><i class="lamp darkred"></i>ошибка</span></div>';
    $('state').innerHTML=html; $('state').title=source;
    const st=speedStatus(r), stText={over:'Скорость превышена',near:'Скорость почти превышена',ok:'Скорость в норме',none:'Нет требуемой скорости'}[st];
    $('speedValue').innerHTML=`<span class="speed-chip ${st}">${stText}</span><span class="speed-nums">${value(speedOf(r))} / ${value(r.goalSpeed)} км/ч</span>`;
    $('warnValue').textContent=r.warn==null?'-':`уровень ${value(r.warn,0)}`;
    $('voltageValue').textContent=`${value(r.voltage,0)} В · путь ${value(r.position,0)} м`;
}
function renderAIList() {
    const list=state.overview.episodes;
    $('episodeSelect').innerHTML='<option value="">'+(list.length?'Выберите эпизод…':'Нет эпизодов для выбранных фильтров')+'</option>'+list.map(e=>`<option value="${escapeHtml(e.id)}">№ ${escapeHtml(e.sequence || e.id)} · ${time(e.start)}–${time(e.end)} · ${escapeHtml(e.label)} · ${escapeHtml(aiStatusNames[e.status] || 'Ожидает разбора')}</option>`).join('');
    const selected=list.find(e=>e.id===state.selected?.id);
    $('episodeSelect').value=selected ? String(selected.id) : '';
    $('episodeSelect').disabled=!list.length;
    $('episodeSelection').innerHTML=selected ? `<span>№ ${escapeHtml(selected.sequence || selected.id)} · ${time(selected.start)}–${time(selected.end)} МСК</span>${badge(aiStatusNames[selected.status] || 'Ожидает разбора',selected.status==='completed'?'ok':selected.status==='error'?'alert':'off')}` : '<span>Выбранный эпизод появится на графиках и в отдельных окнах разбора.</span>';
}

function canvasContext(id) {
    const canvas=$(id), width=Math.max(100,canvas.getBoundingClientRect().width), height=Number(canvas.getAttribute('height'));
    const ratio=window.devicePixelRatio || 1;
    canvas.style.height=height+'px'; canvas.width=Math.round(width*ratio); canvas.height=Math.round(height*ratio);
    // Reset CSS height's logical attribute after scaling via data-height.
    const ctx=canvas.getContext('2d'); ctx.setTransform(ratio,0,0,ratio,0,0); ctx.font='12px Helvetica, Arial, sans-serif';
    return {canvas,ctx,w:width,h:height};
}
const canvasHeights={overview:104,detailTimeline:150,speedChart:250,commandChart:200,warnChart:170,voltageChart:170};
function context(id) { $(id).setAttribute('height',canvasHeights[id]); return canvasContext(id); }
function domain(t,start,end,left,width) { return left+(t-start)/Math.max(1,end-start)*width; }
function drawOverview() {
    if(!state.trip) return;
    const {ctx,w,h}=context('overview'), left=16,right=w-16, width=right-left;
    ctx.fillStyle='#eee2dc';ctx.fillRect(left,16,width,31);
    for(const gap of state.overview.gaps) { ctx.fillStyle='#eee2dc'; const a=domain(Math.max(gap.start,state.start),state.start,state.end,left,width),b=domain(Math.min(gap.end,state.end),state.start,state.end,left,width);ctx.fillRect(a,16,Math.max(1,b-a),31); }
    for(const episode of (state.overview.marks || state.overview.episodes)) {
        const x=domain(Math.max(episode.start,state.start),state.start,state.end,left,width);
        ctx.fillStyle=colors[episode.type];ctx.globalAlpha=.75;ctx.fillRect(x,22,Math.max(2,domain(Math.min(episode.end,state.end),state.start,state.end,left,width)-x),19);ctx.globalAlpha=1;
    }
    const a=domain(state.winStart,state.start,state.end,left,width),b=domain(state.winEnd,state.start,state.end,left,width);
    ctx.strokeStyle='#123c69';ctx.lineWidth=1;ctx.strokeRect(a-2,13,Math.max(5,b-a+4),37);
    ctx.fillStyle='#bab2b5'; for(let i=0;i<=8;i++) { const t=state.start+(state.end-state.start)*i/8;ctx.textAlign=i===0 ? 'left': i===8 ? 'right':'center';ctx.fillText(time(t).slice(0,5),left+width*i/8,68); }
    ctx.textAlign='left';ctx.fillStyle='#bab2b5';ctx.font='12px Helvetica, Arial, sans-serif';ctx.fillText(`${day(state.start)} → ${day(state.end)}`,left,h-6);
}
function drawDetailTimeline() {
    const {ctx,w,h}=context('detailTimeline'),left=150,width=w-left-16;
    const categories=['Brake','Warn','OverSpeed','Gap'];
    categories.forEach((type,i) => { const y=18+i*28;ctx.fillStyle='#123c69';ctx.textAlign='left';ctx.font='13px Helvetica, Arial, sans-serif';ctx.fillText(labels[type],0,y+4);ctx.strokeStyle='#eee2dc';ctx.beginPath();ctx.moveTo(left,y);ctx.lineTo(left+width,y);ctx.stroke();
        if(type === 'Gap' && types().includes(type)) { for(const gap of state.gaps) { const a=domain(Math.max(gap.start,state.winStart),state.winStart,state.winEnd,left,width), b=domain(Math.min(gap.end,state.winEnd),state.winStart,state.winEnd,left,width);ctx.fillStyle='#fcf3ee';ctx.fillRect(a,y-7,Math.max(1,b-a),14); } }
        else if(types().includes(type)) { for(const row of state.rows) if(row.event===type && row.t>=state.winStart && row.t<=state.winEnd) {ctx.fillStyle=colors[type];ctx.fillRect(domain(row.t,state.winStart,state.winEnd,left,width),y-7,3,14);} }
    });
    if(state.selected) { const e=state.selected,a=domain(Math.max(e.start,state.winStart),state.winStart,state.winEnd,left,width), b=domain(Math.min(e.end,state.winEnd),state.winStart,state.winEnd,left,width);ctx.fillStyle='#123c690c';ctx.fillRect(a,4,Math.max(2,b-a),112);ctx.strokeStyle='#123c69';ctx.setLineDash([3,3]);ctx.strokeRect(a,4,Math.max(2,b-a),112);ctx.setLineDash([]); }
    axisTime(ctx,state.winStart,state.winEnd,left,width,h-5,5);
    drawCursor(ctx,domain(state.cursor,state.winStart,state.winEnd,left,width),4,118);
}
function axisTime(ctx,start,end,left,width,y,ticks=6) {ctx.fillStyle='#bab2b5';ctx.font='12px Helvetica, Arial, sans-serif';for(let i=0;i<=ticks;i++){ctx.textAlign=i===0?'left':i===ticks?'right':'center';ctx.fillText(time(start+(end-start)*i/ticks),left+width*i/ticks,y);}}
function drawCursor(ctx,x,top,bottom) {ctx.strokeStyle='#123c69';ctx.lineWidth=1;ctx.beginPath();ctx.moveTo(x,top);ctx.lineTo(x,bottom);ctx.stroke();}
function drawChart(id, series, min, max) {
    const {ctx,w,h}=context(id), left=52,width=w-left-8,top=10,bottom=h-26,height=bottom-top;
    const x=t=>domain(t,state.winStart,state.winEnd,left,width), y=v=>bottom-(v-min)/(max-min)*height;
    ctx.save();ctx.beginPath();ctx.rect(left,top,width,height);ctx.clip();
    if(state.selected) {ctx.fillStyle='#eee2dc';ctx.fillRect(x(state.selected.start),top,Math.max(2,x(state.selected.end)-x(state.selected.start)),height);}
    for(const gap of state.gaps) {ctx.fillStyle='#eee2dc';ctx.fillRect(x(gap.start),top,x(gap.end)-x(gap.start),height);}
    // Event marks are included on every parameter chart.
    for(const e of (state.overview.marks || state.overview.episodes)) if(e.start>=state.winStart && e.start<=state.winEnd) {ctx.fillStyle=colors[e.type];ctx.globalAlpha=.5;ctx.fillRect(x(e.start),top,3,7);ctx.globalAlpha=1;}
    if(id==='speedChart') {
        // Vertical bands over the zones where speed crosses (red) or approaches (yellow) the required value
        for(let i=0;i<state.rows.length-1;i++) {
            const row=state.rows[i], next=state.rows[i+1], st=speedStatus(row);
            if(next.t-row.t>10000 || (st!=='over' && st!=='near'))continue;
            ctx.fillStyle=st==='over'?'#ac2b6130':'#bab2b526';
            ctx.fillRect(x(row.t),top,Math.max(1.5,x(next.t)-x(row.t)),height);
        }
    }
    if(id==='commandChart') {
        for(let i=0;i<state.rows.length-1;i++) {
            const row=state.rows[i], next=state.rows[i+1];
            if(next.t-row.t>10000)continue;
            // Bottom ribbons show observed control/mode and active brake feedback.
            ctx.fillStyle=/Warn/i.test(row.mode || '')?'#ac2b6180':row.controller==='driver'?'#fcf3ee':'#fcf3ee';
            ctx.fillRect(x(row.t),bottom-5,Math.max(1,x(next.t)-x(row.t)),5);
            if(row.mechanical||row.rail||row.emergency||row.crash){ctx.fillStyle='#ac2b6170';ctx.fillRect(x(row.t),bottom-11,Math.max(1,x(next.t)-x(row.t)),5);}
        }
    }
    ctx.restore();
    const gridTicks=id==='commandChart'?6:id==='speedChart'?max/20:4;
    for(let i=0;i<=gridTicks;i++) {const v=min+(max-min)*i/gridTicks;ctx.strokeStyle=v===0 && min<0?'#bab2b5':'#eee2dc';ctx.lineWidth=.7;ctx.beginPath();ctx.moveTo(left,y(v));ctx.lineTo(left+width,y(v));ctx.stroke();if(id!=='commandChart'){ctx.fillStyle='#123c69';ctx.textAlign='right';ctx.font='12px Helvetica, Arial, sans-serif';ctx.fillText(value(v,0),left-8,y(v)+4);}}
    if(id==='commandChart'){ctx.fillStyle='#123c69';ctx.textAlign='right';ctx.font='12px Helvetica, Arial, sans-serif';ctx.fillText('тяга',left-6,top+12);ctx.fillText('0',left-6,y(0)+4);ctx.fillText('торм.',left-6,bottom-4);}
    ctx.save();ctx.beginPath();ctx.rect(left,top,width,height);ctx.clip();
    let hasData=false;
    for(const item of series) {
        ctx.strokeStyle=item.color;ctx.fillStyle=item.color;ctx.lineWidth=2;ctx.setLineDash(item.dashed ? [4,3]:[]);ctx.beginPath();let previous=null;
        for(const row of state.rows) {const v=item.get(row);if(v==null || !Number.isFinite(v)){previous=null;continue;}hasData=true;const px=x(row.t),py=y(v);
            if(item.points) {ctx.moveTo(px+2,py);ctx.arc(px,py,2,0,Math.PI*2);} else if(!previous || row.t-previous.t>10000)ctx.moveTo(px,py);else ctx.lineTo(px,py);
            previous=row;
        }
        if(item.points)ctx.fill();else if(!item.status)ctx.stroke();ctx.setLineDash([]);
        if(item.status){
            ctx.lineWidth=3;ctx.lineCap='round';
            for(let i=0;i<state.rows.length-1;i++){const a=state.rows[i],b=state.rows[i+1],va=item.get(a),vb=item.get(b);
                if(va==null||vb==null||b.t-a.t>10000)continue;
                ctx.strokeStyle=SPEED_COLORS[speedStatus(b)];ctx.beginPath();ctx.moveTo(x(a.t),y(va));ctx.lineTo(x(b.t),y(vb));ctx.stroke();}
            ctx.lineCap='butt';
        }
        const current=currentRecord(), v=current ? item.get(current):null;
        if(v!=null && current && state.cursor-current.t<=10000) {ctx.beginPath();ctx.arc(x(state.cursor),y(v),3,0,Math.PI*2);ctx.fillStyle='#fff';ctx.fill();ctx.stroke();}
    }
    drawCursor(ctx,x(state.cursor),top,bottom);ctx.restore();axisTime(ctx,state.winStart,state.winEnd,left,width,h-5,5);
    if(!hasData){ctx.textAlign='center';ctx.fillStyle='#bab2b5';ctx.fillText('Параметр отсутствует в источнике',left+width/2,top+height/2);}
}
const SPEED_COLORS={over:'#ac2b61',near:'#bab2b5',ok:'#123c69',none:'#123c69'};
const SPEED_GETTERS={wagon:r=>sensorSpeed(r),s1:r=>r.sensor1,s2:r=>r.sensor2,s3:r=>r.sensor3};
function speedOf(r) { return SPEED_GETTERS[state.speedMode](r); }
function speedStatus(r) {
    const v=speedOf(r), limit=r.goalSpeed;
    if(v==null || limit==null)return 'none';
    return v>limit+1 ? 'over' : v>limit-3 ? 'near' : 'ok';
}
function drawAll() {
    if(!state.trip || !state.rows) return;
    drawOverview();drawDetailTimeline();
    const speeds=state.rows.flatMap(r=>[r.goalSpeed,speedOf(r)]).filter(v=>v!=null);
    const maxSpeed=Math.max(60,Math.ceil(speeds.reduce((a,b)=>Math.max(a,b),0)/20)*20);
    drawChart('speedChart',[{color:SPEED_COLORS.none,get:speedOf,status:true},{color:'#123c69',get:r=>r.goalSpeed,dashed:true},{color:'#bab2b5',get:r=>r.event==='Track'?r.speed:null,points:true}],0,maxSpeed);
    drawChart('commandChart',[{color:'#123c69',get:r=>r.system},{color:'#ac2b61',get:r=>r.driver}],-15,15);
    const warns=state.rows.map(r=>r.warn).filter(v=>v!=null);
    const volts=state.rows.map(r=>r.voltage).filter(v=>v!=null);
    drawChart('voltageChart',[{color:'#123c69',get:r=>r.voltage}],0,Math.max(200,Math.ceil(volts.reduce((a,b)=>Math.max(a,b),0)/200)*200));
    drawChart('warnChart',[{color:'#ac2b61',get:r=>r.warn}],0,Math.max(10,Math.ceil(warns.reduce((a,b)=>Math.max(a,b),0)/50)*50));
}
function clickTime(event,id,start,end,left=52) {const rect=$(id).getBoundingClientRect();const width=rect.width-left-(id==='overview'?16:8);return start+Math.max(0,Math.min(1,(event.clientX-rect.left-left)/width))*(end-start);}
async function openEpisode(e) {if(!e){await navigate(state.cursor);return;}state.page=Math.floor(state.overview.episodes.findIndex(item=>item.id===e.id)/PAGE_SIZE);await navigate(e.start,e);}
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
function renderEpisodeChronicle() {
    const target=$('episodeChronicle'), job=aiState.job;
    if(!state.selected){target.innerHTML='<p class="muted">Выберите эпизод для просмотра хроники.</p>';return;}
    const report=job?.report;
    const observations=report?.observations?.length ? report.observations : (report?.parts || []).flatMap(part=>part.observations || []);
    if(observations?.length){
        const stamp=text=>escapeHtml(text).replace(/\d{2}:\d{2}:\d{2}(?:–\d{2}:\d{2}:\d{2})?/g,m=>`<b class="ai-stamp">${m}</b>`);
        target.innerHTML='<ol class="chronicle-timeline">'+observations.map(item=>`<li><button type="button" class="chronicle-moment" data-time="${Number(item.time_ms)}" title="Перейти к моменту на графиках"><time class="chronicle-time">${Number.isFinite(Number(item.time_ms)) ? time(Number(item.time_ms)) : '—'}</time><span class="chronicle-text">${stamp(item.text)}</span></button></li>`).join('')+'</ol><p class="chronicle-hint">Нажмите на момент, чтобы перейти к нему на графиках.</p>';
        return;
    }
    const message=job?.empty?'В этом эпизоде нет записей.':job?.status==='error'?'Не удалось сформировать хронику. Повторите ИИ-разбор.':['queued','running'].includes(job?.status)?'Хроника формируется…':'Откройте ИИ-разбор, чтобы сформировать хронику эпизода.';
    target.innerHTML=`<p class="muted">${message}</p>`;
}
function renderAIReport() {
    renderEpisodeChronicle();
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
        const names=['Что зарегистрировала система и в какой момент?','Какие предупреждения были зафиксированы?','Какие типы торможения применялись?','Как менялись скорость и другие параметры до, во время и после события?','Чем завершился эпизод?','Каких сведений не хватает?'];
        html+=`<div class="ai-report-meta"><span></span><button class="copy-report" type="button">Копировать</button></div>`;
        // Time stamps are highlighted; fact ids stay in JSON export only.
        const stamp=text=>escapeHtml(text).replace(/\d{2}:\d{2}:\d{2}(?:–\d{2}:\d{2}:\d{2})?/g,m=>`<b class="ai-stamp">${m}</b>`);
        function content(part){
            let text='';
            text+='<details class="ai-detail"><summary>Получить подробный анализ</summary>';
            for(const section of part.sections || [])text+=`<div class="ai-section"><div class="ai-question"><span class="ai-num">${section.n}</span>${escapeHtml(names[section.n-1])}</div><ul>${section.statements.map(item=>`<li>${stamp(item.text)}</li>`).join('')}</ul></div>`;
            text+='</details>';
            return text;
        }
        html+=content(report);
        if(report.parts?.length>1)html+='<div class="ai-parts">'+report.parts.map((part,i)=>`<details><summary>Часть ${i+1} · ${part.mode==='model'?'Qwen':'правила'}</summary>${content(part)}</details>`).join('')+'</div>';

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
    document.querySelectorAll('.filter input').forEach(input=>input.addEventListener('change',safely(async()=>{state.page=0;await loadOverview();if(state.selected&&!state.overview.episodes.some(e=>e.id===state.selected.id)){await navigate(state.cursor);return;}renderAIList();updateEpisodeControls();drawAll();await refreshAIResult();})));
    $('speedMode').addEventListener('click',e=>{const b=e.target.closest('button[data-mode]');if(!b)return;state.speedMode=b.dataset.mode;
        document.querySelectorAll('#speedMode button').forEach(x=>x.classList.toggle('active',x===b));if(state.trip)renderCursor();});
    $('windowSize').addEventListener('change',safely(()=>navigate(state.cursor,state.selected)));
    $('cursorSlider').addEventListener('input',e=>moveCursor(Number(e.target.value)));
    $('goCursor').addEventListener('click',safely(async()=>{const t=parseTime($('cursorInput').value);if(!Number.isFinite(t)||t<state.start||t>state.end)throw Error('Время курсора должно входить в выбранный диапазон.');await navigate(t,nearestEpisode(t,2000));announce();}));
    $('cursorInput').addEventListener('keydown',e=>{if(e.key==='Enter')$('goCursor').click();});
    for(const id of ['speedChart','commandChart','warnChart','voltageChart','detailTimeline'])$(id).addEventListener('click',e=>moveCursor(clickTime(e,id,state.winStart,state.winEnd,id==='detailTimeline'?150:52)));
    $('overview').addEventListener('click',safely(async e=>{const t=clickTime(e,'overview',state.start,state.end,16);const episode=nearestEpisode(t,(state.end-state.start)*.009);if(episode)await openEpisode(episode);else await navigate(t);}));
    $('previous').addEventListener('click',safely(async()=>{const e=[...state.overview.episodes].reverse().find(e=>e.start<state.cursor-1);await openEpisode(e);}));
    $('next').addEventListener('click',safely(async()=>{const e=state.overview.episodes.find(e=>e.start>state.cursor+1);await openEpisode(e);}));
    $('episodePlay').addEventListener('click',toggleEpisodePlayback);
    $('episodeReplay').addEventListener('click',()=>{stopEpisodePlayback();if(state.selected)moveCursor(state.winStart);});
    document.addEventListener('visibilitychange',()=>{if(document.hidden)stopEpisodePlayback();});
    $('episodeSelect').addEventListener('change',safely(()=>openEpisode(state.overview.episodes.find(e=>String(e.id)===$('episodeSelect').value))));
    $('episodeChronicle').addEventListener('click',event=>{const moment=event.target.closest('button[data-time]');if(moment)moveCursor(Number(moment.dataset.time));});
    $('checkAI').addEventListener('click',safely(checkAI));
    $('generateAI').addEventListener('click',safely(generateAI));
    $('downloadAIInput').addEventListener('click',()=>{if(state.selected){const a=document.createElement('a');a.href='/api/ai/input?'+query({episode:state.selected.id});a.download='episode-input.csv';a.click();}});
    $('aiReport').addEventListener('click',safely(async event=>{if(event.target.closest('.copy-report')){const text=aiState.job?.report?.summary||'';await navigator.clipboard?.writeText(text);event.target.textContent='Скопировано';setTimeout(()=>{event.target.textContent='Копировать';},1500);return;}const button=event.target.closest('[data-time]');if(button){await navigate(Number(button.dataset.time),state.selected);await showRaw(Number(button.dataset.record));}}));
    for(const format of ['Csv','Json'])$('export'+format).addEventListener('click',()=>{const a=document.createElement('a');a.href='/api/export?'+query({format:format.toLowerCase()});a.download='episodes-for-ai.'+format.toLowerCase();a.click();});
    $('reconstruction').addEventListener('click',safely(()=>{stopEpisodePlayback();return openReconstruction();}));
    $('openAI').addEventListener('click',()=>{stopEpisodePlayback();renderAIReport();$('aiModal').showModal();});
    $('closeAI').addEventListener('click',()=>$('aiModal').close());
    $('closeModal').addEventListener('click',()=>$('modal').close());
    new ResizeObserver(()=>{if(state.trip)drawAll();}).observe($('overview').parentElement);
    await chooseTrip();
    await checkAI();
}
safely(init)();

(function(){const el=document.getElementById('mskClock');if(!el)return;const tick=()=>{el.textContent=new Date(Date.now()+10800000).toISOString().slice(11,19)};tick();setInterval(tick,1000);})();
