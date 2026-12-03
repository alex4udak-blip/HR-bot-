import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import {
  AlertTriangle, CheckCircle2, ChevronDown, CircleDot, Loader2, MessageCircle, MinusCircle, Rocket, ScrollText, XCircle,
} from "lucide-react";
import type { Developer, DeveloperProject, GithubAuthor } from "@/services/api/projects";
import { DuoAvatar, DuoCount, DuoPill, DuoProgress, stagger } from "@/components/duo/Duo";
import { pluralRu } from "@/utils/plural";
import {
  agoLabel, dayTitle, deployState, disciplineIssues, disciplineItems, heatCells, projectProgress, ROLE_LABEL,
  type DisciplineItem,
} from "./devModel";
import { GithubLink } from "./GithubLink";

export type GithubContext = { connected: boolean; canLink: boolean; unmatched: GithubAuthor[]; onChanged: () => void };

function Stat({ icon, value, label, tone }: { icon: ReactNode; value: ReactNode; label: string; tone: string }) {
  return (
    <div style={{ display: "flex", alignItems: "flex-start", gap: 10, minWidth: 0 }}>
      <span style={{ color: `var(--duo-${tone})`, display: "inline-flex", marginTop: 2 }}>{icon}</span>
      <div style={{ minWidth: 0 }}>
        <div style={{ fontSize: 20, fontWeight: 600, color: "var(--duo-text-strong)", lineHeight: 1.1 }}>{value}</div>
        <div style={{ fontSize: 12, color: "var(--duo-muted)", marginTop: 3, lineHeight: 1.3 }}>{label}</div>
      </div>
    </div>
  );
}

function DeployLine({ p }: { p: DeveloperProject }) {
  if (!p.deploys) {
    return <span style={{ fontSize: 12, color: "var(--duo-faint)" }}>Saturn: проект не связан</span>;
  }
  const d = p.deploys;
  if (d.unavailable) {
    return <span style={{ fontSize: 12, color: "var(--duo-faint)" }}>Saturn не ответил — деплои не загрузились</span>;
  }
  // Идущий или стоящий в очереди деплой — не ошибка (раньше рисовался красным крестиком).
  const state = deployState(d.last_status);
  return (
    <span style={{ fontSize: 12, color: "var(--duo-muted)", display: "inline-flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}
      title={d.last_message ? `Последний деплой: ${d.last_message}` : undefined}>
      <Rocket size={14} style={{ color: "var(--duo-purple)" }} />
      {d.count} {pluralRu(d.count, "деплой", "деплоя", "деплоев")} за период
      {d.failed > 0 && <span style={{ color: "var(--duo-red-text)" }}>· {d.failed} с ошибкой</span>}
      {d.last_at && (
        <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
          · последний
          {state === "ok" && <CheckCircle2 size={13} style={{ color: "var(--duo-green)" }} aria-label="успешно" />}
          {state === "failed" && <XCircle size={13} style={{ color: "var(--duo-red)" }} aria-label="с ошибкой" />}
          {state === "running" && <Loader2 size={13} style={{ color: "var(--duo-blue)" }} aria-label="идёт" />}
          {state === "other" && <MinusCircle size={13} style={{ color: "var(--duo-faint)" }} aria-label={d.last_status || ""} />}
          {agoLabel(d.last_at)}
        </span>
      )}
    </span>
  );
}

/** «Дисциплина»: строка на признак; пояснение видно сразу только у жёлтых и красных. */
function DisciplineBlock({ items }: { items: DisciplineItem[] }) {
  const issues = disciplineIssues(items);
  return (
    <div style={{ marginTop: 18 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", marginBottom: 8 }}>
        <span className="duo-label">Дисциплина</span>
        <span style={{ fontSize: 12, color: issues ? "var(--duo-orange-text)" : "var(--duo-green-text)" }}>
          {issues ? `${issues} ${pluralRu(issues, "замечание", "замечания", "замечаний")}` : "без замечаний"}
        </span>
      </div>
      <ul style={{ listStyle: "none", margin: 0, padding: 0, display: "grid", gap: 8 }}>
        {items.map((it) => {
          const loud = it.status === "warn" || it.status === "bad";
          return (
            <li key={it.key} title={loud ? undefined : it.hint}
              style={{ display: "grid", gridTemplateColumns: "10px minmax(0, 1fr)", gap: 10, alignItems: "baseline" }}>
              <span className="duo-dot" data-s={it.status} aria-label={STATUS_WORD[it.status]} />
              <div style={{ fontSize: 13, lineHeight: 1.4, minWidth: 0 }}>
                <span style={{ fontWeight: 500, color: "var(--duo-text-strong)" }}>{it.title}</span>
                <span style={{ color: it.status === "none" ? "var(--duo-faint)" : "var(--duo-muted)" }}> · {it.value}</span>
                {loud && it.hint && <div style={{ fontSize: 12, color: "var(--duo-faint)", marginTop: 2 }}>{it.hint}</div>}
              </div>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

const STATUS_WORD = { good: "в порядке", warn: "обратить внимание", bad: "проблема", none: "нет данных" } as const;

function isWeekend(iso: string): boolean {
  const d = new Date(`${iso}T00:00:00`).getDay();
  return d === 0 || d === 6;
}

function shortDate(iso?: string): string {
  return iso ? new Date(`${iso}T00:00:00`).toLocaleDateString("ru-RU", { day: "numeric", month: "short" }) : "";
}

export function DeveloperCard({ dev, saturnConnected, index, github }: {
  dev: Developer; saturnConnected: boolean; index: number; github: GithubContext;
}) {
  const [showChats, setShowChats] = useState(false);
  const discipline = dev.discipline ? disciplineItems(dev.discipline, github.connected) : null;
  const cells = heatCells(dev.daily);
  const t = dev.totals;
  return (
    <article className={`duo-card duo-card--pad duo-card--lift duo-pop duo-cq${dev.active ? "" : " duo-card--quiet"}`} style={stagger(index)} aria-label={dev.name}>
      {/* Шапка */}
      <div style={{ display: "flex", alignItems: "center", gap: 14 }}>
        <DuoAvatar name={dev.name} size={48} />
        <div style={{ flex: 1, minWidth: 0 }}>
          <h3 className="duo-h3" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{dev.name}</h3>
          <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap", marginTop: 5 }}>
            {dev.active ? (
              <DuoPill tone="green"><span className="duo-live-dot" /> Активен · {agoLabel(dev.last_activity_at)}</DuoPill>
            ) : (
              <DuoPill>Нет активности · {agoLabel(dev.last_activity_at)}</DuoPill>
            )}
            {dev.telegram_username && (
              <span style={{ fontSize: 13, color: "var(--duo-muted)" }}>@{dev.telegram_username}</span>
            )}
            {!dev.telegram_linked && !dev.telegram_username && (
              <DuoPill tone="red" title="Сообщения из чатов не засчитываются: в профиле нет ни привязанного Telegram, ни ника">
                <AlertTriangle size={12} /> Telegram не привязан
              </DuoPill>
            )}
            {github.connected && (
              <GithubLink userId={dev.user_id} name={dev.name} identities={dev.github?.identities || []}
                codeKnown={!!dev.discipline?.code_known} canLink={github.canLink} unmatched={github.unmatched}
                onChanged={github.onChanged} />
            )}
          </div>
        </div>
      </div>

      {/* Показатели */}
      <div className="duo-stats" style={{ marginTop: 18 }}>
        <Stat icon={<CheckCircle2 size={20} />} tone="green" value={<DuoCount value={t.tasks_done} />}
          label={t.tasks_done ? `закрыто задач · ${t.tasks_on_time} в срок` : "закрыто задач"} />
        <Stat icon={<CircleDot size={20} />} tone={t.tasks_overdue ? "red" : "blue"} value={<DuoCount value={t.tasks_open} />}
          label={t.tasks_overdue ? `в работе · ${t.tasks_overdue} просрочено` : "в работе"} />
        <Stat icon={<MessageCircle size={20} />} tone="blue" value={<DuoCount value={t.messages} />}
          label={`сообщений · ${t.project_messages} в чатах проектов`} />
        <Stat icon={<ScrollText size={20} />} tone="orange"
          value={<><DuoCount value={t.reports} /><span style={{ color: "var(--duo-faint)", fontWeight: 500 }}> / {t.reports_expected}</span></>}
          label="вечерних отчётов" />
      </div>

      {discipline && <DisciplineBlock items={discipline} />}

      {/* Тепловая карта */}
      <div style={{ marginTop: 18 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", marginBottom: 8 }}>
          <span className="duo-label">Активность по дням</span>
          <span style={{ fontSize: 12, color: "var(--duo-faint)" }}>
            {t.active_days} из {dev.daily.length} {pluralRu(dev.daily.length, "дня", "дней", "дней")}
          </span>
        </div>
        {dev.daily.length <= 31 ? (
          <>
            <div className="duo-heat-row" aria-label="Активность по дням">
              {cells.filter(Boolean).map((c, i) => (
                <i key={c!.date} data-l={c!.level} title={dayTitle(c!.day)} style={{ ["--c" as string]: i }}
                  {...(isWeekend(c!.date) ? { "data-weekend": "" } : {})} />
              ))}
            </div>
            <div className="duo-heat-axis">
              <span>{shortDate(dev.daily[0]?.date)}</span>
              <span>{shortDate(dev.daily[dev.daily.length - 1]?.date)}</span>
            </div>
          </>
        ) : (
          <div style={{ overflowX: "auto", paddingBottom: 2 }}>
            <div className="duo-heat" aria-label="Активность по дням">
              {cells.map((c, i) =>
                c ? (
                  <i key={c.date} data-l={c.level} title={dayTitle(c.day)} style={{ ["--c" as string]: i }} />
                ) : (
                  <i key={`e${i}`} data-empty />
                ),
              )}
            </div>
          </div>
        )}
      </div>

      {/* Проекты */}
      <div style={{ marginTop: 18 }}>
        <div className="duo-label" style={{ marginBottom: 10 }}>Проекты</div>
        {dev.projects.length === 0 && <div className="duo-sub">Нет проектов</div>}
        <div style={{ display: "grid", gap: 12 }}>
          {dev.projects.map((p, pi) => (
            <div key={p.project_id} style={{ display: "grid", gap: 6 }}>
              <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                <span style={{
                  width: 24, height: 24, borderRadius: 7, flex: "none", display: "inline-flex", alignItems: "center",
                  justifyContent: "center", background: p.color || "var(--duo-blue)", color: "#fff", fontSize: 9, fontWeight: 600,
                }}>
                  {(p.prefix || p.name).slice(0, 3).toUpperCase()}
                </span>
                <Link to={`/projects/${p.project_id}`}
                  style={{ fontSize: 14, fontWeight: 500, textDecoration: "none", color: "var(--duo-text-strong)" }}>
                  {p.name}
                </Link>
                {p.role && <DuoPill tone={p.role === "developer" ? "blue" : undefined}>{ROLE_LABEL[p.role] || p.role}</DuoPill>}
                <span className="duo-figs duo-num" style={{ marginLeft: "auto" }}>
                  <span title="Закрыто за период"><CheckCircle2 size={13} style={{ color: "var(--duo-green)" }} />{p.tasks_done} закрыто</span>
                  <span title="В работе">{p.tasks_open} в работе</span>
                  {p.tasks_overdue > 0 && <span style={{ color: "var(--duo-red-text)" }}>{p.tasks_overdue} просрочено</span>}
                  <span title="Сообщений в чате проекта"><MessageCircle size={13} />{p.messages}</span>
                </span>
              </div>
              <DuoProgress value={projectProgress(p)} small index={index + pi} tone={p.tasks_overdue ? "orange" : "green"}
                label={`${p.name}: закрыто ${p.tasks_done} из ${p.tasks_done + p.tasks_open}`} />
              {saturnConnected && <DeployLine p={p} />}
            </div>
          ))}
        </div>
      </div>

      {/* Чаты */}
      {dev.chats.length > 0 && (
        <div style={{ marginTop: 12 }}>
          <button type="button" className="duo-btn duo-btn--ghost duo-btn--sm" onClick={() => setShowChats((v) => !v)}
            aria-expanded={showChats} style={{ marginBottom: 0, paddingLeft: 0 }}>
            В каких чатах пишет
            <ChevronDown size={16} style={{ transition: "transform .2s", transform: showChats ? "rotate(180deg)" : undefined }} />
          </button>
          {showChats && (
            <ul className="duo-pop" style={{ listStyle: "none", padding: 0, margin: "4px 0 0", display: "grid", gap: 6 }}>
              {dev.chats.map((c) => (
                <li key={c.chat_id} style={{ display: "flex", justifyContent: "space-between", gap: 12, fontSize: 13 }}>
                  <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{c.name || "Чат без названия"}</span>
                  <span className="duo-num" style={{ color: "var(--duo-muted)" }}>
                    {c.messages} {pluralRu(c.messages, "сообщение", "сообщения", "сообщений")}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </article>
  );
}
