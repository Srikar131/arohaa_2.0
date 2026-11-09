-- heartbeat_lease.lua: a live worker refreshes its lease (ADR-005, SC-024).
--
-- Without this check a late heartbeat could put a settled call back in the open set.
--
-- KEYS[1]  call:{<tenant>}:lease:<call>
-- KEYS[2]  calls:{<tenant>}:open
--
-- ARGV[1]  call_id
-- ARGV[2]  lease_ttl_seconds
-- ARGV[3]  turn_count
--
-- Returns {code, heartbeat_ms}:
--   HEARTBEAT_OK     recorded; heartbeat_ms is the Redis server's time
--   LEASE_SETTLED    the call was already closed; the worker should stop
--   LEASE_NOT_FOUND  no lease; Redis lost it, continue and settle through the direct path

local lease_key = KEYS[1]
local open_key = KEYS[2]
local call_id = ARGV[1]

if not string.match(ARGV[2] or '', '^[1-9][0-9]*$') or #ARGV[2] > 15 then
  error('invalid lease_ttl_seconds')
end
if not string.match(ARGV[3] or '', '^[0-9]+$') or #ARGV[3] > 15 then
  error('invalid turn_count')
end

if redis.call('HGET', lease_key, 'settled') then
  return {'LEASE_SETTLED', '0'}
end
if redis.call('EXISTS', lease_key) == 0 then
  return {'LEASE_NOT_FOUND', '0'}
end

local time = redis.call('TIME')
local now_ms = time[1] .. string.sub(string.format('%06d', tonumber(time[2])), 1, 3)

redis.call('HSET', lease_key, 'heartbeat_ms', now_ms, 'turn_count', ARGV[3])
redis.call('EXPIRE', lease_key, ARGV[2])
redis.call('ZADD', open_key, 'XX', now_ms, call_id)

return {'HEARTBEAT_OK', now_ms}
