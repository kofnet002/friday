'use client';

import { useEffect } from 'react';

// Click-through routing: by default the Electron window ignores mouse
// events so the desktop underneath stays clickable. While the cursor is
// over any [data-interactive] surface (the bar, popovers, modals,
// dropdowns) we flip the window to capture events. A small debounce on
// the "leave" side bridges the visual gap between the bar and the
// popover so brief gap-crossings don't drop interactivity mid-action.
export function useClickThrough(inElectron: boolean) {
  useEffect(() => {
    if (!inElectron) return;
    const api = window.friday?.appWindow;
    if (!api?.setInteractive) return;

    let lastInteractive = false;
    let pointerHeld = false;
    let leaveTimer: number | null = null;

    const apply = (next: boolean) => {
      if (next === lastInteractive) return;
      lastInteractive = next;
      void api.setInteractive(next);
    };

    const evaluate = (clientX: number, clientY: number) => {
      const el = document.elementFromPoint(clientX, clientY) as HTMLElement | null;
      const wantsInteractive = !!el?.closest('[data-interactive="true"]');
      if (leaveTimer !== null) {
        window.clearTimeout(leaveTimer);
        leaveTimer = null;
      }
      if (wantsInteractive) {
        apply(true);
        return;
      }
      if (pointerHeld) return;
      leaveTimer = window.setTimeout(() => {
        leaveTimer = null;
        apply(false);
      }, 120);
    };

    const onMove = (e: MouseEvent) => evaluate(e.clientX, e.clientY);
    const onDown = (e: MouseEvent) => {
      pointerHeld = true;
      evaluate(e.clientX, e.clientY);
    };
    const onUp = (e: MouseEvent) => {
      pointerHeld = false;
      evaluate(e.clientX, e.clientY);
    };

    window.addEventListener('mousemove', onMove);
    window.addEventListener('mousedown', onDown);
    window.addEventListener('mouseup', onUp);
    return () => {
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('mousedown', onDown);
      window.removeEventListener('mouseup', onUp);
      if (leaveTimer !== null) window.clearTimeout(leaveTimer);
      void api.setInteractive(false);
    };
  }, [inElectron]);
}

// Drop zones: while Setup is open, tell the desktop shell where files and
// folders can be dropped. A drag from Finder sends no mouse moves to a
// click-through window, so the hover routing above never flips it; the
// shell polls the cursor against these rects instead.
export function useDropZones(inElectron: boolean, setupOpen: boolean) {
  useEffect(() => {
    const setZones = window.friday?.appWindow?.setDropZones;
    if (!inElectron || !setZones || !setupOpen) return;
    let last = '';
    const report = () => {
      const rects = Array.from(document.querySelectorAll<HTMLElement>('[data-drop-zone="true"]'))
        .map((el) => el.getBoundingClientRect())
        .filter((r) => r.width > 0 && r.height > 0)
        .map((r) => ({
          x: Math.round(r.left),
          y: Math.round(r.top),
          width: Math.round(r.width),
          height: Math.round(r.height),
        }));
      const key = JSON.stringify(rects);
      if (key === last) return;
      last = key;
      void setZones(rects);
    };
    report();
    // The popover animates in, can be resized and grows with its content;
    // re-measuring is cheap and only sends IPC when a rect changed.
    const id = window.setInterval(report, 250);
    return () => {
      window.clearInterval(id);
      void setZones([]);
    };
  }, [inElectron, setupOpen]);
}
