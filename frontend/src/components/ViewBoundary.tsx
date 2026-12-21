import { Component } from "react";
import type { ErrorInfo, ReactNode } from "react";
import { Button, Text } from "@fluentui/react-components";

interface Props {
  label: string;
  /** When this changes the boundary resets, so navigating away recovers from a crashed view. */
  resetKey?: string;
  children: ReactNode;
}

/** Contains a crash to one view instead of blanking the whole app, and shows what failed. */
export class ViewBoundary extends Component<Props, { error: Error | null }> {
  state = { error: null as Error | null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error(`${this.props.label} crashed`, error, info.componentStack);
  }

  componentDidUpdate(previous: Props) {
    if (this.state.error && previous.resetKey !== this.props.resetKey) this.setState({ error: null });
  }

  render() {
    const { error } = this.state;
    if (!error) return this.props.children;
    return (
      <div role="alert" className="mx-auto mt-16 flex max-w-[560px] flex-col gap-3 rounded-card border border-err-line bg-err-bg p-6 text-err-text">
        <Text as="h2" size={500} weight="semibold">The {this.props.label} hit a problem</Text>
        <Text>Everything else still works and your data is safe.</Text>
        <code className="rounded-lg bg-surface p-2.5 text-xs text-ink [overflow-wrap:anywhere]">{error.message}</code>
        <Text size={200}>
          If you just updated Coworker, the background API may still be running the old version — fully quit and
          restart the app.
        </Text>
        <div>
          <Button appearance="primary" onClick={() => this.setState({ error: null })}>Try again</Button>
        </div>
      </div>
    );
  }
}
