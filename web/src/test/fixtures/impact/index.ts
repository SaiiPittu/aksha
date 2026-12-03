// Read responses for GET /graph and GET /impact, written from the change-impact contract
// over the bundled fictional stillroom world and its v2 change set (the CLI demo's numbers:
// 17 rebuilt, 17 kept, 27 if keyed on every read). Until the server serves these reads, the
// web code is built and tested against them.
//   graph.json                        the session's graph while the packet's diff review is open
//   impact-source-change.json         the input change set (source.changed seq 4100), mid-rebuild
//   impact-source-change-later.json   the same change once the review is accepted
//   impact-correction.json            an applied correction (K-0001)

const files = import.meta.glob<{ default: unknown }>("./*.json", { eager: true })

export function impactFixture(name: "graph" | "impact-source-change" | "impact-source-change-later" | "impact-correction"): unknown {
  const f = files[`./${name}.json`]
  if (!f) throw new Error(`no fixture ${name}`)
  return structuredClone(f.default)
}
