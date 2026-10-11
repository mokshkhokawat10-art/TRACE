// The TRACE icon set, generated from the Claude Design prototype's SVG sprite (design/TRACE-design.html).
// Every icon is a 24×24 outline drawn with currentColor, so it takes the colour of its context.

import { memo, type CSSProperties, type ReactElement } from "react";

export type IconName = "overview" | "repo" | "code" | "graph" | "symbol" | "deps" | "ai" | "history" | "settings" | "search" | "chev-r" | "chev-d" | "chev-l" | "chev-u" | "updown" | "x" | "plus" | "minus" | "filter" | "fit" | "reset" | "file" | "folder" | "folder-open" | "folder-plus" | "module" | "class" | "function" | "method" | "package" | "ext" | "arrow-r" | "arrow-l" | "in" | "out" | "refresh" | "check" | "check-circle" | "alert" | "error" | "info" | "copy" | "eye" | "layers" | "sidebar" | "panel-r" | "keyboard" | "branch" | "commit" | "send" | "stop" | "more" | "menu" | "plug" | "play" | "target" | "link" | "clock" | "sort" | "terminal" | "route" | "db" | "lock" | "motion" | "contrast" | "density" | "sparkle";

interface Glyph {
  strokeWidth: number;
  body: ReactElement;
}

const GLYPHS: Record<IconName, Glyph> = {
  "overview": { strokeWidth: 1.6, body: <><rect x="3.5" y="3.5" width="7" height="7" rx="1.6" /><rect x="13.5" y="3.5" width="7" height="7" rx="1.6" /><rect x="3.5" y="13.5" width="7" height="7" rx="1.6" /><circle cx="17" cy="17" r="3.6" /></> },
  "repo": { strokeWidth: 1.6, body: <><path d="M5 18.5V5.5a2 2 0 0 1 2-2h12v14H7a2 2 0 0 0-2 2" /><path d="M5 18.5a2 2 0 0 0 2 2h12" /><path d="M9.5 8h5.5" /></> },
  "code": { strokeWidth: 1.6, body: <><path d="m8.5 7-5 5 5 5" /><path d="m15.5 7 5 5-5 5" /><path d="m13.6 4.5-3.2 15" /></> },
  "graph": { strokeWidth: 1.6, body: <><circle cx="6" cy="6.5" r="2.5" /><circle cx="18" cy="8" r="2.5" /><circle cx="11" cy="18" r="2.5" /><path d="m8.4 7 7.2.8M7.1 8.8l2.8 6.9M16.6 10.1l-4.3 6" /></> },
  "symbol": { strokeWidth: 1.6, body: <><path d="M9 4H7.5a2 2 0 0 0-2 2v3.5L4 12l1.5 2.5V18a2 2 0 0 0 2 2H9" /><path d="M15 4h1.5a2 2 0 0 1 2 2v3.5L20 12l-1.5 2.5V18a2 2 0 0 1-2 2H15" /><circle cx="12" cy="12" r="1.4" fill="currentColor" stroke="none" /></> },
  "deps": { strokeWidth: 1.6, body: <><rect x="3.5" y="3.5" width="7" height="5.5" rx="1.4" /><rect x="13.5" y="3.5" width="7" height="5.5" rx="1.4" /><rect x="8.5" y="15" width="7" height="5.5" rx="1.4" /><path d="M7 9v1.5a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2V9M12 12.5V15" /></> },
  "ai": { strokeWidth: 1.6, body: <><circle cx="12" cy="12" r="8.5" /><path d="M12 7.2l1.3 3.5 3.5 1.3-3.5 1.3-1.3 3.5-1.3-3.5L7.2 12l3.5-1.3z" /></> },
  "history": { strokeWidth: 1.6, body: <><path d="M4.5 12a7.5 7.5 0 1 0 2.2-5.3L4.5 9" /><path d="M4.5 4.5V9H9" /><path d="M12 8v4.3l2.8 1.7" /></> },
  "settings": { strokeWidth: 1.6, body: <><path d="M4 7h9M17 7h3M4 17h3M11 17h9" /><circle cx="15" cy="7" r="2" /><circle cx="9" cy="17" r="2" /></> },
  "search": { strokeWidth: 1.6, body: <><circle cx="11" cy="11" r="6.5" /><path d="m20 20-4.2-4.2" /></> },
  "chev-r": { strokeWidth: 1.6, body: <><path d="m9.5 6 6 6-6 6" /></> },
  "chev-d": { strokeWidth: 1.6, body: <><path d="m6 9.5 6 6 6-6" /></> },
  "chev-l": { strokeWidth: 1.6, body: <><path d="m14.5 6-6 6 6 6" /></> },
  "chev-u": { strokeWidth: 1.6, body: <><path d="m6 14.5 6-6 6 6" /></> },
  "updown": { strokeWidth: 1.6, body: <><path d="m8 9 4-4 4 4M8 15l4 4 4-4" /></> },
  "x": { strokeWidth: 1.6, body: <><path d="M6.5 6.5l11 11M17.5 6.5l-11 11" /></> },
  "plus": { strokeWidth: 1.6, body: <><path d="M12 5v14M5 12h14" /></> },
  "minus": { strokeWidth: 1.6, body: <><path d="M5 12h14" /></> },
  "filter": { strokeWidth: 1.6, body: <><path d="M4 6.5h16M7 12h10M10 17.5h4" /></> },
  "fit": { strokeWidth: 1.6, body: <><path d="M4 9V5.5A1.5 1.5 0 0 1 5.5 4H9M15 4h3.5A1.5 1.5 0 0 1 20 5.5V9M20 15v3.5a1.5 1.5 0 0 1-1.5 1.5H15M9 20H5.5A1.5 1.5 0 0 1 4 18.5V15" /><circle cx="12" cy="12" r="2.6" /></> },
  "reset": { strokeWidth: 1.6, body: <><path d="M4.5 12a7.5 7.5 0 1 0 2.4-5.5" /><path d="M4.5 4.5v4.2h4.2" /></> },
  "file": { strokeWidth: 1.6, body: <><path d="M13.5 3.5H7a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V9z" /><path d="M13.5 3.5V9H19" /></> },
  "folder": { strokeWidth: 1.6, body: <><path d="M3.5 7a2 2 0 0 1 2-2h3.7l2 2.2h7.3a2 2 0 0 1 2 2V17a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2z" /></> },
  "folder-open": { strokeWidth: 1.6, body: <><path d="M4 17V7a2 2 0 0 1 2-2h3.4l2 2.2H17a2 2 0 0 1 2 2V10" /><path d="M3.6 18.3 6 12a1.6 1.6 0 0 1 1.5-1h13a1 1 0 0 1 .95 1.3l-2 6.1a1.6 1.6 0 0 1-1.5 1.1H4.5a1 1 0 0 1-.9-1.2z" /></> },
  "folder-plus": { strokeWidth: 1.6, body: <><path d="M3.5 7a2 2 0 0 1 2-2h3.7l2 2.2h7.3a2 2 0 0 1 2 2V17a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2z" /><path d="M12 10.5v5M9.5 13h5" /></> },
  "module": { strokeWidth: 1.6, body: <><rect x="4.5" y="4.5" width="15" height="15" rx="4" /><rect x="9.6" y="9.6" width="4.8" height="4.8" rx="1" fill="currentColor" stroke="none" /></> },
  "class": { strokeWidth: 1.6, body: <><path d="M12 3.5 19.4 7.75v8.5L12 20.5 4.6 16.25v-8.5z" /></> },
  "function": { strokeWidth: 1.6, body: <><circle cx="12" cy="12" r="5.4" fill="currentColor" stroke="none" /></> },
  "method": { strokeWidth: 1.6, body: <><circle cx="12" cy="12" r="7" /><circle cx="12" cy="12" r="3.2" fill="currentColor" stroke="none" /></> },
  "package": { strokeWidth: 1.6, body: <><circle cx="12" cy="12" r="7.5" strokeDasharray="3 2.6" /><circle cx="12" cy="12" r="2.4" fill="currentColor" stroke="none" /></> },
  "ext": { strokeWidth: 1.6, body: <><path d="M14 4.5h5.5V10M19.5 4.5 11 13" /><path d="M18 14v4a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4" /></> },
  "arrow-r": { strokeWidth: 1.6, body: <><path d="M5 12h14M13.5 6.5 19 12l-5.5 5.5" /></> },
  "arrow-l": { strokeWidth: 1.6, body: <><path d="M19 12H5M10.5 6.5 5 12l5.5 5.5" /></> },
  "in": { strokeWidth: 1.6, body: <><path d="M3.5 12h9.5M9.5 8.5 13 12l-3.5 3.5" /><circle cx="17.5" cy="12" r="3" /></> },
  "out": { strokeWidth: 1.6, body: <><circle cx="6.5" cy="12" r="3" /><path d="M11 12h9.5M17 8.5l3.5 3.5-3.5 3.5" /></> },
  "refresh": { strokeWidth: 1.6, body: <><path d="M19.5 12a7.5 7.5 0 0 1-13.1 5" /><path d="M4.5 12a7.5 7.5 0 0 1 13.1-5" /><path d="M17.8 3.6V7h-3.4M6.2 20.4V17h3.4" /></> },
  "check": { strokeWidth: 1.6, body: <><path d="m5 12.5 4.5 4.5L19 7.5" /></> },
  "check-circle": { strokeWidth: 1.6, body: <><circle cx="12" cy="12" r="8.5" /><path d="m8.5 12.3 2.4 2.4 4.8-5" /></> },
  "alert": { strokeWidth: 1.6, body: <><path d="M10.3 4.6 3.4 17a2 2 0 0 0 1.7 3h13.8a2 2 0 0 0 1.7-3L13.7 4.6a2 2 0 0 0-3.4 0z" /><path d="M12 9.5v4M12 16.8v.1" /></> },
  "error": { strokeWidth: 1.6, body: <><circle cx="12" cy="12" r="8.5" /><path d="m9.3 9.3 5.4 5.4M14.7 9.3l-5.4 5.4" /></> },
  "info": { strokeWidth: 1.6, body: <><circle cx="12" cy="12" r="8.5" /><path d="M12 11v5M12 7.9v.1" /></> },
  "copy": { strokeWidth: 1.6, body: <><rect x="8.5" y="8.5" width="11" height="11" rx="2" /><path d="M15.5 8.5v-2a2 2 0 0 0-2-2h-7a2 2 0 0 0-2 2v7a2 2 0 0 0 2 2h2" /></> },
  "eye": { strokeWidth: 1.6, body: <><path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z" /><circle cx="12" cy="12" r="2.8" /></> },
  "layers": { strokeWidth: 1.6, body: <><path d="M12 4 3.5 8.5 12 13l8.5-4.5z" /><path d="m3.5 12.5 8.5 4.5 8.5-4.5" /><path d="m3.5 16.5 8.5 4.5 8.5-4.5" /></> },
  "sidebar": { strokeWidth: 1.6, body: <><rect x="3.5" y="4.5" width="17" height="15" rx="2.5" /><path d="M9.5 4.5v15" /></> },
  "panel-r": { strokeWidth: 1.6, body: <><rect x="3.5" y="4.5" width="17" height="15" rx="2.5" /><path d="M14.5 4.5v15" /></> },
  "keyboard": { strokeWidth: 1.6, body: <><rect x="2.5" y="6" width="19" height="12" rx="2.5" /><path d="M6.5 10h.5M10 10h.5M13.5 10h.5M17 10h.5M7.5 14h9" /></> },
  "branch": { strokeWidth: 1.6, body: <><circle cx="6.5" cy="5.5" r="2" /><circle cx="6.5" cy="18.5" r="2" /><circle cx="17.5" cy="7.5" r="2" /><path d="M6.5 7.5v9M17.5 9.5c0 4.5-6 4-10 7.2" /></> },
  "commit": { strokeWidth: 1.6, body: <><circle cx="12" cy="12" r="3.5" /><path d="M3 12h5.5M15.5 12H21" /></> },
  "send": { strokeWidth: 1.8, body: <><path d="M12 19V5.5M6 11l6-6 6 6" /></> },
  "stop": { strokeWidth: 1.6, body: <><rect x="7" y="7" width="10" height="10" rx="2" fill="currentColor" /></> },
  "more": { strokeWidth: 1.6, body: <><circle cx="6" cy="12" r="1.3" fill="currentColor" stroke="none" /><circle cx="12" cy="12" r="1.3" fill="currentColor" stroke="none" /><circle cx="18" cy="12" r="1.3" fill="currentColor" stroke="none" /></> },
  "menu": { strokeWidth: 1.6, body: <><path d="M4 7h16M4 12h16M4 17h16" /></> },
  "plug": { strokeWidth: 1.6, body: <><path d="M9 3.5V8M15 3.5V8M6.5 8h11v3a5.5 5.5 0 0 1-11 0zM12 16.5v4" /></> },
  "play": { strokeWidth: 1.6, body: <><path d="M8 5.5v13l10.5-6.5z" /></> },
  "target": { strokeWidth: 1.6, body: <><circle cx="12" cy="12" r="7.5" /><circle cx="12" cy="12" r="2.2" /><path d="M12 2.5v3M12 18.5v3M2.5 12h3M18.5 12h3" /></> },
  "link": { strokeWidth: 1.6, body: <><path d="M10 14a3.5 3.5 0 0 0 5 0l3-3a3.5 3.5 0 0 0-5-5l-1 1" /><path d="M14 10a3.5 3.5 0 0 0-5 0l-3 3a3.5 3.5 0 0 0 5 5l1-1" /></> },
  "clock": { strokeWidth: 1.6, body: <><circle cx="12" cy="12" r="8.5" /><path d="M12 7.5V12l3 2" /></> },
  "sort": { strokeWidth: 1.6, body: <><path d="M7 4.5v15M4 16.5l3 3 3-3M17 19.5v-15M14 7.5l3-3 3 3" /></> },
  "terminal": { strokeWidth: 1.6, body: <><path d="m5 8 4 4-4 4M11.5 16.5h7" /></> },
  "route": { strokeWidth: 1.6, body: <><circle cx="6" cy="18" r="2.2" /><circle cx="18" cy="6" r="2.2" /><path d="M8.2 18H15a3 3 0 0 0 0-6H9a3 3 0 0 1 0-6h6.8" /></> },
  "db": { strokeWidth: 1.6, body: <><ellipse cx="12" cy="6" rx="7" ry="2.5" /><path d="M5 6v12c0 1.4 3.1 2.5 7 2.5s7-1.1 7-2.5V6M5 12c0 1.4 3.1 2.5 7 2.5s7-1.1 7-2.5" /></> },
  "lock": { strokeWidth: 1.6, body: <><rect x="5" y="10.5" width="14" height="10" rx="2" /><path d="M8 10.5V8a4 4 0 0 1 8 0v2.5" /></> },
  "motion": { strokeWidth: 1.6, body: <><path d="M3 12h3l2.5-6 4 12 3-9 2 3H21" /></> },
  "contrast": { strokeWidth: 1.6, body: <><circle cx="12" cy="12" r="8.5" /><path d="M12 3.5a8.5 8.5 0 0 0 0 17z" fill="currentColor" stroke="none" /></> },
  "density": { strokeWidth: 1.6, body: <><path d="M4 6h16M4 10h16M4 14h16M4 18h16" /></> },
  "sparkle": { strokeWidth: 1.6, body: <><path d="M12 3.5l1.8 5.2 5.2 1.8-5.2 1.8L12 17.5l-1.8-5.2L5 10.5l5.2-1.8z" /></> },
};

export const ICON_NAMES = Object.keys(GLYPHS) as IconName[];

interface IconProps {
  name: IconName;
  size?: number;
  className?: string;
  style?: CSSProperties;
  title?: string;
}

export const Icon = memo(function Icon({ name, size = 16, className, style, title }: IconProps) {
  const glyph = GLYPHS[name];
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={glyph.strokeWidth}
         strokeLinecap="round" strokeLinejoin="round" className={className} style={style}
         aria-hidden={title ? undefined : true} role={title ? "img" : undefined} focusable="false">
      {title && <title>{title}</title>}
      {glyph.body}
    </svg>
  );
});
