// Real GET /graph and GET /impact responses from the change-impact reads (PR #150), saved from
// a fake-mode `aksha serve` after the e2e flow: the patent conversation over the bundled
// fictional stillroom world, then its v2 change set re-uploaded (two moved dates, one new
// publication), then a correction to one engineering note.
//   graph.json                        the session's graph at as_of_seq 1187: the packet's diff review open
//   impact-source-change.json         the input change set at as_of_seq 1187, mid-rebuild
//   impact-source-change-later.json   the same change once every rebuild ended
//   impact-correction.json            an applied correction (K-0001), its rebuild still running
//   impact-not-applied.json           the 409 for a correction proposed but not applied (K-0002)

const files = import.meta.glob<{ default: unknown }>("./*.json", { eager: true })

export function impactFixture(name: "graph" | "impact-source-change" | "impact-source-change-later" | "impact-correction" | "impact-not-applied"): unknown {
  const f = files[`./${name}.json`]
  if (!f) throw new Error(`no fixture ${name}`)
  return structuredClone(f.default)
}
