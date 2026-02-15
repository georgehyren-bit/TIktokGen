import Link from 'next/link';

const nav = [
  { href: '/create-video', label: 'Create Video' },
  { href: '/assets/music', label: 'Music' },
  { href: '/assets/images', label: 'Images' },
  { href: '/assets/intros', label: 'Intros' }
];

export function Sidebar() {
  return (
    <aside className="w-64 shrink-0 border-r border-white/10 bg-bg-800">
      <div className="px-4 py-5 border-b border-white/10">
        <div className="text-sm font-semibold tracking-wide text-white">
          TikTok Generator
        </div>
        <div className="text-xs text-white/60">Dashboard</div>
      </div>

      <nav className="p-3">
        <div className="space-y-1">
          {nav.map((item) => (
            <Link
              key={item.href}
              href={item.href}
              className="block rounded-md px-3 py-2 text-sm text-white/80 hover:text-white hover:bg-white/5"
            >
              {item.label}
            </Link>
          ))}
        </div>
      </nav>
    </aside>
  );
}
