export function Money({ value }: { value: number }) {
  return (
    <span className="money">
      {value.toLocaleString("en-US")} <i>BDT</i>
    </span>
  );
}

const PIECES = 36;
/** How much of the stolen money is frozen, as a bar of small pieces. */
export function HeldBar({ held, stolen }: { held: number; stolen: number }) {
  const filled = stolen ? Math.round((Math.min(held, stolen) / stolen) * PIECES) : 0;
  return (
    <div
      className="held-bar"
      role="img"
      aria-label={`${held.toLocaleString("en-US")} of ${stolen.toLocaleString("en-US")} BDT frozen`}
    >
      {Array.from({ length: PIECES }, (_, i) => (
        <i key={i} className={i < filled ? "on" : ""} />
      ))}
    </div>
  );
}
