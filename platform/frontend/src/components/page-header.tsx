export function PageHeader({ title, description }: { title: string; description: string }) {
  return (
    <div className="mb-6 flex flex-col gap-1">
      <h1 className="text-[1.75rem] leading-9 font-medium tracking-[-0.02em]">{title}</h1>
      <p className="text-sm leading-5 text-muted-foreground">{description}</p>
    </div>
  );
}
