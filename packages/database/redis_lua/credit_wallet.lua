-- credit_wallet.lua: apply a wallet top-up exactly once per event (ADR-005).
--
-- A top-up reaches Redis after its journal entry is committed, through the outbox relay.
-- The applied marker makes a replayed or duplicated delivery a no-op.
--
-- If the wallet key is missing, the credit is refused with WALLET_NOT_LOADED and the relay
-- retries later. Creating the key here would make a rebuild skip it: load_wallet.lua only
-- sets a balance if none exists, so the wallet would hold only this one top-up.
--
-- KEYS[1]  wallet:{<tenant>}:bal
-- KEYS[2]  wallet:{<tenant>}:applied:<event>
-- KEYS[3]  wallet:{<tenant>}:rebuilt
--
-- ARGV[1]  amount_paise
-- ARGV[2]  applied_marker_ttl_seconds
--
-- Returns {code, balance_paise}:
--   CREDIT_APPLIED          credited now
--   CREDIT_ALREADY_APPLIED  this event was already counted; nothing changed
--   WALLET_NOT_LOADED       wallet missing; retry after the rebuild

local wallet_key = KEYS[1]
local applied_key = KEYS[2]
local rebuilt_key = KEYS[3]

if not string.match(ARGV[1] or '', '^[1-9][0-9]*$') or #ARGV[1] > 15 then
  error('invalid amount_paise')
end
if not string.match(ARGV[2] or '', '^[1-9][0-9]*$') or #ARGV[2] > 15 then
  error('invalid applied_marker_ttl_seconds')
end

local raw_balance = redis.call('GET', wallet_key)
local balance = 0
if raw_balance then
  if #raw_balance > 15 or not string.match(raw_balance, '^-?[0-9]+$') then
    error('corrupt wallet balance')
  end
  balance = tonumber(raw_balance)
end

if redis.call('EXISTS', applied_key) == 1 then
  return {'CREDIT_ALREADY_APPLIED', balance}
end

if not raw_balance then
  return {'WALLET_NOT_LOADED', 0}
end

balance = redis.call('INCRBY', wallet_key, ARGV[1])
redis.call('SET', applied_key, '1', 'EX', ARGV[2])

if redis.call('EXISTS', rebuilt_key) == 1 then
  redis.call('INCR', rebuilt_key)
end

return {'CREDIT_APPLIED', balance}
