import { Button, Text } from "@fluentui/react-components";

interface ErrorBannerProps {
  message: string;
  onDismiss: () => void;
}

export function ErrorBanner({ message, onDismiss }: ErrorBannerProps) {
  return (
    <div className="mx-5 mt-3 flex items-center justify-between gap-3.5 rounded-xl border border-err-line bg-err-bg px-3.5 py-2.5 text-err-text" role="alert">
      <Text>{message}</Text>
      <Button appearance="subtle" onClick={onDismiss}>
        Dismiss
      </Button>
    </div>
  );
}
