-- One ungrouped count(DISTINCT) on a nearly unique column of 48-byte strings, two days.
SELECT count(DISTINCT event_id) AS n FROM big.d.events WHERE ts >= TIMESTAMPTZ '2025-11-07 00:00:00+00';
