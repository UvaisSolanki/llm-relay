import { useEffect, useRef } from "react";
import type { Circuit, Provider, RelayEvent } from "./api";

const JUNCTION_X = 330;
const END_X = 820;
const ROW = 110;
const SPEED = 1500; // units per second

const SIGNAL: Record<Circuit, string> = {
  closed: "clear",
  half_open: "testing",
  open: "stopped",
};

type Props = { providers: Provider[]; listen: (fn: (e: RelayEvent) => void) => () => void };

/** Requests are trains. They wait at the junction, try a branch, and back out if it fails. */
export function Track({ providers, listen }: Props) {
  const layer = useRef<SVGGElement>(null);
  const height = Math.max(1, providers.length) * ROW;
  const middle = height / 2;
  const names = providers.map((p) => p.name).join("|");

  const branch = (i: number) => {
    const y = ROW * i + ROW / 2;
    return `M 150 ${middle} H ${JUNCTION_X} L ${JUNCTION_X + 90} ${y} H ${END_X}`;
  };

  useEffect(() => {
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const paths = new Map(
      [...layer.current!.ownerSVGElement!.querySelectorAll<SVGPathElement>("[data-branch]")].map(
        (path) => [path.dataset.branch!, path],
      ),
    );
    const trains = new Map<string, Train>();

    const stop = listen((e) => {
      if (e.type === "request" && trains.size < 60 && !document.hidden) {
        const first = paths.values().next().value;
        if (first) trains.set(e.id, new Train(layer.current!, first));
      }
      const train = "id" in e ? trains.get(e.id) : undefined;
      if (!train) return;
      if (e.type === "try") train.goTo(paths.get(e.provider));
      if (e.type === "attempt" && !["ok", "hit", "skipped_circuit_open"].includes(e.outcome))
        train.backOut();
      if (e.type === "done") {
        trains.delete(e.id);
        train.finish(e.status === "ok" || e.status === "cached");
      }
    });
    return () => {
      stop();
      trains.forEach((train) => train.remove());
    };
  }, [listen, names]);

  return (
    <svg
      className="track"
      viewBox={`0 0 1000 ${height}`}
      role="img"
      aria-label={providers.map((p) => `${p.name}: ${SIGNAL[p.circuit]}`).join(", ")}
    >
      {providers.map((p, i) => (
        <path key={p.name} d={branch(i)} data-branch={p.name} className={`rail ${p.circuit}`} />
      ))}
      <path d={`M 150 ${middle} H ${JUNCTION_X}`} className="rail closed" />
      <g ref={layer} />
      <g className="station">
        <rect x="20" y={middle - 24} width="130" height="48" rx="4" />
        <text x="85" y={middle + 7}>
          Your app
        </text>
      </g>
      <circle className="junction" cx={JUNCTION_X} cy={middle} r="11" />
      <text className="junction-name" x={JUNCTION_X - 14} y={middle - 24}>
        Relay
      </text>
      {providers.map((p, i) => {
        const y = ROW * i + ROW / 2;
        return (
          <g key={p.name}>
            <g className="station">
              <rect x={END_X} y={y - 24} width="150" height="48" rx="4" />
              <text x={END_X + 75} y={y + 7}>
                {p.name}
              </text>
            </g>
            <g className={`signal ${p.circuit}`} transform={`translate(560 ${y - 27})`}>
              <rect x="-13" y="-13" width="26" height="26" rx="13" />
              <circle r="8" />
              <text x="22" y="6">
                {SIGNAL[p.circuit]}
              </text>
            </g>
          </g>
        );
      })}
    </svg>
  );
}

/** Moves one marker along the rails, finishing each leg before starting the next. */
class Train {
  private dot = document.createElementNS("http://www.w3.org/2000/svg", "circle");
  private at = 0;
  private legs: Promise<void>;
  private removed = false;

  constructor(
    layer: SVGGElement,
    private path: SVGPathElement,
  ) {
    this.dot.setAttribute("r", "9");
    this.dot.setAttribute("class", "train");
    layer.append(this.dot);
    this.legs = this.run(JUNCTION_X - 150);
  }

  goTo(path?: SVGPathElement) {
    if (!path) return;
    this.then(() => {
      // Every branch shares the rails before the junction, so swapping here doesn't jump.
      this.path = path;
      this.dot.classList.remove("failed");
      return this.run(path.getTotalLength());
    });
  }

  backOut() {
    this.then(() => {
      this.dot.classList.add("failed");
      return this.run(JUNCTION_X - 150);
    });
  }

  finish(ok: boolean) {
    this.then(() => {
      this.dot.classList.add(ok ? "answered" : "failed");
      return this.run(0);
    });
    this.then(async () => this.remove());
  }

  remove() {
    this.removed = true;
    this.dot.remove();
  }

  private then(leg: () => Promise<void>) {
    this.legs = this.legs.then(leg);
  }

  private run(to: number): Promise<void> {
    const from = this.at;
    const start = performance.now();
    const duration = (Math.abs(to - from) / SPEED) * 1000;
    return new Promise((resolve) => {
      const frame = (now: number) => {
        const t = duration ? Math.min(1, Math.max(0, now - start) / duration) : 1;
        this.at = from + (to - from) * t;
        const { x, y } = this.path.getPointAtLength(this.at);
        this.dot.setAttribute("transform", `translate(${x} ${y})`);
        if (t < 1 && !this.removed) requestAnimationFrame(frame);
        else resolve();
      };
      frame(start);
    });
  }
}
