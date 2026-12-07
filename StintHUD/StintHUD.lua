local st = ac.storage{
  url = 'http://127.0.0.1:8765',
  team = '',
  opacity = 0.82,
  color = rgbm(0.18, 0.82, 0.42, 1),
  textColor = rgbm(1, 1, 1, 1),
  showTeam = true,
  showRaceTime = true,
  showTimer = true,
  showBar = true,
  showLaps = true,
  showStatus = true,
  showPenalty = true
}

local S, timer, signalTimer, lastSignal = nil, 0, 0, nil
local signalPending = false
local rosterTimer, rosterPending = 0, false
local rosterLaps, rosterSession = {}, nil
local connectionError = ''
local rosterError = ''
local accent = rgbm(0.18, 0.82, 0.42, 1)

local function bridgeURL()
  return st.url:gsub('/+$', ''):gsub('^http://localhost', 'http://127.0.0.1')
end

local function formatTime(seconds)
  seconds = math.floor(math.abs(seconds or 0) + 0.5)
  return string.format('%d:%02d', math.floor(seconds / 60), seconds % 60)
end

local function raceTimeLeft()
  if not S or S.mode == 'laps' then return nil end
  local session = S.session or {}
  local left = S.source == 'client' and tonumber(session.timeLeft) or nil
  if not left then
    local cfg = S.cfg or {}
    left = (tonumber(cfg.T) or 0) * 60 - (tonumber(S.e) or 0)
  end
  return math.max(0, left)
end

local function poll()
  web.get(bridgeURL() .. '/state', function(err, response)
    if err or not response or response.status ~= 200 then
      S = nil
      connectionError = 'No connection to Pit Wall'
      return
    end
    local ok, state = pcall(JSON.parse, response.body)
    S = ok and state or nil
    connectionError = S and '' or 'Could not read Pit Wall state'
  end)
end

local function findTeam()
  if not S or not S.teams then return nil end
  local carID = st.team
  if carID == '' then
    local car = ac.getCar(0)
    if car then carID = tostring(car.sessionID) end
  end
  if carID == '' and S.playerCarId ~= nil then carID = tostring(S.playerCarId) end
  for _, team in ipairs(S.teams) do
    if tostring(team.c) == tostring(carID) then return team end
  end
  return nil
end

local function syncACSignal(dt)
  local sim = ac.getSim()
  local car = ac.getCar(0)
  if not sim or not car then return end
  if not S or S.source ~= 'client' or not S.session or S.session.type ~= 2 then
    signalTimer = 0
    return
  end

  local signal = {
    lane = car.isInPitlane == true,
    box = car.isInPit == true,
    started = sim.isSessionStarted == true,
    paused = sim.isPaused == true,
    session = sim.currentSessionIndex or -1
  }
  local changed = not lastSignal or signal.lane ~= lastSignal.lane
    or signal.box ~= lastSignal.box or signal.started ~= lastSignal.started
    or signal.paused ~= lastSignal.paused or signal.session ~= lastSignal.session
  signalTimer = signalTimer + dt
  if not changed and signalTimer < 0.5 or signalPending then return end
  signalTimer = 0
  signalPending = true
  lastSignal = signal
  local baseURL = bridgeURL()
  local endpoint = string.format(
    '%s/local/signal?lane=%d&box=%d&started=%d&paused=%d&session=%d',
    baseURL, signal.lane and 1 or 0, signal.box and 1 or 0,
    signal.started and 1 or 0, signal.paused and 1 or 0, signal.session)
  web.get(endpoint, function(err, response)
    signalPending = false
    if err or not response or response.status ~= 200 then
      connectionError = 'No AC telemetry'
      return
    end
    connectionError = ''
  end)
end

local function jsonString(value)
  local escaped = tostring(value or ''):gsub('[%z\1-\31\\"]', function(char)
    local escapes = { ['\\'] = '\\\\', ['"'] = '\\"', ['\b'] = '\\b',
      ['\f'] = '\\f', ['\n'] = '\\n', ['\r'] = '\\r', ['\t'] = '\\t' }
    return escapes[char] or string.format('\\u%04x', string.byte(char))
  end)
  return '"' .. escaped .. '"'
end

local function syncSessionRoster(dt)
  rosterTimer = rosterTimer - dt
  if rosterTimer > 0 or rosterPending then return end
  rosterTimer = 0.5

  local sim = ac.getSim()
  if not sim then return end
  if rosterSession ~= sim.currentSessionIndex then
    rosterSession = sim.currentSessionIndex
    rosterLaps = {}
  end
  local sectorCount = math.max(1, #sim.lapSplits)
  local cars = {}
  for _, car in ac.iterateCars() do
    if car and car.index ~= nil and car.isConnected ~= false
        and ac.getCarID(car.index) ~= nil then
      local id = car.index
      local sector = car.currentSector or 0
      local lap = math.max(0, car.lapCount or 0)
      local previous = rosterLaps[id]
      if previous then
        lap = math.max(lap, previous.lap)
        if sector == 0 and previous.sector == sectorCount - 1 then
          lap = lap + 1
        end
      end
      rosterLaps[id] = {lap = lap, sector = sector}
      cars[#cars + 1] = string.format(
        '{"id":%d,"name":%s,"model":%s,"inPitLane":%s,"inPitBox":%s,"lap":%d,"pos":%d}',
        id, jsonString(ac.getDriverName(id)), jsonString(ac.getCarName(id)),
        car.isInPitlane and 'true' or 'false', car.isInPit and 'true' or 'false',
        math.max(0, lap), math.max(0, math.floor(tonumber(car.racePosition) or 0)))
    end
  end

  local payload = '{"cars":[' .. table.concat(cars, ',') .. ']}'
  local baseURL = bridgeURL()
  rosterPending = true
  web.post(baseURL .. '/local/roster', { ['Content-Type'] = 'application/json' },
    payload, function(err, response)
    rosterPending = false
    if err or not response or response.status ~= 200 then
      rosterError = tostring(err or (response and response.status) or 'HTTP error')
    else
      rosterError = ''
    end
  end)
end

local function drawSettings()
  local value, changed = ui.inputText('Pit Wall URL', st.url)
  if changed then st.url = value end
  value, changed = ui.inputText('Team car ID (empty = my car)', st.team)
  if changed then st.team = value end

  if ui.checkbox('Team and driver', st.showTeam) then st.showTeam = not st.showTeam end
  ui.sameLine()
  if ui.checkbox('Time to finish', st.showRaceTime) then st.showRaceTime = not st.showRaceTime end
  ui.sameLine()
  if ui.checkbox('Timer', st.showTimer) then st.showTimer = not st.showTimer end
  if ui.checkbox('Stint bar', st.showBar) then st.showBar = not st.showBar end
  ui.sameLine()
  if ui.checkbox('Laps', st.showLaps) then st.showLaps = not st.showLaps end
  if ui.checkbox('Status', st.showStatus) then st.showStatus = not st.showStatus end
  ui.sameLine()
  if ui.checkbox('Penalty', st.showPenalty) then st.showPenalty = not st.showPenalty end

  local opacity
  opacity, changed = ui.slider('Background opacity', st.opacity, 0, 1, '%.2f')
  if changed then st.opacity = opacity end
  ui.colorPicker('Accent color', st.color)
  ui.sameLine()
  ui.colorPicker('Text color', st.textColor)
end

local function drawLapCard(team, position, width)
  local cardWidth = math.max(220, width - 16)
  local cardHeight = 174
  local card = position + vec2(8, 4)
  local statusColor = team.pit and rgbm(1, 0.66, 0.18, 1) or accent
  local trackTime = math.max(0, team.trackTime or 0)
  local pitTime = math.max(0, team.pitTime or 0)
  local totalTime = math.max(1, trackTime + pitTime)
  local trackWidth = (cardWidth - 32) * trackTime / totalTime
  local pitWidth = (cardWidth - 32) * pitTime / totalTime
  local lap = math.min((team.lap or 0) + 1, team.totalLaps or 1)

  ui.drawRectFilled(card, card + vec2(cardWidth, cardHeight),
    rgbm(0.07, 0.09, 0.12, 0.18 + st.opacity * 0.8), 6)
  ui.drawRectFilled(card, card + vec2(5, cardHeight), statusColor, 4)
  if st.showTeam then
    ui.setCursor(card + vec2(16, 8))
    ui.textColored(string.format('#%s  %s', team.c, team.n), st.textColor)
    ui.setCursor(card + vec2(16, 27))
    ui.textColored(team.pilot or '', rgbm(0.68, 0.75, 0.82, 1))
  end

  if st.showStatus then
    local statusPosition = card + vec2(cardWidth - 118, 8)
    ui.drawRectFilled(statusPosition, statusPosition + vec2(104, 24),
      team.pit and rgbm(0.28, 0.18, 0.07, 1) or rgbm(0.07, 0.22, 0.15, 1), 4)
    ui.setCursor(statusPosition + vec2(8, 3))
    ui.textColored(team.pit and 'IN PIT' or 'ON TRACK', statusColor)
  end

  local metricWidth = (cardWidth - 42) / 2
  local left = card + vec2(16, 54)
  local right = card + vec2(26 + metricWidth, 54)
  if st.showTimer then
    ui.drawRectFilled(left, left + vec2(metricWidth, 70), rgbm(0.09, 0.12, 0.15, 1), 4)
    ui.drawRectFilled(right, right + vec2(metricWidth, 70), rgbm(0.09, 0.12, 0.15, 1), 4)
    ui.setCursor(left + vec2(10, 4))
    ui.textColored('ON TRACK', rgbm(0.56, 0.64, 0.7, 1))
    ui.setCursor(left + vec2(10, 7))
    ui.pushFont(ui.Font.Huge)
    ui.textColored(formatTime(trackTime), st.color)
    ui.popFont()
    ui.setCursor(right + vec2(10, 4))
    ui.textColored('IN PIT LANE', rgbm(0.56, 0.64, 0.7, 1))
    ui.setCursor(right + vec2(10, 7))
    ui.pushFont(ui.Font.Huge)
    ui.textColored(formatTime(pitTime), rgbm(1, 0.68, 0.2, 1))
    ui.popFont()
  end

  local bar = card + vec2(16, 132)
  local barWidth = cardWidth - 32
  if st.showBar then
    ui.drawRectFilled(bar, bar + vec2(barWidth, 7), rgbm(0.15, 0.18, 0.21, 1), 4)
    if trackWidth > 0 then
      ui.drawRectFilled(bar, bar + vec2(trackWidth, 7), st.color, 4)
    end
    if pitWidth > 0 then
      ui.drawRectFilled(bar + vec2(trackWidth, 0),
        bar + vec2(trackWidth + pitWidth, 7), rgbm(1, 0.62, 0.16, 1), 4)
    end
  end
  if st.showLaps or (st.showPenalty and team.pen > 0) then
    ui.setCursor(card + vec2(16, 150))
  end
  if st.showLaps then
    ui.textColored(string.format('LAP  %d / %d', lap, team.totalLaps or 0),
      rgbm(0.68, 0.75, 0.82, 1))
  end
  if st.showLaps and st.showPenalty and team.pen > 0 then
    ui.sameLine()
  end
  if st.showPenalty and team.pen > 0 then
    ui.textColored('PENALTY +' .. team.pen .. ' s', rgbm(1, 0.3, 0.3, 1))
  end
end

function windowMain(dt)
  timer = timer - dt
  if timer <= 0 then
    timer = 0.5
    poll()
  end

  local position = ui.getCursor()
  local width = ui.availableSpaceX()
  ui.drawRectFilled(position, position + vec2(width, 186), rgbm(0.025, 0.04, 0.055, st.opacity))

  if not S then
    ui.textColored(connectionError ~= '' and connectionError or 'WAITING FOR ASSETTO CORSA DATA',
      rgbm.colors.orange)
    ui.text('Local bridge: ' .. st.url)
    return
  end

  if rosterError ~= '' then
    ui.textColored('Roster upload error: ' .. rosterError, rgbm.colors.orange)
  end

  local team = findTeam()
  if not team then
    ui.textColored(S.session and S.session.name or 'AC SESSION NOT DETECTED',
      rgbm.colors.orange)
    ui.text(string.format('%s  ·  cars: %s', S.source or 'waiting',
      tostring(S.participants or 0)))
    ui.text(st.team ~= '' and ('Team not found #' .. st.team)
      or 'Player team not found')
    return
  end

  if S.mode == 'laps' then
    drawLapCard(team, position, width)
    return
  end

  if st.showTeam then
    ui.textColored(string.format('#%s  %s', team.c, team.n), st.textColor)
    ui.sameLine()
    ui.textColored(team.pilot or '', rgbm(0.68, 0.75, 0.82, 1))
  end

  if st.showRaceTime then
    local left = raceTimeLeft()
    local started = S.run or (tonumber(S.e) or 0) > 0 or S.source == 'client'
    ui.textColored('TO FINISH  ', rgbm(0.56, 0.64, 0.7, 1))
    ui.sameLine()
    ui.textColored((left and left <= 0 and started) and 'FINISH' or formatTime(left),
      st.textColor)
  end

  if S.cfg then
    local unit = S.mode == 'laps' and 'lap' or 'min'
    ui.textColored('PIT WINDOW  ', rgbm(0.56, 0.64, 0.7, 1))
    ui.sameLine()
    ui.textColored(string.format('%g–%g %s   MIN PIT %s', S.cfg.windowMin or 0,
      S.cfg.windowMax or 0, unit, formatTime(S.cfg.pit or 0)), st.textColor)
  end

  do
    if st.showTimer then
      ui.pushFont(ui.Font.Huge)
      ui.textColored((team.big < 0 and '+' or '') .. formatTime(team.big), st.color)
      ui.popFont()
      ui.sameLine()
      ui.textColored(string.upper(team.lbl or ''), st.textColor)
    end

    if st.showBar then
      local barPosition, barWidth, barHeight = ui.getCursor(), ui.availableSpaceX(), 15
      ui.drawRectFilled(barPosition, barPosition + vec2(barWidth, barHeight),
        rgbm(0.12, 0.15, 0.18, 0.8))
      ui.drawRectFilled(barPosition,
        barPosition + vec2(barWidth * team.fr, barHeight),
        rgbm(st.color.r, st.color.g, st.color.b, 0.95))
      if team.mk then
        ui.drawLine(barPosition + vec2(barWidth * team.mk[1], 0),
          barPosition + vec2(barWidth * team.mk[1], barHeight), rgbm.colors.white, 2)
        ui.drawLine(barPosition + vec2(barWidth * team.mk[2], 0),
          barPosition + vec2(barWidth * team.mk[2], barHeight), rgbm.colors.orange, 3)
      end
      ui.dummy(vec2(barWidth, barHeight))
    end

    if st.showStatus then
      ui.textColored(team.st, team.pit and rgbm(1, 0.68, 0.2, 1) or st.textColor)
    end
  end

  if st.showPenalty and team.pen > 0 then
    ui.text('Penalty +' .. team.pen .. ' s')
  end
  for _, alert in ipairs(S.al or {}) do
    if alert.car == team.c and alert.age < alert.sec then
      ui.textColored(alert.h .. '  ' .. alert.s,
        alert.cls == 'ok' and rgbm.colors.lime or rgbm.colors.red)
    end
  end
end

function windowSettings()
  drawSettings()
end

function script.update(dt)
  syncACSignal(dt)
  syncSessionRoster(dt)
end
