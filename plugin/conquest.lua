if vim.g.loaded_conquest then
  return
end
vim.g.loaded_conquest = true

-- Filetype detection and highlighting work without this
if vim.fn.has "nvim-0.11" == 0 then
  vim.notify("conquest.nvim: the language server needs Neovim 0.11 or newer", vim.log.levels.WARN)
  return
end

vim.lsp.enable "conquest"

vim.api.nvim_create_autocmd("FileType", {
  pattern = { "conquest", "conquest_coords", "conquest_ion" },
  once = true,
  callback = function()
    local config = vim.lsp.config.conquest
    local cmd = config and config.cmd
    if type(cmd) == "table" and vim.fn.executable(cmd[1]) == 0 then
      vim.notify("conquest.nvim: '" .. cmd[1] .. "' not found, so the language server cannot start", vim.log.levels.WARN)
    end
  end,
})
