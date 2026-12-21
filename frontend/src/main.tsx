import React, { Component } from "react";
import type { ErrorInfo, ReactNode } from "react";
import ReactDOM from "react-dom/client";
import { Button, Text } from "@fluentui/react-components";
import App from "./App";
import { Widget } from "./activity/Widget";
import { ThemeRoot } from "./theme";
import "./styles.css";

class AppErrorBoundary extends Component<
  { children: ReactNode },
  { failed: boolean }
> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("Coworker UI crashed", error, info.componentStack);
  }

  render() {
    if (this.state.failed) {
      return (
        <main className="grid min-h-dvh place-items-center bg-canvas p-8">
          <section className="flex w-full max-w-[500px] flex-col gap-3.5 rounded-[18px] border border-line bg-surface p-7 shadow-pop">
            <Text as="h1" size={600} weight="semibold">This view ran into a problem</Text>
            <Text className="text-muted!">
              Your project and chat history are still saved locally. Reload the app to continue.
            </Text>
            <Button appearance="primary" onClick={() => window.location.reload()}>
              Reload Coworker
            </Button>
          </section>
        </main>
      );
    }
    return this.props.children;
  }
}

// The floating recorder is a second window of the same app; "#widget" also lets it run in a browser tab.
const isWidget = window.location.hash === "#widget" || new URLSearchParams(window.location.search).get("window") === "widget";
if (isWidget) document.documentElement.classList.add("widget-window");

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <ThemeRoot>
      <AppErrorBoundary>{isWidget ? <Widget /> : <App />}</AppErrorBoundary>
    </ThemeRoot>
  </React.StrictMode>,
);
