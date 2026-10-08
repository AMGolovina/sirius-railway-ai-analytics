'use strict';

// Browser counterpart of src/reconstruction.py; adapted from the supplied
// PyQt replayer. Playback uses elapsed journal time, never row index / 8.
window.Reconstruction = (() => {
    const el = id => document.getElementById(id);
    const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
    const clock = t => new Date(t+10800000).toISOString().slice(11,23);
    const numeric = (n, digits=1) => n == null ? 'нет данных' : Number(n).toLocaleString('ru-RU',{maximumFractionDigits:digits});
    const flag = v => v == null ? 'нет данных' : v ? 'вкл' : 'выкл';
    let data=null, cursor=0, playing=false, animation=null, lastTick=0, request=0, sourceCallback=null;
    function currentIndex(){
        let lo=0,hi=data.frames.length;
        while(lo<hi){const mid=(lo+hi)>>>1;if(data.frames[mid].t<=cursor)lo=mid+1;else hi=mid;}
        return lo-1;
    }
    function current(){const index=data ? currentIndex():-1;return index>=0 ? data.frames[index]:null;}
    function stop(){playing=false;if(animation)cancelAnimationFrame(animation);animation=null;el('reconstructionPlay').textContent='▶ Старт';}
    function seek(t){stop();cursor=Math.max(data.episode.start,Math.min(Number(t),data.episode.end));render();}
    function tick(now){
        if(!playing)return;
        cursor=Math.min(data.episode.end,cursor+(now-lastTick)*Number(el('reconstructionRate').value));lastTick=now;render();
        if(cursor>=data.episode.end)stop();else animation=requestAnimationFrame(tick);
    }
    function toggle(){
        if(playing){stop();return;}if(!data?.frames.length)return;
        if(cursor>=data.episode.end)cursor=data.episode.start;
        playing=true;el('reconstructionPlay').textContent='Ⅱ Пауза';lastTick=performance.now();animation=requestAnimationFrame(tick);
    }
    function draw(){
        const canvas=el('reconstructionCanvas'),rect=canvas.getBoundingClientRect(),w=Math.max(100,rect.width),h=Math.max(250,rect.height),ratio=window.devicePixelRatio||1;
        canvas.width=Math.round(w*ratio);canvas.height=Math.round(h*ratio);
        const ctx=canvas.getContext('2d');ctx.setTransform(ratio,0,0,ratio,0,0);ctx.font='12px Helvetica, Arial, sans-serif';
        const gradient=ctx.createLinearGradient(0,0,0,h);gradient.addColorStop(0,'#ffffff');gradient.addColorStop(1,'#f1f5f9');ctx.fillStyle=gradient;ctx.fillRect(0,0,w,h);
        ctx.strokeStyle='#e2e8f0';ctx.lineWidth=1;ctx.setLineDash([2,5]);ctx.beginPath();for(let x=0;x<w;x+=50){ctx.moveTo(x,0);ctx.lineTo(x,h);}for(let y=0;y<h;y+=50){ctx.moveTo(0,y);ctx.lineTo(w,y);}ctx.stroke();ctx.setLineDash([]);
        if(!data)return;
        const bounds=data.bounds,padding=55,top=75,bottom=40;
        let point=()=>[w/2,h/2],scale=1;
        if(bounds){
            const dx=bounds.max_x-bounds.min_x,dy=bounds.max_y-bounds.min_y;
            scale=Math.min((w-padding*2)/Math.max(20,dx),(h-top-bottom)/Math.max(20,dy));
            const cx=(bounds.min_x+bounds.max_x)/2,cy=(bounds.min_y+bounds.max_y)/2;
            point=p=>[w/2+(p[0]-cx)*scale,top+(h-top-bottom)/2-(p[1]-cy)*scale];
            let previous=null;
            for(const frame of data.frames){
                if(!frame.position){previous=null;continue;}
                if(previous && frame.t-previous.t<=10000){
                    ctx.strokeStyle=frame.localization===false||previous.localization===false?'#d2a050':'#94a3b8';ctx.lineWidth=3;ctx.setLineDash(frame.localization===false?[5,4]:[]);
                    ctx.beginPath();ctx.moveTo(...point(previous.position));ctx.lineTo(...point(frame.position));ctx.stroke();
                }previous=frame;
            }
            ctx.setLineDash([]);const meters=Math.max(1,Math.round(70/scale));ctx.strokeStyle='#64748b';ctx.lineWidth=2;ctx.beginPath();ctx.moveTo(18,h-23);ctx.lineTo(18+meters*scale,h-23);ctx.stroke();ctx.fillStyle='#64748b';ctx.fillText(meters+' м',18,h-30);
        }
        const index=currentIndex(),frame=current(),next=data.frames[index+1];
        if(!frame){ctx.fillStyle='#64748b';ctx.fillText(data.frames.length?'До выбранного момента нет записи':'В этом эпизоде нет записей',20,h/2);return;}
        let position=frame.position,angle=0,interpolated=false;
        if(position && next?.position && next.t>frame.t && next.t-frame.t<=10000 && frame.localization!==false && next.localization!==false){
            const fraction=Math.max(0,Math.min(1,(cursor-frame.t)/(next.t-frame.t)));
            position=position.map((v,i)=>v+(next.position[i]-v)*fraction);interpolated=fraction>0;
            angle=Math.atan2(-(next.position[1]-frame.position[1]),next.position[0]-frame.position[0]);
        }
        const [x,y]=position?point(position):[w/2,h/2];
        ctx.fillStyle='#64748b';ctx.fillText(!position?'Нет GPS: положение вагона условное':frame.localization===false?'GPS: локализация не сошлась':interpolated?'Плавное положение между GPS-записями':'Положение по GPS-записи',16,22);
        const lightColors={red:'#ef4444',yellow:'#eab308',green:'#22c55e',unknown:'#94a3b8'};
        ctx.fillStyle=lightColors[frame.light_color];ctx.beginPath();ctx.arc(w-24,20,7,0,Math.PI*2);ctx.fill();
        ctx.textAlign='right';ctx.fillStyle='#475569';ctx.fillText(frame.light_color==='unknown'?'Цвет светофора неизвестен':{red:'Красный',yellow:'Жёлтый',green:'Зелёный'}[frame.light_color],w-38,44);
        if(frame.object){ctx.fillStyle='#f97316';ctx.fillText('Объект: '+frame.object+' · без координат',w-16,64);}ctx.textAlign='left';
        ctx.save();ctx.translate(x,y);ctx.rotate(angle);if(cursor-frame.t>10000)ctx.globalAlpha=.45;
        if(frame.warning){ctx.fillStyle='#eab30840';ctx.beginPath();ctx.arc(0,0,40,0,Math.PI*2);ctx.fill();}
        ctx.fillStyle='#00000020';ctx.fillRect(-28,-10,58,27);ctx.fillStyle='#0284c7';ctx.strokeStyle='#ffffff';ctx.lineWidth=2;ctx.beginPath();ctx.roundRect(-28,-14,56,28,6);ctx.fill();ctx.stroke();
        ctx.fillStyle='#e0f2fe';ctx.fillRect(14,-10,8,20);ctx.fillRect(-15,-9,12,6);ctx.fillRect(-15,3,12,6);
        if(frame.left_turn){ctx.fillStyle='#f97316';ctx.fillRect(24,-17,5,5);}if(frame.right_turn){ctx.fillStyle='#f97316';ctx.fillRect(24,12,5,5);}
        if(frame.braking){ctx.fillStyle='#ef4444';ctx.fillRect(-31,-10,4,7);ctx.fillRect(-31,3,4,7);}
        ctx.restore();ctx.fillStyle='#334155';ctx.fillText('Трамвай',Math.max(5,x-28),Math.max(80,y-23));
    }
    function render(){
        if(!data)return;
        el('reconstructionSlider').value=cursor;el('reconstructionTime').textContent=clock(cursor)+' МСК · '+numeric((cursor-data.episode.start)/1000)+' с / '+numeric((data.episode.end-data.episode.start)/1000)+' с';
        const frame=current();el('reconstructionSource').disabled=!frame;
        if(frame){
            const controller={driver:'Водитель',cpilot:'Система',auto:'Система',system:'Система'}[frame.controller]||frame.controller||'нет данных';
            const entries=[['Запись',clock(frame.t)+' · '+frame.ref.file+' #'+frame.ref.record],['Возраст записи',numeric((cursor-frame.t)/1000)+' с'+(cursor-frame.t>10000?' · разрыв данных':'')],['Скорость датчиков',numeric(frame.speed)+' км/ч'],['GPS-скорость',numeric(frame.gps_speed)+' км/ч'],['Широта',numeric(frame.lat,6)],['Долгота',numeric(frame.lon,6)],['Маршрут',frame.route||'нет данных'],['Управление',controller],['Предупреждение',flag(frame.warning)+(frame.warn_level==null?'':' · уровень '+numeric(frame.warn_level,0))],['Тормозная обратная связь',flag(frame.braking)+(frame.brakes.length?' · '+frame.brakes.join(', '):'')],['Торможение по командам',[frame.system_brake?'система':'',frame.driver_brake?'водитель':''].filter(Boolean).join(', ')||'не подтверждено'],['Поворотники','левый: '+flag(frame.left_turn)+' · правый: '+flag(frame.right_turn)],['Подсистема светофора',frame.light_status||'нет данных']];
            el('reconstructionTelemetry').innerHTML=entries.map(([label,value])=>`<div><small>${escape(label)}</small><span>${escape(value)}</span></div>`).join('');
        }else el('reconstructionTelemetry').textContent='Нет записи на выбранный момент';
        draw();
    }
    async function open(url,start,onSource){
        stop();const version=++request;data=null;sourceCallback=onSource;
        el('reconstructionInfo').textContent='Загружаем эпизод…';el('reconstructionEvents').replaceChildren();el('reconstructionTelemetry').replaceChildren();el('reconstructionNotes').replaceChildren();
        for(const id of ['reconstructionPlay','reconstructionRewind','reconstructionFirstEvent','reconstructionSource','reconstructionSlider'])el(id).disabled=true;
        if(!el('reconstructionModal').open)el('reconstructionModal').showModal();draw();
        try{
            const response=await fetch(url);const result=await response.json();if(!response.ok)throw Error(result.error||'Не удалось загрузить реконструкцию');if(version!==request)return;
            data=result;cursor=Math.max(data.episode.start,Math.min(start,data.episode.end));
            el('reconstructionInfo').textContent=clock(data.episode.start)+'–'+clock(data.episode.end)+' МСК · '+data.coverage.records+' записей · GPS: '+data.coverage.gps_records;
            el('reconstructionEvents').innerHTML=data.events.map(event=>`<button data-time="${event.t}">${clock(event.t)}<span>${escape(event.label)}</span></button>`).join('')||'<p class="muted">Ключевые события не записаны.</p>';
            el('reconstructionNotes').textContent=data.notes.join(' ');
            el('reconstructionSlider').min=data.episode.start;el('reconstructionSlider').max=data.episode.end;
            for(const id of ['reconstructionPlay','reconstructionRewind','reconstructionSlider'])el(id).disabled=!data.frames.length;
            el('reconstructionPlay').disabled=!data.frames.length||data.episode.start===data.episode.end;
            el('reconstructionFirstEvent').disabled=!data.events.length;render();
        }catch(error){if(version===request)el('reconstructionInfo').textContent=error.message;throw error;}
    }
    el('closeReconstruction').addEventListener('click',()=>el('reconstructionModal').close());
    el('reconstructionModal').addEventListener('cancel',stop);
    el('reconstructionModal').addEventListener('close',()=>{stop();request++;});
    el('reconstructionPlay').addEventListener('click',toggle);
    el('reconstructionSlider').addEventListener('input',event=>seek(event.target.value));
    el('reconstructionRewind').addEventListener('click',()=>seek(data.episode.start));
    el('reconstructionFirstEvent').addEventListener('click',()=>{if(data.events.length)seek(data.events[0].t);});
    el('reconstructionEvents').addEventListener('click',event=>{const button=event.target.closest('button[data-time]');if(button)seek(button.dataset.time);});
    el('reconstructionSource').addEventListener('click',()=>{const frame=current();if(frame){stop();el('reconstructionModal').close();Promise.resolve(sourceCallback(frame)).catch(error=>{el('notice').textContent=error.message;el('notice').className='notice error';});}});
    new ResizeObserver(()=>{if(el('reconstructionModal').open)draw();}).observe(el('reconstructionCanvas'));
    return {open};
})();
