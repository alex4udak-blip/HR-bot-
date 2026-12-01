import { useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertTriangle, CheckCircle2, ChevronDown, Flame, MessageCircle, Rocket, ScrollText, Zap,
} from "lucide-react";
import type { Developer, DeveloperProject } from "@/services/api/projects";
import { DuoAvatar, DuoPill, DuoProgress } from "@/components/duo/Duo";
import { pluralRu } from "@/utils/plural";
import { agoLabel, heatCells, projectProgress, ROLE_LABEL } from "./devModel";

function Stat({ icon, value, label, tone }: { icon: React.ReactNode; value: number | string; label: string; tone: string }) {
  return (
    <div style={{ display: "flex", alignItems: "center", gap: 8, minWidth: 0 }}>
      <span style={{ color: `var(--duo-${tone})`, display: "inline-flex" }}>{icon}</span>
      <div style={{ minWidth: 0 }}>
        <div className="duo-num" style={{ fontSize: 18, fontWeight: 900, color: "var(--duo-text-strong)", lineHeight: 1.1 }}>{value}</div>
        <div style={{ fontSize: 12, fontWeight: 800, color: "var(--duo-muted)" }}>{label}</div>
      </div>
    </div>
  );
}

function DeployLine({ p, saturnConnected }: { p: DeveloperProject; saturnConnected: boolean }) {
  if (!saturnConnected) return null;
  if (!p.deploys) {
    return <span style={{ fontSize: 12, color: "var(--duo-faint)" }}>Saturn: проект не связан</span>;
  }
  const d = p.deploys;
  const ok = d.last_status === "finished" || d.last_status === "success";
  return (
    <span style={{ fontSize: 12, fontWeight: 800, color: "var(--duo-muted)", display: "inline-flex", alignItems: "center", gap: 5 }}
      title={d.last_message ? `Последний: ${d.last_message}` : undefined}>
      <Rocket size={14} style={{ color: "var(--duo-purple)" }} />
      {d.count} {pluralRu(d.count, "деплой", "деплоя", "деплоев")}
      {d.failed > 0 && <span style={{ color: "var(--duo-red-text)" }}>· {d.failed} с ошибкой</span>}
      {d.last_at && (
        <span>
          · последний {ok ? "✓" : "✗"} {agoLabel(d.last_at)}
        </span>
      )}
    </span>
  );
}

export function DeveloperCard({ dev, saturnConnected }: { dev: Developer; saturnConnected: boolean }) {
  const [showChats, setShowChats] = useState(false);
  const cells = heatCells(dev.daily);
  const t = dev.totals;
  return (
    <article className="duo-card duo-card--pad" style={{ opacity: dev.active ? 1 : 0.72 }} aria-label={dev.name}>
      {/* Шапка */}
      <div style={{ display: "flex", alignItems: "center", gap: 14, flexWrap: "wrap" }}>
        <DuoAvatar name={dev.name} size={52} />
        <div style={{ flex: "1 1 180px", minWidth: 0 }}>
          <h3 className="duo-h3" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{dev.name}</h3>
          <div style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap", marginTop: 4 }}>
            {dev.active ? (
              <DuoPill tone="green">● Активен · {agoLabel(dev.last_activity_at)}</DuoPill>
            ) : (
              <DuoPill>Тишина · {agoLabel(dev.last_activity_at)}</DuoPill>
            )}
            {dev.telegram_username && (
              <span style={{ fontSize: 13, color: "var(--duo-muted)" }}>@{dev.telegram_username}</span>
            )}
            {!dev.telegram_linked && !dev.telegram_username && (
              <DuoPill tone="red" title="Сообщения из чатов этому человеку не засчитываются: в профиле нет ни привязанного Telegram, ни ника">
                <AlertTriangle size={13} /> Telegram не привязан
              </DuoPill>
            )}
          </div>
        </div>
        <div style={{ display: "flex", gap: 16, alignItems: "center" }}>
          <span className="duo-counter" title={`Дней подряд с активностью (выходные не обрывают). Лучшая серия — ${dev.streak.best}`}
            style={{ color: dev.streak.current ? "var(--duo-orange)" : "var(--duo-faint)" }}>
            <Flame size={24} fill="currentColor" strokeWidth={1.5} />
            <span className="duo-num">{dev.streak.current}</span>
          </span>
          <span className="duo-counter" title="Очки за период" style={{ color: "var(--duo-yellow-text)" }}>
            <Zap size={24} fill="var(--duo-yellow)" stroke="var(--duo-yellow-shadow)" strokeWidth={1.5} />
            <span className="duo-num">{dev.xp.period}</span>
            <span style={{ fontSize: 13, fontWeight: 800, color: "var(--duo-muted)" }}>XP</span>
          </span>
        </div>
      </div>

      {/* Показатели */}
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(130px, 1fr))", gap: 14, marginTop: 18 }}>
        <Stat icon={<CheckCircle2 size={22} />} tone="green" value={t.tasks_done} label="закрыто задач" />
        <Stat
          icon={<AlertTriangle size={22} />}
          tone={t.tasks_overdue ? "red" : "faint"}
          value={t.tasks_overdue ? `${t.tasks_open} · ${t.tasks_overdue}!` : t.tasks_open}
          label={t.tasks_overdue ? "открыто · просрочено" : "открыто задач"}
        />
        <Stat icon={<MessageCircle size={22} />} tone="blue" value={t.messages}
          label={`сообщений · ${t.project_messages} в чатах проектов`} />
        <Stat icon={<ScrollText size={22} />} tone="orange" value={`${t.reports}/${t.reports_expected}`} label="вечерних отчётов" />
      </div>

      {/* Тепловая карта */}
      <div style={{ marginTop: 18 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", marginBottom: 8 }}>
          <span className="duo-label">Активность по дням</span>
          <span style={{ fontSize: 12, color: "var(--duo-faint)" }}>
            {t.active_days} {pluralRu(t.active_days, "день", "дня", "дней")} с делом
          </span>
        </div>
        <div style={{ overflowX: "auto", paddingBottom: 2 }}>
          <div className="duo-heat" aria-label="Активность по дням">
            {cells.map((c, i) =>
              c ? (
                <i key={c.date} data-l={c.level}
                  title={`${new Date(`${c.date}T00:00:00`).toLocaleDateString("ru-RU", { day: "numeric", month: "long", weekday: "short" })}: ${c.xp} XP`} />
              ) : (
                <i key={`e${i}`} data-empty />
              ),
            )}
          </div>
        </div>
      </div>

      {/* Проекты */}
      <div style={{ marginTop: 18 }}>
        <div className="duo-label" style={{ marginBottom: 8 }}>Проекты</div>
        {dev.projects.length === 0 && <div className="duo-sub">Нет проектов</div>}
        <div style={{ display: "grid", gap: 10 }}>
          {dev.projects.map((p) => (
            <div key={p.project_id} style={{ display: "grid", gap: 6 }}>
              <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                <span style={{
                  width: 26, height: 26, borderRadius: 8, flex: "none", display: "inline-flex", alignItems: "center",
                  justifyContent: "center", background: p.color || "var(--duo-blue)", color: "#fff", fontSize: 10, fontWeight: 900,
                }}>
                  {(p.prefix || p.name).slice(0, 3).toUpperCase()}
                </span>
                <Link to={`/projects/${p.project_id}`} className="duo-h3"
                  style={{ fontSize: 15, textDecoration: "none", color: "var(--duo-text-strong)" }}>
                  {p.name}
                </Link>
                {p.role && <DuoPill tone={p.role === "developer" ? "blue" : undefined}>{ROLE_LABEL[p.role] || p.role}</DuoPill>}
                <span style={{ marginLeft: "auto", fontSize: 13, fontWeight: 800, color: "var(--duo-muted)" }} className="duo-num">
                  {p.tasks_done} ✓ · {p.tasks_open} в работе{p.tasks_overdue ? ` · ${p.tasks_overdue} просрочено` : ""} · {p.messages} 💬
                </span>
              </div>
              <DuoProgress value={projectProgress(p)} small tone={p.tasks_overdue ? "orange" : "green"}
                label={`${p.name}: закрыто ${p.tasks_done} из ${p.tasks_done + p.tasks_open}`} />
              <DeployLine p={p} saturnConnected={saturnConnected} />
            </div>
          ))}
        </div>
      </div>

      {/* Чаты */}
      {dev.chats.length > 0 && (
        <div style={{ marginTop: 14 }}>
          <button type="button" className="duo-btn duo-btn--ghost duo-btn--sm" onClick={() => setShowChats((v) => !v)}
            aria-expanded={showChats} style={{ marginBottom: 0, paddingLeft: 0 }}>
            Где пишет <ChevronDown size={16} style={{ transform: showChats ? "rotate(180deg)" : undefined }} />
          </button>
          {showChats && (
            <ul style={{ listStyle: "none", padding: 0, margin: "6px 0 0", display: "grid", gap: 6 }}>
              {dev.chats.map((c) => (
                <li key={c.chat_id} style={{ display: "flex", justifyContent: "space-between", fontSize: 14 }}>
                  <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{c.name || "Чат без названия"}</span>
                  <span className="duo-num" style={{ color: "var(--duo-muted)", fontWeight: 800 }}>{c.messages}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </article>
  );
}
