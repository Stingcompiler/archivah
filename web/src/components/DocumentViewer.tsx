"use client";

import { Maximize, RotateCw, ZoomIn, ZoomOut } from "lucide-react";
import { type PointerEvent, useEffect, useRef, useState } from "react";

export interface Frame { number: number; box: [number, number, number, number]; look: "" | "warn" | "neutral" }
interface View { x: number; y: number; w: number; h: number }

/** A page with numbered frames over its fields. Two fingers zoom, one moves (DESIGN_SYSTEM 6.3). */
export function DocumentViewer({ src, alt, frames = [], active }:
  { src: string; alt: string; frames?: Frame[]; active?: number }) {
  const [size, setSize] = useState<[number, number]>();
  const [turn, setTurn] = useState(0);
  const [view, setView] = useState<View>();
  const svg = useRef<SVGSVGElement>(null);
  const fingers = useRef(new Map<number, [number, number]>());

  useEffect(() => {
    let here = true;
    const picture = new Image();
    picture.onload = () => { if (here) setSize([picture.naturalWidth, picture.naturalHeight]); };
    picture.src = src;
    return () => { here = false; };
  }, [src]);
  const [w, h] = size ?? [1, 1];
  const whole: View = turn % 180 ? { x: 0, y: 0, w: h, h: w } : { x: 0, y: 0, w, h };
  useEffect(() => setView(undefined), [src, turn]);

  // The active field's place fills the view, with some room around it.
  const target = frames.find((f) => f.number === active);
  useEffect(() => {
    if (!size) return;
    if (!target || turn) return setView(undefined);
    const [left, top, width, height] = target.box;
    const [vw, vh] = [Math.min(w, Math.max(width * w * 1.4, w / 2.5)), Math.min(h, Math.max(height * h * 4, h / 5))];
    setView({ x: (left + width / 2) * w - vw / 2, y: (top + height / 2) * h - vh / 2, w: vw, h: vh });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active, size, src]);

  const now = view ?? whole;
  const perPixel = () => {
    const place = svg.current!.getBoundingClientRect();
    return Math.max(now.w / place.width, now.h / place.height);
  };
  const zoom = (by: number, cx = now.x + now.w / 2, cy = now.y + now.h / 2) => {
    const scale = Math.min(Math.max(now.w * by, whole.w / 12), whole.w * 1.2) / now.w;
    setView({ x: cx - (cx - now.x) * scale, y: cy - (cy - now.y) * scale, w: now.w * scale, h: now.h * scale });
  };
  const move = (e: PointerEvent) => {
    const before = fingers.current.get(e.pointerId);
    if (!before) return;
    const here: [number, number] = [e.clientX, e.clientY];
    const other = [...fingers.current].find(([id]) => id !== e.pointerId)?.[1];
    fingers.current.set(e.pointerId, here);
    const unit = perPixel();
    if (!other) return setView({ ...now, x: now.x - (here[0] - before[0]) * unit, y: now.y - (here[1] - before[1]) * unit });
    const apart = (a: [number, number]) => Math.max(1, Math.hypot(a[0] - other[0], a[1] - other[1]));
    const place = svg.current!.getBoundingClientRect();
    zoom(apart(before) / apart(here), now.x + now.w / 2 + ((here[0] + other[0]) / 2 - place.x - place.width / 2) * unit,
         now.y + now.h / 2 + ((here[1] + other[1]) / 2 - place.y - place.height / 2) * unit);
  };
  const lift = (e: PointerEvent) => void fingers.current.delete(e.pointerId);

  const spin = { 0: undefined, 90: `translate(${h} 0) rotate(90)`, 180: `translate(${w} ${h}) rotate(180)`, 270: `translate(0 ${w}) rotate(270)` }[turn];
  const mark = now.w / 28;
  return (
    <div className="relative h-full min-h-0 overflow-hidden rounded-md bg-neutral-bg">
      <svg ref={svg} role="img" aria-label={alt} viewBox={`${now.x} ${now.y} ${now.w} ${now.h}`}
        className="h-full w-full cursor-grab touch-none" onPointerMove={move} onPointerUp={lift} onPointerCancel={lift}
        onPointerDown={(e) => { e.currentTarget.setPointerCapture(e.pointerId); fingers.current.set(e.pointerId, [e.clientX, e.clientY]); }}>
        {size && (
          <g transform={spin}>
            <image href={src} width={w} height={h} />
            {frames.map((f) => (
              <g key={f.number}>
                <rect x={f.box[0] * w} y={f.box[1] * h} width={f.box[2] * w} height={f.box[3] * h}
                  className={`frame ${f.look && `frame-${f.look}`} ${f.number === active ? "frame-active" : ""}`} />
                <text x={(f.box[0] + f.box[2]) * w} y={f.box[1] * h - mark / 4} fontSize={mark} textAnchor="end" className="fill-brand">{f.number}</text>
              </g>
            ))}
          </g>
        )}
      </svg>
      <div className="absolute bottom-2 start-2 flex gap-1">
        {([["تكبير", ZoomIn, () => zoom(0.7)], ["تصغير", ZoomOut, () => zoom(1.4)], ["الصفحة كاملة", Maximize, () => setView(undefined)],
           ["تدوير", RotateCw, () => setTurn((turn + 90) % 360)]] as const).map(([name, Icon, act]) => (
          <button key={name} type="button" aria-label={name} onClick={act}
            className="flex size-12 items-center justify-center rounded-md border border-control bg-surface"><Icon size={20} aria-hidden /></button>
        ))}
      </div>
    </div>
  );
}
