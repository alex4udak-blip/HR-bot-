/**
 * «Разработчики» — вкладка раздела «Проекты» (01.12.2026, владелец): все
 * разработчики, их проекты и активность — задачи, сообщения в Telegram,
 * вечерние отчёты, деплои Saturn. Рабочий вид с анимациями в манере Duolingo;
 * игровой части нет («лига не нужна, убрать игровой стиль» — владелец).
 * Разработчик = роль «Разработчик» в проекте. Видят руководители (сервер: 403
 * остальным). Период — в адресе (?days=).
 */
import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { Bell, BellOff, CheckCircle2, Github, Info, MessageCircle, Rocket, Search, Users } from "lucide-react";
import {
  getDevDigest, getDevelopers, setDevDigest, type DevDigestState, type DevelopersResponse,
} from "@/services/api/projects";
import { useLiveSearchParams } from "@/hooks/useLiveSearchParams";
import { DuoCount, DuoPage, DuoSeg, DuoTile } from "@/components/duo/Duo";
import { DeveloperCard, type GithubContext } from "@/components/developers/DeveloperCard";
import { DevWeekView } from "@/components/developers/DevWeekView";
import { matchesSearch, parsePeriod, PERIODS, type Period } from "@/components/developers/devModel";
import { pluralRu } from "@/utils/plural";

function Skeleton() {
  return (
    <div className="duo-grid-cards" aria-busy="true" aria-label="Загрузка">
      {[0, 1, 2, 3].map((i) => (
        <div key={i} className="duo-card" style={{ height: 300, background: "var(--duo-surface-2)" }} />
      ))}
    </div>
  );
}

type View = "activity" | "week";

/** Утренняя сводка в Telegram (будни, 11:00 МСК): кто что обещал и что сделал — включает сам руководитель. */
function DigestToggle() {
  const [st, setSt] = useState<DevDigestState | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { getDevDigest().then(setSt).catch(() => setSt(null)); }, []);
  if (!st?.can_subscribe) return null;
  const toggle = async () => {
    setBusy(true);
    setErr(null);
    try {
      setSt(await setDevDigest(!st.subscribed));
    } catch (e) {
      const d = (e as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
      setErr(typeof d === "string" ? d : "Не получилось — попробуйте ещё раз");
    } finally {
      setBusy(false);
    }
  };
  return (
    <div style={{ display: "grid", gap: 4, justifyItems: "end" }}>
      <button type="button" disabled={busy || (!st.subscribed && !st.telegram_linked)} onClick={toggle}
        className={`duo-btn duo-btn--sm ${st.subscribed ? "duo-btn--secondary" : "duo-btn--blue"}`}
        title={st.telegram_linked
          ? "По будням в 11:00 МСК бот пришлёт в личку: кто что обещал вчера, что осталось к вечеру и что делает сегодня"
          : "Сначала привяжите Telegram: откройте бота и нажмите Start"}>
        {st.subscribed ? <><Bell size={15} /> Сводка в 11:00 включена</> : <><BellOff size={15} /> Присылать сводку в 11:00</>}
      </button>
      {!st.telegram_linked && !st.subscribed && (
        <span style={{ fontSize: 12, color: "var(--duo-faint)" }}>Нужен привязанный Telegram</span>
      )}
      {err && <span style={{ fontSize: 12, color: "var(--duo-red-text)" }}>{err}</span>}
    </div>
  );
}

export default function DevelopersPage() {
  const [params, setParams] = useLiveSearchParams();
  const period: Period = parsePeriod(params.get("days"));
  const view: View = params.get("view") === "week" ? "week" : "activity";
  const setView = (v: View) =>
    setParams((prev) => {
      const next = new URLSearchParams(prev);
      if (v === "week") next.set("view", "week");
      else next.delete("view");
      return next;
    }, { replace: true });
  const [data, setData] = useState<DevelopersResponse | null>(null);
  const [error, setError] = useState<{ forbidden: boolean } | null>(null);
  const [q, setQ] = useState("");
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    let alive = true;
    getDevelopers(period)
      .then((d) => { if (alive) { setData(d); setError(null); } })
      .catch((e) => { if (alive) setError({ forbidden: e?.response?.status === 403 }); });
    return () => { alive = false; };
  }, [period, reloadKey]);

  // После привязки GitHub — перечитать: «Дисциплина» считается на сервере.
  const reload = useCallback(() => setReloadKey((k) => k + 1), []);

  const setPeriod = (p: Period) =>
    setParams((prev) => {
      const next = new URLSearchParams(prev);
      if (p === 30) next.delete("days");
      else next.set("days", String(p));
      return next;
    }, { replace: true });

  const devs = useMemo(() => (data ? data.developers.filter((d) => matchesSearch(d, q)) : []), [data, q]);
  const active = useMemo(() => devs.filter((d) => d.active), [devs]);
  const quiet = useMemo(() => devs.filter((d) => !d.active), [devs]);

  const totals = useMemo(() => {
    const all = data?.developers || [];
    // Проекты по итогу «код → прод» (каждый проект один раз, хоть в нём и несколько человек).
    const ship = new Map<number, string>();
    for (const d of all) for (const p of d.projects) {
      if (p.deploys && !p.deploys.unavailable && p.deploys.state !== "none") ship.set(p.project_id, p.deploys.state);
    }
    const states = [...ship.values()];
    return {
      active: all.filter((d) => d.active).length,
      all: all.length,
      tasks: all.reduce((s, d) => s + d.totals.tasks_done, 0),
      messages: all.reduce((s, d) => s + d.totals.messages, 0),
      shipped: states.filter((x) => x === "ok" || x === "running").length,
      shipTotal: states.length,
      broken: states.filter((x) => x === "broken").length,
      waiting: states.filter((x) => x === "waiting").length,
    };
  }, [data]);

  const saturn = !!data?.saturn.connected;
  const github: GithubContext = useMemo(() => ({
    connected: !!data?.github?.connected,
    canLink: !!data?.github?.can_link,
    unmatched: data?.github?.unmatched || [],
    onChanged: reload,
  }), [data, reload]);
  // Пока грузится другой период, на экране ещё прежние данные: подписи берём
  // из ответа, а не из адреса, и приглушаем список (раньше «за 7 дней» стояло
  // над цифрами за 30, а карточки пересоздавались со старыми данными).
  const shownDays = data?.period.days ?? period;
  const loading = !!data && !error && data.period.days !== period;

  return (
    <DuoPage className="min-h-screen">
      <div className="duo-wrap">
        <header style={{ display: "flex", alignItems: "center", gap: 16, flexWrap: "wrap", marginBottom: 22 }}>
          <div style={{ flex: "1 1 320px" }}>
            <h1 className="duo-h1">Разработчики</h1>
            <p className="duo-sub" style={{ margin: "6px 0 0" }}>
              Проекты и активность: задачи, сообщения в рабочих чатах, вечерние отчёты, выкатка
            </p>
          </div>
          <DuoSeg<View>
            ariaLabel="Вид"
            value={view}
            onChange={setView}
            options={[{ value: "activity", label: "Активность" }, { value: "week", label: "Неделя" }]}
          />
          {view === "activity" && (
            <DuoSeg<Period>
              ariaLabel="Период"
              value={period}
              onChange={setPeriod}
              options={PERIODS.map((p) => ({ value: p, label: `${p} дней` }))}
            />
          )}
          <label style={{ position: "relative", flex: "0 1 260px" }}>
            <Search size={16} style={{ position: "absolute", left: 12, top: 12, color: "var(--duo-faint)" }} />
            <input className="duo-input" style={{ width: "100%", paddingLeft: 34 }} placeholder="Имя, @ник или проект"
              value={q} onChange={(e) => setQ(e.target.value)} aria-label="Поиск разработчика" />
          </label>
          <DigestToggle />
        </header>

        {view === "week" && <DevWeekView q={q} />}

        {error?.forbidden && (
          <div className="duo-card duo-card--pad duo-pop">
            <h2 className="duo-h2">Раздел для руководителей</h2>
            <p className="duo-sub">Здесь видно, кто сколько пишет и закрывает, поэтому вкладка открыта владельцу и лидам отделов.</p>
          </div>
        )}
        {error && !error.forbidden && (
          <div className="duo-card duo-card--pad duo-pop" style={{ borderColor: "var(--duo-red)" }}>
            <h2 className="duo-h3" style={{ color: "var(--duo-red-text)" }}>Не удалось загрузить разработчиков</h2>
            <p className="duo-sub">Обновите страницу. Если повторится — напишите нам.</p>
          </div>
        )}

        {view === "activity" && !error && (
          <>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(210px, 1fr))", gap: 14, marginBottom: 22 }}>
              <DuoTile index={0} tone="green" icon={<Users size={22} />}
                value={data ? (
                  <>
                    <DuoCount value={totals.active} />
                    <span style={{ color: "var(--duo-faint)", fontWeight: 500 }}> / {totals.all}</span>
                  </>
                ) : "—"}
                label="активны сейчас" />
              <DuoTile index={1} tone="blue" icon={<CheckCircle2 size={22} />} value={data ? totals.tasks : "—"}
                label={`задач закрыто за ${shownDays} ${pluralRu(shownDays, "день", "дня", "дней")}`} />
              <DuoTile index={2} tone="purple" icon={<MessageCircle size={22} />} value={data ? totals.messages : "—"}
                label="сообщений в рабочих чатах" />
              {saturn || !data ? (
                <DuoTile index={3} tone="orange" icon={<Rocket size={22} />}
                  value={data ? (
                    <>
                      <DuoCount value={totals.shipped} />
                      <span style={{ color: "var(--duo-faint)", fontWeight: 500 }}> / {totals.shipTotal}</span>
                    </>
                  ) : "—"}
                  label={["проектов выкачено",
                    totals.broken ? `сборка сломана: ${totals.broken}` : "",
                    totals.waiting ? `ждут выкатки: ${totals.waiting}` : ""].filter(Boolean).join(" · ")}
                  hint="Дошёл ли код до прода: последний деплой в Saturn успешный и в основной ветке нет невыкаченных коммитов" />
              ) : (
                <DuoTile index={3} tone="orange" icon={<Rocket size={22} />} value="—" label="Saturn не подключён"
                  hint="Деплои считаются по проектам, связанным с Saturn (страница Saturn)" />
              )}
            </div>

            {data && data.developers.length > 0 && !github.connected && (
              <p className="duo-sub duo-pop" style={{ display: "flex", gap: 8, alignItems: "center", margin: "0 0 16px", fontSize: 13 }}>
                <Github size={16} style={{ flex: "none" }} />
                GitHub не подключён — «Задачи и код», «Режим» и «Выкатка» не считаются. Нужен токен
                GITHUB_TOKEN у бэкенда в Saturn.
              </p>
            )}
            {data && github.canLink && github.unmatched.length > 0 && (
              <p className="duo-sub duo-pop" style={{ display: "flex", gap: 8, alignItems: "center", margin: "0 0 16px", fontSize: 13 }}>
                <Github size={16} style={{ flex: "none", color: "var(--duo-orange-text)" }} />
                Коммиты {github.unmatched.length} {pluralRu(github.unmatched.length, "автора", "авторов", "авторов")} не
                привязаны ни к кому — нажмите «Привязать GitHub» в карточке разработчика.
              </p>
            )}
            {!data && <Skeleton />}
            {data && data.developers.length === 0 && (
              <div className="duo-card duo-card--pad duo-pop" style={{ textAlign: "center", padding: "40px 24px" }}>
                <Users size={40} style={{ color: "var(--duo-faint)" }} />
                <h2 className="duo-h2" style={{ marginTop: 10 }}>Разработчиков пока нет</h2>
                <p className="duo-sub" style={{ maxWidth: 480, margin: "8px auto 18px" }}>
                  Разработчик — участник проекта с ролью «Разработчик». Её ставят во вкладке «Команда» в карточке проекта.
                </p>
                <Link to="/projects" className="duo-btn">К проектам</Link>
              </div>
            )}
            {data && data.developers.length > 0 && devs.length === 0 && (
              <div className="duo-card duo-card--pad duo-sub">По запросу «{q}» никого нет</div>
            )}

            <div aria-busy={loading} style={{ opacity: loading ? 0.55 : 1, transition: "opacity .2s ease" }}>
            {active.length > 0 && (
              <div className="duo-grid-cards">
                {active.map((d, i) => <DeveloperCard key={`${shownDays}-${d.user_id}`} index={i} dev={d} saturnConnected={saturn} github={github} />)}
              </div>
            )}
            {quiet.length > 0 && (
              <>
                <div className="duo-label" style={{ margin: "26px 0 12px" }}>
                  Без активности больше {data?.active_window_days ?? 14} дней · {quiet.length}
                </div>
                <div className="duo-grid-cards">
                  {quiet.map((d, i) => <DeveloperCard key={`${shownDays}-${d.user_id}`} index={active.length + i} dev={d} saturnConnected={saturn} github={github} />)}
                </div>
              </>
            )}
            </div>

            {data && data.developers.length > 0 && (
              <p className="duo-sub" style={{ display: "flex", gap: 8, alignItems: "flex-start", marginTop: 28, fontSize: 13, lineHeight: 1.5 }}>
                <Info size={16} style={{ flex: "none", marginTop: 2 }} />
                <span>
                  Откуда данные: разработчик — участник проекта с ролью «Разработчик»; задачи — где он исполнитель;
                  сообщения — во всех рабочих чатах, где есть бот, по привязанному Telegram или нику («в чатах
                  проектов» — чаты, привязанные к проекту командой /chatproject); вечерние отчёты — по тегу; выкатка —
                  итог из Saturn, сверенный с GitHub: дошёл ли код основной ветки до прода и не висит ли сборка
                  сломанной (сломанную записываем на автора коммита); код — коммиты основной ветки GitHub, только
                  когда и чьи (число коммитов не показатель). Активен — было дело за последние{" "}
                  {data.active_window_days} дней. День считается по Москве.
                </span>
              </p>
            )}
          </>
        )}
      </div>
    </DuoPage>
  );
}
