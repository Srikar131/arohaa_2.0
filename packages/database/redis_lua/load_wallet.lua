-- load_wallet.lua: put a rebuilt balance into Redis (ADR-005 rebuild steps 2 and 3).
--
-- Used only by the rebuild. Sets the balance only if the key is absent, records the credit
-- events the ledger snapshot already counted in the same step, and sets the rebuilt flag.
-- The flag's value starts at 0 and counts balance changes until the true-up.
--
-- KEYS[1]     wallet:{<tenant>}:bal
-- KEYS[2]     wallet:{<tenant>}:rebuilt
-- KEYS[3..n]  wallet:{<tenant>}:applied:<event>, one for each credit event already counted
--
-- ARGV[1]  balance_paise (may be negative for a postpaid wallet)
-- ARGV[2]  applied_marker_ttl_seconds
--
-- Returns {code, balance_paise}:
--   LOADED          the balance was written
--   ALREADY_LOADED  a balance already exists; nothing changed

local wallet_key = KEYS[1]
local rebuilt_key = KEYS[2]

if #ARGV[1] > 15 or not string.match(ARGV[1], '^-?[0-9]+$') then
  error('invalid balance_paise')
end
if not string.match(ARGV[2] or '', '^[1-9][0-9]*$') or #ARGV[2] > 15 then
  error('invalid applied_marker_ttl_seconds')
end

local existing = redis.call('GET', wallet_key)
if existing then
  return {'ALREADY_LOADED', tonumber(existing)}
end

redis.call('SET', wallet_key, ARGV[1])
for index = 3, #KEYS do
  redis.call('SET', KEYS[index], '1', 'EX', ARGV[2])
end
redis.call('SET', rebuilt_key, '0')

return {'LOADED', tonumber(ARGV[1])}
