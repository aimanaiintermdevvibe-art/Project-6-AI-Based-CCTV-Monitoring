import { useMemo } from "react";
import { Card, Empty } from "./ui.jsx";
import { DEMO_FLAGS, DEMO_OVERVIEW } from "../demoData.js";

function fmtTime(sec) {
  const m = Math.floor(sec / 60);
  const s = Math.round(sec % 60);
  return `${m}:${String(s).padStart(2, "0")}`;
}

function FlagBadge({ experimental }) {
  if (!experimental) return <span className="text-[12px] text-[#5a6578]">review</span>;
  return (
    <span className="inline-flex items-center gap-1 text-[12px]">
      <span className="text-[#5a6578]">review</span>
      <span className="text-[#c47a20] font-semibold flex items-center gap-1">
        <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg>
        experimental
      </span>
    </span>
  );
}

function FlagListItem({ flag, onClick }) {
  const duration = Math.round(flag.end - flag.start);
  return (
    <button
      className="w-full text-left px-4 py-3 hover:bg-[#f4f7fb] transition-colors border-b border-line-soft last:border-0 flex items-center gap-3"
      onClick={onClick}
    >
      <div className="flex-1 min-w-0">
        <div className="text-[13.5px] text-ink">
          <span className="font-mono font-semibold">{fmtTime(flag.start)}–{fmtTime(flag.end)}</span>
          <span className="text-muted mx-1.5">({duration} s)</span>
          <span className="text-muted mx-0.5">·</span>
          <span className="font-medium ml-1">{flag.person}</span>
          <span className="text-muted mx-0.5">·</span>
          <span className="font-medium ml-1">{flag.type}</span>
          <span className="ml-2">·</span>
          <span className="ml-2"><FlagBadge experimental={flag.experimental} /></span>
        </div>
      </div>
      <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className="text-muted shrink-0">
        <path d="M6 4l4 4-4 4"/>
      </svg>
    </button>
  );
}

function FlagTimeline({ flags, totalDuration }) {
  const types = [...new Set(flags.map((f) => f.type))];
  const colors = ["#c47a20", "#2a78d6", "#e34948", "#1baf7a"];
  if (!flags.length) return <Card title="Flag timeline"><Empty>No flags detected yet</Empty></Card>;
  return (
    <Card title="Flag timeline">
      <div className="space-y-3">
        {types.map((type, ti) => {
          const matching = flags.filter((f) => f.type === type);
          const isExp = matching.some((f) => f.experimental);
          return (
            <div key={type} className="space-y-1">
              <div className="flex items-center gap-2 text-[12px]">
                <span className="text-ink font-medium">{type}</span>
                {isExp && (
                  <span className="text-[#c47a20] text-[11px] flex items-center gap-0.5">
                    <svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg>
                    experimental
                  </span>
                )}
              </div>
              <div className="relative h-4 bg-[#eef1f5] rounded-full overflow-hidden">
                {matching.map((f) => {
                  const left = (f.start / totalDuration) * 100;
                  const width = ((f.end - f.start) / totalDuration) * 100;
                  return (
                    <div
                      key={f.id}
                      className="absolute top-0 h-full rounded-full"
                      style={{ left: `${left}%`, width: `${Math.max(width, 1)}%`, background: colors[ti % colors.length] }}
                      title={`${fmtTime(f.start)}–${fmtTime(f.end)} · ${f.person}`}
                    />
                  );
                })}
              </div>
            </div>
          );
        })}
      </div>
    </Card>
  );
}

function PeopleDetectedChart({ series }) {
  const data = useMemo(() => {
    if (!series || series.length < 2) return [];
    const step = Math.max(1, Math.floor(series.length / 40));
    return series.filter((_, i) => i % step === 0).map((p) => ({ count: p.people || 0, label: fmtTime(p.t) }));
  }, [series]);
  if (!data.length) return <Empty />;
  const max = Math.max(...data.map((d) => d.count), 1);
  const barW = Math.max(2, Math.floor(200 / data.length));
  return (
    <div>
      <div className="flex items-end gap-px h-[80px]">
        {data.map((d, i) => (
          <div
            key={i}
            className="bg-[#2a78d6] rounded-t-sm"
            style={{ width: barW, height: `${(d.count / max) * 100}%`, minHeight: d.count > 0 ? 2 : 0 }}
            title={`${d.label}: ${d.count}`}
          />
        ))}
      </div>
      <div className="flex justify-between text-[10px] text-muted mt-1 font-mono">
        <span>{data[0]?.label}</span>
        <span>{data[data.length - 1]?.label}</span>
      </div>
    </div>
  );
}

function DeskShareBars({ desks }) {
  if (!desks || !desks.length) return <Empty>No workstations drawn</Empty>;
  return (
    <div className="space-y-2.5">
      {desks.map((d) => {
        const total = (d.present_total || 0) + (d.away_total || 0);
        const pct = total > 0 ? Math.round(100 * (d.present_total || 0) / total) : 0;
        return (
          <div key={d.id || d.name} className="space-y-1">
            <div className="flex items-center justify-between text-[12.5px]">
              <span className="text-ink font-medium">{d.name}</span>
              <span className="text-[#2a78d6] font-semibold">{pct}%</span>
            </div>
            <div className="h-3 bg-[#eef1f5] rounded-full overflow-hidden">
              <div className="h-full bg-[#1a3c6e] rounded-full transition-all" style={{ width: `${pct}%` }} />
            </div>
          </div>
        );
      })}
    </div>
  );
}

function FlagDetailView({ flag, allFlags, flagTypes, videoPanel, view, onBack }) {
  const totalDuration = Math.max(view?.t || 60, ...allFlags.map((f) => f.end));
  const duration = Math.round(flag.end - flag.start);
  const kpis = view?.kpis || {};
  const cameras = DEMO_OVERVIEW.filter((_, i) => i < 3);
  const ft = flagTypes.length ? flagTypes : (kpis.flag_types || []);

  return (
    <div className="grid gap-4">
      <div className="flex items-center gap-3 flex-wrap">
        <button
          className="flex items-center gap-2 text-[13.5px] font-medium text-[#2a78d6] hover:text-[#1a5ba0]"
          onClick={onBack}
        >
          <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M10 12L6 8l4-4"/></svg>
          All flags
        </button>
        <span className="text-muted text-[13px]">|</span>
        <span className="text-[13.5px] font-semibold text-ink">{flag.camera || "Camera"}</span>
        <div className="ml-3 flex gap-1">
          {["Off", "Minimal", "Detail"].map((lbl, i) => (
            <span
              key={lbl}
              className={`px-2.5 py-0.5 rounded text-[11.5px] font-medium border cursor-default ${
                i === 1
                  ? "bg-[#2a78d6] text-white border-[#2a78d6]"
                  : "border-line text-ink-2 hover:bg-[#f4f7fb]"
              }`}
            >
              {lbl}
            </span>
          ))}
        </div>
      </div>

      <div className="grid gap-4 grid-cols-1 xl:grid-cols-12">
        <div className="xl:col-span-8 min-w-0 space-y-4">
          <div className="card overflow-hidden">
            <div className="text-[11px] text-[#c47a20] font-medium px-3 py-1.5 bg-[#fef8ee] border-b border-[#f5e1b8]">
              {flag.type} · {flag.person} · {fmtTime(flag.start)}–{fmtTime(flag.end)} ({duration} s)
            </div>
            {videoPanel}
          </div>

          <div className="flex gap-3 overflow-x-auto pb-1">
            {cameras.map((cam) => (
              <div key={cam.id} className="shrink-0 w-[140px]">
                <div className="relative rounded-lg overflow-hidden border border-line bg-[#0b1324]" style={{ aspectRatio: "16/9" }}>
                  <img src={cam.frame} alt={cam.name} className="w-full h-full object-cover" />
                </div>
                <div className="mt-1 text-[11px] text-ink-2 truncate">{cam.name} · <span className="text-muted">{cam.badge}</span></div>
              </div>
            ))}
          </div>

          <FlagTimeline flags={allFlags} totalDuration={totalDuration} />
        </div>

        <div className="xl:col-span-4 grid gap-3 content-start min-w-0">
          <Card title="In view now" sub="Counts are approximate; far people are often missed.">
            <div className="text-center py-2">
              <div className="text-[42px] font-bold text-ink leading-tight">{kpis.people ?? 2}</div>
              <div className="text-[13px] text-muted">people detected</div>
            </div>
          </Card>

          <Card title="People detected" sub="Approximate.">
            <PeopleDetectedChart series={view?.series} />
          </Card>

          <Card title="Flags so far" sub="Prompts for human review, not verdicts.">
            <div className="space-y-1.5">
              {ft.map((f) => (
                <div key={f.key} className="flex items-center justify-between text-[12.5px]">
                  <div className="flex items-center gap-2 min-w-0">
                    <span className="text-ink">{f.label} · <span className="text-muted">review</span></span>
                    {f.experimental && (
                      <span className="text-[#c47a20] text-[11px] flex items-center gap-0.5">
                        <svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg>
                        experimental
                      </span>
                    )}
                  </div>
                  <span className="text-ink font-semibold num">{f.count}</span>
                </div>
              ))}
              <div className="mt-3 pt-2 border-t border-line-soft text-[11.5px] text-ink-2">
                {fmtTime(flag.start)}–{fmtTime(flag.end)} ({duration} s) · {flag.person} · {flag.type}
                {flag.experimental && <span className="text-[#c47a20] ml-1">· experimental</span>}
                <span className="text-[#2a78d6] ml-1 cursor-pointer hover:underline"> · open now</span>
              </div>
            </div>
          </Card>

          <Card title="At desk share per zone" sub="Share of 1 second samples up to now, approximate.">
            <DeskShareBars desks={view?.desks} />
          </Card>
        </div>
      </div>
    </div>
  );
}

export default function BehaviourFlags({ view, videoPanel, cameraName, onSelectFlag, selectedFlag, onBack }) {
  const liveFlags = view?.flags || [];
  const liveEvents = (view?.events || []).filter((e) => e.type === "behaviour_flag");
  const kpis = view?.kpis || {};
  const flagTypes = view?.flag_types || kpis.flag_types || [];

  const allFlags = useMemo(() => {
    if (liveFlags.length) return liveFlags;
    if (liveEvents.length) {
      return liveEvents.map((e, i) => ({
        id: e.id || `ef_${i}`,
        start: e.t,
        end: e.t + 1,
        person: e.subject,
        type: e.flag_label || e.message,
        experimental: e.experimental || false,
        camera: cameraName || "Camera",
      }));
    }
    return DEMO_FLAGS;
  }, [liveFlags, liveEvents, cameraName]);

  if (selectedFlag) {
    return (
      <FlagDetailView
        flag={selectedFlag}
        allFlags={allFlags}
        flagTypes={flagTypes}
        videoPanel={videoPanel}
        view={view}
        onBack={onBack}
      />
    );
  }

  return (
    <div className="grid gap-4">
      <button
        className="flex items-center gap-2 text-[13.5px] font-medium text-[#2a78d6] hover:text-[#1a5ba0] w-fit"
        onClick={onBack}
      >
        <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M10 12L6 8l4-4"/></svg>
        Back to Overview
      </button>

      <Card
        title="Behaviour flags"
        sub={`All flags${cameraName ? ` in ${cameraName}` : ""}. Each one is a prompt for human review. Select one to jump to it.`}
      >
        {kpis.flags_total != null && (
          <div className="mb-3 flex items-center gap-4 text-[12.5px]">
            <span className="text-ink font-semibold">{kpis.flags_total} total flags</span>
            {flagTypes.filter((f) => f.count > 0).map((f) => (
              <span key={f.key} className="text-muted">
                {f.label}: <span className="text-ink font-semibold">{f.count}</span>
              </span>
            ))}
          </div>
        )}
        <div className="rounded-xl bg-[#f8fafc] border border-line-soft overflow-hidden -mx-1">
          {allFlags.length === 0 ? (
            <Empty>No behaviour flags detected yet — run analysis to detect phone use, head down and hand raised</Empty>
          ) : (
            allFlags.map((flag) => (
              <FlagListItem
                key={flag.id}
                flag={flag}
                onClick={() => onSelectFlag(flag)}
              />
            ))
          )}
        </div>
      </Card>
    </div>
  );
}
