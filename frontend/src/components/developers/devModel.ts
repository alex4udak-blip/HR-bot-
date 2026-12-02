/**
 * Чистая логика вкладки «Разработчики» (01.12.2026): уровни тепловой карты,
 * «когда был последний раз», поиск, подписи. Под тестами
 * (__tests__/devModel.test.ts). Игровой части (очки, серии, лига) нет —
 * владелец: «больше официальный рабочий».
 */
import type { Developer, DeveloperDay, DeveloperProject } from "@/services/api/projects";
import { pluralRu } from "@/utils/plural";

export const PERIODS = [7, 30, 90] as const;
export type Period = (typeof PERIODS)[number];

export function parsePeriod(raw: string | null): Period {
  const n = Number(raw);
  return (PERIODS as readonly number[]).includes(n) ? (n as Period) : 30;
}

/**
 * Насколько насыщенный день — только для цвета клетки, наружу не показывается.
 * Задача весит больше отчёта, отчёт — больше сообщений; болтовня выше десяти
 * сообщений день «ярче» не делает.
 */
export function dayWeight(d: Pick<DeveloperDay, "tasks_done" | "messages" | "reports">): number {
  return d.tasks_done * 3 + d.reports * 2 + Math.min(d.messages, 10);
}

/** Уровень клетки 0–4 относительно самого насыщенного дня человека. */
export function heatLevel(weight: number, maxWeight: number): 0 | 1 | 2 | 3 | 4 {
  if (weight <= 0 || maxWeight <= 0) return 0;
  const r = weight / maxWeight;
  if (r > 0.75) return 4;
  if (r > 0.5) return 3;
  if (r > 0.25) return 2;
  return 1;
}

export type HeatCell = { date: string; level: number; day: DeveloperDay } | null;

/**
 * Клетки тепловой карты колонками по неделям (пн…вс): дни до первого
 * понедельника — пустые клетки, чтобы строки совпадали с днями недели.
 */
export function heatCells(daily: DeveloperDay[]): HeatCell[] {
  if (!daily.length) return [];
  const maxW = Math.max(...daily.map(dayWeight));
  const first = new Date(`${daily[0].date}T00:00:00`);
  const lead = (first.getDay() + 6) % 7; // пн = 0
  const cells: HeatCell[] = Array(lead).fill(null);
  for (const d of daily) cells.push({ date: d.date, level: heatLevel(dayWeight(d), maxW), day: d });
  return cells;
}

/** Подсказка клетки: «пн, 30 ноября: 2 задачи · 5 сообщений · отчёт». */
export function dayTitle(d: DeveloperDay): string {
  const when = new Date(`${d.date}T00:00:00`).toLocaleDateString("ru-RU", { weekday: "short", day: "numeric", month: "long" });
  const parts = [
    d.tasks_done && `${d.tasks_done} ${pluralRu(d.tasks_done, "задача", "задачи", "задач")}`,
    d.messages && `${d.messages} ${pluralRu(d.messages, "сообщение", "сообщения", "сообщений")}`,
    d.reports && "отчёт",
  ].filter(Boolean);
  return `${when}: ${parts.length ? parts.join(" · ") : "нет активности"}`;
}

/** «только что», «3 часа назад», «вчера», «3 дня назад», «2 недели назад», «давно». */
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

/** Доля закрытых задач проекта у человека: закрыто за период / (закрыто + открыто). */
export function projectProgress(p: DeveloperProject): number {
  const total = p.tasks_done + p.tasks_open;
  return total ? Math.round((p.tasks_done / total) * 100) : 0;
}

/** Статус деплоя Saturn (Coolify): finished, failed, in_progress, queued, cancelled-by-user. */
export function deployState(status: string | null): "ok" | "failed" | "running" | "other" {
  if (status === "finished" || status === "success") return "ok";
  if (status === "failed" || status === "error") return "failed";
  if (status === "in_progress" || status === "queued") return "running";
  return "other";
}

export const ROLE_LABEL: Record<string, string> = {
  developer: "Разработчик",
  manager: "Менеджер",
  reviewer: "Ревьюер",
  observer: "Наблюдатель",
};

/** Цвет аватара — стабильно по имени, из спокойной палитры. */
const AVATAR_COLORS = ["#4f9d2d", "#1d8fd1", "#d98a1c", "#8b5fc7", "#d2524f", "#2b70c9", "#16947a", "#b8901a"];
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
