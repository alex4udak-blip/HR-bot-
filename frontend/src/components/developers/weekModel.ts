/**
 * Пятничный разговор с разработчиком (17.12.2026): правила показа недели.
 * Владелец: «нужно каждый день и в пятницу разговор с каждым».
 * Данные — GET /projects/developers/week (services/dev_daily.py).
 */
import type { DevWeekDay, WeekGoalResult } from "@/services/api/projects";
import { pluralRu } from "@/utils/plural";

export type DayTone = "good" | "warn" | "bad" | "none";

export const WEEKDAY_SHORT = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"];

export const RESULT_LABEL: Record<WeekGoalResult, string> = {
  done: "Сделано",
  partial: "Частично",
  missed: "Не сделано",
};

const MONTHS_GEN = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа",
  "сентября", "октября", "ноября", "декабря"];
const MONTHS_SHORT = ["янв", "фев", "мар", "апр", "мая", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"];

function parse(iso: string): Date {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(y, m - 1, d);
}

function iso(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

/** «14–18 декабря» или «29 дек – 2 янв» — рабочая неделя (пн–пт). */
export function weekRangeLabel(weekStart: string): string {
  const a = parse(weekStart);
  const b = new Date(a);
  b.setDate(a.getDate() + 4);
  if (a.getMonth() === b.getMonth()) return `${a.getDate()}–${b.getDate()} ${MONTHS_GEN[a.getMonth()]}`;
  return `${a.getDate()} ${MONTHS_SHORT[a.getMonth()]} – ${b.getDate()} ${MONTHS_SHORT[b.getMonth()]}`;
}

export function shiftWeek(weekStart: string, by: number): string {
  const d = parse(weekStart);
  d.setDate(d.getDate() + by * 7);
  return iso(d);
}

export function hasTrace(d: Pick<DevWeekDay, "report" | "tasks" | "commits">): boolean {
  return d.report || d.tasks > 0 || (d.commits ?? 0) > 0;
}

export interface DayView {
  /** Что обещал утром — или почему ответа нет. */
  plan: string;
  planMuted: boolean;
  /** Следы дня: отчёт, задачи, код. Пусто — день ещё не наступил. */
  chips: string[];
  tone: DayTone;
  hint: string;
}

const ASK_ERROR: Record<string, string> = {
  no_telegram: "Telegram не привязан",
  blocked: "не нажимал Start у бота",
  failed: "вопрос не доставлен",
};

export function dayView(d: DevWeekDay): DayView {
  if (!d.past) return { plan: "", planMuted: true, chips: [], tone: "none", hint: "день ещё не наступил" };
  let plan: string;
  let planMuted = true;
  if (d.plan) {
    plan = d.plan;
    planMuted = false;
  } else if (d.ask_error) {
    plan = ASK_ERROR[d.ask_error] || "вопрос не доставлен";
  } else if (!d.asked) {
    plan = "не спрашивали";
  } else {
    plan = "не ответил утром";
  }
  const chips: string[] = [];
  if (d.report) chips.push("отчёт ✓");
  else if (!d.today) chips.push("без отчёта");
  if (d.tasks) chips.push(`${d.tasks} ${pluralRu(d.tasks, "задача", "задачи", "задач")}`);
  if (d.commits) chips.push(`${d.commits} ${pluralRu(d.commits, "коммит", "коммита", "коммитов")}`);
  else if (d.commits === 0 && !d.today) chips.push("кода нет");

  const trace = hasTrace(d);
  let tone: DayTone;
  let hint: string;
  if (d.today) {
    tone = d.plan ? "good" : d.asked && !d.ask_error ? "warn" : "none";
    hint = "день ещё идёт — отчёт будет вечером";
  } else if (d.plan && !trace) {
    tone = "bad";
    hint = "обещал — следов нет: ни отчёта, ни закрытых задач, ни кода";
  } else if (!d.report || (!d.plan && d.asked && !d.ask_error)) {
    tone = "warn";
    hint = !d.report ? "вечернего отчёта не было" : "утром не ответил, что будет делать";
  } else {
    tone = "good";
    hint = "план и следы работы есть";
  }
  return { plan, planMuted, chips, tone, hint };
}

/** Сколько дней недели «в порядке» — для строки под именем. */
export function weekSummary(days: DevWeekDay[]): { good: number; total: number } {
  const closed = days.filter((d) => d.past && !d.today);
  return { good: closed.filter((d) => dayView(d).tone === "good").length, total: closed.length };
}
