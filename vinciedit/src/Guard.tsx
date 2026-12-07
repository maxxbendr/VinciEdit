// One screen that hits an unexpected error shows a message with "Try again" instead of blanking the whole window;
// the sidebar and every other screen keep working.
import { Component, ReactNode } from "react";
import { Btn } from "./ui";

type Props = { name: string; show: boolean; children: ReactNode };
export default class Guard extends Component<Props, { error: string | null }> {
  state = { error: null as string | null };
  static getDerivedStateFromError(e: unknown) {
    return { error: e instanceof Error ? e.message : String(e) };
  }
  componentDidCatch(e: unknown) {
    console.error(`VinciEdit: the ${this.props.name} screen failed`, e);
  }
  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div className="guard" hidden={!this.props.show}>
        <div className="card">
          <b>Something went wrong on the {this.props.name} screen.</b>
          <div className="muted">This only affects what is shown here. {this.state.error.slice(0, 300)}</div>
          <div className="row"><Btn className="btn guard-retry" onClick={() => this.setState({ error: null })}>Try again</Btn></div>
        </div>
      </div>
    );
  }
}
