/**
 * Привязка автора коммитов к разработчику (03.12.2026). Почта аккаунта
 * узнаётся сама; ник GitHub и «чужую» почту (коммиты с ноутбука вида
 * name@MacBook.local) привязывает руководитель — из списка авторов, которых
 * сервер не узнал, или вписав руками. Один автор — один человек: привязка к
 * другому снимает её с прежнего (это делает сервер).
 */
import { useEffect, useRef, useState } from "react";
import { Github, Plus, X } from "lucide-react";
import { setDeveloperGithub, type GithubAuthor } from "@/services/api/projects";
import { pluralRu } from "@/utils/plural";
import { agoLabel, identityLabel } from "./devModel";

type Props = {
  userId: number;
  name: string;
  identities: string[];
  codeKnown: boolean;
  canLink: boolean;
  unmatched: GithubAuthor[];
  onChanged: () => void;
};

export function GithubLink({ userId, name, identities, codeKnown, canLink, unmatched, onChanged }: Props) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (box.current && !box.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  const save = async (next: string[]) => {
    setBusy(true);
    setError(null);
    try {
      await setDeveloperGithub(userId, next);
      setText("");
      onChanged();
    } catch (e: unknown) {
      const detail = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail;
      setError(detail || "Не удалось сохранить");
    } finally {
      setBusy(false);
    }
  };

  const label = identities.length
    ? identities.map(identityLabel).join(", ")
    : codeKnown
      ? "по почте аккаунта"
      : null;

  if (!canLink) {
    return label ? (
      <span style={{ fontSize: 13, color: "var(--duo-muted)", display: "inline-flex", alignItems: "center", gap: 4 }}>
        <Github size={13} /> {label}
      </span>
    ) : null;
  }

  return (
    <div ref={box} style={{ position: "relative", display: "inline-flex" }}>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        className={label ? "duo-pill" : "duo-pill duo-pill--orange"}
        style={{ border: 0, cursor: "pointer", font: "inherit", fontSize: 12 }}
        title={label ? "Чьи коммиты считаются за этим человеком" : "Коммиты человека не узнаны — привяжите ник GitHub"}
      >
        <Github size={12} /> {label || "Привязать GitHub"}
      </button>
      {open && (
        <div
          className="duo-card duo-pop"
          role="dialog"
          aria-label={`GitHub: ${name}`}
          style={{
            position: "absolute", top: "calc(100% + 6px)", left: 0, zIndex: 30, width: "min(340px, 86vw)",
            padding: 14, boxShadow: "0 12px 28px rgba(0,0,0,.12)",
          }}
        >
          <div className="duo-h3" style={{ fontSize: 14 }}>GitHub · {name}</div>
          <p className="duo-sub" style={{ fontSize: 12, margin: "4px 0 10px", lineHeight: 1.45 }}>
            Почта аккаунта узнаётся сама. Здесь — ник GitHub или почта, с которой человек коммитит.
          </p>

          {identities.length > 0 && (
            <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginBottom: 10 }}>
              {identities.map((k) => (
                <span key={k} className="duo-pill duo-pill--blue">
                  {identityLabel(k)}
                  <button type="button" aria-label={`Отвязать ${identityLabel(k)}`} disabled={busy}
                    onClick={() => save(identities.filter((x) => x !== k))}
                    style={{ border: 0, background: "transparent", color: "inherit", cursor: "pointer", padding: 0, display: "inline-flex" }}>
                    <X size={12} />
                  </button>
                </span>
              ))}
            </div>
          )}

          {unmatched.length > 0 && (
            <>
              <div className="duo-label" style={{ marginBottom: 6 }}>Не узнаны за период</div>
              <ul style={{ listStyle: "none", margin: "0 0 10px", padding: 0, display: "grid", gap: 4, maxHeight: 200, overflowY: "auto" }}>
                {unmatched.map((a) => (
                  <li key={a.key}>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => save([...identities, a.key])}
                      className="duo-btn duo-btn--secondary duo-btn--sm"
                      style={{
                        width: "100%", height: "auto", padding: "6px 10px", marginBottom: 2,
                        flexDirection: "column", alignItems: "flex-start", gap: 2, textAlign: "left",
                      }}
                      title={a.repos.join(", ")}
                    >
                      <span style={{ maxWidth: "100%", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                        {identityLabel(a.key)}
                        {a.name && a.name.toLowerCase() !== identityLabel(a.key) && (
                          <span style={{ color: "var(--duo-muted)" }}> · {a.name}</span>
                        )}
                      </span>
                      <span style={{ color: "var(--duo-muted)", fontSize: 12, fontWeight: 500, textTransform: "none", letterSpacing: 0 }}>
                        {a.commits} {pluralRu(a.commits, "коммит", "коммита", "коммитов")} · последний — {agoLabel(a.last_at)}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            </>
          )}

          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (text.trim()) save([...identities, text.trim()]);
            }}
            style={{ display: "flex", gap: 6 }}
          >
            <input className="duo-input" style={{ flex: 1, minWidth: 0, minHeight: 34, fontSize: 13 }}
              placeholder="Ник GitHub или почта" value={text} onChange={(e) => setText(e.target.value)}
              aria-label="Ник GitHub или почта" />
            <button type="submit" className="duo-btn duo-btn--sm" disabled={busy || !text.trim()} aria-label="Привязать">
              <Plus size={14} />
            </button>
          </form>
          {error && <div style={{ color: "var(--duo-red-text)", fontSize: 12, marginTop: 6 }}>{error}</div>}
        </div>
      )}
    </div>
  );
}
