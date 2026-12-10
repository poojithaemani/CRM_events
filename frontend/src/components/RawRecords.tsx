import type { SourceRef } from "../api/types";
import { SOURCE_LABEL } from "../lib/labels";

/** The original source records, exactly as received. */
export function RawRecords({ sources }: { sources: SourceRef[] }) {
  return (
    <>
      {sources.map((source) => (
        <details key={`${source.system}-${source.id}`}>
          <summary>
            {SOURCE_LABEL[source.system]} {source.id} (raw)
          </summary>
          <pre>{JSON.stringify(source.raw, null, 2)}</pre>
        </details>
      ))}
    </>
  );
}
