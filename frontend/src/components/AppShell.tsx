import type { ReactNode } from "react";
import { Text } from "@fluentui/react-components";

interface AppShellProps {
  sidebar: ReactNode;
  topbarRight?: ReactNode;
  children: ReactNode;
}

export function AppShell({ sidebar, topbarRight, children }: AppShellProps) {
  return (
    <div className="flex h-dvh w-full flex-col overflow-hidden">
      <header className="flex h-[60px] shrink-0 items-center gap-3 border-b border-line bg-surface px-5">
        <div className="grid size-9 shrink-0 place-items-center rounded-xl bg-linear-to-br from-accent to-accent-strong text-[19px] font-bold tracking-tighter text-on-accent shadow-card" aria-hidden="true">C</div>
        <div className="flex flex-col leading-tight max-[860px]:hidden">
          <Text weight="semibold" size={400}>Coworker</Text>
          <Text className="text-muted!" size={200}>Local project workspace</Text>
        </div>
        <div className="ml-auto flex min-w-0 items-center gap-1.5 text-muted">
          {topbarRight}
          <span className="ml-2 size-2 shrink-0 rounded-full bg-ok ring-[3px] ring-ok/20 max-[1100px]:hidden" aria-hidden="true" />
          <Text size={200} className="whitespace-nowrap max-[1100px]:hidden">On this device</Text>
        </div>
      </header>
      <div className="flex min-h-0 flex-1">
        {sidebar}
        <main className="min-h-0 min-w-0 flex-1 overflow-hidden">{children}</main>
      </div>
    </div>
  );
}
