import type { MeetingSummary } from "../api/types";
import { formatDateOnly } from "../lib/format";
import { MeetingRow } from "./MeetingRow";

interface Props {
  meetings: MeetingSummary[];
  selectedId: string | null;
  onSelect: (id: string) => void;
  timeZone: string;
}

/** Meetings grouped under date headings, in the order the API returned them (dateless meetings come last). */
export function MeetingList({ meetings, selectedId, onSelect, timeZone }: Props) {
  return (
    <>
      {groupByDate(meetings).map(([date, group]) => (
        <section key={date ?? "none"} className="date-group" aria-label={date ? formatDateOnly(date, "heading") : "No date"}>
          <h2>{date ? formatDateOnly(date, "heading") : "No date"}</h2>
          <ul>
            {group.map((meeting) => (
              <li key={meeting.id}>
                <MeetingRow
                  meeting={meeting}
                  selected={meeting.id === selectedId}
                  onSelect={onSelect}
                  timeZone={timeZone}
                />
              </li>
            ))}
          </ul>
        </section>
      ))}
    </>
  );
}

function groupByDate(meetings: MeetingSummary[]): Array<[string | null, MeetingSummary[]]> {
  const groups: Array<[string | null, MeetingSummary[]]> = [];
  for (const meeting of meetings) {
    const last = groups[groups.length - 1];
    if (last && last[0] === meeting.date) last[1].push(meeting);
    else groups.push([meeting.date, [meeting]]);
  }
  return groups;
}
