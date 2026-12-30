import {useId, useLayoutEffect, useRef} from 'react';
import type {ReactNode} from 'react';

export default function CatalogDrawer({title, onClose, children, presentation = 'side'}: {
  title: string;
  onClose: () => void;
  children: ReactNode;
  presentation?: 'side' | 'detail';
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const titleId = useId();

  useLayoutEffect(() => {
    const panel = dialog.current;
    if (panel && !panel.open) panel.showModal();
  }, []);

  return <dialog className={`dc-drawer dc-drawer-${presentation}`} ref={dialog} aria-labelledby={titleId} onClose={onClose}>
    <header className="dc-drawer-header">
      <h2 id={titleId}>{title}</h2>
      <button type="button" autoFocus onClick={() => dialog.current?.close()}>닫기</button>
    </header>
    <div className="dc-drawer-body">{children}</div>
  </dialog>;
}
