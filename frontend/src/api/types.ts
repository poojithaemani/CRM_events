// Readable names for the generated API types. Never redefine backend shapes by hand: everything here is an alias
// of src/api/schema.ts, which is generated from the backend's OpenAPI schema (npm run gen:api).
import type { components, operations } from "./schema";

type Schemas = components["schemas"];

export type UnifiedMeeting = Schemas["UnifiedMeeting"];
export type MeetingSummary = Schemas["MeetingSummary"];
export type MeetingList = Schemas["MeetingList"];
export type MeetingFields = Schemas["MeetingFields"];
export type FieldValue = Schemas["FieldValue"];
export type Conflict = Schemas["Conflict"];
export type Issue = Schemas["Issue"];
export type SourceRef = Schemas["SourceRef"];
export type DuplicateRef = Schemas["DuplicateRef"];
export type SyncReport = Schemas["SyncReport"];
export type Health = Schemas["Health"];

export type FieldName = keyof MeetingFields;
export type FieldStatus = FieldValue["status"];
export type FieldScalar = FieldValue["value"];
export type Source = NonNullable<FieldValue["source"]>;
export type MatchStatus = UnifiedMeeting["match_status"];
export type MeetingStatus = UnifiedMeeting["status"];
export type Severity = Conflict["severity"];
export type SignalName = keyof Schemas["ScoreBreakdown"];

/** Query parameters of GET /api/meetings. */
export type ListParams = NonNullable<operations["listMeetings"]["parameters"]["query"]>;
