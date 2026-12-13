-- Standalone Redis. One script owns every transition of a player's membership.
local prefix = KEYS[1]
local op = ARGV[1]
local input = cjson.decode(ARGV[2])

local function key(kind, id)
    return prefix .. ':' .. kind .. ':' .. id
end

local function read(kind, id)
    local raw = redis.call('GET', key(kind, id))
    if raw then return cjson.decode(raw) end
end

local function write(kind, id, value, ttl)
    local name = key(kind, id)
    local encoded = cjson.encode(value)
    if ttl then
        redis.call('SET', name, encoded, 'EX', ttl)
    else
        redis.call('SET', name, encoded)
    end
end

local function remove(kind, id)
    redis.call('DEL', key(kind, id))
end

local function failure(code)
    return cjson.encode({error = code})
end

local function now_ms()
    local clock = redis.call('TIME')
    return tonumber(clock[1]) * 1000 + math.floor(tonumber(clock[2]) / 1000)
end

local acceptances = key('rooms', 'acceptances')

local function live_room(id)
    local room = read('room', id)
    if not room or type(room.game_id) ~= 'string' then return room end
    local game = KEYS[2]
    local orphaned = room.status == 'playing'
        and redis.call('EXISTS', game .. ':state:' .. room.game_id) == 0
    if orphaned or room.status == 'waiting' or room.status == 'ready' then
        for _, seat in ipairs(room.seats) do
            if seat.player_id then
                local reservation = read('member', seat.player_id)
                if reservation and reservation.kind == 'room' and reservation.id == id then
                    remove('member', seat.player_id)
                end
            end
        end
        remove('room', id)
        redis.call('ZREM', key('rooms', 'ready'), id)
        redis.call('ZREM', acceptances, id)
        if orphaned then
            for _, index in ipairs({'turns', 'settlement', 'deferred_finishes'}) do
                redis.call('ZREM', game .. ':index:' .. index, room.game_id)
            end
        end
        return nil
    end
    return room
end

local function membership(id)
    local member = read('member', id)
    if member and member.kind == 'room' and not live_room(member.id) then
        remove('member', id)
        return nil
    end
    return member
end

local function matching_id(member, kind, id)
    return member and member.kind == kind and member.id == id
end

local function status(member)
    if not member then return {status = 'idle'} end
    if member.kind == 'room' then
        return {
            status = member.mode and 'matched' or 'room',
            room_id = member.id, mode = member.mode,
        }
    end
    return {
        status = member.kind == 'queued' and 'queued' or 'matching',
        mode = member.mode, enqueued_at_ms = member.enqueued_ms,
        -- Lets a client time the search without trusting its own clock.
        server_now_ms = now_ms(),
    }
end

local function save_room(room)
    local ready = #room.seats >= 2
    for _, seat in ipairs(room.seats) do
        if not seat.ready then ready = false end
    end
    room.revision = (room.revision or 0) + 1
    if ready then
        if not room.start_at_ms then
            local now = now_ms()
            room.start_at_ms = now + input.start_delay_ms
            room.ready_locks_at_ms = now + math.min(12000, input.start_delay_ms)
        end
        redis.call('ZADD', key('rooms', 'ready'), room.start_at_ms, room.id)
        room.accept_until_ms = nil
        redis.call('ZREM', acceptances, room.id)
    else
        room.start_at_ms = nil
        room.ready_locks_at_ms = nil
        redis.call('ZREM', key('rooms', 'ready'), room.id)
        if room.queue then
            room.accept_until_ms = room.accept_until_ms or (now_ms() + input.accept_delay_ms)
            redis.call('ZADD', acceptances, room.accept_until_ms, room.id)
        end
    end
    room.status = ready and 'ready' or 'waiting'
    write('room', room.id, room, input.room_ttl)
    for _, seat in ipairs(room.seats) do
        if not seat.bot then
            write('member', seat.player_id, {kind = 'room', id = room.id, mode = room.mode}, input.room_ttl)
        end
    end
end

local function room_response(room)
    room.queue, room.queue_entries = nil, nil
    room.server_now_ms = now_ms()
    return cjson.encode(room)
end

local function ready_locked(room)
    return room.status == 'ready' and room.ready_locks_at_ms
        and now_ms() >= room.ready_locks_at_ms
end

local function room_seat(room, player)
    for index, seat in ipairs(room.seats) do
        if seat.player_id == player then return index end
    end
end

local function new_seat(player, name, ready, bot, character)
    return {
        player_id = player, display_name = name, ready = ready, bot = bot,
        character_id = character,
    }
end

local function enqueue(player, name, mode, queue, since, party, mates, character)
    write('member', player, {
        kind = 'queued', id = queue, mode = mode, enqueued_ms = since, name = name,
        party = party, mates = mates, character = character,
    }, input.queue_ttl)
    redis.call('ZADD', key('queue', queue), since, player)
end

local function expire_acceptance(room, now)
    if not room or room.status ~= 'waiting' or not room.accept_until_ms
        or now < room.accept_until_ms then return false end
    local ready = {}
    for _, seat in ipairs(room.seats) do
        if seat.player_id and matching_id(read('member', seat.player_id), 'room', room.id) then
            ready[seat.player_id] = seat.ready
            remove('member', seat.player_id)
        end
    end
    for _, entry in ipairs(room.queue_entries) do
        local accepted = true
        for _, mate in ipairs(entry.mates or {entry.player_id}) do
            if not ready[mate] then accepted = false break end
        end
        if accepted then
            enqueue(
                entry.player_id, entry.name, room.mode, room.queue, entry.since,
                entry.party, entry.mates, entry.character
            )
        end
    end
    remove('room', room.id)
    redis.call('ZREM', acceptances, room.id)
    return true
end

local claims = key('claims', 'deadlines')

local function drop_claim(id)
    remove('claim', id)
    redis.call('ZREM', claims, id)
end

local function rollback(id, claim)
    for _, entry in ipairs(claim.entries) do
        local member = membership(entry.player_id)
        if not (claim.cancelled and claim.cancelled[entry.player_id])
            and matching_id(member, 'claim', id) then
            enqueue(
                entry.player_id, entry.name, claim.mode, claim.queue, entry.since,
                entry.party, entry.mates, entry.character
            )
        end
    end
    drop_claim(id)
end

if op == 'recover' then
    local now = now_ms()
    local due = redis.call('ZRANGEBYSCORE', claims, '-inf', now, 'LIMIT', 0, 32)
    for _, id in ipairs(due) do
        local claim = read('claim', id)
        if claim then rollback(id, claim) else drop_claim(id) end
    end
    local expired = redis.call('ZRANGEBYSCORE', acceptances, '-inf', now, 'LIMIT', 0, 32)
    for _, id in ipairs(expired) do
        if not expire_acceptance(read('room', id), now) then redis.call('ZREM', acceptances, id) end
    end
    return cjson.encode({count = #due + #expired})
end

if op == 'peek' then
    -- The queue head for table selection in the worker. Takes nobody, but drops
    -- entries whose membership expired so they cannot fill the window. One call
    -- reads at most 256, and later polls clear any longer backlog.
    local queue = key('queue', input.queue)
    local entries = {}
    for _, player in ipairs(redis.call('ZRANGE', queue, 0, 255)) do
        local member = membership(player)
        if not matching_id(member, 'queued', input.queue) then
            redis.call('ZREM', queue, player)
        elseif #entries < 32 then
            table.insert(entries, {
                player_id = player, since = member.enqueued_ms, party = member.party,
            })
        else
            break
        end
    end
    return cjson.encode({entries = entries, now = now_ms()})
end

if op == 'claim' then
    local queue = key('queue', input.queue)
    local entries, taken = {}, {}
    -- `only`: the exact players the worker selected, anchor first. Every
    -- check below still runs here, atomically, so a stale choice fails safe.
    local candidates = redis.call('ZRANGE', queue, 0, 31)
    if input.only then
        candidates = {}
        for player in string.gmatch(input.only, '[^,]+') do
            table.insert(candidates, player)
        end
    end
    for _, player in ipairs(candidates) do
        local member = membership(player)
        if not matching_id(member, 'queued', input.queue) then
            redis.call('ZREM', queue, player)
        elseif not taken[player] then
            local mates = member.mates or {player}
            local unit = {}
            if #entries + #mates <= input.seats then
                for _, mate in ipairs(mates) do
                    local queued = membership(mate)
                    if not matching_id(queued, 'queued', input.queue)
                        or queued.party ~= member.party or taken[mate] then
                        break
                    end
                    table.insert(unit, {
                        player_id = mate, name = queued.name, since = queued.enqueued_ms,
                        party = queued.party, mates = queued.mates,
                        character = queued.character,
                    })
                end
            end
            if #unit == #mates then
                for _, entry in ipairs(unit) do
                    taken[entry.player_id] = true
                    table.insert(entries, entry)
                end
                if #entries == input.seats then break end
            end
        end
    end
    local now = now_ms()
    if #entries == 0 or (#entries < input.seats and now - entries[1].since < input.bot_wait_ms) then
        return cjson.encode({})
    end
    if read('claim', input.claim_id) then return failure('id_collision') end
    local claim = {
        owner = input.owner, entries = entries, mode = input.mode, queue = input.queue,
        until_ms = now + input.lease_ms, seats = input.seats,
    }
    write('claim', input.claim_id, claim)
    redis.call('ZADD', claims, claim.until_ms, input.claim_id)
    for _, entry in ipairs(entries) do
        redis.call('ZREM', queue, entry.player_id)
        write('member', entry.player_id, {
            kind = 'claim', id = input.claim_id, mode = claim.mode, enqueued_ms = entry.since,
            party = entry.party, mates = entry.mates,
        }, input.queue_ttl)
    end
    return cjson.encode({claim_id = input.claim_id})
end

if op == 'finalize' or op == 'rollback' then
    local claim = read('claim', input.claim_id)
    if not claim or claim.owner ~= input.owner or claim.until_ms <= now_ms() then
        return failure('claim_lost')
    end
    if op == 'rollback' then
        rollback(input.claim_id, claim)
        return cjson.encode({})
    end
    if claim.cancelled then
        rollback(input.claim_id, claim)
        return failure('claim_cancelled')
    end
    local seats = {}
    for _, entry in ipairs(claim.entries) do
        if not matching_id(membership(entry.player_id), 'claim', input.claim_id) then
            rollback(input.claim_id, claim)
            return failure('claim_cancelled')
        end
        table.insert(seats, new_seat(entry.player_id, entry.name, false, false, entry.character))
    end
    if read('room', input.room_id) then return failure('id_collision') end
    for index = #seats + 1, claim.seats do
        table.insert(seats, new_seat(nil, 'Bot ' .. tostring(index), true, true))
    end
    local room = {
        id = input.room_id, capacity = claim.seats, seats = seats,
        host_id = seats[1].player_id, mode = claim.mode,
        queue = claim.queue, queue_entries = claim.entries,
    }
    save_room(room)
    drop_claim(input.claim_id)
    return room_response(room)
end

local member = membership(input.player)
if member and member.kind == 'room' and expire_acceptance(read('room', member.id), now_ms()) then
    member = membership(input.player)
end

if op == 'status' then
    return cjson.encode(status(member))
end

if op == 'character' then
    -- Cheap refresh of a waiting seat or queue entry; a started game keeps its own.
    if member and member.kind == 'room' then
        local room = live_room(member.id)
        local index = room and room_seat(room, input.player)
        if index and not room.game_id and room.status ~= 'playing'
            and room.seats[index].character_id ~= input.character then
            room.seats[index].character_id = input.character
            room.revision = (room.revision or 0) + 1
            write('room', room.id, room, input.room_ttl)
        end
    elseif member and member.kind == 'queued' then
        member.character = input.character
        write('member', input.player, member, input.queue_ttl)
    end
    return cjson.encode({})
end

if op == 'enqueue' then
    if member then
        if member.mode == input.mode then return cjson.encode(status(member)) end
        return failure('player_busy')
    end
    enqueue(input.player, input.name, input.mode, input.queue, now_ms(), nil, nil, input.character)
    return cjson.encode(status(membership(input.player)))
end

if op == 'enqueue_party' then
    local roster = cjson.decode(input.roster)
    local mates = {}
    for _, entry in ipairs(roster) do
        local current = membership(entry.player_id)
        if current then
            if current.party == input.party then return cjson.encode(status(current)) end
            return failure('player_busy')
        end
        table.insert(mates, entry.player_id)
    end
    local since = now_ms()
    for _, entry in ipairs(roster) do
        enqueue(
            entry.player_id, entry.name, 'classic', 'classic', since, input.party, mates,
            entry.character
        )
    end
    return cjson.encode(status(membership(input.player)))
end

if op == 'cancel' then
    if member and (member.kind == 'queued' or member.kind == 'claim') then
        local claim = member.kind == 'claim' and read('claim', member.id) or nil
        for _, mate in ipairs(member.mates or {input.player}) do
            local current = membership(mate)
            if matching_id(current, member.kind, member.id) and current.party == member.party then
                if member.kind == 'queued' then
                    redis.call('ZREM', key('queue', member.id), mate)
                elseif claim then
                    claim.cancelled = claim.cancelled or {}
                    claim.cancelled[mate] = true
                end
                remove('member', mate)
            end
        end
        if claim then write('claim', member.id, claim) end
    elseif member and member.kind == 'room' then
        return failure('player_busy')
    end
    return cjson.encode({status = 'idle'})
end

if op == 'create_room' then
    if member then return failure('player_busy') end
    if read('room', input.room_id) then return failure('id_collision') end
    local room = {
        id = input.room_id, host_id = input.player, capacity = input.capacity,
        seats = {new_seat(input.player, input.name, false, false, input.character)},
        finals = input.finals,
    }
    save_room(room)
    return room_response(room)
end

if op == 'rematch' then
    -- One shared room per finished game: the first caller creates it, the rest join.
    local pointer = read('rematch', input.game_id)
    local existing = pointer and live_room(pointer)
    if existing then
        local seated = room_seat(existing, input.player)
        if seated and matching_id(membership(input.player), 'room', existing.id) then
            return room_response(existing)
        end
        if existing.game_id or existing.status == 'playing' then return failure('rematch_started') end
        if member then return failure('player_busy') end
        if existing.finals and not input.finalist then return failure('finalists_only') end
        if ready_locked(existing) then return failure('room_locked') end
        if seated then
            -- Left earlier and is back: the seat is already counted.
        elseif #existing.seats >= existing.capacity then
            return failure('room_full')
        else
            table.insert(existing.seats, new_seat(input.player, input.name, false, false, input.character))
        end
        save_room(existing)
        return room_response(existing)
    end
    if member then return failure('player_busy') end
    if read('room', input.room_id) then return failure('id_collision') end
    local room = {
        id = input.room_id, host_id = input.player, capacity = input.capacity,
        seats = {new_seat(input.player, input.name, false, false, input.character)},
        finals = input.finals, mode = input.mode,
    }
    save_room(room)
    write('rematch', input.game_id, room.id, input.room_ttl)
    return room_response(room)
end

if op == 'leave_room' and not matching_id(member, 'room', input.room_id) then
    return cjson.encode({})
end

local room = live_room(input.room_id)
if not room then return failure('room_not_found') end
local seat = room_seat(room, input.player)
local owns_seat = seat and matching_id(member, 'room', room.id)

if op == 'join_room' then
    if owns_seat then return room_response(room) end
    if room.mode or room.game_id or room.status == 'playing' or room.status == 'finished' then
        return failure('room_not_found')
    end
    if member then return failure('player_busy') end
    if room.finals and not input.finalist then return failure('finalists_only') end
    if ready_locked(room) then return failure('room_locked') end
    if #room.seats >= room.capacity then return failure('room_full') end
    table.insert(room.seats, new_seat(input.player, input.name, false, false, input.character))
    save_room(room)
    return room_response(room)
end

if not owns_seat then return failure('room_not_found') end
if op == 'get_room' then return room_response(room) end
if room.status == 'playing' then return failure('game_in_progress') end

if op == 'ready' then
    if room.seats[seat].ready == input.ready then return room_response(room) end
    if ready_locked(room) then return failure('room_locked') end
    room.seats[seat].ready = input.ready
    save_room(room)
    return room_response(room)
end

if op == 'kick' then
    if room.mode then return failure('matchmade_room') end
    if room.host_id ~= input.player then return failure('host_required') end
    if ready_locked(room) then return failure('room_locked') end
    if input.target == input.player then return failure('cannot_kick_self') end
    local target = room_seat(room, input.target)
    if not target then return failure('seat_not_found') end
    table.remove(room.seats, target)
    if matching_id(membership(input.target), 'room', room.id) then
        remove('member', input.target)
    end
    save_room(room)
    return room_response(room)
end

if op == 'leave_room' then
    if ready_locked(room) then return failure('room_locked') end
    if room.mode then
        for _, occupied in ipairs(room.seats) do
            if occupied.player_id and matching_id(membership(occupied.player_id), 'room', room.id) then
                remove('member', occupied.player_id)
            end
        end
        remove('room', room.id)
        redis.call('ZREM', key('rooms', 'ready'), room.id)
        redis.call('ZREM', acceptances, room.id)
    else
        table.remove(room.seats, seat)
        remove('member', input.player)
        if #room.seats == 0 then
            remove('room', room.id)
            redis.call('ZREM', key('rooms', 'ready'), room.id)
        else
            if room.host_id == input.player then room.host_id = room.seats[1].player_id end
            save_room(room)
        end
    end
    return cjson.encode({})
end

return failure('unknown_operation')
