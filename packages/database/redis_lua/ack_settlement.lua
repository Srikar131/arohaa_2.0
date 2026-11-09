-- ack_settlement.lua: acknowledge and remove a settlement stream entry (ADR-005).
--
-- Called by the settler only after its PostgreSQL transaction commits. Acknowledging and
-- deleting together keeps the stream's length equal to the number of settlements not yet in
-- the journal, which is what the true-up checks.
--
-- KEYS[1]  billing:{<tenant>}:settlements
--
-- ARGV[1]  consumer group
-- ARGV[2]  stream entry id
--
-- Returns the number of entries acknowledged (0 if this entry was already gone).

local acknowledged = redis.call('XACK', KEYS[1], ARGV[1], ARGV[2])
redis.call('XDEL', KEYS[1], ARGV[2])
return acknowledged
