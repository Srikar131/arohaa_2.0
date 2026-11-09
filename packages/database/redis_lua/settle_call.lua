-- settle_call.lua: close a call and return its unstarted pulses (ADR-005, FR-17, SC-028).
--
-- All at once: refunds pulses that never started, marks the lease settled, removes the call
-- from the open set and appends a CallSettlement to the tenant's stream. Settling twice is a
-- no-op. Billed pulses are capped at reserved pulses.
--
-- A lease recreated after Redis lost the earlier reservations cannot be billed from Redis.
-- It is closed without a refund and without a stream entry, and the worker settles through
-- the direct PostgreSQL path (ADR-005 rebuild step 4).
--
-- Whole paise only. Pulses are counted by repeated subtraction, so no amount is divided.
--
-- KEYS[1]  wallet:{<tenant>}:bal
-- KEYS[2]  call:{<tenant>}:lease:<call>
-- KEYS[3]  calls:{<tenant>}:open
-- KEYS[4]  billing:{<tenant>}:settlements
-- KEYS[5]  wallet:{<tenant>}:rebuilt
--
-- ARGV[1]  event_id (UUID of this settlement)
-- ARGV[2]  tenant_id
-- ARGV[3]  call_id
-- ARGV[4]  answered_seconds
-- ARGV[5]  ended_at (ISO 8601)
-- ARGV[6]  settled_by (WORKER or RECONCILER)
-- ARGV[7]  lease_ttl_seconds
-- ARGV[8]  expected_heartbeat_ms, or '' for a worker. The reconciler passes the heartbeat it
--          read, so a worker that came back in the meantime is not settled.
--
-- Returns {code, balance_paise, billed_pulses, charged_paise, refund_paise}:
--   SETTLED            settled now
--   ALREADY_SETTLED    a previous settlement stands; its figures are returned
--   LEASE_NOT_FOUND    no lease in Redis; use the direct path
--   LEASE_RECOVERED    lease was recreated after a Redis loss; closed, use the direct path
--   HEARTBEAT_ADVANCED the worker heartbeat moved since the reconciler read it; not settled

local wallet_key = KEYS[1]
local lease_key = KEYS[2]
local open_key = KEYS[3]
local stream_key = KEYS[4]
local rebuilt_key = KEYS[5]

local event_id = ARGV[1]
local tenant_id = ARGV[2]
local call_id = ARGV[3]
local ended_at = ARGV[5]
local settled_by = ARGV[6]
local expected_heartbeat = ARGV[8]

local function digits(value, name)
  if not value or #value > 15 or not string.match(value, '^[0-9]+$') then
    error('invalid ' .. name)
  end
  return tonumber(value)
end

local function integer_text(number)
  return string.format('%d', number)
end

local function uuid(value, name)
  if not string.match(value, '^%x%x%x%x%x%x%x%x%-%x%x%x%x%-%x%x%x%x%-%x%x%x%x%-%x%x%x%x%x%x%x%x%x%x%x%x$') then
    error('invalid ' .. name)
  end
end

local answered_seconds = digits(ARGV[4], 'answered_seconds')
local lease_ttl = digits(ARGV[7], 'lease_ttl_seconds')
uuid(event_id, 'event_id')
uuid(tenant_id, 'tenant_id')
uuid(call_id, 'call_id')
if not string.match(ended_at, '^[0-9TZ:.+-]+$') then
  error('invalid ended_at')
end
if settled_by ~= 'WORKER' and settled_by ~= 'RECONCILER' then
  error('invalid settled_by')
end

local raw_balance = redis.call('GET', wallet_key)
local balance = 0
if raw_balance then
  if #raw_balance > 15 or not string.match(raw_balance, '^-?[0-9]+$') then
    error('corrupt wallet balance')
  end
  balance = tonumber(raw_balance)
end

local previous = redis.call('HGET', lease_key, 'settled')
if previous == 'RECOVERED' then
  -- A retry after a timeout must get the same answer, so the worker still takes the direct path.
  return {'LEASE_RECOVERED', balance, 0, 0, 0}
end
if previous then
  local billed = redis.call('HGET', lease_key, 'billed_pulses') or '0'
  local charged = redis.call('HGET', lease_key, 'charged_paise') or '0'
  local refund = redis.call('HGET', lease_key, 'refund_paise') or '0'
  return {'ALREADY_SETTLED', balance, tonumber(billed), tonumber(charged), tonumber(refund)}
end

if redis.call('EXISTS', lease_key) == 0 then
  return {'LEASE_NOT_FOUND', balance, 0, 0, 0}
end

if expected_heartbeat ~= '' and redis.call('HGET', lease_key, 'heartbeat_ms') ~= expected_heartbeat then
  return {'HEARTBEAT_ADVANCED', balance, 0, 0, 0}
end

if redis.call('HGET', lease_key, 'recovered') then
  redis.call('HSET', lease_key, 'settled', 'RECOVERED')
  redis.call('EXPIRE', lease_key, lease_ttl)
  redis.call('ZREM', open_key, call_id)
  return {'LEASE_RECOVERED', balance, 0, 0, 0}
end

local reserved = digits(redis.call('HGET', lease_key, 'reserved_pulses'), 'reserved_pulses')
local cost = digits(redis.call('HGET', lease_key, 'pulse_cost_paise'), 'pulse_cost_paise')
local mode = redis.call('HGET', lease_key, 'billing_mode')

-- billed = ceil(answered / 30), minimum 1 for an answered call, capped at reserved (SC-028).
local billed = 0
local remaining = answered_seconds
while remaining > 0 and billed < reserved do
  billed = billed + 1
  remaining = remaining - 30
end

local charged = billed * cost
local refund = (reserved - billed) * cost

-- If the wallet key is gone the refund cannot reach Redis. The ledger still bills correctly and
-- the rebuild and true-up restore the exact balance.
if refund > 0 and raw_balance then
  balance = redis.call('INCRBY', wallet_key, integer_text(refund))
end

redis.call('HSET', lease_key,
  'settled', settled_by,
  'billed_pulses', integer_text(billed),
  'charged_paise', integer_text(charged),
  'refund_paise', integer_text(refund),
  'answered_seconds', integer_text(answered_seconds))
redis.call('EXPIRE', lease_key, lease_ttl)
redis.call('ZREM', open_key, call_id)

-- Built by hand from validated values. cjson would write numbers with limited precision.
local event = '{"event_id":"' .. event_id
  .. '","tenant_id":"' .. tenant_id
  .. '","call_id":"' .. call_id
  .. '","billing_mode":"' .. mode
  .. '","pulse_cost_paise":' .. integer_text(cost)
  .. ',"reserved_pulses":' .. integer_text(reserved)
  .. ',"billed_pulses":' .. integer_text(billed)
  .. ',"charged_paise":' .. integer_text(charged)
  .. ',"refund_paise":' .. integer_text(refund)
  .. ',"answered_seconds":' .. integer_text(answered_seconds)
  .. ',"ended_at":"' .. ended_at
  .. '","settled_by":"' .. settled_by .. '"}'
redis.call('XADD', stream_key, '*', 'event', event)

if redis.call('EXISTS', rebuilt_key) == 1 then
  redis.call('INCR', rebuilt_key)
end

return {'SETTLED', balance, billed, charged, refund}
