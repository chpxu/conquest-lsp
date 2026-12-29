-- Add vim.lsp.enable("conquest") to your Nvim config
return {
  cmd = { "conquest-lsp" },
  filetypes = { "conquest", "conquest_coords", "conquest_ion" },
  root_markers = { "Conquest_input", "Conquest_ion_input" },
}
