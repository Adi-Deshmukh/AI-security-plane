import { ConfigurationCard } from "@/components/dashboard/configuration-card";
import { FindingsCard } from "@/components/dashboard/findings-card";
import { RepositoriesCard } from "@/components/dashboard/repositories-card";
import { HealthCard } from "@/components/health-card";
import { PageHeader } from "@/components/page-header";

export default function DashboardPage() {
  return (
    <div className="mx-auto w-full max-w-7xl">
      <PageHeader title="Dashboard" description="System status, connected repositories and open findings." />
      {/* Reading order stays Configuration, System health, Repositories, Open findings
          (D-30); hierarchy comes from width: open findings take the wide column. */}
      <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-2">
        <ConfigurationCard />
        <HealthCard />
      </div>
      <div className="mt-6 grid grid-cols-1 items-start gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]">
        <RepositoriesCard />
        <FindingsCard />
      </div>
    </div>
  );
}
