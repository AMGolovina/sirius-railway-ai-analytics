'use strict';

// OpenLayers vector renderer for geographic objects from OpenStreetMap; all coordinates share the replay's
// metric origin. The scene remains usable while the optional map is loading.
window.ReconstructionMap = (() => {
    const endpoint = 'https://overpass-api.de/api/interpreter';
    const cache = new Map();
    const colors = {ground:'#f2f0e9', building:'#d8c3a5', edge:'#8e8d8a', road:'#fff', water:'#8e8d8a', park:'#d8c3a5', rail:'#8e8d8a', label:'#514e48'};
    function projection(origin) {
        const longitude = 111320 * Math.cos(origin.lat * Math.PI / 180);
        return {
            project: p => [(p.lon-origin.lon)*longitude, (p.lat-origin.lat)*111320],
            geographic: p => ({lat:origin.lat+p[1]/111320, lon:origin.lon+p[0]/longitude})
        };
    }
    function type(tags) {
        if(tags.building) return 'building';
        if(tags.natural==='water' || tags.water || tags.waterway==='riverbank') return 'water';
        if(tags.highway) return 'road';
        if(tags.waterway) return 'stream';
        if(tags.railway) return 'rail';
        if(tags.natural==='tree') return 'tree';
        if(['wood','scrub','grassland'].includes(tags.natural) || ['forest','grass','meadow','recreation_ground','village_green'].includes(tags.landuse) || ['park','garden','pitch'].includes(tags.leisure)) return 'park';
        return null;
    }
    function rings(members) {
        const remaining=members.filter(m=>m.type==='way' && m.geometry?.length>1).map(m=>m.geometry.slice());
        const result=[], same=(a,b)=>a.lat===b.lat && a.lon===b.lon;
        while(remaining.length){
            const ring=remaining.pop();let joined=true;
            while(!same(ring[0],ring[ring.length-1]) && joined){
                joined=false;
                for(let i=0;i<remaining.length;i++){
                    const part=remaining[i],end=ring[ring.length-1];
                    if(same(end,part[0])){ring.push(...part.slice(1));}
                    else if(same(end,part[part.length-1])){ring.push(...part.slice(0,-1).reverse());}
                    else continue;
                    remaining.splice(i,1);joined=true;break;
                }
            }
            if(same(ring[0],ring[ring.length-1]))result.push(ring);
        }
        return result;
    }
    function features(payload, origin) {
        const {project}=projection(origin), result=[];
        for(const element of payload.elements || []){
            const tags=element.tags || {},kind=type(tags);if(!kind)continue;
            let paths=element.type==='relation'?rings(element.members || []):element.geometry?[element.geometry]:element.type==='node'?[ [{lat:element.lat,lon:element.lon}] ]:[];
            paths=paths.filter(p=>p.every(v=>Number.isFinite(v.lat)&&Number.isFinite(v.lon))).map(p=>p.map(project));
            if(!paths.length)continue;
            const area=['building','water','park'].includes(kind);
            if(area && element.type!=='relation')paths=paths.filter(p=>p.length>3 && p[0][0]===p[p.length-1][0] && p[0][1]===p[p.length-1][1]);
            if(!paths.length)continue;
            let minX=Infinity,minY=Infinity,maxX=-Infinity,maxY=-Infinity;
            for(const path of paths)for(const p of path){minX=Math.min(minX,p[0]);minY=Math.min(minY,p[1]);maxX=Math.max(maxX,p[0]);maxY=Math.max(maxY,p[1]);}
            result.push({kind,paths,tags,bounds:[minX,minY,maxX,maxY],center:[(minX+maxX)/2,(minY+maxY)/2]});
        }
        const order={water:0,park:1,road:2,rail:3,stream:4,building:5,tree:6};
        return result.sort((a,b)=>order[a.kind]-order[b.kind]);
    }
    // Nest closed rings into multipolygons. Separate islands stay separate
    // polygons; odd-depth rings are holes in their nearest enclosing island.
    function polygons(paths){
        const inside=(p,ring)=>{let result=false;for(let i=0,j=ring.length-1;i<ring.length;j=i++){const a=ring[i],b=ring[j];if((a[1]>p[1])!==(b[1]>p[1]) && p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0])result=!result;}return result;};
        const parents=paths.map((ring,i)=>paths.map((other,j)=>i!==j && inside(ring[0],other)?j:-1).filter(j=>j>=0));
        const groups=new Map();paths.forEach((ring,i)=>{if(parents[i].length%2===0)groups.set(i,[ring]);});
        paths.forEach((ring,i)=>{if(parents[i].length%2){const parent=parents[i].filter(j=>groups.has(j)).sort((a,b)=>parents[b].length-parents[a].length)[0];if(parent!==undefined)groups.get(parent).push(ring);}});
        return [...groups.values()];
    }
    class Layer {
        constructor(origin,onChange){this.origin=origin;this.onChange=onChange;this.objects=[];this.bounds=null;this.controller=null;this.disposed=false;this.nextAttempt=0;this.status=origin?'loading':'no-gps';this.message=origin?'Загрузка объектов карты…':'Карта недоступна: нет GPS';}
        ensure(center,radius){
            if(!this.origin || this.disposed)return;
            const inside=b=>b && center[0]-radius>=b[0] && center[1]-radius>=b[1] && center[0]+radius<=b[2] && center[1]+radius<=b[3];
            if(inside(this.bounds))return;
            // One query at a time; replaying cannot create a request per frame.
            if(this.controller || Date.now()<this.nextAttempt)return;
            const padding=Math.max(600,radius+350),x=Math.floor(center[0]/400)*400+200,y=Math.floor(center[1]/400)*400+200;
            const bounds=[x-padding,y-padding,x+padding,y+padding];
            const {geographic}=projection(this.origin),sw=geographic(bounds.slice(0,2)),ne=geographic(bounds.slice(2,4));
            const bbox=[sw.lat,sw.lon,ne.lat,ne.lon].map(v=>v.toFixed(6)).join(',');
            const key=bbox;
            if(cache.has(key)){this.objects=features(cache.get(key),this.origin);this.bounds=bounds;this.status='ready';this.message='OpenLayers · объекты карты';this.onChange();return;}
            this.load(key,bbox,bounds);
        }
        async load(key,bbox,bounds){
            const controller=new AbortController();this.controller=controller;this.status='loading';this.message='Загрузка объектов карты…';
            const timeout=setTimeout(()=>controller.abort(),25000);
            // Relations preserve coastlines/water and park multipolygon holes.
            const query=`[out:json][timeout:20];(way[highway](${bbox});way[building](${bbox});way[railway](${bbox});way[waterway](${bbox});nwr[natural~"^(water|wood|scrub|grassland|tree)$"](${bbox});nwr[landuse~"^(forest|grass|meadow|recreation_ground|village_green)$"](${bbox});nwr[leisure~"^(park|garden|pitch)$"](${bbox});relation[building](${bbox}););out geom;`;
            try{
                const response=await fetch(endpoint,{method:'POST',body:new URLSearchParams({data:query}),signal:controller.signal});
                if(!response.ok)throw Error('HTTP '+response.status);
                const payload=await response.json();if(payload.remark || !Array.isArray(payload.elements))throw Error('Incomplete map response');
                if(this.disposed)return;
                cache.set(key,payload);if(cache.size>24)cache.delete(cache.keys().next().value);
                this.objects=features(payload,this.origin);this.bounds=bounds;this.status='ready';this.message=this.objects.length?'OpenLayers · объекты карты':'В этой области нет объектов карты';this.nextAttempt=0;
            }catch(error){if(this.disposed)return;this.status='error';this.message='Карта недоступна · показан путь по GPS';this.nextAttempt=Date.now()+60000;}
            finally{clearTimeout(timeout);this.controller=null;if(!this.disposed)this.onChange();}
        }
        retry(){this.nextAttempt=0;this.bounds=null;}
        dispose(){this.disposed=true;this.controller?.abort();this.vectorSource?.clear();this.vectorSource=null;}
        draw(ctx,toScreen,center,radius,scale,w,h){
            const ol=window.ol;
            if(!ol?.render?.toContext){this.status='error';this.message='OpenLayers не загрузился · показан путь по GPS';return;}
            // Retain metric geometries in an actual OpenLayers vector source.
            // Only clones are transformed to screen space; source GPS stays intact.
            if(this.objectVersion!==this.objects){
                this.vectorSource ||= new ol.source.Vector({wrapX:false});
                this.vectorSource.clear();
                this.vectorSource.addFeatures(this.objects.map(f=>{
                    const geometry=['building','water','park'].includes(f.kind)?new ol.geom.MultiPolygon(polygons(f.paths)):
                        f.kind==='tree'?new ol.geom.MultiPoint(f.paths.map(p=>p[0])):new ol.geom.MultiLineString(f.paths);
                    return new ol.Feature({geometry,object:f});
                }));
                this.objectVersion=this.objects;
            }
            const visible=(this.vectorSource?.getFeatures() || []).filter(feature=>{const b=feature.get('object').bounds;return b[2]>=center[0]-radius && b[0]<=center[0]+radius && b[3]>=center[1]-radius && b[1]<=center[1]+radius;});
            // VectorSource order is unspecified, so enforce background-to-building order.
            const order={water:0,park:1,road:2,rail:3,stream:4,building:5,tree:6};
            visible.sort((a,b)=>order[a.get('object').kind]-order[b.get('object').kind]);
            ctx.save();ctx.setTransform(1,0,0,1,0,0);
            const renderer=ol.render.toContext(ctx,{pixelRatio:ctx.canvas.width/w});
            const fill=color=>new ol.style.Fill({color});
            const stroke=(color,width=1,lineDash)=>new ol.style.Stroke({color,width,lineDash,lineCap:'round',lineJoin:'round'});
            for(const feature of visible){
                const f=feature.get('object'),geometry=feature.getGeometry().clone();
                geometry.applyTransform((input,output,stride)=>{
                    output ||= input;
                    for(let i=0;i<input.length;i+=stride){const p=toScreen([input[i],input[i+1]]);output[i]=p[0];output[i+1]=p[1];for(let j=2;j<stride;j++)output[i+j]=input[i+j];}
                    return output;
                });
                let styles;
                if(['building','water','park'].includes(f.kind)){
                    styles=[new ol.style.Style({fill:fill(f.kind==='water'?'#8e8d8a52':f.kind==='park'?'#d8c3a566':'#d8c3a5b8'),stroke:stroke(f.kind==='building'?'#8e8d8a66':'#d8c3a588')})];
                }else if(f.kind==='road'){
                    const meters={motorway:18,trunk:14,primary:12,secondary:10,tertiary:8,residential:6,service:4,footway:2,path:1.5,cycleway:2}[f.tags.highway] || 5;
                    styles=[new ol.style.Style({stroke:stroke('#d8c3a566',meters*scale+2)}),new ol.style.Style({stroke:stroke(colors.road,meters*scale)})];
                }else if(f.kind==='tree'){
                    styles=[new ol.style.Style({image:new ol.style.Circle({radius:Math.max(2,1.8*scale),fill:fill('#d8c3a566'),stroke:stroke('#8e8d8a55')})})];
                }else{
                    styles=[new ol.style.Style({stroke:stroke(colors[f.kind==='stream'?'water':'rail'],f.kind==='stream'?Math.max(2,2*scale):1.5,f.kind==='rail'?[4,4]:undefined)})];
                }
                for(const style of styles){renderer.setStyle(style);renderer.drawGeometry(geometry);}
            }
            const labels=[];
            for(const feature of visible){
                const f=feature.get('object'),name=f.tags.name || (f.kind==='building'?f.tags['addr:housenumber']:null);if(!name || labels.length>=14)continue;
                const p=toScreen(f.center);ctx.font='11px Helvetica, Arial';const width=ctx.measureText(name).width+12;
                if(p[0]<12 || p[0]+width>w-12 || p[1]<115 || p[1]>h-55 || (Math.abs(p[0]-w/2)<50 && Math.abs(p[1]-h*.68)<55))continue;
                const box=[p[0]-4,p[1]-11,p[0]+width,p[1]+5];if(labels.some(b=>box[0]<b[2]&&box[2]>b[0]&&box[1]<b[3]&&box[3]>b[1]))continue;
                labels.push(box);
                renderer.setStyle(new ol.style.Style({text:new ol.style.Text({text:name,font:'11px Helvetica, Arial',textAlign:'left',offsetY:-3,fill:fill(colors.label),stroke:stroke('#ffffffdd',3)})}));
                renderer.drawGeometry(new ol.geom.Point(p));
            }
            ctx.restore();
        }
    }
    return {Layer,projection,features,polygons};
})();
