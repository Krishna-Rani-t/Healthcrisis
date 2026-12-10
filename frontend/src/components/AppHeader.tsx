import { Download, KeyRound, RefreshCw, ShieldAlert, SlidersHorizontal } from "lucide-react";
import { useState, type FormEvent } from "react";
import { api } from "../api/client";
import type { PresetInfo } from "../types/supply";

interface AppHeaderProps {
  presets: PresetInfo[];
  activePresetId: string | null;
  busy: boolean;
  simulatorOpen: boolean;
  simulatorId: string;
  approvalAuthRequired: boolean;
  onSwitchPreset: (presetId: string) => void;
  onToggleSimulator: () => void;
  onReset: () => void;
  onApproverKey: (key: string) => void;
}

function ApproverKeyForm({ onSubmit }: { onSubmit: (key: string) => void }) {
  const [value, setValue] = useState("");
  const submit = (event: FormEvent) => {
    event.preventDefault();
    onSubmit(value);
  };
  return (
    <form className="dark-field" onSubmit={submit}>
      <KeyRound size={14} />
      <label htmlFor="approver-key">Approver key</label>
      <input
        id="approver-key"
        className="dark-input"
        type="password"
        autoComplete="off"
        value={value}
        onChange={(event) => setValue(event.target.value)}
      />
      <button type="submit" className="btn btn-dark btn-sm">
        Save
      </button>
    </form>
  );
}

/** Top bar: branding, scenario picker and global actions. */
export function AppHeader({
  presets,
  activePresetId,
  busy,
  simulatorOpen,
  simulatorId,
  approvalAuthRequired,
  onSwitchPreset,
  onToggleSimulator,
  onReset,
  onApproverKey,
}: AppHeaderProps) {
  return (
    <header className="topbar">
      <div className="brand">
        <div className="brand-icon" aria-hidden="true">
          <ShieldAlert size={20} />
        </div>
        <div>
          <h1>MedSupply AI</h1>
          <p>Predict stockouts · prevent expiry waste · redistribute across facilities</p>
        </div>
      </div>

      <div className="topbar-controls">
        {presets.length > 0 && activePresetId && (
          <div className="dark-field">
            <label htmlFor="preset-select">Scenario</label>
            <select
              id="preset-select"
              className="preset-select"
              value={activePresetId}
              disabled={busy}
              onChange={(event) => onSwitchPreset(event.target.value)}
            >
              {presets.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </div>
        )}
        <button
          type="button"
          className="btn btn-dark"
          aria-expanded={simulatorOpen}
          aria-controls={simulatorId}
          onClick={onToggleSimulator}
        >
          <SlidersHorizontal size={15} /> What-if simulator
        </button>
        <button type="button" className="btn btn-dark" disabled={busy || !activePresetId} onClick={onReset}>
          <RefreshCw size={15} /> Reset
        </button>
        <a className="btn btn-dark" href={api.planExportUrl} download>
          <Download size={15} /> Export plan (CSV)
        </a>
        {approvalAuthRequired && <ApproverKeyForm onSubmit={onApproverKey} />}
      </div>
    </header>
  );
}
