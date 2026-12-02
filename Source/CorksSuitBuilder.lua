----------------------------------------------------------------
-- Corks' Suit Builder: your suit's totals against their caps, which worn item
-- gives what, and a preview of swapping in another item.
--
-- * Totals come from the server (WindowData.PlayerStatus, the numbers the stock
--   Character Sheet shows), so buffs, race and skills are already counted.
-- * Each worn item's share is read from its property lines.
-- * Hover over any item (backpack, a container, the jewelry box) and the Preview
--   column shows your totals with it swapped in for the worn item in its slot.
--   The slot is guessed from the item's name; click a gear row to pick another.
--
-- Opened with /suit or the Suit Builder action (Corks' Addons).
----------------------------------------------------------------

CorksSuitBuilder = {}

local S = CorksSuitBuilder

S.WINDOW = "CorksSuitBuilder"
S.STAT_ROWS = 20
S.GEAR_ROWS = 19
S.REFRESH_INTERVAL = 1.0
S.HOVER_INTERVAL = 0.2

-- Paperdoll slot numbers, the same as Gear Watcher's (CorksDurabilityGump.SlotNames)
S.SlotNames = {
	[1]  = "Head",
	[2]  = "Neck",
	[3]  = "Arms",
	[4]  = "Right Hand",
	[5]  = "Ring",
	[6]  = "Legs",
	[7]  = "Ears",
	[8]  = "Chest",
	[9]  = "Bracelet",
	[10] = "Left Hand",
	[11] = "Gloves",
	[12] = "Talisman",
	[13] = "Feet",
	[14] = "Shirt",
	[15] = "Waist",
	[16] = "Robe",
	[17] = "Gorget",
	[18] = "Cape",
	[19] = "Pants",
}

-- The stat columns. key is the WindowData.PlayerStatus field; cap is the cap, or
-- capKey names the PlayerStatus field holding it (resists, DCI) with cap as the
-- fallback. short is used in the gear list header and the change summary.
S.Columns = {
	{
		{ header = "Resists" },
		{ key = "PhysicalResist", label = "Physical", short = "Phys", capKey = "MaxPhysicalResist", cap = 70 },
		{ key = "FireResist",     label = "Fire",     short = "Fire", capKey = "MaxFireResist",     cap = 70 },
		{ key = "ColdResist",     label = "Cold",     short = "Cold", capKey = "MaxColdResist",     cap = 70 },
		{ key = "PoisonResist",   label = "Poison",   short = "Pois", capKey = "MaxPoisonResist",   cap = 70 },
		{ key = "EnergyResist",   label = "Energy",   short = "Nrgy", capKey = "MaxEnergyResist",   cap = 70 },
		{ header = "Casting" },
		{ key = "SpellDamageIncrease", label = "Spell Damage Inc", short = "SDI" },
		{ key = "FasterCasting",       label = "Faster Casting",   short = "FC",   cap = 4 },
		{ key = "FasterCastRecovery",  label = "Faster Cast Rec",  short = "FCR",  cap = 6 },
		{ key = "LowerManaCost",       label = "Lower Mana Cost",  short = "LMC",  cap = 40 },
		{ key = "LowerReagentCost",    label = "Lower Reagent Cost", short = "LRC", cap = 100 },
		{ key = "CastingFocus",        label = "Casting Focus",    short = "CF",   cap = 12 },
		{ key = "ManaRegen",           label = "Mana Regen",       short = "MR",   cap = 30 },
		{ header = "Combat" },
		{ key = "HitChanceIncrease",     label = "Hit Chance Inc",   short = "HCI", cap = 45 },
		{ key = "DefenseChanceIncrease", label = "Defense Chance Inc", short = "DCI", capKey = "MaxDefenseChanceIncrease", cap = 45 },
		{ key = "DamageChanceIncrease",  label = "Damage Increase",  short = "DI",  cap = 100 },
		{ key = "SwingSpeedIncrease",    label = "Swing Speed Inc",  short = "SSI", cap = 60 },
		{ key = "ReflectPhysicalDamage", label = "Reflect Physical", short = "RPD", cap = 105 },
	},
	{
		{ header = "Stats" },
		{ key = "Strength",          label = "Strength",          short = "Str",  cap = 150 },
		{ key = "Dexterity",         label = "Dexterity",         short = "Dex",  cap = 150 },
		{ key = "Intelligence",      label = "Intelligence",      short = "Int",  cap = 150 },
		{ key = "IncreaseHitPoints", label = "Hit Point Inc",     short = "HPI",  cap = 25 },
		{ key = "IncreaseStam",      label = "Stamina Inc",       short = "SI" },
		{ key = "IncreaseMana",      label = "Mana Inc",          short = "MI" },
		{ key = "HitPointRegen",     label = "Hit Point Regen",   short = "HPR",  cap = 18 },
		{ key = "StamRegen",         label = "Stamina Regen",     short = "SR",   cap = 24 },
		{ key = "Luck",              label = "Luck",              short = "Luck" },
		{ key = "EnhancePotions",    label = "Enhance Potions",   short = "EP",   cap = 50 },
		{ header = "Eaters" },
		{ key = "DamageEater",  label = "Damage Eater",  short = "DmgE", cap = 18 },
		{ key = "KineticEater", label = "Kinetic Eater", short = "KinE", cap = 30 },
		{ key = "FireEater",    label = "Fire Eater",    short = "FirE", cap = 30 },
		{ key = "ColdEater",    label = "Cold Eater",    short = "ColE", cap = 30 },
		{ key = "PoisonEater",  label = "Poison Eater",  short = "PoiE", cap = 30 },
		{ key = "EnergyEater",  label = "Energy Eater",  short = "NrgE", cap = 30 },
	},
}

-- Item property text (lower case, number removed) to the stat it adds to
S.PropertyKeys = {
	["physical resist"] = "PhysicalResist",
	["fire resist"] = "FireResist",
	["cold resist"] = "ColdResist",
	["poison resist"] = "PoisonResist",
	["energy resist"] = "EnergyResist",
	["spell damage increase"] = "SpellDamageIncrease",
	["faster casting"] = "FasterCasting",
	["faster cast recovery"] = "FasterCastRecovery",
	["lower mana cost"] = "LowerManaCost",
	["lower reagent cost"] = "LowerReagentCost",
	["casting focus"] = "CastingFocus",
	["mana regeneration"] = "ManaRegen",
	["hit chance increase"] = "HitChanceIncrease",
	["defense chance increase"] = "DefenseChanceIncrease",
	["damage increase"] = "DamageChanceIncrease",
	["swing speed increase"] = "SwingSpeedIncrease",
	["reflect physical damage"] = "ReflectPhysicalDamage",
	["strength bonus"] = "Strength",
	["dexterity bonus"] = "Dexterity",
	["intelligence bonus"] = "Intelligence",
	["hit point increase"] = "IncreaseHitPoints",
	["hit points increase"] = "IncreaseHitPoints",
	["stamina increase"] = "IncreaseStam",
	["mana increase"] = "IncreaseMana",
	["hit point regeneration"] = "HitPointRegen",
	["stamina regeneration"] = "StamRegen",
	["luck"] = "Luck",
	["enhance potions"] = "EnhancePotions",
	["damage eater"] = "DamageEater",
	["kinetic eater"] = "KineticEater",
	["fire eater"] = "FireEater",
	["cold eater"] = "ColdEater",
	["poison eater"] = "PoisonEater",
	["energy eater"] = "EnergyEater",
}

-- Item kinds, guessed from whole words in the item's name, checked in this order
-- (earrings before ring, chest armour before cloth shirts). slots lists the
-- paperdoll slots it can go in, the first empty one being picked.
S.Kinds = {
	{ kind = "Earrings", slots = { 7 },      words = { "earrings", "earring" } },
	{ kind = "Bracelet", slots = { 9 },      words = { "bracelet", "bangle" } },
	{ kind = "Ring",     slots = { 5 },      words = { "ring", "band" } },
	{ kind = "Talisman", slots = { 12 },     words = { "talisman", "totem" } },
	{ kind = "Neck",     slots = { 2 },      words = { "necklace", "amulet", "gorget", "pendant", "collar", "beads" } },
	{ kind = "Gloves",   slots = { 11 },     words = { "gloves", "gauntlets" } },
	{ kind = "Shield",   slots = { 10 },     words = { "shield", "buckler" } },
	{ kind = "Feet",     slots = { 13 },     words = { "boots", "shoes", "sandals", "slippers", "tabi", "waraji", "footwear" } },
	{ kind = "Head",     slots = { 1 },      words = { "helm", "helmet", "hat", "cap", "mask", "circlet", "bandana", "coif",
		"kasa", "jingasa", "mempo", "hood", "crown", "tiara", "bascinet", "headdress", "kabuto", "headband" } },
	{ kind = "Arms",     slots = { 3 },      words = { "sleeves", "arms", "armguards", "hiro sode" } },
	{ kind = "Legs",     slots = { 6 },      words = { "leggings", "legs", "haidate", "suneate", "greaves" } },
	{ kind = "Pants",    slots = { 19 },     words = { "kilt", "skirt", "pants", "hakama", "trousers", "shorts" } },
	{ kind = "Chest",    slots = { 8 },      words = { "breastplate", "chest", "chestguard", "tunic", "do" } },
	{ kind = "Sash",     slots = { 17, 15 }, words = { "sash", "obi" } },
	{ kind = "Apron",    slots = { 15, 17 }, words = { "apron" } },
	{ kind = "Robe",     slots = { 16 },     words = { "robe", "gown", "dress", "kimono" } },
	{ kind = "Cape",     slots = { 18 },     words = { "cloak", "cape", "mantle", "quiver" } },
	{ kind = "Shirt",    slots = { 14 },     words = { "shirt", "doublet", "surcoat" } },
	{ kind = "Book",     slots = { 4, 10 },  words = { "spellbook", "book", "compendium", "grimoire", "tome" } },
}

S.HAND_SLOTS = { 4, 10 }

S.COLORS = {
	Header = { 255, 200, 50 },
	Normal = { 255, 255, 255 },
	Dim    = { 160, 160, 160 },
	AtCap  = { 0, 255, 0 },
	Over   = { 255, 90, 90 },
	Gain   = { 0, 255, 0 },
	Wasted = { 255, 255, 0 },
	Loss   = { 255, 90, 90 },
	Spare  = { 140, 190, 255 },
	Picked = { 255, 200, 50 },
}

-- State
S.Worn = {}            -- paperdoll slot -> parsed item (see ParseItem), or nil
S.WornIds = {}         -- object id -> true, for everything worn
S.GearSum = {}         -- stat key -> total from worn items
S.Selected = nil       -- stat key picked in the stat list
S.Candidate = nil      -- parsed hovered item being previewed
S.ReplaceSlot = nil    -- paperdoll slot the candidate goes in
S.Locked = false
S.LastHover = 0
S.RefreshTimer = 0
S.HoverTimer = 0
-- Row number -> stat entry, per column
S.RowStats = { {}, {} }

----------------------------------------------------------------
-- Helpers
----------------------------------------------------------------

function S.Text(value)
	if value == nil then
		return nil
	end
	local ok, text = pcall(WStringToString, value)
	if ok and type(text) == "string" then
		return text
	end
	if type(value) == "string" then
		return value
	end
	return nil
end

function S.SetLabel(name, text, color)
	LabelSetText(name, StringToWString(text or ""))
	if color then
		LabelSetTextColor(name, color[1], color[2], color[3])
	end
end

function S.HasWord(text, word)
	return string.find(text, "%f[%w]" .. word .. "%f[%W]") ~= nil
end

function S.Status(key)
	local status = WindowData.PlayerStatus
	local value = status and status[key]
	if type(value) == "number" then
		return value
	end
	return nil
end

function S.CapOf(stat)
	if stat.capKey then
		local cap = S.Status(stat.capKey)
		if cap and cap > 0 then
			return cap
		end
	end
	return stat.cap
end

function S.Signed(n)
	if n > 0 then
		return "+" .. n
	end
	return tostring(n)
end

----------------------------------------------------------------
-- Reading items
----------------------------------------------------------------

-- An item's name, stats and kind from its property lines, or nil when the client
-- hasn't loaded them
function S.ParseItem(objectId)
	local ok, lines = pcall(ItemProperties.GetObjectProperties, objectId, nil, "CorksSuitBuilder")
	if not ok or type(lines) ~= "table" or #lines == 0 then
		return nil
	end
	local item = { id = objectId, name = "", stats = {}, count = 0, weapon = false, twoHanded = false }
	for i, line in ipairs(lines) do
		local text = S.Text(line) or ""
		text = string.gsub(text, "<[^>]*>", "")
		text = string.gsub(text, "^%s+", "")
		text = string.gsub(text, "%s+$", "")
		if i == 1 then
			item.name = text
		else
			local lower = string.lower(text)
			local name, number = string.match(lower, "^(.-)%s*%+?(%-?%d+)%%?$")
			local key = name and S.PropertyKeys[name]
			if key then
				item.stats[key] = (item.stats[key] or 0) + tonumber(number)
				item.count = item.count + 1
			elseif string.find(lower, "^weapon damage") then
				item.weapon = true
			elseif string.find(lower, "two%-handed") then
				item.twoHanded = true
			end
		end
	end
	item.kind = S.KindOf(item)
	return item
end

function S.KindOf(item)
	if item.weapon then
		return "Weapon"
	end
	local lower = string.lower(item.name or "")
	for _, entry in ipairs(S.Kinds) do
		for _, word in ipairs(entry.words) do
			if S.HasWord(lower, word) then
				return entry.kind
			end
		end
	end
	return nil
end

function S.KindEntry(kind)
	for _, entry in ipairs(S.Kinds) do
		if entry.kind == kind then
			return entry
		end
	end
	return nil
end

-- Reads everything worn and adds up each stat
function S.ReadWorn()
	S.Worn = {}
	S.WornIds = {}
	S.GearSum = {}
	local playerId = WindowData.PlayerStatus and WindowData.PlayerStatus.PlayerId
	if not playerId or playerId == 0 then
		return
	end
	if not WindowData.Paperdoll[playerId] then
		RegisterWindowData(WindowData.Paperdoll.Type, playerId)
	end
	local paperdoll = WindowData.Paperdoll[playerId]
	if not paperdoll or not paperdoll.numSlots then
		return
	end
	for index = 1, paperdoll.numSlots do
		local slotData = paperdoll[index]
		if slotData and slotData.slotId and slotData.slotId ~= 0 and S.SlotNames[index] then
			S.WornIds[slotData.slotId] = true
			local item = S.ParseItem(slotData.slotId) or { id = slotData.slotId, name = "(loading...)", stats = {}, count = 0 }
			S.Worn[index] = item
			for key, value in pairs(item.stats) do
				S.GearSum[key] = (S.GearSum[key] or 0) + value
			end
		end
	end
end

-- The paperdoll slot a candidate would go in: the slot holding the same kind of
-- item, else the first empty slot for its kind, else that kind's first slot
function S.GuessSlot(item)
	if item.kind == "Weapon" then
		for _, index in ipairs(S.HAND_SLOTS) do
			if S.Worn[index] and S.Worn[index].weapon then
				return index
			end
		end
		return 4
	end
	if not item.kind then
		return nil
	end
	for index, worn in pairs(S.Worn) do
		if worn.kind == item.kind then
			return index
		end
	end
	local entry = S.KindEntry(item.kind)
	if not entry then
		return nil
	end
	for _, index in ipairs(entry.slots) do
		if not S.Worn[index] then
			return index
		end
	end
	return entry.slots[1]
end

-- Slots the candidate takes off: its own slot, plus the other hand for a
-- two-handed weapon
function S.RemovedSlots()
	local slots = {}
	if not S.ReplaceSlot then
		return slots
	end
	slots[S.ReplaceSlot] = true
	if S.Candidate and S.Candidate.twoHanded then
		for _, index in ipairs(S.HAND_SLOTS) do
			slots[index] = true
		end
	end
	return slots
end

----------------------------------------------------------------
-- Window
----------------------------------------------------------------

function S.Initialize()
	local W = S.WINDOW
	WindowSetScale(W, SystemData.Settings.Interface.customUiScale * 0.80)
	WindowUtils.LoadScale(W)
	WindowUtils.SetWindowTitle(W, L"Corks' Suit Builder")

	for col = 1, 2 do
		local head = W .. "Head" .. col
		S.SetLabel(head .. "Name", "Stat", S.COLORS.Header)
		S.SetLabel(head .. "Now", "Now", S.COLORS.Header)
		S.SetLabel(head .. "Cap", "Cap", S.COLORS.Header)
		S.SetLabel(head .. "Preview", "Preview", S.COLORS.Header)
	end
	S.SetLabel(W .. "HeadGearSlot", "Slot", S.COLORS.Header)
	S.SetLabel(W .. "HeadGearName", "Worn item", S.COLORS.Header)

	-- Fixed stat names; values are filled by Update
	for col = 1, 2 do
		local stats = S.Columns[col]
		for row = 1, S.STAT_ROWS do
			local rowName = W .. "Col" .. col .. "Row" .. row
			local stat = stats[row]
			S.RowStats[col][row] = stat
			if stat then
				WindowSetShowing(rowName, true)
				if stat.header then
					S.SetLabel(rowName .. "Name", stat.header, S.COLORS.Header)
				else
					S.SetLabel(rowName .. "Name", "  " .. stat.label, S.COLORS.Normal)
				end
			else
				WindowSetShowing(rowName, false)
			end
		end
	end
	for row = 1, S.GEAR_ROWS do
		S.SetLabel(W .. "GearRow" .. row .. "Slot", S.SlotNames[row], S.COLORS.Dim)
	end

	ButtonSetText(W .. "LockButton", L"Lock")
	ButtonSetText(W .. "ClearButton", L"Clear")

	WindowRegisterEventHandler(W, WindowData.PlayerStatus.Event, "CorksSuitBuilder.OnStatusEvent")
	WindowRegisterEventHandler(W, WindowData.Paperdoll.Event, "CorksSuitBuilder.OnPaperdollEvent")
	WindowUtils.RestoreWindowPosition(W)
	S.Update()
end

function S.Shutdown()
	WindowUtils.SaveWindowPosition(S.WINDOW)
end

function S.Toggle()
	local open = DoesWindowNameExist(S.WINDOW) and WindowGetShowing(S.WINDOW)
	S.SetOpen(not open)
end

-- Whether it's open is saved, so it opens again at login (Interface.lua)
function S.SetOpen(open)
	Interface.SaveBoolean("CorksSuitBuilderOpen", open)
	if not DoesWindowNameExist(S.WINDOW) then
		if open then
			CreateWindow(S.WINDOW, true)
		end
		return
	end
	WindowSetShowing(S.WINDOW, open)
	if open then
		S.Update()
	end
end

function S.OnClose()
	S.SetOpen(false)
end

function S.OnStatusEvent()
	S.Update()
end

function S.OnPaperdollEvent()
	if WindowData.UpdateInstanceId == WindowData.PlayerStatus.PlayerId then
		S.Update()
	end
end

function S.OnUpdate(timePassed)
	S.HoverTimer = S.HoverTimer + timePassed
	if S.HoverTimer >= S.HOVER_INTERVAL then
		S.HoverTimer = 0
		local ok, err = pcall(S.CheckHover)
		if not ok then
			S.Error(err)
		end
	end
	S.RefreshTimer = S.RefreshTimer + timePassed
	if S.RefreshTimer >= S.REFRESH_INTERVAL then
		S.RefreshTimer = 0
		S.Update()
	end
end

function S.Error(err)
	if not S.ErrorShown then
		S.ErrorShown = true
		pcall(WindowUtils.ChatPrint, StringToWString("Suit Builder: " .. tostring(err)), SystemData.ChatLogFilters.SYSTEM)
	end
end

-- A newly hovered item that isn't worn and has properties becomes the preview
function S.CheckHover()
	if S.Locked then
		return
	end
	local hover = WindowData.ItemProperties and WindowData.ItemProperties.CurrentHover or 0
	if hover == S.LastHover then
		return
	end
	S.LastHover = hover
	if not hover or hover == 0 or S.WornIds[hover] then
		return
	end
	if IsMobile and IsMobile(hover) then
		return
	end
	local item = S.ParseItem(hover)
	-- Skip things that aren't gear (reagents, potions...) so moving the mouse over
	-- them on the way to the window doesn't lose the preview
	if not item or (item.count == 0 and not item.kind) then
		return
	end
	if S.Candidate and S.Candidate.id == hover then
		return
	end
	S.Candidate = item
	S.ReplaceSlot = S.GuessSlot(item)
	S.Update()
end

function S.OnStatRowClick()
	local name = SystemData.ActiveWindow.name or ""
	local col, row = string.match(name, "Col(%d)Row(%d+)$")
	if not col then
		return
	end
	local stat = S.RowStats[tonumber(col)][tonumber(row)]
	if not stat or stat.header then
		return
	end
	if S.Selected == stat.key then
		S.Selected = nil
	else
		S.Selected = stat.key
	end
	S.Update()
end

function S.OnGearRowClick()
	local name = SystemData.ActiveWindow.name or ""
	local row = string.match(name, "GearRow(%d+)$")
	if not row or not S.Candidate then
		return
	end
	S.ReplaceSlot = tonumber(row)
	S.Update()
end

function S.OnLock()
	S.Locked = not S.Locked
	ButtonSetText(S.WINDOW .. "LockButton", S.Locked and L"Unlock" or L"Lock")
	S.Update()
end

function S.OnClear()
	S.Candidate = nil
	S.ReplaceSlot = nil
	S.Locked = false
	ButtonSetText(S.WINDOW .. "LockButton", L"Lock")
	S.Update()
end

function S.StatByKey(key)
	for _, stats in ipairs(S.Columns) do
		for _, stat in ipairs(stats) do
			if stat.key == key then
				return stat
			end
		end
	end
	return nil
end

----------------------------------------------------------------
-- Drawing
----------------------------------------------------------------

function S.Update()
	if not DoesWindowNameExist(S.WINDOW) or not WindowGetShowing(S.WINDOW) then
		return
	end
	local ok, err = pcall(function()
		S.ReadWorn()
		S.DrawStats()
		S.DrawGear()
		S.DrawInfo()
	end)
	if not ok then
		S.Error(err)
	end
end

-- The stat's total now: the server's number. Only when the server reports
-- exactly the cap is the gear's bigger sum used, since the server may be capping
-- it and the overcap would otherwise be hidden. Below the cap a bigger gear sum
-- means something else lowers the total (a debuff, or a set bonus every piece
-- of a set lists), so the server's number stands.
function S.NowOf(stat)
	local server = S.Status(stat.key)
	local gear = S.GearSum[stat.key] or 0
	if server == nil then
		return gear, nil
	end
	local cap = S.CapOf(stat)
	if cap and server == cap and gear > server then
		return gear, server
	end
	return server, server
end

-- What the candidate swap changes a stat by
function S.DeltaOf(key)
	if not S.Candidate or not S.ReplaceSlot then
		return 0
	end
	local delta = S.Candidate.stats[key] or 0
	for index in pairs(S.RemovedSlots()) do
		local worn = S.Worn[index]
		if worn then
			delta = delta - (worn.stats[key] or 0)
		end
	end
	return delta
end

function S.DrawStats()
	local W = S.WINDOW
	for col = 1, 2 do
		for row = 1, S.STAT_ROWS do
			local stat = S.RowStats[col][row]
			if stat and not stat.header then
				local rowName = W .. "Col" .. col .. "Row" .. row
				local now = S.NowOf(stat)
				local cap = S.CapOf(stat)

				local nowColor = S.COLORS.Normal
				if cap and now > cap then
					nowColor = S.COLORS.Over
				elseif cap and now == cap then
					nowColor = S.COLORS.AtCap
				end
				S.SetLabel(rowName .. "Now", tostring(now), nowColor)
				S.SetLabel(rowName .. "Cap", cap and tostring(cap) or "-", S.COLORS.Dim)

				local delta = S.DeltaOf(stat.key)
				if delta == 0 then
					S.SetLabel(rowName .. "Preview", "")
				else
					local new = now + delta
					local color
					if delta > 0 then
						color = (cap and new > cap) and S.COLORS.Wasted or S.COLORS.Gain
					else
						color = (cap and new >= cap) and S.COLORS.Spare or S.COLORS.Loss
					end
					S.SetLabel(rowName .. "Preview", new .. " (" .. S.Signed(delta) .. ")", color)
				end

				local nameColor = (S.Selected == stat.key) and S.COLORS.Picked or S.COLORS.Normal
				S.SetLabel(rowName .. "Name", (S.Selected == stat.key and "> " or "  ") .. stat.label, nameColor)
			end
		end
	end
end

function S.DrawGear()
	local W = S.WINDOW
	local selected = S.Selected and S.StatByKey(S.Selected)
	S.SetLabel(W .. "HeadGearValue", selected and selected.short or "", S.COLORS.Header)
	local removed = S.RemovedSlots()

	for row = 1, S.GEAR_ROWS do
		local rowName = W .. "GearRow" .. row
		local worn = S.Worn[row]
		local name = worn and worn.name or "(empty)"
		local color = worn and S.COLORS.Normal or S.COLORS.Dim
		if S.Candidate and removed[row] then
			color = S.COLORS.Picked
			name = "> " .. name
		end
		S.SetLabel(rowName .. "Name", name, color)

		local value = ""
		if selected and worn then
			local amount = worn.stats[selected.key]
			if amount and amount ~= 0 then
				value = tostring(amount)
			end
		end
		S.SetLabel(rowName .. "Value", value, S.COLORS.Normal)
	end

	-- What the selected stat gets from outside the gear (base stats, skills,
	-- buffs, race), or how far the gear goes past what the server counts
	local other
	if selected then
		local server = S.Status(selected.key)
		local gear = S.GearSum[selected.key] or 0
		if server == nil then
			other = selected.label .. ": gear gives " .. gear .. " (the server doesn't send this total)"
		elseif server > gear then
			other = selected.label .. ": gear " .. gear .. ", plus " .. (server - gear) .. " from base, skills, buffs or race"
		elseif server < gear and server == S.CapOf(selected) then
			other = selected.label .. ": gear gives " .. gear .. ", the server counts " .. server .. " (capped)"
		elseif server < gear then
			other = selected.label .. ": gear lists " .. gear .. " but the server counts " .. server .. " (set bonus or debuff?)"
		else
			other = selected.label .. ": all " .. gear .. " from gear"
		end
	else
		other = "Click a stat to see which worn items give it."
	end
	S.SetLabel(W .. "GearNote", other, S.COLORS.Dim)
end

function S.DrawInfo()
	local W = S.WINDOW
	local c = S.Candidate
	if not c then
		S.SetLabel(W .. "Info1", "Hover over an item in your backpack, a container or the jewelry box to preview wearing it.", S.COLORS.Normal)
		S.SetLabel(W .. "Info2", "")
		S.SetLabel(W .. "Info3", "")
		return
	end

	S.SetLabel(W .. "Info1", "Previewing: " .. c.name .. (S.Locked and "  (locked)" or ""), S.COLORS.Picked)

	if not S.ReplaceSlot then
		S.SetLabel(W .. "Info2", "Couldn't tell which slot this goes in. Click a gear row to pick the slot it replaces.", S.COLORS.Wasted)
		S.SetLabel(W .. "Info3", "")
		return
	end

	local replaced = {}
	for index in pairs(S.RemovedSlots()) do
		local worn = S.Worn[index]
		table.insert(replaced, S.SlotNames[index] .. " (" .. (worn and worn.name or "empty") .. ")")
	end
	table.sort(replaced)
	S.SetLabel(W .. "Info2", "Replaces " .. table.concat(replaced, " and ") .. ". Click a gear row to change.", S.COLORS.Normal)

	local changes = {}
	for _, stats in ipairs(S.Columns) do
		for _, stat in ipairs(stats) do
			if stat.key then
				local delta = S.DeltaOf(stat.key)
				if delta ~= 0 then
					table.insert(changes, stat.short .. " " .. S.Signed(delta))
				end
			end
		end
	end
	if #changes == 0 then
		S.SetLabel(W .. "Info3", "No change to any stat shown here.", S.COLORS.Dim)
	else
		S.SetLabel(W .. "Info3", "Changes: " .. table.concat(changes, ", "), S.COLORS.Normal)
	end
end
