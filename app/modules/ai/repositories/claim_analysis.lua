local pending = KEYS[1]
local attempts = pending .. ':attempts'
local failed = pending .. ':failed'
local op, owner = ARGV[1], ARGV[2]
local game = ARGV[3]
local clock = redis.call('TIME')
local now = tonumber(clock[1]) + tonumber(clock[2]) / 1000000

if op == 'replay' then
    if redis.call('HDEL', failed, game) == 0 then return 0 end
    redis.call('ZADD', pending, now, game)
    return 1
end

if op == 'claim' then
    local limit, ttl, max_attempts = tonumber(ARGV[3]), tonumber(ARGV[4]), tonumber(ARGV[5])
    local claimed = {}
    for _, id in ipairs(redis.call('ZRANGEBYSCORE', pending, '-inf', now, 'LIMIT', 0, limit + 128)) do
        local lease = pending .. ':lease:' .. id
        local remaining = redis.call('PTTL', lease)
        if remaining >= 0 then
            redis.call('ZADD', pending, now + math.max(1, remaining) / 1000, id)
        elseif redis.call('HEXISTS', failed, id) == 1 then
            redis.call('ZREM', pending, id)
        elseif tonumber(redis.call('HGET', attempts, id) or '0') >= max_attempts then
            redis.call('HSET', failed, id, 'lease_expired')
            redis.call('HDEL', attempts, id)
            redis.call('ZREM', pending, id)
        else
            redis.call('SET', lease, owner, 'PX', ttl)
            redis.call('HINCRBY', attempts, id, 1)
            redis.call('ZADD', pending, now + ttl / 1000, id)
            claimed[#claimed + 1] = id
            if #claimed == limit then break end
        end
    end
    return claimed
end

local lease = pending .. ':lease:' .. game
local current = redis.call('GET', lease)
if op == 'active' then
    if current ~= owner then return 0 end
    redis.call('SET', lease, owner .. ':running', 'PX', ARGV[6])
    return 1
end
if op == 'unsent' then
    if current ~= owner then return 0 end
elseif current ~= owner .. ':running' then
    return 0
end
if op == 'renew' then
    redis.call('PEXPIRE', lease, ARGV[6])
    return 1
end
if op == 'unsent' then
    redis.call('HINCRBY', attempts, game, -1)
    redis.call('ZADD', pending, now + 5, game)
elseif op == 'retry' and tonumber(redis.call('HGET', attempts, game)) < tonumber(ARGV[5]) then
    redis.call('ZADD', pending, now + 30, game)
else
    if op ~= 'done' then redis.call('HSET', failed, game, ARGV[4]) end
    redis.call('HDEL', attempts, game)
    redis.call('ZREM', pending, game)
end
redis.call('DEL', lease)
return 1
