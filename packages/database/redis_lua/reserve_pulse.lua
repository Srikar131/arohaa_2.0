-- reserve_pulse.lua: reserve one 30-second pulse for a call (Doc 05 section 3, FR-17, ADR-005).
--
-- Billing rules enforced here (whole paise only):
--   * One reservation per (call, pulse number). A retry after a timeout never charges twice (SC-023).
--   * A missing wallet is reported as WALLET_NOT_LOADED, never as an empty wallet (SC-022).
--   * A prepaid wallet never goes below zero. A postpaid wallet stops at its credit limit.
--   * The lease has a long TTL and a heartbeat instead of a 60-second expiry (SC-024).
--
-- All amounts are whole paise, held as exact integers. Amounts are never divided or rounded here.
--
-- KEYS[1]  wallet:{<tenant>}:bal         string, integer paise
-- KEYS[2]  call:{<tenant>}:lease:<call>  hash, the reservation record
-- KEYS[3]  calls:{<tenant>}:open         sorted set of open calls, score = last heartbeat in ms
-- KEYS[4]  wallet:{<tenant>}:rebuilt     string, present between a rebuild and its true-up
--
-- ARGV[1]  call_id
-- ARGV[2]  pulse_number (1 at call start, then 2, 3, ...), canonical decimal digits
-- ARGV[3]  pulse_cost_paise
-- ARGV[4]  billing_mode (PREPAID_WALLET or POSTPAID_ENTERPRISE)
-- ARGV[5]  credit_limit_paise (0 for prepaid)
-- ARGV[6]  lease_ttl_seconds
-- ARGV[7]  worker_address
--
-- Returns {code, balance_paise, reserved_pulses} (billing.v1.json ReserveResult):
--   PULSE_RESERVED_OK        reserved now
--   PULSE_ALREADY_RESERVED   this (call, pulse) was already held; nothing charged
--   INSUFFICIENT_FUNDS       the mode's limit is not met; nothing charged
--   WALLET_NOT_LOADED        the wallet key is missing; trigger a rebuild, not low-balance routing
--   LEASE_SETTLED            the call was already closed; nothing charged

local wallet_key = KEYS[1]
local lease_key = KEYS[2]
local open_key = KEYS[3]
local rebuilt_key = KEYS[4]

local call_id = ARGV[1]
local pulse_number = ARGV[2]
local mode = ARGV[4]
local worker_address = ARGV[7]

local function positive_digits(value, name)
  if not value or #value > 15 or not string.match(value, '^[1-9][0-9]*$') then
    error('invalid ' .. name)
  end
  return tonumber(value)
end

local function digits(value, name)
  if not value or #value > 15 or not string.match(value, '^[0-9]+$') then
    error('invalid ' .. name)
  end
  return tonumber(value)
end

local function balance_of(raw)
  if #raw > 15 or not string.match(raw, '^-?[0-9]+$') then
    error('corrupt wallet balance')
  end
  return tonumber(raw)
end

local pulse_index = positive_digits(pulse_number, 'pulse_number')
local requested_cost = positive_digits(ARGV[3], 'pulse_cost_paise')
local credit_limit = digits(ARGV[5], 'credit_limit_paise')
local lease_ttl = positive_digits(ARGV[6], 'lease_ttl_seconds')
if mode ~= 'PREPAID_WALLET' and mode ~= 'POSTPAID_ENTERPRISE' then
  error('invalid billing_mode')
end

local pulse_field = 'pulse_' .. pulse_number

-- A pulse is only "held" while the lease is open, so the settled check comes first: a late retry
-- of a pulse that was already held and settled reports LEASE_SETTLED, not PULSE_ALREADY_RESERVED.
local settled = redis.call('HGET', lease_key, 'settled')
local held_pulses = tonumber(redis.call('HGET', lease_key, 'reserved_pulses') or '0')
local raw_balance = redis.call('GET', wallet_key)
local balance = 0
if raw_balance then
  balance = balance_of(raw_balance)
end

if settled then
  return {'LEASE_SETTLED', balance, held_pulses}
end

if redis.call('HEXISTS', lease_key, pulse_field) == 1 then
  return {'PULSE_ALREADY_RESERVED', balance, held_pulses}
end

if not raw_balance then
  return {'WALLET_NOT_LOADED', 0, held_pulses}
end

-- The pulse cost is fixed for the whole call by the first reservation.
local cost = requested_cost
local stored_cost = redis.call('HGET', lease_key, 'pulse_cost_paise')
if stored_cost then
  cost = positive_digits(stored_cost, 'stored pulse_cost_paise')
end

local available = balance
if mode == 'POSTPAID_ENTERPRISE' then
  available = balance + credit_limit
end
if available < cost then
  return {'INSUFFICIENT_FUNDS', balance, held_pulses}
end

local cost_text = string.format('%d', cost)
local time = redis.call('TIME')
local now_ms = time[1] .. string.sub(string.format('%06d', tonumber(time[2])), 1, 3)

local new_balance = redis.call('DECRBY', wallet_key, cost_text)
redis.call('HSET', lease_key,
  pulse_field, now_ms,
  'heartbeat_ms', now_ms,
  'worker_address', worker_address,
  'pulse_cost_paise', cost_text,
  'billing_mode', mode)
redis.call('HSETNX', lease_key, 'turn_count', '0')
-- A lease that appears for a pulse after the first means Redis lost the earlier reservations
-- (ADR-005): the worker must settle through the direct path.
if held_pulses == 0 and pulse_index > 1 then
  redis.call('HSET', lease_key, 'recovered', '1')
end
redis.call('HINCRBY', lease_key, 'reserved_paise', cost_text)
local reserved_pulses = redis.call('HINCRBY', lease_key, 'reserved_pulses', 1)
redis.call('EXPIRE', lease_key, lease_ttl)
redis.call('ZADD', open_key, now_ms, call_id)

if redis.call('EXISTS', rebuilt_key) == 1 then
  redis.call('INCR', rebuilt_key)
end

return {'PULSE_RESERVED_OK', new_balance, reserved_pulses}
