// Read responses of GET /corrections and GET /corrections/{id}, in the shapes the change-impact
// contract names, over the bundled fictional worlds. The web codes against these until the
// server serves the reads.

import list from "./corrections.json"
import k0001 from "./K-0001.json"

export const correctionsList = list
export const correctionDetail = { "K-0001": k0001 } as const
