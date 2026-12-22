import React from "react";
import {AbsoluteFill, Composition, interpolate, spring, useCurrentFrame, useVideoConfig} from "remotion";

const Titulo: React.FC<{titulo: string; sub: string}> = ({titulo, sub}) => {
  const quadro = useCurrentFrame();
  const {fps} = useVideoConfig();
  const entra = spring({frame: quadro, fps, config: {damping: 200}});
  return (
    <AbsoluteFill style={{background: "#111", color: "#f4efe6", justifyContent: "center",
      alignItems: "center", fontFamily: "Segoe UI, sans-serif", textAlign: "center", padding: 90}}>
      <div style={{fontSize: 96, fontWeight: 600, opacity: entra,
        transform: `translateY(${(1 - entra) * 40}px)`}}>{titulo}</div>
      <div style={{fontSize: 40, marginTop: 24,
        opacity: interpolate(quadro, [15, 30], [0, 1], {extrapolateLeft: "clamp", extrapolateRight: "clamp"})}}>{sub}</div>
    </AbsoluteFill>
  );
};

export const Root: React.FC = () => (
  <Composition id="Titulo" component={Titulo} durationInFrames={90} fps={30} width={1080} height={1920}
    defaultProps={{titulo: "Seu titulo", sub: "subtitulo"}} />
);
