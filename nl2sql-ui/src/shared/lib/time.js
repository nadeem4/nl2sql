export const secs = (n) => {
  if (n === undefined || n === null) return "-";
  const s = Number(n);
  if (s >= 1) return `${s.toFixed(2)} s`;
  if (s < 0.001) return "<1 ms";
  return `${Math.round(s * 1000)} ms`;
};
