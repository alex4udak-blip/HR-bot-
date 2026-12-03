/**
 * Чистая логика вкладки «Разработчики» (01.12.2026): уровни тепловой карты,
 * «когда был последний раз», поиск, подписи. Под тестами
 * (__tests__/devModel.test.ts). Игровой части (очки, серии, лига) нет —
 * владелец: «больше официальный рабочий».
 */
import type { Developer, DeveloperDay, DeveloperDiscipline, DeveloperProject, DisciplineStatus } from "@/services/api/projects";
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
export function dayWeight(d: Pick<DeveloperDay, "tasks_done" | "messages" | "reports" | "commits">): number {
  // Код — факт «работал», а не количество: 60 коммитов с ИИ-помощником день ярче не делают.
  return d.tasks_done * 3 + d.reports * 2 + (d.commits ? 2 : 0) + Math.min(d.messages, 10);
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
    d.commits && "код",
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

// ── «Дисциплина» (03.12.2026) ──────────────────────────────────────────────
// Владелец: «нам не надо много технических данных, больше про дисциплину и
// организованность». Каждый признак — одна строка: что видно и почему цвет.

export type DisciplineItem = {
  key: "rhythm" | "reports" | "tasks_code" | "hours" | "deploy";
  title: string;
  value: string;
  hint?: string;
  status: DisciplineStatus;
};

export const STATUS_TONE: Record<DisciplineStatus, "green" | "orange" | "red" | undefined> = {
  good: "green",
  warn: "orange",
  bad: "red",
  none: undefined,
};

const days = (n: number) => `${n} ${pluralRu(n, "день", "дня", "дней")}`;
const shortDay = (iso: string) =>
  new Date(`${iso.slice(0, 10)}T00:00:00`).toLocaleDateString("ru-RU", { day: "numeric", month: "short" });
const listDays = (list: string[]) => list.slice(0, 5).map(shortDay).join(", ") + (list.length > 5 ? "…" : "");
const pct = (part: number, all: number) => (all ? Math.round((part / all) * 100) : 0);

export function disciplineItems(d: DeveloperDiscipline, githubConnected: boolean): DisciplineItem[] {
  const noCode = !githubConnected ? "GitHub не подключён" : "GitHub не привязан к человеку";
  const r = d.rhythm;
  const rep = d.reports;
  const tc = d.tasks_code;
  const h = d.hours;
  const dep = d.deploy;

  const repParts: string[] = [];
  if (rep.work_without_report.length) repParts.push(`работал без отчёта — ${days(rep.work_without_report.length)}`);
  if (rep.report_without_work?.length) repParts.push(`отчёт без дела — ${days(rep.report_without_work.length)}`);
  const repHint = [
    rep.work_without_report.length ? `Без отчёта: ${listDays(rep.work_without_report)}` : "",
    rep.report_without_work?.length ? `Отчёт без кода и задач: ${listDays(rep.report_without_work)}` : "",
    rep.report_without_work === null ? "«Отчёт без дела» не считаем: код человека не виден" : "",
  ].filter(Boolean).join("; ");  // «нояб.» уже с точкой — «. » давало «нояб..»

  return [
    {
      key: "rhythm",
      title: "Ритм",
      status: r.status,
      value: r.workdays ? `работал ${r.active} из ${days(r.workdays)}` : "рабочих дней ещё не было",
      hint: r.workdays
        ? r.longest_gap
          ? `Самая длинная пауза — ${r.longest_gap} ${pluralRu(r.longest_gap, "рабочий день", "рабочих дня", "рабочих дней")} подряд`
          : "Без пауз"
        : undefined,
    },
    {
      key: "reports",
      title: "Отчёт и дело",
      status: rep.status,
      value: rep.status === "none" ? "нет ни отчётов, ни закрытых задач и кода" : repParts.length ? repParts.join(", ") : "сходится",
      hint: repHint || undefined,
    },
    {
      key: "tasks_code",
      title: "Задачи и код",
      status: tc.status,
      value:
        tc.status === "none"
          ? !d.code_known ? noCode : tc.checked ? "" : "нет закрытых задач в проектах с репозиторием"
          : tc.without_code
            ? `${tc.without_code} из ${tc.checked} закрыты без кода`
            : `у всех ${tc.checked} закрытых задач есть код`,
      hint: tc.examples.length
        ? "Закрыта, а коммитов в проекте за неделю до этого нет: " +
          tc.examples.map((t) => (t.key ? `${t.key} ${t.title}` : t.title)).join(" · ")
        : "Код ищем в репозиториях проекта за неделю до закрытия задачи",
    },
    {
      key: "hours",
      title: "Режим",
      status: h.status,
      value:
        h.status === "none"
          ? !d.code_known ? noCode : "мало коммитов, чтобы судить"
          : h.night || h.weekend
            ? `ночью ${pct(h.night, h.commits)}%, в выходные ${pct(h.weekend, h.commits)}%`
            : "в рабочее время",
      hint: "Ночь — с 23 до 6 по Москве. Это сигнал перегруза или планирования, а не нарушение",
    },
    {
      key: "deploy",
      title: "Выкатка",
      status: dep.status,
      value:
        dep.status === "none"
          ? !d.code_known ? noCode : "нет данных о деплоях проектов"
          : dep.worst_days <= 2 && dep.projects.every((p) => p.waiting_days <= 2)
            ? dep.projects.some((p) => p.commits) ? "код выкатывается вовремя" : "всё выкачено"
            : `код ждёт выкатки ${days(dep.worst_days)} · ${dep.projects[0].name}`,
      hint: "Код в основной ветке, а успешного деплоя Saturn после него ещё не было",
    },
  ];
}

/** Сколько признаков требуют внимания (жёлтые и красные). */
export function disciplineIssues(items: DisciplineItem[]): number {
  return items.filter((i) => i.status === "warn" || i.status === "bad").length;
}

/** «login:boris-gh» → «boris-gh», «email:a@b.c» → «a@b.c». */
export function identityLabel(key: string): string {
  return key.replace(/^(login|email):/, "");
}
