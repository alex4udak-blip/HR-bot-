/**
 * «Неделя» на странице «Разработчики» — карточки для пятничного разговора
 * (17.12.2026, владелец: «нужно каждый день и в пятницу разговор с каждым»).
 * По человеку: цель недели и её итог, пять дней «обещал утром → следы»,
 * вопросы к разговору и цель на следующую неделю. Пишется всё здесь же.
 */
import { useEffect, useState } from "react";
import { AlertTriangle, ChevronLeft, ChevronRight, Target } from "lucide-react";
import {
  getDevelopersWeek, setDeveloperWeekGoal, type DevWeekPerson, type DevWeekResponse, type WeekGoalResult,
} from "@/services/api/projects";
import { DuoAvatar, DuoPill, stagger } from "@/components/duo/Duo";
import { dayView, RESULT_LABEL, shiftWeek, weekRangeLabel, weekSummary, WEEKDAY_SHORT } from "./weekModel";

function errText(e: unknown): string {
  const d = (e as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
  return typeof d === "string" ? d : "Не сохранилось — попробуйте ещё раз";
}

function GoalEditor({ label, initial, placeholder, onSave }: {
  label: string; initial: string; placeholder: string; onSave: (v: string) => Promise<void>;
}) {
  const [value, setValue] = useState(initial);
  const [state, setState] = useState<"idle" | "saving" | "saved" | string>("idle");
  useEffect(() => { setValue(initial); }, [initial]);
  const dirty = value.trim() !== initial.trim();
  const save = async () => {
    setState("saving");
    try {
      await onSave(value.trim());
      setState("saved");
    } catch (e) {
      setState(errText(e));
    }
  };
  return (
    <div style={{ display: "grid", gap: 6 }}>
      <span className="duo-label">{label}</span>
      <textarea className="duo-input" rows={2} value={value} placeholder={placeholder} maxLength={2000}
        onChange={(e) => { setValue(e.target.value); setState("idle"); }}
        style={{ resize: "vertical", minHeight: 56, paddingTop: 8, lineHeight: 1.4 }} aria-label={label} />
      <div style={{ display: "flex", gap: 10, alignItems: "center" }}>
        <button type="button" className="duo-btn duo-btn--sm" disabled={!dirty || state === "saving"} onClick={save}>
          {state === "saving" ? "Сохраняю…" : "Сохранить"}
        </button>
        {state === "saved" && !dirty && <span style={{ fontSize: 12, color: "var(--duo-green-text)" }}>Сохранено</span>}
        {state !== "idle" && state !== "saving" && state !== "saved" && (
          <span style={{ fontSize: 12, color: "var(--duo-red-text)" }}>{state}</span>
        )}
      </div>
    </div>
  );
}

function PersonWeek({ p, weekStart, nextWeekStart, index, onChanged }: {
  p: DevWeekPerson; weekStart: string; nextWeekStart: string; index: number; onChanged: () => void;
}) {
  const [resultErr, setResultErr] = useState<string | null>(null);
  const summary = weekSummary(p.days);
  const setResult = async (r: WeekGoalResult) => {
    setResultErr(null);
    try {
      await setDeveloperWeekGoal(p.user_id, { week_start: weekStart, result: p.goal?.result === r ? null : r });
      onChanged();
    } catch (e) {
      setResultErr(errText(e));
    }
  };
  return (
    <article className="duo-card duo-card--pad duo-pop" style={stagger(index)} aria-label={`Неделя: ${p.name}`}>
      <div style={{ display: "flex", alignItems: "center", gap: 14, flexWrap: "wrap" }}>
        <DuoAvatar name={p.name} size={44} />
        <div style={{ flex: 1, minWidth: 0 }}>
          <h3 className="duo-h3">{p.name}</h3>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginTop: 4 }}>
            {summary.total > 0 && (
              <DuoPill tone={summary.good === summary.total ? "green" : summary.good * 2 >= summary.total ? "orange" : "red"}>
                в порядке {summary.good} из {summary.total} дн.
              </DuoPill>
            )}
            {p.overdue > 0 && <DuoPill tone="red">просрочено задач: {p.overdue}</DuoPill>}
            {!p.telegram_linked && (
              <DuoPill tone="red" title="Бот не может спросить план: у аккаунта нет Telegram">
                <AlertTriangle size={12} /> Telegram не привязан
              </DuoPill>
            )}
          </div>
        </div>
      </div>

      {/* Цель недели и итог */}
      <div style={{ marginTop: 16, display: "grid", gap: 8 }}>
        <span className="duo-label">Цель недели</span>
        <div style={{ display: "flex", gap: 8, alignItems: "flex-start", fontSize: 14, lineHeight: 1.45 }}>
          <Target size={16} style={{ flex: "none", marginTop: 2, color: "var(--duo-purple)" }} />
          {p.goal?.goal
            ? <span style={{ color: "var(--duo-text-strong)", whiteSpace: "pre-wrap" }}>{p.goal.goal}</span>
            : <span style={{ color: "var(--duo-faint)" }}>не ставили — договоритесь о цели на следующую неделю ниже</span>}
        </div>
        {p.goal?.goal && (
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }} role="group" aria-label="Итог цели">
            {(Object.keys(RESULT_LABEL) as WeekGoalResult[]).map((r) => {
              const on = p.goal?.result === r;
              const cls = !on ? "duo-btn--secondary" : r === "partial" ? "duo-btn--blue" : "";
              const red = on && r === "missed"
                ? { ["--duo-btn-bg" as string]: "var(--duo-red)", ["--duo-btn-shadow" as string]: "var(--duo-red-shadow)" }
                : undefined;
              return (
                <button key={r} type="button" aria-pressed={on} className={`duo-btn duo-btn--sm ${cls}`} style={red}
                  onClick={() => setResult(r)}>
                  {RESULT_LABEL[r]}
                </button>
              );
            })}
            {resultErr && <span style={{ fontSize: 12, color: "var(--duo-red-text)" }}>{resultErr}</span>}
          </div>
        )}
        {p.goal?.goal && (
          <GoalEditor label="Заметка к итогу" initial={p.goal?.result_note || ""}
            placeholder="Что показал, что не успел и почему"
            onSave={async (v) => { await setDeveloperWeekGoal(p.user_id, { week_start: weekStart, result_note: v }); onChanged(); }} />
        )}
      </div>

      {/* Дни */}
      <div style={{ marginTop: 16 }}>
        <span className="duo-label">Обещал утром → что осталось к вечеру</span>
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(140px, 1fr))", gap: 8, marginTop: 8 }}>
          {p.days.map((d) => {
            const v = dayView(d);
            return (
              <div key={d.date} title={v.hint} style={{
                border: "2px solid var(--duo-border)", borderRadius: 12, padding: "8px 10px",
                background: d.today ? "var(--duo-blue-soft)" : "var(--duo-surface)", opacity: d.past ? 1 : 0.5,
                display: "grid", gap: 6, alignContent: "start",
              }}>
                <div style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12, color: "var(--duo-muted)" }}>
                  <span className="duo-dot" data-s={v.tone} aria-label={v.hint} />
                  <b style={{ color: "var(--duo-text-strong)", fontWeight: 600 }}>{WEEKDAY_SHORT[d.weekday]}</b>
                  {Number(d.date.slice(8))}
                  {d.today && <span>· сегодня</span>}
                </div>
                {d.past && (
                  <div style={{
                    fontSize: 13, lineHeight: 1.35, whiteSpace: "pre-wrap", overflowWrap: "anywhere",
                    color: v.planMuted ? "var(--duo-faint)" : "var(--duo-text)",
                    display: "-webkit-box", WebkitLineClamp: 5, WebkitBoxOrient: "vertical", overflow: "hidden",
                  }}>
                    {v.plan}
                  </div>
                )}
                {v.chips.length > 0 && (
                  <div style={{ fontSize: 11, color: v.tone === "bad" ? "var(--duo-red-text)" : "var(--duo-muted)" }}>
                    {v.chips.join(" · ")}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </div>

      {/* Вопросы */}
      <div style={{ marginTop: 16 }}>
        <span className="duo-label">Вопросы к разговору</span>
        <ol style={{ margin: "8px 0 0", paddingLeft: 20, listStyle: "decimal", display: "grid", gap: 4, fontSize: 13, lineHeight: 1.45 }}>
          {p.questions.map((q) => <li key={q}>{q}</li>)}
        </ol>
      </div>

      <div style={{ marginTop: 16 }}>
        <GoalEditor label={`Цель на следующую неделю (${weekRangeLabel(nextWeekStart)})`}
          initial={p.next_goal?.goal || ""}
          placeholder="Что он покажет в следующую пятницу — результат, который можно увидеть"
          onSave={async (v) => { await setDeveloperWeekGoal(p.user_id, { week_start: nextWeekStart, goal: v }); onChanged(); }} />
      </div>
    </article>
  );
}

export function DevWeekView({ q }: { q: string }) {
  const [week, setWeek] = useState<string | undefined>(undefined);
  const [data, setData] = useState<DevWeekResponse | null>(null);
  const [error, setError] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    let alive = true;
    getDevelopersWeek(week)
      .then((d) => { if (alive) { setData(d); setError(false); } })
      .catch(() => { if (alive) setError(true); });
    return () => { alive = false; };
  }, [week, reloadKey]);

  const reload = () => setReloadKey((k) => k + 1);
  const needle = q.trim().toLowerCase();
  const people = (data?.developers || []).filter((p) => !needle || p.name.toLowerCase().includes(needle));
  const current = data?.week_start;

  return (
    <div>
      <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap", marginBottom: 16 }}>
        <button type="button" className="duo-btn duo-btn--secondary duo-btn--sm" aria-label="Предыдущая неделя"
          disabled={!current} onClick={() => current && setWeek(shiftWeek(current, -1))}>
          <ChevronLeft size={16} />
        </button>
        <span style={{ fontWeight: 600, color: "var(--duo-text-strong)", minWidth: 150, textAlign: "center" }}>
          {current ? weekRangeLabel(current) : "…"}
        </span>
        <button type="button" className="duo-btn duo-btn--secondary duo-btn--sm" aria-label="Следующая неделя"
          disabled={!current} onClick={() => current && setWeek(shiftWeek(current, 1))}>
          <ChevronRight size={16} />
        </button>
        {week && (
          <button type="button" className="duo-btn duo-btn--ghost duo-btn--sm" onClick={() => setWeek(undefined)}>
            Эта неделя
          </button>
        )}
        <span className="duo-sub" style={{ fontSize: 13, marginLeft: "auto" }}>
          Утром бот спрашивает «что сделаешь сегодня»; следы — вечерний отчёт, закрытые задачи
          {data?.code_known ? " и коммиты" : " (код не виден — нет GITHUB_TOKEN)"}
        </span>
      </div>
      {error && (
        <div className="duo-card duo-card--pad" style={{ borderColor: "var(--duo-red)" }}>
          <h2 className="duo-h3" style={{ color: "var(--duo-red-text)" }}>Не удалось загрузить неделю</h2>
          <p className="duo-sub">Обновите страницу.</p>
        </div>
      )}
      {!data && !error && <div className="duo-card" style={{ height: 320, background: "var(--duo-surface-2)" }} aria-busy="true" />}
      {data && people.length === 0 && <div className="duo-card duo-card--pad duo-sub">Никого нет</div>}
      <div style={{ display: "grid", gap: 16 }}>
        {data && people.map((p, i) => (
          <PersonWeek key={`${data.week_start}-${p.user_id}`} p={p} index={i} weekStart={data.week_start}
            nextWeekStart={data.next_week_start} onChanged={reload} />
        ))}
      </div>
    </div>
  );
}
