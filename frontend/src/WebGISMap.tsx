import {useEffect, useRef, useState} from 'react';
import maplibregl, {type GeoJSONSource, type ImageSource, type Map as LibreMap} from 'maplibre-gl';
import type {Feature, Geometry} from 'geojson';
import {afterAdminStyle, allAdminBoundaries, showAdminBoundaries} from './adminBoundaryMap';

export type Picture = {url:string; bounds:[number,number,number,number]};
type Overlay = {id:string; feature:Feature<Geometry|null>; color:string};
type Props = {
  overlays:Overlay[];
  primary?:Picture;
  secondary?:Picture;
  opacity:number;
  split:number;
  boundaries:boolean;
  focusBounds?: Picture['bounds'];
  onIdentify:(label:string)=>void;
};

const home: [number,number,number,number] = [105.06,-7.08,106.86,-5.76];
const basemap = {
  type:'raster' as const,
  tiles:['https://services.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}'],
  tileSize:256,
  attribution:'Imagery © Esri',
};

function create(container:HTMLDivElement, interactive:boolean) {
  const map = new maplibregl.Map({
    container, interactive, bounds:home, fitBoundsOptions:{padding:20},
    style:{version:8, sources:{base:basemap}, layers:[{id:'base',type:'raster',source:'base'}]},
  });
  if(interactive) {
    map.addControl(new maplibregl.NavigationControl({showCompass:false}), 'top-right');
    map.addControl(new maplibregl.ScaleControl(), 'bottom-left');
  }
  return map;
}

function draw(map:LibreMap, overlays:Overlay[], picture:Picture|undefined, opacity:number, boundaries:boolean) {
  const image = map.getSource('analysis-picture') as ImageSource|undefined;
  if(picture) {
    const [w,s,e,n] = picture.bounds;
    const coordinates:[[number,number],[number,number],[number,number],[number,number]] = [[w,n],[e,n],[e,s],[w,s]];
    if(image) image.updateImage({url:picture.url,coordinates});
    else {
      map.addSource('analysis-picture',{type:'image',url:picture.url,coordinates});
      const before=map.getStyle().layers.find(item=>item.id!=='base')?.id;
      map.addLayer({id:'analysis-picture',type:'raster',source:'analysis-picture',
        paint:{'raster-resampling':'nearest','raster-fade-duration':0}},before);
    }
    map.setPaintProperty('analysis-picture','raster-opacity',opacity);
  } else if(image) {
    map.removeLayer('analysis-picture'); map.removeSource('analysis-picture');
  }
  const data = {type:'FeatureCollection' as const,features:overlays.flatMap(item=>item.feature.geometry?[{
    ...item.feature, geometry:item.feature.geometry,
    properties:{...item.feature.properties,color:item.color,id:item.id},
  }]:[])};
  const source = map.getSource('analysis-polygons') as GeoJSONSource|undefined;
  if(source) source.setData(data);
  else {
    map.addSource('analysis-polygons',{type:'geojson',data});
    map.addLayer({id:'analysis-fill',type:'fill',source:'analysis-polygons',
      paint:{'fill-color':['get','color'],'fill-opacity':0.22}});
    map.addLayer({id:'analysis-line',type:'line',source:'analysis-polygons',
      paint:{'line-color':['get','color'],'line-width':2.2}});
  }
  for(const layer of map.getStyle().layers.filter(item=>item.id.startsWith('onemap-'))) {
    if(layer.id!=='onemap-admin-hit') map.setLayoutProperty(layer.id,'visibility',boundaries?'visible':'none');
  }
}

export default function WebGISMap({overlays,primary,secondary,opacity,split,boundaries,onIdentify,focusBounds}:Props) {
  const left=useRef<HTMLDivElement>(null), right=useRef<HTMLDivElement>(null);
  const instances=useRef<{first:LibreMap;second:LibreMap}|null>(null);
  const current=useRef(onIdentify);
  current.current=onIdentify;
  const [adminReady,setAdminReady]=useState(false);
  const [picked,setPicked]=useState('');
  const labels=useRef<maplibregl.Marker[]>([]);
  const showLabels=useRef(boundaries);
  showLabels.current=boundaries;
  useEffect(()=>{
    if(!left.current||!right.current) return;
    const first=create(left.current,true), second=create(right.current,false);
    instances.current={first,second};
    const readyA=showAdminBoundaries(first,setAdminReady);
    const readyB=showAdminBoundaries(second);
    let removed=false;
    void allAdminBoundaries().then(data=>{
      if(removed)return;
      labels.current=data.geojson.features.filter(item=>item.properties.province_id==='banten'&&item.properties.level==='district')
        .map(item=>{
          const rings=item.geometry.type==='Polygon'?[item.geometry.coordinates]:item.geometry.coordinates;
          let west=180,east=-180,south=90,north=-90;
          for(const polygon of rings)for(const [x,y] of polygon[0]){
            west=Math.min(west,x);east=Math.max(east,x);south=Math.min(south,y);north=Math.max(north,y);
          }
          const label=document.createElement('span');
          label.className='wg-district-label';
          label.textContent=item.properties.name;
          label.hidden=!showLabels.current;
          return new maplibregl.Marker({element:label}).setLngLat([(west+east)/2,(south+north)/2]).addTo(first);
        });
    }).catch(()=>{});
    function sync(){second.jumpTo({center:first.getCenter(),zoom:first.getZoom(),bearing:first.getBearing(),pitch:first.getPitch()});}
    first.on('move',sync);
    first.on('click',event=>{
      const ids=['analysis-fill','onemap-admin-hit'].filter(id=>first.getLayer(id));
      const [item]=ids.length?first.queryRenderedFeatures(event.point,{layers:ids}):[];
      current.current(item?.properties?.title||item?.properties?.name||item?.properties?.a_id||'');
      setPicked(item?.properties?.title||item?.properties?.name||'');
    });
    const viewer=left.current.parentElement;
    const observer=new ResizeObserver(()=>{first.resize(); second.resize(); sync();});
    if(viewer) observer.observe(viewer);
    return ()=>{removed=true;observer.disconnect();readyA();readyB();labels.current.forEach(label=>label.remove());
      labels.current=[];first.remove();second.remove();instances.current=null;};
  },[]);
  useEffect(()=>{
    const first=instances.current?.first;
    if(!first||!focusBounds)return;
    const fit=()=>first.fitBounds(focusBounds,{padding:28,duration:0,maxZoom:14});
    if(first.loaded())fit();else first.once('load',fit);
    return ()=>{first.off('load',fit);};
  },[focusBounds]);
  const comparison=Boolean(secondary);
  useEffect(()=>{
    const maps=instances.current;
    if(!maps) return;
    const undo=afterAdminStyle(maps.first,()=>draw(maps.first,overlays,primary,opacity,boundaries));
    const undoSecond=afterAdminStyle(maps.second,()=>draw(maps.second,overlays,secondary,opacity,boundaries));
    labels.current.forEach(label=>{label.getElement().hidden=!boundaries;});
    return ()=>{undo();undoSecond();};
  },[overlays,primary,secondary,opacity,boundaries,adminReady]);
  return <div className="wg-map" aria-label="반텐 분석 지도">
    <div ref={left} className="wg-map-layer"/>
    <div ref={right} className="wg-map-layer wg-map-swipe" aria-hidden="true"
      style={{visibility:comparison?'visible':'hidden',clipPath:'inset(0 0 0 '+split+'%)'}}/>
    {comparison&&<div className="wg-map-divider" style={{left:split+'%'}}/>}
    <button type="button" className="wg-home" onClick={()=>instances.current?.first.fitBounds(home,{padding:20,duration:350})}>반텐 전체</button>
    {picked&&<div className="wg-map-picked" role="status">{picked}</div>}
  </div>;
}
