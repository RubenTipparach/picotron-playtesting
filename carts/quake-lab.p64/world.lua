--[[pod_format="raw"]]
-- world.lua - collision against the brushes' boxes, grid cells, line of sight

STEP = 18                        -- Quake's step height
local G, BK = nil, 128
local bucket = {}

function world_init()
	G = LEVEL.grid
	local b = LEVEL.boxes
	for i = 1, #b, 6 do
		local box = {b[i], b[i + 1], b[i + 2], b[i + 3], b[i + 4], b[i + 5]}
		for by = flr(box[2] / BK), flr((box[5] - 0.01) / BK) do
			for bx = flr(box[1] / BK), flr((box[4] - 0.01) / BK) do
				local k = by * 1024 + bx
				bucket[k] = bucket[k] or {}
				add(bucket[k], box)
			end
		end
	end
end

function grid_cell(x, y)
	local gx, gy = flr((x - G.x0) / 64), flr((y - G.y0) / 64)
	if gx < 0 or gy < 0 or gx >= G.w or gy >= G.h then return 0 end
	return gy * G.w + gx + 1
end

-- floor under / ceiling over a square footprint; blocked = a box in the way
-- of a body of height h that can step up STEP units
function space_at(x, y, z, r, h)
	local fl, ce, hit = -999, 999, false
	local x0, x1, y0, y1 = x - r, x + r, y - r, y + r
	for by = flr(y0 / BK), flr(y1 / BK) do
		for bx = flr(x0 / BK), flr(x1 / BK) do
			local l = bucket[by * 1024 + bx]
			if l then
				for i = 1, #l do
					local b = l[i]
					if b[1] < x1 and b[4] > x0 and b[2] < y1 and b[5] > y0 then
						if b[6] <= z + STEP then
							if b[6] > fl then fl = b[6] end
						elseif b[3] >= z + h then
							if b[3] < ce then ce = b[3] end
						else hit = true end
					end
				end
			end
		end
	end
	return fl, ce, hit
end

function point_solid(x, y, z)
	local l = bucket[flr(y / BK) * 1024 + flr(x / BK)]
	if not l then return true end
	for i = 1, #l do
		local b = l[i]
		if x > b[1] and x < b[4] and y > b[2] and y < b[5] and z > b[3] and z < b[6] then return true end
	end
	return false
end

-- march from a towards b; -> true if clear, else false and the last open point
function trace(x0, y0, z0, x1, y1, z1, step)
	local dx, dy, dz = x1 - x0, y1 - y0, z1 - z0
	local n = flr(sqrt(dx * dx + dy * dy + dz * dz) / (step or 14)) + 1
	dx, dy, dz = dx / n, dy / n, dz / n
	for i = 1, n do
		if point_solid(x0 + dx, y0 + dy, z0 + dz) then return false, x0, y0, z0 end
		x0, y0, z0 = x0 + dx, y0 + dy, z0 + dz
	end
	return true, x0, y0, z0
end

-- slide a body along x then y; true if it moved freely
function slide(e, dx, dy, r, h, drop)
	local ok = true
	for axis = 1, 2 do
		local nx, ny = e.x + (axis == 1 and dx or 0), e.y + (axis == 2 and dy or 0)
		if (axis == 1 and dx or dy) ~= 0 then
			local fl, ce, hit = space_at(nx, ny, e.z, r, h)
			if not hit and ce - max(fl, e.z) >= h and (not drop or e.z - fl <= drop) then
				e.x, e.y = nx, ny
			else ok = false end
		end
	end
	return ok
end
