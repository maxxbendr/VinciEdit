import type { ReactElement } from "react";

// Approximate on-screen app UI drawn over the caption preview, so captions can be kept clear of the buttons and
// the post text. Generic shapes only (no logos); positions follow the usual layout of each app, not exact pixels.
export type Platform = "none" | "instagram" | "tiktok" | "youtube";

const P = { fill: "none", stroke: "currentColor", strokeWidth: 2, strokeLinecap: "round", strokeLinejoin: "round" } as const;
const ICONS: Record<string, ReactElement> = {
  heart: <path {...P} d="M12 20s-7-4.4-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 10c0 5.6-7 10-7 10z" />,
  heartFill: <path fill="currentColor" d="M12 20s-7-4.4-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 10c0 5.6-7 10-7 10z" />,
  comment: <path {...P} d="M20 11.5a8 8 0 0 1-11.6 7.1L4 20l1.4-4.1A8 8 0 1 1 20 11.5z" />,
  commentFill: <path fill="currentColor" d="M20 11.5a8 8 0 0 1-11.6 7.1L4 20l1.4-4.1A8 8 0 1 1 20 11.5z" />,
  send: <g {...P}><path d="M21 3 10 14" /><path d="M21 3l-7 18-4-7-7-4z" /></g>,
  share: <path fill="currentColor" d="M14 5v4C7 9 4 13 3 19c2.5-3.5 6-5 11-5v4l7-6.5z" />,
  bookmark: <path fill="currentColor" d="M6 3h12v18l-6-4.5L6 21z" />,
  more: <g fill="currentColor"><circle cx="5" cy="12" r="1.8" /><circle cx="12" cy="12" r="1.8" /><circle cx="19" cy="12" r="1.8" /></g>,
  up: <path fill="currentColor" d="M7 21H4V10h3zm2 0h8.5a2 2 0 0 0 2-1.6l1.3-6.5A2 2 0 0 0 18.8 10H14l.9-4.3A1.7 1.7 0 0 0 11.8 5L9 10z" />,
  down: <path fill="currentColor" d="M7 3H4v11h3zm2 0h8.5a2 2 0 0 1 2 1.6l1.3 6.5a2 2 0 0 1-2 2.4H14l.9 4.3a1.7 1.7 0 0 1-3.1.7L9 14z" />,
  remix: <g {...P}><path d="M4 8h11l-3-3" /><path d="M20 16H9l3 3" /></g>,
  note: <path fill="currentColor" d="M9 18a3 3 0 1 1-2-2.8V5l11-2v11a3 3 0 1 1-2-2.8V6.4L9 7.7z" />,
  play: <path fill="currentColor" d="M7 4v16l13-8z" />,
  next: <path fill="currentColor" d="M5 5v14l10-7zM17 5h2v14h-2z" />,
  volume: <g><path fill="currentColor" d="M3 9h4l5-4v14l-5-4H3z" /><path {...P} d="M16 8.5a5 5 0 0 1 0 7" /></g>,
  gear: <g {...P}><circle cx="12" cy="12" r="3" /><path d="M12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6l1.4 1.4M17 17l1.4 1.4M5.6 18.4 7 17M17 7l1.4-1.4" /></g>,
  full: <path {...P} d="M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5" />,
  camera: <g {...P}><rect x="3" y="7" width="18" height="13" rx="3" /><circle cx="12" cy="13.5" r="3.5" /><path d="M8 7l1.5-3h5L16 7" /></g>,
  search: <g {...P}><circle cx="11" cy="11" r="6" /><path d="M20 20l-4.5-4.5" /></g>,
  home: <path fill="currentColor" d="M3 11 12 4l9 7v9h-6v-6H9v6H3z" />,
  plus: <path {...P} d="M12 5v14M5 12h14" />,
  user: <g {...P}><circle cx="12" cy="8" r="4" /><path d="M4 21a8 8 0 0 1 16 0" /></g>,
  inbox: <path {...P} d="M4 5h16v14H4zM4 13h5l1 2h4l1-2h5" />,
};

function Icon({ n, size, label }: { n: string; size: number; label?: string }) {
  return (
    <div className="po-btn">
      <svg viewBox="0 0 24 24" width={size} height={size}>{ICONS[n]}</svg>
      {label && <span style={{ fontSize: size * 0.36 }}>{label}</span>}
    </div>
  );
}

// u = 1% of the preview width (keeps everything proportional at any preview size or frame shape)
export default function PlatformOverlay({ platform, w, h }: { platform: Platform; w: number; h: number }) {
  if (platform === "none") return null;
  const vertical = h > w;
  const u = (vertical ? w : h * 9 / 16) / 100;              // scale UI to a phone-width column
  const ic = 8.5 * u, txt = 3.6 * u;

  if (platform === "youtube" && !vertical) {                // regular YouTube player
    const v = h / 100;
    return (
      <div className="po" style={{ fontSize: 3.2 * v }}>
        <div className="po-top" style={{ padding: `${2.5 * v}px ${2 * v}px`, fontSize: 3.6 * v }}>Your video title</div>
        <div className="po-player" style={{ padding: `0 ${2 * v}px ${1.5 * v}px` }}>
          <div className="po-progress" style={{ height: 0.8 * v, marginBottom: 1.4 * v }}><i style={{ width: "32%" }} /></div>
          <div className="po-row">
            <Icon n="play" size={5 * v} /><Icon n="next" size={5 * v} /><Icon n="volume" size={5 * v} />
            <span>0:11 / 0:34</span><span className="po-grow" /><Icon n="gear" size={5 * v} /><Icon n="full" size={5 * v} />
          </div>
        </div>
      </div>
    );
  }

  const rail = {
    instagram: [["heart", "1,204"], ["comment", "56"], ["send", ""], ["more", ""]],
    tiktok: [["heartFill", "12.4K"], ["commentFill", "318"], ["bookmark", "1,021"], ["share", "Share"]],
    youtube: [["up", "2.1K"], ["down", "Dislike"], ["commentFill", "87"], ["share", "Share"], ["remix", "Remix"]],
  }[platform];
  const top = { instagram: "Reels", tiktok: "Following   For You", youtube: "" }[platform];
  const nav = { instagram: ["home", "search", "plus", "camera", "user"], tiktok: ["home", "user", "plus", "inbox", "user"],
    youtube: ["home", "remix", "plus", "inbox", "user"] }[platform];
  const navH = 9 * u;

  return (
    <div className="po" style={{ fontSize: txt }}>
      <div className="po-top" style={{ padding: `${4 * u}px ${4 * u}px`, justifyContent: platform === "tiktok" ? "center" : "space-between" }}>
        {platform === "instagram" && <><b style={{ fontSize: 5 * u }}>{top}</b><Icon n="camera" size={6.5 * u} /></>}
        {platform === "tiktok" && <b style={{ fontSize: 4.2 * u, whiteSpace: "pre" }}>{top}</b>}
        {platform === "youtube" && <><span /><span className="po-row"><Icon n="search" size={6.5 * u} /><Icon n="more" size={6.5 * u} /></span></>}
      </div>
      <div className="po-rail" style={{ right: 2.5 * u, bottom: navH + 6 * u, gap: 4.5 * u }}>
        {platform === "tiktok" && <div className="po-avatar" style={{ width: 11 * u, height: 11 * u }} />}
        {rail.map(([n, l]) => <Icon key={n} n={n} size={ic} label={l} />)}
        {platform !== "youtube"
          ? <div className="po-disc" style={{ width: 9 * u, height: 9 * u }} />
          : <div className="po-disc square" style={{ width: 9 * u, height: 9 * u }} />}
      </div>
      <div className="po-caption" style={{ left: 3.5 * u, right: 18 * u, bottom: navH + 4 * u, gap: 1.6 * u }}>
        <div className="po-row" style={{ gap: 2 * u }}>
          {platform !== "tiktok" && <div className="po-avatar" style={{ width: 7.5 * u, height: 7.5 * u }} />}
          <b>{platform === "tiktok" ? "yourname" : "@yourname"}</b>
          {platform === "instagram" && <span className="po-pill" style={{ padding: `${0.6 * u}px ${2.4 * u}px` }}>Follow</span>}
          {platform === "youtube" && <span className="po-pill solid" style={{ padding: `${0.9 * u}px ${2.8 * u}px` }}>Subscribe</span>}
        </div>
        <div>My new video is finally here… #raspberrypi</div>
        {platform !== "youtube" && <div className="po-row" style={{ gap: 1.5 * u }}><Icon n="note" size={3.8 * u} />
          <span>{platform === "tiktok" ? "original sound - yourname" : "yourname · Original audio"}</span></div>}
      </div>
      <div className="po-nav" style={{ height: navH, padding: `0 ${5 * u}px` }}>
        {nav.map((n, i) => <Icon key={i} n={n} size={6.5 * u} />)}
      </div>
    </div>
  );
}
