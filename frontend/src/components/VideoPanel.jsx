import { useState } from "react";
import { thumbUrl } from "../api.js";
import { IconCamera, IconFilm, IconSpinner } from "./Icons.jsx";

const BADGE = {
  live: "bg-[#d03b3b] text-white",
  processing: "bg-navy-600 text-white",
  replay: "bg-[#6250d6] text-white",
  completed: "bg-[#e7f6e7] text-[#0b6b0b]",
  stopped: "bg-[#eef1f5] text-ink-2",
  error: "bg-[#fdeaea] text-[#a52a2a]",
  loading: "bg-[#fff4d6] text-[#8a6100]",
};

function fmtTime(sec) {
  if (sec == null || isNaN(sec)) return "0:00";
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  return `${m}:${String(s).padStart(2, "0")}`;
}

function PlayPauseIcon({ playing, size = 16 }) {
  if (playing) {
    return (
      <svg width={size} height={size} viewBox="0 0 16 16" fill="currentColor">
        <rect x="3" y="2" width="4" height="12" rx="1" />
        <rect x="9" y="2" width="4" height="12" rx="1" />
      </svg>
    );
  }
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="currentColor">
      <path d="M4 2.5v11l9-5.5z" />
    </svg>
  );
}

function SkipIcon({ direction, size = 14 }) {
  const flip = direction === "back" ? "scale(-1,1)" : "";
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="currentColor" style={{ transform: flip }}>
      <path d="M2 3v10l6-5zm6 0v10l6-5z" />
    </svg>
  );
}

export default function VideoPanel({ imgRef, session, progress, fps, source, video, hasFrame, title, demo, demoFrame, onPlayPause, onSeek, isPlaying }) {
  const status = session?.status;
  let badge = null;
  if (status === "loading" || status === "starting") badge = ["loading", "Preparing"];
  else if (status === "running" && session.source_type === "webcam") badge = ["live", "LIVE"];
  else if (status === "running") badge = ["processing", `Analysing ${Math.round((progress || 0) * 100)}%`];
  else if (status === "replay") badge = ["replay", `Replay ${Math.round((progress || 0) * 100)}%`];
  else if (status === "paused") badge = ["stopped", `Paused ${Math.round((progress || 0) * 100)}%`];
  else if (status === "completed") badge = ["completed", "Completed"];
  else if (status === "stopped") badge = ["stopped", "Stopped"];
  else if (status === "error") badge = ["error", "Error"];

  const [drag, setDrag] = useState(null);      // slider position while it is being dragged (0..1000)
  const showFrame = !demo && !!session && hasFrame;
  const showDemo = demo && demoFrame;
  const preparing = session && (status === "loading" || status === "starting");
  const idle = !showFrame && !showDemo;
  const duration = video?.duration || 0;
  const pos = drag !== null ? drag / 1000 : progress || 0;
  const elapsed = duration * pos;
  const playing = isPlaying !== undefined ? isPlaying : (status === "running" || status === "replay");
  const skip = (seconds) => {
    if (!onSeek) return;
    const step = duration > 0 ? seconds / duration : Math.sign(seconds) * 0.05;
    onSeek(Math.max(0, Math.min(1, (progress || 0) + step)));
  };
  const commitDrag = () => {
    if (drag !== null && onSeek) onSeek(drag / 1000);
    setDrag(null);
  };

  return (
    <section className="card overflow-hidden flex flex-col">
      <header className="flex items-center justify-between gap-3 px-4 py-2.5 border-b border-line-soft">
        <div className="min-w-0 flex items-center gap-2">
          <span className="card-title">Live view</span>
          {title && <span className="text-[12px] text-muted truncate">· {title}</span>}
        </div>
        <div className="flex items-center gap-2 shrink-0">
          {(status === "running" || status === "replay") && fps > 0 && (
            <span className="text-[11.5px] text-muted num">{fps.toFixed(1)} fps</span>
          )}
          {badge && (
            <span className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md text-[11.5px] font-semibold ${BADGE[badge[0]]}`}>
              {badge[0] === "live" && <span className="live-dot inline-block w-1.5 h-1.5 bg-white rounded-full" />}
              {badge[0] === "loading" && <IconSpinner size={12} />}
              {badge[1]}
            </span>
          )}
        </div>
      </header>
      <div className="relative w-full bg-[#0b1324]" style={{ aspectRatio: "16 / 9" }}>
        <img ref={imgRef} alt="Annotated video" className={`absolute inset-0 w-full h-full object-contain ${showFrame ? "" : "hidden"}`} />
        {showDemo && (
          <img src={demoFrame} alt="Analysis preview" className="absolute inset-0 w-full h-full object-contain" />
        )}
        {idle && (
          <div className="absolute inset-0 flex items-center justify-center">
            {source === "file" && video ? (
              <>
                <img src={demo && video.thumb ? video.thumb : thumbUrl(video.id)} alt="" className="absolute inset-0 w-full h-full object-contain opacity-45" />
                <div className="relative text-center px-6 text-white">
                  <IconFilm size={30} className="mx-auto opacity-80" />
                  <div className="mt-2 text-[15px] font-semibold">{video.name}</div>
                  <div className="text-[12.5px] opacity-75 mt-1">{preparing ? "Preparing analysis…" : "Press play to start the analysis"}</div>
                </div>
              </>
            ) : (
              <div className="text-center px-6 text-white">
                <IconCamera size={30} className="mx-auto opacity-70" />
                <div className="mt-2 text-[15px] font-semibold">{source === "webcam" ? "Live webcam" : "No video selected"}</div>
                <div className="text-[12.5px] opacity-70 mt-1">
                  {source === "webcam" ? (preparing ? "Starting camera…" : "Press play to start the camera") : "Upload or choose a video"}
                </div>
              </div>
            )}
          </div>
        )}
      </div>
      {/* video controls bar */}
      {(demo || video || source === "webcam") && (
        <div className="flex items-center gap-3 px-3 py-2 bg-[#0d1b2e] text-white">
          {source !== "webcam" && (
            <button
              className="shrink-0 w-7 h-7 flex items-center justify-center rounded hover:bg-white/10 transition-colors"
              onClick={() => skip(-5)}
              title="Back 5 seconds"
            >
              <SkipIcon direction="back" />
            </button>
          )}
          <button
            className="shrink-0 w-8 h-8 flex items-center justify-center rounded-full bg-white/15 hover:bg-white/25 transition-colors"
            onClick={onPlayPause}
            title={playing ? (source === "webcam" ? "Stop" : "Pause") : "Play"}
          >
            <PlayPauseIcon playing={playing} />
          </button>
          {source === "webcam" ? (
            <span className="text-[12px] opacity-80">{playing ? "Live camera analysis" : "Press play to start the webcam"}</span>
          ) : (
            <>
              <button
                className="shrink-0 w-7 h-7 flex items-center justify-center rounded hover:bg-white/10 transition-colors"
                onClick={() => skip(5)}
                title="Forward 5 seconds"
              >
                <SkipIcon direction="forward" />
              </button>
              <span className="text-[12px] num w-10 text-right shrink-0">{fmtTime(elapsed)}</span>
              <input
                type="range"
                min="0"
                max="1000"
                aria-label="Video position"
                value={Math.round(pos * 1000)}
                onChange={(e) => setDrag(Number(e.target.value))}
                onPointerUp={commitDrag}
                onKeyUp={commitDrag}
                onBlur={() => drag !== null && commitDrag()}
                className="flex-1 h-1.5 accent-[#c9a227] cursor-pointer"
                style={{ accentColor: "#c9a227" }}
              />
              <span className="text-[12px] num w-10 shrink-0">{fmtTime(duration)}</span>
            </>
          )}
        </div>
      )}
      {status === "error" && (
        <div className="px-4 py-2 text-[12.5px] text-[#a52a2a] bg-[#fdeaea] border-t border-[#f6caca]">{session.error || "Processing failed."}</div>
      )}
    </section>
  );
}
