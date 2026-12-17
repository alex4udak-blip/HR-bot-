import { describe, expect, it } from "vitest";
import type { DevWeekDay } from "@/services/api/projects";
import { dayView, shiftWeek, weekRangeLabel, weekSummary } from "../weekModel";

const day = (over: Partial<DevWeekDay>): DevWeekDay => ({
  date: "2026-12-15", weekday: 1, past: true, today: false, plan: null, ask_error: null, asked: true,
  report: false, tasks: 0, commits: null, ...over,
});

describe("неделя разработчика для пятничного разговора", () => {
  it("подписывает неделю и листает её", () => {
    expect(weekRangeLabel("2026-12-14")).toBe("14–18 декабря");
    expect(weekRangeLabel("2026-12-28")).toBe("28 дек – 1 янв");
    expect(shiftWeek("2026-12-28", 1)).toBe("2027-01-04");
    expect(shiftWeek("2026-12-14", -1)).toBe("2026-12-07");
  });

  it("обещал — следов нет: красный день", () => {
    const v = dayView(day({ plan: "вёрстка корзины" }));
    expect(v.tone).toBe("bad");
    expect(v.plan).toBe("вёрстка корзины");
    expect(v.chips).toEqual(["без отчёта"]);
  });

  it("план и следы — зелёный, код считается, только когда виден", () => {
    const v = dayView(day({ plan: "оплата", report: true, tasks: 1, commits: 3 }));
    expect(v.tone).toBe("good");
    expect(v.chips).toEqual(["отчёт ✓", "1 задача", "3 коммита"]);
    expect(dayView(day({ plan: "x", report: true, commits: 0 })).chips).toContain("кода нет");
    expect(dayView(day({ plan: "x", report: true, commits: null })).chips).toEqual(["отчёт ✓"]);
  });

  it("почему плана нет — пишем причину, а не пустоту", () => {
    expect(dayView(day({})).plan).toBe("не ответил утром");
    expect(dayView(day({})).tone).toBe("warn");
    expect(dayView(day({ ask_error: "blocked", asked: true })).plan).toBe("не нажимал Start у бота");
    expect(dayView(day({ asked: false, report: true })).plan).toBe("не спрашивали");
    expect(dayView(day({ asked: false, report: true })).tone).toBe("good");
  });

  it("сегодня отчёт не требуем, будущие дни пустые", () => {
    const t = dayView(day({ today: true, plan: "тесты" }));
    expect(t.tone).toBe("good");
    expect(t.chips).toEqual([]);
    expect(dayView(day({ past: false })).tone).toBe("none");
  });

  it("итог недели считает только закрытые дни", () => {
    const days = [
      day({ plan: "a", report: true }),
      day({ plan: "b" }),
      day({ today: true, plan: "c" }),
      day({ past: false }),
    ];
    expect(weekSummary(days)).toEqual({ good: 1, total: 2 });
  });
});
