-- true_up_wallet.lua: set a rebuilt wallet to the exact ledger balance (ADR-005 rebuild step 5).
--
-- The reconciler calls this only after it has read the flag counter, seen no open calls and
-- an empty settlement stream, and then taken a ledger snapshot. A changed counter means a
-- reservation, settlement or credit happened in between, so the ledger read is stale and
-- nothing is changed. The reconciler tries again on its next pass.
--
-- Pending credit events that the ledger snapshot already counted are marked applied in the
-- same step, so their later delivery cannot be counted a second time.
--
-- KEYS[1]     wallet:{<tenant>}:bal
-- KEYS[2]     wallet:{<tenant>}:rebuilt
-- KEYS[3..n]  wallet:{<tenant>}:applied:<event>, one for each pending credit event
--
-- ARGV[1]  expected_counter (the flag value read before the ledger snapshot)
-- ARGV[2]  ledger_balance_paise
-- ARGV[3]  applied_marker_ttl_seconds
--
-- Returns {code, balance_paise}:
--   TRUED_UP          the balance now equals the ledger, the flag is cleared
--   COUNTER_CHANGED   something moved since the snapshot; nothing changed
--   NOT_REBUILT       the flag is gone (another reconciler already finished); nothing changed

local wallet_key = KEYS[1]
local rebuilt_key = KEYS[2]

if #ARGV[2] > 15 or not string.match(ARGV[2], '^-?[0-9]+$') then
  error('invalid ledger_balance_paise')
end
if not string.match(ARGV[3] or '', '^[1-9][0-9]*$') or #ARGV[3] > 15 then
  error('invalid applied_marker_ttl_seconds')
end

local counter = redis.call('GET', rebuilt_key)
if not counter then
  return {'NOT_REBUILT', tonumber(redis.call('GET', wallet_key) or '0')}
end
if counter ~= ARGV[1] then
  return {'COUNTER_CHANGED', tonumber(redis.call('GET', wallet_key) or '0')}
end

redis.call('SET', wallet_key, ARGV[2])
for index = 3, #KEYS do
  redis.call('SET', KEYS[index], '1', 'EX', ARGV[3])
end
redis.call('DEL', rebuilt_key)

return {'TRUED_UP', tonumber(ARGV[2])}
