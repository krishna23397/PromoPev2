/*
 * Figures that count up to their value. Every number in a figure's text runs, in step, from where it was (0 the first
 * time) to its new value, in the text's own format: "₹41.2 L · 24", "88.6% · 4.3%", "1,234" and "+52.7%" keep their
 * decimals, grouping and signs. With reduced motion asked for, the figure simply shows its value.
 */
import { useEffect, useRef, useState } from "react";

const NUMBER = /(\d[\d,]*(?:\.\d+)?)/;

type Part = { text: string } | { value: number; decimals: number; grouped: boolean };

const parse = (text: string): Part[] =>
  text.split(NUMBER).map((t, i) => {
    if (i % 2 === 0) return { text: t };
    const decimals = t.includes(".") ? t.split(".")[1].length : 0;
    return { value: Number(t.replace(/,/g, "")), decimals, grouped: t.includes(",") };
  });

const groupers = new Map<number, Intl.NumberFormat>();
const format = (v: number, decimals: number, grouped: boolean) => {
  if (!grouped) return v.toFixed(decimals);
  let f = groupers.get(decimals);
  if (!f) groupers.set(decimals, (f = new Intl.NumberFormat("en-IN", { minimumFractionDigits: decimals, maximumFractionDigits: decimals })));
  return f.format(v);
};

const render = (parts: Part[], at: (i: number, to: number) => number) => {
  let n = 0;
  return parts.map((p) => ("text" in p ? p.text : format(at(n++, p.value), p.decimals, p.grouped))).join("");
};

const reduced = () => typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
const easeOut = (t: number) => 1 - Math.pow(1 - t, 3);

/** The text with its numbers counting up to their values over `ms`, after `delay` */
export function useCountUp(text: string, { ms = 900, delay = 0 }: { ms?: number; delay?: number } = {}): string {
  const [shown, setShown] = useState(() => (reduced() ? text : render(parse(text), () => 0)));
  /** The numbers as last shown, so a new value runs on from there */
  const from = useRef<number[]>([]);

  useEffect(() => {
    const parts = parse(text);
    const targets = parts.flatMap((p) => ("value" in p ? [p.value] : []));
    if (reduced() || !targets.length) {
      setShown(text);
      from.current = targets;
      return;
    }
    // A figure with a different set of numbers starts again from 0
    const start = from.current.length === targets.length ? from.current : targets.map(() => 0);
    let raf = 0;
    let t0 = 0;
    const tick = (now: number) => {
      if (!t0) t0 = now;
      const k = Math.min(1, Math.max(0, now - t0 - delay) / ms);
      const e = easeOut(k);
      const at = (i: number, to: number) => start[i] + (to - start[i]) * e;
      setShown(render(parts, at));
      from.current = targets.map((to, i) => at(i, to));
      if (k < 1) raf = requestAnimationFrame(tick);
      else setShown(text); // exactly the text it was given
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [text, ms, delay]);

  return shown;
}
