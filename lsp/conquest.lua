-- Add vim.lsp.enable("conquest") to your Nvim config
return {
  cmd = { "conquest-lsp" },
  filetypes = { "conquest", "conquest_coords" },
  root_markers = { "Conquest_input" },
}
