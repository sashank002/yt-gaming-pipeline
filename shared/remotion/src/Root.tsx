import React from "react";
import { CalculateMetadataFunction, Composition } from "remotion";
import { ShortOverlay, ShortOverlayProps } from "./ShortOverlay";
import { LongCard, LongCardProps } from "./LongCard";
import { Thumbnail, ThumbnailProps } from "./Thumbnail";
import { EditOverlay, EditOverlayProps } from "./EditOverlay";
import { defaultStyle } from "./style";

type Sized = { width: number; height: number; fps: number; durationInFrames: number };

/** Size the composition from its props (width, height, fps, length). */
const sized: CalculateMetadataFunction<any> = ({ props }) => {
  const p = props as Sized;
  return { width: p.width, height: p.height, fps: p.fps, durationInFrames: p.durationInFrames };
};

const demoWords = "bhai ye mission sabse mushkil tha but humne kar diya let's go"
  .split(" ")
  .map((text, i) => ({ text, start: 0.4 + i * 0.38, end: 0.4 + (i + 1) * 0.38 }));

/** Registers every composition (template) Remotion can render. */
export const RemotionRoot: React.FC = () => (
  <>
    <Composition
      id="ShortOverlay"
      component={ShortOverlay as any}
      calculateMetadata={sized}
      width={1080}
      height={1920}
      fps={60}
      durationInFrames={360}
      defaultProps={{
        width: 1080, height: 1920, fps: 60, durationInFrames: 360,
        words: demoWords, hook: "1 vs 4 CLUTCH", hookSeconds: 2.5, progress: true,
        style: defaultStyle,
      } as ShortOverlayProps & Sized}
    />
    <Composition
      id="LongCard"
      component={LongCard as any}
      calculateMetadata={sized}
      width={3840}
      height={2160}
      fps={60}
      durationInFrames={180}
      defaultProps={{
        width: 3840, height: 2160, fps: 60, durationInFrames: 180,
        kind: "chapter", text: "Mission 3: The Heist", sub: "Chapter 2", style: defaultStyle,
      } as LongCardProps & Sized}
    />
    <Composition
      id="EditOverlay"
      component={EditOverlay as any}
      calculateMetadata={sized}
      width={1080}
      height={1920}
      fps={60}
      durationInFrames={300}
      defaultProps={{ width: 1080, height: 1920, fps: 60, durationInFrames: 300,
        texts: [{ text: "6 AM: gym", start: 0, end: 2, kind: "label" }, { text: "Jason is doing all this for Lucia 🥺", start: 0.5, end: 3 }] } as EditOverlayProps & Sized}
    />
    <Composition
      id="Thumbnail"
      component={Thumbnail as any}
      width={1280}
      height={720}
      fps={30}
      durationInFrames={1}
      defaultProps={{ bg: "thumbs/preview.jpg", mission: "1", title: "Jason & Lucia", tag: "HINDI STORY" } as ThumbnailProps}
    />
  </>
);
