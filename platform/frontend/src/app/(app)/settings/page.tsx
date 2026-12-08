import { PageHeader } from "@/components/page-header";
import { SettingsView } from "@/components/settings/settings-view";

export default function SettingsPage() {
  return (
    <div className="mx-auto w-full max-w-3xl">
      <PageHeader
        title="Settings"
        description="GitHub token, AI provider and scanning preferences. Secrets are write-only."
      />
      <SettingsView />
    </div>
  );
}
