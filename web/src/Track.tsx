import { useEffect, useRef } from "react";
import type { Circuit, Provider, RelayEvent } from "./api";

type Layout = {
  width: number;
  row: number;
  start: number; // where the rails leave "your app"
  junction: number;
  bend: number;
  end: number;
  station: number; // half the height of a station
  signal: number;
  speed: number; // units per second
};
const WIDE: Layout = {
  width: 1000, row: 110, start: 150, junction: 330, bend: 90, end: 820, station: 24, signal: 560,
  speed: 1500,
};
const COMPACT: Layout = {
  width: 400, row: 76, start: 74, junction: 128, bend: 40, end: 290, station: 19, signal: 224,
  speed: 620,
};

const SIGNAL: Record<Circuit, string> = {
  closed: "clear",
  half_open: "testing",
  open: "stopped",
};

type Props = { providers: Provider[]; compact?: boolean; listen: (fn: (e: RelayEvent) => void) => () => void };

/** Requests are trains. They wait at the junction, try a branch, and back out if it fails. */
export function Track({ providers, compact, listen }: Props) {
  const at = compact ? COMPACT : WIDE;
  const layer = useRef<SVGGElement>(null);
  const height = Math.max(1, providers.length) * at.row;
  const middle = height / 2;
  const names = providers.map((p) => p.name).join("|");

  const branch = (i: number) => {
    const y = at.row * i + at.row / 2;
    return `M ${at.start} ${middle} H ${at.junction} L ${at.junction + at.bend} ${y} H ${at.end}`;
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
        if (first) trains.set(e.id, new Train(layer.current!, first, at));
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
  }, [listen, names, at]);

  return (
    <svg
      className={compact ? "track compact" : "track"}
      viewBox={`0 0 ${at.width} ${height}`}
      role="img"
      aria-label={providers.map((p) => `${p.name}: ${SIGNAL[p.circuit]}`).join(", ")}
    >
      {providers.map((p, i) => (
        <path key={p.name} d={branch(i)} data-branch={p.name} className={`rail ${p.circuit}`} />
      ))}
      <path d={`M ${at.start} ${middle} H ${at.junction}`} className="rail closed" />
      <g ref={layer} />
      <Station x={4} to={at.start} y={middle} half={at.station} name={compact ? "You" : "Your app"} />
      <circle className="junction" cx={at.junction} cy={middle} r={compact ? 8 : 11} />
      {!compact && (
        <text className="junction-name" x={at.junction - 14} y={middle - 24}>
          Relay
        </text>
      )}
      {providers.map((p, i) => {
        const y = at.row * i + at.row / 2;
        const lift = compact ? 19 : 27;
        return (
          <g key={p.name}>
            <Station x={at.end} to={at.width - 4} y={y} half={at.station} name={p.name} />
            <g className={`signal ${p.circuit}`} transform={`translate(${at.signal} ${y - lift})`}>
              <circle className="lamp-case" r={compact ? 10 : 13} />
              <circle className="lamp" r={compact ? 6 : 8} />
              {!compact && (
                <text x="22" y="6">
                  {SIGNAL[p.circuit]}
                </text>
              )}
            </g>
          </g>
        );
      })}
    </svg>
  );
}

type StationProps = { x: number; to: number; y: number; half: number; name: string };
function Station({ x, to, y, half, name }: StationProps) {
  return (
    <g className="station">
      <rect x={x} y={y - half} width={to - x} height={half * 2} rx="4" />
      <text x={(x + to) / 2} y={y} dy="0.36em">
        {name}
      </text>
    </g>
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
    private layout: Layout,
  ) {
    this.dot.setAttribute("r", layout === COMPACT ? "7" : "9");
    this.dot.setAttribute("class", "train");
    layer.append(this.dot);
    this.legs = this.toJunction();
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
      return this.toJunction();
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

  private toJunction() {
    return this.run(this.layout.junction - this.layout.start);
  }

  private then(leg: () => Promise<void>) {
    this.legs = this.legs.then(leg);
  }

  private run(to: number): Promise<void> {
    const from = this.at;
    const start = performance.now();
    const duration = (Math.abs(to - from) / this.layout.speed) * 1000;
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
