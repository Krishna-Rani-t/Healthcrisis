import { BrainCircuit } from "lucide-react";
import { memo } from "react";

export const ExecutiveBrief = memo(function ExecutiveBrief({ items }: { items: string[] }) {
  return (
    <section className="brief-banner" aria-labelledby="brief-heading">
      <h2 id="brief-heading" className="section-eyebrow">
        <BrainCircuit size={15} /> AI decision brief
      </h2>
      <ul className="brief-list">
        {items.map((item) => (
          <li key={item}>{item}</li>
        ))}
      </ul>
    </section>
  );
});
