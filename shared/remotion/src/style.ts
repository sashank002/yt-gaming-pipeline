import { continueRender, delayRender, staticFile } from "remotion";

// Poppins bundled locally (public/fonts) so renders work offline.
export const fontFamily = "Poppins";

const weights: [string, string][] = [
  ["600", "Poppins-SemiBold.ttf"],
  ["800", "Poppins-ExtraBold.ttf"],
  ["900", "Poppins-Black.ttf"],
];

if (typeof document !== "undefined") {
  const handle = delayRender("Loading Poppins");
  Promise.all(
    weights.map(([weight, file]) => {
      const face = new FontFace(fontFamily, `url('${staticFile(`fonts/${file}`)}') format('truetype')`, { weight });
      return face.load().then((f) => document.fonts.add(f));
    })
  )
    .catch((e) => console.error("font load failed", e))
    .finally(() => continueRender(handle));
}

export type CaptionStyle = {
  font?: string;
  words_per_page: number;
  color: string;
  highlight: string;
  stroke: string;
  size: number;
  position: number;
  uppercase: boolean;
};

export const defaultStyle: CaptionStyle = {
  words_per_page: 3,
  color: "#FFFFFF",
  highlight: "#FFD400",
  stroke: "#000000",
  size: 84,
  position: 0.66,
  uppercase: true,
};
