import { ConfigurationCard } from "@/components/dashboard/configuration-card";
import { FindingsCard } from "@/components/dashboard/findings-card";
import { RepositoriesCard } from "@/components/dashboard/repositories-card";
import { HealthCard } from "@/components/health-card";
import { PageHeader } from "@/components/page-header";

export default function DashboardPage() {
  return (
    <div className="mx-auto w-full max-w-7xl">
      <PageHeader title="Dashboard" description="Current system status and configuration." />
      <div className="grid grid-cols-1 gap-6 md:grid-cols-2 xl:grid-cols-3">
        <ConfigurationCard />
        <HealthCard />
        <RepositoriesCard />
        <FindingsCard />
      </div>
    </div>
  );
}
