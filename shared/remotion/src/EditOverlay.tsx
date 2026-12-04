import React from "react";
import { AbsoluteFill, interpolate, spring, useCurrentFrame, useVideoConfig } from "remotion";
import { fontFamily } from "./style";

// Text cards for music "edit" Shorts: each card pops in on the beat and fades out.
export type EditText = {
  text: string;
  start: number;          // seconds
  end: number;
  kind?: "line" | "label" | "big";   // line = normal sentence, label = yellow time tag, big = final title
  y?: number;             // 0..1 vertical position (default 0.42)
};

export type EditOverlayProps = { texts: EditText[]; accent?: string };

/** One animated text card (label, big text...). */
const Card: React.FC<{ t: EditText; accent: string }> = ({ t, accent }) => {
  const frame = useCurrentFrame();
  const { fps, width, height } = useVideoConfig();
  const s = width / 1080;
  const f0 = Math.round(t.start * fps), f1 = Math.round(t.end * fps);
  if (frame < f0 || frame > f1) return null;
  const pop = spring({ frame: frame - f0, fps, config: { damping: 14, stiffness: 240, mass: 0.6 } });
  const out = interpolate(frame, [f1 - 6, f1], [1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  const kind = t.kind ?? "line";
  const y = (t.y ?? (kind === "label" ? 0.2 : kind === "big" ? 0.44 : 0.42)) * height;
  const base: React.CSSProperties = {
    position: "absolute", top: y, left: 0, right: 0, display: "flex", justifyContent: "center",
    opacity: out * interpolate(pop, [0, 1], [0, 1]),
    transform: `translateY(-50%) translateY(${interpolate(pop, [0, 1], [26 * s, 0])}px) scale(${interpolate(pop, [0, 1], [0.92, 1])})`,
    padding: `0 ${70 * s}px`, textAlign: "center", fontFamily,
  };
  if (kind === "label") {
    return (
      <div style={base}>
        <div style={{ background: "#FFD400", color: "#111", fontWeight: 900, fontSize: 64 * s, padding: `${10 * s}px ${30 * s}px`,
          borderRadius: 14 * s, textTransform: "uppercase", letterSpacing: 2 * s, boxShadow: `0 ${8 * s}px ${24 * s}px rgba(0,0,0,0.5)`,
          transform: "rotate(-2deg)" }}>{t.text}</div>
      </div>
    );
  }
  const big = kind === "big";
  return (
    <div style={base}>
      <div style={{
        color: "#fff", fontWeight: big ? 900 : 800, fontSize: (big ? 92 : 70) * s, lineHeight: 1.15,
        WebkitTextStroke: `${(big ? 9 : 7) * s}px #0b0614`, paintOrder: "stroke fill",
        textShadow: `0 ${6 * s}px ${22 * s}px rgba(0,0,0,0.6)`,
        ...(big ? { textTransform: "uppercase" as const } : {}),
      }}>
        {t.text}
        {big && <div style={{ height: 10 * s, width: "40%", margin: `${18 * s}px auto 0`, background: accent, borderRadius: 6 * s }} />}
      </div>
    </div>
  );
};

/** Overlay with timed text cards. */
export const EditOverlay: React.FC<EditOverlayProps> = ({ texts, accent = "#FF4FA3" }) => (
  <AbsoluteFill>
    {texts.map((t, i) => <Card key={i} t={t} accent={accent} />)}
  </AbsoluteFill>
);
