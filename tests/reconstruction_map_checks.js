(function(){
const assert=(v,m)=>{if(!v)throw Error(m);};
const origin={lat:59.926138,lon:30.428257};
const api=window.ReconstructionMap;
const proj=api.projection(origin);
assert(proj.project(origin).every(v=>v===0),'origin is not zero');
const sample={lat:origin.lat+.001,lon:origin.lon+.002};
const p=proj.project(sample),back=proj.geographic(p);
assert(Math.abs(back.lat-sample.lat)<1e-9&&Math.abs(back.lon-sample.lon)<1e-9,'round trip');
const ring=[origin,{lat:origin.lat,lon:origin.lon+.001},sample,origin];
const payload={elements:[
 {type:'way',tags:{building:'yes'},geometry:ring},
 {type:'way',tags:{highway:'residential',name:'Street'},geometry:ring.slice(0,2)},
 {type:'relation',tags:{natural:'water'},members:[{type:'way',geometry:ring.slice(0,3)},{type:'way',geometry:[sample,origin]}]},
 {type:'way',tags:{building:'yes'},geometry:ring.slice(0,3)},
 {type:'node',tags:{natural:'tree'},lat:origin.lat,lon:origin.lon}
]};
const features=api.features(payload,origin);
assert(features.length===4,'features classification or unclosed polygon filter');
assert(features[0].kind==='water','layer order');
assert(features[0].paths[0].length===4,'relation ring join');
let draws=0;
const makeCanvas=()=>{const canvas={width:600,height:500,style:{}};const context=new Proxy({canvas,measureText:t=>({width:t.length*5})},{get:(o,k)=>k in o?o[k]:(...a)=>{draws++;},set:(o,k,v)=>{o[k]=v;return true;}});canvas.getContext=()=>context;return canvas;};
document.createElement=makeCanvas;
const ctx=makeCanvas().getContext('2d');
const layer=new api.Layer(origin,()=>{});layer.objects=features;
layer.draw(ctx,p=>[p[0]+300,300-p[1]],[0,0],500,2,600,500);
assert(draws>0,'map did not draw');
assert(layer.vectorSource instanceof window.ol.source.Vector,'OpenLayers vector source not used');
assert(layer.vectorSource.getFeatures().length===4,'vector source feature conversion');
const outer=[[0,0],[10,0],[10,10],[0,10],[0,0]],hole=[[2,2],[3,2],[3,3],[2,3],[2,2]],island=[[20,20],[21,20],[21,21],[20,21],[20,20]];
const polygons=api.polygons([hole,island,outer]);
assert(polygons.length===2 && polygons.some(p=>p.length===2),'holes and islands');
const absent=new api.Layer(null,()=>{});absent.ensure([0,0],100);
assert(absent.status==='no-gps','missing GPS');
layer.dispose();assert(layer.disposed,'dispose');
return 'Map tests passed: projection, polygons, relation rings, ordering, rendering, missing GPS, disposal';
})();
