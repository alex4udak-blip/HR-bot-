/**
 * Чистая логика вкладки «Разработчики» (01.12.2026): уровни тепловой карты,
 * «когда был последний раз», лига недели, подписи. Под тестами
 * (__tests__/devModel.test.ts). Очки и серии считает сервер
 * (services/developer_activity.py) — здесь их не пересчитываем.
 */
import type { Developer, DeveloperDay, DeveloperProject } from "@/services/api/projects";
import { pluralRu } from "@/utils/plural";

export const PERIODS = [7, 30, 90] as const;
export type Period = (typeof PERIODS)[number];

export function parsePeriod(raw: string | null): Period {
  const n = Number(raw);
  return (PERIODS as readonly number[]).includes(n) ? (n as Period) : 30;
}

/** Уровень клетки 0–4 по очкам дня относительно самого активного дня человека. */
export function heatLevel(xp: number, maxXp: number): 0 | 1 | 2 | 3 | 4 {
  if (xp <= 0 || maxXp <= 0) return 0;
  const r = xp / maxXp;
  if (r > 0.75) return 4;
  if (r > 0.5) return 3;
  if (r > 0.25) return 2;
  return 1;
}

/**
 * Клетки тепловой карты колонками по неделям (пн…вс), как на GitHub/Duolingo:
 * дни до первого понедельника — пустые клетки, чтобы строки совпадали с днями недели.
 */
export function heatCells(daily: DeveloperDay[]): Array<{ date: string; level: number; xp: number } | null> {
  if (!daily.length) return [];
  const maxXp = Math.max(...daily.map((d) => d.xp));
  const first = new Date(`${daily[0].date}T00:00:00`);
  const lead = (first.getDay() + 6) % 7; // пн = 0
  const cells: Array<{ date: string; level: number; xp: number } | null> = Array(lead).fill(null);
  for (const d of daily) cells.push({ date: d.date, level: heatLevel(d.xp, maxXp), xp: d.xp });
  return cells;
}

/** «сегодня», «вчера», «3 дня назад», «2 недели назад», «давно». */
export function agoLabel(iso: string | null, now: Date = new Date()): string {
  if (!iso) return "ни разу";
  const at = new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(iso) ? iso : `${iso}Z`);
  const days = Math.floor((startOfDay(now).getTime() - startOfDay(at).getTime()) / 86_400_000);
  if (days <= 0) {
    const hours = Math.floor((now.getTime() - at.getTime()) / 3_600_000);
    if (hours < 1) return "только что";
    return `${hours} ${pluralRu(hours, "час", "часа", "часов")} назад`;
  }
  if (days === 1) return "вчера";
  if (days < 14) return `${days} ${pluralRu(days, "день", "дня", "дней")} назад`;
  if (days < 60) {
    const w = Math.floor(days / 7);
    return `${w} ${pluralRu(w, "неделю", "недели", "недель")} назад`;
  }
  return "давно";
}

function startOfDay(d: Date): Date {
  return new Date(d.getFullYear(), d.getMonth(), d.getDate());
}

/** Лига недели: по очкам недели, при равенстве — по серии, потом по имени. */
export function leagueOrder(devs: Developer[]): Developer[] {
  return [...devs].sort(
    (a, b) =>
      b.xp.week - a.xp.week ||
      b.streak.current - a.streak.current ||
      a.name.localeCompare(b.name, "ru"),
  );
}

/** Доля закрытых задач проекта у человека: закрыто за период / (закрыто + открыто). */
export function projectProgress(p: DeveloperProject): number {
  const total = p.tasks_done + p.tasks_open;
  return total ? Math.round((p.tasks_done / total) * 100) : 0;
}

export const ROLE_LABEL: Record<string, string> = {
  developer: "Разработчик",
  manager: "Менеджер",
  reviewer: "Ревьюер",
  observer: "Наблюдатель",
};

/** Цвет аватара — стабильно по имени, из палитры Duo. */
const AVATAR_COLORS = ["#58cc02", "#1cb0f6", "#ff9600", "#ce82ff", "#ff4b4b", "#2b70c9", "#00cd9c", "#ffc800"];
export function avatarColor(name: string): string {
  let h = 0;
  for (const ch of name) h = (h * 31 + ch.charCodeAt(0)) >>> 0;
  return AVATAR_COLORS[h % AVATAR_COLORS.length];
}

export function initials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  return ((parts[0]?.[0] || "") + (parts[1]?.[0] || "")).toUpperCase() || "?";
}

export function matchesSearch(dev: Developer, q: string): boolean {
  const s = q.trim().toLowerCase();
  if (!s) return true;
  return (
    dev.name.toLowerCase().includes(s) ||
    (dev.telegram_username || "").toLowerCase().includes(s.replace(/^@/, "")) ||
    dev.projects.some((p) => p.name.toLowerCase().includes(s))
  );
}
