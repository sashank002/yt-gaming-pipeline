import React from "react";
import { AbsoluteFill, interpolate, spring, useCurrentFrame, useVideoConfig } from "remotion";
import { CaptionStyle, fontFamily } from "./style";

export type LongCardProps = {
  kind: "chapter" | "title" | "subscribe";
  text: string;
  sub?: string | null;
  style: CaptionStyle;
};

/** Fade/slide in at the start and out at the end; returns the animation value. */
const useInOut = () => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const inP = spring({ frame, fps, config: { damping: 16, stiffness: 160 } });
  const outP = spring({ frame: frame - (durationInFrames - 15), fps, config: { damping: 20, stiffness: 200 } });
  return Math.max(0, inP - outP);
};

/** Long-form card: chapter, title or subscribe. */
export const LongCard: React.FC<LongCardProps> = ({ kind, text, sub, style }) => {
  const { width, height } = useVideoConfig();
  const s = width / 1920;
  const p = useInOut();

  if (kind === "title") {
    return (
      <AbsoluteFill style={{ justifyContent: "center", alignItems: "center", background: `rgba(0,0,0,${0.45 * p})` }}>
        <div style={{ opacity: p, transform: `scale(${interpolate(p, [0, 1], [0.9, 1])})`, textAlign: "center", fontFamily }}>
          {sub && <div style={{ color: style.highlight, fontWeight: 800, fontSize: 40 * s, letterSpacing: 6 * s, textTransform: "uppercase" }}>{sub}</div>}
          <div style={{ color: "#fff", fontWeight: 900, fontSize: 110 * s, textShadow: `0 ${6 * s}px ${24 * s}px rgba(0,0,0,.6)` }}>{text}</div>
        </div>
      </AbsoluteFill>
    );
  }

  if (kind === "subscribe") {
    return (
      <AbsoluteFill>
        <div
          style={{
            position: "absolute", right: 80 * s, bottom: 90 * s,
            transform: `translateX(${interpolate(p, [0, 1], [500 * s, 0])}px)`,
            background: "#E62117", color: "#fff", fontFamily, fontWeight: 800, fontSize: 44 * s,
            padding: `${20 * s}px ${44 * s}px`, borderRadius: 999, boxShadow: `0 ${8 * s}px ${28 * s}px rgba(0,0,0,.45)`,
          }}
        >
          {text || "SUBSCRIBE"} 🔔
        </div>
      </AbsoluteFill>
    );
  }

  // chapter: lower-left slide-in
  return (
    <AbsoluteFill>
      <div
        style={{
          position: "absolute", left: 90 * s, bottom: 120 * s,
          transform: `translateX(${interpolate(p, [0, 1], [-900 * s, 0])}px)`,
          display: "flex", alignItems: "stretch", fontFamily,
          filter: `drop-shadow(0 ${8 * s}px ${20 * s}px rgba(0,0,0,.5))`,
        }}
      >
        <div style={{ width: 14 * s, background: style.highlight }} />
        <div style={{ background: "rgba(10,10,14,0.86)", padding: `${22 * s}px ${40 * s}px` }}>
          {sub && <div style={{ color: style.highlight, fontWeight: 800, fontSize: 30 * s, letterSpacing: 4 * s, textTransform: "uppercase" }}>{sub}</div>}
          <div style={{ color: "#fff", fontWeight: 800, fontSize: 64 * s }}>{text}</div>
        </div>
      </div>
    </AbsoluteFill>
  );
};
