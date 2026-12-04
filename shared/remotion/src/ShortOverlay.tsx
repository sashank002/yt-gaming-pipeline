import React, { useMemo } from "react";
import { AbsoluteFill, interpolate, spring, useCurrentFrame, useVideoConfig } from "remotion";
import { CaptionStyle, fontFamily } from "./style";

export type Word = { text: string; start: number; end: number };
export type ShortOverlayProps = {
  words: Word[];
  hook?: string | null;
  hookSeconds?: number;
  progress?: boolean;
  style: CaptionStyle;
};

type Page = { words: Word[]; start: number; end: number };

/** Split words into caption pages of a few words each. */
function paginate(words: Word[], per: number): Page[] {
  const pages: Page[] = [];
  let cur: Word[] = [];
  const flush = () => {
    if (cur.length) pages.push({ words: cur, start: cur[0].start, end: cur[cur.length - 1].end });
    cur = [];
  };
  words.forEach((w, i) => {
    const prev = words[i - 1];
    if (cur.length >= per || (prev && w.start - prev.end > 0.6)) flush();
    cur.push(w);
    if (/[.!?।]$/.test(w.text)) flush();
  });
  flush();
  return pages;
}

/** Word-by-word captions; the spoken word is highlighted. */
const Captions: React.FC<{ words: Word[]; style: CaptionStyle }> = ({ words, style }) => {
  const frame = useCurrentFrame();
  const { fps, width, height } = useVideoConfig();
  const t = frame / fps;
  const pages = useMemo(() => paginate(words, style.words_per_page), [words, style.words_per_page]);
  const idx = pages.findIndex((p, i) => t >= p.start && t < (pages[i + 1]?.start ?? p.end + 0.4) && t < p.end + 0.4);
  if (idx < 0) return null;
  const page = pages[idx];
  const scale = width / 1080;
  const pop = spring({ frame: frame - Math.round(page.start * fps), fps, config: { damping: 12, stiffness: 220, mass: 0.6 } });
  const size = style.size * scale;
  return (
    <div
      style={{
        position: "absolute",
        top: height * style.position,
        left: 0,
        right: 0,
        transform: `translateY(-50%) scale(${interpolate(pop, [0, 1], [0.82, 1])})`,
        display: "flex",
        flexWrap: "wrap",
        justifyContent: "center",
        gap: `0 ${size * 0.45}px`,
        padding: `0 ${60 * scale}px`,
        fontFamily,
        fontWeight: 900,
        fontSize: size,
        lineHeight: 1.12,
        textAlign: "center",
        textTransform: style.uppercase ? "uppercase" : "none",
      }}
    >
      {page.words.map((w, i) => {
        const active = t >= w.start && t < w.end + 0.05;
        return (
          <span
            key={i}
            style={{
              color: active ? style.highlight : style.color,
              WebkitTextStroke: `${size * 0.11}px ${style.stroke}`,
              paintOrder: "stroke fill",
              textShadow: `0 ${size * 0.06}px ${size * 0.14}px rgba(0,0,0,0.55)`,
              transform: active ? "scale(1.04)" : "scale(1)",
              display: "inline-block",
            }}
          >
            {w.text}
          </span>
        );
      })}
    </div>
  );
};

/** Hook text shown for the first seconds. */
const Hook: React.FC<{ text: string; seconds: number; style: CaptionStyle }> = ({ text, seconds, style }) => {
  const frame = useCurrentFrame();
  const { fps, width, height } = useVideoConfig();
  const scale = width / 1080;
  const end = seconds * fps;
  if (frame > end + 12) return null;
  const inP = spring({ frame, fps, config: { damping: 14, stiffness: 180 } });
  const out = interpolate(frame, [end, end + 12], [1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  return (
    <div
      style={{
        position: "absolute",
        top: height * 0.15,
        left: 0,
        right: 0,
        display: "flex",
        justifyContent: "center",
        opacity: out,
        transform: `translateY(${interpolate(inP, [0, 1], [-40 * scale, 0])}px) rotate(-2deg)`,
      }}
    >
      <div
        style={{
          background: style.highlight,
          color: "#111",
          fontFamily,
          fontWeight: 900,
          fontSize: 64 * scale,
          padding: `${14 * scale}px ${32 * scale}px`,
          borderRadius: 18 * scale,
          maxWidth: width * 0.86,
          textAlign: "center",
          textTransform: "uppercase",
          boxShadow: `0 ${10 * scale}px ${30 * scale}px rgba(0,0,0,0.45)`,
        }}
      >
        {text}
      </div>
    </div>
  );
};

/** Thin progress bar along the bottom. */
const Progress: React.FC<{ color: string }> = ({ color }) => {
  const frame = useCurrentFrame();
  const { durationInFrames, width } = useVideoConfig();
  return (
    <div style={{ position: "absolute", top: 0, left: 0, height: 8 * (width / 1080), width: `${(frame / durationInFrames) * 100}%`, background: color }} />
  );
};

/** The Shorts overlay: captions + hook + progress bar. */
export const ShortOverlay: React.FC<ShortOverlayProps> = ({ words, hook, hookSeconds = 2.5, progress = true, style }) => (
  <AbsoluteFill>
    {progress && <Progress color={style.highlight} />}
    {hook && <Hook text={hook} seconds={hookSeconds} style={style} />}
    <Captions words={words} style={style} />
  </AbsoluteFill>
);
