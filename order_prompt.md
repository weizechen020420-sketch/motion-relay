~~~text
You are a shift lead reviewing paired sender and receiver SQLite exports. Use only the table below. Do not use tools, read files, or write files. Return only a JSON array, one object per row, exactly {"id":"Txx","action":"...","evidence":["..."]}. Choose one immediate action for each row. MATCH means all issued keys accounted for with no outstanding work, EMPTY means no traffic, WAIT respects active reservations, SEND allows new work, RECLAIM takes expired work, INVESTIGATE holds work for a discrepancy. Evidence must be a nonempty set of decisive reason codes from matched, active, ready, expired, orphan, conflict, missing, unexpected, empty. Include all discrepancies that justify a hold. Otherwise give only the primary reason for your chosen action. An orphan is a reservation with no matching pending event. A conflict is a mismatched payload. An awaiting_ack row exists at both ends and still needs confirmation. Every row is an independent synthetic case. The ID format is T followed by two digits.
id issued stored confirmed awaiting_ack unsent missing unexpected conflict ready active expired orphan
T41 3 3 2 1 0 0 0 0 0 1 0 0
T46 3 3 2 0 0 0 0 1 1 0 0 0
T51 1 1 0 1 0 0 0 0 0 0 1 0
T42 3 2 2 0 0 1 0 0 0 0 0 0
T47 2 0 0 0 2 0 0 0 1 1 0 0
T52 2 0 0 0 2 0 0 0 0 1 1 0
T43 3 4 3 0 0 0 1 0 0 0 0 0
T48 3 3 3 0 0 0 0 0 0 0 0 0
T53 4 4 4 0 0 0 0 0 0 0 0 0
T44 3 3 3 0 0 0 0 0 0 0 0 1
T49 1 1 0 0 0 0 0 1 0 1 0 0
T54 3 3 2 0 0 1 1 0 0 0 0 0
T45 0 0 0 0 0 0 0 0 0 0 0 0
T50 3 2 2 0 1 0 0 0 1 0 0 0
~~~
