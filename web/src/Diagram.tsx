import { type CSSProperties, useEffect, useState } from "react";

const SMALLEST = 0.7; // 16px labels become 11px. Wider diagrams scroll sideways instead.
let drawings = 0; // Mermaid removes any element that has the id it is given, so never reuse one

type Props = { source: string; ready: boolean };

/** Draws a Mermaid diagram once it is `ready`. Shows the source instead if it can't be drawn. */
export function Diagram({ source, ready }: Props) {
  const [svg, setSvg] = useState("");
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (!ready) return;
    let current = true;
    setFailed(false);
    (async () => {
      try {
        // A link or image in a diagram could make the browser call an address the model wrote.
        if (source.includes("//")) throw new Error("Diagrams can't contain addresses");
        // Large library, so it is only downloaded when an answer has a diagram.
        const { default: mermaid } = await import("mermaid");
        mermaid.initialize({
          startOnLoad: false,
          securityLevel: "strict",
          suppressErrorRendering: true,
          theme: "base",
          // Keep the real size in the SVG: style.css shrinks it to fit, down to SMALLEST.
          flowchart: { useMaxWidth: false },
          sequence: { useMaxWidth: false },
          themeVariables: {
            fontFamily: "Overpass Variable, sans-serif",
            fontSize: "16px",
            primaryColor: "#dbe4dd",
            primaryTextColor: "#1d2b2a",
            primaryBorderColor: "#1d2b2a",
            lineColor: "#1d2b2a",
            edgeLabelBackground: "#eef3ef",
          },
        });
        const drawn = await mermaid.render(`diagram-${++drawings}`, source);
        if (current) setSvg(drawn.svg);
      } catch {
        // Models sometimes write invalid diagrams. The source below is still readable.
        if (current) setFailed(true);
      }
    })();
    return () => {
      current = false;
    };
  }, [source, ready]);

  if (svg) {
    const width = Number(/viewBox="\S+ \S+ ([\d.]+)/.exec(svg)?.[1] ?? 0);
    return (
      <div
        className="diagram"
        role="img"
        aria-label="Diagram"
        style={{ "--smallest": `${width * SMALLEST}px` } as CSSProperties}
        dangerouslySetInnerHTML={{ __html: svg }}
      />
    );
  }
  if (failed)
    return (
      <pre>
        <code>{source}</code>
      </pre>
    );
  return <p className="drawing">Drawing diagram</p>;
}
