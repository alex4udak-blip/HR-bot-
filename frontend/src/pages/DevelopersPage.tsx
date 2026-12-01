/**
 * «Разработчики» — вкладка раздела «Проекты» (01.12.2026, владелец): все
 * разработчики, их проекты и активность — задачи, сообщения в Telegram,
 * вечерние отчёты, деплои Saturn — плюс игровая часть в стиле Duolingo
 * (серии, очки, лига недели). Разработчик = роль «Разработчик» в проекте.
 * Видят руководители (сервер: 403 остальным). Период — в адресе (?days=).
 */
import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { CheckCircle2, Flame, MessageCircle, Rocket, Search, Trophy, Users, Zap } from "lucide-react";
import { getDevelopers, type DevelopersResponse } from "@/services/api/projects";
import { useLiveSearchParams } from "@/hooks/useLiveSearchParams";
import { DuoAvatar, DuoPage, DuoSeg, DuoTile } from "@/components/duo/Duo";
import { DeveloperCard } from "@/components/developers/DeveloperCard";
import { leagueOrder, matchesSearch, parsePeriod, PERIODS, type Period } from "@/components/developers/devModel";
import { pluralRu } from "@/utils/plural";

function LeagueCard({ data }: { data: DevelopersResponse }) {
  const rows = leagueOrder(data.developers).slice(0, 10);
  return (
    <section className="duo-card duo-card--pad" aria-label="Лига недели">
      <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 12 }}>
        <span style={{ width: 40, height: 40, borderRadius: 12, background: "var(--duo-yellow-soft)", display: "inline-flex", alignItems: "center", justifyContent: "center" }}>
          <Trophy size={22} style={{ color: "var(--duo-yellow-shadow)" }} fill="var(--duo-yellow)" />
        </span>
        <div>
          <h2 className="duo-h3">Лига недели</h2>
          <div style={{ fontSize: 13, color: "var(--duo-muted)" }}>
            очки с {new Date(`${data.period.week_from}T00:00:00`).toLocaleDateString("ru-RU", { day: "numeric", month: "long" })}
          </div>
        </div>
      </div>
      {rows.length === 0 && <div className="duo-sub">Пока пусто</div>}
      <ol style={{ listStyle: "none", margin: 0, padding: 0, display: "grid", gap: 2 }}>
        {rows.map((d, i) => (
          <li key={d.user_id} className="duo-league-row">
            <span className={`duo-rank duo-rank--${i + 1}`}>{i + 1}</span>
            <DuoAvatar name={d.name} size={34} />
            <span style={{ flex: 1, minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", color: "var(--duo-text-strong)" }}>
              {d.name}
            </span>
            {d.streak.current > 0 && (
              <span style={{ display: "inline-flex", alignItems: "center", gap: 2, color: "var(--duo-orange)", fontWeight: 900, fontSize: 14 }}>
                <Flame size={15} fill="currentColor" /> {d.streak.current}
              </span>
            )}
            <span className="duo-num" style={{ fontWeight: 900, color: "var(--duo-muted)", minWidth: 52, textAlign: "right" }}>
              {d.xp.week} XP
            </span>
          </li>
        ))}
      </ol>
    </section>
  );
}

function RulesCard({ data }: { data: DevelopersResponse }) {
  const r = data.rules;
  return (
    <section className="duo-card duo-card--pad" aria-label="Как считаются очки">
      <h2 className="duo-h3" style={{ marginBottom: 10 }}>Как считаются очки</h2>
      <ul style={{ margin: 0, paddingLeft: 18, display: "grid", gap: 6, fontSize: 14, lineHeight: 1.4 }}>
        <li><b>+{r.xp_task} XP</b> за закрытую задачу, <b>+{r.xp_on_time}</b> если до срока</li>
        <li><b>+{r.xp_report} XP</b> за вечерний отчёт</li>
        <li><b>+{r.xp_message} XP</b> за сообщение в рабочих чатах, но не больше {r.xp_messages_day_cap} в день</li>
        <li><b>Серия 🔥</b> — дни подряд, когда было хоть одно дело. Выходной без дел серию не обрывает</li>
        <li><b>Активен</b> — было дело за последние {r.active_window_days} дней</li>
      </ul>
      <p style={{ margin: "10px 0 0", fontSize: 13, color: "var(--duo-muted)", lineHeight: 1.4 }}>
        Разработчик — участник проекта с ролью «Разработчик». Сообщения засчитываются, если в профиле привязан
        Telegram или указан ник. Деплои — из Saturn, по проекту целиком.
      </p>
    </section>
  );
}

function Skeleton() {
  return (
    <div style={{ display: "grid", gap: 16 }} aria-busy="true" aria-label="Загрузка">
      {[0, 1, 2].map((i) => (
        <div key={i} className="duo-card duo-card--pad" style={{ height: 260, background: "var(--duo-surface-2)" }} />
      ))}
    </div>
  );
}

export default function DevelopersPage() {
  const [params, setParams] = useLiveSearchParams();
  const period: Period = parsePeriod(params.get("days"));
  const [data, setData] = useState<DevelopersResponse | null>(null);
  const [error, setError] = useState<{ forbidden: boolean } | null>(null);
  const [loading, setLoading] = useState(true);
  const [q, setQ] = useState("");

  useEffect(() => {
    let alive = true;
    setLoading(true);
    getDevelopers(period)
      .then((d) => { if (alive) { setData(d); setError(null); } })
      .catch((e) => { if (alive) setError({ forbidden: e?.response?.status === 403 }); })
      .finally(() => { if (alive) setLoading(false); });
    return () => { alive = false; };
  }, [period]);

  const setPeriod = (p: Period) =>
    setParams((prev) => {
      const next = new URLSearchParams(prev);
      if (p === 30) next.delete("days");
      else next.set("days", String(p));
      return next;
    }, { replace: true });

  const devs = useMemo(() => (data ? data.developers.filter((d) => matchesSearch(d, q)) : []), [data, q]);
  const active = useMemo(() => leagueOrder(devs.filter((d) => d.active)), [devs]);
  const quiet = useMemo(() => devs.filter((d) => !d.active), [devs]);

  const totals = useMemo(() => {
    const all = data?.developers || [];
    const deploys = new Map<number, number>();
    for (const d of all) for (const p of d.projects) if (p.deploys) deploys.set(p.project_id, p.deploys.count);
    return {
      active: all.filter((d) => d.active).length,
      all: all.length,
      tasks: all.reduce((s, d) => s + d.totals.tasks_done, 0),
      messages: all.reduce((s, d) => s + d.totals.messages, 0),
      deploys: [...deploys.values()].reduce((s, n) => s + n, 0),
    };
  }, [data]);

  return (
    <DuoPage className="min-h-screen">
      <div className="duo-wrap">
        <header style={{ display: "flex", alignItems: "flex-end", gap: 16, flexWrap: "wrap", marginBottom: 22 }}>
          <div style={{ flex: "1 1 320px" }}>
            <h1 className="duo-h1">Разработчики</h1>
            <p className="duo-sub" style={{ margin: "6px 0 0" }}>
              Кто над чем работает и насколько активен: задачи, чаты, вечерние отчёты, деплои
            </p>
          </div>
          <DuoSeg<Period>
            ariaLabel="Период"
            value={period}
            onChange={setPeriod}
            options={PERIODS.map((p) => ({ value: p, label: `${p} дней` }))}
          />
          <label style={{ position: "relative", flex: "0 1 260px" }}>
            <Search size={18} style={{ position: "absolute", left: 12, top: 13, color: "var(--duo-faint)" }} />
            <input className="duo-input" style={{ width: "100%", paddingLeft: 38 }} placeholder="Имя, @ник или проект"
              value={q} onChange={(e) => setQ(e.target.value)} aria-label="Поиск разработчика" />
          </label>
        </header>

        {error?.forbidden && (
          <div className="duo-card duo-card--pad">
            <h2 className="duo-h2">Раздел для руководителей</h2>
            <p className="duo-sub">Здесь видно, кто сколько пишет и закрывает, поэтому вкладка открыта владельцу и лидам отделов.</p>
          </div>
        )}
        {error && !error.forbidden && (
          <div className="duo-card duo-card--pad" style={{ borderColor: "var(--duo-red)" }}>
            <h2 className="duo-h3" style={{ color: "var(--duo-red-text)" }}>Не удалось загрузить разработчиков</h2>
            <p className="duo-sub">Обновите страницу. Если повторится — напишите нам.</p>
          </div>
        )}

        {!error && (
          <>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))", gap: 14, marginBottom: 22 }}>
              <DuoTile tone="green" icon={<Users size={24} />} value={data ? `${totals.active}/${totals.all}` : "—"} label="активны сейчас" />
              <DuoTile tone="blue" icon={<CheckCircle2 size={24} />} value={data ? totals.tasks : "—"} label={`задач закрыто за ${period} дней`} />
              <DuoTile tone="purple" icon={<MessageCircle size={24} />} value={data ? totals.messages : "—"} label="сообщений в чатах" />
              {data?.saturn.connected ? (
                <DuoTile tone="orange" icon={<Rocket size={24} />} value={totals.deploys}
                  label={`${pluralRu(totals.deploys, "деплой", "деплоя", "деплоев")} в Saturn`} />
              ) : (
                <DuoTile tone="orange" icon={<Rocket size={24} />} value="—" label="Saturn не подключён"
                  hint="Деплои считаются по проектам, связанным с Saturn (страница Saturn)" />
              )}
            </div>

            <div className="duo-dev-layout">
              <main style={{ display: "grid", gap: 16, minWidth: 0 }}>
                {loading && !data && <Skeleton />}
                {data && data.developers.length === 0 && (
                  <div className="duo-card duo-card--pad" style={{ textAlign: "center", padding: "40px 24px" }}>
                    <Zap size={44} fill="var(--duo-yellow)" stroke="var(--duo-yellow-shadow)" />
                    <h2 className="duo-h2" style={{ marginTop: 10 }}>Пока никого</h2>
                    <p className="duo-sub" style={{ maxWidth: 460, margin: "8px auto 18px" }}>
                      Разработчик — это участник проекта с ролью «Разработчик». Добавьте людей в проекты во вкладке «Команда» проекта.
                    </p>
                    <Link to="/projects" className="duo-btn">К проектам</Link>
                  </div>
                )}
                {data && data.developers.length > 0 && devs.length === 0 && (
                  <div className="duo-card duo-card--pad duo-sub">По запросу «{q}» никого нет</div>
                )}
                {active.map((d) => <DeveloperCard key={d.user_id} dev={d} saturnConnected={!!data?.saturn.connected} />)}
                {quiet.length > 0 && (
                  <>
                    <div className="duo-label" style={{ marginTop: 10 }}>
                      Давно не появлялись · {quiet.length}
                    </div>
                    {quiet.map((d) => <DeveloperCard key={d.user_id} dev={d} saturnConnected={!!data?.saturn.connected} />)}
                  </>
                )}
              </main>
              <aside>
                {data && <LeagueCard data={data} />}
                {data && <RulesCard data={data} />}
              </aside>
            </div>
          </>
        )}
      </div>
    </DuoPage>
  );
}
