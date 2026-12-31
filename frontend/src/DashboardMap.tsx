import {useEffect, useRef, useState} from 'react';
import maplibregl from 'maplibre-gl';
import type {FilterSpecification} from 'maplibre-gl';
import type {FeatureCollection, MultiPolygon, Polygon} from 'geojson';
import {adminBoundaryStartLayer, afterAdminStyle, allAdminBoundaries, drawAdminBoundaries} from './adminBoundaryMap';
import {firstGroupProvinces} from './provinces';
import {Icon} from './Icon';

export const regionKo = ['남술라웨시', '고론탈로', '남동술라웨시', '반텐', '서자바', '동자바'];
const provinces = new Set(firstGroupProvinces.map(province => province.id));
const overviewBounds: maplibregl.LngLatBoundsLike = [[102.7, -9.8], [126.2, 2.2]];
const overviewPadding = {top:26, right:44, bottom:30, left:38};
const publicSource = 'dashboard-public-boundary';
const selectedLayer = 'dashboard-selected-province';
const sharedHash = 'de7722bfa88ddff3e12137d271c28717c23b3077a87b7dc36c66d1d8c522c909';
type PublicBoundaries = FeatureCollection<Polygon | MultiPolygon, {province_id: string;representative_interior_point: [number,number]}>;

function selectedFilter(id:string,primary:boolean): FilterSpecification {
  return primary ? ['all',['==',['get','level'],'province'],['==',['get','province_id'],id]]
    : ['==',['get','province_id'],id];
}

async function readPublicBoundaries(signal: AbortSignal) {
  const response = await fetch(`${import.meta.env.BASE_URL}first-group-provinces.geojson`, {signal});
  if (!response.ok) throw new Error('공개 주 경계 조회 실패');
  const bytes = await response.arrayBuffer();
  const digest = [...new Uint8Array(await crypto.subtle.digest('SHA-256', bytes))]
    .map(byte => byte.toString(16).padStart(2,'0')).join('');
  if (digest !== sharedHash) throw new Error('공개 주 경계 해시 불일치');
  const geo: PublicBoundaries = JSON.parse(new TextDecoder().decode(bytes));
  if (geo.type !== 'FeatureCollection' || geo.features.length !== provinces.size
    || new Set(geo.features.map(feature => feature.properties.province_id)).size !== provinces.size
    || geo.features.some(feature => !provinces.has(feature.properties.province_id)
      || !['Polygon','MultiPolygon'].includes(feature.geometry.type))) throw new Error('공개 주 경계 범위 불일치');
  return geo;
}

type MapProps = {selected:string;onSelect:(id:string)=>void;onReset?:()=>void};

export default function DashboardMap({selected,onSelect,onReset}: MapProps) {
  const canvas = useRef<HTMLDivElement>(null);
  const instance = useRef<maplibregl.Map|null>(null);
  const handlers = useRef({onSelect, selected});
  const markers = useRef(new Map<string,HTMLButtonElement>());
  const [boundary, setBoundary] = useState<'loading'|'big'|'public'|'unavailable'>('loading');
  const [districtCount, setDistrictCount] = useState<number>();
  const [imageryError, setImageryError] = useState(false);
  const [webglError, setWebglError] = useState(false);

  useEffect(() => { handlers.current = {onSelect, selected}; }, [onSelect, selected]);

  useEffect(() => {
    if (!canvas.current) return;
    const controller = new AbortController();
    const controls = markers.current;
    let map: maplibregl.Map;
    try {
      map = new maplibregl.Map({container:canvas.current, style:{version:8,
        sources:{imagery:{type:'raster',tiles:['https://services.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}'],
          tileSize:256,attribution:'Tiles © Esri, Maxar, Earthstar Geographics'}},
        layers:[{id:'imagery',source:'imagery',type:'raster',paint:{'raster-opacity':.92,'raster-saturation':-.55}}]},
        center:[117,-3],zoom:3.7,attributionControl:{compact:true}});
    } catch {
      setWebglError(true);
      return;
    }
    instance.current = map;
    map.addControl(new maplibregl.NavigationControl({showCompass:true}),'top-right');
    map.addControl(new maplibregl.ScaleControl({maxWidth:100,unit:'metric'}),'bottom-left');
    const resetView = () => map.fitBounds(overviewBounds,{padding:overviewPadding,duration:0});
    const resize = new ResizeObserver(() => {
      map.resize();
      if (!handlers.current.selected) resetView();
    });
    resize.observe(canvas.current);
    resetView();
    map.on('error',event => {
      if ((event as {sourceId?:string}).sourceId === 'imagery') setImageryError(true);
    });
    let removeWait: (()=>void) | undefined;
    const popup = new maplibregl.Popup({closeButton:false,closeOnClick:false,offset:8});

    function addInteraction(source: string, regionLayer: string, points: Map<string,[number,number]>, primary: boolean) {
      map.addLayer({id:selectedLayer,type:'fill',source,filter:selectedFilter(handlers.current.selected,primary),
        paint:{'fill-color':'#48c4ff','fill-opacity':.28}});
      map.on('click',regionLayer,event => {
        const id = event.features?.[0]?.properties?.province_id;
        if (provinces.has(id)) handlers.current.onSelect(id);
      });
      if (primary) {
        map.on('mousemove',regionLayer,event => {
          const name = event.features?.[0]?.properties?.name;
          if (map.getZoom() >= 6 && typeof name === 'string') {
            popup.setText(name).setLngLat(event.lngLat).addTo(map);
          }
        });
        map.on('mouseleave',regionLayer,()=>popup.remove());
      }
      const offsets: [number,number][] = [[-35,4],[-15,-12],[0,34],[-10,6],[10,-24],[18,29]];
      firstGroupProvinces.forEach((province,index)=>{
        const point=points.get(province.id);
        if (!point) return;
        const label=document.createElement('button');
        label.type='button';label.className='db-map-region-label';label.textContent=province.name;
        const local=document.createElement('small');
        local.textContent=`(${regionKo[index]})`;
        label.appendChild(local);
        label.setAttribute('aria-label',`${province.name} ${primary?'One Map':'공개 참조'} 범위 보기`);
        label.setAttribute('aria-pressed',String(handlers.current.selected===province.id));
        label.addEventListener('click',event=>{event.stopPropagation();handlers.current.onSelect(province.id);});
        controls.set(province.id,label);
        new maplibregl.Marker({element:label,anchor:'bottom',offset:offsets[index]}).setLngLat(point).addTo(map);
      });
    }

    async function load() {
      try {
        const data = await allAdminBoundaries();
        if (data.province_count !== provinces.size || data.province_labels.features.length !== provinces.size
          || new Set(data.province_labels.features.map(feature=>feature.properties.province_id)).size !== provinces.size
          || data.province_labels.features.some(feature=>!provinces.has(feature.properties.province_id))) {
          throw new Error('One Map 주 범위 불일치');
        }
        if (controller.signal.aborted) return;
        removeWait = afterAdminStyle(map,()=>{
          drawAdminBoundaries(map,data,true,false);
          addInteraction('onemap-admin',adminBoundaryStartLayer,new Map(data.province_labels.features
            .map(feature=>[feature.properties.province_id,feature.geometry.coordinates as [number,number]])),true);
          setBoundary('big');setDistrictCount(data.district_count);
        });
      } catch {
        if (controller.signal.aborted) return;
        try {
          const data = await readPublicBoundaries(controller.signal);
          if (controller.signal.aborted) return;
          removeWait = afterAdminStyle(map,()=>{
            map.addSource(publicSource,{type:'geojson',data});
            map.addLayer({id:'dashboard-public-fill',source:publicSource,type:'fill',paint:{'fill-color':'#3dbaff','fill-opacity':.1}});
            map.addLayer({id:'dashboard-public-outline',source:publicSource,type:'line',paint:{'line-color':'#71e5ff','line-width':2}});
            addInteraction(publicSource,'dashboard-public-fill',new Map(data.features
              .map(feature=>[feature.properties.province_id,feature.properties.representative_interior_point])),false);
            setBoundary('public');
          });
        } catch { if (!controller.signal.aborted) setBoundary('unavailable'); }
      }
    }
    void load();
    return ()=>{controller.abort();removeWait?.();resize.disconnect();popup.remove();controls.clear();map.remove();instance.current=null;};
  }, []);

  useEffect(()=>{
    const map=instance.current;
    const region=firstGroupProvinces.find(province=>province.id===selected);
    for (const [id, label] of markers.current) label.setAttribute('aria-pressed',String(id===selected));
    if (!map) return;
    if (map.getLayer(selectedLayer)) map.setFilter(selectedLayer,selectedFilter(selected,boundary==='big'));
    if (region) map.fitBounds(region.provinceBbox as [number,number,number,number],{padding:45,duration:420,maxZoom:9});
  },[selected,boundary]);

  return <div className="db-map" data-boundary-source={boundary}>
    <div ref={canvas} className="db-map-canvas"/>
    <div className="db-map-caption" aria-live="polite">{webglError?'지도 초기화 실패':boundary==='big'
      ?`One Map / BIG · 6개 주 · 군·시 ${districtCount ?? '미확인'}개`
      :boundary==='public'?'geoBoundaries / OpenStreetMap · 2017 공개 주 경계 · One Map 조회 실패'
      :boundary==='unavailable'?'경계 조회 실패':'6개 주 경계 조회 중…'}
      {imageryError&&<span>기저지도 일부 조회 실패</span>}
    </div>
    <button type="button" className="db-map-home" title="첫 그룹 전체 보기" aria-label="첫 그룹 전체 보기" onClick={()=>{
      onReset?.();instance.current?.fitBounds(overviewBounds,{padding:overviewPadding});
    }}><Icon name="expand" size={17}/></button>
  </div>;
}
