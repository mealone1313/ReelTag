local result_path = os.getenv("REELTAG_TEST_RESULT")
local ok, error_message = pcall(function()
    local uri = os.getenv("REELTAG_TEST_URI")
    local input = { text = "" }
    local suggestion_input = { text = "" }
    local status = { text = "" }
    local buttons = {}
    local window = {}

    function input:set_text(text) self.text = text end
    function input:get_text() return self.text end
    function suggestion_input:set_text(text) self.text = text end
    function suggestion_input:get_text() return self.text end
    function status:set_text(text) self.text = text end
    function window:add_label(_, _, row)
        if row == 7 then return status end
        return {}
    end
    function window:add_text_input(_, _, row)
        if row == 5 then return suggestion_input end
        return input
    end
    function window:add_button(label, callback) buttons[label] = callback end
    function window:show() end
    function window:delete() end

    vlc.dialog = function() return window end
    vlc.input.item = function()
        return { uri = function() return uri end }
    end

    dofile(os.getenv("REELTAG_TEST_EXTENSION"))
    activate()
    assert(input.text == "old", status.text)
    input.text = "new, café"
    buttons["Save tags"]()
    assert(status.text == "Tags saved.", status.text)
    input.text = "unsaved"
    buttons["Reload tags"]()
    assert(input.text == "café, new", status.text .. ": " .. input.text)
    deactivate()
end)

local result = assert(io.open(result_path, "w"))
result:write(ok and "OK" or tostring(error_message))
result:close()
vlc.misc.quit()
