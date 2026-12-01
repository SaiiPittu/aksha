// Synthetic fixtures: read responses for every kind the shipped agents save, over the
// bundled fictional worlds (SYN- identifiers, .example hosts). The live runs in
// examples/live (wrapped as read responses), and fake-model runs read through the API.
// Groups: live-research, live-patent, live-patent-first-run, fake-research, fake-patent,
// fake-notes-triage.

import type { ArtifactDetail } from "@/api"

const files = import.meta.glob<{ default: ArtifactDetail }>("./*/*.json", { eager: true })

export interface Fixture { name: string; group: string; detail: ArtifactDetail }

export const fixtures: Fixture[] = Object.entries(files)
  .map(([path, mod]) => {
    const [, group, file] = path.split("/")
    return { name: `${group}/${file.replace(/\.json$/, "")}`, group, detail: mod.default }
  })
  .sort((a, b) => a.name.localeCompare(b.name))

export const fixture = (name: string): Fixture => {
  const f = fixtures.find((x) => x.name === name)
  if (!f) throw new Error(`no fixture ${name}`)
  return f
}
