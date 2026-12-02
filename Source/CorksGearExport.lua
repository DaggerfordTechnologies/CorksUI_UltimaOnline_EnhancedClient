----------------------------------------------------------------
-- /gearexport: writes the property lines of everything you're wearing to
-- logs/CorksGearExport.log in the game folder, for the Suit Builder's
-- import_gear.py to read into its workbook.
--
-- Each run empties the log and writes one block:
--   GEAREXPORT BEGIN|<character name>
--   ITEM|<paperdoll slot number>|<paperdoll slot name>|<object id>
--   PROP|<property line>          (the first PROP is the item's name)
--   NOPROPS                       (the client hasn't loaded that item's properties)
--   GEAREXPORT END|<item count>
-- The client puts a [date][time] stamp in front of every line.
----------------------------------------------------------------

CorksGearExport = {}

CorksGearExport.LOG = "CorksGearExport"
CorksGearExport.LOG_FILE = "logs/CorksGearExport.log"

-- Paperdoll slot numbers, the same as Gear Watcher's (CorksDurabilityGump.SlotNames)
CorksGearExport.SlotNames = {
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

-- Opens the log file, emptied
function CorksGearExport.StartLog()
	local log = CorksGearExport.LOG
	-- A log left from before a UI reload writes nothing more to disk, so start fresh
	pcall(TextLogDestroy, log)
	pcall(TextLogCreate, log, 2000)
	TextLogSetEnabled(log, true)
	TextLogClear(log)
	TextLogSetIncrementalSaving(log, true, CorksGearExport.LOG_FILE)
	pcall(TextLogAddFilterType, log, 1, L"")
end

function CorksGearExport.Line(text)
	pcall(TextLogAddEntry, CorksGearExport.LOG, 1, StringToWString(tostring(text)))
end

function CorksGearExport.Chat(text)
	pcall(WindowUtils.ChatPrint, StringToWString(text), SystemData.ChatLogFilters.SYSTEM)
end

-- A wstring (or string) as plain text, or nil
function CorksGearExport.Text(value)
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

function CorksGearExport.PlayerName(playerId)
	local data = WindowData.MobileName and WindowData.MobileName[playerId]
	return (data and CorksGearExport.Text(data.MobName)) or ""
end

-- Writes one worn item; returns true when its properties were written
function CorksGearExport.WriteItem(index, objectId)
	CorksGearExport.Line("ITEM|" .. index .. "|" .. CorksGearExport.SlotNames[index] .. "|" .. tostring(objectId))
	local ok, lines = pcall(ItemProperties.GetObjectProperties, objectId, nil, "CorksGearExport")
	if not ok or type(lines) ~= "table" or #lines == 0 then
		CorksGearExport.Line("NOPROPS")
		return false
	end
	for _, line in ipairs(lines) do
		local text = CorksGearExport.Text(line)
		if text then
			-- A property with line breaks in it becomes one PROP line per piece
			for piece in string.gmatch(text, "[^\r\n]+") do
				CorksGearExport.Line("PROP|" .. piece)
			end
		end
	end
	return true
end

function CorksGearExport.Run()
	local playerId = WindowData.PlayerStatus and WindowData.PlayerStatus.PlayerId
	if not playerId or playerId == 0 then
		CorksGearExport.Chat("Gear export: not logged in.")
		return
	end
	-- The player's paperdoll data stays registered once asked for (as PaperdollWindow does)
	if not WindowData.Paperdoll[playerId] then
		RegisterWindowData(WindowData.Paperdoll.Type, playerId)
	end
	local paperdoll = WindowData.Paperdoll[playerId]
	if not paperdoll or not paperdoll.numSlots then
		CorksGearExport.Chat("Gear export: your paperdoll hasn't loaded yet. Open it and try again.")
		return
	end

	CorksGearExport.StartLog()
	CorksGearExport.Line("GEAREXPORT BEGIN|" .. CorksGearExport.PlayerName(playerId))
	local count, missing = 0, 0
	for index = 1, paperdoll.numSlots do
		local slotData = paperdoll[index]
		if slotData and slotData.slotId and slotData.slotId ~= 0 and CorksGearExport.SlotNames[index] then
			count = count + 1
			local done, written = pcall(CorksGearExport.WriteItem, index, slotData.slotId)
			if not done or not written then
				missing = missing + 1
			end
		end
	end
	CorksGearExport.Line("GEAREXPORT END|" .. count)

	local message = "Gear export: " .. count .. " worn item(s) saved to " .. CorksGearExport.LOG_FILE .. "."
	if missing > 0 then
		message = message .. " " .. missing .. " had no properties loaded yet. Hover over them in your paperdoll and run /gearexport again."
	end
	CorksGearExport.Chat(message)
end
