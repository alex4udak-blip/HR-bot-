/**
 * Компоненты стиля Duo (раздел «Проекты», 01.12.2026). Классы — styles/duo.css.
 * Новые страницы «Проектов» берут кнопки, плитки, прогресс и переключатели
 * отсюда, а не рисуют свои.
 */
import type { ReactNode } from "react";
import clsx from "clsx";
import { avatarColor, initials } from "@/components/developers/devModel";

export type DuoTone = "green" | "blue" | "orange" | "red" | "yellow" | "purple";

const TONE_VAR: Record<DuoTone, string> = {
  green: "var(--duo-green)",
  blue: "var(--duo-blue)",
  orange: "var(--duo-orange)",
  red: "var(--duo-red)",
  yellow: "var(--duo-yellow)",
  purple: "var(--duo-purple)",
};

export function DuoPage({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={clsx("duo", className)}>{children}</div>;
}

export function DuoProgress({
  value,
  tone = "green",
  small,
  label,
}: {
  value: number;
  tone?: DuoTone;
  small?: boolean;
  label?: string;
}) {
  const v = Math.max(0, Math.min(100, Math.round(value)));
  return (
    <div
      className={clsx("duo-progress", small && "duo-progress--sm")}
      role="progressbar"
      aria-valuenow={v}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-label={label}
      style={{ ["--duo-progress-color" as string]: TONE_VAR[tone] }}
    >
      <span style={{ width: `${v}%`, minWidth: v > 0 ? 14 : 0 }} />
    </div>
  );
}

export function DuoAvatar({ name, size = 44 }: { name: string; size?: number }) {
  return (
    <span
      className="duo-avatar"
      style={{ width: size, height: size, fontSize: Math.round(size * 0.38), background: avatarColor(name) }}
      aria-hidden
    >
      {initials(name)}
    </span>
  );
}

export function DuoTile({
  icon,
  tone,
  value,
  label,
  hint,
}: {
  icon: ReactNode;
  tone: DuoTone;
  value: ReactNode;
  label: string;
  hint?: string;
}) {
  return (
    <div className="duo-card duo-tile" title={hint}>
      <span
        className="duo-tile__icon"
        style={{ background: `var(--duo-${tone}-soft)`, color: `var(--duo-${tone}-text)` }}
      >
        {icon}
      </span>
      <div style={{ minWidth: 0 }}>
        <div className="duo-tile__value duo-num">{value}</div>
        <div className="duo-tile__label">{label}</div>
      </div>
    </div>
  );
}

export function DuoSeg<T extends string | number>({
  value,
  options,
  onChange,
  ariaLabel,
}: {
  value: T;
  options: Array<{ value: T; label: string }>;
  onChange: (v: T) => void;
  ariaLabel: string;
}) {
  return (
    <div className="duo-seg" role="group" aria-label={ariaLabel}>
      {options.map((o) => (
        <button
          key={String(o.value)}
          type="button"
          aria-pressed={o.value === value}
          onClick={() => onChange(o.value)}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function DuoPill({ tone, children, title }: { tone?: DuoTone; children: ReactNode; title?: string }) {
  return (
    <span className={clsx("duo-pill", tone && `duo-pill--${tone}`)} title={title}>
      {children}
    </span>
  );
}
