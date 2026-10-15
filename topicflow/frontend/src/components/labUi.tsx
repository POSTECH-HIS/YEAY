// Small presentational component shared by Live Voice Lab and its speaker panel.

export function Metric({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="lab-metric" title={hint}>
      <dt>{label}</dt>
      <dd>{value}</dd>
    </div>
  )
}
