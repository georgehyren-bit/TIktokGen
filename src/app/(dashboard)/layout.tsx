import { Sidebar } from '@/components/Sidebar';
import type { ReactNode } from 'react';

export default function DashboardLayout({
  children
}: Readonly<{
  children: ReactNode;
}>) {
  return (
    <div className="min-h-screen flex">
      <Sidebar />
      <main className="flex-1">
        <div className="mx-auto max-w-5xl p-6">{children}</div>
      </main>
    </div>
  );
}
