// Small building blocks in the design's visual language: buttons, segmented groups, switches, search
// fields, spinners, eyebrow labels, empty and error states. Tooltips use data-tip (see shell/Tooltip).

import { forwardRef, type ButtonHTMLAttributes, type InputHTMLAttributes, type ReactNode } from "react";
import type { FriendlyError } from "../utils/errors";
import { Icon, type IconName } from "./Icon";

type Variant = "primary" | "secondary" | "ghost" | "ai" | "inverse" | "danger";

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant;
  size?: "sm" | "md" | "lg" | "xl";
  icon?: IconName;
  iconRight?: IconName;
  busy?: boolean;
  tip?: string;
}

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  { variant = "secondary", size = "md", icon, iconRight, busy = false, tip, className = "", children, type = "button", ...rest }, ref) {
  return (
    <button ref={ref} type={type} data-tip={tip} className={`btn btn--${variant} btn--${size} ${className}`} {...rest}>
      {busy ? <Spinner size={12} /> : icon ? <Icon name={icon} size={size === "sm" ? 13 : size === "xl" ? 16 : 15} /> : null}
      {children}
      {iconRight && <Icon name={iconRight} size={size === "sm" ? 12 : 15} />}
    </button>
  );
});

interface IconButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  icon: IconName;
  label: string;
  size?: number;
  iconSize?: number;
  tip?: string;
}

export const IconButton = forwardRef<HTMLButtonElement, IconButtonProps>(function IconButton(
  { icon, label, size = 26, iconSize = 13, tip, className = "", type = "button", style, ...rest }, ref) {
  return (
    <button ref={ref} type={type} aria-label={label} data-tip={tip} className={`icon-btn ${className}`}
            style={{ width: size, height: size, ...style }} {...rest}>
      <Icon name={icon} size={iconSize} />
    </button>
  );
});

export function Spinner({ size = 14, className = "" }: { size?: number; className?: string }) {
  return <span className={`spinner ${className}`} style={{ width: size, height: size }} aria-hidden="true" />;
}

export function Eyebrow({ children, className = "", color }: { children: ReactNode; className?: string; color?: string }) {
  return <div className={`eyebrow ${className}`} style={color ? { color } : undefined}>{children}</div>;
}

export function Kbd({ children }: { children: ReactNode }) {
  return <span className="kbd">{children}</span>;
}

export interface SegmentOption<T extends string> {
  value: T;
  label: ReactNode;
  count?: number | string;
}

export function Segmented<T extends string>({ options, value, onChange, label, size = "md", className = "" }: {
  options: Array<SegmentOption<T>>; value: T; onChange: (value: T) => void; label: string; size?: "sm" | "md"; className?: string;
}) {
  return (
    <div role="group" aria-label={label} className={`seg seg--${size} ${className}`}>
      {options.map((option) => (
        <button key={option.value} type="button" aria-pressed={option.value === value} className="seg__btn"
                onClick={() => onChange(option.value)}>
          {option.label}
          {option.count !== undefined && <span className="seg__n">{option.count}</span>}
        </button>
      ))}
    </div>
  );
}

export function Switch({ checked, onChange, label }: { checked: boolean; onChange: (checked: boolean) => void; label: string }) {
  return (
    <button type="button" role="switch" aria-checked={checked} aria-label={label} className="switch" onClick={() => onChange(!checked)}>
      <span className="switch__knob" />
    </button>
  );
}

interface SearchFieldProps extends Omit<InputHTMLAttributes<HTMLInputElement>, "onChange" | "size"> {
  value: string;
  onChange: (value: string) => void;
  icon?: IconName;
  iconColor?: string;
  mono?: boolean;
  trailing?: ReactNode;
  className?: string;
  size?: "sm" | "md" | "lg";
}

export const SearchField = forwardRef<HTMLInputElement, SearchFieldProps>(function SearchField(
  { value, onChange, icon = "search", iconColor, mono = false, trailing, className = "", size = "md", ...rest }, ref) {
  return (
    <div className={`field field--${size} ${className}`}>
      <Icon name={icon} size={size === "sm" ? 13 : 14} style={{ color: iconColor ?? "var(--t7)", flex: "none" }} />
      <input ref={ref} value={value} onChange={(event) => onChange(event.target.value)} autoComplete="off" spellCheck={false}
             className={mono ? "field__input mono" : "field__input"} {...rest} />
      {trailing}
    </div>
  );
});

export function EmptyState({ icon, title, children, action, tone = "neutral", round = false, className = "" }: {
  icon: IconName; title: ReactNode; children?: ReactNode; action?: ReactNode; tone?: "neutral" | "cyan" | "violet" | "blue";
  round?: boolean; className?: string;
}) {
  return (
    <div className={`empty ${className}`}>
      <span className={`empty__icon empty__icon--${tone} ${round ? "is-round" : ""}`}><Icon name={icon} size={20} /></span>
      <div className="empty__title">{title}</div>
      {children && <div className="empty__body">{children}</div>}
      {action}
    </div>
  );
}

/** A backend or network error, explained: the title, the backend's reason, what to do. */
export function ErrorPanel({ error, onRetry, compact = false, className = "" }: {
  error: FriendlyError; onRetry?: () => void; compact?: boolean; className?: string;
}) {
  return (
    <div role="alert" className={`error-panel ${compact ? "error-panel--compact" : ""} ${className}`}>
      <span className="error-panel__icon"><Icon name="error" size={compact ? 15 : 18} /></span>
      <div className="error-panel__text">
        <div className="error-panel__title">{error.title}</div>
        <div className="error-panel__reason">{error.reason}</div>
        {error.hint && <div className="error-panel__hint">{error.hint}</div>}
        <code className="error-panel__code">{error.code}</code>
      </div>
      {onRetry && error.retryable && <Button variant="inverse" size="sm" icon="refresh" onClick={onRetry}>Retry</Button>}
    </div>
  );
}

export function Loading({ label }: { label: string }) {
  return (
    <div className="loading" role="status">
      <Spinner size={16} />
      {label}
    </div>
  );
}

/** A notice strip (amber warning, cyan info). */
export function Notice({ tone = "info", icon, children, className = "" }: {
  tone?: "info" | "warn"; icon?: IconName; children: ReactNode; className?: string;
}) {
  return (
    <div className={`notice notice--${tone} ${className}`}>
      <Icon name={icon ?? (tone === "warn" ? "alert" : "info")} size={14} style={{ flex: "none", marginTop: 1 }} />
      <div>{children}</div>
    </div>
  );
}
