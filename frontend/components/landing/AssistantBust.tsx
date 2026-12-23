"use client";

import { useMotionValue, useMotionValueEvent, useScroll, useSpring, useVelocity } from "motion/react";
import { useEffect, useRef, useState } from "react";

import { createLiquid } from "./liquid";

/* The figure in the middle of the hero: a transparent picture whose alpha masks the liquid. */
const BUST_SRC = "/assistant-bust.png";

const SPRING = { stiffness: 60, damping: 16, mass: 0.9 };
const STILL_TIME = 4.6; // the frame shown when nothing may move: liquid on the crown and chest, face clear
const MAX_PIXEL_RATIO = 2;

/** A CSS colour token, as it is where the figure stands, as 0..1 RGB for the shader. */
function token(host: Element, name: string): [number, number, number] {
  const probe = document.createElement("canvas").getContext("2d", { willReadFrequently: true });
  if (!probe) return [1, 1, 1];
  probe.fillStyle = getComputedStyle(host).getPropertyValue(name).trim();
  probe.fillRect(0, 0, 1, 1);
  const [r, g, b] = probe.getImageData(0, 0, 1, 1).data;
  return [r / 255, g / 255, b / 255];
}

export function AssistantBust() {
  const boxRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [drawn, setDrawn] = useState(false);

  // where the figure looks, and how busy it is (hover or fast scrolling)
  const lookX = useMotionValue(0);
  const lookY = useMotionValue(0);
  const x = useSpring(lookX, SPRING);
  const y = useSpring(lookY, SPRING);
  const { scrollY } = useScroll();
  const speed = useVelocity(scrollY);
  const hover = useRef(0);
  const effort = useMotionValue(0);
  const busy = useSpring(effort, SPRING);
  const updateEffort = () => effort.set(Math.min(1, hover.current + Math.abs(speed.get()) / 1600));
  useMotionValueEvent(speed, "change", updateEffort);

  useEffect(() => {
    const box = boxRef.current;
    const canvas = canvasRef.current;
    if (!box || !canvas) return;
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");
    const liquid = createLiquid(canvas, token(box, "--if-brand-copper"), token(box, "--if-brand-teal"));

    let alive = true;
    let loaded = false;
    let visible = true;
    let frame = 0;
    let last = 0;
    let time = STILL_TIME;

    const paint = () => {
      liquid?.draw({ time, busy: busy.get(), tiltX: x.get(), tiltY: y.get() });
      box.style.transform = `translate3d(0, 0, 0) rotateY(${(x.get() * 7).toFixed(2)}deg) rotateX(${(y.get() * -3).toFixed(2)}deg)`;
    };
    const tick = (now: number) => {
      frame = 0;
      // time is added up, so speeding up never makes the liquid jump
      const step = last ? Math.min(0.05, (now - last) / 1000) : 0;
      last = now;
      time += step * (1 + busy.get() * 1.7);
      paint();
      wake();
    };
    const wake = () => {
      if (!alive || !loaded) return;
      const moving = visible && !reduced.matches;
      if (moving && !frame) frame = requestAnimationFrame(tick);
      if (!moving) {
        cancelAnimationFrame(frame);
        frame = 0;
        last = 0;
        if (visible) paint();
      }
    };

    const fit = () => {
      const scale = Math.min(window.devicePixelRatio || 1, MAX_PIXEL_RATIO);
      canvas.width = Math.max(1, Math.round(canvas.clientWidth * scale));
      canvas.height = Math.max(1, Math.round(canvas.clientHeight * scale));
      if (loaded) paint(); // resizing clears the canvas
    };
    const resize = new ResizeObserver(fit);
    resize.observe(canvas);
    const seen = new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting;
      wake();
    });
    seen.observe(box);

    const load = async () => {
      const image = new Image();
      image.src = BUST_SRC;
      try {
        await image.decode();
      } catch {
        return;
      }
      if (!alive) return;
      loaded = true;
      if (liquid) {
        liquid.setImage(image);
        setDrawn(true);
      }
      wake();
    };
    void load();

    const onPointer = (event: PointerEvent) => {
      if (event.pointerType !== "mouse" || reduced.matches) return;
      lookX.set((event.clientX / window.innerWidth) * 2 - 1);
      lookY.set((event.clientY / window.innerHeight) * 2 - 1);
    };
    const onLeave = () => {
      lookX.set(0);
      lookY.set(0);
    };
    const onLost = (event: Event) => {
      event.preventDefault();
      setDrawn(false); // the plain picture underneath takes over
    };
    window.addEventListener("pointermove", onPointer, { passive: true });
    document.documentElement.addEventListener("pointerleave", onLeave);
    reduced.addEventListener("change", wake);
    canvas.addEventListener("webglcontextlost", onLost);

    return () => {
      alive = false;
      cancelAnimationFrame(frame);
      resize.disconnect();
      seen.disconnect();
      window.removeEventListener("pointermove", onPointer);
      document.documentElement.removeEventListener("pointerleave", onLeave);
      reduced.removeEventListener("change", wake);
      canvas.removeEventListener("webglcontextlost", onLost);
      liquid?.dispose();
    };
  }, [busy, lookX, lookY, x, y]);

  const setHover = (value: number) => {
    hover.current = value;
    updateEffort();
  };

  return (
    <div className="bust">
      <div
        ref={boxRef}
        className="bust-figure"
        onPointerEnter={() => setHover(0.7)}
        onPointerLeave={() => setHover(0)}
      >
        {/* also what people see before the first frame, without WebGL and without JavaScript */}
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={BUST_SRC} alt="" className="bust-still" data-covered={drawn || undefined} draggable={false} />
        <canvas ref={canvasRef} className="bust-liquid" aria-hidden="true" />
      </div>
    </div>
  );
}
