// Browser-side run export: optionally fetches the full traces (exact prompts, raw outputs) from the server's memory,
// then downloads one JSON file. Nothing is uploaded or stored.

import { call } from './api.ts'
import { download } from './exportRecord.ts'
import { buildRunExport, runFileName, traceIds } from './runRecord.ts'
import type { FullTrace } from './types.ts'

export async function exportRun(args: Parameters<typeof buildRunExport>[0], includePrompts: boolean): Promise<void> {
  let traces: Record<string, FullTrace> | undefined
  if (includePrompts) {
    traces = {}
    for (const id of traceIds(args.results)) {
      try {
        traces[id] = await call<FullTrace>('GET', `/api/explore/traces/${id}`)
      } catch {
        /* evicted from the bounded store: the export lists the id without the prompt */
      }
    }
  }
  const e = buildRunExport({ ...args, traces })
  download(JSON.stringify(e, null, 2), runFileName(e), 'application/json')
}
