" This file automatically sets all `Conquest_input` files to use the conquest
" lsp in this project
" It does the same for the Conquest coordinate format, including the one set
" in IO.Coordinates
autocmd BufRead,BufNewFile Conquest_input* set filetype=conquest
autocmd BufRead,BufNewFile Conquest_ion_input* set filetype=conquest_ion
autocmd BufRead,BufNewFile Conquest_coord*,coord_next.dat,md.position set filetype=conquest_coords
autocmd BufRead,BufNewFile * if conquest#is_coords(expand('<afile>:p')) | set filetype=conquest_coords | endif
