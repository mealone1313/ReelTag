local uri = "file:///video%20one.mp4"
local available = true
local requests = {}
local responses = {}
local buttons = {}
local partial_send = false
local poll_error = false
local poll_read_hangup = false
local poll_events = {}
local closed = 0
local sent_data = ""
local input = { text = "" }
local status = { text = "" }

function input:set_text(text) self.text = text end
function input:get_text() return self.text end
function status:set_text(text) self.text = text end

local window = {}
function window:add_label(text, _, row)
    if row == 4 then return status end
    return {}
end
function window:add_text_input() return input end
function window:add_button(label, callback) buttons[label] = callback end
function window:show() end
function window:delete() end

vlc = {
    dialog = function() return window end,
    input = {
        item = function()
            if not uri then return nil end
            return { uri = function() return uri end }
        end
    },
    net = {
        POLLIN = 1,
        POLLOUT = 4,
        poll = function(events)
            if poll_error then error("Interrupted") end
            for fd, event in pairs(events) do
                table.insert(poll_events, event)
                if poll_read_hangup and event == vlc.net.POLLIN then
                    events[fd] = 16
                end
            end
            return 1
        end,
        connect_tcp = function()
            if not available then return -1 end
            return 1
        end,
        send = function(_, request)
            local count = partial_send and math.min(7, #request) or #request
            sent_data = sent_data .. string.sub(request, 1, count)
            if string.sub(sent_data, -1) == "\n" then
                table.insert(requests, sent_data)
                sent_data = ""
            end
            return count
        end,
        recv = function()
            return table.remove(responses, 1)
        end,
        close = function() closed = closed + 1 end
    }
}

dofile(assert(arg[1], "Expected the path to the Reeltag VLC extension"))
assert(descriptor().capabilities[2] == "input-listener")
responses = { "OK\tcaf%C3", "%A9%2C%20old\n" }
activate()
assert(input.text == "café, old")
assert(requests[1] == "GET\tfile%3A%2F%2F%2Fvideo%2520one.mp4\n")
assert(poll_events[1] == vlc.net.POLLOUT)
assert(poll_events[2] == vlc.net.POLLIN)
assert(poll_events[3] == vlc.net.POLLIN)

input.text = "café, new"
partial_send = true
responses = { "OK\n" }
buttons["Save tags"]()
partial_send = false
assert(requests[2] == "SET\tfile%3A%2F%2F%2Fvideo%2520one.mp4\tcaf%C3%A9%2C%20new\n")
assert(input.text == "café, new")
assert(status.text == "Tags saved.")

uri = "file:///second.mp4"
responses = { "OK\t\n" }
input_changed()
assert(input.text == "")
input.text = "first tag"
responses = { "OK\n" }
buttons["Save tags"]()
assert(requests[4] == "SET\tfile%3A%2F%2F%2Fsecond.mp4\tfirst%20tag\n")
input.text = ""
responses = { "OK\n" }
buttons["Save tags"]()
assert(requests[5] == "SET\tfile%3A%2F%2F%2Fsecond.mp4\t\n")

input.text = "unsaved"
uri = "file:///third.mp4"
responses = { "OK\tthird\n" }
buttons["Save tags"]()
assert(requests[6] == "GET\tfile%3A%2F%2F%2Fthird.mp4\n")
assert(input.text == "third")
assert(string.find(status.text, "Review tags", 1, true))

available = false
uri = "file:///fourth.mp4"
input_changed()
assert(input.text == "")
assert(string.find(status.text, "Open the Reeltag app", 1, true))
buttons["Save tags"]()
assert(string.find(status.text, "Open the Reeltag app", 1, true))
available = true
responses = { "OK\tloaded\n" }
buttons["Reload tags"]()
assert(input.text == "loaded")

poll_error = true
local previous_closed = closed
buttons["Reload tags"]()
assert(string.find(status.text, "Could not send request", 1, true))
assert(closed == previous_closed + 1)
poll_error = false
poll_read_hangup = true
previous_closed = closed
buttons["Reload tags"]()
assert(string.find(status.text, "Could not communicate", 1, true))
assert(closed == previous_closed + 1)
poll_read_hangup = false
responses = { "OK\tloaded\n" }
buttons["Reload tags"]()
assert(input.text == "loaded")

uri = nil
input_changed()
assert(input.text == "")
assert(string.find(status.text, "Play a video", 1, true))
deactivate()
