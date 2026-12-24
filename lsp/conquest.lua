local root = vim.fn.fnamemodify(debug.getinfo(1, "S").source:sub(2), ":p:h:h")

return {
  cmd = { "python3", root .. "/server/main.py" },
  filetypes = { "conquest", "conquest_coords" },
  root_markers = { "Conquest_input" },
}
