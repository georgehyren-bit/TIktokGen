import type {
  ButtonHTMLAttributes,
  InputHTMLAttributes,
  ReactNode,
  SelectHTMLAttributes
} from 'react';

export function Label({
  children
}: Readonly<{
  children: ReactNode;
}>) {
  return <div className="text-xs font-medium text-white/70">{children}</div>;
}

export function Input(
  props: InputHTMLAttributes<HTMLInputElement>
) {
  return (
    <input
      {...props}
      className={
        'mt-1 w-full rounded-md border border-white/10 bg-bg-800 px-3 py-2 text-sm text-white placeholder:text-white/30 outline-none focus:border-white/30 ' +
        (props.className ?? '')
      }
    />
  );
}

export function Select(
  props: SelectHTMLAttributes<HTMLSelectElement>
) {
  return (
    <select
      {...props}
      className={
        'mt-1 w-full rounded-md border border-white/10 bg-bg-800 px-3 py-2 text-sm text-white outline-none focus:border-white/30 ' +
        (props.className ?? '')
      }
    />
  );
}

export function Button({
  children,
  variant = 'primary',
  ...props
}: Readonly<
  {
    children: ReactNode;
    variant?: 'primary' | 'secondary' | 'danger';
  } & ButtonHTMLAttributes<HTMLButtonElement>
>) {
  const base =
    'inline-flex items-center justify-center rounded-md px-4 py-2 text-sm font-medium transition disabled:opacity-50 disabled:cursor-not-allowed';

  const styles =
    variant === 'primary'
      ? 'bg-white text-black hover:bg-white/90'
      : variant === 'danger'
        ? 'bg-red-500 text-white hover:bg-red-400'
        : 'bg-white/10 text-white hover:bg-white/15';

  return (
    <button {...props} className={`${base} ${styles} ${props.className ?? ''}`}>
      {children}
    </button>
  );
}
