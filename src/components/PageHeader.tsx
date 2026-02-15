export function PageHeader({
  title,
  subtitle
}: Readonly<{ title: string; subtitle?: string }>) {
  return (
    <div className="mb-6">
      <div className="text-xl font-semibold text-white">{title}</div>
      {subtitle ? <div className="mt-1 text-sm text-white/60">{subtitle}</div> : null}
    </div>
  );
}
