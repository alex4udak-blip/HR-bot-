import { describe, expect, it } from "vitest";
import type { Developer } from "@/services/api/projects";
import { agoLabel, dayTitle, dayWeight, deployState, heatCells, heatLevel, matchesSearch, parsePeriod, projectProgress } from "../devModel";

const dev = (p: Partial<Developer>): Developer =>
  ({
    user_id: 1, name: "Анна", telegram_username: null, telegram_linked: false,
    last_activity_at: null, last_message_at: null, active: true,
    totals: { tasks_done: 0, tasks_on_time: 0, tasks_open: 0, tasks_overdue: 0, messages: 0, project_messages: 0, reports: 0, reports_expected: 0, active_days: 0 },
    daily: [], projects: [], chats: [], ...p,
  }) as Developer;

describe("devModel", () => {
  it("период из адреса: только 7/30/90, мусор — 30", () => {
    expect(parsePeriod("7")).toBe(7);
    expect(parsePeriod("90")).toBe(90);
    expect(parsePeriod("45")).toBe(30);
    expect(parsePeriod(null)).toBe(30);
  });

  it("уровень клетки — относительно самого активного дня", () => {
    expect(heatLevel(0, 50)).toBe(0);
    expect(heatLevel(5, 50)).toBe(1);
    expect(heatLevel(20, 50)).toBe(2);
    expect(heatLevel(30, 50)).toBe(3);
    expect(heatLevel(50, 50)).toBe(4);
  });

  it("вес дня: задача > отчёт > сообщения, болтовня выше 10 не считается", () => {
    expect(dayWeight({ tasks_done: 1, reports: 1, messages: 50 })).toBe(3 + 2 + 10);
  });

  it("тепловая карта начинается с понедельника — до первого дня пустые клетки", () => {
    // 02.12.2026 — среда: перед ней два пустых места (пн, вт)
    const cells = heatCells([
      { date: "2026-12-02", tasks_done: 1, messages: 0, reports: 0 },
      { date: "2026-12-03", tasks_done: 0, messages: 0, reports: 0 },
    ]);
    expect(cells.slice(0, 2)).toEqual([null, null]);
    expect(cells[2]).toMatchObject({ date: "2026-12-02", level: 4 });
    expect(cells[3]).toMatchObject({ level: 0 });
  });

  it("«когда был»: часы, вчера, дни, недели, давно, ни разу", () => {
    const now = new Date("2026-12-01T15:00:00");
    expect(agoLabel(null, now)).toBe("ни разу");
    expect(agoLabel(new Date("2026-12-01T12:00:00").toISOString(), now)).toBe("3 часа назад");
    expect(agoLabel(new Date("2026-11-30T12:00:00").toISOString(), now)).toBe("вчера");
    expect(agoLabel(new Date("2026-11-26T12:00:00").toISOString(), now)).toBe("5 дней назад");
    expect(agoLabel(new Date("2026-11-10T12:00:00").toISOString(), now)).toBe("3 недели назад");
    expect(agoLabel(new Date("2026-08-01T12:00:00").toISOString(), now)).toBe("давно");
  });

  it("подсказка клетки перечисляет, что было за день", () => {
    expect(dayTitle({ date: "2026-11-30", tasks_done: 2, messages: 5, reports: 1 })).toMatch(/2 задачи · 5 сообщений · отчёт$/);
    expect(dayTitle({ date: "2026-11-29", tasks_done: 0, messages: 0, reports: 0 })).toMatch(/нет активности$/);
  });

  it("поиск: имя, ник с @ и без, проект", () => {
    const d = dev({ telegram_username: "anna_dev", projects: [{ name: "Saturn" } as Developer["projects"][number]] });
    expect(matchesSearch(d, "анн")).toBe(true);
    expect(matchesSearch(d, "@anna")).toBe(true);
    expect(matchesSearch(d, "satur")).toBe(true);
    expect(matchesSearch(d, "марс")).toBe(false);
  });

  it("прогресс проекта: закрыто / (закрыто + открыто)", () => {
    const p = { tasks_done: 3, tasks_open: 1 } as Developer["projects"][number];
    expect(projectProgress(p)).toBe(75);
    expect(projectProgress({ tasks_done: 0, tasks_open: 0 } as Developer["projects"][number])).toBe(0);
  });

  it("деплой: идёт или в очереди — не ошибка", () => {
    expect(deployState("finished")).toBe("ok");
    expect(deployState("failed")).toBe("failed");
    expect(deployState("in_progress")).toBe("running");
    expect(deployState("queued")).toBe("running");
    expect(deployState("cancelled-by-user")).toBe("other");
  });
});
