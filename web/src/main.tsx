import { StrictMode } from "react"
import { createRoot } from "react-dom/client"
import "./index.css"
import App from "./App"
import { initTheme } from "./lib/theme"

// Light, Dark or System, remembered per browser (src/lib/theme.ts). index.html already applied
// the saved choice before first paint; this keeps "System" in step with the OS afterwards.
initTheme()

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
