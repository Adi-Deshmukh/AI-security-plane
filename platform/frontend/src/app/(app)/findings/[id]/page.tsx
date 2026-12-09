import { FindingDetailView } from "@/components/findings/finding-detail-view";

export default async function FindingDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <FindingDetailView findingId={id} />;
}
