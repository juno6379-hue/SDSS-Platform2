export type OpticalOverlayRow = {
  key: string;
  label: string;
  color: string;
  checked: boolean;
  available: boolean;
  toggle: (checked: boolean) => void;
  title?: string;
};

type OpticalLayerTreeProps<Layer extends string> = {
  title: string;
  group: string;
  layers: Record<Layer, string>;
  selected: Layer;
  select: (layer: Layer) => void;
  available: (layer: Layer) => boolean;
  thumbnail: (layer: Layer) => string | undefined;
  description: (layer: Layer) => string;
  overlays: OpticalOverlayRow[];
};

export default function LclucOpticalLayerTree<Layer extends string>({
  title, group, layers, selected, select, available, thumbnail, description, overlays,
}: OpticalLayerTreeProps<Layer>) {
  return <details className="mw-sentinel-layer-tree" open>
    <summary>{title}</summary>
    <fieldset><legend>영상 조합</legend>
      {(Object.keys(layers) as Layer[]).map(id => {
        const preview = thumbnail(id);
        return <label className="mw-sentinel-layer-row" key={id} title={description(id)}>
          <input type="radio" name={group} value={id} checked={selected === id}
            disabled={!available(id)} onChange={() => select(id)}/>
          {preview ? <img alt="" src={preview}/> : <i className="mw-sentinel-layer-chip"/>}
          <span>{layers[id]}</span>
        </label>;
      })}
    </fieldset>
    <fieldset><legend>지도 중첩</legend>
      {overlays.map(row => <label key={row.key} className="mw-sentinel-layer-row" title={row.title}>
        <i className="mw-sentinel-layer-chip" style={{ backgroundColor: row.color }}/><span>{row.label}</span>
        <input type="checkbox" role="switch" checked={row.checked && row.available} disabled={!row.available}
          onChange={event => row.toggle(event.target.checked)}/>
      </label>)}
    </fieldset>
  </details>;
}
