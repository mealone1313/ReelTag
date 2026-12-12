-- VLC extension for editing the playing local video's tags in Reeltag.

local dialog
local tag_input
local status_label
local loaded_uri

function descriptor()
    return {
        title = "Reeltag",
        version = "1.1",
        author = "Reeltag",
        shortdesc = "Tag the playing video",
        description = "View and edit searchable tags for the current video in Reeltag.",
        capabilities = { "menu", "input-listener" }
    }
end

function menu()
    return { "Tag current video" }
end

function trigger_menu(_id)
    activate()
end

local function encode_field(value)
    return (string.gsub(value, "([^A-Za-z0-9%-_%.~])", function(character)
        return string.format("%%%02X", string.byte(character))
    end))
end

local function decode_field(value)
    return (string.gsub(value, "%%(%x%x)", function(hex)
        return string.char(tonumber(hex, 16))
    end))
end

local function current_uri()
    local item = vlc.input.item()
    if not item then
        return nil, "Play a video in VLC first."
    end
    local uri = item:uri()
    if not uri or string.sub(uri, 1, 7) ~= "file://" then
        return nil, "Only local video files can be tagged."
    end
    return uri
end

local function wait_for_read(fd)
    local events = { [fd] = vlc.net.POLLIN }
    local ok, count = pcall(vlc.net.poll, events)
    local flags = events[fd]
    return ok and count > 0 and type(flags) == "number"
        and math.floor(flags / vlc.net.POLLIN) % 2 == 1
end

local function request_service(port, request, unavailable_message)
    local fd = vlc.net.connect_tcp("127.0.0.1", port)
    if not fd or fd < 0 then
        return nil, unavailable_message
    end
    request = request .. "\n"
    local sent = 0
    while sent < #request do
        local ok, count = pcall(
            vlc.net.send, fd, string.sub(request, sent + 1)
        )
        if not ok or not count or count <= 0 then
            vlc.net.close(fd)
            if sent == 0 then
                return nil, unavailable_message
            end
            return nil, "Could not send request."
        end
        sent = sent + count
    end
    local response = ""
    while not string.find(response, "\n", 1, true) and #response <= 1048576 do
        if not wait_for_read(fd) then
            break
        end
        local ok, chunk = pcall(vlc.net.recv, fd, 4096)
        if not ok or not chunk or chunk == "" then
            break
        end
        response = response .. chunk
    end
    vlc.net.close(fd)

    if not string.find(response, "\n", 1, true) or #response > 1048576 then
        return nil, "Could not communicate with Reeltag."
    end
    response = string.match(response, "^[^\n]*")
    if string.sub(response, 1, 6) == "ERROR\t" then
        return nil, "Error: " .. string.sub(response, 7)
    end
    return response
end

local function request_bridge(request)
    return request_service(
        47653,
        request,
        "Open the Reeltag app, then try again."
    )
end

local function load_tags()
    loaded_uri = nil
    tag_input:set_text("")
    local uri, error_message = current_uri()
    if not uri then
        status_label:set_text(error_message)
        return
    end
    local response
    response, error_message = request_bridge("GET\t" .. encode_field(uri))
    if not response then
        status_label:set_text(error_message)
    elseif string.sub(response, 1, 3) ~= "OK\t" then
        status_label:set_text("Could not load tags. Is Reeltag up to date?")
    else
        loaded_uri = uri
        tag_input:set_text(decode_field(string.sub(response, 4)))
        status_label:set_text("Edit tags separated by commas, then save.")
    end
end

local function save_tags()
    local uri, error_message = current_uri()
    if not uri then
        status_label:set_text(error_message)
        return
    end
    if uri ~= loaded_uri then
        load_tags()
        if loaded_uri then
            status_label:set_text("Video changed or tags were not loaded. Review tags before saving.")
        end
        return
    end
    local request = "SET\t" .. encode_field(uri) .. "\t" .. encode_field(tag_input:get_text())
    local response
    response, error_message = request_bridge(request)
    if not response then
        status_label:set_text(error_message)
    elseif response == "OK" then
        status_label:set_text("Tags saved.")
    else
        status_label:set_text("Could not save tags. Is Reeltag up to date?")
    end
end

function input_changed()
    if dialog then
        local uri = current_uri()
        if uri ~= loaded_uri then
            load_tags()
        end
    end
end

function activate()
    if dialog then
        dialog:show()
        input_changed()
        return
    end

    dialog = vlc.dialog("Tag current video")
    dialog:add_label("Tags for the video currently playing in VLC:", 1, 1, 3, 1)
    tag_input = dialog:add_text_input("", 1, 2, 3, 1)
    dialog:add_button("Save tags", save_tags, 1, 3, 1, 1)
    dialog:add_button("Reload tags", load_tags, 2, 3, 1, 1)
    status_label = dialog:add_label("", 1, 4, 3, 1)
    dialog:show()
    load_tags()
end

function deactivate()
    if dialog then
        dialog:delete()
        dialog = nil
        tag_input = nil
        status_label = nil
        loaded_uri = nil
    end
end

function close()
    deactivate()
end
