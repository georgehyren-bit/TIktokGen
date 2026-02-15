import type { ReactNode } from 'react';

export function Card({
  children
}: Readonly<{
  children: ReactNode;
}>) {
  return (
    <div className="rounded-xl border border-white/10 bg-white/5 p-5">
      {children}
    </div>
  );
}
