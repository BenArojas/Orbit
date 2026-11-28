import { Fragment, useId } from "react";
import { ChevronDown } from "lucide-react";
import "./workspaceControls.css";

type PickerGroup<T extends string> = {
  label?: string;
  items: readonly { value: T; label: string; disabled?: boolean }[];
};

export function Picker<T extends string>({ label, accessibleLabel, value, groups, onChange, disabled }: {
  label: string;
  disabled?: boolean;
  accessibleLabel?: string;
  value: T;
  groups: readonly PickerGroup<T>[];
  onChange: (value: T) => void;
}) {
  const id = useId();
  return <div className="workspace-picker">
    <label htmlFor={id}>{label}</label>
    <div className="workspace-picker-control">
      <select id={id} name={id} aria-label={accessibleLabel} value={value} disabled={disabled}
        onChange={(event) => onChange(event.target.value as T)}>
        {groups.map((group, index) => {
          const items = group.items.map((item) => <option key={item.value} value={item.value}
            disabled={item.disabled}>{item.label}</option>);
          return group.label ? <optgroup key={group.label} label={group.label}>{items}</optgroup>
            : <Fragment key={index}>{items}</Fragment>;
        })}
      </select>
      <ChevronDown aria-hidden="true" size={14} />
    </div>
  </div>;
}
