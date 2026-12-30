/** Answer styles. Each is an instruction sent to the model ahead of the conversation. */
export const STYLES = {
  balanced: { label: "Balanced", instruction: "" },
  short: {
    label: "Short",
    instruction: "Answer in at most three sentences. No headings or lists.",
  },
  detailed: {
    label: "Detailed",
    instruction:
      "Give a thorough answer. Explain the reasoning, include a concrete example, and mention " +
      "common mistakes. Use headings where they help.",
  },
  steps: {
    label: "Step by step",
    instruction:
      "Answer as a numbered list of steps in order. One action per step, with a short explanation.",
  },
  visual: {
    label: "Visual",
    instruction:
      "Explain visually. If you are comparing things, use a Markdown table. Otherwise draw one " +
      "small Mermaid flowchart or sequence diagram in a ```mermaid code block. In flowcharts, put " +
      'every label in double quotes, like A["Label"]. No styling, colours or links. Add at most ' +
      "three sentences of text.",
  },
};
export type Style = keyof typeof STYLES;
