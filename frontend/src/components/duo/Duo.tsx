/**
 * Компоненты стиля Duo (раздел «Проекты», 01.12.2026). Классы — styles/duo.css.
 * Рабочий вид с анимациями в манере Duolingo (без игровых очков и лиг —
 * владелец). Новые страницы «Проектов» берут плитки, прогресс, переключатели
 * и счётчики отсюда, а не рисуют свои.
 */
import { useEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";
import clsx from "clsx";
import { avatarColor, initials } from "@/components/developers/devModel";

export type DuoTone = "green" | "blue" | "orange" | "red" | "purple";

const TONE_VAR: Record<DuoTone, string> = {
  green: "var(--duo-green)",
  blue: "var(--duo-blue)",
  orange: "var(--duo-orange)",
  red: "var(--duo-red)",
  purple: "var(--duo-purple)",
};

/** Порядковый номер для задержки анимации (--i в duo.css). */
export const stagger = (i: number): CSSProperties => ({ ["--i" as string]: Math.min(i, 12) });

function prefersReducedMotion(): boolean {
  return typeof window !== "undefined" && !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
}

/**
 * Число «набегает» к значению (как счётчик в Duolingo): с нуля при появлении,
 * от прежнего — при смене. Без анимации, если человек её отключил.
 */
export function DuoCount({ value, duration = 700 }: { value: number; duration?: number }) {
  const [shown, setShown] = useState(prefersReducedMotion() ? value : 0);
  // Что СЕЙЧАС на экране: новое значение посреди счёта продолжает с него, а не
  // прыгает к прежней цели (было: cleanup ставил старую цель как старт).
  const current = useRef(shown);
  useEffect(() => {
    if (prefersReducedMotion() || current.current === value) {
      current.current = value;
      setShown(value);
      return;
    }
    const start = performance.now();
    const a = current.current;
    let raf = 0;
    const tick = (t: number) => {
      const k = Math.min(1, (t - start) / duration);
      const eased = 1 - Math.pow(1 - k, 3);
      const v = Math.round(a + (value - a) * eased);
      current.current = v;
      setShown(v);
      if (k < 1) raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [value, duration]);
  return <span className="duo-num">{shown}</span>;
}

export function DuoPage({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={clsx("duo", className)}>{children}</div>;
}

export function DuoProgress({
  value,
  tone = "green",
  small,
  label,
  index = 0,
}: {
  value: number;
  tone?: DuoTone;
  small?: boolean;
  label?: string;
  /** Порядок на странице — прогресс-бары заполняются друг за другом. */
  index?: number;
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
      style={{ ["--duo-progress-color" as string]: TONE_VAR[tone], ...stagger(index) }}
    >
      <span style={{ width: `${v}%`, minWidth: v > 0 ? 10 : 0 }} />
    </div>
  );
}

export function DuoAvatar({ name, size = 44 }: { name: string; size?: number }) {
  return (
    <span
      className="duo-avatar"
      style={{ width: size, height: size, fontSize: Math.round(size * 0.36), background: avatarColor(name) }}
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
  index = 0,
}: {
  icon: ReactNode;
  tone: DuoTone;
  value: ReactNode;
  label: string;
  hint?: string;
  index?: number;
}) {
  return (
    <div className="duo-card duo-tile duo-pop" title={hint} style={stagger(index)}>
      <span
        className="duo-tile__icon"
        style={{ background: `var(--duo-${tone}-soft)`, color: `var(--duo-${tone}-text)` }}
      >
        {icon}
      </span>
      <div style={{ minWidth: 0 }}>
        <div className="duo-tile__value">{typeof value === "number" ? <DuoCount value={value} /> : value}</div>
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
