'use strict';

// recon2d.py port: moving camera, arc-length rails, sensor progression,
// chronology, telemetry and timeline. Source observations stay unchanged.
window.Reconstruction = (() => {
    const el=id=>document.getElementById(id);
    const escape=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
    const clock=t=>new Date(t+10800000).toISOString().slice(11,23);
    const number=(v,d=1)=>v==null?'—':Number(v).toLocaleString('ru-RU',{maximumFractionDigits:d});
    const lerp=(a,b,k)=>a+(b-a)*k;
    const palette={rail:'#514e48',sleeper:'#eae7dc',system:'#514e48',driver:'#e85a4f',moving:'#514e48',crit:'#e85a4f',ink:'#514e48'};
    let data=null,cursor=0,playing=false,animation=null,lastTick=0,request=0,sourceCallback=null,options={},tween=null,scale=6,head=null,lastFrame=-2;
    let mapLayer=null;
    function updateMapStatus(){
        if(!mapLayer)return;
        const enabled=el('reconstructionMapEnabled').checked;
        el('reconstructionMapStatus').textContent=!enabled?'Карта скрыта':!current()?.position?'Карта недоступна: нет GPS в этом моменте':mapLayer.message;
        el('reconstructionMapRetry').hidden=mapLayer.status!=='error' || !el('reconstructionMapEnabled').checked;
    }
    function index(t=cursor){let lo=0,hi=data.frames.length;while(lo<hi){const mid=(lo+hi)>>>1;if(data.frames[mid].t<=t)lo=mid+1;else hi=mid;}return lo-1;}
    const current=()=>data&&index()>=0?data.frames[index()]:null;
    function stop(){playing=false;tween=null;if(animation)cancelAnimationFrame(animation);animation=null;el('reconstructionPlay').textContent='▶ Старт';}
    function seek(target,smooth=false){
        if(!data)return;stop();target=Math.max(data.episode.start,Math.min(Number(target),data.episode.end));
        if(smooth&&target!==cursor){tween={from:cursor,to:target,start:performance.now(),duration:350};lastTick=performance.now();animation=requestAnimationFrame(tick);}
        else{cursor=target;render();}
    }
    function tick(now){
        const dt=Math.max(0,(now-lastTick)/1000);lastTick=now;
        if(tween){const k=Math.min(1,(now-tween.start)/tween.duration);cursor=lerp(tween.from,tween.to,k*k*(3-2*k));if(k===1)tween=null;}
        else if(playing)cursor=Math.min(data.episode.end,cursor+dt*1000*Number(el('reconstructionRate').value));
        render(dt);if(cursor>=data.episode.end&&playing)stop();
        if(playing||tween)animation=requestAnimationFrame(tick);else animation=null;
    }
    function toggle(){if(playing||tween){stop();render();return;}if(!data?.frames.length)return;if(cursor>=data.episode.end)cursor=data.episode.start;playing=true;el('reconstructionPlay').textContent='Ⅱ Пауза';lastTick=performance.now();animation=requestAnimationFrame(tick);}
    function step(delta){if(!data?.frames.length)return;const i=index();let target=i;if(delta>0)target=i+1;else if(i>=0&&data.frames[i].t>=cursor-1)target=i-1;seek(data.frames[Math.max(0,Math.min(data.frames.length-1,target))].t,true);}
    function moment(delta){if(!data?.moments.length)return;const times=data.moments.map(m=>m.t);const target=delta>0?times.find(t=>t>cursor+1):[...times].reverse().find(t=>t<cursor-1);seek(target??(delta>0?times[times.length-1]:times[0]),true);}
    function point(path,s){
        if(path.points.length===1||path.length===0)return path.points[0];s=Math.max(0,Math.min(s,path.length));
        let lo=1,hi=path.acc.length-1;while(lo<hi){const mid=(lo+hi)>>>1;if(path.acc[mid]<s)lo=mid+1;else hi=mid;}
        const k=(s-path.acc[lo-1])/Math.max(1e-6,path.acc[lo]-path.acc[lo-1]);return path.points[lo-1].map((v,i)=>lerp(v,path.points[lo][i],k));
    }
    function heading(path,s){const a=point(path,s-10),b=point(path,s+10);return Math.atan2(b[1]-a[1],b[0]-a[0]);}
    function offset(path,s,side){const p=point(path,s),h=heading(path,s),extension=s<0?s:s>path.length?s-path.length:0;return[p[0]+Math.cos(h)*extension-Math.sin(h)*side,p[1]+Math.sin(h)*extension+Math.cos(h)*side];}
    function progress(frame){
        let s=frame.s;const next=data.frames[index()+1];
        if(s!=null&&next&&next.path_segment===frame.path_segment&&next.t>frame.t&&next.t-frame.t<=10000&&frame.localization!==false){s=lerp(s,next.s,Math.max(0,Math.min(1,(cursor-frame.t)/(next.t-frame.t))));}
        return s;
    }
    function context(id){const canvas=el(id),w=Math.max(100,canvas.clientWidth),h=canvas.clientHeight,ratio=devicePixelRatio||1;const width=Math.round(w*ratio),height=Math.round(h*ratio);if(canvas.width!==width||canvas.height!==height){canvas.width=width;canvas.height=height;}const ctx=canvas.getContext('2d');ctx.setTransform(ratio,0,0,ratio,0,0);ctx.clearRect(0,0,w,h);ctx.font='12px Helvetica, Arial, sans-serif';return{canvas,ctx,w,h};}
    function drawMap(dt=0){
        const{ctx,w,h}=context('reconstructionCanvas');ctx.fillStyle='#eae7dc';ctx.fillRect(0,0,w,h);
        const frame=current();if(!frame){ctx.fillStyle='#514e48';ctx.fillText(data?.frames.length?'До выбранного момента нет записи':'Нет записей для реконструкции',20,h/2);return;}
        let path=frame.path_segment==null?null:data.paths[frame.path_segment],s=progress(frame),schematic=false;
        if(!path||path.length<.1){schematic=true;const anchor=frame.position || [0,0];path={points:[[anchor[0],anchor[1]-160],[anchor[0],anchor[1]+180]],acc:[0,340],length:340};s=160;}
        const desired=heading(path,s);if(head==null||!dt)head=desired;else{const delta=Math.atan2(Math.sin(desired-head),Math.cos(desired-head));head+=delta*Math.min(1,dt*5);}
        const center=point(path,s),a=Math.PI/2-head;
        const w2s=p=>{const dx=p[0]-center[0],dy=p[1]-center[1];return[w/2+(dx*Math.cos(a)-dy*Math.sin(a))*scale,h*.68-(dx*Math.sin(a)+dy*Math.cos(a))*scale];};
        const to=(distance,side=0)=>w2s(offset(path,distance,side));
        // Keep the vehicle rigid even when a short/noisy GPS curve doubles back.
        const bodyTo=(distance,side=0)=>w2s([center[0]+Math.cos(head)*distance-Math.sin(head)*side,center[1]+Math.sin(head)*distance+Math.cos(head)*side]);
        const visible=Math.hypot(w,h)/scale,low=Math.max(0,s-visible),high=Math.min(path.length,s+visible);
        if(mapLayer && frame.position && el('reconstructionMapEnabled').checked){
            mapLayer.ensure(center,visible);
            mapLayer.draw(ctx,w2s,center,visible,scale,w,h);
        }
        updateMapStatus();
        ctx.strokeStyle='#8e8d8a0a';ctx.lineWidth=1;ctx.beginPath();for(let x=0;x<w;x+=40){ctx.moveTo(x,0);ctx.lineTo(x,h);}for(let y=0;y<h;y+=40){ctx.moveTo(0,y);ctx.lineTo(w,y);}ctx.stroke();
        const line=(start,end,side,color,width)=>{if(end<=start)return;ctx.strokeStyle=color;ctx.lineWidth=width;ctx.beginPath();for(let d=start;d<end;d+=1.5){const p=to(d,side);if(d===start)ctx.moveTo(...p);else ctx.lineTo(...p);}ctx.lineTo(...to(end,side));ctx.stroke();};
        for(let d=Math.floor(low/2)*2;d<=high;d+=2){ctx.strokeStyle=palette.sleeper;ctx.lineWidth=3;ctx.beginPath();ctx.moveTo(...to(d,-1.35));ctx.lineTo(...to(d,1.35));ctx.stroke();}
        line(low,s,0,'#8e8d8a',9);
        for(const over of data.over){const ia=index(over.start),ib=index(over.end);if(ia>=0&&ib>=0&&data.frames[ia].path_segment===frame.path_segment&&data.frames[ib].path_segment===frame.path_segment)line(Math.max(low,data.frames[ia].s),Math.min(high,data.frames[ib].s),0,'#eae7dc',10);}
        line(low,high,-.75,palette.rail,2);line(low,high,.75,palette.rail,2);
        data.moments.forEach((m,i)=>{const f=data.frames[index(m.t)];if(!f||f.path_segment==null||f.path_segment!==frame.path_segment)return;const p=to(f.s);if(p[1]<90||p[1]>h-30||p[0]<20||p[0]>w-20)return;ctx.strokeStyle=palette.system;ctx.lineWidth=1;ctx.beginPath();ctx.moveTo(...p);ctx.lineTo(p[0]-28,p[1]);ctx.stroke();ctx.beginPath();ctx.arc(p[0]-28,p[1],10,0,Math.PI*2);ctx.fillStyle=m.t<=cursor?palette.system:'#fff';ctx.fill();ctx.stroke();ctx.fillStyle=m.t<=cursor?'#fff':palette.system;ctx.textAlign='center';ctx.fillText(i+1,p[0]-28,p[1]+4);ctx.textAlign='left';});
        const danger=frame.reactions.danger,ahead=Math.max(8,Math.min(45,(frame.speed??0)/3.6*3,Math.max(8,(h*.68-110)/scale-15)));
        if(danger>0){ctx.fillStyle=danger===2?'#e85a4f28':'#514e4830';ctx.beginPath();[bodyTo(2.4,-1.6),bodyTo(2.4,1.6),bodyTo(2.4+ahead,5),bodyTo(2.4+ahead,-5)].forEach((p,i)=>i?ctx.lineTo(...p):ctx.moveTo(...p));ctx.closePath();ctx.fill();}
        const object=frame.object_type;
        if(danger>0&&['Ped','Pedestrian','Vehicle','Car','Tram'].includes(object)){
            const p=bodyTo(2.4+ahead,object==='Ped'||object==='Pedestrian'?2.2:3.2);ctx.save();ctx.translate(...p);ctx.strokeStyle=palette.ink;ctx.lineWidth=2;
            if(object==='Ped'||object==='Pedestrian'){ctx.strokeStyle=palette.crit;ctx.beginPath();ctx.arc(0,0,16,0,Math.PI*2);ctx.stroke();ctx.strokeStyle=palette.ink;ctx.beginPath();ctx.arc(0,-6,3,0,Math.PI*2);ctx.stroke();ctx.beginPath();ctx.moveTo(0,-3);ctx.lineTo(0,5);ctx.moveTo(-6,0);ctx.lineTo(6,0);ctx.moveTo(0,5);ctx.lineTo(-5,11);ctx.moveTo(0,5);ctx.lineTo(5,11);ctx.stroke();}
            else{ctx.fillStyle=object==='Tram'?'#514e48':palette.driver;ctx.beginPath();ctx.roundRect(-12,-22,24,44,5);ctx.fill();ctx.stroke();ctx.fillStyle='#fff9';ctx.fillRect(-8,-16,16,8);}
            ctx.restore();ctx.fillStyle=palette.ink;ctx.fillText((frame.object||'Объект')+' · условно',Math.max(12,Math.min(w-170,p[0]+22)),Math.max(110,Math.min(h-30,p[1]-20)));
        }
        if(frame.reactions.trafficlight>0||object==='TrafficLightSignal'){
            const p=bodyTo(2.4+ahead,-4.5);ctx.fillStyle=palette.ink;ctx.beginPath();ctx.roundRect(p[0]-9,p[1]-30,18,48,5);ctx.fill();['red','yellow','green'].forEach((name,i)=>{ctx.fillStyle=frame.light_color===name?{red:palette.crit,yellow:'#514e48',green:'#514e48'}[name]:'#514e48';ctx.beginPath();ctx.arc(p[0],p[1]-21+i*14,5,0,Math.PI*2);ctx.fill();});ctx.strokeStyle=palette.ink;ctx.lineWidth=3;ctx.beginPath();ctx.moveTo(p[0],p[1]+18);ctx.lineTo(p[0],p[1]+30);ctx.stroke();ctx.fillStyle='#514e48';ctx.fillText('Светофор · условно',Math.max(12,Math.min(w-150,p[0]-150)),Math.max(110,p[1]-35));
        }
        const polygon=(corners,color)=>{ctx.beginPath();corners.forEach(([d,side],i)=>{const p=bodyTo(d,side);if(i)ctx.lineTo(...p);else ctx.moveTo(...p);});ctx.closePath();ctx.fillStyle=color;ctx.fill();};
        // Compact schematic marker, independent of the real vehicle length.
        ctx.save();ctx.shadowColor='#514e4828';ctx.shadowBlur=12;polygon([[-2.4,-1.6],[2.4,-1.6],[2.4,1.6],[-2.4,1.6]],'#fff');ctx.restore();ctx.strokeStyle=palette.ink;ctx.lineWidth=1.5;ctx.stroke();
        const nose=frame.system_brake?palette.system:frame.driver_brake?palette.driver:palette.moving;polygon([[1.4,-1.6],[2.4,-1.6],[2.4,1.6],[1.4,1.6]],nose);
        polygon([[-1.4,-1.1],[.8,-1.1],[.8,1.1],[-1.4,1.1]],'#eae7dc');
        if(frame.braking||frame.system_brake||frame.driver_brake){for(const side of [-1.2,1.2]){const p=bodyTo(-2.4,side);ctx.fillStyle=palette.crit;ctx.beginPath();ctx.arc(...p,3,0,Math.PI*2);ctx.fill();}}
        if(frame.limit!=null){const p=bodyTo(10,-5);ctx.fillStyle='#fff';ctx.strokeStyle=palette.crit;ctx.lineWidth=4;ctx.beginPath();ctx.arc(...p,18,0,Math.PI*2);ctx.fill();ctx.stroke();ctx.fillStyle=palette.ink;ctx.textAlign='center';ctx.fillText(number(frame.limit,0),p[0],p[1]+4);ctx.textAlign='left';}
        const meters=Math.max(1,Math.round(60/scale));ctx.strokeStyle='#514e48';ctx.lineWidth=2;ctx.beginPath();ctx.moveTo(20,h-23);ctx.lineTo(20+meters*scale,h-23);ctx.stroke();ctx.fillStyle='#514e48';ctx.fillText(meters+' м',20,h-32);
        ctx.textAlign='right';ctx.fillStyle='#514e48';ctx.fillText(schematic?'Путь условный · нет геометрии':frame.localization===false?'GPS: локализация не сошлась':path.motion==='sensors'?'Продвижение по датчикам · привязка GPS':'Продвижение по GPS',w-18,h-20);ctx.textAlign='left';
    }
    function drawTimeline(){
        const{ctx,w,h}=context('reconstructionTimeline');if(!data)return;
        const left=65,width=w-left-15,top=24,bottom=h-78,span=Math.max(1,data.episode.end-data.episode.start);
        const x=t=>left+(t-data.episode.start)/span*width;
        const max=data.frames.reduce((max,f)=>Math.max(max,f.speed??0,f.goal_speed??0,f.limit??0),60);const ceiling=Math.ceil(max/20)*20,y=v=>bottom-v/ceiling*(bottom-top);
        for(const g of data.gaps){ctx.fillStyle='#eae7dc';ctx.fillRect(x(g.start),top,Math.max(2,x(g.end)-x(g.start)),bottom-top);}
        for(const o of data.over){ctx.fillStyle='#eae7dc';ctx.fillRect(x(o.start),top,Math.max(2,x(o.end)-x(o.start)),bottom-top);}
        ctx.font='10px Helvetica, Arial, sans-serif';for(let i=0;i<=3;i++){const v=ceiling*i/3;ctx.strokeStyle='#eae7dc';ctx.beginPath();ctx.moveTo(left,y(v));ctx.lineTo(w-15,y(v));ctx.stroke();ctx.fillStyle='#8e8d8a';ctx.textAlign='right';ctx.fillText(number(v,0),left-10,y(v)+3);}ctx.textAlign='left';
        for(const[key,color,dashed]of[['speed',palette.ink,false],['goal_speed',palette.moving,true],['limit','#8e8d8a',true]]){ctx.strokeStyle=color;ctx.lineWidth=key==='speed'?2:1.5;ctx.setLineDash(dashed?[4,3]:[]);ctx.beginPath();let prev=null;for(const f of data.frames){const v=f[key];if(v==null){prev=null;continue;}if(!prev||f.t-prev.t>10000)ctx.moveTo(x(f.t),y(v));else if(key==='limit'){ctx.lineTo(x(f.t),y(prev[key]));ctx.lineTo(x(f.t),y(v));}else ctx.lineTo(x(f.t),y(v));prev=f;}ctx.stroke();ctx.setLineDash([]);}
        [['Brake','Торможение',palette.system],['Warn','Предупр.',palette.driver],['OverSpeed','Превыш.',palette.moving]].forEach(([event,label,color],i)=>{const yy=bottom+13+i*15;ctx.fillStyle='#8e8d8a';ctx.fillText(label,1,yy+3);ctx.fillStyle=color;for(const f of data.frames)if(f.event===event)ctx.fillRect(x(f.t),yy-3,2,6);});
        for(const m of data.moments){ctx.fillStyle=palette.system;ctx.beginPath();ctx.arc(x(m.t),top-9,3,0,Math.PI*2);ctx.fill();}
        ctx.fillStyle='#8e8d8a';for(let i=0;i<=4;i++){ctx.textAlign=i===0?'left':i===4?'right':'center';ctx.fillText(clock(data.episode.start+span*i/4).slice(0,8),left+width*i/4,h-7);}ctx.textAlign='left';
        ctx.strokeStyle=palette.ink;ctx.lineWidth=1.5;ctx.beginPath();ctx.moveTo(x(cursor),top-16);ctx.lineTo(x(cursor),h-21);ctx.stroke();
    }
    function badge(text,kind='off'){return `<span class="recon-chip ${kind}">${escape(text)}</span>`;}
    function flag(v,label){return badge(v==null?'нет данных':v?'вкл':'выкл',v?'critical':'off');}
    function panel(frame){
        if(!frame){el('reconstructionTelemetry').innerHTML='<p class="muted">Нет записи на выбранный момент.</p>';return;}
        const cell=(label,value)=>`<div class="cell"><small>${escape(label)}</small><b>${value}</b></div>`;
        const cells=(items,n=2)=>`<div class="cells c${n}">${items.join('')}</div>`;
        const section=label=>`<div class="section-label">${escape(label)}</div>`;
        const lamp=(label,kind,title='')=>`<div class="cell lampcell ${kind==='darkred'?'is-error':''}" title="${escape(title)}"><i class="lamp ${kind}"></i><small>${escape(label)}</small>${kind==='darkred'?'<em class="err-badge">ошибка</em>':''}</div>`;
        const flagKind=v=>v==null?'grey':v?'green':'red';
        const controller={driver:'Водитель',cpilot:'Система',auto:'Система',system:'Система'}[frame.controller]||frame.controller||'нет данных';
        const modes={Moving:'Движение',Warn_Moving:'С предупреждением',Yield:'Уступает управление',Yield_await:'Ожидание',Start_Moving:'Трогание',Pilot_Ready:'Готовность'};
        let html=cells([cell('Широта',number(frame.lat,6)),cell('Долгота',number(frame.lon,6)),cell('Управление',escape(controller)),cell('Режим',escape(modes[frame.mode]||frame.mode||'нет данных'))]);
        html+=section('Скорость · км/ч')+cells([cell('По датчикам',number(frame.speed)),cell('Требуемая',number(frame.goal_speed)),cell('Ограничение¹',number(frame.limit))],3);
        if(data.over.some(o=>o.start<=cursor&&cursor<=o.end))html+=cells([cell('Превышение',badge('+'+number(frame.speed-frame.limit)+' км/ч','critical'))],1);
        html+=section('Подсистемы')+cells([['Опасный объект','danger'],['Светофор','trafficlight'],['Ограничитель','speedlimit']].map(([label,key])=>{const v=frame.reactions[key];return lamp(label,v==null?'grey':v>0?'green':'yellow',v===2?'торможение':v===1?'предупреждение':v===0?'нет реакции':'нет данных');}),3);
        const action=value=>badge({brake:'торможение',traction:'тяга',neutral:'нейтраль',inactive:'без управления'}[value]||'нет данных',value==='brake'?'critical':value==='traction'?'ok':'off');
        html+=section('Тормозные сигналы')+cells([cell('Система',action(frame.system_action)),cell('Рукоятка водителя',action(frame.driver_action))]);
        html+=cells(Object.entries({is_mechanical_brake_fb:'Механический',is_rail_brake_fb:'Рельсовый',is_emergency_brake_fb:'Экстренный',is_crash_brake_fb:'Аварийный'}).map(([key,label])=>lamp(label,flagKind(frame.feedback[key]))).concat(lamp('Юз колёс',flagKind(frame.skid))),3);
        html+=section('Водитель и сигналы')+cells([cell('Предупреждение',badge(frame.warn_level==null?'нет данных':frame.warn_level>0?'уровень '+number(frame.warn_level,0):'нет',frame.warn_level>0?'warning':'off')),cell('Реверсор',escape({forward:'вперёд',backward:'назад',neutrally:'нейтраль'}[frame.reverser]||frame.reverser||'нет данных'))]);
        html+=cells([lamp('Педаль безопасности',flagKind(frame.pedal)),lamp('Звонок',flagKind(frame.horn))]);
        html+=cells([cell('Маршрут',escape(frame.route||'нет данных'))],1);
        html+='<div class="lamp-legend"><span><i class="lamp green"></i>включено</span><span><i class="lamp yellow"></i>штатно</span><span><i class="lamp red"></i>выключено</span><span><i class="lamp grey"></i>нет данных</span></div>';
        html+=`<details class="recon-source-details"><summary>Исходная запись и ограничения</summary><p>${escape(frame.ref.file)} · запись ${frame.ref.record}</p><p>GPS-скорость: ${number(frame.gps_speed)} км/ч</p><p>¹ Ограничение восстановлено по ровному участку требуемой скорости без объектов.</p></details>`;
        el('reconstructionTelemetry').innerHTML=html;
    }
    function render(dt=0){
        if(!data)return;const i=index(),frame=current();
        el('reconstructionSlider').value=cursor;el('reconstructionTime').textContent=clock(cursor)+' МСК · '+number((cursor-data.episode.start)/1000)+' / '+number((data.episode.end-data.episode.start)/1000)+' с';
        el('reconstructionSceneTime').textContent=clock(cursor).slice(0,10);el('reconstructionSceneSpeed').textContent=number(frame?.speed);
        el('reconstructionMotionLabel').textContent=(playing?'Воспроизведение':tween?'Переход':'Пауза')+' · '+number(Number(el('reconstructionRate').value),2)+'×'+(frame&&cursor-frame.t>10000?' · разрыв данных':'');
        el('reconstructionFrameLabel').textContent=frame?'Кадр '+(i+1)+' / '+data.frames.length:'Нет записи';el('reconstructionSource').disabled=!frame;
        if(i!==lastFrame){panel(frame);lastFrame=i;}
        const active=data.moments.reduce((found,m,index)=>m.t<=cursor?index:found,-1);
        el('reconstructionEvents').querySelectorAll('button').forEach((button,i)=>{button.classList.toggle('active',i===active);button.classList.toggle('past',i<=active);});
        drawMap(dt);drawTimeline();
    }
    function zoom(factor){scale=Math.max(1.2,Math.min(8,scale*factor));el('reconstructionZoomLabel').textContent=number(scale)+' пикс/м';if(data)drawMap();}
    function snapshot(){
        if(!data)return;const map=el('reconstructionCanvas'),timeline=el('reconstructionTimeline'),w=map.clientWidth,side=340,height=Math.max(850,map.clientHeight+timeline.clientHeight+100);
        const canvas=document.createElement('canvas');canvas.width=w+side+48;canvas.height=height;const ctx=canvas.getContext('2d');ctx.fillStyle='#eae7dc';ctx.fillRect(0,0,canvas.width,height);ctx.font='bold 20px Helvetica, Arial';ctx.fillStyle=palette.ink;ctx.fillText('2D-реконструкция · '+clock(cursor)+' МСК',20,34);ctx.drawImage(map,20,58,w,map.clientHeight);ctx.drawImage(timeline,20,map.clientHeight+80,w,timeline.clientHeight);
        ctx.font='12px Helvetica, Arial';let y=62;const texts=[el('reconstructionInfo').textContent,'© OpenStreetMap contributors · '+(mapLayer?.message||'Без карты'),...[...el('reconstructionTelemetry').querySelectorAll('.section-label,.cell')].map(e=>e.matches('.section-label')?e.textContent:[...e.children].map(c=>c.textContent.trim()).filter(Boolean).join(' · ')),...data.moments.map(m=>clock(m.t)+' · '+m.label)];
        for(const text of texts){let line='';for(const word of text.split(/\s+/)){if(ctx.measureText(line+' '+word).width>side-20){ctx.fillText(line,w+38,y);y+=17;line=word;}else line+=(line?' ':'')+word;}ctx.fillText(line,w+38,y);y+=24;if(y>height-60)break;}ctx.fillStyle='#514e48';ctx.fillText('Положение объектов и геометрия рельсов условные.',20,height-22);
        canvas.toBlob(blob=>{if(!blob)return;const url=URL.createObjectURL(blob),link=document.createElement('a');link.href=url;link.download='recon-'+clock(cursor).replaceAll(':','-')+'.png';link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);},'image/png');
    }
    async function open(url,start,onSource,settings={}){
        stop();mapLayer?.dispose();mapLayer=null;const version=++request;data=null;options=settings;sourceCallback=onSource;lastFrame=-2;head=null;
        el('reconstructionInfo').textContent='Подготавливаем реконструкцию…';el('reconstructionEvents').replaceChildren();el('reconstructionTelemetry').replaceChildren();el('reconstructionNotes').textContent='';
        el('reconstructionModal').querySelectorAll('button:not(#closeReconstruction),input,select').forEach(button=>button.disabled=true);
        if(!el('reconstructionModal').open)el('reconstructionModal').showModal();drawMap();
        try{
            const response=await fetch(url),result=await response.json();if(!response.ok)throw Error(result.error||'Не удалось загрузить реконструкцию');if(version!==request)return;
            data=result;mapLayer=new ReconstructionMap.Layer(data.map_origin,()=>{if(version===request){updateMapStatus();drawMap();}});data.moments=data.moments||data.events;cursor=Math.max(data.episode.start,Math.min(start,data.episode.end));
            el('reconstructionInfo').textContent=clock(data.episode.start).slice(0,8)+' — '+clock(data.episode.end).slice(0,8)+' МСК · '+data.coverage.records+' записей · GPS: '+data.coverage.gps_records;
            el('reconstructionEvents').innerHTML=data.moments.map((m,i)=>`<button data-time="${m.t}"><span class="recon-moment-number">${i+1}</span><span><b>${clock(m.t).slice(0,8)}</b><span>${escape(m.label)}</span></span></button>`).join('')||'<p class="muted">В этом интервале нет моментов хроники.</p>';
            el('reconstructionNotes').textContent=data.notes.join(' ');el('reconstructionSlider').min=data.episode.start;el('reconstructionSlider').max=data.episode.end;
            el('reconstructionModal').querySelectorAll('button:not(#closeReconstruction),input,select').forEach(button=>button.disabled=!data.frames.length);
            el('reconstructionPlay').disabled=!data.frames.length||data.episode.start===data.episode.end;
            for(const id of ['reconstructionFirstEvent','reconstructionPreviousMoment','reconstructionNextMoment'])el(id).disabled=!data.moments.length;
            el('reconstructionPreviousEpisode').disabled=!options.hasPrevious;el('reconstructionNextEpisode').disabled=!options.hasNext;zoom(1);render();
        }catch(error){if(version===request)el('reconstructionInfo').textContent=error.message;throw error;}
    }
    function episode(delta){if((delta<0&&!options.hasPrevious)||(delta>0&&!options.hasNext))return;stop();Promise.resolve(options.onEpisode?.(delta)).catch(error=>el('reconstructionInfo').textContent=error.message);}
    el('closeReconstruction').addEventListener('click',()=>el('reconstructionModal').close());
    el('reconstructionModal').addEventListener('cancel',stop);el('reconstructionModal').addEventListener('close',()=>{stop();mapLayer?.dispose();request++;});
    el('reconstructionMapEnabled').addEventListener('change',()=>{updateMapStatus();if(data)drawMap();});
    el('reconstructionMapRetry').addEventListener('click',()=>{mapLayer?.retry();if(data)drawMap();});
    el('reconstructionPlay').addEventListener('click',toggle);el('reconstructionSlider').addEventListener('input',e=>seek(e.target.value));
    el('reconstructionRewind').addEventListener('click',()=>seek(data.episode.start));el('reconstructionFirstEvent').addEventListener('click',()=>{if(data.moments.length)seek(data.moments[0].t,true);});
    el('reconstructionPreviousFrame').addEventListener('click',()=>step(-1));el('reconstructionNextFrame').addEventListener('click',()=>step(1));
    el('reconstructionPreviousMoment').addEventListener('click',()=>moment(-1));el('reconstructionNextMoment').addEventListener('click',()=>moment(1));
    el('reconstructionPreviousEpisode').addEventListener('click',()=>episode(-1));el('reconstructionNextEpisode').addEventListener('click',()=>episode(1));
    el('reconstructionZoomOut').addEventListener('click',()=>zoom(1/1.25));el('reconstructionZoomIn').addEventListener('click',()=>zoom(1.25));el('reconstructionSnapshot').addEventListener('click',snapshot);
    el('reconstructionRate').addEventListener('change',()=>{if(data)render();});
    el('reconstructionEvents').addEventListener('click',event=>{const button=event.target.closest('button[data-time]');if(button)seek(button.dataset.time,true);});
    el('reconstructionTimeline').addEventListener('pointerdown',event=>{if(!data)return;event.currentTarget.setPointerCapture(event.pointerId);const rect=event.currentTarget.getBoundingClientRect();seek(data.episode.start+Math.max(0,Math.min(1,(event.clientX-rect.left-65)/(rect.width-80)))*(data.episode.end-data.episode.start));});
    el('reconstructionTimeline').addEventListener('pointermove',event=>{if(event.buttons===1&&event.currentTarget.hasPointerCapture(event.pointerId)){const rect=event.currentTarget.getBoundingClientRect();seek(data.episode.start+Math.max(0,Math.min(1,(event.clientX-rect.left-65)/(rect.width-80)))*(data.episode.end-data.episode.start));}});
    el('reconstructionSource').addEventListener('click',()=>{const frame=current();if(frame){stop();el('reconstructionModal').close();Promise.resolve(sourceCallback(frame)).catch(error=>{el('notice').textContent=error.message;el('notice').className='notice error';});}});
    el('reconstructionModal').addEventListener('keydown',event=>{
        if(!data||['INPUT','SELECT','TEXTAREA'].includes(event.target.tagName)||event.key==='Escape')return;
        const key=event.key.toLowerCase();let handled=true;
        if(key===' '){toggle();}else if(key==='arrowright'||key==='arrowleft'){if(event.shiftKey)seek(cursor+(key==='arrowright'?5000:-5000),true);else step(key==='arrowright'?1:-1);}
        else if(key==='n'||key==='p')moment(key==='n'?1:-1);else if(key==='home'||key==='end')seek(key==='home'?data.episode.start:data.episode.end,true);
        else if(key==='pageup'||key==='pagedown')episode(key==='pageup'?-1:1);else if(key==='+'||key==='=')zoom(1.25);else if(key==='-')zoom(1/1.25);else if(key==='s')snapshot();
        else if(key==='arrowup'||key==='arrowdown'){const select=el('reconstructionRate');select.selectedIndex=Math.max(0,Math.min(select.options.length-1,select.selectedIndex+(key==='arrowup'?1:-1)));render();}else handled=false;
        if(handled)event.preventDefault();
    });
    new ResizeObserver(()=>{if(el('reconstructionModal').open){drawMap();if(data)drawTimeline();}}).observe(el('reconstructionCanvas'));
    return{open};
})();
