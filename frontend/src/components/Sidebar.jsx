import { IconCar, IconFlag, IconGrid, IconMonitor, IconUsers, IconZones, IconPulse, IconHistory, IconSettings, IconMenu, IconChevronLeft } from "./Icons.jsx";

const EMPLOYEE_SECTIONS = [
  {
    label: "Navigation",
    items: [
      { id: "overview", label: "Overview", Icon: IconGrid },
      { id: "live", label: "Live Analysis", Icon: IconMonitor },
    ],
  },
  {
    label: "Management",
    items: [
      { id: "employees", label: "Employees", Icon: IconUsers },
      { id: "zones", label: "Zones", Icon: IconZones },
    ],
  },
  {
    label: "Analytics",
    items: [
      { id: "flags", label: "Behaviour Flags", Icon: IconFlag },
      { id: "events", label: "Event Log", Icon: IconPulse },
      { id: "history", label: "History", Icon: IconHistory },
    ],
  },
  {
    label: null,
    items: [
      { id: "settings", label: "Settings", Icon: IconSettings },
    ],
  },
];

const PARKING_SECTIONS = [
  {
    label: "Navigation",
    items: [
      { id: "overview", label: "Overview", Icon: IconGrid },
      { id: "live", label: "Live Analysis", Icon: IconMonitor },
    ],
  },
  {
    label: "Management",
    items: [
      { id: "records", label: "Vehicle Records", Icon: IconCar },
      { id: "zones", label: "Zones", Icon: IconZones },
    ],
  },
  {
    label: "Analytics",
    items: [
      { id: "flags", label: "Behaviour Flags", Icon: IconFlag },
      { id: "events", label: "Event Log", Icon: IconPulse },
      { id: "history", label: "History", Icon: IconHistory },
    ],
  },
  {
    label: null,
    items: [
      { id: "settings", label: "Settings", Icon: IconSettings },
    ],
  },
];

export default function Sidebar({ expanded, onToggle, activeId, onNavigate, module }) {
  const sections = module === "parking" ? PARKING_SECTIONS : EMPLOYEE_SECTIONS;

  return (
    <aside
      className={`shrink-0 bg-white border-r border-line flex flex-col transition-[width] duration-200 ease-in-out overflow-hidden ${
        expanded ? "w-[232px]" : "w-14"
      }`}
    >
      <div
        className={`flex items-center h-12 border-b border-line shrink-0 ${
          expanded ? "px-3.5 justify-between" : "justify-center"
        }`}
      >
        {expanded && (
          <span className="text-[11px] font-semibold text-ink-2 uppercase tracking-[0.12em]">
            Menu
          </span>
        )}
        <button
          onClick={onToggle}
          className="p-1.5 rounded-md hover:bg-[#f0f3f7] text-[#5a6578] transition-colors"
          title={expanded ? "Collapse menu" : "Expand menu"}
        >
          {expanded ? <IconChevronLeft size={18} /> : <IconMenu size={18} />}
        </button>
      </div>

      <nav className="flex-1 py-2 overflow-y-auto">
        {sections.map((section, si) => (
          <div key={si} className={si > 0 ? "mt-1.5 pt-1.5 border-t border-line/60 mx-3" : ""}>
            {expanded && section.label && (
              <div className="px-3 pt-2 pb-1.5 text-[10px] font-semibold text-[#9ba3b2] uppercase tracking-[0.14em]">
                {section.label}
              </div>
            )}
            {!expanded && si > 0 && <div className="h-1" />}
            <div className="space-y-0.5 px-1.5">
              {section.items.map((item) => {
                const active = item.id === activeId;
                return (
                  <button
                    key={item.id}
                    onClick={() => onNavigate(item.id)}
                    title={!expanded ? item.label : undefined}
                    className={`w-full flex items-center gap-3 rounded-lg transition-colors relative ${
                      expanded ? "px-3 py-2" : "justify-center py-2"
                    } ${
                      active
                        ? "bg-[#eef4fb] text-[#2a78d6]"
                        : "text-[#5a6578] hover:bg-[#f4f7fb] hover:text-[#1e293b]"
                    }`}
                  >
                    {active && (
                      <span className="absolute left-0 top-1/2 -translate-y-1/2 w-[3px] h-5 rounded-r-full bg-[#2a78d6]" />
                    )}
                    <item.Icon size={18} />
                    {expanded && (
                      <span className={`text-[13px] whitespace-nowrap ${active ? "font-semibold" : "font-medium"}`}>
                        {item.label}
                      </span>
                    )}
                  </button>
                );
              })}
            </div>
          </div>
        ))}
      </nav>

      {expanded && (
        <div className="shrink-0 border-t border-line px-4 py-3">
          <div className="text-[10.5px] text-[#9ba3b2]">AI CCTV Monitoring</div>
        </div>
      )}
    </aside>
  );
}
