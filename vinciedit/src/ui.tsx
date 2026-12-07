// The app's buttons, toggles and icons: Astryx components (Meta's design system) behind the app's own short class names.
import type { ComponentProps, ReactNode } from "react";
import { Button } from "@astryxdesign/core/Button";
import { ToggleButton } from "@astryxdesign/core/ToggleButton";

const words = (n: ReactNode): string => (typeof n === "string" || typeof n === "number" ? String(n) : Array.isArray(n) ? n.map(words).join("") : "");
type Native = Omit<ComponentProps<"button">, "ref" | "color">;

/** className: primary | ghost | danger, tiny (small), wf-main (large). Anything else is only for layout. */
export function Btn({ className = "", disabled = false, title, children, ...rest }: Native & { icon?: ReactNode }) {
  const has = (c: string) => className.split(/\s+/).includes(c);
  return (
    <Button {...rest as object} {...{ disabled, title }} className={className} isDisabled={disabled} label={words(children).trim() || title || "Button"}
      variant={has("danger") ? "destructive" : has("primary") ? "primary" : has("ghost") ? "ghost" : "secondary"}
      size={has("tiny") ? "sm" : has("wf-main") ? "lg" : "md"}>{children}</Button>
  );
}

/** A choice that is on or off ("on" in className). */
export function Chip({ className = "", disabled = false, title, children, ...rest }: Native) {
  return (
    <ToggleButton {...rest as object} {...{ disabled, title }} className={className} isDisabled={disabled} size="sm"
      isPressed={className.split(/\s+/).includes("on")} label={words(children).trim() || title || "Option"}>{children}</ToggleButton>
  );
}

const ICONS = {
  overlay: "M3 4.500h14v11H3zM10.500 10h4.500v3.500h-4.500z", window: "M3 4.500h14v11H3zM3 7.500h14",
  pause: "M7 4.500v11M13 4.500v11", play: "M6.500 4v12l9.500-6z", undo: "M7.500 4 4 7.500 7.500 11M4.300 7.500h7.200a4.250 4.250 0 0 1 0 8.500H8",
  down: "M5 7.500l5 5 5-5", up: "M5 12.500l5-5 5 5", hide: "M5 10h10", close: "M5.500 5.500l9 9M14.500 5.500l-9 9",
  back: "M12 4.500 6.500 10l5.500 5.500", send: "M10 16V4.500M5 9.500l5-5 5 5", film: "M3 4.500h14v11H3zM6.500 4.500v11M13.500 4.500v11M3 10h3.500M13.500 10H17",
};
export const Svg = ({ d }: { d: string }) => <svg className="ico" viewBox="0 0 20 20" aria-hidden><path d={d} /></svg>;
export const Ico = ({ i }: { i: keyof typeof ICONS }) => <Svg d={ICONS[i]} />;

export const Logo = () => <svg className="logo" viewBox="32 48 192 160" aria-hidden>
  <path fill="currentColor" d="M59 70h34l35 86v35h-18z" /><path fill="var(--sel)" d="M163.500 70h34l-16 37.500h-33.500zM143.500 118.500h33.500L146 191h-18v-35z" /></svg>;

/** A button that is only an icon. `title` says what it does. */
export function IconBtn({ i, className = "", disabled = false, title = "", ...rest }: Native & { i: keyof typeof ICONS }) {
  return (
    <Button {...rest as object} {...{ disabled, title }} className={className} isDisabled={disabled} label={title} isIconOnly icon={<Ico i={i} />} size="sm"
      variant={className.includes("primary") ? "primary" : "ghost"} />
  );
}
