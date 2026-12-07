import { useEffect, useState } from "react";
import { call } from "./CaptionEditor";

export type TimelineFrame = { image: string; aspect: "horizontal" | "vertical"; timeline: string; clip: string };

// A still of the open Resolve timeline's footage, shown behind the caption preview (read once per screen; null until
// it arrives or when there is no bridge / no footage).
export function useTimelineFrame(connected: boolean) {
  const [frame, setFrame] = useState<TimelineFrame | null>(null);
  useEffect(() => {
    if (!connected) return;
    let live = true;
    call("frame").then((r) => live && r.ok && setFrame(r.result));
    return () => { live = false; };
  }, [connected]);
  return frame;
}
