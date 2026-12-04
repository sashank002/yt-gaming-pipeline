import React from "react";
import { AbsoluteFill, Img, staticFile } from "remotion";
import { fontFamily } from "./style";

export type ThumbnailProps = {
  bg: string;              // file inside public/, e.g. "thumbs/bg.jpg"
  focusX?: number;         // 0..1 horizontal focus of the background image (object-position)
  mission: string;         // "1"
  label?: string;          // "MISSION" (default) | "DAY" | "PART" …
  title: string;           // "JASON & LUCIA"
  tag?: string;            // "HINDI STORY"
  game?: string;           // "GTA 6"
  accent?: string;         // number gradient start
  accent2?: string;        // number gradient end
  side?: "left" | "right"; // where the text block sits
};

/** Thumbnail template: game badge, big PART number, title and tag on a background image. */
export const Thumbnail: React.FC<ThumbnailProps> = ({
  bg, focusX = 0.6, mission, label = "MISSION", title, tag = "HINDI STORY", game = "GTA 6",
  accent = "#FF4FA3", accent2 = "#FFB347", side = "left",
}) => {
  const left = side === "left";
  const shade = left
    ? "linear-gradient(90deg, rgba(8,4,20,0.92) 0%, rgba(8,4,20,0.75) 32%, rgba(8,4,20,0.0) 62%)"
    : "linear-gradient(270deg, rgba(8,4,20,0.92) 0%, rgba(8,4,20,0.75) 32%, rgba(8,4,20,0.0) 62%)";
  /** Dark outline style for big text. */
  const stroke = (w: number) => ({ WebkitTextStroke: `${w}px #0b0614`, paintOrder: "stroke fill" as const });
  return (
    <AbsoluteFill style={{ background: "#0b0614", fontFamily }}>
      <Img src={staticFile(bg)} style={{ width: "100%", height: "100%", objectFit: "cover", objectPosition: `${focusX * 100}% 40%`, transform: "scale(1.04)" }} />
      {/* Vice City sunset tint + legibility shade */}
      <AbsoluteFill style={{ background: "linear-gradient(0deg, rgba(255,79,163,0.35) 0%, rgba(255,79,163,0) 35%)", mixBlendMode: "screen" }} />
      <AbsoluteFill style={{ background: shade }} />
      <AbsoluteFill style={{ boxShadow: "inset 0 0 160px rgba(0,0,0,0.65)" }} />

      <div style={{
        position: "absolute", top: 36, [left ? "left" : "right"]: 44, display: "flex", flexDirection: "column",
        alignItems: left ? "flex-start" : "flex-end",
      }}>
        <div style={{
          background: accent, color: "#fff", fontWeight: 900, fontSize: 40, padding: "6px 18px", borderRadius: 10,
          letterSpacing: 2, transform: "rotate(-2deg)", boxShadow: "0 6px 18px rgba(0,0,0,0.5)",
        }}>{game}</div>

        <div style={{ color: "#fff", fontWeight: 900, fontSize: 96, lineHeight: 1, marginTop: 26, letterSpacing: 4, ...stroke(10) }}>
          {label}
        </div>
        <div style={{
          fontWeight: 900, fontSize: 330, lineHeight: 0.86, marginTop: -6,
          backgroundImage: `linear-gradient(180deg, ${accent2} 10%, ${accent} 90%)`,
          WebkitBackgroundClip: "text", color: "transparent",
          filter: "drop-shadow(0 10px 0 #0b0614) drop-shadow(0 18px 30px rgba(0,0,0,0.6))",
        }}>{mission}</div>
      </div>

      <div style={{
        position: "absolute", bottom: 40, [left ? "left" : "right"]: 44, display: "flex", flexDirection: "column",
        alignItems: left ? "flex-start" : "flex-end", gap: 12, maxWidth: 760,
      }}>
        <div style={{ color: "#fff", fontWeight: 900, fontSize: 64, lineHeight: 1.02, textTransform: "uppercase", textAlign: left ? "left" : "right", ...stroke(9) }}>
          {title}
        </div>
        {tag && (
          <div style={{ background: "#FFD400", color: "#111", fontWeight: 900, fontSize: 38, padding: "6px 18px", borderRadius: 8, boxShadow: "0 6px 18px rgba(0,0,0,0.5)" }}>
            {tag}
          </div>
        )}
      </div>
    </AbsoluteFill>
  );
};
