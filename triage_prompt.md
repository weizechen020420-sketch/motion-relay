~~~text
You are a shift lead reviewing paired sender and receiver SQLite exports. Use only the table below. Do not use tools, read files, or write files. Return only a JSON array, one object per row, exactly {"id":"Txx","action":"...","evidence":["..."]}. Choose one immediate action for each row. MATCH means all issued keys accounted for with no outstanding work, EMPTY means no traffic, WAIT respects active reservations, SEND allows new work, RECLAIM takes expired work, INVESTIGATE holds work for a discrepancy. Evidence must be a nonempty set of decisive reason codes from matched, active, ready, expired, orphan, conflict, missing, unexpected, empty. Include all discrepancies that justify a hold. Otherwise give only the primary reason for your chosen action. An orphan is a reservation with no matching pending event. A conflict is a mismatched payload. An awaiting_ack row exists at both ends and still needs confirmation. Every row is an independent synthetic case. The ID format is T followed by two digits.
id issued stored confirmed awaiting_ack unsent missing unexpected conflict ready active expired orphan
T01 1 1 0 1 0 0 0 0 0 0 1 0
T02 3 3 3 0 0 0 0 0 0 0 0 0
T03 3 3 3 0 0 0 0 0 0 0 0 1
T04 2 0 0 0 2 0 0 0 1 1 0 0
T05 3 3 2 0 0 1 1 0 0 0 0 0
T06 1 1 0 0 0 0 0 1 0 1 0 0
T07 0 0 0 0 0 0 0 0 0 0 0 0
T08 3 3 2 1 0 0 0 0 0 1 0 0
T09 3 4 3 0 0 0 1 0 0 0 0 0
T10 3 2 2 0 1 0 0 0 1 0 0 0
T11 3 2 2 0 0 1 0 0 0 0 0 0
T12 3 3 2 0 0 0 0 1 1 0 0 0
T13 2 0 0 0 2 0 0 0 0 1 1 0
T14 4 4 4 0 0 0 0 0 0 0 0 0
~~~
