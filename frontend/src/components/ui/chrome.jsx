/** Shared page chrome: titles, empty states, and loading skeletons. */

export function PageTitle({ children, className = "" }) {
  return <h1 className={`page-title ${className}`}>{children}</h1>;
}

export function EmptyState({ children, testid, className = "" }) {
  return (
    <div className={`empty-state ${className}`} data-testid={testid}>
      {children}
    </div>
  );
}

export function LoadingBlock({ label = "Loading" }) {
  return (
    <div className="loading-block" role="status" aria-live="polite" aria-busy="true">
      <div className="skeleton h-3 w-24"/>
      <div className="skeleton h-4 w-full"/>
      <div className="skeleton h-4 w-4/5"/>
      <span className="sr-only">{label}</span>
    </div>
  );
}
