import { useEffect, useId, useState } from "react";

/** Draws a Mermaid diagram. Shows the source instead if it can't be drawn. */
export function Diagram({ source }: { source: string }) {
  const id = `diagram-${useId().replace(/[^a-z0-9]/gi, "")}`;
  const [svg, setSvg] = useState("");

  useEffect(() => {
    let current = true;
    (async () => {
      // A link or image in a diagram could make the browser call an address the model wrote.
      if (source.includes("//")) return;
      try {
        // Large library, so it is only downloaded when an answer has a diagram.
        const { default: mermaid } = await import("mermaid");
        mermaid.initialize({
          startOnLoad: false,
          securityLevel: "strict",
          suppressErrorRendering: true,
          theme: "base",
          // Keep text readable on phones: wide diagrams scroll sideways instead of shrinking.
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
        const drawn = await mermaid.render(id, source);
        if (current) setSvg(drawn.svg);
      } catch {
        // Models sometimes write invalid diagrams. The source below is still readable.
      }
    })();
    return () => {
      current = false;
    };
  }, [id, source]);

  if (!svg)
    return (
      <pre>
        <code>{source}</code>
      </pre>
    );
  return (
    <div className="diagram" role="img" aria-label="Diagram" dangerouslySetInnerHTML={{ __html: svg }} />
  );
}
