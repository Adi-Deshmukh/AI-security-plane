import { RepositoryDetailView } from "@/components/repositories/repository-detail-view";

export default async function RepositoryDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <RepositoryDetailView repositoryId={id} />;
}
