import { Monitor, Moon, Sun } from "lucide-react"
import { cn } from "@/lib/utils"
import { useThemeChoice, type ThemeChoice } from "@/lib/theme"

const OPTIONS: { value: ThemeChoice; label: string; Icon: typeof Sun }[] = [
  { value: "light", label: "Light", Icon: Sun },
  { value: "dark", label: "Dark", Icon: Moon },
  { value: "system", label: "System", Icon: Monitor },
]

/** Light / Dark / System, as a small three-way switch. Remembered per browser. */
export function ThemeToggle({ className }: { className?: string }) {
  const [choice, setChoice] = useThemeChoice()
  return (
    <div role="group" aria-label="Theme" className={cn("flex items-center gap-0.5 rounded-md border bg-background p-0.5", className)}>
      {OPTIONS.map(({ value, label, Icon }) => (
        <button
          key={value}
          type="button"
          aria-pressed={choice === value}
          aria-label={`${label} theme`}
          title={value === "system" ? "Match the system setting" : `${label} theme`}
          onClick={() => setChoice(value)}
          className={cn(
            "flex h-7 flex-1 items-center justify-center gap-1.5 rounded px-2 text-xs text-muted-foreground transition-colors",
            "hover:text-foreground focus-visible:outline-2 focus-visible:outline-ring",
            choice === value && "bg-muted font-medium text-foreground",
          )}
        >
          <Icon className="size-3.5" aria-hidden />
          <span>{label}</span>
        </button>
      ))}
    </div>
  )
}
