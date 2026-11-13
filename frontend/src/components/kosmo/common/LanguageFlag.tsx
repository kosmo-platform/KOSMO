import type { Language } from "@/lib/translation";

/** Vector flags avoid differences between system emoji fonts. */
export function LanguageFlag({
  language,
  className = "h-6 w-9",
}: {
  language: Language;
  className?: string;
}) {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 36 24"
      className={`shrink-0 rounded-md ring-1 ring-black/10 shadow-xs ${className}`}
    >
      {language === "es" ? (
        <>
          <path fill="#AA151B" d="M0 0h36v24H0z" />
          <path fill="#F1BF00" d="M0 6h36v12H0z" />
          <path fill="#AA151B" d="M9 10h5v5H9z" />
          <path fill="#F8E8B0" d="M10 10h3v3h-3z" />
        </>
      ) : (
        <>
          <path fill="#fff" d="M0 0h36v24H0z" />
          {[0, 4, 8, 12, 16, 20].map((y) => (
            <path key={y} fill="#B22234" d={`M0 ${y}h36v2H0z`} />
          ))}
          <path fill="#3C3B6E" d="M0 0h16v13H0z" />
          {[3, 7, 11].flatMap((y) =>
            [3, 7, 11, 14].map((x) => (
              <circle key={`${x}-${y}`} cx={x} cy={y} r="0.65" fill="#fff" />
            )),
          )}
        </>
      )}
    </svg>
  );
}
