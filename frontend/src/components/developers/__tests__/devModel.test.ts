import { describe, expect, it } from "vitest";
import type { Developer } from "@/services/api/projects";
import { agoLabel, dayTitle, dayWeight, disciplineIssues, durationLabel, disciplineItems, identityLabel, heatCells, heatLevel, matchesSearch, parsePeriod, projectProgress, shipLine } from "../devModel";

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

  it("проект: итог «код → прод», а не число деплоев", () => {
    const now = new Date("2026-12-03T12:00:00Z");
    expect(shipLine({ state: "broken", since: "2026-12-03T07:00:00Z", message: "fix" }, now))
      .toMatchObject({ tone: "red", text: "сборка сломана · 5 ч" });
    expect(shipLine({ state: "waiting", since: "2026-12-01T10:00:00Z" }, now))
      .toMatchObject({ tone: "orange", text: "код ждёт выкатки · 2 дня" });
    expect(shipLine({ state: "waiting", since: "2026-12-03T09:00:00Z" }, now).tone).toBe("muted");   // 3 ч — норма
    expect(shipLine({ state: "running" }, now).tone).toBe("blue");
    expect(shipLine({ state: "ok", last_ok_at: "2026-12-02T12:00:00Z", trigger: "manual", by: "Пётр" }, now).text)
      .toBe("выкачено · вчера, вручную — Пётр");
    expect(shipLine({ state: "ok", last_ok_at: "2026-12-02T12:00:00Z", trigger: "webhook" }, now).text).toBe("выкачено · вчера");
    expect(shipLine({ state: "none", unavailable: true }, now).text).toMatch(/не ответил/);
    expect(durationLabel("2026-12-03T11:40:00Z", now)).toBe("меньше часа");
  });

  it("код в дне — факт, а не количество: 60 коммитов не ярче одного", () => {
    const day = { tasks_done: 0, reports: 0, messages: 0 };
    expect(dayWeight({ ...day, commits: 1 })).toBe(dayWeight({ ...day, commits: 60 }));
    expect(dayTitle({ date: "2026-11-30", ...day, commits: 3 })).toMatch(/код$/);
  });

  const discipline = {
    code_known: true,
    rhythm: { workdays: 20, active: 14, longest_gap: 4, status: "warn" as const },
    reports: { work_without_report: ["2026-11-03", "2026-11-04"], report_without_work: [], reports: 12, code_known: true, status: "warn" as const },
    tasks_code: {
      checked: 9, without_code: 2, status: "bad" as const,
      examples: [{ id: 1, title: "Логин", project_id: 1, project_name: "Enceladus", key: "ENC-12", completed_at: "2026-11-10T10:00:00" }],
    },
    hours: { commits: 40, night: 8, weekend: 2, status: "warn" as const },
    deploy: {
      projects: [{ project_id: 1, name: "Enceladus", commits: 3, waiting_days: 6 }], worst_days: 6,
      broken: [], broken_now: false, status: "warn" as const,
    },
  };

  it("дисциплина: признаки словами и число замечаний", () => {
    const items = disciplineItems(discipline, true);
    const by = Object.fromEntries(items.map((i) => [i.key, i]));
    expect(by.rhythm.value).toBe("работал 14 из 20 дней");
    expect(by.rhythm.hint).toBe("Самая длинная пауза — 4 рабочих дня подряд");
    expect(by.reports.value).toBe("работал без отчёта — 2 дня");
    expect(by.tasks_code.value).toBe("2 из 9 закрыты без кода");
    expect(by.tasks_code.hint).toContain("ENC-12 Логин");
    expect(by.hours.value).toBe("ночью 20%, в выходные 5%");
    expect(by.deploy.value).toBe("код ждёт выкатки 6 дней · Enceladus");
    expect(disciplineIssues(items)).toBe(5);
  });

  it("без видимого кода «Ритм» не выдаёт пустые дни за прогул", () => {
    const items = disciplineItems({ ...discipline, code_known: false,
      rhythm: { workdays: 4, active: 0, longest_gap: 4, status: "none", code_known: false } }, false);
    const r = items.find((i) => i.key === "rhythm")!;
    expect(r.status).toBe("none");
    expect(r.value).toBe("без кода — дело в чатах и задачах 0 из 4 дней");
    expect(r.hint).toContain("GitHub не подключён");
  });

  it("выкатка: сломанная сборка важнее ожидания", () => {
    const left = { project_id: 1, name: "Enceladus", hours: 30, open: false, start: "2026-11-20T10:00:00" };
    const item = (deploy: Partial<typeof discipline.deploy>) =>
      disciplineItems({ ...discipline, deploy: { ...discipline.deploy, ...deploy } }, true).find((i) => i.key === "deploy")!;
    expect(item({ broken: [left] }).value).toBe("сломанная сборка висела 30 ч · Enceladus");
    expect(item({ broken: [left] }).hint).toContain("Ещё код ждёт выкатки 6 дней");
    expect(item({ broken: [{ ...left, open: true, hours: 75 }], broken_now: true }).value)
      .toBe("сборка сломана уже 3 дня · Enceladus");
    expect(item({ broken: [left, left] }).value).toBe("2 раза сборка висела сломанной дольше суток");
    expect(item({ projects: [], worst_days: 0, status: "good" }).value).toBe("всё выкачено вовремя");
  });

  it("дисциплина без GitHub — «не подключён», а не зелёный ноль", () => {
    const none = { status: "none" as const };
    const items = disciplineItems({
      ...discipline,
      code_known: false,
      tasks_code: { ...discipline.tasks_code, ...none, checked: 0, without_code: 0, examples: [] },
      hours: { commits: 0, night: 0, weekend: 0, ...none },
      deploy: { projects: [], worst_days: 0, broken: [], broken_now: false, ...none },
    }, false);
    const by = Object.fromEntries(items.map((i) => [i.key, i]));
    expect(by.tasks_code.value).toBe("GitHub не подключён");
    expect(by.hours.value).toBe("GitHub не подключён");
    expect(identityLabel("login:boris-gh")).toBe("boris-gh");
  });
});
