import { useState, type ReactNode } from "react";

type Entry = {
  id: string;
  start?: string;
  end?: string;
  title?: string;
  account_id?: string;
  status?: string;
};
const zone = "Europe/Berlin";
const localDay = new Intl.DateTimeFormat("sv-SE", {
  timeZone: zone,
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
});
const clock = new Intl.DateTimeFormat("de-DE", {
  timeZone: zone,
  hour: "2-digit",
  minute: "2-digit",
});
const key = (date: Date) => date.toISOString().slice(0, 10);
const noon = (day: string) => new Date(day + "T12:00:00Z");
const dayOf = (value: string) =>
  value.length === 10 ? value : localDay.format(new Date(value));
function shift(day: string, n: number) {
  const d = noon(day);
  d.setUTCDate(d.getUTCDate() + n);
  return key(d);
}
function label(day: string, options: Intl.DateTimeFormatOptions) {
  return new Intl.DateTimeFormat("de-DE", {
    ...options,
    timeZone: "UTC",
  }).format(noon(day));
}
function spans(item: Entry, day: string) {
  if (!item.start) return false;
  const first = dayOf(item.start);
  if (day === first) return true;
  if (!item.end || day < first) return false;
  const end =
    item.end.length === 10
      ? shift(item.end, -1)
      : localDay.format(new Date(new Date(item.end).getTime() - 1));
  return day <= end;
}
export function Calendar<T extends Entry>({
  items,
  detail,
  initialDay,
}: {
  items: T[];
  initialDay?: string;
  detail: (i: T) => ReactNode;
}) {
  const today = localDay.format(new Date());
  const [selected, select] = useState(initialDay || today),
    [view, setView] = useState<"Monat" | "Woche">("Monat");
  const anchor = view === "Monat" ? selected.slice(0, 7) + "-01" : selected;
  const first = shift(anchor, -((noon(anchor).getUTCDay() + 6) % 7));
  const d = noon(selected);
  const length =
    view === "Woche"
      ? 7
      : Math.ceil(
          (((noon(anchor).getUTCDay() + 6) % 7) +
            new Date(
              Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 1, 0),
            ).getUTCDate()) /
            7,
        ) * 7;
  const events = items
    .filter((i) => i.start && Number.isFinite(Date.parse(i.start)))
    .sort((a, b) => a.start!.localeCompare(b.start!));
  const next = events.find((i) => dayOf(i.start!) > selected);
  const dayEvents = events.filter((i) => spans(i, selected));
  function move(n: number) {
    if (view === "Woche") select(shift(selected, 7 * n));
    else
      select(
        key(new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + n, 1, 12))),
      );
  }
  return (
    <div className="calendar">
      <section className="calendar-sheet">
        <div className="cal-tools">
          <div className="switch">
            {(["Monat", "Woche"] as const).map((v) => (
              <button
                key={v}
                aria-pressed={view === v}
                onClick={() => setView(v)}
              >
                {v}
              </button>
            ))}
          </div>
          <button onClick={() => select(today)}>Heute anzeigen</button>
        </div>
        <div className="cal-heading">
          <h2>
            {view === "Monat"
              ? label(selected, { month: "long", year: "numeric" })
              : label(first, { day: "numeric", month: "short" }) +
                " – " +
                label(shift(first, 6), {
                  day: "numeric",
                  month: "short",
                  year: "numeric",
                })}
          </h2>
          <div>
            <button aria-label="Zurückblättern" onClick={() => move(-1)}>
              ‹
            </button>
            <button aria-label="Weiterblättern" onClick={() => move(1)}>
              ›
            </button>
          </div>
        </div>
        <div className="day-grid">
          {["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"].map((v) => (
            <div key={v} className="weekday">
              {v}
            </div>
          ))}
          {Array.from({ length }, (_, n) => {
            const day = shift(first, n),
              entries = events.filter((i) => spans(i, day));
            return (
              <button
                key={day}
                className={
                  "date-cell " +
                  (day.slice(0, 7) !== selected.slice(0, 7) ? "outside " : "") +
                  (day === today ? "current" : "")
                }
                aria-pressed={day === selected}
                aria-label={
                  label(day, { dateStyle: "full" }) +
                  ", " +
                  entries.length +
                  " Einträge"
                }
                onClick={() => select(day)}
              >
                <span className="numeral">{Number(day.slice(-2))}</span>
                {entries.slice(0, 2).map((i) => (
                  <span key={i.id} className="event-mark">
                    {i.title}
                  </span>
                ))}
                {entries.length > 2 && <span>+{entries.length - 2}</span>}
              </button>
            );
          })}
        </div>
      </section>
      <section className="day-detail">
        <p className="eyebrow">Tagesansicht</p>
        <h2>
          {label(selected, { weekday: "long", day: "numeric", month: "long" })}
        </h2>
        {dayEvents.length ? (
          dayEvents.map((i) => (
            <div key={i.id} className="day-event">
              <strong>
                {i.start!.length === 10
                  ? "Ganztägig"
                  : dayOf(i.start!) !== selected
                    ? "Mehrtägig"
                    : clock.format(new Date(i.start!)) + " Uhr"}
              </strong>
              {detail(i)}
            </div>
          ))
        ) : (
          <p>Keine Termine an diesem Tag.</p>
        )}
        {next && (
          <button onClick={() => select(dayOf(next.start!))}>
            Zum nächsten Eintrag
          </button>
        )}
      </section>
    </div>
  );
}

export function WeekStrip({ open }: { open: (day: string) => void }) {
  const today = localDay.format(new Date()),
    monday = shift(today, -((noon(today).getUTCDay() + 6) % 7));
  return (
    <div className="weekstrip" aria-label="Diese Woche">
      {Array.from({ length: 7 }, (_, n) => {
        const day = shift(monday, n);
        return (
          <button
            key={day}
            aria-current={day === today ? "date" : undefined}
            aria-label={
              "Kalender öffnen für " + label(day, { dateStyle: "full" })
            }
            onClick={() => open(day)}
          >
            <span>{label(day, { weekday: "short" }).replace(".", "")}</span>
            <strong>{Number(day.slice(-2))}</strong>
          </button>
        );
      })}
    </div>
  );
}
