export function PageHeader({ title, description }: { title: string; description: string }) {
  return (
    <div className="mb-4">
      <h1 className="text-2xl leading-8 font-semibold">{title}</h1>
      <p className="text-sm leading-5 text-muted-foreground">{description}</p>
    </div>
  );
}
